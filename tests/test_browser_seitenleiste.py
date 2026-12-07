"""Aufgeklappte Abschnitte der Seitenleiste nach einem Seitenwechsel
(``core/static/core/js/menue_offen.js``)."""

import pytest
from django.urls import reverse

from tests.browserhilfen import _anmelden


def _abschnitt(page, titel):
    return page.locator('#nav-sidebar-apps > div').filter(
        has=page.locator('h2', has_text=titel))


def _offen(page, titel) -> bool:
    return _abschnitt(page, titel).locator('ol').is_visible()


def _klappen(page, titel):
    _abschnitt(page, titel).locator('h2').click()


def _oeffnen(page, url, pfad):
    page.goto(f'{url}{pfad}')
    page.wait_for_load_state('load')


@pytest.mark.django_db(transaction=True)
class TestSeitenleisteBleibtOffen:

    @pytest.fixture(autouse=True)
    def angemeldet(self, live_server, page, chefin):
        # Unfold zeigt die Seitenleiste erst ab der Breite xl fest an.
        page.set_viewport_size({'width': 1440, 'height': 900})
        _anmelden(page, live_server.url)
        _oeffnen(page, live_server.url, reverse('admin:index'))

    def test_aufgeklappter_abschnitt_bleibt_offen(self, page, live_server):
        assert not _offen(page, 'Stammdaten')
        _klappen(page, 'Stammdaten')

        _oeffnen(page, live_server.url, reverse('admin:faktura_projekt_changelist'))

        assert _offen(page, 'Stammdaten')
        assert _offen(page, 'Projekte')

    def test_zugeklappter_abschnitt_bleibt_zu(self, page, live_server):
        _klappen(page, 'Stammdaten')
        _oeffnen(page, live_server.url, reverse('admin:faktura_projekt_changelist'))
        _klappen(page, 'Stammdaten')

        _oeffnen(page, live_server.url, reverse('admin:index'))

        assert not _offen(page, 'Stammdaten')

    def test_abschnitt_der_aktuellen_seite_ist_offen(self, page, live_server):
        """Auch wenn er vorher von Hand zugeklappt wurde."""
        _oeffnen(page, live_server.url, reverse('admin:faktura_projekt_changelist'))
        _klappen(page, 'Projekte')

        _oeffnen(page, live_server.url, reverse('admin:faktura_angebot_changelist'))

        assert _offen(page, 'Projekte')
