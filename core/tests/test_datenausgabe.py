"""Datenausgabe (``core/datenausgabe``): Vollständigkeit, Format, Dokumente
und Zugang."""

import csv
import hashlib
import io
import zipfile
from datetime import date, datetime, time
from decimal import Decimal

import pytest
from django.apps import apps
from django.contrib.admin.models import LogEntry
from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.core.management import CommandError, call_command
from django.urls import reverse
from django.utils import timezone

from core import datenausgabe, datenausgabeseite, erweiterungen
from core.datenausgabe.ausgabe import _text
from core.datenausgabe.tabellen import Spalte, Tabelle
from core.models import Ereignisregel
from faktura import services
from faktura.models import Beleg, BelegTyp, Kontakt, Projekt

pytestmark = pytest.mark.django_db

SEITE = reverse('datenausgabe')


@pytest.fixture(autouse=True)
def ablage(settings, tmp_path):
    settings.MEDIA_ROOT = str(tmp_path)


@pytest.fixture
def angebot(db):
    """Angebot vom 31.03.2026: 1,5 × 66,67 zu 19 %, 100,00 zu 7 %, dazu
    eine optionale Position."""
    kunde = Kontakt.anlegen(nummer='K-5600', name='=Huber & Söhne; GmbH',
                            strasse='Am Hang 3', plz='84028', ort='Landshut')
    projekt = Projekt.objects.create(nummer='2026-560', bezeichnung='Carport',
                                     kunde=kunde)
    beleg = services.beleg_anlegen(projekt=projekt, typ=BelegTyp.ANGEBOT,
                                   betreff='Carport')
    for menge, preis, satz, optional in (
            ('1.5', '66.67', '19.00', False), ('1', '100.00', '7.00', False),
            ('1', '999.00', '19.00', True)):
        services.position_hinzufuegen(
            beleg=beleg, bezeichnung='Pfosten', menge=Decimal(menge),
            einheit='LS', einzelpreis=Decimal(preis), steuersatz=satz,
            optional=optional)
    inhalt = b'%PDF-1.7 Angebot'
    Beleg.objects.filter(pk=beleg.pk).update(
        belegdatum=date(2026, 3, 31),
        pdf_sha256=hashlib.sha256(inhalt).hexdigest())
    beleg = Beleg.objects.get(pk=beleg.pk)
    beleg.pdf.save('AN-1.pdf', ContentFile(inhalt), save=False)
    Beleg.objects.filter(pk=beleg.pk).update(pdf=beleg.pdf.name)
    return Beleg.objects.get(pk=beleg.pk)


def _ausgeben(**auswahl):
    """``(ZipFile, Bericht)``."""
    ziel = io.BytesIO()
    bericht = datenausgabe.ausgeben(ziel, datenausgabe.Auswahl(**auswahl))
    return zipfile.ZipFile(ziel), bericht


def _zeilen(archiv, tabelle):
    text = archiv.read(f'tabellen/{tabelle}.csv').decode('utf-8-sig')
    return list(csv.DictReader(io.StringIO(text), delimiter=';'))


class TestVollstaendigkeit:

    def test_jedes_modell_der_fachlichen_apps_mit_jedem_feld(self):
        """Ausnahmen sind zugleich die Liste der bewusst weggelassenen
        Felder."""
        ausgegeben = {t.modell: {s.lookup for s in t.spalten}
                      for b in datenausgabe.bereiche() for t in b.tabellen}

        for label in erweiterungen.fachliche_apps():
            for modell in apps.get_app_config(label).get_models(
                    include_auto_created=True):
                if modell._meta.proxy:
                    continue
                fehlt = ({f.attname for f in modell._meta.concrete_fields}
                         - ausgegeben[modell])
                assert not fehlt, modell

    def test_leere_datenbank_laeuft_durch(self):
        archiv, bericht = _ausgeben()
        assert archiv.testzip() is None
        assert bericht.dokumente == 0

    def test_keine_geheimnisse(self, verwaltung):
        Ereignisregel.objects.create(
            name='Test', quelle='beleg', url='https://example.invalid/x',
            token='geheimes-token')
        archiv, _ = _ausgeben()

        inhalt = b''.join(archiv.read(n) for n in archiv.namelist())
        assert b'geheimes-token' not in inhalt
        for konto in get_user_model().objects.all():
            assert konto.password.encode() not in inhalt
        assert 'password' not in _zeilen(archiv, 'core/user')[0]

    @pytest.mark.parametrize(('modell', 'feld'), [
        (Ereignisregel, 'token'), (get_user_model(), 'password')])
    def test_zugangsdaten_ohne_eigene_regel(self, monkeypatch, modell, feld):
        """Zusätze registrieren keine Regel; ihre Tokens und Passwörter
        dürfen trotzdem nicht in die Datei."""
        monkeypatch.setattr(erweiterungen, '_AUSGABEREGELN', {})
        spalten = {s.name for s in Tabelle(modell).spalten}
        assert feld not in spalten
        assert 'id' in spalten

    def test_jede_spalte_ist_beschrieben(self):
        archiv, bericht = _ausgeben()
        text = archiv.read('spalten.csv').decode('utf-8-sig')
        beschrieben = {(z['tabelle'], z['spalte']) for z in
                       csv.DictReader(io.StringIO(text), delimiter=';')}

        for pfad, _, _ in bericht.tabellen:
            if pfad == 'tabellen/protokoll.csv':
                continue
            kopf = archiv.read(pfad).decode('utf-8-sig').splitlines()[0]
            tabelle = pfad.removeprefix('tabellen/').removesuffix('.csv')
            assert {(tabelle, s) for s in kopf.split(';')} <= beschrieben


