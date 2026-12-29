"""„Artikel importieren“ (``katalogimport.py``): Abgleich mit und ohne
Lieferant, Preise, Ausblenden, Rechte und der Weg durch die Maske."""

import io
from datetime import timedelta
from decimal import Decimal as D

import openpyxl
import pytest
import tablib
from django.contrib.admin.models import LogEntry
from django.urls import reverse
from django.utils import timezone
from import_export.formats import base_formats

from faktura.katalogimport import (
    ArtikelResource,
    KatalogpositionResource,
    ZahlWidget,
)
from faktura.models import Einheit, Firma, Katalogposition, Kontakt

pytestmark = pytest.mark.django_db

SPALTEN = ['artikelnummer', 'bezeichnung', 'einheit', 'einkaufspreis']
IMPORT = 'admin:faktura_katalogposition_import'
BESTAETIGEN = 'admin:faktura_katalogposition_process_import'


@pytest.fixture
def firma(db):
    return Firma.objects.create(name='Testbetrieb', aufschlag_vorgabe=D('20'))


@pytest.fixture
def lieferant(db):
    return Kontakt.anlegen(nummer='K-7000', name='Baustoffe Beispiel GmbH',
                           ist_lieferant=True)


@pytest.fixture
def anderer(db):
    return Kontakt.anlegen(nummer='K-7001', name='Holzhandel Muster',
                           ist_lieferant=True)


def _tabelle(*zeilen, spalten=SPALTEN):
    return tablib.Dataset(*zeilen, headers=spalten)


def _einlesen(lieferant, *zeilen, spalten=SPALTEN, dry_run=False, **angaben):
    return ArtikelResource(lieferant=lieferant, **angaben).import_data(
        _tabelle(*zeilen, spalten=spalten), dry_run=dry_run,
        rollback_on_validation_errors=True)


def _eigene(*zeilen, spalten):
    return KatalogpositionResource().import_data(
        _tabelle(*zeilen, spalten=spalten), dry_run=False,
        rollback_on_validation_errors=True)


def _artikel(lieferant, artikelnummer, **felder):
    vorgabe = {'bezeichnung': f'Artikel {artikelnummer}', 'einkaufspreis': D('10'),
               'aufschlag': D('20'), 'kontierbar': False}
    return Katalogposition.objects.create(
        lieferant=lieferant, fremdschluessel=artikelnummer, **vorgabe | felder)


def _ok(ergebnis):
    assert not ergebnis.has_errors(), ergebnis.base_errors
    assert not ergebnis.has_validation_errors(), [
        z.error_dict for z in ergebnis.invalid_rows]
    return ergebnis.uebersicht


def _fehler(ergebnis):
    """Spalten mit Fehlern je Zeile der Datei."""
    return {z.number: set(z.error_dict) for z in ergebnis.invalid_rows}


class TestZahlen:

    @pytest.mark.parametrize('wert, erwartet', [
        ('1.250,50', '1250.5000'), ('1250,5', '1250.5000'),
        ('85.00', '85.0000'), ('0.125', '0.1250'), (' 12,30 € ', '12.3000'),
        (0.1, '0.1000'), (77.12345, '77.1235'), (3, '3.0000'),
        ('0,00005', '0.0001'), ('', None), (None, None),
    ])
    def test_gelesen(self, wert, erwartet):
        zahl = ZahlWidget(D('0.0001')).clean(wert)
        assert zahl == (None if erwartet is None else D(erwartet))

    @pytest.mark.parametrize('wert', [
        '1.250', '12.500', '1,250.50', 'auf Anfrage', '1.25,0', 'nan',
        float('nan'), float('inf')])
    def test_nicht_lesbar(self, wert):
        with pytest.raises(ValueError):
            ZahlWidget(D('0.0001')).clean(wert)


