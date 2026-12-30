"""Teilbeträge mit Zuschlag, kumulierte Abschläge, doppelte Optionen und
Neufassungen in Teilschluss- und Schlussrechnung. Sollwerte von Hand
gerechnet, netto.

Regression: Ein Zuschlag aus einem Teilbetrag („4.000 von 10.000“) blieb beim
Betrag des Abschlags, die Leistung stand ganz in der Rechnung."""

from decimal import Decimal as D

import pytest

from faktura import services
from faktura.models import Beleg, BelegTyp, Zeilenart

from .test_auftragsleistung import uebernehmen
from .test_runde5 import STD, ergebnis, optional
from .test_vollstaendigkeit import (  # noqa: F401
    TAG,
    abnahme,
    abschlag,
    abschlagsentwurf,
    auftrag,
    eintragen,
    fest,
    leistung,
    netto,
    pos,
    projekt,
    pruefung,
    rechnung,
    zuschlag,
)

pytestmark = pytest.mark.django_db

QM = {'einheit': 'MTK'}


def nur_auf_einen_teil(beleg):
    return [h for h in pruefung(beleg).hinweise if 'nur auf' in h]


class TestZuschlagAufTeilbetrag:

    def test_teilschluss(self, projekt):  # noqa: F811
        """10.000 + 1.000 - 4.400."""
        a = auftrag(projekt, leistung('10', 'Dach', '1', '20000'),
                    leistung('20', 'Fassade', '1', '10000'),
                    optional(**zuschlag('91', 'Erschwernis', '10', '20')))
        abschlag(projekt, leistung('20', 'Fassade', '1', '4000',
                                   pos(a, '20')),
                 zuschlag('91', 'Erschwernis', '10', '20'))
        t = rechnung(abnahme(a, pos(a, '20')))

        assert ergebnis(t) == (D('6600'), D('0'), [])
        assert nur_auf_einen_teil(t) == []
        hinweis, = [h for h in pruefung(t).hinweise if 'hochgerechnet' in h]
        assert '1.000,00' in hinweis and '400,00' in hinweis

        t.positionen.filter(zeilenart=Zeilenart.ZUSCHLAG).delete()
        assert pruefung(t).fehlbetrag == 1000

    def test_auf_alles_in_beiden_abschlaegen(self, projekt):  # noqa: F811
        """30.000 + 5 % = 31.500, bezahlt 8.400 + 9.450."""
        a = auftrag(projekt, leistung('10', 'Dach', '1', '20000'),
                    leistung('20', 'Fassade', '1', '10000'),
                    optional(**zuschlag('90', 'Winterbau', '5')))
        abschlag(projekt, leistung('10', 'Dach', '1', '8000', pos(a, '10')),
                 zuschlag('90', 'Winterbau', '5'))
        abschlag(projekt, leistung('10', 'Dach', '1', '6000', pos(a, '10')),
                 leistung('20', 'Fassade', '1', '3000', pos(a, '20')),
                 zuschlag('90', 'Winterbau', '5'))

        assert ergebnis(rechnung(abnahme(a))) == (D('13650'), D('0'), [])

    def test_je_steuersatz(self, projekt):  # noqa: F811
        """30.900 - 12.360."""
        a = auftrag(projekt, leistung('10', 'Planung', '1', '20000'),
                    leistung('20', 'Buch', '1', '10000', satz='7.00'))
        abschlag(projekt,
                 leistung('10', 'Planung', '1', '8000', pos(a, '10')),
                 leistung('20', 'Buch', '1', '4000', pos(a, '20'),
                          satz='7.00'),
                 zuschlag('90', 'Nebenkosten', '3', '10'),
                 zuschlag('91', 'Nebenkosten', '3', '20')
                 | {'steuersatz': '7.00'})

        assert ergebnis(rechnung(abnahme(a))) == (D('18540'), D('0'), [])

    def test_im_zweiten_abschlag_vergessen(self, projekt):  # noqa: F811
        """10.000 + 400 - 7.400 mit Hinweis; der Satz 10 statt 0 rechnet auf
        alles: 11.000 - 7.400."""
        a = auftrag(projekt, leistung('20', 'Fassade', '1', '10000'))
        abschlag(projekt, leistung('20', 'Fassade', '1', '4000',
                                   pos(a, '20')),
                 zuschlag('91', 'Baustelleneinrichtung', '10'))
        abschlag(projekt, leistung('20', 'Fassade', '1', '3000',
                                   pos(a, '20')))
        s = rechnung(abnahme(a))
        assert netto(s) == D('3000')
        hinweis, = nur_auf_einen_teil(s)
        assert '4.000,00' in hinweis and '10.000,00' in hinweis

        s.positionen.filter(zeilenart=Zeilenart.ZUSCHLAG).update(
            zuschlag_prozent=D('10'))
        services.zuschlaege_nachrechnen(s)
        assert netto(s) == D('3600')
        assert nur_auf_einen_teil(s) == []

    def test_teilmenge(self, projekt):  # noqa: F811
        """40 von 100 m² mit Zuschlag: 10.000 + 400 - 4.400 mit Hinweis."""
        a = auftrag(projekt, leistung('10', 'Putz', '100', '100', **QM),
                    optional(**zuschlag('91', 'Erschwernis', '10', '10')))
        abschlag(projekt, leistung('10', 'Putz', '40', '100', pos(a, '10'),
                                   **QM),
                 zuschlag('91', 'Erschwernis', '10', '10'))
        s = rechnung(abnahme(a))
        assert nur_auf_einen_teil(s) == []

        uebernehmen(s)
        assert ergebnis(s) == (D('6000'), D('0'), [])
        assert nur_auf_einen_teil(s)

    def test_schon_in_der_teilschlussrechnung(self, projekt):  # noqa: F811
        """10 Std mit Erschwernis sind teilschlussgerechnet, danach 2 Std ohne
        und die Fassade: 160 + 5.000 - 160 - 2.000. Regression: Die 2 Std
        erhielten den Zuschlag."""
        a = auftrag(projekt, leistung('10', 'Montage', '10', '80', **STD),
                    leistung('20', 'Fassade', '1', '5000'))
        abschlag(projekt, leistung('10', 'Montage', '10', '80', pos(a, '10'),
                                   **STD),
                 leistung('20', 'Fassade', '1', '2000', pos(a, '20')),
                 zuschlag('91', 'Erschwernis', '50', '10'))
        fest(rechnung(abnahme(a, pos(a, '10'))))
        abschlag(projekt, leistung('10', 'Montage', '2', '80', pos(a, '10'),
                                   **STD))

        assert ergebnis(rechnung(abnahme(a))) == (D('3000'), D('0'), [])

    def test_nebenkosten_ganz_im_abschlag_berechnet(
            self, projekt):  # noqa: F811
        """Regression: „600 mehr als erwartet“."""
        a = auftrag(projekt, leistung('10', 'Dach', '1', '20000'))
        for betrag in ('8000', '12000'):
            abschlag(projekt, leistung('10', 'Dach', '1', betrag,
                                       pos(a, '10')),
                     zuschlag('90', 'Nebenkosten', '3'))
        s = rechnung(abnahme(a))

        assert netto(s) == 0 and pruefung(s).hinweise == []


