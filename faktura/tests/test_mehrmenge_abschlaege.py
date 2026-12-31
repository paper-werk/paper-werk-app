"""Schlussrechnung nach Abschlägen, die nach Zeit und nach Wochen über die
beauftragte Menge hinausgehen, neben nie berechneten Positionen."""

from decimal import Decimal as D

import pytest

from faktura import services

from .test_vollstaendigkeit import (  # noqa: F401
    abnahme,
    abschlag,
    auftrag,
    eintragen,
    fest,
    leistung,
    pos,
    projekt,
    pruefung,
    rechnung,
)

pytestmark = pytest.mark.django_db


@pytest.fixture
def schluss(projekt):  # noqa: F811
    a = auftrag(projekt,
                leistung('10', 'Aushub', '1', '5000'),
                leistung('20', 'Handschachtung', '50', '80', einheit='HUR'),
                leistung('30', 'Wasserhaltung', '10', '1000', einheit='WEE'),
                leistung('40', 'Rückbau', '1', '3000'),
                leistung('50', 'Zusatzpumpe', '0', '500', einheit='WEE',
                         optional=True))
    abschlag(projekt,
             leistung('10', 'Aushub', '1', '5000', pos(a, '10')),
             leistung('20', 'Handschachtung', '60', '80', pos(a, '20'), 'HUR'),
             leistung('30', 'Wasserhaltung', '8', '1000', pos(a, '30'), 'WEE'))
    abschlag(projekt,
             leistung('20', 'Handschachtung', '20', '80', pos(a, '20'), 'HUR'),
             leistung('30', 'Wasserhaltung', '12', '1000', pos(a, '30'), 'WEE'),
             leistung('50', 'Zusatzpumpe', '4', '500', pos(a, '50'), 'WEE'),
             leistung('60', 'Anfahrt', '1', '300'))
    return rechnung(abnahme(a))


def test_mehrmenge_bleibt_vollstaendig(schluss):
    """Leistung 5.000 + 80 × 80 + 20 × 1.000 + 4 × 500 = 33.400, Abschläge
    17.800 + 15.900. Die von Hand geschriebenen 300 fehlen und werden genannt."""
    assert {p.position: p.menge
            for p in schluss.positionen.filter(ist_abzug=False)} == {
        '10': D('1'), '20': D('80'), '30': D('20'), '50': D('4')}
    p = pruefung(schluss)
    assert (p.leistung, p.netto) == (D('33400'), D('-300'))


def test_nie_berechnetes_und_handzeile_als_fehlbetrag(schluss,
                                                     mit_bestaetigung):
    p = pruefung(schluss)

    assert [x.betrag for x in p.vergleich.fehlend] == [D('3000'), D('300')]
    assert p.fehlbetrag == 3300
    with pytest.raises(services.PruefungNichtBestaetigt):
        fest(schluss, betrag_bestaetigt=p.zahlbetrag)


def test_mit_nachgetragener_leistung(schluss):
    """Handzeile und Rückbau nachgetragen: 36.700 - 33.700 = 3.000."""
    a = schluss.projekt.belege.get(typ='auftrag')
    eintragen(schluss, leistung('910', 'Anfahrt', '1', '300'),
              leistung('920', 'Rückbau', '1', '3000', pos(a, '40')))

    p = pruefung(schluss)

    assert (p.netto, p.fehlbetrag) == (D('3000'), D('0'))
    with pytest.raises(services.MengeUeberschritten):
        fest(schluss)
    fest(schluss, mengen_bestaetigt=True)