class TestNeueArtikel:

    def test_werte_und_berechneter_preis(self, firma, lieferant):
        zahlen = _ok(_einlesen(lieferant, (' 0047 ', 'Winkel', 'Stk',
                                           '10,4567')))
        artikel = Katalogposition.objects.get()
        assert zahlen.neu == 1
        assert artikel.lieferant == lieferant
        assert artikel.fremdschluessel == '0047'
        assert artikel.nummer is None
        assert artikel.einkaufspreis == D('10.4567')
        assert artikel.aufschlag == D('20')
        assert artikel.fester_preis is None
        assert artikel.einzelpreis == D('12.55')
        assert artikel.kontierbar is False

    def test_aufschlag_und_vk_manuell_aus_der_datei(self, firma, lieferant):
        _ok(_einlesen(lieferant, ('1', 'A', 'Stk', 10, 0, None),
                      ('2', 'B', 'Stk', 10, 35, '19,90'),
                      spalten=[*SPALTEN, 'aufschlag', 'vk_manuell']))
        eins, zwei = Katalogposition.objects.order_by('fremdschluessel')
        assert (eins.aufschlag, eins.einzelpreis) == (D('0'), D('10.00'))
        assert (zwei.aufschlag, zwei.einzelpreis) == (D('35'), D('19.90'))

    def test_ohne_vorgabe_gilt_der_einkaufspreis(self, firma, lieferant):
        Firma.objects.update(aufschlag_vorgabe=None)
        _ok(_einlesen(lieferant, ('1', 'A', 'Stk', 10)))
        artikel = Katalogposition.objects.get()
        assert artikel.aufschlag is None
        assert artikel.einzelpreis == D('10.00')

    def test_excel_zahl_als_artikelnummer(self, lieferant):
        _ok(_einlesen(lieferant, (4711.0, 'A', 'Stk', 10)))
        assert Katalogposition.objects.get().fremdschluessel == '4711'

    def test_packungen_sind_eigene_artikel(self, lieferant):
        _ok(_einlesen(lieferant, ('1', 'A', 'Stk', 10, 'MP'),
                      ('1', 'A', 'Stk', 30, 'GP'),
                      spalten=[*SPALTEN, 'verpackungseinheit']))
        assert Katalogposition.objects.count() == 2


class TestVorhandeneArtikel:

    def test_neuer_einkaufspreis_laesst_die_pflege_stehen(self, firma,
                                                          lieferant):
        artikel = _artikel(lieferant, '1', aufschlag=D('33'), nummer='E-1',
                           notiz='Regal 4', steuersatz='7.00', kontierbar=True)
        # ``nummer``, ``steuersatz`` und ``kontierbar`` liest der Import mit
        # Lieferant nicht.
        zahlen = _ok(_einlesen(
            lieferant, ('1', 'Neu', 'm', 20, 'X', '19', 'nein'),
            spalten=[*SPALTEN, 'nummer', 'steuersatz', 'kontierbar']))
        artikel.refresh_from_db()
        assert zahlen.geaendert == 1
        assert (artikel.bezeichnung, artikel.einheit) == ('Neu', 'MTR')
        assert artikel.einzelpreis == D('26.60')
        assert (artikel.aufschlag, artikel.nummer, artikel.notiz,
                artikel.steuersatz, artikel.kontierbar) == (
                    D('33'), 'E-1', 'Regal 4', '7.00', True)

    def test_vk_manuell_bleibt_bei_leerer_zelle(self, lieferant):
        artikel = _artikel(lieferant, '1', fester_preis=D('99'))
        _ok(_einlesen(lieferant, ('1', 'A', 'Stk', 20, ''),
                      spalten=[*SPALTEN, 'vk_manuell']))
        artikel.refresh_from_db()
        assert artikel.fester_preis == D('99')

    def test_aufschlag_null_ist_ein_wert(self, firma, lieferant):
        artikel = _artikel(lieferant, '1', aufschlag=D('0'))
        _ok(_einlesen(lieferant, ('1', 'A', 'Stk', 20)))
        artikel.refresh_from_db()
        assert artikel.aufschlag == 0

    def test_unveraendert_wird_trotzdem_datiert(self, lieferant):
        artikel = _artikel(lieferant, '1', bezeichnung='A')
        alt = timezone.now() - timedelta(days=90)
        Katalogposition.objects.update(aktualisiert_am=alt)
        zahlen = _ok(_einlesen(lieferant, ('1', 'A', 'Stk', 10)))
        artikel.refresh_from_db()
        assert (zahlen.unveraendert, zahlen.geaendert) == (1, 0)
        assert artikel.aktualisiert_am > alt

    def test_nur_der_gewaehlte_lieferant(self, lieferant, anderer):
        fremd = _artikel(anderer, '1')
        eigen = Katalogposition.objects.create(
            bezeichnung='A', fremdschluessel='1', fester_preis=D('5'))
        zahlen = _ok(_einlesen(lieferant, ('1', 'A', 'Stk', 20),
                               vollstaendig=True))
        assert zahlen.neu == 1
        for position in (fremd, eigen):
            vorher = position.aktualisiert_am
            position.refresh_from_db()
            assert position.aktualisiert_am == vorher
            assert position.ausgeblendet_am is None


