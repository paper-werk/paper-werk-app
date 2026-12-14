"""Archiv in Nextcloud ohne Nextcloud.

Die Tests sprechen mit ``FakeNextcloud``, einem WebDAV-Nachbau im Speicher,
der die geprüften Antworten von Nextcloud 35 gibt: ``MKCOL`` 201/405,
``PUT`` mit ``If-None-Match: *`` 201/412, ``PROPFIND`` mit ``oc:fileid``,
``PROPPATCH`` 207. Der Nachbau hält Dateien, Ordner und Properties, damit die
Tests das Ergebnis prüfen und nicht die Reihenfolge der Requests.

Gegen eine echte Nextcloud läuft ``TestGegenNextcloud``, nur mit
``NEXTCLOUD_TEST_URL``, ``NEXTCLOUD_TEST_BENUTZER`` und
``NEXTCLOUD_TEST_PASSWORT`` in der Umgebung.
"""

import os
import uuid
import xml.etree.ElementTree as ET
from datetime import date
from decimal import Decimal
from unittest.mock import Mock, patch
from urllib.parse import unquote

import pytest
import requests

from faktura import archiv
from faktura.archiv import nextcloud
from faktura.archiv.gemeinsam import Ablage, ArchivFehler, Metadaten

BASIS = 'http://cloud.invalid'
PRAEFIX = f'{BASIS}/remote.php/dav/files/paperwerk/'

PDF = b'%PDF-1.4 Rechnung'


@pytest.fixture(autouse=True)
def eingerichtet(settings):
    settings.ARCHIV_SYSTEM = 'nextcloud'
    settings.NEXTCLOUD_URL = BASIS
    settings.NEXTCLOUD_ANSICHT_URL = ''
    settings.NEXTCLOUD_BENUTZER = 'paperwerk'
    settings.NEXTCLOUD_PASSWORT = 'geheim'
    settings.NEXTCLOUD_PFAD = 'Paper-Werk/{jahr}/{dokumenttyp}/{titel}'
    settings.NEXTCLOUD_PFAD_JE_DOKUMENTTYP = {
        typ: (variable, '') for typ, (variable, _)
        in settings.NEXTCLOUD_PFAD_JE_DOKUMENTTYP.items()}
    settings.NEXTCLOUD_TIMEOUT = 1
    return settings


class FakeNextcloud:
    """WebDAV-Konto im Speicher. ``status`` erzwingt einen Statuscode je
    Methode, um Fehler des Servers nachzubilden."""

    def __init__(self):
        self.ordner: set[str] = set()
        self.dateien: dict[str, bytes] = {}
        self.ids: dict[str, int] = {}
        self.props: dict[str, dict[str, str]] = {}
        self.status: dict[str, int] = {}
        self.aufrufe: list[tuple[str, str]] = []
        self._naechste_id = 90

    def __call__(self, methode, url, *, auth, timeout, data=None,
                 headers=None):
        assert auth == ('paperwerk', 'geheim')
        assert url.startswith(PRAEFIX), url
        pfad = unquote(url[len(PRAEFIX):])
        self.aufrufe.append((methode, pfad))
        if methode in self.status:
            return self._antwort(self.status[methode])
        return getattr(self, methode.lower())(pfad, data, headers or {})

    @staticmethod
    def _antwort(status, inhalt=b''):
        antwort = Mock(status_code=status, content=inhalt)
        return antwort

    def _eltern_da(self, pfad):
        eltern = pfad.rsplit('/', 1)[0] if '/' in pfad else ''
        return eltern == '' or eltern in self.ordner

    def mkcol(self, pfad, data, headers):
        if pfad in self.ordner:
            return self._antwort(405)
        if not self._eltern_da(pfad):
            return self._antwort(409)
        self.ordner.add(pfad)
        return self._antwort(201)

    def put(self, pfad, data, headers):
        if not self._eltern_da(pfad):
            return self._antwort(409)
        if pfad in self.dateien and headers.get('If-None-Match') == '*':
            return self._antwort(412)
        self.dateien[pfad] = data
        if pfad not in self.ids:
            self.ids[pfad] = self._naechste_id
            self._naechste_id += 1
        return self._antwort(201)

    def get(self, pfad, data, headers):
        if pfad not in self.dateien:
            return self._antwort(404)
        return self._antwort(200, self.dateien[pfad])

    def propfind(self, pfad, data, headers):
        if pfad not in self.ids:
            return self._antwort(404)
        inhalt = (
            '<?xml version="1.0"?><d:multistatus xmlns:d="DAV:" '
            'xmlns:oc="http://owncloud.org/ns"><d:response><d:propstat>'
            f'<d:prop><oc:fileid>{self.ids[pfad]}</oc:fileid></d:prop>'
            '</d:propstat></d:response></d:multistatus>')
        return self._antwort(207, inhalt.encode())

    def proppatch(self, pfad, data, headers):
        baum = ET.fromstring(data)
        werte = {}
        for element in baum.iter():
            if element.tag.startswith(f'{{{nextcloud.NAMENSRAUM}}}'):
                werte[element.tag.split('}', 1)[1]] = element.text or ''
        self.props[pfad] = werte
        return self._antwort(207)


