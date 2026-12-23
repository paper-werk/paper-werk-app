"""Zeit auf Positionen, die nach Menge oder pauschal abgerechnet werden.

Abgerechnet wird in der Einheit der Position. Auf einer Position in Stunden
ist das die Zeit, auf jeder anderen die Menge; Zeit ist dort Aufwand und kommt
nicht auf die Rechnung.
"""

import importlib
from datetime import time
from decimal import Decimal

import pytest
from django.apps import apps
from django.contrib.auth.models import Permission
from django.core.exceptions import ValidationError
from django.urls import reverse
from django.utils import timezone

from auswertung import zuordnung
from auswertung.zuordnung import Umfang
from erfassung.models import Erfassungszeile, Zustand
from erfassung.services import (
    GRUND_AUFWAND,
    aeltester_offener_posten_je_projekt,
    auslastung_je_person,
    in_rechnung_uebernehmen,
    offene_leistung_je_projekt,
    offene_leistungen,
    zeile_aendern,
    zeile_erfassen,
    zeitaufstellung,
)
from faktura.models import (
    Beleg,
    Belegposition,
    BelegStatus,
    BelegTyp,
    Leistungsart,
)


@pytest.fixture
def als_mitarbeiter(client, mitarbeiter):
    mitarbeiter.user_permissions.add(*Permission.objects.filter(
        content_type__app_label='erfassung',
        codename__in=['add_erfassungszeile', 'view_erfassungszeile',
                      'change_erfassungszeile']))
    client.force_login(mitarbeiter)
    return client


@pytest.fixture
def planung(projekt):
    """Pauschale im festgeschriebenen Auftrag, etwa eine Ausführungsplanung,
    über ``bulk_create`` wie in conftest.py."""
    auftrag = Beleg.objects.create(
        typ=BelegTyp.AUFTRAG, status=BelegStatus.FESTGESCHRIEBEN,
        nummer='AU-2026-0077', projekt=projekt)
    return Belegposition.objects.bulk_create([
        Belegposition(
            beleg=auftrag, position='01.0020',
            bezeichnung='Ausführungsplanung', menge=Decimal('1'),
            einheit='LS', einzelpreis=Decimal('8500.00'),
            )
    ])[0]


@pytest.fixture
def daemmung(projekt):
    """Position in m² im festgeschriebenen Auftrag."""
    auftrag = Beleg.objects.create(
        typ=BelegTyp.AUFTRAG, status=BelegStatus.FESTGESCHRIEBEN,
        nummer='AU-2026-0078', projekt=projekt)
    return Belegposition.objects.bulk_create([
        Belegposition(
            beleg=auftrag, position='02.0010', bezeichnung='Dachdämmung',
            menge=Decimal('120'), einheit='MTK',
            einzelpreis=Decimal('48.50'))
    ])[0]


def _stunden(projekt, mitarbeiter, planung, von, bis):
    return zeile_erfassen(
        projekt=projekt, benutzer=mitarbeiter, beschreibung='Planung',
        auftragsposition=planung, von=time(*von), bis=time(*bis))


@pytest.mark.django_db
class TestDieZeile:

    def test_mit_uhrzeit_ist_sie_aufwand(self, projekt, mitarbeiter,
                                         planung):
        zeile = _stunden(projekt, mitarbeiter, planung, (8, 0), (11, 30))

        assert zeile.dauer_minuten == 210
        assert zeile.menge is None
        assert zeile.zustand == Zustand.AUFWAND
        assert zeile.dauer_anzeige == '3:30'

    def test_abrechenbar_bleibt_wie_gewaehlt(self, projekt, mitarbeiter,
                                             planung):
        zeile = _stunden(projekt, mitarbeiter, planung, (8, 0), (10, 0))
        assert zeile.abrechenbar is True

        zeile = zeile_aendern(zeile_id=zeile.pk, abrechenbar=False)
        assert zeile.zustand == Zustand.NICHT_ABRECHENBAR

    def test_auf_einer_mengenposition(self, projekt, mitarbeiter, daemmung):
        """Zeit, Menge oder beides; nur ohne beides wird abgelehnt."""
        def erfassen(**umfang):
            return zeile_erfassen(projekt=projekt, benutzer=mitarbeiter,
                                  beschreibung='', auftragsposition=daemmung,
                                  **umfang)

        zeit = erfassen(von=time(8), bis=time(12))
        menge = erfassen(menge='30')
        beides = erfassen(von=time(13), bis=time(16, 30), menge='25')

        assert zeit.zustand == Zustand.AUFWAND
        assert menge.zustand == beides.zustand == Zustand.OFFEN
        assert beides.umfang_gesamt == '3:30 · 25 m²'
        with pytest.raises(ValidationError):
            erfassen()

    def test_ohne_uhrzeit_rechnet_sie_die_pauschale_ab(
            self, projekt, mitarbeiter, planung):
        zeile = zeile_erfassen(
            projekt=projekt, benutzer=mitarbeiter, beschreibung='Planung',
            auftragsposition=planung)

        assert zeile.menge == Decimal('1')
        assert zeile.abrechenbar is True
        assert zeile.dauer_anzeige == ''

    def test_eine_zeitleistung_bleibt_abrechenbar(
            self, projekt, mitarbeiter, auftragsposition):
        """Zeilen auf Zeitleistungen bleiben abrechenbar."""
        zeile = zeile_erfassen(
            projekt=projekt, benutzer=mitarbeiter, beschreibung='Planung',
            auftragsposition=auftragsposition, von=time(8), bis=time(10))

        assert zeile.abrechenbar is True


