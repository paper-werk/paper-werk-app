"""Preislisten der Lieferanten: Formate, Rabatt auf Listenpreise (R-210),
Gültigkeit und die Felder am Kontakt."""

import io
from datetime import date, timedelta
from decimal import Decimal as D

import pytest
import tablib
from django.db import IntegrityError
from django.urls import reverse
from django.utils import timezone
from import_export.formats import base_formats

from core import erweiterungen
from faktura import preislisten
from faktura.katalogimport import (
    ArtikelResource,
    Uebersicht,
    vorschau_zeilen,
)
from faktura.models import Firma, Katalogposition, Kontakt, Lieferantenrabatt
from faktura.preislisten import (
    ImportAbgelehnt,
    Preisliste,
    Preiszeile,
    zeilen_ab_kopf,
)
from faktura.tests.admin.hilfen import kundenformular

KOPF = ['Art.', 'Text', 'Liste', 'RG']


def _leser(dataset):
    """Titelzeile, Kopfzeile, Artikel mit Listenpreis und Rabattgruppe."""
    return Preisliste(
        [Preiszeile(nummer=nummer, artikelnummer=werte['Art.'],
                    bezeichnung=werte['Text'], einheit='Stk',
                    listenpreis=werte['Liste'], rabattgruppe=werte['RG'])
         for nummer, werte in zeilen_ab_kopf(dataset, KOPF)],
        gueltig_ab=date(2027, 3, 1))


@pytest.fixture
def testformat(monkeypatch):
    monkeypatch.setitem(
        erweiterungen._PREISLISTENFORMATE, 'muster',
        erweiterungen.Preislistenformat('muster', 'Muster', _leser))


@pytest.fixture
def lieferant(db):
    Firma.objects.create(name='Testbetrieb', aufschlag_vorgabe=D('20'))
    return Kontakt.anlegen(nummer='K-7000', name='Baustoffe Beispiel GmbH',
                           ist_lieferant=True, preislistenformat='muster')


def _original(*zeilen):
    """Titel in Zeile 1, Kopf in Zeile 3, Artikel ab Zeile 4."""
    return tablib.Dataset(['', '', '', ''], KOPF, *zeilen,
                          headers=['Preisliste 2027', None, None, None])


def _vorlage(*zeilen, spalten):
    return tablib.Dataset(*zeilen, headers=[
        'artikelnummer', 'bezeichnung', 'einheit', *spalten])


def _einlesen(lieferant, dataset, **angaben):
    return ArtikelResource(lieferant=lieferant, **angaben).import_data(
        dataset, dry_run=False, rollback_on_validation_errors=True)


def _ok(ergebnis):
    assert not ergebnis.has_errors(), ergebnis.base_errors
    assert not ergebnis.has_validation_errors(), [
        z.error_dict for z in ergebnis.invalid_rows]
    return ergebnis.uebersicht


def _einkaufspreise():
    return dict(Katalogposition.objects.values_list('fremdschluessel',
                                                    'einkaufspreis'))


