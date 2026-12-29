"""Datei einer eingelesenen E-Rechnung: Ablage, Archiv, Ansicht."""

import hashlib
from importlib import import_module

import pytest
from django.apps import apps
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.urls import reverse

from erfassung.models import Eingangsrechnung
from erfassung.services import (
    eingangsrechnung_aus_archiv,
    eingangsrechnung_aus_archiv_erechnung,
    eingangsrechnung_aus_xml,
)
from faktura import archiv

from .test_erechnung import cii
from .test_erechnung_archiv import pdf_mit_xml

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _umgebung(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path
    settings.ARCHIV_SYSTEM = 'nextcloud'
    settings.PAPERLESS_ANSICHT_URL = 'http://paperless.example'


@pytest.fixture
def abgelegt(monkeypatch):
    """Archiv, das jedes Dokument sofort mit Nummer 900 ablegt."""
    aufrufe = []

    def ablegen(name, inhalt, metadaten, *, bezeichnung):
        aufrufe.append((inhalt, metadaten))
        return archiv.Ablage(archiv_id=900)
    monkeypatch.setattr(archiv, 'ist_eingerichtet', lambda: True)
    monkeypatch.setattr(archiv, 'ablegen', ablegen)
    return aufrufe


@pytest.fixture
def leitung(client, django_user_model):
    client.force_login(django_user_model.objects.create_superuser('chefin'))
    return client


def test_pdf_bleibt_und_geht_ins_archiv(
        abgelegt, projekt, django_capture_on_commit_callbacks):
    daten = pdf_mit_xml()
    with django_capture_on_commit_callbacks(execute=True):
        rechnung, _ = eingangsrechnung_aus_xml(daten=daten, projekt=projekt)

    rechnung.refresh_from_db()
    assert rechnung.datei.read() == daten
    assert rechnung.datei_sha256 == hashlib.sha256(daten).hexdigest()
    (inhalt, meta), = abgelegt
    assert inhalt == daten
    assert (meta.dokumenttyp, meta.belegnummer, meta.projektnummer) == (
        'Eingangsrechnung', rechnung.nummer, projekt.nummer)
    # Kein Dokument aus Paperless, also darf kein Workflow sie ändern.
    assert rechnung.archiv_id == 900 and not rechnung.kommt_aus_dem_archiv


def test_xml_bleibt_nur_hier(abgelegt, django_capture_on_commit_callbacks):
    with django_capture_on_commit_callbacks(execute=True):
        rechnung, _ = eingangsrechnung_aus_xml(daten=cii())
    assert rechnung.datei.name.endswith('.xml')
    call_command('eingang_archivieren')
    assert abgelegt == []


def test_nachlauf_nach_ausfall(abgelegt, monkeypatch,
                               django_capture_on_commit_callbacks):
    monkeypatch.setattr(archiv, 'ist_eingerichtet', lambda: False)
    with django_capture_on_commit_callbacks(execute=True):
        rechnung, _ = eingangsrechnung_aus_xml(daten=pdf_mit_xml())
    assert abgelegt == []

    monkeypatch.setattr(archiv, 'ist_eingerichtet', lambda: True)
    call_command('eingang_archivieren')
    call_command('eingang_archivieren')
    rechnung.refresh_from_db()
    assert rechnung.archiv_id == 900 and len(abgelegt) == 1


class TestAusPaperless:

    def test_nextcloud_speichert_selbst(self):
        rechnung, _ = eingangsrechnung_aus_archiv_erechnung(
            daten=pdf_mit_xml(), paperless_id=463)
        assert rechnung.paperless_id == 463
        assert rechnung.archiv_id is None and rechnung.datei

    def test_paperless_als_archiv_ohne_kopie(self, settings):
        settings.ARCHIV_SYSTEM = 'paperless'
        rechnung, _ = eingangsrechnung_aus_archiv_erechnung(
            daten=pdf_mit_xml(), paperless_id=463)
        assert rechnung.archiv_id == rechnung.paperless_id == 463
        assert not rechnung.datei

    def test_link_ohne_datei_zeigt_auf_paperless(self):
        """Regression: Neben Nextcloud als Archiv zeigte der Link mit der
        Nummer aus Paperless auf eine fremde Datei."""
        rechnung, _ = eingangsrechnung_aus_archiv(
            paperless_id=463, lieferant='Huber', nummer='1',
            datum='2026-12-01', betrag_netto='10.00')
        assert rechnung.archiv_adresse == (
            'http://paperless.example/documents/463/details')


class TestAnsicht:

    def test_hochladen_und_ansehen(self, leitung):
        daten = pdf_mit_xml()
        antwort = leitung.post(
            reverse('admin:erfassung_eingangsrechnung_liste_erechnung'),
            {'datei': SimpleUploadedFile('r.pdf', daten), 'projekt': ''})
        rechnung = Eingangsrechnung.objects.get()
        url = reverse('admin:erfassung_eingangsrechnung_datei',
                      args=[rechnung.pk])
        assert url in leitung.get(antwort.url).content.decode()
        assert b''.join(leitung.get(url).streaming_content) == daten

    def test_ohne_recht(self, client, django_user_model):
        rechnung, _ = eingangsrechnung_aus_xml(daten=cii())
        client.force_login(django_user_model.objects.create_user(
            'x', is_staff=True))
        assert client.get(reverse(
            'admin:erfassung_eingangsrechnung_datei',
            args=[rechnung.pk])).status_code == 403


@pytest.mark.parametrize(('system', 'archiv_id'), [
    ('nextcloud', None), ('paperless', 463), ('', 463)])
def test_migration_trennt_die_nummern(settings, kunde, system, archiv_id):
    settings.ARCHIV_SYSTEM = system
    rechnung = Eingangsrechnung.objects.create(
        lieferant=kunde, nummer='1', datum='2026-12-01', betrag_netto=1,
        archiv_id=463)
    import_module('erfassung.migrations.0037_eingangsrechnung_datei'
                  ).paperless_id_fuellen(apps, None)
    rechnung.refresh_from_db()
    assert (rechnung.paperless_id, rechnung.archiv_id) == (463, archiv_id)