class TestInhalt:

    def test_beleg_mit_betraegen_und_verweisen(self, angebot):
        """1,5 × 66,67 = 100,005, gerundet 100,01; Steuer 19,00 und 7,00.
        Die optionale Position zählt nicht."""
        archiv, _ = _ausgeben()

        zeile, = _zeilen(archiv, 'faktura/beleg')
        assert (zeile['netto'], zeile['steuer'], zeile['brutto']) == (
            '200,01', '26,00', '226,01')
        assert zeile['projekt_nummer'] == '2026-560'
        assert zeile['belegdatum'] == '31.03.2026'
        assert [z['netto'] for z in _zeilen(archiv, 'faktura/belegposition')
                ] == ['100,01', '100,00', '0,00']
        assert _zeilen(archiv, 'faktura/belegposition')[0]['steuersatz'
                                                           ] == '19,00'

    def test_betraege_wie_am_beleg(self, angebot):
        summen = services.belegsummen(angebot)
        archiv, _ = _ausgeben()
        zeile, = _zeilen(archiv, 'faktura/beleg')
        assert zeile['brutto'] == str(summen.brutto).replace('.', ',')

    def test_sonderzeichen_und_formeln_im_text(self, angebot):
        archiv, _ = _ausgeben()
        zeile, = _zeilen(archiv, 'faktura/kontakt')
        assert zeile['name'] == "'=Huber & Söhne; GmbH"

    @pytest.mark.parametrize(('wert', 'erwartet'), [
        (None, ''), (True, 'ja'), (False, 'nein'), (0, '0'),
        (Decimal('-1234.50'), '-1234,50'), (Decimal('1E+3'), '1000'),
        (date(2026, 1, 2), '02.01.2026'), (time(7, 5), '07:05'),
        (datetime(2026, 7, 1, 10, 0, tzinfo=timezone.UTC),
         '01.07.2026 12:00:00'),
        (['a', 'ü'], '["a", "ü"]'),
        ('+49 871 555', '+49 871 555'), ('-5 %', '-5 %'),
        ('@SUM(A1)', "'@SUM(A1)"), ('+cmd|x', "'+cmd|x"),
    ])
    def test_darstellung(self, wert, erwartet):
        assert _text(wert) == erwartet

    def test_auswahlwerte_mit_ihrer_bezeichnung(self):
        spalte = Spalte('art', 'Art', 'Text', auswahl={'a': 'Abschlag'})
        assert _text('a', spalte) == 'Abschlag'
        assert _text('unbekannt', spalte) == 'unbekannt'


class TestZeitraum:

    @pytest.mark.parametrize(('von', 'bis', 'anzahl'), [
        (date(2026, 3, 31), date(2026, 3, 31), 1),
        (date(2026, 4, 1), None, 0),
        (None, date(2026, 3, 30), 0),
        (None, None, 1),
    ])
    def test_belege_positionen_und_dokumente(self, angebot, von, bis, anzahl):
        archiv, bericht = _ausgeben(von=von, bis=bis)

        assert len(_zeilen(archiv, 'faktura/beleg')) == anzahl
        assert len(_zeilen(archiv, 'faktura/belegposition')) == 3 * anzahl
        assert bericht.dokumente == anzahl
        assert len(_zeilen(archiv, 'faktura/kontakt')) == 1

    def test_regeln_nennen_vorhandene_felder(self):
        """Ein Tippfehler in ``Ausgaberegel.datum`` fiele sonst erst beim
        Anwender auf."""
        tag = date(2026, 1, 1)
        for bereich in datenausgabe.bereiche():
            for tabelle in bereich.tabellen:
                assert tabelle.datensaetze(tag, tag).count() == (
                    0 if tabelle.regel.datum else
                    tabelle.modell._base_manager.count())


