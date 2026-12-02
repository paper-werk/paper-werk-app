"""Seiten der Zeiterfassung außerhalb des Admin-Formulars.

* Terminal: Namenskacheln und die Seite einer Person, ohne Admin-Rahmen,
  weil das Terminal auf einem Tablet steht und große Flächen zum Tippen
  braucht. Nur mit ``RECHT_TERMINAL``.
* Monatsliste je Person, Übersicht aller Personen und die LODAS-Datei, im
  Admin-Rahmen.

Angemeldet wird über die Anmeldung des Admin.
"""

from django.contrib import admin, messages
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone

from erfassung.formate import dauer_zeigen, personenname
from faktura.models import Firma

from . import lodas, monat, terminal
from .models import RECHT_ALLE, RECHT_TERMINAL

#: Laufzeit der Sitzung am Terminal; jeder Aufruf verlängert sie. Das
#: Konto bleibt angemeldet, weil morgens niemand die Zugangsdaten eintippt.
SITZUNG_SEKUNDEN = 180 * 24 * 60 * 60

WOCHENTAGE = ['Montag', 'Dienstag', 'Mittwoch', 'Donnerstag', 'Freitag',
              'Samstag', 'Sonntag']
MONATE = ['Januar', 'Februar', 'März', 'April', 'Mai', 'Juni', 'Juli',
          'August', 'September', 'Oktober', 'November', 'Dezember']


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
    }
    if darf_alle:
        kontext['personen'] = (get_user_model().objects
                               .filter(arbeitstage__isnull=False)
                               .distinct()
                               .order_by('last_name', 'first_name'))
    if mensch is not None:
        liste = monat.monatsliste(mensch, zeitraum)
        kontext.update(
            person=mensch, name=personenname(mensch), liste=liste,
            summe=dauer_zeigen(liste.summe_minuten),
            stunden=lodas.stunden_text(liste.summe_minuten))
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


def lodas_datei(request):
    """Download der LODAS-Datei für ``?monat=JJJJ-MM``."""
    if not request.user.has_perm(RECHT_ALLE):
        raise PermissionDenied
    if lodas.fehlende_angaben(Firma.aktuelle()):
        return redirect(f"{reverse('arbeitszeit_monatsliste')}"
                        f"?monat={request.GET.get('monat', '')}")
    ergebnis = lodas.datei(monat.Monat.aus_text(request.GET.get('monat')))
    antwort = HttpResponse(ergebnis.inhalt,
                           content_type='text/plain; charset=windows-1252')
    antwort['Content-Disposition'] = f'attachment; filename="{ergebnis.name}"'
    return antwort
