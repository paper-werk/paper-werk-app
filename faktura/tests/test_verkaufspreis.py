"""Verkaufspreis im Leistungskatalog (R-199) und die Migration dorthin.

Die Regel steht zweimal: als berechnete Spalte in der Datenbank und in Python
für noch nicht gespeicherte Werte. Beide werden hier gegen von Hand
gerechnete Beträge und gegeneinander geprüft.
"""

import random
from decimal import Decimal as D

import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError, connection, transaction
from django.db.migrations.executor import MigrationExecutor

from faktura.models import Katalogposition, Kontakt
from faktura.models.katalog import verkaufspreis


def _position(**felder):
    return Katalogposition(bezeichnung='Artikel', kontierbar=False, **felder)


@pytest.fixture
def lieferant(db):
    return Kontakt.anlegen(nummer='K-7000', name='Baustoffe Beispiel GmbH',
                           ist_lieferant=True)


@pytest.mark.parametrize('ek, aufschlag, fest, erwartet', [
    # Fester VK vor der Berechnung, auch 0,00.
    ('10', '20', '13.50', '13.50'),
    ('10', '20', '0', '0.00'),
    (None, None, '65', '65.00'),
    (None, None, '-50', '-50.00'),
    # EK plus Aufschlag.
    ('10', '20', None, '12.00'),
    ('10', '0', None, '10.00'),
    ('0.0328', '20', None, '0.04'),
    ('3.1317', '12.5', None, '3.52'),
    ('100', '0.123456', None, '100.12'),
    # Nur EK.
    ('10', None, None, '10.00'),
    # Rundung auf der Grenze: kaufmännisch, nicht zur geraden Zahl.
    ('0.0050', None, None, '0.01'),
    ('0.1250', None, None, '0.13'),
    ('0.1250', '0', None, '0.13'),
    ('0.1249', None, None, '0.12'),
    ('0.1000', '25', None, '0.13'),
    # Ein Aufschlag allein ergibt keinen Preis.
    (None, '20', None, None),
    (None, None, None, None),
])
def test_preisregel(db, ek, aufschlag, fest, erwartet):
    werte = {'einkaufspreis': ek and D(ek), 'aufschlag': aufschlag and D(aufschlag),
             'fester_preis': fest and D(fest)}
    erwartet = erwartet and D(erwartet)

    position = _position(**werte)
    position.save()

    assert verkaufspreis(**werte) == erwartet
    assert position.einzelpreis == erwartet
    assert Katalogposition.objects.get().einzelpreis == erwartet


def test_datenbank_und_python_rechnen_gleich(db):
    zufall = random.Random(199)
    Katalogposition.objects.bulk_create(
        _position(
            einkaufspreis=D(zufall.randint(0, 10 ** zufall.randint(1, 12))) / 10000,
            aufschlag=zufall.choice([
                None, D('0'), D('20'), D(zufall.randint(0, 10**8)) / 10**6]))
        for _ in range(2000))

    for p in Katalogposition.objects.all():
        assert p.einzelpreis == verkaufspreis(
            fester_preis=p.fester_preis, einkaufspreis=p.einkaufspreis,
            aufschlag=p.aufschlag), (p.einkaufspreis, p.aufschlag)


def test_neuer_einkaufspreis_aendert_nur_den_berechneten(db):
    berechnet = _position(einkaufspreis=D('10'), aufschlag=D('20'))
    fest = _position(einkaufspreis=D('10'), aufschlag=D('20'),
                     fester_preis=D('13.50'))
    for position in (berechnet, fest):
        position.save()
        position.einkaufspreis = D('11')
        position.save()

    assert berechnet.einzelpreis == D('13.20')
    assert fest.einzelpreis == D('13.50')


def test_einzelpreis_laesst_sich_nicht_setzen():
    """Django verwürfe den Wert ohne Meldung."""
    with pytest.raises(TypeError):
        _position(einzelpreis=D('95'))


def test_zu_grosser_preis_ist_ein_formularfehler(db):
    with pytest.raises(ValidationError):
        _position(einkaufspreis=D('9999999999'), aufschlag=D('50')).full_clean()


class TestPreisFuerDieErfassung:

    def test_ohne_preis_nicht_in_der_erfassung(self, db):
        with pytest.raises(ValidationError):
            Katalogposition(bezeichnung='Montage', kontierbar=True).full_clean()

    def test_der_einkaufspreis_reicht(self, db):
        Katalogposition(bezeichnung='Montage', kontierbar=True,
                        einkaufspreis=D('10')).full_clean()

    def test_ausserhalb_der_erfassung_ohne_preis(self, db):
        _position().full_clean()


class TestSchluesselDesArtikels:

    def test_gleiche_nummer_bei_gleicher_packung_nicht(self, lieferant):
        _position(lieferant=lieferant, fremdschluessel='4711').save()

        doppelt = _position(lieferant=lieferant, fremdschluessel='4711')
        with pytest.raises(ValidationError):
            doppelt.full_clean()
        with pytest.raises(IntegrityError), transaction.atomic():
            doppelt.save()

    def test_je_packung_ein_artikel(self, lieferant):
        for packung in ('MP', 'MW'):
            artikel = _position(lieferant=lieferant, fremdschluessel='4711',
                                verpackungseinheit=packung)
            artikel.full_clean()
            artikel.save()

    def test_eigene_leistungen_beruehrt_er_nicht(self, db):
        """Der Fremdschlüssel eigener Leistungen war nie eindeutig."""
        for _ in range(2):
            position = _position(fremdschluessel='4711')
            position.full_clean()
            position.save()


def test_migration_erhaelt_jeden_preis(db):
    """Bestehende Preise werden feste VK; geltender Preis und alle übrigen
    Werte bleiben, auch auf dem Rückweg."""
    vorher = [('faktura', '0074_einheiten_gebraeuchlich')]
    nachher = [('faktura', '0075_preislisten')]
    preise = [D('0.00'), D('0.01'), D('85.00'), D('-50.00'), D('1250.55'),
              D('9999999999.99')]

    try:
        alt = MigrationExecutor(connection).migrate(vorher).apps.get_model(
            'faktura', 'Katalogposition')
        for i, preis in enumerate(preise):
            alt.objects.create(nummer=f'L-{i}', bezeichnung=f'Leistung {i}',
                               einzelpreis=preis, fremdschluessel='P-1')
        bestand = list(alt.objects.order_by('pk').values(
            'pk', 'nummer', 'bezeichnung', 'langtext', 'einheit',
            'einzelpreis', 'steuersatz', 'kontierbar', 'fremdschluessel'))

        neu = MigrationExecutor(connection).migrate(nachher).apps.get_model(
            'faktura', 'Katalogposition')
        assert list(neu.objects.order_by('pk').values(*bestand[0])) == bestand
        for position in neu.objects.all():
            assert position.fester_preis == position.einzelpreis
            assert position.einkaufspreis is None
            assert position.aktualisiert_am is None

        zurueck = MigrationExecutor(connection).migrate(vorher).apps.get_model(
            'faktura', 'Katalogposition')
        assert list(zurueck.objects.order_by('pk').values(*bestand[0])) == bestand
    finally:
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())
