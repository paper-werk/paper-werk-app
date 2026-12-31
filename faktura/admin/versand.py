"""Versandmaske für Versenden und erneutes Versenden.

Der Ablauf steht in ``services.beleg_versenden`` (erst festschreiben, dann
senden); hier nur die Bedienung.
"""


from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.contrib import messages
from django.shortcuts import redirect, render
from django.urls import NoReverseMatch, reverse
from unfold.decorators import action as unfold_action
from unfold.enums import ActionVariant

from .. import facturx, formate, services
from ..forms import (
    VersandForm,
)
from ..models import (
    Beleg,
    BelegStatus,
    BelegTyp,
    Firma,
    Textbaustein,
    TextbausteinVerwendung,
)
from .gemeinsam import fehlertext

#: Zurück auf die Maske: Es fehlt eine Bestätigung, oder die Schlussprüfung
#: sperrt, deren Befunde dort stehen.
NICHT_BESTAETIGT = (services.MengeUeberschritten,
                    services.PruefungNichtBestaetigt,
                    services.RechnungWiderspruechlich,
                    services.AbschlagNichtAbgesetzt,
                    services.AbsetzungVeraltet,
                    services.EntwurfVorhanden)

#: Sperren, die „Abschläge absetzen“ auflöst.
ABSETZEN_HILFT = (services.AbschlagNichtAbgesetzt, services.AbsetzungVeraltet)


