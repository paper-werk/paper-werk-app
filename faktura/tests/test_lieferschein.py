"""Lieferschein ohne Preis und Steuersatz, und seine Stellung in der
Belegfolge (``services.UMWANDLUNGEN``)."""

import datetime
from decimal import Decimal
from importlib import import_module

import pytest
from django.apps import apps
from django.db import IntegrityError, transaction
from django.urls import reverse

from faktura import services
from faktura.api.serializers import BelegpositionSerializer
from faktura.models import (
    Beleg,
    Belegposition,
    BelegTyp,
    PreisFehlt,
    Rechnungsart,
    Zeilenart,
)
from faktura.tests.hilfen import kunde_oder_projekt

pytestmark = pytest.mark.django_db

TAG = datetime.date(2026, 9, 1)


def _beleg(kunde, typ, **felder):
    beleg = services.beleg_anlegen(
        **kunde_oder_projekt(kunde, felder.get('rechnungsart')), typ=typ,
        **felder)
    services.position_hinzufuegen(
        beleg=beleg, bezeichnung='Balken', menge=Decimal('4'),
        einzelpreis=Decimal('25.00'), steuersatz='19.00', einheit='MTR')
    services.position_hinzufuegen(
        beleg=beleg, bezeichnung='Nebenkosten', menge=Decimal('1'),
        einzelpreis=Decimal('0'), steuersatz='19.00',
        zeilenart=Zeilenart.ZUSCHLAG, zuschlag_prozent=Decimal('3'))
    return beleg


def _rechnung(kunde, rechnungsart=Rechnungsart.NORMAL):
    return services.beleg_festschreiben(beleg_id=_beleg(
        kunde, BelegTyp.RECHNUNG, rechnungsart=rechnungsart,
        leistungsdatum=TAG, leistungsdatum_bis=TAG + datetime.timedelta(days=3),
        kopftext='wir berechnen Ihnen', fusstext='zahlbar sofort').pk)


def _nur_ware(beleg):
    (position,) = beleg.positionen.all()
    assert (position.bezeichnung, position.menge, position.einheit) == (
        'Balken', Decimal('4'), 'MTR')
    assert (position.einzelpreis, position.steuersatz) == (None, '')


class TestPositionen:

    def test_service_speichert_keinen_preis(self, kunde):
        beleg = services.beleg_anlegen(kunde=kunde, typ=BelegTyp.LIEFERSCHEIN)
        mit = services.position_hinzufuegen(
            beleg=beleg, bezeichnung='Ware', menge=Decimal('1'),
            einzelpreis=Decimal('9.99'), steuersatz='19.00')
        ohne = services.position_hinzufuegen(
            beleg=beleg, bezeichnung='Ware', menge=Decimal('1'))

        for position in (mit, ohne):
            position.refresh_from_db()
            assert (position.einzelpreis, position.steuersatz) == (None, '')

    def test_auch_ein_titel_nicht(self, kunde):
        beleg = services.beleg_anlegen(kunde=kunde, typ=BelegTyp.LIEFERSCHEIN)
        titel = services.position_hinzufuegen(
            beleg=beleg, bezeichnung='Dach', menge=Decimal('0'),
            zeilenart=Zeilenart.TITEL, steuersatz='19.00')

        titel.refresh_from_db()
        assert (titel.einzelpreis, titel.steuersatz) == (None, '')

    @pytest.mark.parametrize('felder', [
        {}, {'einzelpreis': Decimal('1.00')}, {'steuersatz': '19.00'}])
    def test_ein_wertbeleg_verlangt_beide(self, kunde, felder):
        beleg = services.beleg_anlegen(kunde=kunde, typ=BelegTyp.RECHNUNG)

        with pytest.raises(PreisFehlt):
            services.position_hinzufuegen(
                beleg=beleg, bezeichnung='Ware', menge=Decimal('1'), **felder)

    @pytest.mark.parametrize('felder', [
        {'einzelpreis': None}, {'steuersatz': ''}])
    def test_die_datenbank_verlangt_beide_oder_keinen(self, kunde, felder):
        """Auch ohne ``save()``."""
        beleg = _beleg(kunde, BelegTyp.RECHNUNG)

        with pytest.raises(IntegrityError), transaction.atomic():
            beleg.positionen.update(**felder)

    def test_summe_ist_null(self, kunde):
        beleg = services.beleg_anlegen(kunde=kunde, typ=BelegTyp.LIEFERSCHEIN)
        position = services.position_hinzufuegen(
            beleg=beleg, bezeichnung='Ware', menge=Decimal('2'))
        rechnung = _beleg(kunde, BelegTyp.RECHNUNG)

        assert services.belegsummen(beleg).brutto == 0
        # 100,00 + 3 % = 103,00 netto, 19 % = 19,57.
        assert services.bruttosummen(Beleg.objects.all()) == {
            rechnung.pk: Decimal('122.57')}
        daten = BelegpositionSerializer(position).data
        assert (daten['einzelpreis'], daten['steuersatz'], daten['summe']) == (
            None, None, None)


