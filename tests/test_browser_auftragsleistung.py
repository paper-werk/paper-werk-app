"""Browsertests der Auswahl „Leistung aus dem Auftrag“."""

from datetime import date
from decimal import Decimal as D

import pytest

from faktura import services
from faktura.models import (
    Abnahme,
    Abnahmeart,
    BelegTyp,
    Projekt,
)
from tests.browserhilfen import _anmelden


@pytest.fixture
def schluss(kunde):
    projekt = Projekt.objects.create(nummer='2026-901', bezeichnung='Haus',
                                     kunde=kunde)
    auftrag = services.beleg_anlegen(projekt=projekt, typ=BelegTyp.AUFTRAG)
    for text, menge, optional in (('Schalung', '85', False),
                                  ('Schneefang', '12', True)):
        services.position_hinzufuegen(
            beleg=auftrag, bezeichnung=text, menge=D(menge), einheit='MTK',
            einzelpreis=D('10'), steuersatz='19.00', optional=optional)
    services.beleg_festschreiben(beleg_id=auftrag.pk)
    abnahme = Abnahme.objects.create(
        auftrag=auftrag, art=Abnahmeart.GESAMT,
        abgenommen_am=date(2026, 9, 20))
    return services.rechnung_aus_abnahme(abnahme_id=abnahme.pk)


@pytest.mark.django_db(transaction=True)
class TestAuswahl:

    @pytest.fixture
    def seite(self, live_server, page, chefin, schluss):
        _anmelden(page, live_server.url)
        page.wait_for_load_state()
        page.goto(f'{live_server.url}/admin/faktura/schlussrechnung/'
                  f'{schluss.pk}/auftragsleistung/')
        return page

    def test_zurueck_und_noch_einmal(self, seite, schluss):
        """Regression: Chromium stellte Haken und Menge auf der neu geladenen
        Seite wieder her; 40 m² standen zweimal in der Rechnung."""
        seite.locator('input[type=number]').first.fill('40')
        seite.get_by_role('button', name='Übernehmen').click()
        seite.get_by_text('1 Position übernommen').wait_for()

        seite.go_back()
        seite.wait_for_load_state()
        seite.get_by_role('button', name='Übernehmen').click()
        seite.wait_for_load_state()

        assert schluss.positionen.get().menge == D('40')

    def test_alle_ohne_optionale(self, seite, schluss):
        seite.locator('[data-alle]').check()
        assert [z.is_checked() for z in
                seite.locator('tbody input[type=checkbox]').all()] == [
            True, False]