class TestGleicherName:

    def test_im_abschlag_auf_eine_weitere_position(
            self, projekt):  # noqa: F811
        """Fest auf Dach, im Abschlag auch auf die Fassade: 30.000 + 3.000 -
        19.800."""
        a = auftrag(projekt, leistung('10', 'Dach', '1', '20000'),
                    leistung('20', 'Fassade', '1', '10000'),
                    zuschlag('90', 'Erschwernis', '10', '10'))
        abschlag(projekt, leistung('10', 'Dach', '1', '8000', pos(a, '10')),
                 leistung('20', 'Fassade', '1', '10000', pos(a, '20')),
                 zuschlag('90', 'Erschwernis', '10', '10'),
                 zuschlag('91', 'Erschwernis', '10', '20'))
        s = rechnung(abnahme(a))
        assert ergebnis(s) == (D('13200'), D('0'), [])

        s.positionen.filter(zuschlag_prozent=0).delete()
        assert pruefung(s).fehlbetrag == 1000

    def test_fest_und_optional(self, projekt):  # noqa: F811
        """Regression: Fehlbetrag 2.000."""
        a = auftrag(projekt, leistung('10', 'Dach', '1', '20000'),
                    leistung('20', 'Fassade', '1', '10000'),
                    zuschlag('90', 'Erschwernis', '10', '10'),
                    optional(**zuschlag('91', 'Erschwernis', '15', '20')))
        s = rechnung(abnahme(a))
        uebernehmen(s)

        assert ergebnis(s) == (D('32000'), D('0'), [])


