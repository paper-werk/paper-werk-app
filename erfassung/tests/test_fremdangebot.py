"""Fremdangebote: Upload, Einlesen über die API, Prüfung, Archiv, Projektakte."""

from datetime import date
from decimal import Decimal
from io import BytesIO

import pytest
from django.contrib.auth.models import Permission
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.urls import reverse
from pypdf import PdfWriter
from rest_framework.test import APIClient

from core import erweiterungen
from erfassung import services
from erfassung.models import Fremdangebot
from erfassung.services.fremdangebot import ABLAGE
from faktura import archiv
from faktura.models import Kontakt

pytestmark = pytest.mark.django_db


def _pdf(titel='A'):
    schreiber = PdfWriter()
    schreiber.add_blank_page(595, 842)
    schreiber.add_metadata({'/Title': titel})
    puffer = BytesIO()
    schreiber.write(puffer)
    return puffer.getvalue()


@pytest.fixture(autouse=True)
def _medien(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path
    settings.ARCHIV_SYSTEM = ''
    settings.PAPERLESS_ARCHIVIERUNG = False


@pytest.fixture
def angebot(projekt):
    return services.angebot_hochladen(
        daten=_pdf(), dateiname='Angebot Fenster.pdf', projekt=projekt)[0]


@pytest.fixture
def leitung(client, django_user_model):
    client.force_login(django_user_model.objects.create_superuser('chefin'))
    return client


@pytest.fixture
def dienst(django_user_model):
    """Dienstbenutzer mit den Rechten der Gruppe Belegübernahme."""
    benutzer = django_user_model.objects.create_user('n8n')
    benutzer.user_permissions.set(Permission.objects.filter(
        codename__in=['add_fremdangebot', 'view_fremdangebot']))
    api = APIClient()
    api.force_authenticate(benutzer)
    return api


def _gelesen(**weitere):
    return {
        'einleser': 'test', 'lieferant': 'Fenster Huber GmbH',
        'nummer': 'A-17', 'datum': '2026-12-01', 'gueltig_bis': '2027-01-15',
        'betrag_netto': '1300.00',
        'positionen': [
            {'position': '1', 'bezeichnung': 'Fenster', 'menge': '2',
             'einheit': 'Stk', 'einzelpreis': '500', 'betrag': '1000.00'},
            {'position': '2', 'bezeichnung': 'Montage', 'menge': '4',
             'einheit': 'Std', 'einzelpreis': None, 'betrag': '300.00'},
            {'position': '3', 'bezeichnung': 'Rollladen', 'menge': '2',
             'einheit': 'Garnitur', 'einzelpreis': '80', 'betrag': None,
             'optional': True},
        ], **weitere}


def _einlesen(dienst, angebot, **weitere):
    return dienst.post(f'/api/v1/fremdangebote/{angebot.pk}/einlesen/',
                       _gelesen(**weitere), format='json')


class TestUpload:

    def test_datei_projekt_und_ereignis(
            self, projekt, monkeypatch, django_capture_on_commit_callbacks):
        gemeldet = []
        monkeypatch.setattr(erweiterungen, '_EREIGNISEMPFAENGER',
                            [lambda *a: gemeldet.append(a)])
        with django_capture_on_commit_callbacks(execute=True):
            angebot, neu = services.angebot_hochladen(
                daten=_pdf(), dateiname='x.pdf', projekt=projekt)

        assert neu and angebot.projekt == projekt
        assert angebot.pdf.read() == _pdf()
        assert gemeldet == [('fremdangebot', 'hochgeladen', angebot)]

    def test_dieselbe_datei_nur_einmal(self, angebot):
        nochmal, neu = services.angebot_hochladen(
            daten=_pdf(), dateiname='anderer Name.pdf')
        assert (nochmal, neu) == (angebot, False)

    def test_kein_pdf(self):
        with pytest.raises(services.KeinPdf):
            services.angebot_hochladen(daten=b'Hallo', dateiname='a.pdf')

    def test_maske(self, leitung, projekt):
        url = reverse('admin:erfassung_fremdangebot_liste_hochladen')
        assert leitung.get(url, {'projekt': projekt.pk}).status_code == 200

        antwort = leitung.post(url, {
            'datei': SimpleUploadedFile('a.pdf', _pdf()),
            'projekt': projekt.pk})

        angebot = Fremdangebot.objects.get()
        assert antwort.url == reverse(
            'admin:erfassung_fremdangebot_change', args=[angebot.pk])
        assert leitung.get(antwort.url).status_code == 200
        pdf = leitung.get(reverse('admin:erfassung_fremdangebot_pdf',
                                  args=[angebot.pk]))
        assert b''.join(pdf.streaming_content) == _pdf()

    def test_loeschen_entfernt_die_datei(
            self, angebot, django_capture_on_commit_callbacks):
        speicher, name = angebot.pdf.storage, angebot.pdf.name
        with django_capture_on_commit_callbacks(execute=True):
            angebot.delete()
        assert not speicher.exists(name)


class TestEinlesen:

    def test_kopf_positionen_und_summe(self, dienst, angebot):
        antwort = _einlesen(dienst, angebot)

        assert antwort.status_code == 200, antwort.data
        angebot.refresh_from_db()
        assert (angebot.nummer, angebot.datum, angebot.gueltig_bis) == (
            'A-17', date(2026, 12, 1), date(2027, 1, 15))
        fenster, montage, rollladen = angebot.positionen.all()
        assert (fenster.einheit, fenster.betrag_netto) == (
            'C62', Decimal('1000.00'))
        # Preis aus Betrag durch Menge.
        assert (montage.einheit, montage.einzelpreis) == (
            'HUR', Decimal('75.0000'))
        # Betrag aus Menge mal Preis, unbekannte Einheit im Langtext.
        assert rollladen.betrag_netto == Decimal('160.00')
        assert 'Garnitur' in rollladen.langtext
        # Ohne die optionale Position.
        assert angebot.positionssumme == Decimal('1300.00')
        assert angebot.abweichung == 0
        assert services.rechenabweichungen(angebot) == []

    def test_abweichungen(self, dienst, angebot):
        daten = _gelesen()['positionen']
        daten[0]['betrag'] = '900.00'
        _einlesen(dienst, angebot, positionen=daten)

        angebot = Fremdangebot.objects.get()
        assert angebot.abweichung == Decimal('100.00')
        assert [p.position for p in services.rechenabweichungen(angebot)] == [
            '1']

    def test_unbekannter_lieferant_wird_noch_kein_kontakt(
            self, dienst, angebot):
        _einlesen(dienst, angebot)
        angebot.refresh_from_db()
        assert angebot.lieferant is None
        assert angebot.lieferantenname == 'Fenster Huber GmbH'
        assert not Kontakt.objects.filter(name='Fenster Huber GmbH').exists()

    def test_bekannter_lieferant(self, dienst, angebot):
        huber = Kontakt.objects.create(
            name='FENSTER HUBER GmbH', ist_lieferant=True, ist_kunde=False)
        _einlesen(dienst, angebot)
        angebot.refresh_from_db()
        assert angebot.lieferant == huber

    def test_zweites_mal_ersetzt(self, dienst, angebot):
        _einlesen(dienst, angebot)
        _einlesen(dienst, angebot, positionen=_gelesen()['positionen'][:1])
        assert angebot.positionen.count() == 1

    def test_geprueftes_bleibt(self, dienst, angebot):
        Fremdangebot.objects.update(geprueft=True)
        assert _einlesen(dienst, angebot).status_code == 409
        assert not angebot.positionen.exists()

    def test_gewaehltes_projekt_bleibt(
            self, dienst, angebot, projekt, kunde):
        from faktura.models import Projekt
        Projekt.objects.create(nummer='2026-099', bezeichnung='B', kunde=kunde)
        _einlesen(dienst, angebot, projektreferenz='2026-099')
        angebot.refresh_from_db()
        assert angebot.projekt == projekt

    def test_notiz_nur_in_leeres_feld(self, dienst, angebot):
        _einlesen(dienst, angebot, notiz='Bindefrist 6 Wochen')
        _einlesen(dienst, angebot, notiz='anders')
        angebot.refresh_from_db()
        assert angebot.notiz == 'Bindefrist 6 Wochen'

    def test_fehler_laesst_werte_stehen(self, dienst, angebot):
        _einlesen(dienst, angebot)
        antwort = dienst.post(
            f'/api/v1/fremdangebote/{angebot.pk}/einlesen/',
            {'fehler': 'Kein Text gefunden.'}, format='json')
        assert antwort.status_code == 200
        angebot.refresh_from_db()
        assert angebot.lesefehler and angebot.positionen.count() == 3

        # Erfolgreiches Einlesen hebt den Fehler auf.
        _einlesen(dienst, angebot)
        angebot.refresh_from_db()
        assert not angebot.lesefehler

    def test_datei_und_rechte(self, dienst, angebot, django_user_model):
        url = f'/api/v1/fremdangebote/{angebot.pk}/datei/'
        assert b''.join(dienst.get(url).streaming_content) == _pdf()

        fremd = APIClient()
        fremd.force_authenticate(django_user_model.objects.create_user('x'))
        assert fremd.get(url).status_code == 403
        assert _einlesen(fremd, angebot).status_code == 403


@pytest.mark.parametrize(('wert', 'text'), [
    ('9.8500', '9.85'), ('0.6850', '0.685'), ('1850.0000', '1850.00'),
    ('-661.6400', '-661.64'), ('0.0085', '0.0085')])
def test_preis_im_eingabefeld(wert, text):
    from erfassung.admin.fremdangebot import PreisWidget
    assert PreisWidget().format_value(Decimal(wert)) == text


class TestPaperless:

    def _post(self, dienst, **weitere):
        return dienst.post('/api/v1/fremdangebote/', {
            'datei': SimpleUploadedFile('scan.pdf', _pdf()),
            'paperless_id': 77, **weitere}, format='multipart')

    def test_anlegen_und_wiederholen(self, dienst, projekt):
        erste = self._post(dienst, projekt=projekt.nummer)
        zweite = self._post(dienst)
        assert (erste.status_code, zweite.status_code) == (201, 200)
        angebot = Fremdangebot.objects.get()
        assert angebot.projekt == projekt
        assert angebot.paperless_id == 77
        assert angebot.pdf and angebot.archiv_id is None

    def test_paperless_als_archiv_ohne_kopie(self, dienst, settings):
        settings.ARCHIV_SYSTEM = 'paperless'
        assert self._post(dienst, projekt='gibt es nicht').status_code == 201
        angebot = Fremdangebot.objects.get()
        assert angebot.archiv_id == 77
        assert not angebot.pdf and angebot.projekt is None


class TestPruefung:

    def _maske(self, client, angebot, **werte):
        angebot.refresh_from_db()
        return client.post(
            reverse('admin:erfassung_fremdangebot_change', args=[angebot.pk]),
            {'version': angebot.version, 'projekt': angebot.projekt_id or '',
             'lieferant': '', 'nummer': 'A-17', 'betrag_netto': '1300.00',
             'geprueft': 'on', 'positionen-TOTAL_FORMS': 0,
             'positionen-INITIAL_FORMS': 0, **werte})

    def test_legt_kontakt_an_und_archiviert(
            self, leitung, dienst, angebot, monkeypatch, projekt,
            django_capture_on_commit_callbacks):
        abgelegt = []
        monkeypatch.setattr(archiv, 'ist_eingerichtet', lambda: True)
        monkeypatch.setattr(
            archiv, 'ablegen', lambda name, inhalt, meta, *, bezeichnung: (
                abgelegt.append((inhalt, meta)) or archiv.Ablage(aufgabe='t1')))
        _einlesen(dienst, angebot, positionen=[])

        with django_capture_on_commit_callbacks(execute=True):
            antwort = self._maske(leitung, angebot)

        assert antwort.status_code == 302
        angebot.refresh_from_db()
        assert angebot.lieferant.name == 'Fenster Huber GmbH'
        assert angebot.lieferant.ist_lieferant
        (inhalt, meta), = abgelegt
        assert inhalt == _pdf()
        assert (meta.dokumenttyp, meta.projektnummer, meta.korrespondent) == (
            'Fremdangebot', projekt.nummer, 'Fenster Huber GmbH')
        assert angebot.archiv_aufgabe == 't1'

        # Der Nachlauf fragt nur die Aufgabe ab.
        monkeypatch.setattr(archiv, 'aufgabe_abfragen',
                            lambda aufgabe: ('success', 4711, ''))
        call_command('eingang_archivieren')
        angebot.refresh_from_db()
        assert (angebot.archiv_id, angebot.archiv_aufgabe) == (4711, '')
        assert len(abgelegt) == 1

    def test_ohne_projekt_oder_lieferant_nicht_geprueft(
            self, leitung, angebot):
        Fremdangebot.objects.update(projekt=None)
        antwort = self._maske(leitung, angebot)
        assert antwort.status_code == 200
        fehler = antwort.context['adminform'].form.errors
        assert set(fehler) == {'projekt', 'lieferant'}

    def test_archiv_nicht_erreichbar(
            self, leitung, dienst, angebot, monkeypatch,
            django_capture_on_commit_callbacks):
        def scheitern(*a, **k):
            raise archiv.ArchivFehler('weg')
        monkeypatch.setattr(archiv, 'ist_eingerichtet', lambda: True)
        monkeypatch.setattr(archiv, 'ablegen', scheitern)
        _einlesen(dienst, angebot, positionen=[])
        with django_capture_on_commit_callbacks(execute=True):
            self._maske(leitung, angebot)
        angebot.refresh_from_db()
        assert angebot.geprueft
        assert list(ABLAGE.offen()) == [angebot]


def test_liste(leitung, dienst, angebot):
    _einlesen(dienst, angebot)
    url = reverse('admin:erfassung_fremdangebot_changelist')
    assert 'A-17' in leitung.get(url).content.decode()
    assert 'A-17' not in leitung.get(
        url, {'stand': 'geprueft'}).content.decode()
