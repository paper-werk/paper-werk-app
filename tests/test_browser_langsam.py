"""Masken auf einem langsamen Server: Klicks, während ein Request läuft.

Die CI führt diese Datei zusätzlich mit ``--browser firefox`` aus, weil
Firefox ein ``submit``-Event aus einem Skript anders behandelt als Chromium.

Gebremst wird im Server, nicht mit ``page.route``, weil dessen Handler im
Thread des Tests läuft und die Klicks mit anhielte. Geklickt wird per Maus,
weil ``Locator.click`` auf laufende Navigationen wartet.
"""

import time

import pytest
from django.core.handlers.base import BaseHandler

from faktura.models import Kontakt
from tests.browserhilfen import _anmelden, _entwurf, _knopf

KONFLIKT = 'Die Daten sind nicht mehr aktuell'


@pytest.fixture
def bremse(monkeypatch):
    """Sekunden je ``(Methode, letztes Pfadsegment)``; ``anfragen`` nennt die
    eingegangenen."""
    class Bremse(dict):
        anfragen: list = []

    sekunden = Bremse()
    sekunden.anfragen = []
    original = BaseHandler.get_response

    def gebremst(self, request):
        art = (request.method, request.path.rstrip('/').rsplit('/', 1)[-1])
        sekunden.anfragen.append(art)
        time.sleep(sekunden.get(art, 0))
        return original(self, request)

    monkeypatch.setattr(BaseHandler, 'get_response', gebremst)
    return sekunden


def _ort(ziel):
    """Klickpunkt, vor dem ersten Klick zu bestimmen: ``bounding_box`` wartet
    wie ``Locator.click`` auf eine laufende Navigation."""
    kasten = ziel.bounding_box()
    return (kasten['x'] + kasten['width'] / 2,
            kasten['y'] + kasten['height'] / 2)


def _sichern(page):
    return page.get_by_role('button', name='Sichern', exact=True).first


@pytest.fixture
def maske(live_server, page, chefin, kunde, bremse):
    beleg = _entwurf(kunde)
    _anmelden(page, live_server.url)
    page.goto(f'{live_server.url}/admin/faktura/auftrag/{beleg.pk}/change/')
    page.wait_for_load_state('networkidle')
    bremse.anfragen.clear()
    return beleg


def _warte_auf(page, bremse, art, anzahl=1):
    for _ in range(100):
        if bremse.anfragen.count(art) >= anzahl:
            return
        page.wait_for_timeout(100)
    raise AssertionError(f'{art} fehlt in {bremse.anfragen}')


@pytest.mark.django_db(transaction=True)
class TestPdfAnzeigen:

    def test_ohne_weiteren_klick(self, page, maske, bremse):
        """Nach einer Eingabe wird einmal gespeichert und die Maske per GET
        neu geladen, ohne die Warnung "Webseite verlassen?"."""
        dialoge = []
        page.on('dialog', lambda d: (dialoge.append(d.type), d.accept()))
        page.fill('#id_betreff', 'Neuer Betreff')

        with page.expect_navigation(timeout=15000):
            _knopf(page, f'/auftrag/{maske.pk}/pdf-ansehen/').click()

        assert bremse.anfragen.count(('POST', 'change')) == 1
        assert ('GET', 'change') in bremse.anfragen
        assert KONFLIKT not in page.content()
        assert dialoge == []
        maske.refresh_from_db()
        assert maske.betreff == 'Neuer Betreff'

    @pytest.mark.parametrize('danach', ['sichern', 'pdf'])
    def test_klick_vor_dem_neuladen(self, page, maske, bremse, danach):
        """Das PDF ist offen, die Maske lädt noch. Ein Klick darf nicht mit
        der alten Version speichern."""
        pdf = _ort(_knopf(page, f'/auftrag/{maske.pk}/pdf-ansehen/'))
        sichern = _ort(_sichern(page))
        bremse['GET', 'change'] = 2
        page.mouse.click(*pdf)
        _warte_auf(page, bremse, ('GET', 'change'))

        with page.expect_navigation(timeout=15000):
            page.mouse.click(*(sichern if danach == 'sichern' else pdf))

        assert KONFLIKT not in page.content()
        assert bremse.anfragen.count(('POST', 'change')) == 1
        assert not page.evaluate('document.body.inert')
        bremse.clear()
        _sichern(page).click()
        page.wait_for_url('**/auftrag/')

    def test_nach_einem_validierungsfehler(self, page, maske, bremse):
        """Die Fehlerseite ist die Antwort auf einen POST. Das Neuladen nach
        dem PDF darf ihn nicht wiederholen."""
        page.evaluate("document.querySelector('#id_leistungsdatum').value = 'x'")
        with page.expect_navigation():
            _sichern(page).click()
        assert page.input_value('#id_leistungsdatum') == 'x'
        page.fill('#id_leistungsdatum', '01.08.2026')
        pdf = _knopf(page, f'/auftrag/{maske.pk}/pdf-ansehen/')
        bremse.anfragen.clear()

        with page.expect_navigation(timeout=15000):
            pdf.click()

        assert not page.locator('.errornote').count()
        assert KONFLIKT not in page.content()
        assert bremse.anfragen.count(('POST', 'change')) == 1

    def test_ungueltige_eingabe_gibt_die_maske_frei(self, page, maske):
        """Schlägt das Speichern fehl, steht der Fehler in einer bedienbaren
        Maske."""
        page.evaluate("document.querySelector('#id_leistungsdatum').value = 'x'")

        with page.expect_navigation(timeout=15000):
            _knopf(page, f'/auftrag/{maske.pk}/pdf-ansehen/').click()

        assert page.input_value('#id_leistungsdatum') == 'x'
        assert not page.evaluate('document.body.inert')


@pytest.mark.django_db(transaction=True)
class TestZweimalSichern:

    def test_aenderungsmaske(self, page, maske, bremse):
        bremse['POST', 'change'] = 2
        sichern = _ort(_sichern(page))
        page.mouse.click(*sichern)
        _warte_auf(page, bremse, ('POST', 'change'))
        page.mouse.click(*sichern)
        page.wait_for_url('**/auftrag/', timeout=15000)

        assert bremse.anfragen.count(('POST', 'change')) == 1

    def test_anlegemaske_legt_einmal_an(
            self, live_server, page, chefin, bremse):
        _anmelden(page, live_server.url)
        page.goto(f'{live_server.url}/admin/faktura/kontakt/add/')
        page.wait_for_load_state('networkidle')
        page.fill('#id_name', 'Doppelt GmbH')
        bremse['POST', 'add'] = 2
        sichern = _ort(_sichern(page))
        page.mouse.click(*sichern)
        _warte_auf(page, bremse, ('POST', 'add'))
        page.mouse.click(*sichern)
        page.wait_for_url(lambda url: '/add/' not in url, timeout=15000)

        assert Kontakt.objects.filter(name='Doppelt GmbH').count() == 1