def test_abgenommener_optionaler_zuschlag(projekt):  # noqa: F811
    """Wie eine abgenommene Option: 10 % auf 10.000 fehlen."""
    a = auftrag(projekt, leistung('10', 'Dach', '1', '20000'),
                leistung('20', 'Fassade', '1', '10000'),
                optional(**zuschlag('91', 'Erschwernis', '10', '20')))
    t = rechnung(abnahme(a, pos(a, '20'), pos(a, '91')))
    assert ergebnis(t) == (D('10000'), D('1000'), [])

    eintragen(t, zuschlag('91', 'Erschwernis', '10', '20'))
    assert ergebnis(t) == (D('11000'), D('0'), [])


def test_abschlag_von_hand_kumuliert(projekt):  # noqa: F811
    """12.000 abzüglich 1. Abschlag 5.000: 20.000 - 5.000 - 7.000. Regression:
    Der erste galt als abgesetzt, Rechnung 13.000."""
    a = auftrag(projekt, leistung('10', 'Dach', '1', '20000'))
    erster = abschlag(projekt, leistung('10', 'Dach', '1', '5000',
                                        pos(a, '10')))
    abschlag(projekt, leistung('10', 'Dach', '1', '12000', pos(a, '10')),
             leistung('20', f'abzüglich 1. Abschlag {erster.nummer}', '1',
                      '-5000'))
    s = rechnung(abnahme(a))

    assert netto(s) == D('8000')
    assert pruefung(s).sperren == []


def test_option_im_duplizierten_abschlag(projekt):  # noqa: F811
    """Dach 8.000 und Gaube 5.000 zweimal berechnet, Gaube einmal gebaut."""
    a = auftrag(projekt, leistung('10', 'Dach', '1', '20000'),
                leistung('20', 'Gaube', '1', '5000', optional=True))
    erster = abschlagsentwurf(
        projekt, leistung('10', 'Dach', '1', '8000', pos(a, '10')),
        leistung('20', 'Gaube', '1', '5000', pos(a, '20')))
    assert not any('Gaube' in h for h in services.rechnungshinweise(erster))
    erster = fest(erster)
    zweiter = services.beleg_duplizieren(beleg_id=erster.pk).beleg
    Beleg.objects.filter(pk=zweiter.pk).update(leistungsdatum=TAG,
                                               leistungsdatum_bis=TAG)
    assert any('Gaube' in h for h in services.rechnungshinweise(zweiter))
    fest(zweiter)

    assert ergebnis(rechnung(abnahme(a)))[1:] == (D('0'), [D('5000')])


def test_minderung_im_abschlag(projekt):  # noqa: F811
    """20.000 - 3.000 - 7.000. Regression: „2.000 weniger als in Abschlägen
    berechnet“."""
    a = auftrag(projekt, leistung('10', 'Dach', '1', '20000'))
    n = auftrag(projekt, leistung('10', 'Entfall Gaube', '1', '-3000'),
                nachtrag_zu=a)
    abschlag(projekt, leistung('10', 'Dach', '1', '8000', pos(a, '10')),
             leistung('20', 'Entfall Gaube', '1', '-1000', pos(n, '10')))
    s = rechnung(abnahme(a))

    assert netto(s) == D('10000') and pruefung(s).hinweise == []