class TestAusblenden:

    @pytest.fixture
    def zehn(self, lieferant):
        return [_artikel(lieferant, str(n)) for n in range(10, 20)]

    @staticmethod
    def _zeilen(artikel):
        return [(a.fremdschluessel, a.bezeichnung, 'Stk', 10) for a in artikel]

    def test_fehlende_ausblenden_nur_bei_vollstaendiger_liste(self, lieferant,
                                                             zehn):
        _ok(_einlesen(lieferant, *self._zeilen(zehn[1:])))
        assert Katalogposition.objects.auswaehlbar().count() == 10

        zahlen = _ok(_einlesen(lieferant, *self._zeilen(zehn[1:]),
                               vollstaendig=True, ausblenden_bestaetigt=True))
        zehn[0].refresh_from_db()
        assert zehn[0].ausgeblendet_am == timezone.localdate()
        assert zahlen.ausgeblendet == [zehn[0]]
        (_, werte), = zahlen.ausgeblendet_werte.zeilen
        assert zehn[0].bezeichnung in [wert for wert, _ in werte]
        assert (zahlen.wiedererkannt, zahlen.bisher) == (9, 10)

    def test_datum_erreicht_bleibt_kuenftiges_wird_ersetzt(self, lieferant,
                                                           zehn):
        heute = timezone.localdate()
        frueher, spaeter = heute - timedelta(days=9), heute + timedelta(days=9)
        for artikel, tag in ((zehn[0], frueher), (zehn[1], spaeter)):
            Katalogposition.objects.filter(pk=artikel.pk).update(
                ausgeblendet_am=tag)
        _ok(_einlesen(lieferant, *self._zeilen(zehn[2:]), vollstaendig=True,
                      ausblenden_bestaetigt=True))
        zehn[0].refresh_from_db()
        zehn[1].refresh_from_db()
        assert (zehn[0].ausgeblendet_am, zehn[1].ausgeblendet_am) == (frueher, heute)

    def test_wieder_enthalten_wird_auswaehlbar(self, lieferant, zehn):
        Katalogposition.objects.filter(pk=zehn[0].pk).update(
            ausgeblendet_am=timezone.localdate())
        zahlen = _ok(_einlesen(lieferant, *self._zeilen(zehn)))
        zehn[0].refresh_from_db()
        assert zehn[0].ausgeblendet_am is None
        assert (zahlen.geaendert, zahlen.wieder_eingeblendet) == (1, 1)

    def test_ohne_artikelnummer_bleibt(self, lieferant, zehn):
        ohne = _artikel(lieferant, '')
        _ok(_einlesen(lieferant, *self._zeilen(zehn), vollstaendig=True))
        ohne.refresh_from_db()
        assert ohne.ausgeblendet_am is None

    @pytest.mark.parametrize('fehlend, viele', [(1, False), (2, False),
                                                (3, True)])
    def test_ausblenden_ist_zu_bestaetigen(self, lieferant, zehn, fehlend,
                                         viele):
        zeilen = self._zeilen(zehn[fehlend:])
        vorschau = _einlesen(lieferant, *zeilen, vollstaendig=True,
                             dry_run=True)
        assert _ok(vorschau).viele_ausgeblendet is viele

        ergebnis = _einlesen(lieferant, *zeilen, vollstaendig=True)
        assert ergebnis.has_errors()
        assert Katalogposition.objects.auswaehlbar().count() == 10

        _ok(_einlesen(lieferant, *zeilen, vollstaendig=True,
                      ausblenden_bestaetigt=True))
        assert Katalogposition.objects.auswaehlbar().count() == 10 - fehlend