class TestDokumente:

    def test_unter_ihrem_pfad_mit_pruefsumme(self, angebot):
        archiv, bericht = _ausgeben()
        pfad = f'dokumente/{angebot.pdf.name}'

        assert archiv.read(pfad) == b'%PDF-1.7 Angebot'
        assert _zeilen(archiv, 'faktura/beleg')[0]['pdf'] == pfad
        assert (bericht.fehlend, bericht.abweichend) == ([], [])

    def test_pruefsummen_aller_dateien(self, angebot):
        archiv, _ = _ausgeben()
        summen = dict(reversed(z.split('  ', 1)) for z in archiv.read(
            'pruefsummen.sha256').decode().splitlines())

        assert set(summen) == set(archiv.namelist()) - {'pruefsummen.sha256'}
        for pfad, summe in summen.items():
            assert hashlib.sha256(archiv.read(pfad)).hexdigest() == summe

    def test_ohne_dokumente(self, angebot):
        archiv, bericht = _ausgeben(dokumente=False)
        assert bericht.dokumente == 0
        assert not [n for n in archiv.namelist() if n.startswith('dokumente/')]

    def test_fehlende_datei_bricht_nicht_ab(self, angebot):
        angebot.pdf.storage.delete(angebot.pdf.name)
        archiv, bericht = _ausgeben()
        assert bericht.fehlend == [f'dokumente/{angebot.pdf.name}']
        assert angebot.pdf.name in archiv.read('LIESMICH.txt').decode()

    def test_veraenderte_datei_steht_im_bericht(self, angebot):
        Beleg.objects.filter(pk=angebot.pk).update(pdf_sha256='0' * 64)
        _, bericht = _ausgeben()
        assert bericht.abweichend == [f'dokumente/{angebot.pdf.name}']

    def test_umfang_ohne_zu_lesen(self, angebot):
        umfang = datenausgabe.umfang(datenausgabe.Auswahl())
        assert (umfang.dokumente, umfang.groesse) == (1, 16)


class TestBelegverzeichnis:

    def test_ausgegebene_belege_ohne_entwuerfe(self, angebot):
        archiv, _ = _ausgeben()
        assert 'AN-1' not in archiv.read('belege.html').decode()

        beleg = services.beleg_festschreiben(beleg_id=angebot.pk)
        archiv, _ = _ausgeben()
        seite = archiv.read('belege.html').decode()
        assert beleg.nummer in seite
        assert '226,01' in seite


class TestSeite:

    def test_nur_fuer_administratoren(self, leitung):
        assert leitung.get(SEITE).status_code == 403
        assert leitung.post(SEITE).status_code == 403

    def _senden(self, client, **werte):
        labels = [b.schluessel for b in datenausgabe.bereiche()]
        return client.post(SEITE, {'von': '', 'bis': '', 'bereiche': labels,
                                   'dokumente': 'on', **werte})

    def test_herunterladen_und_vermerken(self, verwaltung, angebot):
        assert verwaltung.get(SEITE).status_code == 200
        antwort = self._senden(verwaltung)

        archiv = zipfile.ZipFile(io.BytesIO(antwort.getvalue()))
        assert f'dokumente/{angebot.pdf.name}' in archiv.namelist()
        assert LogEntry.objects.filter(
            content_type__model='user',
            change_message__contains='Daten ausgegeben').count() == 1

    def test_nur_ein_bereich(self, verwaltung):
        antwort = self._senden(verwaltung, bereiche=['arbeitszeit'])
        namen = zipfile.ZipFile(io.BytesIO(antwort.getvalue())).namelist()
        assert 'tabellen/arbeitszeit/arbeitstag.csv' in namen
        assert not [n for n in namen if n.startswith('tabellen/faktura/')]
        assert 'belege.html' not in namen

    @pytest.mark.parametrize('werte', [
        {'von': '02.01.2026', 'bis': '01.01.2026'}, {'bereiche': []}])
    def test_ungueltige_eingaben(self, verwaltung, werte):
        assert self._senden(verwaltung, **werte).context['form'].errors

    def test_zu_gross_fuer_den_browser(self, verwaltung, angebot,
                                       monkeypatch):
        monkeypatch.setattr(datenausgabeseite, 'HOECHSTGROESSE', 15)
        assert self._senden(verwaltung).context['form'].errors
        assert self._senden(verwaltung, dokumente='').status_code == 200


class TestBefehl:

    def test_schreibt_die_datei(self, angebot, tmp_path):
        ziel = tmp_path / 'daten.zip'
        call_command('daten_ausgeben', str(ziel), '--von', '2026-01-01',
                     stderr=io.StringIO())
        assert f'dokumente/{angebot.pdf.name}' in zipfile.ZipFile(
            ziel).namelist()

        with pytest.raises(CommandError):
            call_command('daten_ausgeben', str(ziel), stderr=io.StringIO())

    def test_exit_code_bei_fehlender_datei(self, angebot, tmp_path):
        angebot.pdf.storage.delete(angebot.pdf.name)
        ziel = tmp_path / 'daten.zip'
        with pytest.raises(CommandError):
            call_command('daten_ausgeben', str(ziel), stderr=io.StringIO())
        assert zipfile.ZipFile(ziel).testzip() is None


def test_historie_folgt_der_regel_des_modells():
    historie = next(t for b in datenausgabe.bereiche() for t in b.tabellen
                    if t.name == 'erfassung/erfassungszeile_aenderungen')
    assert isinstance(historie, Tabelle)
    assert historie.regel.datum == 'datum'