@pytest.fixture
def cloud():
    server = FakeNextcloud()
    with patch('faktura.archiv.nextcloud.requests.request', side_effect=server):
        yield server


def _metadaten(**abweichend):
    werte = {
        'titel': 'Rechnung R-2026-0042 - Muster GmbH',
        'dokumenttyp': 'Rechnung', 'datum': date(2026, 12, 30),
        'korrespondent': 'Muster GmbH', 'belegnummer': 'R-2026-0042',
        'projektnummer': '2026-031', 'gesamtbetrag': Decimal('1701.50'),
        'faellig_am': date(2027, 1, 13),
    }
    return Metadaten(**{**werte, **abweichend})


ZIEL = 'Paper-Werk/2026/Rechnung/Rechnung R-2026-0042 - Muster GmbH.pdf'


class TestAblegen:

    def test_ablage_mit_ordnern_und_id(self, cloud):
        ablage = archiv.ablegen('R-2026-0042.pdf', PDF, _metadaten(),
                                bezeichnung='R-2026-0042')

        assert ablage == Ablage(archiv_id=90)
        assert cloud.dateien == {ZIEL: PDF}
        assert {'Paper-Werk', 'Paper-Werk/2026',
                'Paper-Werk/2026/Rechnung'} <= cloud.ordner

    def test_jahr_aus_dem_belegdatum(self, cloud):
        """Eine Rechnung vom 30.12., abgelegt im Januar, gehört ins alte
        Jahr."""
        archiv.ablegen('x.pdf', PDF, _metadaten(datum=date(2026, 12, 30)),
                       bezeichnung='x')

        assert next(iter(cloud.dateien)).startswith('Paper-Werk/2026/')

    def test_vorhandene_ordner_sind_kein_fehler(self, cloud):
        cloud.ordner |= {'Paper-Werk', 'Paper-Werk/2026'}

        archiv.ablegen('x.pdf', PDF, _metadaten(), bezeichnung='x')

        assert ZIEL in cloud.dateien

    def test_wurzel_mit_unterordnern(self, cloud, eingerichtet):
        eingerichtet.NEXTCLOUD_PFAD = '/Firma/Belege/{jahr}/{dokumenttyp}/{titel}'

        archiv.ablegen('x.pdf', PDF, _metadaten(), bezeichnung='x')

        assert next(iter(cloud.dateien)).startswith('Firma/Belege/2026/')

    def test_eigenschaften_an_der_datei(self, cloud):
        archiv.ablegen('x.pdf', PDF, _metadaten(), bezeichnung='x')

        assert cloud.props[ZIEL] == {
            'titel': 'Rechnung R-2026-0042 - Muster GmbH',
            'dokumenttyp': 'Rechnung', 'datum': '2026-12-30',
            'korrespondent': 'Muster GmbH', 'belegnummer': 'R-2026-0042',
            'projektnummer': '2026-031', 'gesamtbetrag': '1701.50',
            'faellig_am': '2027-01-13'}

    def test_leere_werte_fehlen_in_den_eigenschaften(self, cloud):
        """Ein Lieferschein hat keinen Betrag; das Feld fehlt, statt leer
        zu sein."""
        archiv.ablegen('x.pdf', PDF, _metadaten(
            gesamtbetrag=None, projektnummer='', faellig_am=None),
            bezeichnung='x')

        assert {'gesamtbetrag', 'projektnummer', 'faellig_am'}.isdisjoint(
            cloud.props[ZIEL])

    def test_sonderzeichen_im_kundennamen(self, cloud):
        """Zeichen, die im XML oder im Dateinamen stören, werden kodiert
        oder ersetzt."""
        archiv.ablegen('x.pdf', PDF, _metadaten(
            titel='Rechnung R-1 - Müller & Söhne <GmbH>: Bau/Holz',
            korrespondent='Müller & Söhne <GmbH>'), bezeichnung='x')

        pfad = next(iter(cloud.dateien))
        assert pfad == ('Paper-Werk/2026/Rechnung/'
                        'Rechnung R-1 - Müller & Söhne _GmbH__ Bau_Holz.pdf')
        assert cloud.props[pfad]['korrespondent'] == 'Müller & Söhne <GmbH>'

    def test_ohne_dokumenttyp(self, cloud):
        archiv.ablegen('x.pdf', PDF, _metadaten(dokumenttyp=''),
                       bezeichnung='x')

        assert next(iter(cloud.dateien)).startswith(
            'Paper-Werk/2026/ohne Dokumenttyp/')