class TestFehler:

    def test_ein_fehler_verhindert_die_ganze_datei(self, lieferant):
        ergebnis = _einlesen(
            lieferant,
            ('1', 'Gut', 'Stk', 10),
            (None, None, None, None),
            ('2', 'A', 'Fuhre', 10),
            ('3', 'A', 'Stk', 'auf Anfrage'),
            ('4', 'A', 'Stk', ''),
            ('1', 'Doppelt', 'Stk', 10),
            ('', 'A', 'Stk', 10),
            ('5', '', 'Stk', 10),
            ('6', 'A', '', -1))
        assert _fehler(ergebnis) == {
            4: {'einheit'}, 5: {'einkaufspreis'}, 6: {'einkaufspreis'},
            7: {'bezeichnung'}, 8: {'artikelnummer'}, 9: {'bezeichnung'},
            10: {'einheit', 'einkaufspreis'}}
        assert not Katalogposition.objects.exists()

    def test_vollstaendig_gleiche_zeile_zaehlt_einmal(self, lieferant):
        zahlen = _ok(_einlesen(lieferant, ('1', 'A', 'Stk', 10),
                               ('1', 'A', 'Stk', 10)))
        assert (zahlen.neu, zahlen.wiederholt) == (1, 1)
        assert _fehler(_einlesen(lieferant, ('1', 'A', 'Stk', 10),
                                 ('1', 'A', 'Stk', 11))) == {
            3: {'bezeichnung'}}

    def test_einheiten_der_datei_stehen_zur_auswahl(self, lieferant):
        zeilen = [('1', 'A', 'Paket', 10), ('2', 'B', 'LM', 10),
                  ('3', 'C', 'Stk', 10)]
        zahlen = _ok(_einlesen(lieferant, *zeilen, dry_run=True))
        assert zahlen.einheiten == ['Paket']
        assert not Einheit.objects.get(pk='XPK').zur_auswahl

        _ok(_einlesen(lieferant, *zeilen))
        assert Einheit.objects.get(pk='XPK').zur_auswahl
        assert not Einheit.objects.get(pk='LM').zur_auswahl

    def test_einkaufspreis_null_wird_gezaehlt(self, lieferant):
        zahlen = _ok(_einlesen(lieferant, ('1', 'A', 'Stk', 0),
                               ('2', 'B', 'Stk', 10)))
        assert zahlen.preis_null == 1

    def test_verkaufspreis_null_trotz_einkaufspreis(self, lieferant):
        assert _fehler(_einlesen(lieferant, ('1', 'Scheibe', 'Stk', 0.0032))
                       ) == {2: {'einkaufspreis'}}

    def test_werte_ausserhalb_der_felder(self, lieferant):
        """Die Feldprüfungen des Modells gelten auch ohne ``full_clean``."""
        ergebnis = _einlesen(
            lieferant, ('1', 'x' * 301, 'Stk', 10), ('2' * 51, 'A', 'Stk', 10),
            ('3', 'A', 'Stk', -5), ('4', 'A', 'Stk', 10 ** 12))
        assert _fehler(ergebnis) == {
            2: {'bezeichnung'}, 3: {'artikelnummer'}, 4: {'einkaufspreis'},
            5: {'einkaufspreis'}}

    def test_text_wird_in_der_vorschau_maskiert(self, lieferant):
        ergebnis = _einlesen(lieferant, ('1', '<b>A</b>', 'Stk', 10))
        assert '<b>' not in ''.join(ergebnis.rows[0].diff)

    def test_prozentformat_aus_excel(self, lieferant):
        assert _fehler(_einlesen(lieferant, ('1', 'A', 'Stk', 10, 0.2),
                                 spalten=[*SPALTEN, 'aufschlag'])
                       ) == {2: {'aufschlag'}}

    def test_zeile_eines_anderen_lieferanten(self, lieferant, anderer):
        ergebnis = _einlesen(
            lieferant, ('1', 'A', 'Stk', 10, lieferant.name),
            ('2', 'A', 'Stk', 10, lieferant.nummer),
            ('3', 'A', 'Stk', 10, ''), ('4', 'A', 'Stk', 10, anderer.name),
            spalten=[*SPALTEN, 'lieferant'])
        assert _fehler(ergebnis) == {5: {'lieferant'}}

    @pytest.mark.parametrize('spalten', [
        ['artikelnummer', 'bezeichnung', 'einheit', 'preis'],
        ['artikelnummer', 'bezeichnung', 'einkaufspreis', 'einkaufspreis'],
        ['artikelnummer', 'fremdschluessel', 'einheit', 'einkaufspreis'],
    ])
    def test_spalten_fehlen_oder_sind_doppelt(self, lieferant, spalten):
        ergebnis = _einlesen(lieferant, ('1', 'A', 'Stk', 10),
                             spalten=spalten)
        assert len(ergebnis.base_errors) == 1
        assert not ergebnis.invalid_rows
        assert not Katalogposition.objects.exists()


