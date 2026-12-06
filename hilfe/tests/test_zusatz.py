"""Hilfetexte aus Zusatz-Apps: Reihenfolge, Verweise, Anker-Kollisionen, PDF.

Die Test-Apps ``hilfe/tests/zusatz`` und ``hilfe/tests/kollision`` hängt
``installiert`` an ``apps.get_app_configs()`` an. ``override_settings`` mit
``INSTALLED_APPS`` ginge nicht, weil es ``ready()`` aller Apps erneut
aufruft und ``core/erweiterungen.py`` doppelte Anmeldungen ablehnt.
``anleitung()`` cacht ohne ``DEBUG`` je Prozess, deshalb leert
``installiert`` den Cache vor und nach dem Test.
"""

import re

import pytest
from django.apps import AppConfig, apps
from django.core.management import CommandError, call_command
from django.test import override_settings
from pypdf import PdfReader

from hilfe import texte
from hilfe.checks import anker_eindeutig

ZUSATZ = 'hilfe.tests.zusatz'
KOLLISION = 'hilfe.tests.kollision'


@pytest.fixture
def installiert(monkeypatch):
    """Installiert Test-Apps; ``zusatzapps`` steht für
    ``PAPERWERK_ZUSATZAPPS``, Vorgabe sind die installierten Test-Apps."""
    vorhanden = apps.get_app_configs
    einstellungen = []

    def installieren(*namen, zusatzapps=None):
        neu = [AppConfig.create(name) for name in namen]
        monkeypatch.setattr(apps, 'get_app_configs',
                            lambda: [*vorhanden(), *neu])
        einstellung = override_settings(PAPERWERK_ZUSATZAPPS=list(
            namen if zusatzapps is None else zusatzapps))
        einstellung.enable()
        einstellungen.append(einstellung)
        texte._gecacht.cache_clear()

    yield installieren
    for einstellung in reversed(einstellungen):
        einstellung.disable()
    texte._gecacht.cache_clear()


def _kapitel(anleitung):
    return [kapitel['name'] for kapitel in anleitung.inhalt]


def test_kapitel_der_zusatz_app_steht_nach_dem_kern(installiert):
    kern = _kapitel(texte._rendern())
    installiert(ZUSATZ)

    anleitung = texte._rendern()

    assert _kapitel(anleitung) == [*kern, 'Regieberichte']
    assert {'regieberichte', 'regiebericht-fotos'} <= anleitung.anker
    assert anleitung.zusatz_anker == {'regieberichte', 'regiebericht-fotos'}


def test_ohne_eintrag_in_zusatzapps_fehlt_das_kapitel(installiert):
    installiert(ZUSATZ, zusatzapps=[])

    anleitung = texte._rendern()

    assert 'Regieberichte' not in _kapitel(anleitung)
    assert 'regieberichte' not in anleitung.anker


def test_verweis_der_zusatz_app_auf_den_kern_hat_ein_ziel(installiert):
    installiert(ZUSATZ)

    html = texte._rendern().html

    assert 'href="#arbeitstag"' in html
    assert 'id="arbeitstag"' in html
    tot = set(re.findall(r'href="#([^"]+)"', html)) - texte._rendern().anker
    assert not tot


def test_ohne_kollision_keine_warnung(installiert):
    installiert(ZUSATZ)

    assert anker_eindeutig(None) == []


def test_kollisionen_ergeben_warnungen(installiert):
    installiert(KOLLISION)

    meldungen = {(meldung.id, meldung.msg.split('„')[1].split('“')[0])
                 for meldung in anker_eindeutig(None)}

    assert ('hilfe.W001', 'angebot') in meldungen
    assert ('hilfe.W002', 'zahlungszuordnung') in meldungen


def test_pdf_ohne_ziel_bricht_mit_zusatztexten_ab(installiert, db):
    installiert(ZUSATZ)

    with pytest.raises(CommandError):
        call_command('hilfe_pdf')


def test_pdf_mit_ziel_enthaelt_das_kapitel_der_zusatz_app(installiert, db,
                                                          tmp_path):
    installiert(ZUSATZ)
    ziel = tmp_path / 'anleitung.pdf'

    call_command('hilfe_pdf', ziel=ziel)

    text = '\n'.join(seite.extract_text() for seite in PdfReader(ziel).pages)
    assert 'Regieberichte' in text
    assert 'Rechte' in text
