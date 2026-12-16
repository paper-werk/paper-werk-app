"""``docs/konfiguration.md`` nennt genau die Umgebungsvariablen, die die
Settings lesen.

Die Settings-Module werden unter eigenem Namen neu ausgeführt, während
``environ.Env.get_value`` jeden gelesenen Namen protokolliert. Alle
Lesezugriffe von django-environ (``env()``, ``env.bool()``, ``env.db()``
usw.) laufen über ``get_value``; so zählen auch Namen, die erst zur Laufzeit
gebildet werden (``<PRAEFIX>EMAIL_HOST``, ``NEXTCLOUD_PFAD_<TYP>``). Ein
Durchsuchen des Quelltexts fände sie nicht.
"""

import importlib.util
import re
from pathlib import Path

import environ
import pytest

WURZEL = Path(__file__).resolve().parents[2]
SETTINGS = WURZEL / 'paperwerk' / 'settings'
REFERENZ = WURZEL / 'docs' / 'konfiguration.md'

#: Zeile der Referenz: ``| `NAME` | ...``.
_EINTRAG = re.compile(r'^\| `([A-Z][A-Z0-9_]*)` \|', re.MULTILINE)


def _ausfuehren(datei: str) -> None:
    """Führt ein Settings-Modul als Untermodul von ``paperwerk.settings``
    aus, damit seine relativen Imports greifen."""
    spec = importlib.util.spec_from_file_location(
        f'paperwerk.settings._referenz_{datei}', SETTINGS / f'{datei}.py')
    modul = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modul)


@pytest.fixture
def gelesen(monkeypatch):
    """Namen aller Variablen, die base.py, dev.py und prod.py lesen."""
    namen = set()
    original = environ.Env.get_value

    def protokollieren(self, var, *args, **kwargs):
        namen.add(var)
        return original(self, var, *args, **kwargs)

    monkeypatch.setattr(environ.Env, 'get_value', protokollieren)
    # Zweige, die nur mit gesetztem Postausgang lesen (EMAIL_PORT,
    # <PRAEFIX>EMAIL_FROM). Ohne .env, etwa in der CI, ist keiner gesetzt.
    monkeypatch.setenv('EMAIL_HOST', 'smtp.invalid')
    monkeypatch.setenv('ANGEBOT_EMAIL_HOST', 'smtp.invalid')
    monkeypatch.setenv('RECHNUNG_EMAIL_HOST', 'smtp.invalid')
    for datei in ('base', 'dev', 'prod'):
        _ausfuehren(datei)
    return namen


def test_referenz_nennt_jede_gelesene_variable(gelesen):
    dokumentiert = set(_EINTRAG.findall(REFERENZ.read_text(encoding='utf-8')))

    assert sorted(gelesen - dokumentiert) == [], 'fehlen in docs/konfiguration.md'
    assert sorted(dokumentiert - gelesen) == [], 'werden nicht mehr gelesen'
