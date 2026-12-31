"""Schluss- und Teilschlussrechnung nach Abschlägen mit Zuschlägen, neben
früheren Rechnungen und zu abgenommenen Optionen. Sollwerte von Hand
gerechnet, netto.

Regression: Ein Zuschlag aus einem Abschlag fehlte in der Teilschlussrechnung
und galt in der Schlussrechnung für die ganze Menge."""

from decimal import Decimal as D

import pytest

from core.erweiterungen import Warnung
from faktura import services
from faktura.forms import BelegpositionForm
from faktura.models import (
    BelegTyp,
    Zahlung,
    Zahlungszuordnung,
    Zeilenart,
)

from .test_auftragsleistung import uebernehmen
from .test_vollstaendigkeit import (  # noqa: F401
    TAG,
    abnahme,
    abschlag,
    abschlagsentwurf,
    auftrag,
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

STD = {'einheit': 'HUR'}


def optional(**zeile):
    return zeile | {'optional': True}


def leistungen(beleg):
    return beleg.positionen.filter(ist_abzug=False)


def ergebnis(beleg):
    p = pruefung(beleg)
    return netto(beleg), p.fehlbetrag, [x.betrag for x in p.vergleich.zuviel]


class TestZuschlagAusAbschlag:

    @pytest.fixture
    def montage(self, projekt):  # noqa: F811
        """50 Std zu 100, Fassade 20.000, optional Samstag 50 %."""
        return auftrag(
            projekt, leistung('10', 'Montage', '50', '100', **STD),
            leistung('20', 'Fassade', '1', '20000'),
            optional(**zuschlag('91', 'Samstag', '50', '10')))

    def _abschlag(self, a, stunden, satz=None, text='Samstag', auf='10'):
        zeilen = [leistung('10', 'Montage', stunden, '100', pos(a, '10'),
                           **STD)]
        if satz:
            zeilen.append(zuschlag('91', text, satz, auf))
        return abschlag(a.projekt, *zeilen)

    def test_teilschluss(self, montage):
        """5.000 + 1.000 - 3.000."""
        self._abschlag(montage, '20', '50')

        t = rechnung(abnahme(montage, pos(montage, '10')))

        assert ergebnis(t) == (D('3000'), D('0'), [])

    def test_schluss_nur_auf_die_stunden_mit_zuschlag(self, montage):
        """5.000 + 500 - 4.000 - 1.500."""
        self._abschlag(montage, '40')
        self._abschlag(montage, '10', '50')

        s = rechnung(abnahme(montage))

        assert netto(s) == 0
        samstag = s.positionen.get(zeilenart=Zeilenart.ZUSCHLAG)
        assert (samstag.einzelpreis, samstag.zuschlag_prozent) == (
            D('500'), D('0'))

    def test_weitere_stunden_ohne_zuschlag(self, montage):
        """10 Std mit Samstag berechnet, die übrigen 40 und die Fassade
        ohne: 25.500 - 1.500."""
        self._abschlag(montage, '10', '50')
        s = rechnung(abnahme(montage))
        uebernehmen(s)

        assert ergebnis(s) == (D('24000'), D('0'), [])

    def test_verschiedene_saetze(self, montage):
        """5.000 + 625 + 1.250 - 6.875."""
        self._abschlag(montage, '25', '25')
        self._abschlag(montage, '25', '50')

        assert netto(rechnung(abnahme(montage))) == 0

    @pytest.mark.parametrize('teil, soll', [(True, '3000'), (False, '23000')])
    def test_nicht_im_auftrag(self, montage, teil, soll):
        """6.000 bzw. mit Fassade 26.000, minus 3.000."""
        self._abschlag(montage, '20', '50', text='Erschwernis')
        r = rechnung(abnahme(montage, *([pos(montage, '10')] if teil else [])))
        if not teil:
            uebernehmen(r)

        assert ergebnis(r) == (D(soll), D('0'), [])

    def test_auf_alles_gilt_auch_fuer_die_uebrige_leistung(self, montage):
        """Nebenkosten 3 % nur im Abschlag: 25.750 - 2.060."""
        self._abschlag(montage, '20', '3', text='Nebenkosten', auf='')
        s = rechnung(abnahme(montage))
        uebernehmen(s)

        assert netto(s) == D('23690')

    def test_geloescht_ist_fehlbetrag(self, montage):
        self._abschlag(montage, '40')
        self._abschlag(montage, '10', '50')
        s = rechnung(abnahme(montage))
        uebernehmen(s)
        s.positionen.filter(zeilenart=Zeilenart.ZUSCHLAG).delete()

        p = pruefung(s)

        assert p.fehlbetrag == 500
        assert 'Samstag' in p.vergleich.fehlend[0].text

    @pytest.mark.parametrize('auf', ['', '10'])
    def test_im_auftrag_umbenannt(self, projekt, auf):  # noqa: F811
        """„Erschwernis“ heißt im Auftrag jetzt anders und steht zweimal in
        der Rechnung: 200 mehr als erwartet."""
        a = auftrag(projekt, leistung('10', 'Montage', '20', '100', **STD),
                    zuschlag('90', 'Erschwernis', '10', auf))
        self._abschlag(a, '20')
        services.beleg_wiedereroeffnen(beleg_id=a.pk)
        a.positionen.filter(position='90').update(bezeichnung='Zulage')
        a = fest(a)

        assert ergebnis(rechnung(abnahme(a))) == (
            D('200'), D('0'), [D('200')])

    def test_nicht_in_der_basis_der_nebenkosten(self, projekt):  # noqa: F811
        """Nebenkosten 3 % im Auftrag, im Abschlag 3 % auf 1.000 ohne den
        Samstag: 2.000 + 60 + 500 - 1.530 = 1.030."""
        a = auftrag(projekt, leistung('10', 'Montage', '20', '100', **STD),
                    zuschlag('90', 'Nebenkosten', '3'),
                    optional(**zuschlag('91', 'Samstag', '50', '10')))
        self._abschlag(a, '10', '50')
        s = rechnung(abnahme(a))
        uebernehmen(s)

        assert ergebnis(s) == (D('1030'), D('0'), [])

    def test_umlage_nur_im_zweiten_abschlag(self, projekt):  # noqa: F811
        """Umlage 2 % nachträglich vereinbart: 10.000 - 200 - 4.000 -
        4.900, die Umlage steht einmal in der Rechnung."""
        a = auftrag(projekt, leistung('10', 'Montage', '100', '100', **STD))
        self._abschlag(a, '40')
        projekt.umlage_prozent = D('2')
        projekt.umlage_bezeichnung = 'Umlage'
        projekt.save()
        a.projekt.refresh_from_db()
        self._abschlag(a, '50')
        s = rechnung(abnahme(a))
        uebernehmen(s)

        assert netto(s) == D('900')
        assert s.positionen.filter(zeilenart=Zeilenart.ZUSCHLAG).count() == 1

    def test_erneut_absetzen(self, montage):
        """Ein weiterer Abschlag erhöht den Betrag: 500 + 250."""
        self._abschlag(montage, '10', '50')
        s = fest(rechnung(abnahme(montage)))
        self._abschlag(montage, '5', '50')
        _, neu = services.rechnung_korrigieren(beleg_id=s.pk)
        vorher = netto(neu)

        services.abschlaege_absetzen(beleg_id=neu.pk)
        services.abschlaege_absetzen(beleg_id=neu.pk)

        assert netto(neu) == vorher
        assert neu.positionen.get(
            zeilenart=Zeilenart.ZUSCHLAG).einzelpreis == D('750')

    @pytest.mark.parametrize('satz, betrag', [
        ('0', D('500')), ('', None)])
    def test_maske_behaelt_den_festen_betrag(self, montage, satz, betrag):
        """Das Preisfeld ist gesperrt und wird nicht gesendet."""
        self._abschlag(montage, '40')
        self._abschlag(montage, '10', '50')
        z = rechnung(abnahme(montage)).positionen.get(
            zeilenart=Zeilenart.ZUSCHLAG)

        assert _maske(z, satz) == betrag

    def test_satz_erst_in_der_maske_auf_null(self, projekt):  # noqa: F811
        a = auftrag(projekt, leistung('10', 'Dach', '1', '10000'),
                    zuschlag('90', 'Nebenkosten', '3'))
        abschlag(projekt, leistung('10', 'Dach', '1', '10000', pos(a, '10')))
        z = rechnung(abnahme(a)).positionen.get(zeilenart=Zeilenart.ZUSCHLAG)
        assert z.einzelpreis == D('300')

        assert _maske(z, '0') == 0


def _maske(zuschlag_, satz):
    """Einzelpreis nach dem Prüfen der Zeile, None bei einem Fehler."""
    felder = {'beleg': zuschlag_.beleg_id, 'zeilenart': 'zuschlag',
              'bezeichnung': zuschlag_.bezeichnung, 'position': zuschlag_.position,
              'zuschlag_prozent': satz, 'zuschlag_auf': '', 'steuersatz': '19.00'}
    form = BelegpositionForm(felder, instance=zuschlag_)
    return form.instance.einzelpreis if form.is_valid() else None


class TestNebenFruehererRechnung:

    @pytest.fixture
    def haus(self, projekt):  # noqa: F811
        return auftrag(projekt, leistung('10', 'Dach', '1', '10000'),
                       leistung('20', 'Fassade', '1', '20000'))

    def _weiterer_abschlag(self, a, weg):
        menge, preis = {'menge': ('0.2', '10000'), 'preis': ('1', '2000')}[weg]
        return abschlag(a.projekt, leistung(
            '10', 'Dach', menge, preis, pos(a, '10')))

    def _teilschluss(self, a):
        return fest(rechnung(abnahme(a, pos(a, '10'))))

    @pytest.mark.parametrize('weg', ['menge', 'preis'])
    @pytest.mark.parametrize('neu_erzeugt', [False, True])
    def test_neufassung_der_teilschlussrechnung(self, haus, weg, neu_erzeugt):
        """12.000 - 2.000: Der Abschlag kam zur berechneten Leistung dazu."""
        t = self._teilschluss(haus)
        self._weiterer_abschlag(haus, weg)
        _, neu = services.rechnung_korrigieren(beleg_id=t.pk)
        assert pruefung(neu).fehlbetrag == 2000
        if neu_erzeugt:
            neu.delete()
            neu = rechnung(t.abnahme)
        else:
            services.abschlaege_absetzen(beleg_id=neu.pk)

        assert ergebnis(neu) == (D('10000'), D('0'), [])

    def test_abschlag_nach_dem_storno(self, haus):
        """Die Teilschlussrechnung galt nicht mehr: 10.000 - 2.000."""
        t = self._teilschluss(haus)
        _, neu = services.rechnung_korrigieren(beleg_id=t.pk)
        neu.delete()
        self._weiterer_abschlag(haus, 'menge')

        assert ergebnis(rechnung(t.abnahme)) == (D('8000'), D('0'), [])

    def test_schlussrechnung_nach_neuer_teilschlussrechnung(self, haus):
        t = self._teilschluss(haus)
        self._weiterer_abschlag(haus, 'menge')
        _, neu = services.rechnung_korrigieren(beleg_id=t.pk)
        services.abschlaege_absetzen(beleg_id=neu.pk)
        fest(neu, mengen_bestaetigt=True)
        s = rechnung(abnahme(haus))
        uebernehmen(s)

        assert ergebnis(s) == (D('20000'), D('0'), [])

    @pytest.mark.parametrize('weg', ['menge', 'preis'])
    def test_gewoehnliche_rechnung(self, haus, weg):
        """Dach gewöhnlich berechnet, dann 2.000 mehr als Abschlag."""
        self._gewoehnlich(haus)
        self._weiterer_abschlag(haus, weg)
        s = rechnung(abnahme(haus))
        uebernehmen(s)

        assert ergebnis(s) == (D('20000'), D('0'), [])

        leistungen(s).filter(bezeichnung='Dach').delete()
        assert ergebnis(s)[:2] == (D('18000'), D('2000'))

    def test_gewoehnliche_rechnung_neben_der_teilschlussrechnung(
            self, projekt):  # noqa: F811
        """20 Std teilschlussgerechnet, 5 weitere gewöhnlich. Aus der Abnahme
        neu erzeugt schlägt sie die offenen 15 vor, 500 fehlen."""
        a = auftrag(projekt, leistung('10', 'Montage', '20', '100', **STD),
                    leistung('20', 'Fassade', '1', '20000'))
        t = self._teilschluss(a)
        self._zusatz(a, 'Montage', '5', '100', **STD)
        _, neu = services.rechnung_korrigieren(beleg_id=t.pk)
        assert ergebnis(neu) == (D('2000'), D('0'), [])

        neu.delete()
        assert ergebnis(rechnung(t.abnahme)) == (D('1500'), D('500'), [])

    def test_mehrfach_neu_geschrieben(self, haus):
        """Der Abschlag kam neben der zweiten Fassung. Regression: „mehr als
        erwartet“."""
        t = self._teilschluss(haus)
        _, neu = services.rechnung_korrigieren(beleg_id=t.pk)
        t = fest(neu)
        self._weiterer_abschlag(haus, 'menge')
        _, neu = services.rechnung_korrigieren(beleg_id=t.pk)
        services.abschlaege_absetzen(beleg_id=neu.pk)

        assert ergebnis(neu) == (D('10000'), D('0'), [])

    def test_gewoehnliche_rechnung_vor_und_nach_dem_abschlag(self, haus):
        """10.000 und 1.000 gewöhnlich, 2.000 als Abschlag. Regression:
        „mehr als erwartet“."""
        self._gewoehnlich(haus)
        self._weiterer_abschlag(haus, 'menge')
        self._zusatz(haus, 'Dach', '0.1', '10000')
        s = rechnung(abnahme(haus))
        uebernehmen(s)

        assert ergebnis(s) == (D('20000'), D('0'), [])

    def _zusatz(self, a, text, menge, preis, **felder):
        n = services.beleg_anlegen(projekt=a.projekt, typ=BelegTyp.RECHNUNG,
                                   steuerliches_leistungsdatum=TAG)
        services.position_hinzufuegen(beleg=n, **leistung(
            '10', text, menge, preis, pos(a, '10'), **felder))
        return fest(n, mengen_bestaetigt=True)

    def _gewoehnlich(self, a):
        n = services.beleg_umwandeln(beleg_id=a.pk, neuer_typ=BelegTyp.RECHNUNG)
        n.positionen.filter(bezeichnung='Fassade').delete()
        n.steuerliches_leistungsdatum = TAG
        n.save()
        return fest(n)


class TestAbgenommeneOption:

    def test_teilschluss(self, projekt):  # noqa: F811
        a = auftrag(projekt, leistung('10', 'Dach', '1', '10000'),
                    leistung('20', 'Dachfenster', '1', '500', optional=True),
                    leistung('30', 'Fassade', '1', '20000'))

        t = rechnung(abnahme(a, pos(a, '10'), pos(a, '20')))
        assert ergebnis(t) == (D('10000'), D('500'), [])

        uebernehmen(t)
        assert ergebnis(t) == (D('10500'), D('0'), [])


class TestHinweise:

    @pytest.mark.parametrize('satz, meldet', [
        ('19.00', False), ('7.00', True), ('0.00', True)])
    def test_steuersatz_anders_als_im_auftrag(
            self, projekt, satz, meldet):  # noqa: F811
        a = auftrag(projekt, leistung('10', 'Dach', '1', '10000'))
        s = rechnung(abnahme(a))
        uebernehmen(s)
        s.positionen.update(steuersatz=satz)

        warnungen = [h for h in pruefung(s).hinweise if isinstance(h, Warnung)]

        assert bool(warnungen) is meldet

    @pytest.mark.parametrize('satz, meldet', [('7.00', False), ('19.00', True)])
    def test_pauschaler_abschlag_mit_anderem_steuersatz(
            self, projekt, satz, meldet):  # noqa: F811
        """Der Auftrag hat nur 7 %, die neue Zeile ist mit 19 % vorbelegt."""
        auftrag(projekt, leistung('10', 'Bücher', '100', '30', satz='7.00'))
        a = abschlagsentwurf(projekt, leistung(
            '1', 'Abschlagszahlung', '1', '1000', satz=satz))

        assert any('Umsatzsteuer' in h
                   for h in services.rechnungshinweise(a)) is meldet

    @pytest.mark.parametrize('name, fehlt', [
        ('Samstagszuschlag 50 %', '600'), ('Teilbetrag Gerüst', '600'),
        ('Zahlungsplan', '600'), ('Anzahlung', '0'),
        ('2. Abschlagszahlung', '0')])
    def test_pauschale_neben_leistungen(self, projekt, name, fehlt):  # noqa: F811
        a = auftrag(projekt, leistung('10', 'Dach', '1', '10000'))
        abschlag(projekt, leistung('10', 'Dach', '1', '4000', pos(a, '10')),
                 leistung('20', name, '1', '600'))

        assert pruefung(rechnung(abnahme(a))).fehlbetrag == D(fehlt)

    @pytest.mark.parametrize('name, hinweis', [
        ('30 % der Auftragssumme', False), ('Samstagszuschlag 50 %', True)])
    def test_pauschale_allein(self, projekt, name, hinweis):  # noqa: F811
        a = auftrag(projekt, leistung('10', 'Dach', '1', '10000'))
        abschlag(projekt, leistung('10', name, '1', '600'))
        s = rechnung(abnahme(a))
        uebernehmen(s)

        assert any(name in h for h in pruefung(s).hinweise) is hinweis

    def test_ein_abschlag_ueber_dem_auftragspreis(self, projekt):  # noqa: F811
        """12.000 gefordert, zum Auftragspreis 10.000."""
        a = auftrag(projekt, leistung('10', 'Dach', '1', '10000'))
        abschlag(projekt, leistung('10', 'Dach', '1', '12000', pos(a, '10')))

        v = pruefung(rechnung(abnahme(a))).vergleich

        assert [x.betrag for x in v.unter_abschlag] == [D('2000')]

    def test_putz_von_hand_im_abschlag(self, projekt):  # noqa: F811
        """60 m² von Hand, die Schlussrechnung mit den 100 m² des Auftrags."""
        a = auftrag(projekt, leistung('10', 'Putz', '100', '100',
                                      einheit='MTK'))
        abschlag(projekt, leistung('10', 'Putz', '60', '100', einheit='MTK'))
        s = rechnung(abnahme(a))
        uebernehmen(s)
        assert ergebnis(s)[1:] == (D('0'), [D('6000')])

        leistungen(s).filter(auftragsposition=None).delete()
        assert ergebnis(s) == (D('4000'), D('0'), [])

    def test_zusaetzlicher_putz_geloescht(self, projekt):  # noqa: F811
        """100 m² des Auftrags und 20 von Hand, beides bezahlt."""
        a = auftrag(projekt, leistung('10', 'Putz', '100', '100',
                                      einheit='MTK'))
        abschlag(projekt, leistung('10', 'Putz', '100', '100', pos(a, '10'),
                                   'MTK'),
                 leistung('20', 'Putz', '20', '100', einheit='MTK'))
        s = rechnung(abnahme(a))
        leistungen(s).filter(auftragsposition=None).delete()

        assert pruefung(s).fehlbetrag == 2000

    def test_rest_einer_zahlung_ohne_kunde(self, projekt):  # noqa: F811
        """14.280 gezahlt, davon 11.900 dem Abschlag zugeordnet."""
        a = auftrag(projekt, leistung('10', 'Dach', '1', '20000'))
        b = fest(abschlagsentwurf(projekt, leistung(
            '10', 'Dach', '0.5', '20000', pos(a, '10'))))
        z = Zahlung.objects.create(datum=TAG, betrag=D('14280'))
        Zahlungszuordnung.objects.create(zahlung=z, beleg=b, betrag=D('11900'))

        s = rechnung(abnahme(a))

        assert services.nicht_zugeordnete_zahlungen(s) == [z]

    def test_umlage_neben_optionalem_nachlass(self, projekt):  # noqa: F811
        """10.000 - 2 %; der optionale Nachlass ist nicht die Umlage."""
        projekt.umlage_prozent = D('2')
        projekt.umlage_bezeichnung = 'Umlage'
        projekt.save()
        a = auftrag(projekt, leistung('10', 'Dach', '1', '10000'),
                    optional(**zuschlag('90', 'Nachlass', '-3')))
        s = rechnung(abnahme(a))
        uebernehmen(s)

        assert ergebnis(s) == (D('9800'), D('0'), [])
