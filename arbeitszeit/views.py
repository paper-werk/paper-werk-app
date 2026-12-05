"""Seiten der Zeiterfassung außerhalb des Admin-Formulars.

* Terminal: Namenskacheln und die Seite einer Person, ohne Admin-Rahmen,
  weil das Terminal auf einem Tablet steht und große Flächen zum Tippen
  braucht. Nur mit ``RECHT_TERMINAL``.
* Monatsliste je Person mit PDF, Übersicht aller Personen,
  Monatsabschluss und die LODAS-Datei, im Admin-Rahmen.

Angemeldet wird über die Anmeldung des Admin.
"""

from django.contrib import admin, messages
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from erfassung.formate import dauer_zeigen, personenname
from faktura import archiv as faktura_archiv
from faktura.models import Firma

from . import abschluss, lodas, monat, terminal
from .models import MONATE, RECHT_ALLE, RECHT_TERMINAL, Monatslistendokument

#: Laufzeit der Sitzung am Terminal; jeder Aufruf verlängert sie. Das
#: Konto bleibt angemeldet, weil morgens niemand die Zugangsdaten eintippt.
SITZUNG_SEKUNDEN = 180 * 24 * 60 * 60

WOCHENTAGE = ['Montag', 'Dienstag', 'Mittwoch', 'Donnerstag', 'Freitag',
              'Samstag', 'Sonntag']


def _zugang(request) -> None:
    if not request.user.has_perm(RECHT_TERMINAL):
        raise PermissionDenied
    request.session.set_expiry(SITZUNG_SEKUNDEN)


def _rahmen() -> dict:
    heute = timezone.localdate()
    firma = Firma.aktuelle()
    return {
        'firma': firma.name if firma else '',
        'datum_lang': f'{WOCHENTAGE[heute.weekday()]}, {heute.day}. '
                      f'{MONATE[heute.month - 1]} {heute.year}',
        'uhrzeit': f'{terminal.jetzt():%H:%M}',
    }


def _initialen(person) -> str:
    teile = personenname(person).split()
    return ''.join(t[0] for t in teile[:2]).upper()


def uebersicht(request):
    """Kacheln aller Personen mit ihrem Stand heute."""
    _zugang(request)
    kacheln = [{
        'person': s.person,
        'name': personenname(s.person),
        'initialen': _initialen(s.person),
        'zustand': s.zustand,
        'tag': s.tag,
    } for s in terminal.staende()]
    return render(request, 'arbeitszeit/terminal/uebersicht.html', {
        **_rahmen(), 'kacheln': kacheln,
    })


def person(request, pk):
    """Kommen, Gehen oder Korrektur des letzten Schritts einer Person. Die
    PIN gilt beim Buchen, wenn die Firma sie verlangt, bei der Korrektur
    immer. Danach zurück zu den Kacheln mit Bestätigung."""
    _zugang(request)
    mensch = get_object_or_404(terminal.personen(), pk=pk)
    mit_pin = terminal.pin_abfragen()
    fehler = ''

    if request.method == 'POST':
        try:
            aktion = request.POST.get('aktion')
            if mit_pin or aktion == 'korrektur':
                terminal.pin_pruefen(mensch, request.POST.get('pin', ''))
            if aktion == 'korrektur':
                text = f'{personenname(mensch)}: {terminal.korrigieren(mensch)}'
            elif aktion == 'kommen':
                tag = terminal.kommen(mensch)
                text = f'{personenname(mensch)}: Kommen {tag.beginn:%H:%M}'
            elif aktion == 'gehen':
                pause = int(request.POST.get('pause') or 0)
                tag = terminal.gehen(mensch, pause)
                text = (f'{personenname(mensch)}: Gehen {tag.ende:%H:%M}, '
                        f'heute {tag.dauer} Stunden')
            else:
                raise terminal.TerminalFehler('Kommen oder Gehen wählen.')
        except terminal.TerminalFehler as ausnahme:
            fehler = str(ausnahme)
        except ValidationError as ausnahme:
            fehler = ' '.join(ausnahme.messages)
        except ValueError:
            fehler = 'Pause in ganzen Minuten angeben.'
        else:
            messages.success(request, text)
            return redirect('arbeitszeit_terminal')

    stand = terminal.stand(mensch)
    zeit = terminal.jetzt()
    pause = (terminal.pause_beim_gehen(stand.tag, zeit.time())
             if stand.zustand == 'anwesend' else 0)
    return render(request, 'arbeitszeit/terminal/person.html', {
        **_rahmen(),
        'person': mensch,
        'name': personenname(mensch),
        'initialen': _initialen(mensch),
        'stand': stand,
        'pause': pause,
        'pause_anzeige': dauer_zeigen(pause),
        'mit_pin': mit_pin,
        'hat_pin': bool(mensch.pin),
        'ohne_pin': mit_pin and not mensch.pin,
        'gesperrt': terminal.gesperrt(mensch),
        'fehler': fehler,
    }, status=400 if fehler else 200)


# ── Monatsliste und Übergabe ─────────────────────────────────────────────

