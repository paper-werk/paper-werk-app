"""Leistungen und Anzahlungen ohne Bezug zum Auftrag im Projekt einer
Schlussrechnung, Teilbeträge auf Optionen und der Steuerfall."""

from decimal import Decimal as D

import pytest

from faktura import services
from faktura.models import Beleg, BelegTyp, Kontakt, Projekt
from faktura.steuerfall import Steuerfall

from .test_auftragsleistung import uebernehmen
from .test_vollstaendigkeit import (
    TAG,
    abnahme,
    abschlag,
    abschlagsentwurf,
    auftrag,
    fest,
    leistung,
    netto,
    pos,
    rechnung,
    zahlen,
)

pytestmark = pytest.mark.django_db


@pytest.fixture
def projekt(db):
    kunde = Kontakt.anlegen(nummer='K-9100', name='Bauherr GmbH',
                            strasse='Am Platz 1', plz='84028', ort='Landshut')
    return Projekt.objects.create(nummer='2026-900', bezeichnung='Haus',
                                  kunde=kunde)


def bezahlt(projekt, *zeilen):
    ab = abschlag(projekt, *zeilen)
    zahlen(ab)
    return ab


def gewoehnlich(projekt, *zeilen):
    r = services.beleg_anlegen(projekt=projekt, typ=BelegTyp.RECHNUNG,
                               leistungsdatum=TAG)
    for zeile in zeilen:
        services.position_hinzufuegen(beleg=r, **zeile)
    return r


def hinweise(beleg):
    return services.schluss_pruefen(beleg).hinweise


class TestTeilbetraegeAufOptionen:
    """Regression: Zweimal 2.500 auf eine Option zu 5.000 ergaben zwei
    Gauben."""

    @pytest.fixture
    def gaube(self, projekt):
        return auftrag(projekt, leistung('10', 'Dach', '1', '10000'),
                       leistung('20', 'Gaube', '1', '5000', optional=True))

    def test_schlussrechnung(self, projekt, gaube):
        for _ in range(2):
            bezahlt(projekt, leistung('20', 'Gaube', '1', '2500',
                                      pos(gaube, '20')))
        s = rechnung(abnahme(gaube))
        uebernehmen(s)
        assert netto(s) == D('10000')

    def test_teilschlussrechnung(self, projekt, gaube):
        for _ in range(2):
            bezahlt(projekt, leistung('20', 'Gaube', '1', '2500',
                                      pos(gaube, '20')))
        assert netto(rechnung(abnahme(gaube, pos(gaube, '20')))) == 0

    def test_andere_einheit(self, projekt, gaube):
        """180 € in Stunden auf eine Pauschale: höchstens die Pauschale."""
        bezahlt(projekt, leistung('20', 'Gaube', '3', '60', pos(gaube, '20'),
                                  'HUR'))
        s = rechnung(abnahme(gaube))
        assert netto(s) == D('5000') - D('180')

    def test_abrufe_zum_auftragspreis_bleiben_summiert(self, projekt, gaube):
        for _ in range(2):
            bezahlt(projekt, leistung('20', 'Gaube', '1', '5000',
                                      pos(gaube, '20')))
        assert netto(rechnung(abnahme(gaube))) == 0


class TestPauschaleNichtInDerRechnung:
    """Regression: Eine abgesetzte Pauschale mit eigener Leistung fehlte ohne
    Hinweis."""

    @pytest.mark.parametrize('text, genannt', [
        ('Zusätzlicher Kamindurchbruch', True),
        ('Abschlagszahlung', False), ('2. Rate', False),
        ('30 % laut Zahlungsplan', False)])
    def test_hinweis(self, projekt, text, genannt):
        a = auftrag(projekt, leistung('10', 'Dach', '1', '10000'))
        bezahlt(projekt, leistung('1', text, '1', '800'))
        s = rechnung(abnahme(a))
        uebernehmen(s)
        assert any('800,00' in h for h in hinweise(s)) is genannt

        services.position_hinzufuegen(beleg=s, **leistung(
            '50', text, '1', '800'))
        assert not any('nicht in dieser' in h for h in hinweise(s))

    def test_option_als_warnung(self, projekt):
        a = auftrag(projekt, leistung('10', 'Dach', '1', '10000'),
                    leistung('20', 'Gaube', '1', '5000', optional=True))
        bezahlt(projekt, leistung('1', 'Gaube', '1', '5000'))
        s = rechnung(abnahme(a))
        uebernehmen(s, {pos(a, '10').pk: D('1')})
        assert getattr(hinweise(s)[0], 'ist_warnung', False)

        uebernehmen(s)
        assert not any('nicht in dieser' in h for h in hinweise(s))


