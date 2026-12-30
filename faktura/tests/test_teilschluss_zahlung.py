"""Zahlungen auf einen Abschlag über mehrere Leistungen, von denen eine mit
einer Teilschlussrechnung abgerechnet ist (R-174). Sollwerte von Hand
gerechnet, netto.

Regression: Eine Zahlung nach der Teilschlussrechnung galt anteilig auch der
dort schon abgerechneten Leistung; die Schlussrechnung forderte diesen Teil
ein zweites Mal.
"""

from datetime import date
from decimal import Decimal as D

import pytest

from faktura import services
from faktura.models import (
    Abnahme,
    Abnahmeart,
    Beleg,
    BelegTyp,
    Kontakt,
    Projekt,
    Rechnungsart,
)

pytestmark = pytest.mark.django_db

TAG = date(2026, 11, 2)


@pytest.fixture
def projekt(db):
    kunde = Kontakt.anlegen(nummer='K-9100', name='Bauherr GmbH',
                            strasse='Am Platz 1', plz='84028', ort='Landshut')
    return Projekt.objects.create(nummer='2026-900', bezeichnung='Haus',
                                  kunde=kunde)


def _position(beleg, text, preis, auftragsposition=None):
    services.position_hinzufuegen(
        beleg=beleg, bezeichnung=text, menge=D('1'), einheit='LS',
        einzelpreis=D(preis), steuersatz='19.00',
        auftragsposition=auftragsposition)


def _auftrag(projekt, *leistungen):
    """Je Leistung 10.000."""
    beleg = services.beleg_anlegen(projekt=projekt, typ=BelegTyp.AUFTRAG)
    for text in leistungen:
        _position(beleg, text, '10000')
    beleg = services.beleg_festschreiben(beleg_id=beleg.pk)
    return [beleg.positionen.get(bezeichnung=text) for text in leistungen]


def _abschlag(projekt, *zeilen):
    beleg = services.beleg_anlegen(
        projekt=projekt, typ=BelegTyp.RECHNUNG,
        rechnungsart=Rechnungsart.ABSCHLAG, leistungsdatum=TAG,
        leistungsdatum_bis=TAG)
    for position, preis in zeilen:
        _position(beleg, position.bezeichnung, preis, position)
    return services.beleg_festschreiben(beleg_id=beleg.pk)


def _teilschluss(position):
    abnahme = Abnahme.objects.create(
        auftrag=position.beleg, art=Abnahmeart.TEIL, abgenommen_am=TAG)
    abnahme.positionen.add(position)
    return services.beleg_festschreiben(
        beleg_id=services.rechnung_aus_abnahme(abnahme_id=abnahme.pk).pk)


def _schluss(projekt):
    beleg = services.beleg_anlegen(
        projekt=projekt, typ=BelegTyp.RECHNUNG,
        rechnungsart=Rechnungsart.SCHLUSS, leistungsdatum=TAG)
    services.abschlaege_absetzen(beleg_id=beleg.pk)
    return beleg


def _zahlen(beleg, netto, kuerzung='0'):
    services.zahlung_verbuchen(
        beleg_id=beleg.pk, datum=TAG, betrag=D(netto) * D('1.19'),
        kuerzung=D(kuerzung) * D('1.19'))


def _netto(beleg):
    return services.belegsummen(Beleg.objects.get(pk=beleg.pk)).netto


@pytest.mark.parametrize('vorher, danach, teilschluss, offen, schluss', [
    # Ganz bezahlt: 10.000 - 5.000 und 10.000 - 4.000.
    ('9000', None, '5000', '0', '6000'),
    # Nichts bezahlt.
    (None, None, '10000', '4000', '10000'),
    # Der offene Teil danach, ganz und zu einem Viertel.
    (None, '4000', '10000', '4000', '6000'),
    (None, '1000', '10000', '4000', '9000'),
    # Je zur Hälfte: 2.500 und 2.000, danach die übrigen 2.000.
    ('4500', '2000', '7500', '2000', '6000'),
    # 3.000 von 9.000: 1.666,67 und 1.333,33.
    ('3000', None, '8333.33', '2666.67', '8666.67'),
])
def test_abschlag_ueber_zwei_leistungen(projekt, vorher, danach, teilschluss,
                                        offen, schluss):
    dach, fassade = _auftrag(projekt, 'Dach', 'Fassade')
    abschlag = _abschlag(projekt, (dach, '5000'), (fassade, '4000'))
    if vorher:
        _zahlen(abschlag, vorher)

    teil = _teilschluss(dach)

    assert _netto(teil) == D(teilschluss)
    assert services.offener_betrag(abschlag) == pytest.approx(
        D(offen) * D('1.19'), abs=D('0.01'))
    if danach:
        _zahlen(abschlag, danach)
    rechnung = _schluss(projekt)
    assert _netto(rechnung) == D(schluss)
    services.beleg_festschreiben(beleg_id=rechnung.pk)
    # Zahlungen auf den Abschlag, Teilschluss- und Schlussrechnung ergeben
    # die beiden Leistungen.
    assert (D(vorher or 0) + D(danach or 0) + D(teilschluss) + D(schluss)
            == D('20000'))


