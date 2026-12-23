"""Seite "Einbehalte", ihre Aufgabe auf der Startseite und der Weg bis zur
Auszahlung. Die Rechenregeln prüft ``faktura/tests/test_einbehalten.py``."""

from datetime import date, timedelta
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse
from django.utils import timezone

from auswertung import aufgaben
from faktura import services
from faktura.models import (
    Abnahme,
    Abnahmeart,
    BelegTyp,
    Firma,
    Kontakt,
    Projekt,
    Zahlungszuordnung,
)

pytestmark = pytest.mark.django_db

SEITE = reverse('einbehalte')


@pytest.fixture
def schluss(db):
    """Schlussrechnung über 11.900,00 brutto, 357,00 bis gestern
    einbehalten."""
    kunde = Kontakt.anlegen(nummer='K-5300', name='Gemeinde Unterfeld',
                            strasse='Rathausplatz 2', plz='84028',
                            ort='Landshut')
    projekt = Projekt.objects.create(nummer='2026-530', bezeichnung='Bauhof',
                                     kunde=kunde)
    auftrag = services.beleg_anlegen(projekt=projekt, typ=BelegTyp.AUFTRAG,
                                     betreff='Dach')
    services.position_hinzufuegen(
        beleg=auftrag, bezeichnung='Dachstuhl', menge=Decimal('1'),
        einheit='LS', einzelpreis=Decimal('10000.00'), steuersatz='19.00')
    auftrag = services.beleg_festschreiben(beleg_id=auftrag.pk)
    abnahme = Abnahme.objects.create(auftrag=auftrag, art=Abnahmeart.GESAMT,
                                     abgenommen_am=date(2026, 3, 1))
    beleg = services.rechnung_aus_abnahme(abnahme_id=abnahme.pk)
    if not beleg.positionen.exists():
        services.position_hinzufuegen(
            beleg=beleg, bezeichnung='Dachstuhl', menge=Decimal('1'),
            einheit='LS', einzelpreis=Decimal('10000.00'), steuersatz='19.00',
            auftragsposition=auftrag.positionen.get())
    beleg = services.beleg_festschreiben(beleg_id=beleg.pk)
    heute = timezone.localdate()
    services.zahlung_verbuchen(
        beleg_id=beleg.pk, datum=heute - timedelta(days=30),
        betrag=services.offener_betrag(beleg) - Decimal('357.00'),
        einbehalten=Decimal('357.00'),
        einbehalten_bis=heute - timedelta(days=1))
    return beleg


@pytest.fixture
def zuordnung(schluss):
    return Zahlungszuordnung.objects.get(einbehalten__gt=0)


def _auszahlen_url(zuordnung):
    return reverse('admin:faktura_zahlungszuordnung_auszahlen',
                   args=[zuordnung.pk])


class TestSeite:

    def test_zeigt_den_freien_einbehalt_mit_seinen_wegen(self, buero,
                                                         zuordnung):
        antwort = buero.get(SEITE)

        assert antwort.context['summe_frei'] == Decimal('357.00')
        assert antwort.context['summe_laufend'] == Decimal('0.00')
        zeile, = antwort.context['zeilen']
        assert zeile['einbehalt'].zuordnung == zuordnung
        assert _auszahlen_url(zuordnung) in antwort.content.decode()

    def test_ohne_frist_zaehlt_als_laufend(self, buero, zuordnung):
        zuordnung.einbehalten_bis = None
        zuordnung.save()

        antwort = buero.get(SEITE)

        assert antwort.context['summe_laufend'] == Decimal('357.00')
        assert reverse('admin:faktura_zahlung_change',
                       args=[zuordnung.zahlung_id]) in antwort.content.decode()

    def test_leer(self, buero):
        assert buero.get(SEITE).context['zeilen'] == []

    def test_nur_mit_recht(self, client):
        client.force_login(get_user_model().objects.create_user(
            'azubi', password='geheim12345', is_staff=True))

        assert client.get(SEITE).status_code == 403


class TestAufgabe:

    def test_erst_nach_der_frist(self, zuordnung):
        aufgabe, = aufgaben._freie_einbehalte()
        assert aufgabe.url == SEITE

        zuordnung.einbehalten_bis = timezone.localdate()
        zuordnung.save()
        assert aufgaben._freie_einbehalte() == []


class TestAnschreiben:

    def test_die_versandmaske_nennt_den_einbehalt(self, buero, schluss):
        zeile, = buero.get(SEITE).context['zeilen']

        werte = buero.get(zeile['anforderung_url']).context['form'].initial

        assert '357,00' in werte['nachricht']
        assert schluss.nummer in werte['betreff']

    def test_sonst_bleibt_das_anschreiben_der_rechnung(self, buero, schluss):
        zeile, = buero.get(SEITE).context['zeilen']

        werte = buero.get(zeile['anforderung_url'].partition('?')[0]
                          ).context['form'].initial

        assert '357,00' not in werte['nachricht']

    def test_mit_iban_der_firma(self, buero, schluss):
        Firma.objects.update_or_create(pk=1, defaults={
            'name': 'Zimmerei Muster', 'iban': 'DE02120300000000202051'})
        zeile, = buero.get(SEITE).context['zeilen']

        werte = buero.get(zeile['anforderung_url']).context['form'].initial

        assert 'DE02120300000000202051' in werte['nachricht']


class TestAuszahlung:

    def _senden(self, client, zuordnung, betrag, **zusatz):
        return client.post(_auszahlen_url(zuordnung), {
            'datum': f'{timezone.localdate():%d.%m.%Y}', 'betrag': betrag,
            'zahlungsart': 'ueberweisung', 'verwendungszweck': '', **zusatz})

    def test_vermerken_und_zurueck_zur_liste(self, buero, schluss, zuordnung):
        antwort = self._senden(buero, zuordnung, '357,00', zurueck=SEITE)

        assert (antwort.status_code, antwort.url) == (302, SEITE)
        assert services.einbehalte() == []
        assert services.offener_betrag(schluss) == Decimal('0.00')

    def test_zu_viel_bleibt_in_der_maske(self, buero, zuordnung):
        antwort = self._senden(buero, zuordnung, '400,00')

        assert antwort.status_code == 200
        assert 'betrag' in antwort.context['form'].errors
        assert services.einbehalte()[0].betrag == Decimal('357.00')

    def test_kein_ruecksprung_auf_fremde_adressen(self, buero, schluss,
                                                  zuordnung):
        antwort = self._senden(buero, zuordnung, '357,00',
                               zurueck='https://example.invalid/')

        assert antwort.url == reverse(
            'admin:faktura_schlussrechnung_change', args=[schluss.pk])

    def test_aus_der_rechnung(self, buero, schluss, zuordnung):
        """Der Punkt steht nur an einer Rechnung mit Einbehalt."""
        maske = reverse('admin:faktura_schlussrechnung_change',
                        args=[schluss.pk])
        aktion = reverse('admin:faktura_schlussrechnung_detail_auszahlung',
                         args=[schluss.pk])
        assert aktion in buero.get(maske).content.decode()
        assert buero.get(aktion).url == _auszahlen_url(zuordnung)

        self._senden(buero, zuordnung, '357,00')
        assert aktion not in buero.get(maske).content.decode()