class TestFruehereRechnungOhneBezug:

    def test_anzahlung_als_gewoehnliche_rechnung(self, projekt):
        """Regression: 10.000 ohne Hinweis auf die berechneten 3.000."""
        a = auftrag(projekt, leistung('10', 'Dach', '1', '10000'))
        r = fest(gewoehnlich(projekt, leistung(
            '1', 'Anzahlung laut Vertrag', '1', '3000')))
        s = rechnung(abnahme(a))
        uebernehmen(s)
        assert any(r.nummer in h and '3.000,00' in h for h in hinweise(s))

    def test_mit_bezug_kein_hinweis(self, projekt):
        a = auftrag(projekt, leistung('10', 'Dach', '1', '10000'),
                    leistung('20', 'Rinne', '1', '1000'))
        r = fest(gewoehnlich(projekt, leistung('10', 'Rinne', '1', '1000',
                                               pos(a, '20'))))
        s = rechnung(abnahme(a))
        uebernehmen(s)
        assert not any(r.nummer in h for h in hinweise(s))


class TestVonHandAbgezogen:

    @pytest.fixture
    def zaun(self, projekt):
        """Zweiter Auftrag nach dem Dach mit einem Abschlag über 1.000."""
        dach = auftrag(projekt, leistung('10', 'Dach', '1', '4000'))
        self.ab = bezahlt(projekt, leistung('1', 'Abschlag', '1', '1000'))
        self.dach = pos(dach, '10')
        return lambda: auftrag(projekt, leistung('10', 'Zaun', '1', '5000'))

    def test_ganz(self, projekt, zaun):
        """Regression: Der Abschlag ging ein zweites Mal ab, 4.000 statt
        5.000."""
        fest(gewoehnlich(
            projekt, leistung('10', 'Dach', '1', '4000', self.dach),
            leistung('20', f'abzüglich {self.ab.nummer}', '1', '-1000')))
        s = rechnung(abnahme(zaun()))
        uebernehmen(s)
        assert netto(fest(s)) == D('5000')

    def test_minderung_nennt_nur_die_nummer(self, projekt, zaun):
        """200 Nachlass sind keine Absetzung der 1.000."""
        fest(gewoehnlich(
            projekt, leistung('10', 'Dach', '1', '4000', self.dach),
            leistung('20', f'Minderung zu {self.ab.nummer}', '1', '-200')))
        s = rechnung(abnahme(zaun()))
        uebernehmen(s)
        assert netto(s) == D('4000')


def test_abschlag_vor_auftrag_im_entwurf(projekt):
    """Der pauschale Abschlag kann zum Auftrag im Entwurf gehören."""
    entwurf = services.beleg_anlegen(projekt=projekt, typ=BelegTyp.AUFTRAG)
    services.position_hinzufuegen(beleg=entwurf, **leistung(
        '10', 'Dach', '1', '10000'))
    ab = bezahlt(projekt, leistung('1', 'Abschlag', '1', '3000'))
    s = rechnung(abnahme(auftrag(projekt, leistung(
        '10', 'Zaun', '1', '5000'))))
    uebernehmen(s)
    assert any('ohne Auftragsbezug' in h and ab.nummer in h
               for h in hinweise(s))