@pytest.mark.django_db
class TestDieRechnung:

    def test_die_pauschale_steht_einmal_drauf(self, projekt, mitarbeiter,
                                              planung):
        """Zehn Stunden Aufwand und eine Pauschalzeile ergeben die Pauschale
        über 8.500 einmal."""
        zeilen = [
            _stunden(projekt, mitarbeiter, planung, (8, 0), (13, 0)),
            _stunden(projekt, mitarbeiter, planung, (13, 0), (18, 0)),
            zeile_erfassen(projekt=projekt, benutzer=mitarbeiter,
                           beschreibung='Planung', auftragsposition=planung),
        ]

        rechnung, vorschau = in_rechnung_uebernehmen(zeilen=zeilen)

        positionen = list(rechnung.positionen.all())
        assert [(p.menge, p.einzelpreis) for p in positionen] == [
            (Decimal('1.000'), Decimal('8500.00'))]
        assert [grund for _, grund in vorschau.uebergangen] == [
            GRUND_AUFWAND, GRUND_AUFWAND]

    def test_die_menge_wird_abgerechnet_die_zeit_nicht(
            self, projekt, mitarbeiter, daemmung):
        zeilen = [
            _stunden(projekt, mitarbeiter, daemmung, (7, 0), (12, 0)),
            zeile_erfassen(projekt=projekt, benutzer=mitarbeiter,
                           beschreibung='', auftragsposition=daemmung,
                           von=time(13), bis=time(16), menge='30'),
            zeile_erfassen(projekt=projekt, benutzer=mitarbeiter,
                           beschreibung='', auftragsposition=daemmung,
                           menge='12.5'),
        ]

        rechnung, vorschau = in_rechnung_uebernehmen(zeilen=zeilen)

        position = rechnung.positionen.get()
        assert (position.menge, position.einzelpreis) == (
            Decimal('42.5'), Decimal('48.50'))
        assert vorschau.positionen[0].minuten == 0
        assert [z.pk for z, _ in vorschau.uebergangen] == [zeilen[0].pk]
        assert [z.zustand for z in Erfassungszeile.objects.order_by('pk')] == [
            Zustand.AUFWAND, Zustand.ABGERECHNET, Zustand.ABGERECHNET]

    def test_aufwand_steht_nicht_zur_auswahl(self, projekt, mitarbeiter,
                                             daemmung):
        _stunden(projekt, mitarbeiter, daemmung, (7, 0), (12, 0))

        assert offene_leistungen(projekt) == []


@pytest.mark.django_db
class TestControllingAusDemBestand:

    def test_aufwand_ist_nicht_offen(self, projekt, mitarbeiter, daemmung):
        _stunden(projekt, mitarbeiter, daemmung, (7, 0), (12, 0))

        assert offene_leistung_je_projekt() == {}
        assert aeltester_offener_posten_je_projekt() == {}

    def test_produktive_quote(self, projekt, mitarbeiter, planung, daemmung,
                              auftragsposition):
        """8 von 10 Stunden sind verkauft: 2 Std offen auf einer Position in
        Stunden, 5 Std auf der Pauschale, 1 Std mit Menge auf m², dazu 2 Std
        Kulanz."""
        _stunden(projekt, mitarbeiter, auftragsposition, (6, 0), (8, 0))
        _stunden(projekt, mitarbeiter, planung, (8, 0), (13, 0))
        zeile_erfassen(projekt=projekt, benutzer=mitarbeiter, beschreibung='',
                       auftragsposition=daemmung, von=time(13), bis=time(14),
                       menge='8')
        zeile_erfassen(projekt=projekt, benutzer=mitarbeiter, beschreibung='',
                       auftragsposition=planung, von=time(14), bis=time(16),
                       abrechenbar=False)

        person, = auslastung_je_person()

        assert (person.minuten_abgerechnet, person.minuten_offen,
                person.minuten_aufwand, person.minuten_nicht_abrechenbar) == (
            0, 120, 360, 120)
        assert person.minuten_gesamt == 600
        assert person.quote == 80

    def test_akte_trennt_aufwand_von_offener_menge(self, projekt, mitarbeiter,
                                                   daemmung):
        _stunden(projekt, mitarbeiter, daemmung, (7, 0), (12, 0))
        zeile_erfassen(projekt=projekt, benutzer=mitarbeiter, beschreibung='',
                       auftragsposition=daemmung, von=time(13), bis=time(14),
                       menge='30')

        zeile = zuordnung.fuer_auftrag(daemmung.beleg).zeilen[0]

        assert zeile.umfang.aufwand == Umfang(minuten=360)
        assert zeile.umfang.offen == Umfang(mengen=(('MTK', Decimal('30')),))
        assert zeile.umfang.gesamt.minuten == 360
        assert zeile.offen_netto == Decimal('1455.00')


