"""Zuordnung zu einem wieder geöffneten Auftrag in den Masken der Erfassung.

Regression: Die Auswahl bot die gespeicherte Auftragsposition nicht mehr an,
und Sichern löschte die Zuordnung.
"""

from datetime import date, time
from decimal import Decimal

import pytest
from django.urls import reverse

from erfassung.models import Eingangsrechnung, Erfassungszeile, Fremdleistung
from faktura import services
from faktura.models import BelegTyp, Kontakt
from faktura.tests.test_bezug_auf_geoeffneten_auftrag import _formular

pytestmark = pytest.mark.django_db


@pytest.fixture
def position(projekt):
    """Position eines festgeschriebenen Auftrags, in Stunden."""
    auftrag = services.beleg_anlegen(projekt=projekt, typ=BelegTyp.AUFTRAG)
    position = services.position_hinzufuegen(
        beleg=auftrag, bezeichnung='Montage', menge=Decimal('40'),
        einheit='HUR', einzelpreis=Decimal('68.00'), steuersatz='19.00')
    services.beleg_festschreiben(beleg_id=auftrag.pk)
    return position


@pytest.fixture
def fremdleistung(projekt, position):
    rechnung = Eingangsrechnung.objects.create(
        lieferant=Kontakt.objects.create(
            ist_kunde=False, ist_lieferant=True, name='ISARTAL'),
        nummer='AL-1', datum=date(2026, 8, 1), betrag_netto=Decimal('96.00'))
    return Fremdleistung.objects.create(
        rechnung=rechnung, projekt=projekt, auftragsposition=position,
        bezeichnung='Montagehilfe', menge=Decimal('2'), einheit='HUR',
        einkaufspreis=Decimal('48.00'))


@pytest.fixture
def zeile(projekt, position, kollege):
    return Erfassungszeile.objects.create(
        benutzer=kollege, projekt=projekt, auftragsposition=position,
        datum=date(2026, 8, 1), von=time(8), bis=time(10))


def _sichern(client, adresse, **aenderung):
    daten = _formular(client.get(adresse).content.decode())
    return client.post(adresse, {**daten, **aenderung, '_save': 'Sichern'})


@pytest.mark.parametrize('maske', ['eingangsrechnung', 'fremdleistung',
                                   'erfassungszeile'])
def test_zuordnung_bleibt_beim_sichern(
        admin_client, position, fremdleistung, zeile, maske):
    services.beleg_wiedereroeffnen(beleg_id=position.beleg_id)
    datensatz = {'eingangsrechnung': fremdleistung.rechnung,
                 'fremdleistung': fremdleistung,
                 'erfassungszeile': zeile}[maske]
    adresse = reverse(f'admin:erfassung_{maske}_change', args=[datensatz.pk])

    antwort = _sichern(admin_client, adresse)

    assert antwort.status_code == 302, 'Das Formular kam mit Fehlern zurück'
    for eintrag in (fremdleistung, zeile):
        eintrag.refresh_from_db()
        assert eintrag.auftragsposition == position


def test_keine_neue_zuordnung_zum_geoeffneten_auftrag(
        admin_client, projekt, position, fremdleistung):
    ohne = Fremdleistung.objects.create(
        rechnung=fremdleistung.rechnung, projekt=projekt,
        bezeichnung='Anfahrt', menge=Decimal('1'),
        einkaufspreis=Decimal('10.00'))
    services.beleg_wiedereroeffnen(beleg_id=position.beleg_id)

    antwort = _sichern(
        admin_client,
        reverse('admin:erfassung_fremdleistung_change', args=[ohne.pk]),
        auftragsposition=str(position.pk))

    assert antwort.status_code == 200
    ohne.refresh_from_db()
    assert ohne.auftragsposition is None


def test_zuordnung_laesst_sich_entfernen(admin_client, position,
                                         fremdleistung):
    services.beleg_wiedereroeffnen(beleg_id=position.beleg_id)

    _sichern(admin_client, reverse('admin:erfassung_fremdleistung_change',
                                   args=[fremdleistung.pk]),
             auftragsposition='')

    fremdleistung.refresh_from_db()
    assert fremdleistung.auftragsposition is None