class VersandMixin:
    """Versandmaske: festschreiben und per Mail senden, nur festschreiben
    oder festschreiben und herunterladen."""


    @unfold_action(
        description='Versenden',
        icon='send',
        permissions=['versenden'],
        url_path='versenden',
        variant=ActionVariant.PRIMARY,
    ) # type: ignore
    def detail_versenden(self, request, object_id):
        """Festschreiben und versenden in einem Vorgang.

        Als Zwischenseite, damit Adresse und Anschreiben sichtbar und
        änderbar sind. Jeder Button schreibt fest.
        """
        return self._versandmaske(request, object_id)

    def _versandmaske(self, request, object_id):
        """Maske für beide Versandaktionen, ohne Decorator, damit nicht die
        Rechteprüfung der jeweils anderen Aktion greift."""
        beleg = self._beleg_oder_none(object_id)
        if beleg is None:
            return self._zurueck_zum_beleg(request, object_id)

        # Umlage und Einbehalt hängen auch am Projekt und seinen Aufträgen.
        # Nachgerechnet wird sonst erst beim Festschreiben, und die Nachricht
        # nennte einen anderen Betrag als die Rechnung.
        if beleg.status == BelegStatus.ENTWURF:
            services.zuschlaege_nachrechnen(beleg)
            beleg = self._beleg_oder_none(object_id)
            angezeigt = request.POST.get('zahlbetrag')
            if angezeigt and angezeigt != str(services.zahlbetrag(beleg)):
                self.message_user(
                    request, f'Der Betrag hat sich inzwischen auf '
                             f'{formate.euro(services.zahlbetrag(beleg))} '
                             f'geändert. Nachricht prüfen.', messages.WARNING)
                return self._versandseite(request, beleg,
                                          self._neues_formular(request, beleg))

        if request.method == 'POST':
            return self._versand_ausfuehren(request, beleg)
        return self._versandseite(request, beleg,
                                  self._neues_formular(request, beleg))

    def _neues_formular(self, request, beleg):
        betreff, nachricht = (
            self._einbehalt_anfordern(beleg) if 'einbehalt' in request.GET
            else None) or (self._versandbetreff(beleg),
                           self._versandtext(beleg))
        return VersandForm(
            belegart=beleg.typ, anlagen=self._versandanlagen(beleg), initial={
                'an': beleg.empfaenger_email,
                'betreff': betreff,
                'nachricht': nachricht,
            })

    @staticmethod
    def _versandanlagen(beleg) -> list[tuple[str, str]]:
        """Anhängbare Anlagen für ``VersandForm``."""
        return [(art, quelle.titel)
                for art, quelle in services.anlagenquellen(beleg).items()]

    @staticmethod
    def _formattext(beleg) -> str:
        """Beschreibung der versendeten Dateien für Maske und Verlauf."""
        if services.versandformat(beleg) == services.Versandanhang.XML:
            return 'XRechnung (XML für das Rechnungsportal)'
        if beleg.typ in facturx.TYP_CODE:
            return 'PDF mit eingebetteter E-Rechnung (ZUGFeRD)'
        return 'PDF'

    @unfold_action(
        description='Erneut versenden',
        icon='forward_to_inbox',
        permissions=['erneut_versenden'],
        url_path='erneut-versenden',
    ) # type: ignore
    def detail_erneut_versenden(self, request, object_id):
        """Dieselbe Maske am bereits versendeten Beleg, nicht in der
        Primärfarbe, weil ein zweiter Versand die Ausnahme ist.

        Ruft ``_versandmaske`` auf, weil der Decorator von
        ``detail_versenden`` dessen Recht prüft, das an einem versendeten
        Beleg False ist.
        """
        return self._versandmaske(request, object_id)

    def _versand_ausfuehren(self, request, beleg):
        """Führt die Aktion des gedrückten Buttons aus. Nur der Mailversand
        verlangt ein gültiges Formular, damit ein Tippfehler in der Adresse
        das Festschreiben nicht verhindert."""
        will_mailen = 'senden' in request.POST
        formular = VersandForm(request.POST, belegart=beleg.typ,
                               anlagen=self._versandanlagen(beleg))

        if will_mailen:
            if not formular.is_valid():
                return self._versandseite(request, beleg, formular)
            try:
                versendet = services.beleg_versenden(
                    beleg_id=beleg.pk,
                    an=formular.cleaned_data['an'],
                    betreff=formular.cleaned_data['betreff'],
                    nachricht=formular.cleaned_data['nachricht'],
                    benutzer=request.user,
                    **self._bestaetigungen(request),
                    anlagen=formular.anzuhaengende_anlagen(),
                    cc=formular.cleaned_data['cc'],
                )
            except NICHT_BESTAETIGT as fehler:
                return self._nicht_bestaetigt(request, beleg, formular,
                                              fehler)
            except services.FakturaError as fehler:
                # Redirect auf den Beleg, weil er bereits festgeschrieben sein
                # kann.
                self.message_user(request, fehlertext(fehler), messages.ERROR)
                return self._zurueck_zum_beleg(request, beleg.pk)

            # Bei einer E-Rechnung steht der Anhang im LogEntry, weil er das
            # Original bezeichnet.
            zusatz = ''
            if versendet.typ in facturx.TYP_CODE:
                zusatz = f' (Anhang: {self._formattext(versendet)})'
            quellen = services.anlagenquellen(versendet)
            mitgesendet = [quellen[art].titel
                           for art in formular.anzuhaengende_anlagen()
                           if art in quellen]
            if mitgesendet:
                zusatz += f', dazu {", ".join(mitgesendet)}'
            kopie = ''
            if formular.cleaned_data['cc']:
                kopie = f', Kopie an {", ".join(formular.cleaned_data["cc"])}'
            self._vermerken(
                request, versendet,
                f'Per E-Mail versendet an {formular.cleaned_data["an"]}'
                f'{kopie}{zusatz}.')

            # Ohne konfiguriertes SMTP weist die Meldung darauf hin.
            if services.versand_geht_hinaus(versendet):
                self.message_user(
                    request,
                    f'{versendet} festgeschrieben und an '
                    f'{versendet.versendet_an} versendet{kopie}.',
                    messages.SUCCESS)
            else:
                self.message_user(
                    request,
                    f'{versendet} festgeschrieben. Die E-Mail an '
                    f'{versendet.versendet_an} wurde NICHT verschickt, '
                    f'sondern in die Server-Konsole geschrieben (kein '
                    f'Postausgang eingerichtet).',
                    messages.WARNING)
            return self._zurueck_zum_beleg(request, beleg.pk)

        # Die übrigen Buttons schreiben fest, auch vor dem Download, weil
        # jeder herausgegebene Beleg festgeschrieben sein muss.
        if beleg.ist_aenderbar:
            try:
                beleg = services.beleg_festschreiben(
                    beleg_id=beleg.pk, benutzer=request.user,
                    **self._bestaetigungen(request))
            except NICHT_BESTAETIGT as fehler:
                return self._nicht_bestaetigt(request, beleg, formular,
                                              fehler)
            except services.FakturaError as fehler:
                self.message_user(request, fehlertext(fehler), messages.ERROR)
                return self._zurueck_zum_beleg(request, beleg.pk)
            self._vermerken(request, beleg,
                            f'Festgeschrieben als {beleg.nummer}.')
            self.message_user(request, f'{beleg} festgeschrieben.',
                              messages.SUCCESS)

        if 'herunterladen' in request.POST:
            try:
                services.pruefe_mahnung_versand(beleg)
            except services.FakturaError as fehler:
                self.message_user(request, fehlertext(fehler), messages.ERROR)
                return self._zurueck_zum_beleg(request, beleg.pk)

        if ('herunterladen' in request.POST
                and services.versandformat(beleg)
                == services.Versandanhang.XML):
            # Für Rechnungsportale; wie der PDF-Download im Verlauf
            # vermerkt.
            self._vermerken(request, beleg, 'XRechnung heruntergeladen.')
            ziel = reverse(
                f'admin:{self.model._meta.app_label}_'
                f'{self.model._meta.model_name}_xml',
                args=[beleg.pk])
            return redirect(ziel)

        if 'herunterladen' in request.POST:
            # Auch ein Download wird im Verlauf vermerkt.
            self._vermerken(request, beleg, 'PDF heruntergeladen.')
            # ``self.model``, weil der Service einen ``Beleg`` zurückgibt und
            # die URL nur am Proxy existiert. ``?speichern=1`` erzwingt den
            # Download.
            ziel = reverse(
                f'admin:{self.model._meta.app_label}_'
                f'{self.model._meta.model_name}_pdf',
                args=[beleg.pk])
            return redirect(f'{ziel}?speichern=1')
        return self._zurueck_zum_beleg(request, beleg.pk)

    @staticmethod
    def _bestaetigungen(request) -> dict:
        """Checkboxen "Mehr als beauftragt" und der Schlussprüfung. Diese
        tragen den angezeigten Betrag als Wert, damit eine Bestätigung nach
        einer Änderung am Beleg nicht mehr gilt."""
        def betrag(name) -> Decimal | None:
            try:
                return Decimal(request.POST[name])
            except (KeyError, InvalidOperation):
                return None

        return {
            'mengen_bestaetigt': bool(request.POST.get('mengen_bestaetigt')),
            'betrag_bestaetigt': betrag('betrag_bestaetigt'),
            'fehlbetrag_bestaetigt': betrag('fehlbetrag_bestaetigt'),
        }

    def _nicht_bestaetigt(self, request, beleg, formular, fehler):
        """Ohne Bestätigung zurück auf die Maske, weil der Beleg noch Entwurf
        ist; Eingaben und gesetzte Haken bleiben, der fehlende ist rot."""
        if 'senden' not in request.POST:
            # Ohne Mailversand ist kein Empfänger nötig; die Maske färbte sonst
            # ihn statt der fehlenden Bestätigung.
            formular.errors.clear()
        self.message_user(request, fehlertext(fehler), messages.ERROR)
        return self._versandseite(request, beleg, formular, nachfrage=True)

    def _absetzen_url(self, beleg) -> str:
        return reverse(
            f'admin:{self.model._meta.app_label}_'
            f'{self.model._meta.model_name}_detail_abschlaege',
            args=[beleg.pk])

    def _versandseite(self, request, beleg, formular, *, nachfrage=False):
        ist_entwurf = beleg.status == BelegStatus.ENTWURF
        pruefung = (services.schluss_pruefen(beleg)
                    if ist_entwurf and services.zu_pruefen(beleg) else None)
        # Nur in heutiger Höhe, wie ``_bestaetigungen``.
        gegeben = self._bestaetigungen(request)
        bestaetigt = {
            'mengen': gegeben['mengen_bestaetigt'],
            'betrag': bool(pruefung) and (
                gegeben['betrag_bestaetigt'] == pruefung.zahlbetrag),
            'fehlbetrag': bool(pruefung) and (
                gegeben['fehlbetrag_bestaetigt'] == pruefung.fehlbetrag)}
        return render(
            request,
            'admin/faktura/versenden.html',
            {**self.admin_site.each_context(request),
             'beleg': beleg,
             'andere_anschrift': services.andere_anschrift(beleg),
             'summe': services.zahlbetrag(beleg),
             'ist_entwurf': ist_entwurf,
             'pruefung': pruefung,
             'nachfrage': nachfrage,
             'bestaetigt': bestaetigt,
             'absetzen_url': (self._absetzen_url(beleg)
                              if pruefung and any(
                                  isinstance(f, ABSETZEN_HILFT)
                                  for f in pruefung.sperren) else ''),
             'auftragsleistung_url': (
                 self._auftragsleistung_url(beleg)
                 if pruefung and self._auftragsleistung_moeglich(
                     request, beleg) else ''),
             'leistung_fehlt': bool(pruefung) and any(
                 isinstance(f, services.LeistungFehlt)
                 for f in pruefung.sperren),
             'entsperrbar': beleg.typ in BelegTyp.entsperrbar(),
             'kopie_an': services.kopieadresse(beleg),
             'mit_kopie': getattr(settings, 'FAKTURA_VERSAND_KOPIE', True),
             'geht_hinaus': services.versand_geht_hinaus(beleg),
             'formattext': self._formattext(beleg),
             'kunde': facturx.kunde_des_belegs(beleg),
             # Vor dem Versand angezeigt, weil sich der Zustellweg nur am
             # Entwurf ändern lässt; danach nur durch Neuausstellung.
             'zustellweg_warnung': facturx.zustellweg_warnung(beleg),
             # Nur am Entwurf, weil ein festgeschriebener Beleg nicht mehr
             # geändert werden kann.
             'ueberschreitungen': (
                 services.mengenueberschreitungen(beleg)
                 if ist_entwurf else []),
             'rechnungshinweise': [
                 *(services.rechnungshinweise(beleg) if ist_entwurf else []),
                 *services.mahnungshinweise(beleg)],
             'anlagenvorschau': self._anlagenvorschau(beleg),
             'form': formular,
             'title': 'Versenden'},
        )

    def _anlagenvorschau(self, beleg) -> list[tuple[str, str]]:
        """Je anhängbarer Anlage ``(titel, url)``. Die URL folgt der
        Konvention der registrierenden App (Detailaktion ``detail_<art>``);
        fehlt sie, entfällt der Link."""
        ergebnis = []
        for art, quelle in services.anlagenquellen(beleg).items():
            try:
                url = reverse(f'admin:{self.model._meta.app_label}_'
                              f'{self.model._meta.model_name}_detail_{art}',
                              args=[beleg.pk])
            except NoReverseMatch:
                continue
            ergebnis.append((quelle.titel, url))
        return ergebnis

    def _versandbetreff(self, beleg) -> str:
        """Vorgeschlagener Betreff, mit Belegnummer, sobald es eine gibt."""
        teile = [beleg.rechnungsbezeichnung or beleg.get_typ_display()]
        if beleg.nummer:
            teile.append(beleg.nummer)
        return ' '.join(teile)

    def _versandtext(self, beleg) -> str:
        """Anschreiben aus dem Mail-Baustein der Belegart, sonst dem
        allgemeinen, sonst ein eingebauter Text für Installationen ohne
        Bausteine."""
        firma = Firma.objects.first()
        werte = {
            'nummer': beleg.nummer or '',
            # Nicht ``str(beleg)``, das am Entwurf "Rechnung (Entwurf 590)"
            # ergäbe.
            'beleg': self._versandbetreff(beleg),
            'empfaenger': beleg.empfaenger_kurz,
            # Deutsches Zahlenformat, weil der Text an den Kunden geht. Der
            # Zahlbetrag, ohne Umlage nach Steuer und Einbehalt (R-191).
            'betrag': formate.geld_mit_waehrung(services.zahlbetrag(beleg)),
            'firma': firma.name if firma else '',
        }

        if beleg.typ == BelegTyp.RECHNUNG and services.zahlbetrag(beleg) < 0:
            # Der Baustein bittet um Überweisung.
            guthaben = formate.geld_mit_waehrung(-services.zahlbetrag(beleg))
            return (
                'Sehr geehrte Damen und Herren,\n\n'
                f'im Anhang erhalten Sie unsere {werte["beleg"]}. Daraus '
                f'ergibt sich ein Guthaben von {guthaben}, das wir Ihnen '
                f'erstatten.\n\n'
                'Mit freundlichen Grüßen\n'
                f'{werte["firma"]}').strip()

        if beleg.typ == BelegTyp.RECHNUNG and (
                beleg.status == BelegStatus.FESTGESCHRIEBEN):
            # Erneut versendet: Der Baustein fordert den vollen Betrag.
            offen = services.offener_betrag(beleg)
            if offen < services.zahlbetrag(beleg):
                bitte = (
                    f' Davon sind noch {formate.geld_mit_waehrung(offen)} '
                    f'offen. Bitte überweisen Sie den Betrag unter Angabe der '
                    f'Rechnungsnummer.' if offen else '')
                return (
                    'Sehr geehrte Damen und Herren,\n\n'
                    f'im Anhang erhalten Sie noch einmal unsere '
                    f'{werte["beleg"]} über {werte["betrag"]}.{bitte}\n\n'
                    'Mit freundlichen Grüßen\n'
                    f'{werte["firma"]}').strip()

        baustein = Textbaustein.fuer(
            TextbausteinVerwendung.MAIL, beleg.typ).first()
        if baustein:
            return baustein.gefuellt(**werte)

        return (
            'Sehr geehrte Damen und Herren,\n\n'
            f'im Anhang: {werte["beleg"]}.\n\n'
            'Mit freundlichen Grüßen\n'
            f'{werte["firma"]}'
        ).strip()

    def _einbehalt_anfordern(self, beleg) -> tuple[str, str] | None:
        """Betreff und Anschreiben, mit denen der Kunde um die Auszahlung
        des Einbehalts gebeten wird (``?einbehalt``), ``None`` ohne
        Einbehalt. Gefordert wird, was frei ist, sonst der ganze Einbehalt."""
        einbehalte = services.einbehalte(
            belege=Beleg.objects.filter(pk=beleg.pk))
        if not einbehalte:
            return None
        gefordert = [e for e in einbehalte if e.ist_frei] or einbehalte
        betrag = formate.geld_mit_waehrung(sum(e.betrag for e in gefordert))
        fristen = {e.bis for e in gefordert}
        bis = fristen.pop() if len(fristen) == 1 else None
        frist = f', vereinbart bis {bis:%d.%m.%Y}' if bis else ''
        firma = Firma.objects.first()
        konto = f' (IBAN {firma.iban})' if firma and firma.iban else ''
        bezeichnung = self._versandbetreff(beleg)
        return (
            f'Auszahlung des Einbehalts zur {bezeichnung}',
            'Sehr geehrte Damen und Herren,\n\n'
            f'zur {bezeichnung} vom {beleg.belegdatum:%d.%m.%Y} haben Sie '
            f'{betrag} einbehalten{frist}. Bitte überweisen Sie den Betrag '
            f'auf unser Konto{konto}.\n\n'
            'Die Rechnung liegt für die Zuordnung bei.\n\n'
            'Mit freundlichen Grüßen\n'
            f'{firma.name if firma else ""}'.rstrip())

    def has_versenden_permission(self, request, object_id=None):
        """Versenden mit Änderungsrecht, an noch nicht versendeten Belegen.

        Ohne eigenes Recht, das auf jeder Installation erst zu vergeben wäre,
        und ohne Schalter, weil Versenden an vielen Belegarten das
        Festschreiben ersetzt. Ausnahme: ``AngebotAdmin`` verlangt
        zusätzlich ``angebot_festschreiben``.
        """
        beleg = self._darf_versenden(request, object_id)
        return beleg is not None and beleg.versendet_am is None

    def has_erneut_versenden_permission(self, request, object_id=None):
        """Dasselbe am bereits versendeten Beleg. Zwei Aktionen, weil Unfold
        die Beschriftung nicht vom Zustand abhängig machen kann; sichtbar ist
        immer nur eine."""
        beleg = self._darf_versenden(request, object_id)
        return beleg is not None and beleg.versendet_am is not None

    def _darf_versenden(self, request, object_id):
        """Der Beleg, wenn er versendet werden kann, sonst None.

        None auch ohne ID; dann entscheidet der Aufrufer. Nicht bei Stornos
        und Belegarten ohne Dokument; geprüft hier und nicht nur über
        ``actions_detail``, damit die URL nicht aufrufbar bleibt.
        """
        if not super().has_change_permission(request):
            return None

        beleg = self._beleg_oder_none(object_id)
        if beleg is None:
            return None
        if beleg.status == BelegStatus.STORNIERT:
            return None
        if beleg.typ not in BelegTyp.mit_dokument():
            return None
        return beleg
