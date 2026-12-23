"""Seite "Nachkalkulation" (auswertung/nachkalkulation.py): Zeitbedarf je
Einheit aus abgeschlossenen Projekten, auch als Verweis in der Kalkulation."""

from datetime import date, time
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from auswertung.nachkalkulation import _zeitraum, leistungen
from erfassung.models import Erfassungszeile
from faktura.models import (
    Abschnitt,
    Beleg,
    Belegposition,
    BelegStatus,
    BelegTyp,
    Bezug,
    Kalkulationszeile,
    Kontakt,
    Positionskalkulation,
    Projekt,
)

pytestmark = pytest.mark.django_db

User = get_user_model()
SEITE = reverse('nachkalkulation')


@pytest.fixture
def person(db):
    return User.objects.create_user(username='reiter', password='geheim12345')


@pytest.fixture
def als_leitung(client, db):
    leitung = User.objects.create_user(
        username='bea', password='geheim12345', is_staff=True)
    leitung.user_permissions.add(*Permission.objects.filter(
        content_type__app_label='faktura',
        codename__in=['view_positionskalkulation', 'view_kalkulationszeile',
                      'view_auftrag', 'view_beleg', 'view_belegposition']))
    client.force_login(leitung)
    return client


@pytest.fixture
def anlegen(person):
    """Auftrag mit einer Position, erfasster Zeit und auf Wunsch geplanten
    Stunden je Einheit, in einem eigenen Projekt."""
    kunde = Kontakt.objects.create(nummer='K-8300', name='Gemeinde Beispiel')

    def _anlegen(nummer, *, menge, stunden, plan=None, einheit='MTK',
                 bezeichnung='Dachdämmung', abgeschlossen=True,
                 belegdatum=date(2026, 5, 4)):
        projekt = Projekt.objects.create(
            nummer=f'2026-{nummer}', bezeichnung='Dach', kunde=kunde,
            abgeschlossen=abgeschlossen)
        auftrag = Beleg.objects.create(
            typ=BelegTyp.AUFTRAG, status=BelegStatus.FESTGESCHRIEBEN,
            nummer=f'AU-2026-{nummer}', projekt=projekt,
            belegdatum=belegdatum)
        position, = Belegposition.objects.bulk_create([Belegposition(
            beleg=auftrag, position='10', bezeichnung=bezeichnung,
            menge=Decimal(menge), einheit=einheit,
            einzelpreis=Decimal('48.50'))])
        Erfassungszeile.objects.bulk_create([
            Erfassungszeile(
                projekt=projekt, auftragsposition=position, benutzer=person,
                datum=date(2026, 6, tag + 1), von=time(7), bis=time(8),
                dauer_minuten=60)
            for tag in range(stunden)])
        if plan is not None:
            kalkulation, = Positionskalkulation.objects.bulk_create([
                Positionskalkulation(position=position,
                                     menge=Decimal(menge))])
            Kalkulationszeile.objects.bulk_create([Kalkulationszeile(
                kalkulation=kalkulation, abschnitt=Abschnitt.LOHN,
                bezug=Bezug.EINHEIT, bezeichnung='Montage', einheit='HUR',
                menge=Decimal(plan), preis=Decimal('62'))])
        return position

    return _anlegen