def monatsliste(request):
    """Seite „Monatsliste“: ohne ``RECHT_ALLE`` die eigene Liste, mit dem
    Recht die Übersicht aller Personen (``?person=`` für eine) und die
    LODAS-Datei."""
    if not request.user.has_perm('arbeitszeit.view_arbeitstag'):
        raise PermissionDenied
    darf_alle = request.user.has_perm(RECHT_ALLE)
    zeitraum = monat.Monat.aus_text(request.GET.get('monat'))

    mensch = request.user
    if darf_alle:
        kennung = request.GET.get('person')
        mensch = (get_object_or_404(get_user_model(), pk=kennung)
                  if kennung else None)

    kontext = {
        **admin.site.each_context(request),
        'title': 'Monatsliste',
        'hilfe_anker': 'monatsliste',
        'monat': zeitraum,
        'darf_alle': darf_alle,
        'abschluss': abschluss.stand(zeitraum),
        'abschliessbar': abschluss.abschliessbar(zeitraum),
    }
    if darf_alle:
        kontext['personen'] = (get_user_model().objects
                               .filter(arbeitstage__isnull=False)
                               .distinct()
                               .order_by('last_name', 'first_name'))
    if mensch is not None:
        liste = monat.monatsliste(mensch, zeitraum)
        dokumente = Monatslistendokument.objects.filter(
            benutzer=mensch, monat=zeitraum.erster)
        kontext.update(
            person=mensch, name=personenname(mensch), liste=liste,
            summe=dauer_zeigen(liste.summe_minuten),
            stunden=lodas.stunden_text(liste.summe_minuten),
            pdf_url=(f"{reverse('arbeitszeit_pdf')}?monat={zeitraum.text}"
                     f"&person={mensch.pk}"),
            dokumente=[{'dokument': d,
                        'archiv_url': faktura_archiv.dokument_adresse(d)}
                       for d in dokumente])
        return render(request, 'arbeitszeit/monatsliste_person.html', kontext)

    summen = monat.monatssummen(zeitraum)
    firma = Firma.aktuelle()
    kontext.update(
        zeilen=[{
            'summe': s,
            'name': personenname(s.person),
            'dauer': dauer_zeigen(s.summe_minuten),
            'stunden': lodas.stunden_text(s.summe_minuten),
        } for s in summen],
        gesamt=dauer_zeigen(sum(s.summe_minuten for s in summen)),
        befunde=sum(s.befunde for s in summen),
        fehlende_angaben=lodas.fehlende_angaben(firma),
        ausgelassen=lodas.ausgelassen(zeitraum),
        firma_url=(reverse('admin:faktura_firma_change', args=[firma.pk])
                   if firma else reverse('admin:faktura_firma_add')),
    )
    return render(request, 'arbeitszeit/monatsliste.html', kontext)


def monatsliste_pdf(request):
    """PDF der Monatsliste für ``?monat=JJJJ-MM&person=``, aus dem
    aktuellen Stand erzeugt. Ohne ``RECHT_ALLE`` nur die eigene Liste."""
    if not request.user.has_perm('arbeitszeit.view_arbeitstag'):
        raise PermissionDenied
    zeitraum = monat.Monat.aus_text(request.GET.get('monat'))
    mensch = request.user
    if request.user.has_perm(RECHT_ALLE) and request.GET.get('person'):
        mensch = get_object_or_404(get_user_model(),
                                   pk=request.GET.get('person'))

    # Import hier, weil faktura.pdf beim Import WeasyPrint lädt.
    from . import pdf
    liste = monat.monatsliste(mensch, zeitraum)
    daten = pdf.monatsliste_als_pdf(liste, abschluss=abschluss.stand(zeitraum),
                                    erzeugt_von=request.user)
    antwort = HttpResponse(daten, content_type='application/pdf')
    antwort['Content-Disposition'] = (
        f'attachment; filename="{pdf.dateiname(liste)}"')
    return antwort


def abgelegtes_pdf(request, pk):
    """Das beim Abschluss gespeicherte PDF, unverändert. Ohne
    ``RECHT_ALLE`` nur eigene."""
    if not request.user.has_perm('arbeitszeit.view_arbeitstag'):
        raise PermissionDenied
    dokumente = Monatslistendokument.objects.all()
    if not request.user.has_perm(RECHT_ALLE):
        dokumente = dokumente.filter(benutzer=request.user)
    dokument = get_object_or_404(dokumente, pk=pk)
    try:
        datei = dokument.pdf.open('rb')
    except FileNotFoundError:
        raise Http404 from None
    return FileResponse(datei, content_type='application/pdf',
                        filename=dokument.pdf.name.rsplit('/', 1)[-1])


def _zur_monatsliste(zeitraum):
    return redirect(f"{reverse('arbeitszeit_monatsliste')}"
                    f"?monat={zeitraum.text}")


@require_POST
def monat_abschliessen(request):
    """``aktion=abschliessen`` oder ``aktion=oeffnen`` für ``monat``, danach
    zurück zur Übersicht."""
    if not request.user.has_perm(RECHT_ALLE):
        raise PermissionDenied
    zeitraum = monat.Monat.aus_text(request.POST.get('monat'))
    try:
        if request.POST.get('aktion') == 'oeffnen':
            abschluss.oeffnen(zeitraum, request.user)
            messages.success(request, f'{zeitraum.name} ist wieder offen.')
        else:
            abschluss.abschliessen(zeitraum, request.user)
            messages.success(request, f'{zeitraum.name} abgeschlossen.')
    except abschluss.AbschlussFehler as fehler:
        messages.error(request, str(fehler))
    return _zur_monatsliste(zeitraum)


def lodas_datei(request):
    """Download der LODAS-Datei für ``?monat=JJJJ-MM``, nur für einen
    abgeschlossenen Monat."""
    if not request.user.has_perm(RECHT_ALLE):
        raise PermissionDenied
    zeitraum = monat.Monat.aus_text(request.GET.get('monat'))
    if (lodas.fehlende_angaben(Firma.aktuelle())
            or not abschluss.ist_abgeschlossen(zeitraum)):
        return _zur_monatsliste(zeitraum)
    ergebnis = lodas.datei(zeitraum)
    antwort = HttpResponse(ergebnis.inhalt,
                           content_type='text/plain; charset=windows-1252')
    antwort['Content-Disposition'] = f'attachment; filename="{ergebnis.name}"'
    return antwort
