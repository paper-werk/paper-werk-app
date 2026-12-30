"""Übernahme erfasster Leistung: nichts doppelt, nichts zu niedrig.
Sollwerte von Hand gerechnet, netto."""

from datetime import date, time
from decimal import Decimal as D

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse

from erfassung.models import Eingangsrechnung, Erfassungszeile, Fremdleistung
from erfassung.services import in_rechnung_uebernehmen, zeile_erfassen
from faktura import services
from faktura.models import (
    BelegTyp,
    Firma,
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
