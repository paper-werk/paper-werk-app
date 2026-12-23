"""Anpassungsordner je Installation (docs/anpassung.md, core/anpassung.py)."""

import copy
from decimal import Decimal

import pytest
from django.core.checks import run_checks
from django.core.management import call_command

from core import anpassung
from faktura import pdf, services
from faktura.models import BelegTyp, Kontakt

ANGEBOT = 'faktura/pdf/angebot.html'


@pytest.fixture
def ordner(tmp_path, settings):
    """Leerer Anpassungsordner, in ``TEMPLATES['DIRS']`` vorn wie in
    base.py. Die Änderung der Einstellung setzt die Template-Engines
    zurück."""
    settings.PAPERWERK_ANPASSUNG = tmp_path
    templates = copy.deepcopy(settings.TEMPLATES)
    templates[0]['DIRS'] = [tmp_path / 'templates', *templates[0]['DIRS'][1:]]
    settings.TEMPLATES = templates
    return tmp_path / 'templates'


def _datei(ordner, name, inhalt):
    datei = ordner / name
    datei.parent.mkdir(parents=True, exist_ok=True)
    datei.write_text(inhalt, encoding='utf-8')


def _befunde():
    # Ohne Datenbanken, weil der Check eines GeneratedField
    # (``Katalogposition.einzelpreis``) die PostgreSQL-Version abfragt.
    return [m for m in run_checks(databases=[]) if m.id == 'paperwerk.W003']


@pytest.mark.django_db
def test_override_ersetzt_einen_block_der_rest_bleibt(ordner):
    _datei(ordner, ANGEBOT,
           '{% extends "faktura/pdf/angebot.html" %}'
           '{% block zahlungshinweis %}<p>Gültig bis Ende des Monats.</p>'
           '{% endblock %}')
    kunde = Kontakt.anlegen(nummer='K-1', name='Muster', strasse='Weg 1',
                            plz='84028', ort='Landshut')
    beleg = services.beleg_anlegen(kunde=kunde, typ=BelegTyp.ANGEBOT)
    services.position_hinzufuegen(
        beleg=beleg, position='1', bezeichnung='Dachstuhl',
        menge=Decimal('1'), einheit='C62', einzelpreis=Decimal('100.00'),
        steuersatz='19.00')

    html = pdf.beleg_als_html(beleg)

    assert 'Gültig bis Ende des Monats.' in html
    assert '30 Tage' not in html
    assert 'Angebotsnummer' in html
    assert 'Dachstuhl' in html


def test_ohne_ordner_nichts(tmp_path, settings):
    settings.PAPERWERK_ANPASSUNG = tmp_path / 'fehlt'

    assert anpassung.pruefen() == []
    assert _befunde() == []


def test_gueltiger_override_ohne_befund(ordner):
    _datei(ordner, ANGEBOT,
           '{% extends "faktura/pdf/angebot.html" %}'
           '{% block stil %}<style>h1 { color: red; }</style>{% endblock %}'
           '{% block zahlungshinweis %}{% endblock %}')

    [override] = anpassung.pruefen()

    assert override.erweitert == ANGEBOT
    assert override.bloecke == ['stil', 'zahlungshinweis']
    assert override.befunde == []
    assert _befunde() == []


def test_fehlender_block_wird_gemeldet(ordner):
    _datei(ordner, ANGEBOT,
           '{% extends "faktura/pdf/angebot.html" %}'
           '{% block deckblatt %}x{% endblock %}')

    [override] = anpassung.pruefen()

    assert len(override.befunde) == 1
    assert 'deckblatt' in override.befunde[0]
    assert len(_befunde()) == 1


def test_template_ohne_original_wird_gemeldet(ordner):
    _datei(ordner, 'faktura/pdf/angbot.html',
           '{% extends "faktura/pdf/angebot.html" %}')

    [override] = anpassung.pruefen()

    assert len(override.befunde) == 1
    assert len(_befunde()) == 1


def test_vollstaendiger_ersatz_ohne_befund(ordner):
    _datei(ordner, 'faktura/pdf/_fusszeile.html', '<footer>eigen</footer>')

    [override] = anpassung.pruefen()

    assert override.erweitert == ''
    assert override.befunde == []


def test_syntaxfehler_wird_gemeldet(ordner):
    _datei(ordner, ANGEBOT, '{% extends "faktura/pdf/angebot.html" %}'
                            '{% block stil %}')

    [override] = anpassung.pruefen()

    assert len(override.befunde) == 1


def test_kommando_endet_bei_befund_mit_status_1(ordner):
    _datei(ordner, ANGEBOT,
           '{% extends "faktura/pdf/angebot.html" %}'
           '{% block deckblatt %}x{% endblock %}')

    with pytest.raises(SystemExit) as ende:
        call_command('anpassung')

    assert ende.value.code == 1