class TestBelegfolge:

    @pytest.mark.parametrize('typ', [BelegTyp.ANGEBOT, BelegTyp.AUFTRAG])
    def test_aus_angebot_und_auftrag(self, kunde, typ):
        original = services.beleg_festschreiben(beleg_id=_beleg(kunde, typ).pk)

        _nur_ware(services.beleg_umwandeln(
            beleg_id=original.pk, neuer_typ=BelegTyp.LIEFERSCHEIN))

    def test_aus_der_rechnung(self, kunde):
        rechnung = _rechnung(kunde)

        lieferschein = services.beleg_umwandeln(
            beleg_id=rechnung.pk, neuer_typ=BelegTyp.LIEFERSCHEIN)

        _nur_ware(lieferschein)
        lieferschein.refresh_from_db()
        assert lieferschein.vorgaenger_id == rechnung.pk
        assert lieferschein.leistungsdatum == TAG + datetime.timedelta(days=3)
        assert lieferschein.leistungsdatum_bis is None
        assert lieferschein.steuerliches_leistungsdatum is None
        assert (lieferschein.kopftext, lieferschein.fusstext) == ('', '')

    def test_aus_der_schlussrechnung_ohne_abgesetzte_abschlaege(self, kunde):
        entwurf = _beleg(kunde, BelegTyp.RECHNUNG,
                         rechnungsart=Rechnungsart.SCHLUSS, leistungsdatum=TAG)
        services.position_hinzufuegen(
            beleg=entwurf, bezeichnung='Abschlag', menge=Decimal('1'),
            einzelpreis=Decimal('-50.00'), steuersatz='19.00', ist_abzug=True)
        services.position_hinzufuegen(
            beleg=entwurf, bezeichnung='nicht bezahlt', menge=Decimal('1'),
            einzelpreis=Decimal('10.00'), steuersatz='19.00',
            ist_abschlagsrest=True)
        rechnung = services.beleg_festschreiben(beleg_id=entwurf.pk)

        _nur_ware(services.beleg_umwandeln(
            beleg_id=rechnung.pk, neuer_typ=BelegTyp.LIEFERSCHEIN))

    def test_nicht_aus_dem_abschlag(self, kunde):
        abschlag = _rechnung(kunde, Rechnungsart.ABSCHLAG)

        with pytest.raises(services.FalscherStatus):
            services.beleg_umwandeln(beleg_id=abschlag.pk,
                                     neuer_typ=BelegTyp.LIEFERSCHEIN)

    def test_keine_rechnung_aus_dem_lieferschein(self, kunde):
        entwurf = services.beleg_anlegen(kunde=kunde, typ=BelegTyp.LIEFERSCHEIN)
        services.position_hinzufuegen(
            beleg=entwurf, bezeichnung='Ware', menge=Decimal('1'))
        lieferschein = services.beleg_festschreiben(beleg_id=entwurf.pk)

        with pytest.raises(services.FalscherStatus):
            services.beleg_umwandeln(beleg_id=lieferschein.pk,
                                     neuer_typ=BelegTyp.RECHNUNG)


class TestKnopf:

    def test_an_der_rechnung(self, buero, kunde):
        rechnung = _rechnung(kunde)
        url = reverse('admin:faktura_rechnung_detail_in_lieferschein',
                      args=[rechnung.pk])
        maske = buero.get(reverse('admin:faktura_rechnung_change',
                                  args=[rechnung.pk])).content.decode()
        assert url in maske

        antwort = buero.post(url, {'_form_submitted': 'on'})

        neu = Beleg.objects.get(typ=BelegTyp.LIEFERSCHEIN)
        ziel = reverse('admin:faktura_lieferschein_change', args=[neu.pk])
        assert antwort['Location'] == ziel
        assert buero.get(ziel).status_code == 200

    def test_nicht_am_abschlag(self, buero, kunde):
        abschlag = _rechnung(kunde, Rechnungsart.ABSCHLAG)

        maske = buero.get(reverse('admin:faktura_abschlagsrechnung_change',
                                  args=[abschlag.pk])).content.decode()

        assert 'in-lieferschein' not in maske


def test_migration_leert_nur_lieferscheine(kunde):
    migration = import_module('faktura.migrations.0075_positionen_ohne_preis')
    beleg = services.beleg_anlegen(kunde=kunde, typ=BelegTyp.LIEFERSCHEIN)
    liefer = services.position_hinzufuegen(
        beleg=beleg, bezeichnung='Ware', menge=Decimal('1'))
    Belegposition.objects.filter(pk=liefer.pk).update(
        einzelpreis=Decimal('10000.00'), steuersatz='19.00')
    rechnung = _beleg(kunde, BelegTyp.RECHNUNG)
    vorher = services.belegsummen(rechnung)

    migration.leeren(apps, None)

    liefer.refresh_from_db()
    assert (liefer.einzelpreis, liefer.steuersatz) == (None, '')
    assert services.belegsummen(rechnung) == vorher

    migration.null_setzen(apps, None)
    liefer.refresh_from_db()
    assert (liefer.einzelpreis, liefer.steuersatz) == (Decimal('0.00'), '0.00')


class TestSteuersatzInDerMaske:

    def test_wertbeleg_verlangt_den_steuersatz(self, verwaltung, kunde):
        """Regression: Seit ``steuersatz`` leer sein darf, war das Formularfeld
        optional; der Fehler kam vom Constraint und stand nicht am Feld."""
        zeile = {'id': '', 'beleg': '', 'katalog': '', 'position': '10',
                 'zeilenart': 'leistung', 'bezeichnung': 'Balken',
                 'menge': '1', 'einheit': 'C62', 'einzelpreis': '5.00',
                 'steuersatz': ''}
        antwort = verwaltung.post(reverse('admin:faktura_angebot_add'), {
            'kunde': kunde.pk, 'projekt': '', 'betreff': 'Dach',
            'empfaenger': 'Muster GmbH', 'zahlungsziel_tage': '14',
            'positionen-TOTAL_FORMS': '1', 'positionen-INITIAL_FORMS': '0',
            'positionen-MIN_NUM_FORMS': '0',
            'positionen-MAX_NUM_FORMS': '1000',
            **{f'positionen-0-{k}': v for k, v in zeile.items()}})

        assert antwort.status_code == 200
        formset = antwort.context['inline_admin_formsets'][0].formset
        assert 'steuersatz' in formset.forms[0].errors
        assert not Beleg.objects.exists()