class TestEigeneLeistungen:

    def test_neue_bezeichnung_zur_nummer(self):
        position = Katalogposition.objects.create(
            nummer='L-1', bezeichnung='Alt', fester_preis=D('50'))
        _ok(_eigene(('L-1', 'Neu', '55,00'),
                    spalten=['nummer', 'bezeichnung', 'vk_manuell']))
        position.refresh_from_db()
        assert Katalogposition.objects.count() == 1
        assert (position.bezeichnung, position.einzelpreis) == ('Neu',
                                                                D('55.00'))

    @pytest.mark.parametrize('zelle, erwartet', [
        ('', 'Gepflegt'), ('Neu', 'Neu')])
    def test_leere_zelle_laesst_den_langtext_stehen(self, zelle, erwartet):
        position = Katalogposition.objects.create(
            nummer='L-1', bezeichnung='Dachstuhl', langtext='Gepflegt',
            fester_preis=D('50'))
        _ok(_eigene(('L-1', 'Dachstuhl', zelle, '55'),
                    spalten=['nummer', 'bezeichnung', 'langtext',
                             'vk_manuell']))
        position.refresh_from_db()
        assert position.langtext == erwartet

    def test_ueber_die_bezeichnung_bleibt_die_nummer(self):
        position = Katalogposition.objects.create(
            nummer='L-1', bezeichnung='Stunde', fester_preis=D('50'))
        _ok(_eigene(('', 'Stunde', '55'),
                    spalten=['nummer', 'bezeichnung', 'vk_manuell']))
        position.refresh_from_db()
        assert (position.nummer, position.einzelpreis) == ('L-1', D('55.00'))

    def test_mehrdeutige_bezeichnung(self):
        for _ in range(2):
            Katalogposition.objects.create(bezeichnung='Stunde',
                                           fester_preis=D('50'))
        assert _fehler(_eigene(('Stunde', '55'),
                               spalten=['bezeichnung', 'vk_manuell'])
                       ) == {2: {'bezeichnung'}}

    def test_artikel_bleiben_unberuehrt(self, lieferant):
        artikel = _artikel(lieferant, '1', bezeichnung='Stunde')
        _ok(_eigene(('Stunde', '55'), spalten=['bezeichnung', 'vk_manuell']))
        artikel.refresh_from_db()
        assert artikel.fester_preis is None
        assert Katalogposition.objects.count() == 2

    def test_zeile_mit_lieferant(self, lieferant):
        assert _fehler(_eigene(('A', '5', lieferant.name), spalten=[
            'bezeichnung', 'vk_manuell', 'lieferant'])) == {2: {'lieferant'}}


@pytest.mark.parametrize('format_klasse', [base_formats.XLSX,
                                           base_formats.CSV])