class TestGleicherName:
    """Eine Datei wird nie überschrieben."""

    def test_gleicher_inhalt_ist_derselbe_upload(self, cloud):
        """Ein wiederholter Upload (etwa nach einem Abbruch vor dem
        Speichern der ID) übernimmt die vorhandene Datei."""
        erste = archiv.ablegen('x.pdf', PDF, _metadaten(), bezeichnung='x')
        zweite = archiv.ablegen('x.pdf', PDF, _metadaten(), bezeichnung='x')

        assert erste == zweite
        assert list(cloud.dateien) == [ZIEL]

    def test_anderer_inhalt_bekommt_einen_zusatz(self, cloud):
        """Etwa die neue Fassung einer wiedereröffneten Rechnung. Die alte
        Datei bleibt unverändert."""
        erste = archiv.ablegen('x.pdf', PDF, _metadaten(), bezeichnung='x')
        zweite = archiv.ablegen('x.pdf', b'%PDF neue Fassung', _metadaten(),
                                bezeichnung='x')

        assert erste.archiv_id != zweite.archiv_id
        assert cloud.dateien[ZIEL] == PDF
        assert cloud.dateien[ZIEL.replace('.pdf', ' (2).pdf')] == (
            b'%PDF neue Fassung')


class TestFehler:

    def test_ohne_schreibrecht(self, cloud):
        cloud.status['MKCOL'] = 403

        with pytest.raises(ArchivFehler, match='403'):
            archiv.ablegen('x.pdf', PDF, _metadaten(), bezeichnung='x')

    def test_speicher_voll(self, cloud):
        cloud.status['PUT'] = 507

        with pytest.raises(ArchivFehler, match='507'):
            archiv.ablegen('x.pdf', PDF, _metadaten(), bezeichnung='x')

    def test_netzfehler(self):
        with patch('faktura.archiv.nextcloud.requests.request',
                   side_effect=requests.ConnectionError('weg')):
            with pytest.raises(ArchivFehler, match='weg'):
                archiv.ablegen('x.pdf', PDF, _metadaten(), bezeichnung='x')

    def test_eigenschaften_scheitern_ohne_folgen(self, cloud):
        """Die Datei liegt im Archiv; die Properties sind eine Zugabe."""
        cloud.status['PROPPATCH'] = 500

        ablage = archiv.ablegen('x.pdf', PDF, _metadaten(), bezeichnung='x')

        assert ablage.archiv_id == 90

    def test_id_nicht_lesbar(self, cloud):
        cloud.status['PROPFIND'] = 500

        with pytest.raises(ArchivFehler, match='Datei-ID'):
            archiv.ablegen('x.pdf', PDF, _metadaten(), bezeichnung='x')


