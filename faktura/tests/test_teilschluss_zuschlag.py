"""Zuschläge des Abschlags in Teilschluss- und Schlussrechnung (R-166):
Eine Leistung wird samt ihrem Anteil an den Zuschlägen abgesetzt. Sollwerte
von Hand gerechnet, netto; Dach und Fassade je 10.000.

Regression: Der Zuschlag stand ohne Auftragsbezug im Abschlag, und die
Teilschlussrechnung setzte ihn nicht ab. Ohne Schlussrechnung danach blieb er
doppelt berechnet.
"""

from decimal import Decimal as D

import pytest

from faktura import facturx, services
from faktura.models import (
    Beleg,
    BelegTyp,
    Firma,
    Rechnungsart,
    Zeilenart,
)
from faktura.tests.test_pdf import xml_wert
from faktura.tests.test_teilschluss_zahlung import (  # noqa: F401
    TAG,
    _netto,
    _schluss,
    _teilschluss,
    projekt,
)

pytestmark = pytest.mark.django_db


def _zeile(beleg, nummer, text, preis, satz='19.00', auftragsposition=None):
    services.position_hinzufuegen(
        beleg=beleg, position=nummer, bezeichnung=text, menge=D('1'),
        einheit='LS', einzelpreis=D(preis), steuersatz=satz,
        auftragsposition=auftragsposition)


def _zuschlag(beleg, prozent, auf='', text='Nebenkosten', nummer='90'):
    services.position_hinzufuegen(
        beleg=beleg, position=nummer, bezeichnung=text, menge=D('1'),
        einheit='', einzelpreis=D('0'), steuersatz='19.00',
        zeilenart=Zeilenart.ZUSCHLAG, zuschlag_prozent=D(prozent),
        zuschlag_auf=auf)


def _auftrag(projekt, prozent, auf='', saetze=('19.00', '19.00')):  # noqa: F811
    beleg = services.beleg_anlegen(projekt=projekt, typ=BelegTyp.AUFTRAG)
    _zeile(beleg, '10', 'Dach', '10000', saetze[0])
    _zeile(beleg, '20', 'Fassade', '10000', saetze[1])
    _zuschlag(beleg, prozent, auf)
    beleg = services.beleg_festschreiben(beleg_id=beleg.pk)
    return beleg.positionen.get(position='10'), beleg.positionen.get(
        position='20')


def _abschlag(projekt, *zeilen, bezahlt=True):  # noqa: F811
    """Mit den Zuschlägen des Auftrags."""
    beleg = services.beleg_anlegen(
        projekt=projekt, typ=BelegTyp.RECHNUNG,
        rechnungsart=Rechnungsart.ABSCHLAG, leistungsdatum=TAG,
        leistungsdatum_bis=TAG)
    for position, preis in zeilen:
        _zeile(beleg, position.position, position.bezeichnung, preis,
               position.steuersatz, position)
    services.zuschlaege_ergaenzen(beleg)
    beleg = services.beleg_festschreiben(beleg_id=beleg.pk)
    if bezahlt:
        _bezahlen(beleg)
    return beleg


def _bezahlen(beleg):
    services.zahlung_verbuchen(beleg_id=beleg.pk, datum=TAG,
                               betrag=services.offener_betrag(beleg))


def _rest_aufnehmen(schluss, *positionen):
    """Trägt Leistungen ein, die in keinem Abschlag standen."""
    for p in positionen:
        _zeile(schluss, p.position, p.bezeichnung, p.einzelpreis,
               p.steuersatz, p)
    services.zuschlaege_ergaenzen(schluss)
    services.zuschlaege_nachrechnen(schluss)


