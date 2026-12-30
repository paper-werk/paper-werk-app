"""Hinweise der Versandseite zu einzelnen Positionen, Rechnung mit Guthaben,
Abschlag mit Umsatzsteuer vor einer Schlussrechnung nach § 13b."""


import pytest

from faktura import services
from faktura.models import (
    BelegTyp,
    Kontakt,
    Projekt,
    Rechnungsart,
)

from .test_vollstaendigkeit import (
    TAG,
    abschlagsentwurf,
    auftrag,
    eintragen,
    leistung,
    pos,
)

pytestmark = pytest.mark.django_db


@pytest.fixture
def projekt(db):
    kunde = Kontakt.anlegen(nummer='K-9100', name='Bauherr GmbH',
                            strasse='Am Platz 1', plz='84028', ort='Landshut')
    return Projekt.objects.create(nummer='2026-900', bezeichnung='Haus',
                                  kunde=kunde)


@pytest.mark.parametrize('einheit, preis, anzahl', [
    ('MTK', '100', 0), ('MTK', '120', 1), ('MTK', '80', 1),
    # Pauschale: Teilbetrag
    ('LS', '80', 0)])
def test_abschlag_mit_anderem_preis(projekt, einheit, preis, anzahl):
    a = auftrag(projekt, leistung('10', 'Putz', '1' if einheit == 'LS' else
                                  '200', '100', einheit=einheit))
    entwurf = abschlagsentwurf(projekt, leistung(
        '10', 'Putz', '1', preis, pos(a, '10'), einheit))

    assert len(services.rechnungshinweise(entwurf)) == anzahl


@pytest.mark.parametrize('art', [Rechnungsart.NORMAL, Rechnungsart.SCHLUSS])
def test_position_ohne_preis(projekt, art):
    beleg = services.beleg_anlegen(projekt=projekt, typ=BelegTyp.RECHNUNG,
                                   rechnungsart=art, leistungsdatum=TAG)
    eintragen(beleg, leistung('10', 'Dach', '1', '5000'),
              leistung('20', 'Rinne', '1', '0'))

    hinweise = (services.schluss_pruefen(beleg).hinweise
                if art == Rechnungsart.SCHLUSS
                else services.rechnungshinweise(beleg))

    assert [h for h in hinweise if 'Position 20' in h]
