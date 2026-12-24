"""Formatierung von Dauer (``erfassung/formate.py``), ohne Datenbank."""

import pytest

from erfassung.formate import dauer_zeigen


class TestDauerZeigen:

    @pytest.mark.parametrize('minuten, text', [
        (90, '1:30'),
        (45, '0:45'),
        (480, '8:00'),
        (5, '0:05'),
        (1440, '24:00'),
    ])
    def test_immer_zweistellige_minuten(self, minuten, text):
        assert dauer_zeigen(minuten) == text