@pytest.mark.django_db
class TestLeistungsnachweis:

    def test_zeit_im_preis_ist_gesondert_ausgewiesen(
            self, projekt, mitarbeiter, planung, daemmung, auftragsposition):
        _stunden(projekt, mitarbeiter, auftragsposition, (6, 0), (8, 0))
        _stunden(projekt, mitarbeiter, planung, (8, 0), (11, 0))
        zeile_erfassen(projekt=projekt, benutzer=mitarbeiter, beschreibung='',
                       auftragsposition=daemmung, von=time(11), bis=time(12),
                       menge='8')
        zeile_erfassen(projekt=projekt, benutzer=mitarbeiter, beschreibung='',
                       auftragsposition=planung, von=time(14), bis=time(16),
                       abrechenbar=False)

        a = zeitaufstellung(Erfassungszeile.objects.all())

        assert a.minuten == 480
        assert a.minuten_im_preis == 240
        assert a.minuten_ohne_berechnung == 120


@pytest.mark.django_db
class TestMigration:
    """Bestand: Zeiten auf Pauschalen waren "nicht abrechenbar"."""

    def test_zeiten_auf_pauschalen_werden_aufwand(
            self, projekt, mitarbeiter, planung, auftragsposition):
        migration = importlib.import_module(
            'erfassung.migrations.0034_zeit_auf_jeder_position')
        pauschal = _stunden(projekt, mitarbeiter, planung, (8, 0), (12, 0))
        kulanz = _stunden(projekt, mitarbeiter, auftragsposition,
                          (13, 0), (14, 0))
        alle = Erfassungszeile.objects.filter(pk__in=[pauschal.pk, kulanz.pk])
        alle.update(abrechenbar=False)

        migration.umstellen(apps, None)

        pauschal.refresh_from_db()
        kulanz.refresh_from_db()
        assert pauschal.zustand == Zustand.AUFWAND
        assert kulanz.zustand == Zustand.NICHT_ABRECHENBAR
        stand = pauschal.history.latest()
        assert stand.abrechenbar is True
        assert stand.history_change_reason == migration.GRUND

        migration.zuruecknehmen(apps, None)

        pauschal.refresh_from_db()
        assert pauschal.zustand == Zustand.NICHT_ABRECHENBAR


class TestControlling:

    def test_stunden_auf_der_pauschale_zaehlen_als_zeit(self):
        umfang = Umfang.aus(art=Leistungsart.PAUSCHALE, minuten=600,
                            menge=None, einheit='LS', zeilen=2)

        assert umfang.minuten == 600
        assert umfang.mengen == ()

    def test_alter_bestand_ohne_menge_je_zeile_eine_pauschale(self):
        umfang = Umfang.aus(art=Leistungsart.PAUSCHALE, minuten=0,
                            menge=None, einheit='LS', zeilen=2)

        assert umfang.mengen == (('LS', Decimal('2')),)


@pytest.mark.django_db
class TestDieMaske:

    def _senden(self, client, projekt, position, **umfang):
        return client.post(reverse('admin:erfassung_erfassungszeile_add'), {
            'datum': timezone.localdate().strftime('%d.%m.%Y'),
            'projekt': projekt.pk, 'auftragsposition': position.pk,
            'von': '', 'bis': '', 'menge': '', 'beschreibung': 'Baustelle',
            **umfang})

    def test_zeit_und_menge_auf_einer_mengenposition(
            self, als_mitarbeiter, projekt, daemmung):
        self._senden(als_mitarbeiter, projekt, daemmung,
                     von='07:00', bis='11:00', menge='30')

        zeile = Erfassungszeile.objects.get()
        assert (zeile.dauer_minuten, zeile.menge) == (240, Decimal('30'))

    def test_ohne_zeit_und_menge_abgelehnt(self, als_mitarbeiter, projekt,
                                           planung):
        antwort = self._senden(als_mitarbeiter, projekt, planung)

        assert 'menge' in antwort.context['adminform'].form.errors
        assert not Erfassungszeile.objects.exists()


@pytest.mark.django_db
class TestDasUhrzeitfeld:
    """Das Uhrzeitfeld akzeptiert jede Minute."""

    def test_krumme_minuten_werden_gespeichert(self, als_mitarbeiter,
                                               projekt, auftragsposition):
        als_mitarbeiter.post(reverse('admin:erfassung_erfassungszeile_add'), {
            'datum': timezone.localdate().strftime('%d.%m.%Y'),
            'projekt': projekt.pk, 'auftragsposition': auftragsposition.pk,
            'von': '07:52', 'bis': '09:13', 'menge': '',
            'beschreibung': 'Stundenzettel',
        })

        zeile = Erfassungszeile.objects.get(beschreibung='Stundenzettel')
        assert zeile.dauer_minuten == 81