class TestRabatt:

    @pytest.mark.parametrize('listenpreis, rabatt, erwartet', [
        ('100', '0', '100.0000'),
        ('100', '40', '60.0000'),
        ('12.35', '37.5', '7.7188'),    # 7,71875
        ('0.0333', '10', '0.0300'),     # 0,02997
        ('0.0001', '50', '0.0001'),     # 0,00005
        ('99.99', '100', '0.0000'),
        ('10', '0.000001', '10.0000'),
    ])
    def test_rechnung(self, listenpreis, rabatt, erwartet):
        preis = preislisten.einkaufspreis(D(listenpreis), D(rabatt))
        assert preis == D(erwartet)
        assert preis.as_tuple().exponent == -4

    def test_je_rabattgruppe(self, lieferant):
        for gruppe, satz in (('1', 40), ('A2', 10), ('', 25)):
            lieferant.rabatte.create(rabattgruppe=gruppe, rabatt=satz)
        zahlen = _ok(_einlesen(lieferant, _vorlage(
            ('a', 'A', 'Stk', '100,00', 1.0),
            ('b', 'B', 'Stk', '100,00', ' A2 '),
            ('c', 'C', 'Stk', '100,00', '9'),
            ('d', 'D', 'Stk', '100,00', None),
            spalten=['listenpreis', 'rabattgruppe'])))
        assert _einkaufspreise() == {
            'a': D('60'), 'b': D('90'), 'c': D('75'), 'd': D('75')}
        # Verkaufspreis nach R-199 aus dem Einkaufspreis, nicht aus der Liste.
        assert Katalogposition.objects.get(
            fremdschluessel='a').einzelpreis == D('72.00')
        assert not zahlen.ohne_rabatt

    def test_vorschau_zeigt_listenpreis_und_rabatt(self, lieferant):
        """Der Einkaufspreis steht auf Cent, genau im Tooltip; leere Spalten
        fehlen."""
        lieferant.rabatte.create(rabattgruppe='1', rabatt=30)
        ergebnis = _einlesen(lieferant, _vorlage(
            ('a', 'A', 'Stk', D('38.17'), '1'), ('b', 'B', 'Stk', 50, '2'),
            spalten=['listenpreis', 'rabattgruppe']))
        tabelle = vorschau_zeilen(ergebnis)
        titel = [name for name, _ in tabelle.spalten]
        assert 'VK manuell €' not in titel and 'Langtext' not in titel

        a, b = [dict(zip(titel, werte, strict=True))
                for _, werte in tabelle.zeilen]
        assert a['Listenpreis €'] == ('38,17', True)
        assert a['Rabatt'] == ('30 %', True)
        assert a['EK €'] == ('<span title="26,7190">26,72</span>', True)
        assert (b['Rabatt'][0], b['EK €'][0]) == ('fehlt', '50,00')

        # Unterschied nur in der vierten Stelle: beide Werte genau.
        lieferant.rabatte.update(rabatt=D('30.0002'))
        (_, werte), *_ = vorschau_zeilen(_einlesen(lieferant, _vorlage(
            ('a', 'A', 'Stk', D('38.17'), '1'),
            spalten=['listenpreis', 'rabattgruppe']))).zeilen
        ek = dict(zip(titel, werte, strict=True))['EK €'][0]
        assert '26,7190' in ek and '26,7189' in ek

    def test_ohne_eintrag_gilt_der_listenpreis(self, lieferant):
        lieferant.rabatte.create(rabattgruppe='1', rabatt=40)
        zahlen = _ok(_einlesen(lieferant, _vorlage(
            ('a', 'A', 'Stk', 100, '1'), ('b', 'B', 'Stk', 50, '2'),
            ('c', 'C', 'Stk', 70, '2'),
            spalten=['listenpreis', 'rabattgruppe'])))
        assert _einkaufspreise() == {'a': D('60'), 'b': D('50'), 'c': D('70')}
        assert [(g.name, g.rabatt, g.artikel) for g in zahlen.mit_rabatt] == [
            ('1', D('40'), 1)]
        assert [(g.name, g.artikel) for g in zahlen.ohne_rabatt] == [('2', 2)]
        assert zahlen.artikel_ohne_rabatt == 2

    def test_hinterlegte_null_ist_ein_rabatt(self, lieferant):
        lieferant.rabatte.create(rabattgruppe='1', rabatt=0)
        lieferant.rabatte.create(rabattgruppe='', rabatt=30)
        zahlen = _ok(_einlesen(lieferant, _vorlage(
            ('a', 'A', 'Stk', 100, '1'),
            spalten=['listenpreis', 'rabattgruppe'])))
        assert _einkaufspreise() == {'a': D('100')}
        assert not zahlen.ohne_rabatt

    def test_einkaufspreis_der_datei_geht_vor(self, lieferant):
        lieferant.rabatte.create(rabattgruppe='', rabatt=50)
        zahlen = _ok(_einlesen(lieferant, _vorlage(
            ('a', 'A', 'Stk', 100, 80), ('b', 'B', 'Stk', 100, None),
            spalten=['listenpreis', 'einkaufspreis'])))
        assert _einkaufspreise() == {'a': D('80'), 'b': D('50')}
        assert [g.artikel for g in zahlen.mit_rabatt] == [1]

    def test_rabatte_anderer_lieferanten(self, lieferant):
        Kontakt.anlegen(nummer='K-7001', name='Holzhandel Muster',
                        ist_lieferant=True).rabatte.create(rabatt=50)
        _ok(_einlesen(lieferant, _vorlage(
            ('a', 'A', 'Stk', 100), spalten=['listenpreis'])))
        assert _einkaufspreise() == {'a': D('100')}

    def test_fehler_im_listenpreis(self, lieferant):
        ergebnis = _einlesen(lieferant, _vorlage(
            ('a', 'A', 'Stk', 'auf Anfrage'), ('b', 'B', 'Stk', None),
            spalten=['listenpreis']))
        assert {z.number: set(z.error_dict) for z in ergebnis.invalid_rows
                } == {2: {'listenpreis'}, 3: {'einkaufspreis'}}

    def test_eine_zeile_je_rabattgruppe(self, lieferant):
        lieferant.rabatte.create(rabattgruppe='1', rabatt=40)
        with pytest.raises(IntegrityError):
            lieferant.rabatte.create(rabattgruppe='1', rabatt=30)