class TestNeufassung:

    @pytest.fixture
    def dach(self, projekt):  # noqa: F811
        return auftrag(projekt, leistung('10', 'Dach', '100', '100', **QM),
                       leistung('20', 'Rest', '1', '5000'))

    def test_abschlag_nach_dem_storno_neu_geschrieben(self, dach):
        """12.000 - 2.000: Der Abschlag stammt aus der Zeit der
        Teilschlussrechnung."""
        t = fest(rechnung(abnahme(dach, pos(dach, '10'))))
        b = fest(abschlagsentwurf(dach.projekt, leistung(
            '10', 'Dach', '20', '100', pos(dach, '10'), **QM)))
        services.rechnung_korrigieren(beleg_id=t.pk)[1].delete()
        fest(services.rechnung_korrigieren(beleg_id=b.pk)[1])

        neu = rechnung(t.abnahme)

        assert leistung_netto(neu) == D('12000')
        assert pruefung(neu).fehlbetrag == 0

    @pytest.mark.parametrize('art', ['teilschluss', 'normal'])
    def test_schlussrechnung_unveraendert_neu(self, dach, art):
        """Regression: „2.000 mehr als erwartet“; wer die Zeile daraufhin
        löschte, berechnete 2.000 zu wenig."""
        if art == 'teilschluss':
            fest(rechnung(abnahme(dach, pos(dach, '10'))))
        else:
            r = services.beleg_anlegen(projekt=dach.projekt,
                                       typ=BelegTyp.RECHNUNG,
                                       steuerliches_leistungsdatum=TAG)
            eintragen(r, leistung('10', 'Dach', '100', '100',
                                  pos(dach, '10'), **QM))
            fest(r)
        abschlag(dach.projekt, leistung('10', 'Dach', '20', '100',
                                        pos(dach, '10'), **QM))
        s = rechnung(abnahme(dach))
        uebernehmen(s)
        assert ergebnis(s) == (D('5000'), D('0'), [])
        s = fest(s, mengen_bestaetigt=True)

        _, neu = services.rechnung_korrigieren(beleg_id=s.pk)
        assert ergebnis(neu) == (D('5000'), D('0'), [])

        neu.positionen.get(bezeichnung='Dach', ist_abzug=False).delete()
        assert pruefung(neu).fehlbetrag == 2000


def leistung_netto(beleg):
    return services.leistungssummen(beleg).netto


def test_samstag_auf_stunden_mit_hinweis(projekt):  # noqa: F811
    """10 von 50 Std mit Samstag, 1.000 von 5.000."""
    a = auftrag(projekt, leistung('10', 'Montage', '50', '100', **STD),
                optional(**zuschlag('91', 'Samstag', '50', '10')))
    abschlag(projekt, leistung('10', 'Montage', '10', '100', pos(a, '10'),
                               **STD), zuschlag('91', 'Samstag', '50', '10'))
    s = rechnung(abnahme(a))
    uebernehmen(s)

    assert ergebnis(s) == (D('4000'), D('0'), [])
    hinweis, = nur_auf_einen_teil(s)
    assert '1.000,00' in hinweis and '5.000,00' in hinweis


class TestNebenkostenAufZusatzposition:
    """10 % Nebenkosten auf alles im Auftrag, im Abschlag auch auf eine von
    Hand ergänzte Position. Regression: In der Schlussrechnung fehlten sie
    ohne Hinweis."""

    @pytest.fixture
    def montage(self, projekt):  # noqa: F811
        return auftrag(projekt, leistung('10', 'Montage', '50', '80', **STD),
                       leistung('20', 'Pfosten', '20', '150', einheit='H87'),
                       zuschlag('90', 'Nebenkosten', '10'))

    def _abschlag(self, a, *zusatz):
        e = abschlagsentwurf(a.projekt, leistung(
            '10', 'Montage', '20', '80', pos(a, '10'), **STD))
        services.position_hinzufuegen(beleg=e, **leistung('60', *zusatz))
        e.positionen.filter(zeilenart=Zeilenart.ZUSCHLAG).update(
            zuschlag_auf='10, 60')
        services.zuschlaege_nachrechnen(e)
        return fest(e)

    def test_nach_menge(self, montage):
        """7.000 + 2.000 + 900 - 3.960."""
        b = self._abschlag(montage, 'Kranstunden', '10', '200', None, 'HUR')
        assert netto(b) == D('3960')
        services.zahlung_verbuchen(beleg_id=b.pk, datum=TAG,
                                   betrag=services.offener_betrag(b))
        s = rechnung(abnahme(montage))
        uebernehmen(s)

        assert ergebnis(s)[:2] == (D('5940'), D('0'))

    def test_pauschale(self, montage):
        """Die Anfahrt trägt der Benutzer ein; ihre 50 Nebenkosten fehlen,
        bis er „Zuschlag auf“ ergänzt."""
        self._abschlag(montage, 'Zusätzliche Anfahrt', '1', '500')
        s = rechnung(abnahme(montage))
        uebernehmen(s)
        eintragen(s, leistung('60', 'Zusätzliche Anfahrt', '1', '500'))
        assert pruefung(s).fehlbetrag == 50

        s.positionen.filter(zuschlag_prozent=10).update(
            zuschlag_auf='10, 20, 60')
        services.zuschlaege_nachrechnen(s)
        assert pruefung(s).fehlbetrag == 0

    @pytest.mark.parametrize('schritt', [
        lambda s: services.abschlaege_absetzen(beleg_id=s.pk), uebernehmen,
        services.zuschlaege_ergaenzen])
    def test_ergaenzte_nummer_bleibt(self, montage, schritt):
        """Regression: Der nächste Schritt setzte „Zuschlag auf“ zurück."""
        s = rechnung(abnahme(montage))
        eintragen(s, leistung('10', 'Montage', '20', '80', pos(montage, '10'),
                              **STD), leistung('60', 'Kran', '10', '200'))
        zeile = s.positionen.filter(zeilenart=Zeilenart.ZUSCHLAG)
        assert zeile.get().zuschlag_auf == '10'
        assert any('nicht auf 60 Kran' in h for h in pruefung(s).hinweise)
        zeile.update(zuschlag_auf='10, 60')
        assert not any('nicht auf' in h for h in pruefung(s).hinweise)

        schritt(s)

        assert services.gehoert_zu('60', zeile.get().zuschlag_auf)
        assert services.gehoert_zu('10', zeile.get().zuschlag_auf)


