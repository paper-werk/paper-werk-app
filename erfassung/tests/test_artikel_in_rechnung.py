"""Lieferant und Artikelnummer bei der Übernahme erbrachter Leistung in eine
Rechnung."""

from datetime import date
from decimal import Decimal as D

import pytest
from django.utils import timezone

from erfassung import services
from erfassung.models import Eingangsrechnung, Erfassungszeile, Fremdleistung
from faktura.models import (
    Beleg,
    Belegposition,
    BelegStatus,
    BelegTyp,
    Katalogposition,
    Kontakt,
)

pytestmark = pytest.mark.django_db


@pytest.fixture
def lieferant():
    return Kontakt.objects.create(name='Baustoffe Beispiel GmbH',
                                  ist_lieferant=True)


@pytest.fixture
def auftragsposition(projekt, lieferant):
    auftrag = Beleg.objects.create(
        typ=BelegTyp.AUFTRAG, status=BelegStatus.FESTGESCHRIEBEN,
        nummer='AU-1', projekt=projekt)
    return Belegposition.objects.bulk_create([Belegposition(
        beleg=auftrag, position='10', bezeichnung='Balkenschuh',
        menge=D(40), einheit='C62', einzelpreis=D(65), steuersatz='19.00',
        fremdschluessel='4711', lieferant=lieferant)])[0]


def _erfasst(projekt, mitarbeiter, **grundlage):
    return Erfassungszeile.objects.create(
        datum=timezone.localdate(), projekt=projekt, benutzer=mitarbeiter,
        menge=D(3), beschreibung='Montage', **grundlage)


def _fremd(projekt, lieferant, nummer='1', **felder):
    rechnung = Eingangsrechnung.objects.create(
        lieferant=lieferant, nummer=nummer, datum=date(2026, 10, 1),
        betrag_netto=D(100))
    vorgabe = {'bezeichnung': 'Winkel', 'einheit': 'C62', 'menge': D(1),
               'einkaufspreis': D(10), 'fremdschluessel': '4712'}
    return Fremdleistung.objects.create(rechnung=rechnung, projekt=projekt,
                                        **vorgabe | felder)


def _bezug(zeilen=(), fremd=()):
    beleg, _ = services.in_rechnung_uebernehmen(
        zeilen=Erfassungszeile.objects.filter(pk__in=[z.pk for z in zeilen]),
        fremdleistungen=Fremdleistung.objects.filter(
            pk__in=[f.pk for f in fremd]))
    position = beleg.positionen.get()
    return position.lieferant, position.fremdschluessel


def test_erfasst_auf_die_auftragsposition(projekt, mitarbeiter, lieferant,
                                          auftragsposition):
    zeile = _erfasst(projekt, mitarbeiter, auftragsposition=auftragsposition)
    assert _bezug([zeile]) == (lieferant, '4711')


def test_erfasst_auf_den_katalog(projekt, mitarbeiter, lieferant):
    artikel = Katalogposition.objects.create(
        bezeichnung='Balkenschuh', lieferant=lieferant, fremdschluessel='4711',
        einkaufspreis=D(10))
    zeile = _erfasst(projekt, mitarbeiter, leistung=artikel)
    assert _bezug([zeile]) == (lieferant, '4711')


def test_fremdleistung_zum_auftragspreis(projekt, lieferant,
                                         auftragsposition):
    anderer = Kontakt.objects.create(name='Anderer', ist_lieferant=True)
    fremd = _fremd(projekt, anderer, auftragsposition=auftragsposition)
    assert _bezug(fremd=[fremd]) == (lieferant, '4711')


def test_fremdleistung_wie_geliefert(projekt, lieferant):
    assert _bezug(fremd=[_fremd(projekt, lieferant)]) == (lieferant, '4712')


def test_zusammengefasst_von_zwei_lieferanten(projekt, lieferant):
    """Die Rechnungsposition bleibt eine; ein Lieferant wäre falsch."""
    anderer = Kontakt.objects.create(name='Anderer', ist_lieferant=True)
    fremd = [_fremd(projekt, lieferant), _fremd(projekt, anderer, '2')]
    assert _bezug(fremd=fremd) == (None, '4712')