class TestFormat:

    def test_originaldatei(self, testformat, lieferant):
        lieferant.rabatte.create(rabattgruppe='1', rabatt=40)
        zahlen = _ok(_einlesen(lieferant, _original(
            ('0047', 'Winkel', 10, '1'), ('', None, '', ''),
            ('0048', 'Platte', 20, '1'))))
        assert _einkaufspreise() == {'0047': D('6'), '0048': D('12')}
        assert zahlen.format == 'Muster'
        assert zahlen.gueltig_ab == date(2027, 3, 1)

    def test_fehler_nennen_die_zeile_der_originaldatei(self, testformat,
                                                       lieferant):
        ergebnis = _einlesen(lieferant, _original(
            ('1', 'Winkel', 10, '1'), ('', '', '', ''),
            ('2', 'Platte', 'x', '1')))
        assert [z.number for z in ergebnis.invalid_rows] == [6]

    def test_spalten_der_vorlage_gelten_weiter(self, testformat, lieferant):
        zahlen = _ok(_einlesen(lieferant, _vorlage(
            ('a', 'A', 'Stk', 8), spalten=['einkaufspreis'])))
        assert _einkaufspreise() == {'a': D('8')}
        assert zahlen.format == ''

    def test_ohne_format_am_lieferanten(self, testformat, lieferant):
        lieferant.preislistenformat = ''
        assert _einlesen(lieferant, _original(
            ('1', 'Winkel', 10, '1'))).has_errors()

    def test_andere_datei(self, testformat, lieferant):
        ergebnis = _einlesen(lieferant, tablib.Dataset(
            ('1', '2'), headers=['Nr', 'Preis']))
        assert ergebnis.has_errors()
        assert not Katalogposition.objects.exists()

    def test_format_nicht_installiert(self, lieferant):
        ergebnis = _einlesen(lieferant, _original(('1', 'Winkel', 10, '1')))
        assert isinstance(ergebnis.base_errors[0].error, ImportAbgelehnt)

    def test_ausnahme_im_leser(self, monkeypatch, lieferant):
        monkeypatch.setitem(
            erweiterungen._PREISLISTENFORMATE, 'muster',
            erweiterungen.Preislistenformat('muster', 'Muster',
                                            lambda dataset: {}['x']))
        ergebnis = _einlesen(lieferant, _original(('1', 'Winkel', 10, '1')))
        assert isinstance(ergebnis.base_errors[0].error, ImportAbgelehnt)

    def test_kopfzeile_nur_am_anfang(self):
        leer = [['']] * preislisten.ZEILEN_BIS_ZUM_KOPF
        with pytest.raises(ImportAbgelehnt):
            list(zeilen_ab_kopf(tablib.Dataset(
                *leer, ['Art.'], ['1'], headers=['']), ['Art.']))