def test_zwei_teilschlussrechnungen(projekt):
    """Abschlag 3.000 + 2.000 + 1.000, bezahlt wird jeweils danach.

    Dach 10.000 (nichts bezahlt). 1.500 der offenen 3.000: für die Fassade
    1.000, Teilschlussrechnung 9.000. Die letzten 500: für den Ausbau 500 +
    500, Schlussrechnung 9.000.
    """
    dach, fassade, ausbau = _auftrag(projekt, 'Dach', 'Fassade', 'Ausbau')
    abschlag = _abschlag(projekt, (dach, '3000'), (fassade, '2000'),
                         (ausbau, '1000'))

    assert _netto(_teilschluss(dach)) == D('10000')
    _zahlen(abschlag, '1500')
    assert _netto(_teilschluss(fassade)) == D('9000')
    assert services.offener_betrag(abschlag) == D('595.00')
    _zahlen(abschlag, '500')
    assert _netto(_schluss(projekt)) == D('9000')


def test_gekuerzter_abschlag(projekt):
    """1.000 der offenen 4.000 erkennt der Kunde nicht an, 3.000 zahlt er:
    10.000 - 3.000."""
    dach, fassade = _auftrag(projekt, 'Dach', 'Fassade')
    abschlag = _abschlag(projekt, (dach, '5000'), (fassade, '4000'))
    _teilschluss(dach)
    _zahlen(abschlag, '3000', kuerzung='1000')

    assert services.offener_betrag(abschlag) == D('0.00')
    assert _netto(_schluss(projekt)) == D('7000')


def test_hinweis_nennt_nur_den_uebrigen_rest(projekt):
    """Von 9.000 fordert die Teilschlussrechnung 5.000 erneut."""
    dach, fassade = _auftrag(projekt, 'Dach', 'Fassade')
    _abschlag(projekt, (dach, '5000'), (fassade, '4000'))
    _teilschluss(dach)

    befund, = services.offene_abgesetzte_abschlaege(_schluss(projekt))

    assert befund.offen == D('4760.00')


def test_storno_der_teilschlussrechnung(projekt):
    """Nach dem Storno gilt die Zahlung wieder dem ganzen Abschlag: 4.000
    von 9.000, 20.000 - 4.000."""
    dach, fassade = _auftrag(projekt, 'Dach', 'Fassade')
    abschlag = _abschlag(projekt, (dach, '5000'), (fassade, '4000'))
    teil = _teilschluss(dach)
    _zahlen(abschlag, '4000')

    _, neu = services.rechnung_korrigieren(beleg_id=teil.pk)
    services.abschlaege_absetzen(beleg_id=neu.pk)

    # 5.000 x 4/9 = 2.222,22 bezahlt
    assert _netto(neu) == D('7777.78')
    services.beleg_festschreiben(beleg_id=neu.pk)
    # 4.000 x 4/9 = 1.777,78 bezahlt
    assert _netto(_schluss(projekt)) == D('8222.22')


@pytest.mark.parametrize('abzug, teilschluss', [
    # 10 % vom Brutto. Die Umlage steht auch auf der Teilschlussrechnung,
    # den Einbehalt fordert sie.
    ('umlage', '10710'), ('einbehalt', '11900')])
def test_anteil_an_umlage_und_einbehalt(projekt, abzug, teilschluss):
    """Abschlag 10.710 brutto, Zahlbetrag 9.639. Nach der Teilschlussrechnung
    über das Dach bleiben 4.760 minus 10 % offen."""
    setattr(projekt, f'{abzug}_prozent', D('10'))
    setattr(projekt, f'{abzug}_grundlage', 'brutto')
    projekt.save()
    dach, fassade = _auftrag(projekt, 'Dach', 'Fassade')
    abschlag = _abschlag(projekt, (dach, '5000'), (fassade, '4000'))
    assert services.offener_betrag(abschlag) == D('9639.00')

    teil = _teilschluss(dach)

    assert services.offener_betrag(teil) == D(teilschluss)
    assert services.offener_betrag(abschlag) == D('4284.00')
    assert services.offene_posten().offen == D(teilschluss) + D('4284.00')
    services.zahlung_verbuchen(beleg_id=abschlag.pk, datum=TAG,
                               betrag=D('4284.00'))
    assert services.offener_betrag(abschlag) == 0


@pytest.mark.parametrize('danach', [False, True])
def test_anteil_an_der_kuerzung(projekt, danach):
    """Abschlag 10.710, 5.000 bezahlt, 1.000 gekürzt: offen 4.710, nach der
    Teilschlussrechnung über das Dach 4/9 davon. Eine Kürzung danach betrifft
    nur die Fassade."""
    dach, fassade = _auftrag(projekt, 'Dach', 'Fassade')
    abschlag = _abschlag(projekt, (dach, '5000'), (fassade, '4000'))
    services.zahlung_verbuchen(
        beleg_id=abschlag.pk, datum=TAG, betrag=D('5000'),
        kuerzung=D('0') if danach else D('1000'))
    _teilschluss(dach)
    if danach:
        # 4/9 von 5.710
        assert services.offener_betrag(abschlag) == D('2537.78')
        services.zahlung_verbuchen(
            beleg_id=abschlag.pk, datum=TAG, betrag=D('1537.78'),
            kuerzung=D('1000'))
        assert services.offener_betrag(abschlag) == 0
    else:
        assert services.offener_betrag(abschlag) == D('2093.34')

    # Die Schlussrechnung fordert die Fassade ohne das Bezahlte.
    schluss = _schluss(projekt)
    hinweis, = services.offene_abgesetzte_abschlaege(schluss)
    assert hinweis.offen == (D('1000') if danach else D('2537.78'))