@pytest.mark.parametrize(
    'prozent, auf, preise, abschlag, teilschluss, schluss, gesamt', [
        # 10.300 - 5.150 und 10.300
        ('3', '', ('5000',), '5150', '5150', '10300', '20600'),
        # 10.300 - 5.150 und 10.300 - 4.120
        ('3', '', ('5000', '4000'), '9270', '5150', '6180', '20600'),
        # Nachlass: 9.750 - 4.875 und 9.750 - 3.900
        ('-2.5', '', ('5000', '4000'), '8775', '4875', '5850', '19500'),
        # Nur auf die Fassade: 10.000 - 5.000 und 11.000 - 4.400
        ('10', '20', ('5000', '4000'), '9400', '5000', '6600', '21000'),
    ])
def test_teilschluss_und_schluss(projekt, prozent, auf, preise, abschlag,  # noqa: F811
                                 teilschluss, schluss, gesamt):
    dach, fassade = _auftrag(projekt, prozent, auf)
    beleg = _abschlag(projekt, *zip((dach, fassade), preise, strict=False))
    assert _netto(beleg) == D(abschlag)

    teil = _teilschluss(dach)
    assert _netto(teil) == D(teilschluss)

    rechnung = _schluss(projekt)
    if len(preise) == 1:
        _rest_aufnehmen(rechnung, fassade)
    assert _netto(rechnung) == D(schluss)
    services.beleg_festschreiben(beleg_id=rechnung.pk)
    assert D(abschlag) + D(teilschluss) + D(schluss) == D(gesamt)


def test_alles_in_teilschlussrechnungen(projekt):  # noqa: F811
    """Ohne Schlussrechnung: 9.270 + 5.150 + 6.180 = 20.600, am Abschlag ist
    nichts mehr abzurechnen."""
    dach, fassade = _auftrag(projekt, '3')
    abschlag = _abschlag(projekt, (dach, '5000'), (fassade, '4000'))

    assert _netto(_teilschluss(dach)) == D('5150')
    assert _netto(_teilschluss(fassade)) == D('6180')

    assert services.abgerechnet_in(abschlag) is not None
    assert not _schluss(projekt).positionen.exists()


def test_unbezahlter_abschlag(projekt):  # noqa: F811
    """Die Teilschlussrechnung fordert 5.150 erneut, offen bleiben 4.120.
    Nach deren Zahlung 10.300 - 4.120."""
    dach, fassade = _auftrag(projekt, '3')
    abschlag = _abschlag(projekt, (dach, '5000'), (fassade, '4000'),
                         bezahlt=False)

    assert _netto(_teilschluss(dach)) == D('10300')
    assert services.offener_betrag(abschlag) == D('4902.80')
    _bezahlen(abschlag)
    assert _netto(_schluss(projekt)) == D('6180')


def test_rundung_je_abschlag(projekt):  # noqa: F811
    """2,5 % auf 3 x 1,00 = 0,08: Anteile 0,03 + 0,03 + 0,02."""
    beleg = services.beleg_anlegen(
        projekt=projekt, typ=BelegTyp.RECHNUNG,
        rechnungsart=Rechnungsart.ABSCHLAG, leistungsdatum=TAG,
        leistungsdatum_bis=TAG)
    for nummer in ('10', '20', '30'):
        _zeile(beleg, nummer, f'Leistung {nummer}', '1')
    _zuschlag(beleg, '2.5')
    _bezahlen(services.beleg_festschreiben(beleg_id=beleg.pk))

    abzuege = _schluss(projekt).positionen.filter(ist_abzug=True)

    assert [p.einzelpreis for p in abzuege] == [
        D('-1.03'), D('-1.03'), D('-1.02')]