class TestZeitbedarf:

    def test_ueber_mehrere_auftraege(self, anlegen):
        """8 Std auf 20 m² und 7 Std auf 10 m² sind 0,5 Std/m²."""
        anlegen('001', menge='20', stunden=8)
        anlegen('002', menge='10', stunden=7, bezeichnung='dachdämmung ')

        leistung, = leistungen()

        assert (leistung.auftraege, leistung.menge, leistung.minuten) == (
            2, Decimal('30'), 900)
        assert leistung.gebraucht == Decimal('0.5')
        assert {p.gebraucht for p in leistung.positionen} == {
            Decimal('0.4'), Decimal('0.7')}
        assert leistung.kalkuliert is None
        assert leistung.abweichung is None

    def test_abweichung_nur_ueber_kalkulierte_positionen(self, anlegen):
        """Geplant 20 m² zu 0,32 = 6:24 Std, gebraucht 8 Std: +25 %. Die nicht
        kalkulierte Position ändert daran nichts."""
        anlegen('001', menge='20', stunden=8, plan='0.32')
        anlegen('002', menge='10', stunden=7)

        leistung, = leistungen()

        assert leistung.kalkuliert == Decimal('0.32')
        assert leistung.abweichung == 25
        assert leistung.gebraucht == Decimal('0.5')

    def test_weniger_gebraucht(self, anlegen):
        anlegen('001', menge='10', stunden=3, plan='0.4')

        assert leistungen()[0].abweichung == -25

    def test_abgerechnete_menge_geht_vor(self, anlegen):
        """Beauftragt 20 m², abgerechnet 16 m²: 8 Std sind 0,5 Std/m², geplant
        sind 16 mal 0,25 Std."""
        position = anlegen('001', menge='20', stunden=8, plan='0.25')
        rechnung = Beleg.objects.create(
            typ=BelegTyp.RECHNUNG, rechnungsart='normal',
            status=BelegStatus.FESTGESCHRIEBEN, nummer='RE-2026-0001',
            projekt=position.beleg.projekt)
        Belegposition.objects.bulk_create([Belegposition(
            beleg=rechnung, position='10', bezeichnung='Dachdämmung',
            menge=Decimal('16'), einheit='MTK', einzelpreis=Decimal('48.50'),
            auftragsposition=position)])

        leistung, = leistungen()

        assert leistung.menge == Decimal('16')
        assert leistung.gebraucht == Decimal('0.5')
        assert leistung.abweichung == 100

    def test_nicht_enthalten(self, anlegen):
        """Laufende Projekte, Positionen in Stunden und ohne Menge."""
        anlegen('001', menge='20', stunden=2, abgeschlossen=False)
        anlegen('002', menge='20', stunden=2, einheit='HUR')
        anlegen('003', menge='0', stunden=2)

        assert leistungen() == []

    def test_einheiten_getrennt_und_nach_stunden_sortiert(self, anlegen):
        anlegen('001', menge='20', stunden=2)
        anlegen('002', menge='1', stunden=5, einheit='LS')

        assert [z.einheit for z in leistungen()] == ['LS', 'MTK']

    def test_suche_und_auftragsdatum(self, anlegen):
        anlegen('001', menge='20', stunden=2, belegdatum=date(2021, 3, 1))
        anlegen('002', menge='4', stunden=2, bezeichnung='Fenster setzen',
                einheit='C62')

        assert [z.bezeichnung for z in leistungen(suche='setz fenster')] == [
            'Fenster setzen']
        assert [z.bezeichnung for z in leistungen(seit=date(2024, 1, 1))] == [
            'Fenster setzen']

    def test_abfragen_unabhaengig_von_der_zahl_der_positionen(self, anlegen):
        def abfragen():
            with CaptureQueriesContext(connection) as gezaehlt:
                for leistung in leistungen():
                    assert leistung.abweichung is not None
            return len(gezaehlt)

        anlegen('001', menge='20', stunden=2, plan='0.1')
        wenige = abfragen()
        for nummer in range(2, 6):
            anlegen(f'00{nummer}', menge='20', stunden=2, plan='0.1',
                    bezeichnung=f'Leistung {nummer}')

        assert abfragen() == wenige


class TestZeitraum:

    @pytest.mark.parametrize(('wert', 'erwartet'), [
        ('3', ('3', date(2025, 2, 28))),
        ('', ('', None)),
        ('99', ('', None)),
    ])
    def test_beginn(self, monkeypatch, wert, erwartet):
        """Auch am 29. Februar."""
        monkeypatch.setattr(timezone, 'localdate', lambda: date(2028, 2, 29))

        assert _zeitraum(wert) == erwartet


class TestSeite:

    def test_zeigt_leistung_und_auftrag(self, als_leitung, anlegen):
        position = anlegen('001', menge='20', stunden=8, plan='0.32')

        antwort = als_leitung.get(SEITE)

        assert [z.bezeichnung for z in antwort.context['leistungen']] == [
            'Dachdämmung']
        seite = antwort.content.decode()
        assert reverse('auftragsakte', args=[position.beleg_id]) in seite
        assert '0,4 Std/m²' in seite

    def test_nur_mit_recht_auf_kalkulationen(self, client, person):
        person.is_staff = True
        person.save()
        client.force_login(person)

        assert client.get(SEITE).status_code == 403

    def test_verweis_in_der_kalkulation(self, als_leitung, anlegen):
        """Die Kalkulation derselben Leistung in einem laufenden Auftrag zeigt
        den Wert aus dem abgeschlossenen."""
        anlegen('001', menge='20', stunden=8)
        neu = anlegen('002', menge='50', stunden=0, plan='0.3',
                      abgeschlossen=False)
        fremd = anlegen('003', menge='50', stunden=0, plan='0.3',
                        bezeichnung='Dachdämmung innen', abgeschlossen=False)

        def verweise(position):
            return als_leitung.get(reverse(
                'admin:faktura_positionskalkulation_change',
                args=[position.kalkulation.pk])).context['verweise']

        (text, url), = verweise(neu)
        assert '0,4 Std/m²' in text
        assert als_leitung.get(url).context['leistungen'][0].menge == 20
        assert verweise(fremd) == []