def test_export_wieder_eingelesen_aendert_nichts(lieferant, firma,
                                                 format_klasse):
    """Insbesondere wird aus dem berechneten kein fester Preis."""
    _artikel(lieferant, '0047', einkaufspreis=D('1250.5'),
             aufschlag=D('12.125'))
    _artikel(lieferant, '2', fester_preis=D('1250'), langtext='Text')
    _artikel(lieferant, '3', aufschlag=D('0.5'), verpackungseinheit='MP')
    format_ = format_klasse(encoding='utf-8')
    datei = format_.export_data(KatalogpositionResource().export())
    if isinstance(datei, str):
        datei = datei.encode()
    ergebnis = ArtikelResource(lieferant=lieferant, vollstaendig=True
                               ).import_data(format_.create_dataset(datei))
    zahlen = _ok(ergebnis)
    assert (zahlen.neu, zahlen.geaendert, zahlen.unveraendert,
            zahlen.ausgeblendet) == (0, 0, 3, [])


# ── Maske ────────────────────────────────────────────────────────────────

def _datei(*zeilen, spalten=SPALTEN):
    datei = io.BytesIO(base_formats.XLSX().export_data(
        _tabelle(*zeilen, spalten=spalten)))
    datei.name = 'liste.xlsx'
    return datei


def _hochladen(client, datei, **angaben):
    return client.post(reverse(IMPORT), {
        'import_file': datei, 'format': '0', 'resource': '0', **angaben})


def _bestaetigen(client, vorschau, **angaben):
    form = vorschau.context['confirm_form']
    daten = {name: wert.pk if hasattr(wert, 'pk') else wert
             for name, wert in form.initial.items() if wert not in (None, '')}
    return client.post(reverse(BESTAETIGEN), daten | angaben, follow=True)


class TestMaske:

    def test_vorschau_dann_import(self, leitung, lieferant, firma):
        alt = [_artikel(lieferant, str(n)) for n in range(2)]
        vorschau = _hochladen(
            leitung, _datei(('1', 'Neuer Name', 'Stk', 11),
                            ('5', 'Neu', 'Stk', 7)),
            lieferant=lieferant.pk, vollstaendig='on')
        assert vorschau.context['result'].uebersicht.ausgeblendet
        zeilen = [' '.join(z.diff) for z in vorschau.context['result'].rows]
        assert '12,00' in zeilen[0] and '13,20' in zeilen[0]
        assert 'Stk' in zeilen[1] and '8,40' in zeilen[1]
        assert Katalogposition.objects.count() == 2

        # Ohne das Häkchen bleibt der Katalog unverändert.
        _bestaetigen(leitung, vorschau)
        assert Katalogposition.objects.count() == 2

        vorschau = _hochladen(
            leitung, _datei(('1', 'Neuer Name', 'Stk', 11),
                            ('5', 'Neu', 'Stk', 7)),
            lieferant=lieferant.pk, vollstaendig='on')
        antwort = _bestaetigen(leitung, vorschau, ausblenden_bestaetigt='on')
        assert antwort.status_code == 200
        assert Katalogposition.objects.count() == 3
        alt[0].refresh_from_db()
        assert alt[0].ist_ausgeblendet
        assert set(LogEntry.objects.values_list('object_id', flat=True)) == {
            str(p.pk) for p in Katalogposition.objects.all()}

    def test_lange_vorschau_zeigt_geaenderte_zeilen_zuerst(
            self, leitung, lieferant, monkeypatch):
        monkeypatch.setattr('faktura.katalogimport.VORSCHAUZEILEN', 2)
        _artikel(lieferant, '9')
        vorschau = _hochladen(
            leitung, _datei(('1', 'A', 'Stk', 1), ('2', 'B', 'Stk', 1),
                            ('9', 'C', 'Stk', 1)), lieferant=lieferant.pk)
        assert [art for art, _ in vorschau.context['vorschau'].zeilen] == [
            'update', 'new']
        assert vorschau.context['zeilen_gesamt'] == 3

    def test_fehlerliste_ist_begrenzt(self, leitung, lieferant, monkeypatch):
        monkeypatch.setattr('faktura.admin.stammdaten.FEHLERZEILEN', 2)
        vorschau = _hochladen(
            leitung, _datei(*((str(n), 'A', 'Fuhre', 1) for n in range(3))),
            lieferant=lieferant.pk)
        assert len(vorschau.context['result'].invalid_rows) == 2
        assert vorschau.context['fehlerzeilen_gesamt'] == 3

    def test_inzwischen_geaenderter_katalog_uebernimmt_nichts(self, leitung):
        spalten = ['nummer', 'bezeichnung', 'vk_manuell']
        vorschau = _hochladen(leitung, _datei(
            ('', 'Gut', '5'), ('', 'Stunde', '5'), spalten=spalten))
        for _ in range(2):
            Katalogposition.objects.create(bezeichnung='Stunde',
                                           fester_preis=D('50'))
        _bestaetigen(leitung, vorschau)
        assert Katalogposition.objects.count() == 2

    def test_vollstaendig_verlangt_den_lieferanten(self, leitung):
        antwort = _hochladen(leitung, _datei(('1', 'A', 'Stk', 10)),
                             vollstaendig='on')
        assert 'lieferant' in antwort.context['form'].errors

    def test_vorlagen_enthalten_die_pflichtspalten(self, leitung):
        seite = leitung.get(reverse(IMPORT)).content.decode()
        for art, klasse in (('artikel', ArtikelResource),
                            ('eigene', KatalogpositionResource)):
            url = reverse('admin:faktura_katalogposition_vorlage',
                          args=[art])
            assert f'href="{url}"' in seite
            antwort = leitung.get(url)
            blatt = openpyxl.load_workbook(io.BytesIO(antwort.content)).active
            spalten = {zelle.value for zelle in blatt[1]}
            assert set(klasse.PFLICHTSPALTEN) <= spalten
            assert spalten <= {*klasse.IMPORTSPALTEN, 'listenpreis',
                               'rabattgruppe'}
        assert leitung.get(reverse('admin:faktura_katalogposition_vorlage',
                                   args=['x'])).status_code == 404


