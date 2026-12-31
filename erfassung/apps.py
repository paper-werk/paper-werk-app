from django.apps import AppConfig
from django.urls import reverse_lazy


class ZeitenConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'erfassung'
    verbose_name = 'Erfassung'

    def ready(self):
        """Registriert Einträge der Seitenleiste, Belegaktionen, eine
        Positionsprüfung, die App als fachlich und einen API-Endpunkt
        (``core/erweiterungen.py``; Tests: ``tests/test_seitenleiste.py``,
        ``tests/test_richtung.py``)."""
        from core import erweiterungen
        from faktura.models import BelegTyp

        from . import api as erfassung_api
        from . import ereignisse, nachweis
        from .admin import (
            fremdangebot_uebernehmen,
            leistungen_hinzufuegen,
            nachweis_zur_rechnung,
        )
        from .services import (
            abgesetzte_abschlaege_im_zukauf,
            abweichende_mengen,
            eingangsrechnung_zweimal,
            hat_nachweis,
            nicht_abgerechnet,
            offene_erfassung_je_position,
            schon_ohne_erfassung_berechnet,
            unter_einkaufspreis,
        )

        # Für die API-Selbstauskunft (core.schnittstelle.views.IchAnsicht).
        erweiterungen.fachliche_app('erfassung')

        # Zeiträume der Datenausgabe (core/datenausgabe).
        for modell, datum in (('erfassungszeile', 'datum'),
                              ('eingangsrechnung', 'datum'),
                              ('fremdleistung', 'rechnung__datum'),
                              ('fremdangebot', 'erfasst_am'),
                              ('fremdangebotsposition',
                               'angebot__erfasst_am')):
            erweiterungen.datenausgabe(
                f'erfassung.{modell}', erweiterungen.Ausgaberegel(datum=datum))

        # "eingangsrechnungen" gehört zur Archiv-Anbindung;
        # core/schnittstelle/urls.py importiert weder ViewSet noch Modell.
        erweiterungen.api_endpoint(
            'eingangsrechnungen', erfassung_api.EingangsrechnungViewSet,
            'eingangsrechnung')
        erweiterungen.api_endpoint(
            'fremdangebote', erfassung_api.FremdangebotViewSet,
            'fremdangebot')
        ereignisse.registrieren()

        # "Erbrachte Leistungen hinzufügen" an der Rechnung;
        # faktura.admin.rechnung.RechnungAdmin setzt Methode und Recht über
        # ``belegaktionen(self.typ)``.
        erweiterungen.belegaktion(
            BelegTyp.RECHNUNG, 'detail_leistungen',
            leistungen_hinzufuegen.detail_leistungen,
            leistungen_hinzufuegen.has_leistungen_permission,
        )

        # "Fremdangebot übernehmen" am Angebotsentwurf und der Rückverweis.
        erweiterungen.belegaktion(
            BelegTyp.ANGEBOT, 'detail_fremdangebot',
            fremdangebot_uebernehmen.detail_fremdangebot,
            fremdangebot_uebernehmen.has_fremdangebot_permission,
        )
        erweiterungen.positionsverweise(
            fremdangebot_uebernehmen.fremdangebotsverweise)

        # Leistungsnachweis zur Rechnung: als Anlage in der Versandmaske und
        # als Vorschau an der Rechnung. Kein Beleg, wird nicht gespeichert.
        erweiterungen.beleganlage(BelegTyp.RECHNUNG, erweiterungen.Anlagenquelle(
            art=nachweis_zur_rechnung.ART,
            titel=nachweis_zur_rechnung.TITEL,
            hat_inhalt=hat_nachweis,
            pdf=nachweis.zur_rechnung_als_pdf,
        ))
        erweiterungen.belegaktion(
            BelegTyp.RECHNUNG, 'detail_leistungsnachweis',
            nachweis_zur_rechnung.detail_leistungsnachweis,
            nachweis_zur_rechnung.has_leistungsnachweis_permission,
        )

        erweiterungen.schlusshinweis(nicht_abgerechnet)
        erweiterungen.schlusshinweis(abweichende_mengen)
        erweiterungen.schlusshinweis(unter_einkaufspreis)
        erweiterungen.rechnungshinweis(nicht_abgerechnet)
        erweiterungen.rechnungshinweis(abweichende_mengen)
        erweiterungen.rechnungshinweis(unter_einkaufspreis)
        erweiterungen.rechnungshinweis(schon_ohne_erfassung_berechnet)
        erweiterungen.schlusshinweis(schon_ohne_erfassung_berechnet)
        for register in (erweiterungen.schlusshinweis,
                         erweiterungen.rechnungshinweis):
            register(abgesetzte_abschlaege_im_zukauf)
            register(eingangsrechnung_zweimal)

        erweiterungen.erfassungsstand(offene_erfassung_je_position)
        # Ohne Fremdleistungen: An deren Einheit wird die der Position
        # angepasst, damit sie zum Auftragspreis abgerechnet werden.
        erweiterungen.erfassungspruefung(
            lambda position: position.kontierungen.exists())

        # Positionsprüfung ohne Import in faktura: ``beleg_duplizieren``
        # kopiert keine Positionen aus Fremdleistungen.
        erweiterungen.positionsbezug(
            lambda position: position.fremdleistungen.exists())

        # Eingangsrechnungen stehen neben der eigenen Leistung, weil beide
        # den Aufwand eines Vorhabens zeigen. Dazwischen steht "Nicht
        # abgerechnet" (rang 20) aus auswertung (auswertung/apps.py).
        erweiterungen.menue('Leistung', collapsible=True, rang=30, eintraege=[
            {
                'title': 'Erfassung',
                'icon': 'schedule',
                'link': reverse_lazy(
                    'admin:erfassung_erfassungszeile_changelist'),
                'permission': lambda r: r.user.has_perm(
                    'erfassung.view_erfassungszeile'),
                'rang': 10,
            },
            {
                'title': 'Fremdangebote',
                'icon': 'request_quote',
                'link': reverse_lazy(
                    'admin:erfassung_fremdangebot_changelist'),
                'permission': lambda r: r.user.has_perm(
                    'erfassung.view_fremdangebot'),
                'rang': 28,
            },
            {
                'title': 'Eingangsrechnungen',
                'icon': 'receipt_long',
                'link': reverse_lazy(
                    'admin:erfassung_eingangsrechnung_changelist'),
                'permission': lambda r: r.user.has_perm(
                    'erfassung.view_eingangsrechnung'),
                'rang': 30,
            },
            # Zugeordnet wird in der Liste per Sammelaktion; Abschlags- und
            # Schlussrechnung übernehmen nur zugeordnete Fremdleistungen.
            {
                'title': 'Fremdleistungen',
                'icon': 'inventory_2',
                'link': reverse_lazy(
                    'admin:erfassung_fremdleistung_changelist'),
                'permission': lambda r: r.user.has_perm(
                    'erfassung.view_fremdleistung'),
                'rang': 32,
            },
        ])

        # Zwischen Textbausteine und Eigene Firma (faktura/apps.py).
        erweiterungen.menue('Stammdaten', collapsible=True, eintraege=[
            {
                'title': 'Kostensätze',
                'icon': 'payments',
                'link': reverse_lazy('admin:erfassung_kostensatz_changelist'),
                'permission': lambda r: r.user.has_perm(
                    'erfassung.view_kostensatz'),
                'rang': 40,
            },
        ])