class TestHilfsfunktionen:

    @pytest.mark.parametrize('titel, name', [
        ('Rechnung R-1', 'Rechnung R-1'),
        ('a/b\\c:d*e?f"g<h>i|j', 'a_b_c_d_e_f_g_h_i_j'),
        ('  viele   Leerzeichen  ', 'viele Leerzeichen'),
        ('endet mit Punkt.', 'endet mit Punkt'),
        ('', 'Dokument'),
    ])
    def test_dateiname(self, titel, name):
        assert nextcloud.dateiname(titel) == name

    def test_ansicht(self, eingerichtet):
        eingerichtet.NEXTCLOUD_ANSICHT_URL = 'https://cloud.example'

        assert nextcloud.adresse(90) == 'https://cloud.example/f/90'

    def test_ansicht_ohne_eigene_url(self):
        assert nextcloud.adresse(90) == f'{BASIS}/f/90'

    def test_keine_aufgaben(self):
        zustand, nummer, _ = nextcloud.aufgabe_abfragen('alt-1')

        assert (zustand, nummer) == ('unbekannt', None)


class TestPfadvorlage:
    """``NEXTCLOUD_PFAD`` und ``NEXTCLOUD_PFAD_<DOKUMENTTYP>``."""

    def test_vorgabe(self):
        assert nextcloud.pfad(_metadaten()) == [
            'Paper-Werk', '2026', 'Rechnung',
            'Rechnung R-2026-0042 - Muster GmbH']

    def test_alle_platzhalter(self, eingerichtet):
        eingerichtet.NEXTCLOUD_PFAD = '/'.join(
            '{' + name + '}' for name in nextcloud.ERSATZ)

        assert nextcloud.pfad(_metadaten(
            belegart='Stornorechnung', kundennummer='K-1004',
            projekt='Turnhalle', person='Hans Halle', personalnummer='14',
        )) == ['2026', '12', '2026-12-30', 'Rechnung', 'Stornorechnung',
               'R-2026-0042', 'Rechnung R-2026-0042 - Muster GmbH',
               'Muster GmbH', 'K-1004', '2026-031', 'Turnhalle',
               'Hans Halle', '14']

    def test_mehrere_platzhalter_in_einer_ebene(self, eingerichtet):
        eingerichtet.NEXTCLOUD_PFAD = (
            'Projekte/{projektnummer} {projekt}/Rechnungen/{nummer}')

        assert nextcloud.pfad(_metadaten(projekt='Turnhalle')) == [
            'Projekte', '2026-031 Turnhalle', 'Rechnungen', 'R-2026-0042']

    def test_leerer_wert_erhaelt_festen_ersatz(self, eingerichtet):
        """Die Ebene entfällt nicht."""
        eingerichtet.NEXTCLOUD_PFAD = 'Projekte/{projektnummer} {projekt}/{nummer}'

        assert nextcloud.pfad(_metadaten(projektnummer='')) == [
            'Projekte', 'ohne Projektnummer ohne Projekt', 'R-2026-0042']

    def test_ohne_datum(self, eingerichtet):
        assert nextcloud.pfad(_metadaten(datum=None))[1] == 'ohne Datum'

    def test_wert_aus_unzulaessigen_zeichen_gilt_als_leer(self, eingerichtet):
        eingerichtet.NEXTCLOUD_PFAD = '{kunde}/{nummer}'

        assert nextcloud.pfad(_metadaten(korrespondent=' .. '))[0] == 'ohne Kunde'

    def test_schraegstrich_im_wert_bleibt_in_der_ebene(self, eingerichtet):
        eingerichtet.NEXTCLOUD_PFAD = '{kunde}/{nummer}'

        assert nextcloud.pfad(_metadaten(korrespondent='A/B GmbH')) == [
            'A_B GmbH', 'R-2026-0042']

    def test_vorlage_des_dokumenttyps(self, eingerichtet):
        eingerichtet.NEXTCLOUD_PFAD_JE_DOKUMENTTYP['Rechnung'] = (
            'NEXTCLOUD_PFAD_RECHNUNG', 'Buchhaltung/Ausgang/{jahr}/{nummer}')

        assert nextcloud.pfad(_metadaten()) == [
            'Buchhaltung', 'Ausgang', '2026', 'R-2026-0042']
        assert nextcloud.pfad(_metadaten(dokumenttyp='Angebot'))[0] == (
            'Paper-Werk')

    def test_ablage_unter_der_vorlage(self, cloud, eingerichtet):
        eingerichtet.NEXTCLOUD_PFAD = 'Buchhaltung/{jahr}/{nummer}'

        archiv.ablegen('x.pdf', PDF, _metadaten(), bezeichnung='x')

        assert cloud.dateien == {'Buchhaltung/2026/R-2026-0042.pdf': PDF}

    def test_fehlerhafte_vorlage_beim_ablegen(self, cloud, eingerichtet):
        eingerichtet.NEXTCLOUD_PFAD = 'Paper-Werk/{jahrr}/{titel}'

        with pytest.raises(ArchivFehler, match='NEXTCLOUD_PFAD.*jahrr'):
            archiv.ablegen('x.pdf', PDF, _metadaten(), bezeichnung='x')
        assert cloud.dateien == {}

    @pytest.mark.parametrize('vorlage', [
        'Paper-Werk/{jahrr}/{titel}',
        'Paper-Werk/{datum:%Y}/{titel}',
        'Paper-Werk/{titel!r}',
        'Paper-Werk/{}/{titel}',
        'Paper-Werk/{jahr/{titel}',
        'Paper-Werk//{titel}',
        'Paper-Werk/{titel}/',
        'Paper-Werk/{jahr}/Rechnung',
    ])
    def test_vorlage_pruefen_findet_fehler(self, vorlage):
        assert nextcloud.vorlage_pruefen(vorlage)

    @pytest.mark.parametrize('vorlage', [
        'Paper-Werk/{jahr}/{dokumenttyp}/{titel}',
        '/Firma/{titel}',
        '{nummer}',
        'Belege {{alt}}/{nummer}',
    ])
    def test_vorlage_pruefen_laesst_gueltige_durch(self, vorlage):
        assert nextcloud.vorlage_pruefen(vorlage) == ''

    def test_systempruefung(self, eingerichtet):
        eingerichtet.NEXTCLOUD_PFAD_JE_DOKUMENTTYP['Rechnung'] = (
            'NEXTCLOUD_PFAD_RECHNUNG', '{jahrr}/{titel}')

        fehler = nextcloud.vorlagen_pruefen(None)

        assert [f.id for f in fehler] == ['paperwerk.E001']
        assert 'NEXTCLOUD_PFAD_RECHNUNG' in fehler[0].msg

    def test_systempruefung_nur_fuer_nextcloud(self, eingerichtet):
        eingerichtet.ARCHIV_SYSTEM = 'paperless'
        eingerichtet.NEXTCLOUD_PFAD = '{jahrr}/{titel}'

        assert nextcloud.vorlagen_pruefen(None) == []


