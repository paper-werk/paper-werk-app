"""Übernahme erfasster Leistung: nichts doppelt, nichts zu niedrig.
Sollwerte von Hand gerechnet, netto."""

from datetime import date, time
from decimal import Decimal as D

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse

from core import erweiterungen
from erfassung.models import Eingangsrechnung, Erfassungszeile, Fremdleistung
from erfassung.services import in_rechnung_uebernehmen, zeile_erfassen
from faktura import services
from faktura.models import (
    BelegTyp,
    Firma,
    Katalogposition,
    Kontakt,
    Projekt,
    Rechnungsart,
)

pytestmark = pytest.mark.django_db

TAG = date(2026, 11, 2)


@pytest.fixture
def projekt(db):
    Firma.objects.create(
        name='Zimmerei Beispiel GmbH', strasse='Weg 1', plz='84028',
        ort='Landshut', steuernummer='132/218/40391')
    kunde = Kontakt.anlegen(nummer='K-9400', name='Bauherr GmbH',
                            strasse='Am Platz 1', plz='84028', ort='Landshut')
    return Projekt.objects.create(nummer='2026-940', bezeichnung='Halle',
                                  kunde=kunde)


def _position(projekt, menge, einheit, preis):
    auftrag = services.beleg_anlegen(projekt=projekt, typ=BelegTyp.AUFTRAG)
    services.position_hinzufuegen(
        beleg=auftrag, bezeichnung='Materialprobe', menge=D(menge),
        einheit=einheit, einzelpreis=D(preis), steuersatz='19.00')
    services.beleg_festschreiben(beleg_id=auftrag.pk)
    return auftrag.positionen.get()


def _fremdleistung(projekt, menge, einheit, preis, bezug):
    lieferant = Kontakt.objects.create(ist_kunde=False, ist_lieferant=True,
                                       name='Labor')
    rechnung = Eingangsrechnung.objects.create(
        lieferant=lieferant, nummer='L-1', datum=TAG,
        betrag_netto=D(menge) * D(preis))
    return Fremdleistung.objects.create(
        rechnung=rechnung, projekt=projekt, bezeichnung='Probe',
        menge=D(menge), einheit=einheit, einkaufspreis=D(preis),
        auftragsposition=bezug)


class TestAbgerechneteZeileLoeschen:
    """Regression: Nach dem Löschen fehlte die Leistung in der
    Schlussrechnung oder ließ sich ein zweites Mal erfassen."""

    @pytest.fixture
    def zeile(self, projekt):
        person = get_user_model().objects.create_user(username='monteur')
        return zeile_erfassen(
            projekt=projekt, benutzer=person, datum=TAG,
            auftragsposition=_position(projekt, '100', 'HUR', '60'),
            von=time(8), bis=time(16), beschreibung='Montage')

    def test_auf_einem_entwurf_gesperrt(self, zeile, admin_client):
        in_rechnung_uebernehmen(zeilen=Erfassungszeile.objects.all())

        antwort = admin_client.post(reverse(
            'admin:erfassung_erfassungszeile_delete', args=[zeile.pk]),
            {'post': 'yes'})

        assert antwort.status_code == 403
        assert Erfassungszeile.objects.exists()

    def test_als_listenaktion_gesperrt(self, zeile, admin_client):
        in_rechnung_uebernehmen(zeilen=Erfassungszeile.objects.all())

        admin_client.post(
            reverse('admin:erfassung_erfassungszeile_changelist'),
            {'action': 'delete_selected', '_selected_action': [zeile.pk],
             'post': 'yes'})

        assert Erfassungszeile.objects.exists()

    def test_offene_zeile_loeschbar(self, zeile, admin_client):
        admin_client.post(reverse(
            'admin:erfassung_erfassungszeile_delete', args=[zeile.pk]),
            {'post': 'yes'})

        assert not Erfassungszeile.objects.exists()


@pytest.mark.parametrize('einheit, netto', [
    # H87 und C62 sind beide Stück: 10 x 65
    ('H87', '650'), ('C62', '650'),
    # Andere Einheit: zum Einkauf, 10 x 40
    ('KGM', '400'),
])
def test_stueck_ist_stueck(projekt, einheit, netto):
    """Regression: 10 Stk aus einer E-Rechnung (H87) gingen zum
    Einkaufspreis hinaus."""
    bezug = _position(projekt, '40', 'C62', '65')
    fremd = _fremdleistung(projekt, '10', einheit, '40', bezug)

    rechnung = in_rechnung_uebernehmen(
        zeilen=Erfassungszeile.objects.none(),
        fremdleistungen=Fremdleistung.objects.filter(pk=fremd.pk))[0]

    assert services.belegsummen(rechnung).netto == D(netto)


