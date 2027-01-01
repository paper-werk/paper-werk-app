"""Zuschläge und pauschale Abschläge in der Auftragsakte. Regression (#274):
Nach der Schlussrechnung blieben die Nebenkosten offen, und pauschale
Abschläge fehlten."""

from decimal import Decimal as D

import pytest

from auswertung import auftragsakte, ergebnisse
from faktura import services
from faktura.models import BelegTyp
from faktura.tests.test_auftragsleistung import uebernehmen
from faktura.tests.test_vollstaendigkeit import (  # noqa: F401
    TAG,
    abnahme,
    abschlag,
    auftrag,
    eintragen,
    fest,
    leistung,
    pos,
    projekt,
    rechnung,
    zuschlag,
)

pytestmark = pytest.mark.django_db

STD = {'einheit': 'HUR'}


@pytest.fixture
def haus(projekt):  # noqa: F811
    """Montage 4.000, Dach 10.000, Nebenkosten 420."""
    return auftrag(projekt, leistung('10', 'Montage', '50', '80', **STD),
                   leistung('20', 'Dach', '1', '10000'),
                   zuschlag('90', 'Nebenkosten', '3'))


def _rechnungen(a):
    return [(z['beleg'].rechnungsart, z['netto'])
            for z in auftragsakte._rechnungen(a, True)]


def _nebenkosten(stand):
    return next(p for p in stand.posten
                if p.position.bezeichnung == 'Nebenkosten')


def _gewoehnlich(a, *zeilen):
    n = services.beleg_anlegen(projekt=a.projekt, typ=BelegTyp.RECHNUNG,
                               steuerliches_leistungsdatum=TAG)
    eintragen(n, *zeilen)
    return fest(n)


def test_nach_der_schlussrechnung(haus):
    """Das Beispiel aus #274."""
    abschlag(haus.projekt, leistung('1', 'Abschlagszahlung', '1', '3000'))
    abschlag(haus.projekt, leistung('10', 'Montage', '10', '80',
                                    pos(haus, '10'), **STD))
    s = rechnung(abnahme(haus))
    uebernehmen(s)
    fest(s)

    stand = ergebnisse.auftragsstand(haus)

    assert (stand.berechnet, stand.offen, stand.fortschritt) == (
        D('14420'), D('0'), 100)
    assert _nebenkosten(stand).fortschritt == 100
    assert _nebenkosten(stand).offen == 0
    assert _rechnungen(haus) == [('abschlag', D('3000')),
                                 ('abschlag', D('824')),
                                 ('schluss', D('14420'))]


def test_teilrechnung(haus):
    """Nur die Montage berechnet: 120 von 420 Nebenkosten."""
    _gewoehnlich(haus, leistung('10', 'Montage', '50', '80', pos(haus, '10'),
                                **STD))

    stand = ergebnisse.auftragsstand(haus)

    assert (stand.berechnet, stand.offen) == (D('4120'), D('10300'))
    assert _nebenkosten(stand).fortschritt == 28


def test_rechnung_ueber_zwei_auftraege(haus):
    """Dieselben Nebenkosten in beiden Aufträgen, eine Zeile in der
    Rechnung: je Auftrag nur sein Anteil."""
    zaun = auftrag(haus.projekt, leistung('10', 'Zaun', '1', '1000'),
                   zuschlag('90', 'Nebenkosten', '3'))
    _gewoehnlich(haus, leistung('10', 'Dach', '1', '10000', pos(haus, '20')),
                 leistung('20', 'Zaun', '1', '1000', pos(zaun, '10')))

    assert ergebnisse.auftragsstand(haus).berechnet == D('10300')
    assert ergebnisse.auftragsstand(zaun).berechnet == D('1030')
    assert _rechnungen(zaun) == [('normal', D('1030'))]


def test_pauschaler_abschlag_bei_zwei_auftraegen(haus):
    """Zu welchem Auftrag er gehört, zeigt erst die Schlussrechnung."""
    zaun = auftrag(haus.projekt, leistung('10', 'Zaun', '1', '1000'))
    abschlag(haus.projekt, leistung('1', 'Abschlagszahlung', '1', '3000'))
    assert _rechnungen(haus) == _rechnungen(zaun) == []

    s = rechnung(abnahme(haus))
    uebernehmen(s)
    fest(s)

    assert ('abschlag', D('3000')) in _rechnungen(haus)
    assert _rechnungen(zaun) == []


def test_zuschlaege_je_titel(projekt):  # noqa: F811
    """Gleicher Name, verschiedener Bezug."""
    a = auftrag(projekt, leistung('01.10', 'Planung', '1', '1000'),
                leistung('02.10', 'Bau', '1', '2000'),
                zuschlag('01.90', 'Nebenkosten', '3', '01'),
                zuschlag('02.90', 'Nebenkosten', '5', '02'))
    _gewoehnlich(a, leistung('02.10', 'Bau', '1', '2000', pos(a, '02.10')))

    stand = ergebnisse.auftragsstand(a)

    assert stand.berechnet == D('2100')
    assert {p.position.position: p.fortschritt for p in stand.posten} == {
        '01.10': 0, '02.10': 100, '01.90': 0, '02.90': 100}