def test_zuschlag_mit_anderem_steuersatz(projekt):  # noqa: F811
    """Fassade 7 %, Nebenkosten 19 %: 4.000 zu 7 % und 120 zu 19 %."""
    dach, fassade = _auftrag(projekt, '3', saetze=('19.00', '7.00'))
    _abschlag(projekt, (dach, '5000'), (fassade, '4000'))

    teil = _teilschluss(dach)
    schluss = _schluss(projekt)

    assert _netto(teil) == D('5150')
    abzuege = {p.steuersatz: p.einzelpreis
               for p in schluss.positionen.filter(ist_abzug=True)}
    assert abzuege == {'7.00': D('-4000.00'), '19.00': D('-120.00')}
    # 7 %: 10.000 - 4.000, 19 %: 300 - 120
    anteile = {a.satz: a.netto for a in services.belegsummen(
        Beleg.objects.get(pk=schluss.pk)).anteile}
    assert anteile == {D('7.00'): D('6000.00'), D('19.00'): D('180.00')}
    assert services.abschlaege_absetzen(beleg_id=schluss.pk) == []
    # BT-113 brutto: 4.280 + 142,80
    Firma.objects.create(
        name='Zimmerei Beispiel GmbH', strasse='Weg 1', plz='84028',
        ort='Landshut', steuernummer='132/218/40391')
    xml = facturx.xml_erzeugen(services.beleg_festschreiben(
        beleg_id=schluss.pk))
    assert xml_wert(xml.decode(), 'TotalPrepaidAmount') == '4422.80'


def test_rest_je_steuersatz(projekt):  # noqa: F811
    """Wie oben, unbezahlt: Die Restzeilen heben beide Absetzungen auf."""
    dach, fassade = _auftrag(projekt, '3', saetze=('19.00', '7.00'))
    _abschlag(projekt, (dach, '5000'), (fassade, '4000'), bezahlt=False)
    _teilschluss(dach)

    schluss = _schluss(projekt)

    reste = {p.steuersatz: p.einzelpreis
             for p in schluss.positionen.filter(ist_abschlagsrest=True)}
    assert reste == {'7.00': D('4000.00'), '19.00': D('120.00')}
    assert _netto(schluss) == D('10300')
    services.beleg_festschreiben(beleg_id=schluss.pk)


def test_die_neufassung_setzt_nichts_zusaetzlich_ab(projekt):  # noqa: F811
    dach, fassade = _auftrag(projekt, '3')
    _abschlag(projekt, (dach, '5000'), (fassade, '4000'))
    _, neu = services.rechnung_korrigieren(beleg_id=_teilschluss(dach).pk)

    assert services.abschlaege_absetzen(beleg_id=neu.pk) == []
    assert _netto(neu) == D('5150')


class TestBestand:
    """Teilschlussrechnungen aus Versionen, die den Zuschlag ausließen: Die
    Schlussrechnung setzt ihn nach."""

    @staticmethod
    def _alter_teilschluss(position):
        """Absetzung nur der Leistung, 5.000."""
        from faktura.models import Belegposition

        teil = _teilschluss(position)
        Belegposition.objects.filter(
            beleg=teil, ist_abzug=True, ist_abschlagsrest=False
        ).update(einzelpreis=D('-5000'))
        Belegposition.objects.filter(
            beleg=teil, ist_abschlagsrest=True).update(einzelpreis=D('5000'))
        return teil

    @pytest.mark.parametrize('bezahlt, schluss', [
        # 10.300 - 4.120 - 150
        (True, '6030'),
        # Alles unbezahlt: volle Leistung.
        (False, '10300'),
    ])
    def test_schlussrechnung_setzt_ihn_nach(self, projekt, bezahlt, schluss):  # noqa: F811
        dach, fassade = _auftrag(projekt, '3')
        _abschlag(projekt, (dach, '5000'), (fassade, '4000'), bezahlt=bezahlt)
        self._alter_teilschluss(dach)

        rechnung = _schluss(projekt)

        assert _netto(rechnung) == D(schluss)
        assert services.abschlaege_absetzen(beleg_id=rechnung.pk) == []
        services.beleg_festschreiben(beleg_id=rechnung.pk)

    def test_die_naechste_teilschlussrechnung_nicht(self, projekt):  # noqa: F811
        """Fassade 10.300 - 4.120; die 150 bleiben für die
        Schlussrechnung."""
        dach, fassade = _auftrag(projekt, '3')
        _abschlag(projekt, (dach, '5000'), (fassade, '4000'))
        self._alter_teilschluss(dach)

        assert _netto(_teilschluss(fassade)) == D('6180')

        rechnung = _schluss(projekt)
        assert _netto(rechnung) == D('-150')