@pytest.mark.parametrize('preis, anzahl', [('40', 0), ('283.50', 1)])
def test_hinweis_unter_einkaufspreis(projekt, preis, anzahl):
    """1 Stk zu 65 verkauft, eingekauft zu 40 oder 283,50."""
    bezug = _position(projekt, '40', 'C62', '65')
    fremd = _fremdleistung(projekt, '1', 'C62', preis, bezug)
    rechnung = in_rechnung_uebernehmen(
        zeilen=Erfassungszeile.objects.none(),
        fremdleistungen=Fremdleistung.objects.filter(pk=fremd.pk))[0]

    assert len(services.rechnungshinweise(rechnung)) == anzahl


@pytest.mark.parametrize('betraege, anzahl', [
    (['6000', '4000'], 0), (['6000', '5000'], 1)])
def test_abschlaege_ueber_dem_auftrag(projekt, betraege, anzahl):
    """Auftrag 10.000, zwei Abschläge."""
    bezug = _position(projekt, '1', 'LS', '10000')
    for betrag in betraege:
        abschlag = services.beleg_anlegen(
            projekt=projekt, typ=BelegTyp.RECHNUNG,
            rechnungsart=Rechnungsart.ABSCHLAG, leistungsdatum=TAG,
            leistungsdatum_bis=TAG)
        services.position_hinzufuegen(
            beleg=abschlag, bezeichnung='Probe', menge=D('1'), einheit='LS',
            einzelpreis=D(betrag), steuersatz='19.00', auftragsposition=bezug)
        hinweise = services.rechnungshinweise(abschlag)
        services.beleg_festschreiben(beleg_id=abschlag.pk)

    assert len(hinweise) == anzahl


class TestErfassteStundenAnDerRechnung:
    """20 Std Montage zu 60 erfasst, 1.200."""

    @pytest.fixture
    def montage(self, projekt):
        leistung = Katalogposition.objects.create(
            bezeichnung='Montage', einheit='HUR', fester_preis=D('60'),
            kontierbar=True)
        person = get_user_model().objects.create_user(username='monteur')
        for tag in (2, 3):
            zeile_erfassen(
                projekt=projekt, benutzer=person, leistung=leistung,
                datum=date(2026, 11, tag), von=time(8), bis=time(18),
                beschreibung='Montage')

    def _beleg(self, projekt, typ, text='Montage'):
        beleg = services.beleg_anlegen(projekt=projekt, typ=typ,
                                       leistungsdatum=TAG)
        services.position_hinzufuegen(
            beleg=beleg, bezeichnung=text, menge=D('20'), einheit='HUR',
            einzelpreis=D('60'), steuersatz='19.00')
        return beleg

    def test_rechnung_aus_dem_angebot(self, projekt, montage):
        """Dieselben Stunden ließen sich danach übernehmen, 2.400."""
        angebot = self._beleg(projekt, BelegTyp.ANGEBOT, 'Montage pauschal')
        services.beleg_festschreiben(beleg_id=angebot.pk)
        rechnung = services.beleg_umwandeln(beleg_id=angebot.pk,
                                            neuer_typ=BelegTyp.RECHNUNG)

        assert services.rechnungshinweise(rechnung) == [
            'Erfasste Leistungen ohne Rechnung: 2']

    @pytest.mark.parametrize('text, anzahl', [('Montage', 1),
                                              ('Reparatur', 0)])
    def test_von_hand(self, projekt, montage, text, anzahl):
        rechnung = self._beleg(projekt, BelegTyp.RECHNUNG, text)

        assert len(services.rechnungshinweise(rechnung)) == anzahl

    def test_uebernommene_still(self, projekt, montage):
        """Eine Zeile übernommen, die andere bleibt für die nächste."""
        rechnung, _ = in_rechnung_uebernehmen(
            zeilen=Erfassungszeile.objects.filter(datum=date(2026, 11, 2)))

        assert services.rechnungshinweise(rechnung) == []

    @pytest.mark.parametrize('art', [Rechnungsart.NORMAL,
                                     Rechnungsart.ABSCHLAG])
    def test_menge_nach_der_uebernahme_gesenkt(self, projekt, montage, art,
                                               admin_client):
        """15 statt 20 Std: 300 weniger, die Zeilen gelten als berechnet."""
        rechnung, _ = in_rechnung_uebernehmen(
            zeilen=Erfassungszeile.objects.all(), rechnungsart=art)
        rechnung.positionen.update(menge=D('15'))

        hinweis, = services.rechnungshinweise(rechnung)

        assert '300,00' in hinweis and hinweis.ist_warnung
        name = ('abschlagsrechnung' if art == Rechnungsart.ABSCHLAG
                else 'rechnung')
        assert '300,00' in admin_client.get(reverse(
            f'admin:faktura_{name}_detail_versenden',
            args=[rechnung.pk])).content.decode()

    def test_sammelrechnung_mit_abschlag(self, projekt, montage):
        """Anzahlung 1.000 im Projekt, Rechnung an den Kunden ohne
        Projekt."""
        anzahlung = services.beleg_anlegen(
            projekt=projekt, typ=BelegTyp.RECHNUNG,
            rechnungsart=Rechnungsart.ABSCHLAG, leistungsdatum=TAG,
            leistungsdatum_bis=TAG)
        services.position_hinzufuegen(
            beleg=anzahlung, bezeichnung='Anzahlung', menge=D('1'),
            einheit='LS', einzelpreis=D('1000'), steuersatz='19.00')
        services.beleg_festschreiben(beleg_id=anzahlung.pk)
        sammel = services.beleg_anlegen(kunde=projekt.kunde,
                                        typ=BelegTyp.RECHNUNG)
        in_rechnung_uebernehmen(zeilen=Erfassungszeile.objects.all(),
                                beleg=sammel)

        hinweis, = services.rechnungshinweise(sammel)
        assert projekt.nummer in hinweis


