"""„Zurück“ auf eine abgesendete Maske und Punkte in Zahlenfeldern."""

from datetime import date
from decimal import Decimal as D

import pytest

from faktura import services
from faktura.models import BelegTyp, Zahlung
from tests.browserhilfen import _anmelden


@pytest.fixture
def browser_context_args(browser_context_args):
    return {**browser_context_args, 'locale': 'de-DE'}


@pytest.fixture
def rechnung(kunde):
    r = services.beleg_anlegen(kunde=kunde, typ=BelegTyp.RECHNUNG,
                               leistungsdatum=date(2026, 8, 1))
    services.position_hinzufuegen(
        beleg=r, bezeichnung='Schrauben', menge=D('1000'), einheit='H87',
        einzelpreis=D('1'), steuersatz='19.00')
    return services.beleg_festschreiben(beleg_id=r.pk)


@pytest.mark.django_db(transaction=True)
class TestZurueck:

    def test_zahlungseingang(self, live_server, page, chefin, rechnung):
        """Regression: Die Maske behielt die Eingaben, das zweite „Sichern“
        buchte die Zahlung noch einmal."""
        _anmelden(page, live_server.url)
        page.wait_for_load_state()
        page.goto(f'{live_server.url}/admin/faktura/zahlung/add/')
        page.locator('#id_datum').fill('02.11.2026')
        page.locator('#id_betrag').fill('100')
        page.locator('#id_zahlername').fill('Bauherr')
        page.locator('[name=_save]').click()
        page.wait_for_url('**/zahlung/')
        assert Zahlung.objects.count() == 1

        page.go_back()
        page.wait_for_function(
            "document.querySelector('#id_zahlername')?.value === ''")
        assert page.locator('#id_betrag').input_value() == ''

    def test_ohne_absenden_bleiben_eingaben(self, live_server, page, chefin):
        _anmelden(page, live_server.url)
        page.wait_for_load_state()
        page.goto(f'{live_server.url}/admin/faktura/zahlung/add/')
        page.locator('#id_zahlername').fill('Bauherr')
        page.goto(f'{live_server.url}/admin/faktura/zahlung/')
        page.go_back()
        page.wait_for_load_state()
        assert page.locator('#id_zahlername').input_value() == 'Bauherr'


@pytest.mark.django_db(transaction=True)
class TestPunktImZahlenfeld:

    @pytest.fixture
    def betrag(self, live_server, page, chefin):
        _anmelden(page, live_server.url)
        page.wait_for_load_state()
        page.goto(f'{live_server.url}/admin/faktura/zahlung/add/')
        feld = page.locator('#id_betrag')
        feld.click()
        return feld

    def test_tausenderpunkt_leert_das_feld(self, page, betrag):
        """Regression: „1.000“ galt als 1."""
        page.keyboard.type('1.000')
        page.keyboard.press('Tab')
        assert betrag.input_value() == ''
        assert betrag.evaluate('f => f.validationMessage')

    @pytest.mark.parametrize('eingabe', ['1000', '12'])
    def test_ohne_punkt(self, page, betrag, eingabe):
        page.keyboard.type(eingabe)
        page.keyboard.press('Tab')
        assert betrag.input_value() == eingabe

    def test_punkt_wieder_geloescht(self, page, betrag):
        page.keyboard.type('1.')
        page.keyboard.press('Backspace')
        page.keyboard.type('5')
        page.keyboard.press('Tab')
        assert betrag.input_value() == '15'

    def test_sichern_ohne_das_feld_zu_verlassen(self, page, betrag):
        """Regression: Der Klick speicherte mit leerem Feld."""
        page.locator('#id_zahlername').fill('Bauherr')
        betrag.click()
        page.keyboard.type('1.000')
        page.locator('[name=_save]').click()
        page.wait_for_timeout(500)
        assert page.url.endswith('/add/')
        assert page.locator('#id_zahlername').input_value() == 'Bauherr'

        betrag.fill('1000')
        with page.expect_request(lambda r: r.method == 'POST'):
            page.locator('[name=_save]').click()