class TestOhneRechtAnEinkaufspreisen:

    def test_eigene_leistungen_gehen(self, buero):
        vorschau = _hochladen(buero, _datei(
            ('L-1', 'Stunde', '55'),
            spalten=['nummer', 'bezeichnung', 'vk_manuell']))
        _bestaetigen(buero, vorschau)
        assert Katalogposition.objects.get().einzelpreis == D('55.00')

    def test_kein_lieferant(self, buero, lieferant):
        datei = ('1', 'A', 'Stk', 10)
        assert 'lieferant' not in buero.get(
            reverse(IMPORT)).context['form'].fields
        antwort = _hochladen(buero, _datei(datei), lieferant=lieferant.pk)
        assert antwort.context['result'].has_errors()
        assert 'confirm_form' not in antwort.context

        # Auch nicht mit einem Lieferanten im zweiten Schritt.
        vorschau = _hochladen(buero, _datei(
            ('A', '5'), spalten=['bezeichnung', 'vk_manuell']))
        _bestaetigen(buero, vorschau, lieferant=lieferant.pk)
        assert not Katalogposition.objects.exists()

    def test_datei_mit_aufschlag(self, buero):
        antwort = _hochladen(buero, _datei(
            ('A', '5', 20), spalten=['bezeichnung', 'vk_manuell',
                                     'aufschlag']))
        assert antwort.context['result'].has_errors()

    @pytest.mark.parametrize('gruppe, klasse, sichtbar', [
        ('buero', 'katalogohneeinkaufspreiseresource', False),
        ('leitung', 'katalogpositionresource', True)])
    def test_export_der_einkaufsspalten(self, request, lieferant, gruppe,
                                        klasse, sichtbar):
        client = request.getfixturevalue(gruppe)
        _artikel(lieferant, '1', einkaufspreis=D('77.1234'))
        antwort = client.post(
            reverse('admin:faktura_katalogposition_export'), {
                'format': '1', 'resource': '0',
                **{f'{klasse}_{name}': 'on' for name in (
                    'artikelnummer', 'einkaufspreis', 'vk_aktuell')}})
        inhalt = antwort.content.decode()
        assert antwort['Content-Type'].startswith('text/csv')
        assert '92,55' in inhalt
        assert ('77,12' in inhalt) is sichtbar