@pytest.mark.parametrize('satz', ['4', '5'])
def test_zuschlag_mit_dem_satz_der_nebenkosten(projekt, satz):  # noqa: F811
    """Nebenkosten 5 % im Auftrag, im Abschlag dazu „Winterbau“ mit demselben
    oder einem anderen Satz. Regression: Beim selben galt er als umbenannt und
    als zu viel; gelöscht fehlte er ohne Hinweis."""
    a = auftrag(projekt, leistung('10', 'Dach', '1', '10000'),
                leistung('20', 'Fassade', '1', '4000'),
                zuschlag('90', 'Nebenkosten', '5'))
    abschlag(projekt, leistung('10', 'Dach', '1', '10000', pos(a, '10')),
             zuschlag('91', 'Winterbau', satz, '10'))
    s = rechnung(abnahme(a))
    uebernehmen(s)
    assert ergebnis(s) == (D('4200'), D('0'), [])

    s.positionen.filter(bezeichnung='Winterbau').delete()
    assert pruefung(s).fehlbetrag == D(satz) * 100


@pytest.mark.parametrize('preis, meldet', [('75', True), ('50', False)])
def test_hoeherer_preis_im_abschlag_neben_weiterer_leistung(
        projekt, preis, meldet):  # noqa: F811
    """10 von 40 Std zu 75 statt 50 berechnet: 250 weniger. Regression: Die
    übrigen 30 Std verdeckten den Hinweis."""
    a = auftrag(projekt, leistung('10', 'Montage', '40', '50', **STD))
    abschlag(projekt, leistung('10', 'Montage', '10', preis, pos(a, '10'),
                               **STD))
    s = rechnung(abnahme(a))
    uebernehmen(s)

    assert [x.betrag for x in pruefung(s).vergleich.unter_abschlag] == (
        [D('250')] if meldet else [])


@pytest.mark.parametrize('stunden, meldet', [('4', True), ('40', False)])
def test_gleicher_name_in_anderer_einheit(
        projekt, stunden, meldet):  # noqa: F811
    """Regie pauschal 2.000 im Abschlag, hier nach Stunden zu 50."""
    a = auftrag(projekt, leistung('10', 'Dach', '1', '10000'))
    abschlag(projekt, leistung('10', 'Regiearbeiten', '1', '2000'))
    s = rechnung(abnahme(a))
    uebernehmen(s)
    eintragen(s, leistung('60', 'Regiearbeiten', stunden, '50', None, 'HUR'))

    assert any('wird abgezogen' in h
               for h in pruefung(s).hinweise) is meldet
