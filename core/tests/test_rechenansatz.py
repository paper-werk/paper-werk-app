"""Rechenansatz: Grammatik, Rundung, Fehler."""

from decimal import Decimal

import pytest

from core.rechenansatz import (
    MAX_LAENGE,
    MAX_TIEFE,
    AnsatzFehler,
    auswerten,
    ist_rechnung,
)


@pytest.mark.parametrize('text, stellen, ergebnis', [
    ('4+3*(16-5)', 6, '37'),
    ('=(6+6+4,2+4,2)*3', 6, '61.2'),
    ('19,12/100', 4, '0.1912'),
    ('(1,13*1,2/0,8+10*65/118)*1,2', 4, '8.6442'),
    ('(1,13*1,2/0,8+10*65/118)*1,2', 6, '8.644169'),
    ('0,15*0,15*5', 6, '0.1125'),
    ('55*(1/60*15)', 6, '13.75'),
    ('4*20', 6, '80'),
    # Gleichrangige Operatoren von links nach rechts.
    ('100/10/2', 6, '5'),
    ('10-3-2', 6, '5'),
    ('100/10*2', 6, '20'),
    # Vorzeichen.
    ('-3+5', 6, '2'),
    ('5*-(2-4)', 6, '10'),
    ('5--3', 6, '8'),
    # Schreibweisen.
    ('  1 +\t2 ', 6, '3'),
    (',5*2', 6, '1'),
    ('= 12,50', 4, '12.5'),
    ('0', 6, '0'),
])
def test_ergebnis(text, stellen, ergebnis):
    assert auswerten(text, stellen) == Decimal(ergebnis)


@pytest.mark.parametrize('text, stellen, ergebnis', [
    # Ohne Zwischenrundung; mit Decimal käme 1,999… und beim zweiten Fall
    # 0,4999… heraus, auf ganze Zahlen gerundet also 0 statt 1.
    ('1/3*6', 6, '2'),
    ('1/3*1,5', 0, '1'),
    # Die Hälfte aufwärts, auch bei gerader Ziffer davor.
    ('0,00005', 4, '0.0001'),
    ('0,00025', 4, '0.0003'),
    ('0,00024999', 4, '0.0002'),
    ('2/3', 6, '0.666667'),
])
def test_einmal_kaufmaennisch_gerundet(text, stellen, ergebnis):
    assert auswerten(text, stellen) == Decimal(ergebnis)


@pytest.mark.parametrize('text', [
    '', '   ', '=', '1.250', '4+', '*4', '(3', '3)', '()', '5/0', '5/(2-2)',
    '3-5', 'a*2', '2**3', '1e5', '2 3', '5,', '1,2,3', '==2', '2(3)',
    '__import__("os")', '٣*2',
])
def test_ungueltig(text):
    with pytest.raises(AnsatzFehler):
        auswerten(text, 6)


def test_grenzen():
    lang = '1' + '+1' * 99
    assert auswerten(lang, 0) == 100
    with pytest.raises(AnsatzFehler):
        auswerten('1' * (MAX_LAENGE + 1), 0)

    tief = '(' * MAX_TIEFE + '7' + ')' * MAX_TIEFE
    assert auswerten(tief, 0) == 7
    with pytest.raises(AnsatzFehler):
        auswerten(f'({tief})', 0)
    # Nebeneinander stehende Klammern zählen nicht als Tiefe.
    assert auswerten('+'.join(['(1)'] * (MAX_TIEFE + 5)), 0) == MAX_TIEFE + 5


@pytest.mark.parametrize('text, erwartet', [
    ('', False), ('12', False), ('= 12,5', False), (',5', False),
    ('12*2', True), ('-3', True), ('(4)', True),
])
def test_ist_rechnung(text, erwartet):
    assert ist_rechnung(text) is erwartet