class TestGueltigkeit:

    @pytest.mark.parametrize('ab, bis, erwartet', [
        (None, None, (False, False)), (0, 0, (False, False)),
        (1, 30, (True, False)), (-30, -1, (False, True))])
    def test_am_heutigen_tag(self, ab, bis, erwartet):
        def tag(versatz):
            return (None if versatz is None
                    else timezone.localdate() + timedelta(versatz))
        zahlen = Uebersicht(gueltig_ab=tag(ab), gueltig_bis=tag(bis))
        assert (zahlen.noch_nicht_gueltig, zahlen.abgelaufen) == erwartet


@pytest.mark.django_db
class TestMaske:

    def _seite(self, client, kontakt):
        return client.get(reverse('admin:faktura_kontakt_change',
                                  args=[kontakt.pk]))

    def _inlines(self, antwort):
        return {f.formset.model for f in
                antwort.context['inline_admin_formsets']}

    def _felder(self, antwort):
        return antwort.context['adminform'].form.fields

    def test_nur_am_lieferanten(self, testformat, leitung, lieferant, kunde):
        am_lieferanten = self._seite(leitung, lieferant)
        am_kunden = self._seite(leitung, kunde)
        assert Lieferantenrabatt in self._inlines(am_lieferanten)
        assert 'preislistenformat' in self._felder(am_lieferanten)
        assert Lieferantenrabatt not in self._inlines(am_kunden)
        assert 'preislistenformat' not in self._felder(am_kunden)

    def test_rabatte_nur_mit_recht(self, buero, lieferant):
        assert Lieferantenrabatt not in self._inlines(
            self._seite(buero, lieferant))

    def test_sichern(self, testformat, leitung, lieferant):
        antwort = leitung.post(
            reverse('admin:faktura_kontakt_change', args=[lieferant.pk]),
            kundenformular(**{
                'nummer': 'K-7000', 'name': lieferant.name,
                'ist_lieferant': 'on', 'preislistenformat': '',
                'version': lieferant.version,
                'rabatte-TOTAL_FORMS': '2', 'rabatte-INITIAL_FORMS': '0',
                'rabatte-0-rabattgruppe': ' 1 ', 'rabatte-0-rabatt': '37.5',
                'rabatte-1-rabattgruppe': '', 'rabatte-1-rabatt': '25'}))
        assert antwort.status_code == 302, antwort.context['errors']
        lieferant.refresh_from_db()
        assert lieferant.preislistenformat == ''
        assert dict(lieferant.rabatte.values_list('rabattgruppe', 'rabatt')
                    ) == {'1': D('37.5'), '': D('25')}

    def test_nicht_installiertes_format_bleibt(self, leitung, lieferant):
        auswahl = self._felder(self._seite(leitung, lieferant))[
            'preislistenformat'].widget.choices
        assert [wert for wert, _ in auswahl] == ['', 'muster']

    def test_ohne_formate_kein_feld(self, leitung, lieferant, monkeypatch):
        monkeypatch.setattr(erweiterungen, '_PREISLISTENFORMATE', {})
        Kontakt.objects.update(preislistenformat='')
        antwort = self._seite(leitung, lieferant)
        assert 'preislistenformat' not in self._felder(antwort)
        assert Lieferantenrabatt in self._inlines(antwort)

    def test_vorschau(self, testformat, leitung, lieferant):
        lieferant.rabatte.create(rabattgruppe='1', rabatt=D('37.5'))
        datei = io.BytesIO(base_formats.XLSX().export_data(_original(
            ('1', 'Winkel', 10, '1'), ('2', 'Platte', 20, '2'))))
        datei.name = 'liste.xlsx'
        antwort = leitung.post(
            reverse('admin:faktura_katalogposition_import'), {
                'import_file': datei, 'format': '0', 'resource': '0',
                'lieferant': lieferant.pk})
        assert antwort.context['result'].uebersicht.neu == 2
        inhalt = antwort.content.decode()
        assert '37,5 %' in inhalt
        assert (reverse('admin:faktura_kontakt_change', args=[lieferant.pk])
                + '#rabatte-group') in inhalt
