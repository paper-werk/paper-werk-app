"""Meldungen über einer Maske ausblenden (templates/unfold/helpers/messages.html)."""

import pytest
from django.contrib import messages

from faktura.admin.gemeinsam import AktionNachDemSichern
from tests.browserhilfen import _anmelden, _entwurf


@pytest.fixture
def maske(live_server, page, chefin, kunde, monkeypatch):
    """Gesicherte Maske mit Warnung, Erfolgsmeldung und Fehler."""
    original = AktionNachDemSichern.response_change

    def mit_meldungen(admin, request, obj):
        messages.warning(request, 'Anschrift unvollständig')
        messages.error(request, 'Kein Steuersatz')
        return original(admin, request, obj)

    monkeypatch.setattr(AktionNachDemSichern, 'response_change', mit_meldungen)
    beleg = _entwurf(kunde)
    _anmelden(page, live_server.url)
    page.goto(f'{live_server.url}/admin/faktura/auftrag/{beleg.pk}/change/')
    page.wait_for_load_state('load')
    with page.expect_navigation(wait_until='load'):
        page.locator('[name="_continue"]').click()
    return page


@pytest.mark.django_db(transaction=True)
class TestMeldungenAusblenden:

    def test_nur_die_angeklickte_verschwindet_und_eingaben_bleiben(self, maske):
        betreff = maske.locator('[name="betreff"]')
        betreff.fill('Noch nicht gesichert')
        adresse = maske.url
        meldungen = maske.locator('.pw-meldung')
        assert meldungen.count() == 3

        meldungen.filter(has_text='Anschrift').get_by_role('button').click()

        assert meldungen.count() == 2
        assert meldungen.filter(has_text='Anschrift').count() == 0
        assert betreff.input_value() == 'Noch nicht gesichert'
        assert maske.url == adresse

    def test_fehler_bleibt_stehen(self, maske):
        fehler = maske.locator('.pw-meldung').filter(has_text='Kein Steuersatz')
        assert fehler.get_by_role('button').count() == 0

    def test_ohne_meldungen_bleibt_keine_luecke(self, maske):
        maske.evaluate("document.querySelector('.pw-meldung:not(:has(button))').remove()")
        liste = maske.locator('ul:has(> .pw-meldung)')
        assert liste.count() == 1

        for _ in range(2):
            maske.locator('.pw-meldung button').first.click()

        assert liste.count() == 0
