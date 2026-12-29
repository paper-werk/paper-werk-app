"""Zwei gleichzeitige Aufrufe berechnen dieselbe Leistung nur einmal und
verbuchen dieselbe Zahlung nur einmal, etwa nach einem Doppelklick."""

import threading
from datetime import date, time
from decimal import Decimal

import pytest
from django.db import connection

from erfassung.models import Eingangsrechnung, Erfassungszeile
from erfassung.services import abrechnen, eingang
from erfassung.services.fehler import ErfassungError, RechnungBereitsErfasst
from erfassung.tests.test_erechnung import cii
from faktura.models import (
    Belegposition,
    BelegStatus,
    BelegTyp,
    Kontakt,
    Zahlungszuordnung,
)
from faktura.services import FakturaError, beleg_anlegen, zahlungen


def gleichzeitig(aufgabe, anzahl=2):
    """Führt ``aufgabe`` in ``anzahl`` Threads aus; gibt die Fehler zurück."""
    fehler = []

    def lauf():
        try:
            aufgabe()
        except (ErfassungError, FakturaError) as e:
            fehler.append(e)
        finally:
            connection.close()

    faeden = [threading.Thread(target=lauf) for _ in range(anzahl)]
    for faden in faeden:
        faden.start()
    for faden in faeden:
        faden.join(20)
    return fehler


def treffpunkt(monkeypatch, ziel, name):
    """Hält jeden Aufruf von ``ziel.name`` nach der Prüfung an, bis der zweite
    Thread dort ist, höchstens 2 s (er wartet dann an einem Lock)."""
    barriere = threading.Barrier(2)
    original = getattr(ziel, name)

    def mit_halt(*args, **kwargs):
        ergebnis = original(*args, **kwargs)
        try:
            barriere.wait(2)
        except threading.BrokenBarrierError:
            pass
        return ergebnis

    monkeypatch.setattr(ziel, name, mit_halt)


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize('in_vorhandene', [False, True])
def test_leistung_steht_nur_auf_einer_rechnung(
        projekt, zeitleistung, mitarbeiter, monkeypatch, in_vorhandene):
    zeile = Erfassungszeile.objects.create(
        projekt=projekt, leistung=zeitleistung, benutzer=mitarbeiter,
        datum=date(2026, 12, 1), von=time(8), bis=time(12))
    beleg = (beleg_anlegen(projekt=projekt, typ=BelegTyp.RECHNUNG)
             if in_vorhandene else None)
    treffpunkt(monkeypatch, abrechnen, 'abrechnungsvorschau')

    fehler = gleichzeitig(lambda: abrechnen.in_rechnung_uebernehmen(
        zeilen=Erfassungszeile.objects.filter(pk=zeile.pk), beleg=beleg))

    mengen = list(Belegposition.objects.filter(
        beleg__typ=BelegTyp.RECHNUNG).values_list('menge', flat=True))
    assert mengen == [Decimal('4')], f'{mengen}, Fehler: {fehler}'


@pytest.mark.django_db(transaction=True)
def test_zahlung_wird_nur_einmal_verbucht(
        festgeschriebene_position, monkeypatch):
    beleg = festgeschriebene_position.beleg
    assert beleg.status == BelegStatus.FESTGESCHRIEBEN
    offen = zahlungen.offener_betrag(beleg)
    assert offen > 0
    treffpunkt(monkeypatch, Zahlungszuordnung, 'full_clean')

    fehler = gleichzeitig(lambda: zahlungen.zahlung_verbuchen(
        beleg_id=beleg.pk, datum=date(2026, 12, 1), betrag=offen))

    betraege = list(Zahlungszuordnung.objects.values_list('betrag', flat=True))
    assert betraege == [offen], f'{betraege}, Fehler: {fehler}'


@pytest.mark.django_db(transaction=True)
def test_erechnung_eines_neuen_lieferanten_entsteht_einmal(monkeypatch):
    treffpunkt(monkeypatch, eingang, '_lieferant_fuer_uebertrag')

    fehler = gleichzeitig(
        lambda: eingang.eingangsrechnung_aus_xml(daten=cii()))

    assert [type(f) for f in fehler] == [RechnungBereitsErfasst]
    assert Eingangsrechnung.objects.count() == 1
    assert Kontakt.objects.filter(ist_lieferant=True).count() == 1