def test_gewoehnliche_rechnung_nach_der_schlussrechnung(projekt):
    """Regression: Ohne Hinweis ein zweites Mal berechnet."""
    a = auftrag(projekt, leistung('10', 'Montage', '40', '60', einheit='HUR'))
    s = rechnung(abnahme(a))
    services.position_hinzufuegen(beleg=s, **leistung(
        '10', 'Montage laut Auftrag', '40', '60', einheit='HUR'))
    s = fest(s)
    r = gewoehnlich(projekt, leistung('10', 'Montage', '40', '60',
                                      pos(a, '10'), 'HUR'))
    assert any(s.nummer in h for h in services.rechnungshinweise(r))


class TestSteuerfall:

    def test_aus_dem_auftrag(self, projekt):
        """Regression: Der Vermerk zu § 13b fehlte."""
        a = auftrag(projekt, leistung('10', 'Dach', '1', '10000', satz='0.00'))
        Beleg.objects.filter(pk=a.pk).update(steuerfall=Steuerfall.INLAND_13B)
        a.refresh_from_db()
        assert rechnung(abnahme(a)).steuerfall == Steuerfall.INLAND_13B

    def test_abschlag_mit_anderem(self, projekt):
        a = auftrag(projekt, leistung('10', 'Dach', '1', '10000'))
        e = abschlagsentwurf(projekt, leistung('1', 'Abschlag', '1', '3000',
                                               satz='0.00'))
        Beleg.objects.filter(pk=e.pk).update(steuerfall=Steuerfall.INLAND_13B)
        ab = fest(Beleg.objects.get(pk=e.pk))
        zahlen(ab)
        s = rechnung(abnahme(a))
        uebernehmen(s)
        assert any('§ 13b' in h and ab.nummer in h for h in hinweise(s))


def test_abschlagszahlung_neben_leistungen_fehlt_nicht(projekt):
    """Regression: Die Bestätigung verlangte die bezahlte Abschlagszahlung
    noch einmal, sobald der Abschlag auch Leistungen enthielt."""
    a = auftrag(projekt, leistung('10', 'Dach', '1', '10000'))
    bezahlt(projekt, leistung('10', 'Dach', '1', '4000', pos(a, '10')),
            leistung('20', 'Abschlagszahlung', '1', '2000'))
    s = rechnung(abnahme(a))
    assert services.schluss_pruefen(s).fehlbetrag == 0
    assert netto(fest(s)) == D('4000')


def test_ein_cent_rundung_ist_nicht_ueber_dem_auftrag(projekt):
    a = auftrag(projekt, leistung('10', 'Dach', '1', '7777.77'))
    zeile = leistung('10', 'Dach', '0.5', '7777.77', pos(a, '10'))
    bezahlt(projekt, zeile)
    assert services.rechnungshinweise(abschlagsentwurf(projekt, zeile)) == []


class TestAndereEinheitGleicherPreis:
    """Im Auftrag Stück, im Abschlag pauschal, derselbe Einzelpreis: Nur die
    Bezeichnung der Einheit weicht ab."""

    def test_option_ohne_menge(self, projekt):
        """Regression: Die Schlussrechnung ließ die Leistung weg."""
        a = auftrag(projekt, leistung('10', 'Dach', '1', '10000'),
                    leistung('20', 'Prüfung', '0', '800', einheit='C62',
                             optional=True))
        for menge in ('0.3', '1'):
            bezahlt(projekt, leistung('20', 'Prüfung', menge, '800',
                                      pos(a, '20')))
        s = rechnung(abnahme(a))
        uebernehmen(s, {pos(a, '10').pk: D('1')})
        assert netto(s) == D('10000')
        assert services.schluss_pruefen(s).fehlbetrag == 0

    def test_teilmengen_statt_der_ganzen(self, projekt):
        """0,45 Stück und 0,35 pauschal von 1: geleistet sind 0,8."""
        a = auftrag(projekt, leistung('10', 'Planung', '1', '1000',
                                      einheit='C62'))
        bezahlt(projekt, leistung('10', 'Planung', '0.45', '1000',
                                  pos(a, '10'), 'C62'))
        bezahlt(projekt, leistung('10', 'Planung', '0.35', '1000',
                                  pos(a, '10')))
        s = rechnung(abnahme(a))
        assert s.positionen.get(ist_abzug=False).menge == D('0.8')
        assert services.schluss_pruefen(s).fehlbetrag == D('200')

