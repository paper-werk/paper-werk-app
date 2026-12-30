"""Vollständigkeit der Schluss- und Teilschlussrechnung
(``services.vollstaendigkeit``). Sollwerte von Hand gerechnet, netto.

Zu jeder Sperre ein Test, der dem genannten Weg bis zur festgeschriebenen
Rechnung folgt, zu den üblichen Fällen einer, dass weder Sperre noch Hinweis
erscheint.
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
    Zeilenart,
)

pytestmark = pytest.mark.django_db

TAG = date(2026, 11, 2)


@pytest.fixture
def projekt(db):
    kunde = Kontakt.anlegen(nummer='K-9100', name='Bauherr GmbH',
                            strasse='Am Platz 1', plz='84028', ort='Landshut')
    return Projekt.objects.create(nummer='2026-900', bezeichnung='Haus',
                                  kunde=kunde)


def leistung(nummer, text, menge, preis, bezug=None, einheit='LS',
             satz='19.00', optional=False):
    return {'position': nummer, 'bezeichnung': text, 'menge': D(menge),
                'einheit': einheit, 'einzelpreis': D(preis), 'steuersatz': satz,
                'auftragsposition': bezug, 'optional': optional}


def zuschlag(nummer, text, prozent, auf=''):
    return {'position': nummer, 'bezeichnung': text, 'menge': D('1'), 'einheit': '',
                'einzelpreis': D('0'), 'steuersatz': '19.00',
                'zeilenart': Zeilenart.ZUSCHLAG, 'zuschlag_prozent': D(prozent),
                'zuschlag_auf': auf}


def eintragen(beleg, *zeilen):
    for zeile in zeilen:
        services.position_hinzufuegen(beleg=beleg, **zeile)
    services.zuschlaege_ergaenzen(beleg)
    services.zuschlaege_nachrechnen(beleg)


def fest(beleg, **felder):
    return services.beleg_festschreiben(beleg_id=beleg.pk, **felder)


def auftrag(projekt, *zeilen, nachtrag_zu=None):
    beleg = (services.nachtrag_anlegen(beleg_id=nachtrag_zu.pk)
             if nachtrag_zu else
             services.beleg_anlegen(projekt=projekt, typ=BelegTyp.AUFTRAG))
    for zeile in zeilen:
        services.position_hinzufuegen(beleg=beleg, **zeile)
    return fest(beleg)


def pos(beleg, nummer):
    return beleg.positionen.get(position=nummer)


def zahlen(beleg):
    offen = services.offener_betrag(beleg)
    if offen > 0:
        services.zahlung_verbuchen(beleg_id=beleg.pk, datum=TAG, betrag=offen)


def abschlagsentwurf(projekt, *zeilen):
    beleg = services.beleg_anlegen(
        projekt=projekt, typ=BelegTyp.RECHNUNG,
        rechnungsart=Rechnungsart.ABSCHLAG, leistungsdatum=TAG,
        leistungsdatum_bis=TAG)
    eintragen(beleg, *zeilen)
    return beleg


def abschlag(projekt, *zeilen):
    beleg = fest(abschlagsentwurf(projekt, *zeilen))
    zahlen(beleg)
    return beleg


def abnahme(beleg, *positionen):
    ergebnis = Abnahme.objects.create(
        auftrag=beleg, abgenommen_am=TAG,
        art=Abnahmeart.TEIL if positionen else Abnahmeart.GESAMT)
    ergebnis.positionen.set(positionen)
    return ergebnis


def rechnung(abnahme_):
    return services.rechnung_aus_abnahme(abnahme_id=abnahme_.pk)


def netto(beleg):
    return services.belegsummen(Beleg.objects.get(pk=beleg.pk)).netto


def pruefung(beleg):
    return services.schluss_pruefen(beleg)


def sperre(beleg):
    """Text der Sperre; der Beleg bleibt Entwurf."""
    with pytest.raises(services.FakturaError) as fehler:
        fest(beleg, mengen_bestaetigt=True)
    beleg.refresh_from_db()
    assert beleg.ist_entwurf
    return str(fehler.value)


class TestAbschlaege:
    """Teil A."""

    def test_auftrag_ohne_projekt(self, projekt):
        """Kein Abschlag und keine Schlussrechnung ohne Projekt; nach dem
        Eintragen am Auftrag geht es weiter."""
        a = services.beleg_anlegen(kunde=projekt.kunde, typ=BelegTyp.AUFTRAG)
        services.position_hinzufuegen(beleg=a, **leistung(
            '10', 'Dach', '1', '10000'))
        a = fest(a)
        gesamt = abnahme(a)
        for versuch in (lambda: rechnung(gesamt),
                        lambda: abschlagsentwurf(None)):
            with pytest.raises(services.ProjektFehlt):
                versuch()

        a = services.beleg_wiedereroeffnen(beleg_id=a.pk)
        a.kunde, a.projekt = None, projekt
        a.save()
        fest(a)
        schluss = rechnung(gesamt)
        eintragen(schluss, leistung('10', 'Dach', '1', '10000', pos(a, '10')))
        fest(schluss)


class TestAuftraege:
    """Teil B: nur gegen festgeschriebene Aufträge."""

    def test_wieder_geoeffnet(self, projekt):
        """Fassade fehlt: erst gesperrt, dann als Fehlbetrag genannt."""
        a = auftrag(projekt, leistung('10', 'Dach', '1', '10000'),
                    leistung('20', 'Fassade', '1', '8000'))
        gesamt = abnahme(a)
        abschlag(projekt, leistung('10', 'Dach', '1', '10000', pos(a, '10')))
        services.beleg_wiedereroeffnen(beleg_id=a.pk)
        schluss = rechnung(gesamt)
        assert a.nummer in sperre(schluss)

        fest(a)
        assert pruefung(schluss).fehlbetrag == D('8000')
        fest(schluss)

    @pytest.mark.parametrize('weg', ['festschreiben', 'loeschen'])
    def test_nachtrag_im_entwurf(self, projekt, weg):
        a = auftrag(projekt, leistung('10', 'Dach', '1', '10000'))
        n = services.nachtrag_anlegen(beleg_id=a.pk)
        services.position_hinzufuegen(beleg=n, **leistung(
            '10', 'Gaube', '1', '4000'))
        entwurf = abschlagsentwurf(projekt, leistung(
            '10', 'Dach', '1', '5000', pos(a, '10')))
        sperre(entwurf)

        fest(n) if weg == 'festschreiben' else n.delete()
        assert fest(entwurf).nummer

    def test_neuer_auftrag_im_entwurf_stoert_nicht(self, projekt):
        a = auftrag(projekt, leistung('10', 'Dach', '1', '10000'))
        services.beleg_anlegen(projekt=projekt, typ=BelegTyp.AUFTRAG)

        assert abschlag(projekt, leistung('10', 'Dach', '1', '5000',
                                          pos(a, '10'))).nummer

    def test_einbehaltsgrenze(self, projekt):
        """10 %, höchstens 5 % von 10.000: 500 statt 800. Während der Auftrag
        offen ist, fehlt die Grenze; festgeschrieben wird erst danach."""
        projekt.einbehalt_prozent = D('10')
        projekt.einbehalt_grenze = D('5')
        projekt.save()
        a = auftrag(projekt, leistung('10', 'Dach', '100', '100',
                                      einheit='HUR'))
        services.beleg_wiedereroeffnen(beleg_id=a.pk)
        entwurf = abschlagsentwurf(projekt, leistung(
            '10', 'Dach', '80', '100', pos(a, '10'), 'HUR'))
        sperre(entwurf)

        fest(a)
        assert fest(entwurf).einbehalt == D('500.00')