def test_jeder_dokumenttyp_hat_eine_eigene_vorlage(eingerichtet):
    """``NEXTCLOUD_PFAD_JE_DOKUMENTTYP`` kennt alle Dokumenttypen."""
    from arbeitszeit.archiv import DOKUMENTTYP

    typen = {*archiv.DOKUMENTTYPEN.values(), DOKUMENTTYP}
    assert set(eingerichtet.NEXTCLOUD_PFAD_JE_DOKUMENTTYP) == typen


_ECHT = {name: os.environ.get(f'NEXTCLOUD_TEST_{name}', '')
         for name in ('URL', 'BENUTZER', 'PASSWORT')}


@pytest.mark.skipif(not all(_ECHT.values()),
                    reason='NEXTCLOUD_TEST_URL, _BENUTZER, _PASSWORT fehlen')
class TestGegenNextcloud:
    """Gegen eine echte Nextcloud, in einem eigenen Wurzelordner je Lauf."""

    def test_ablage_und_wiederholung(self, eingerichtet):
        eingerichtet.NEXTCLOUD_URL = _ECHT['URL'].rstrip('/')
        eingerichtet.NEXTCLOUD_BENUTZER = _ECHT['BENUTZER']
        eingerichtet.NEXTCLOUD_PASSWORT = _ECHT['PASSWORT']
        eingerichtet.NEXTCLOUD_TIMEOUT = 20
        eingerichtet.NEXTCLOUD_PFAD = (f'Paper-Werk-Test/{uuid.uuid4().hex[:8]}'
                                       '/{jahr}/{dokumenttyp}/{titel}')

        erste = archiv.ablegen('x.pdf', PDF, _metadaten(), bezeichnung='x')
        nochmal = archiv.ablegen('x.pdf', PDF, _metadaten(), bezeichnung='x')
        andere = archiv.ablegen('x.pdf', PDF + b'2', _metadaten(),
                                bezeichnung='x')

        assert erste.archiv_id and erste == nochmal
        assert andere.archiv_id not in (None, erste.archiv_id)

    @pytest.mark.django_db
    def test_beleg_vom_festschreiben_bis_zum_vermerk(
        self, eingerichtet, settings, tmp_path
    ):
        """Ganzer Weg: Beleg festschreiben, archivieren, ID am Beleg,
        Ansichtslink, Datei in Nextcloud mit dem Inhalt aus ``media/``."""
        from django.core.files.base import ContentFile
        from django.utils import timezone

        from faktura import services
        from faktura.models import Beleg, BelegTyp, Kontakt

        settings.MEDIA_ROOT = tmp_path
        eingerichtet.NEXTCLOUD_URL = _ECHT['URL'].rstrip('/')
        eingerichtet.NEXTCLOUD_BENUTZER = _ECHT['BENUTZER']
        eingerichtet.NEXTCLOUD_PASSWORT = _ECHT['PASSWORT']
        eingerichtet.NEXTCLOUD_TIMEOUT = 20
        eingerichtet.NEXTCLOUD_PFAD = (f'Paper-Werk-Test/{uuid.uuid4().hex[:8]}'
                                       '/{jahr}/{dokumenttyp}/{titel}')

        kunde = Kontakt.anlegen(nummer='K-1000', name='Müller & Söhne GmbH',
                                strasse='Hauptstraße 1', plz='10115',
                                ort='Berlin')
        beleg = services.beleg_anlegen(kunde=kunde, typ=BelegTyp.RECHNUNG,
                                       betreff='Leistungen')
        beleg.leistungsdatum = timezone.localdate()
        beleg.save()
        services.position_hinzufuegen(
            beleg=beleg, bezeichnung='Beratung', menge=Decimal('10'),
            einzelpreis=Decimal('100.00'), steuersatz='19.00', einheit='HUR')
        beleg = services.beleg_festschreiben(beleg_id=beleg.pk)
        beleg.pdf.save('probe.pdf', ContentFile(PDF), save=False)
        Beleg.objects.filter(pk=beleg.pk).update(pdf=beleg.pdf.name)

        beleg = services.beleg_archivieren(beleg_id=beleg.pk, warten=False)

        assert beleg.archiv_id
        assert beleg.archiv_aufgabe == ''
        assert archiv.dokument_adresse(beleg).endswith(f'/f/{beleg.archiv_id}')
        *ordner, name = nextcloud.pfad(archiv.metadaten_fuer(beleg))
        antwort = requests.get(
            nextcloud._url([*ordner, f'{name}.pdf']),
            auth=(_ECHT['BENUTZER'], _ECHT['PASSWORT']), timeout=20)
        assert antwort.content == PDF