def test_erfasstes_in_der_auswahl_aus_dem_auftrag(projekt):
    """8 Stunden und 2 zugekaufte, in passender Einheit; ohne Erfassung und
    nach der Übernahme kein Hinweis."""
    person = get_user_model().objects.create_user(username='monteur')
    stunden = _position(projekt, '100', 'HUR', '60')
    leer = _position(projekt, '1', 'LS', '500')
    zeile_erfassen(projekt=projekt, benutzer=person, datum=TAG,
                   auftragsposition=stunden, von=time(8), bis=time(16),
                   beschreibung='Montage')
    _fremdleistung(projekt, '2', 'HUR', '40', stunden)

    hinweise = erweiterungen.offene_erfassung([stunden, leer])

    assert hinweise.keys() == {stunden.pk}
    assert ' 10 ' in hinweise[stunden.pk][0]

    in_rechnung_uebernehmen(zeilen=Erfassungszeile.objects.all(),
                            fremdleistungen=Fremdleistung.objects.all())
    assert erweiterungen.offene_erfassung([stunden, leer]) == {}


def test_option_aus_auftrag_und_erfassung(projekt):
    """8 Stunden aus dem Auftrag und dieselben 8 aus der Erfassung."""
    auftrag = services.beleg_anlegen(projekt=projekt, typ=BelegTyp.AUFTRAG)
    services.position_hinzufuegen(
        beleg=auftrag, bezeichnung='Montage', menge=D('8'), einheit='HUR',
        einzelpreis=D('60'), steuersatz='19.00', optional=True)
    services.beleg_festschreiben(beleg_id=auftrag.pk)
    position = auftrag.positionen.get()
    zeile_erfassen(
        projekt=projekt, datum=TAG, auftragsposition=position,
        benutzer=get_user_model().objects.create_user(username='monteur'),
        von=time(8), bis=time(16), beschreibung='Montage')
    schluss = services.beleg_anlegen(
        projekt=projekt, typ=BelegTyp.RECHNUNG,
        rechnungsart=Rechnungsart.SCHLUSS, leistungsdatum=TAG)
    in_rechnung_uebernehmen(zeilen=Erfassungszeile.objects.all(),
                            beleg=schluss)
    vorher = len(services.schluss_pruefen(schluss).hinweise)

    services.position_hinzufuegen(
        beleg=schluss, bezeichnung='Montage', menge=D('8'), einheit='HUR',
        einzelpreis=D('60'), steuersatz='19.00', auftragsposition=position)

    assert len(services.schluss_pruefen(schluss).hinweise) == vorher + 1


def test_duplizierter_abschlag_wird_genannt(projekt):
    """Regression: Der Hinweis stand nur direkt nach dem Duplizieren."""
    bezug = _position(projekt, '100', 'HUR', '60')
    zeile_erfassen(
        projekt=projekt, datum=TAG, auftragsposition=bezug,
        benutzer=get_user_model().objects.create_user(username='monteur'),
        von=time(8), bis=time(16), beschreibung='Montage')
    erster, _ = in_rechnung_uebernehmen(
        zeilen=Erfassungszeile.objects.all(),
        rechnungsart=Rechnungsart.ABSCHLAG)
    erster.leistungsdatum = erster.leistungsdatum_bis = TAG
    erster.save()
    erster = services.beleg_festschreiben(beleg_id=erster.pk)
    kopie = services.beleg_duplizieren(beleg_id=erster.pk).beleg

    assert any(erster.nummer in h for h in services.rechnungshinweise(kopie))

    kopie.positionen.update(menge=D('5'))
    assert not any(erster.nummer in h
                   for h in services.rechnungshinweise(kopie))
