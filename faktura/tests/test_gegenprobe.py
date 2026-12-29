"""Gegenprobe der Schluss- und Teilschlussrechnung (R-228): stimmt bei jeder
richtigen Rechnung und schlägt bei den früheren Fehlern an. Sollwerte von
Hand gerechnet, brutto; Dach und Fassade je 10.000 netto."""

from decimal import Decimal as D

import pytest

from core import rechnen
from faktura import services
from faktura.models import (
    Abnahme,
    Abnahmeart,
    Abzugsgrundlage,
    Beleg,
    Belegposition,
    BelegTyp,
    Projekt,
    Rechnungsart,
)
from faktura.services import abschlaege as abschlagsmodul
from faktura.tests.test_teilschluss_zahlung import (  # noqa: F401
    TAG,
    _schluss,
    projekt,
)
from faktura.tests.test_teilschluss_zuschlag import _zeile, _zuschlag

pytestmark = pytest.mark.django_db


def _beleg(projekt, typ, *zeilen, zuschlag=None, **felder):  # noqa: F811
    """``zeilen``: (Nummer, Betrag, Steuersatz, Auftragsposition)."""
    beleg = services.beleg_anlegen(projekt=projekt, typ=typ, **felder)
    for nummer, betrag, satz, position in zeilen:
        _zeile(beleg, nummer, f'Leistung {nummer}', betrag, satz, position)
    if zuschlag:
        _zuschlag(beleg, zuschlag)
    else:
        services.zuschlaege_ergaenzen(beleg)
    return services.beleg_festschreiben(beleg_id=beleg.pk)


def _auftrag(projekt, saetze=('19.00', '19.00'), zuschlag=None):  # noqa: F811
    beleg = _beleg(projekt, BelegTyp.AUFTRAG,
                   ('10', '10000', saetze[0], None),
                   ('20', '10000', saetze[1], None), zuschlag=zuschlag)
    return [beleg.positionen.get(position=nr) for nr in ('10', '20')]


def _abschlag(projekt, *zeilen, zuschlag=None):  # noqa: F811
    return _beleg(projekt, BelegTyp.RECHNUNG,
                  *((p.position, betrag, p.steuersatz, p)
                    for p, betrag in zeilen),
                  zuschlag=zuschlag, rechnungsart=Rechnungsart.ABSCHLAG,
                  leistungsdatum=TAG, leistungsdatum_bis=TAG)


def _teilentwurf(position):
    abnahme = Abnahme.objects.create(
        auftrag=position.beleg, art=Abnahmeart.TEIL, abgenommen_am=TAG)
    abnahme.positionen.add(position)
    return services.rechnung_aus_abnahme(abnahme_id=abnahme.pk)


def _zahlen(beleg, betrag, **felder):
    services.zahlung_verbuchen(beleg_id=beleg.pk, datum=TAG,
                               betrag=D(betrag), **felder)


def _offen_zahlen(beleg):
    _zahlen(beleg, services.offener_betrag(beleg))


def _stimmt(rechnung, brutto):
    probe = services.gegenprobe_rechnen(rechnung)
    assert probe.erwartet == pytest.approx(D(brutto), abs=D('0.01'))
    assert probe.rechnung == pytest.approx(D(brutto), abs=D('0.01'))
    assert probe.stimmt


class TestRichtigeRechnungen:

    @pytest.mark.parametrize('einstellung, zahlung, brutto', [
        # 11.781 - 5.890,50: Leistung und Abschlag je minus 1 %
        ({'umlage_prozent': D('1')}, None, '5890.50'),
        # 11.900 - 5.890,50; die Umlage geht erst nach dem Brutto ab
        ({'umlage_prozent': D('1'),
          'umlage_grundlage': Abzugsgrundlage.BRUTTO}, None, '6009.50'),
        # 11.900 - 5.450: 10 % von 5.000 einbehalten
        ({'einbehalt_prozent': D('10')}, None, '6450.00'),
        # 11.900 - 3.570
        ({}, {'betrag': '3570', 'kuerzung': D('2380')}, '8330.00'),
        # 11.900 - 5.950: Skonto gilt als bezahlt
        ({}, {'betrag': '5831', 'skonto': D('119')}, '5950.00'),
        # 11.900 - 1.000,01
        ({}, {'betrag': '1000.01'}, '10899.99'),
    ])
    def test_umlage_einbehalt_kuerzung_skonto(self, projekt, einstellung,  # noqa: F811
                                              zahlung, brutto):
        Projekt.objects.filter(pk=projekt.pk).update(**einstellung)
        projekt.refresh_from_db()
        dach, = _auftrag(projekt)[:1]
        abschlag = _abschlag(projekt, (dach, '5000'))
        if zahlung:
            _zahlen(abschlag, **zahlung)
        else:
            _offen_zahlen(abschlag)

        _stimmt(_schluss(projekt), brutto)

    def test_zwei_steuersaetze_halb_bezahlt(self, projekt):  # noqa: F811
        """11.900 + 10.700 - 5.115; Abschlag 5.950 + 4.280."""
        dach, fassade = _auftrag(projekt, ('19.00', '7.00'))
        _zahlen(_abschlag(projekt, (dach, '5000'), (fassade, '4000')), '5115')

        _stimmt(_schluss(projekt), '17485.00')

    def test_teilschluss_mit_zwei_steuersaetzen(self, projekt):  # noqa: F811
        """Abschlag offen: Teilschluss 11.900, danach 4.280 bezahlt, Schluss
        10.700 - 4.280."""
        dach, fassade = _auftrag(projekt, ('19.00', '7.00'))
        abschlag = _abschlag(projekt, (dach, '5000'), (fassade, '4000'))
        teil = _teilentwurf(dach)
        _stimmt(teil, '11900.00')
        services.beleg_festschreiben(beleg_id=teil.pk)
        _offen_zahlen(abschlag)

        _stimmt(_schluss(projekt), '6420.00')

    def test_teilschluss_mit_teilzahlung_und_zuschlag(self, projekt):  # noqa: F811
        """3 % Nebenkosten, Abschlag 9.270 netto, 1/3 bezahlt (3.677,10).
        Teilschluss 12.257 - 5/9 davon (2.042,83)."""
        dach, fassade = _auftrag(projekt, zuschlag='3')
        _zahlen(_abschlag(projekt, (dach, '5000'), (fassade, '4000')),
                '3677.10')

        _stimmt(_teilentwurf(dach), '10214.17')

    def test_offene_teilabnahme_neben_der_schlussrechnung(self, projekt):  # noqa: F811
        """Die Schlussrechnung lässt die Teilleistung aus: 11.900 - 4.760."""
        dach, fassade = _auftrag(projekt)
        _offen_zahlen(_abschlag(projekt, (dach, '5000'), (fassade, '4000')))
        abnahme = Abnahme.objects.create(
            auftrag=dach.beleg, art=Abnahmeart.TEIL, abgenommen_am=TAG)
        abnahme.positionen.add(dach)

        _stimmt(_schluss(projekt), '7140.00')

    def test_abzug_von_hand(self, projekt):  # noqa: F811
        """Altdaten: Der Abschlag steht nur mit seiner Nummer im Text."""
        dach, _ = _auftrag(projekt)
        abschlag = _abschlag(projekt, (dach, '5000'))
        rechnung = services.beleg_anlegen(
            projekt=projekt, typ=BelegTyp.RECHNUNG,
            rechnungsart=Rechnungsart.SCHLUSS, leistungsdatum=TAG)
        _zeile(rechnung, '10', 'Dach', '10000', '19.00', dach)
        services.position_hinzufuegen(
            beleg=rechnung, bezeichnung=f'Abschlag {abschlag.nummer}',
            menge=D('1'), einheit='LS', einzelpreis=D('-5000'),
            steuersatz='19.00', ist_abzug=True)

        _stimmt(rechnung, '5950.00')

    def test_bestand_ohne_zuschlag_abgesetzt(self, projekt):  # noqa: F811
        """Eine ältere Teilschlussrechnung hat 150 Nebenkosten ausgelassen:
        Bei der nächsten Teilschlussrechnung kein Sollbetrag, die
        Schlussrechnung setzt sie nach (12.257 - 4.902,80 - 178,50)."""
        dach, fassade = _auftrag(projekt, zuschlag='3')
        _offen_zahlen(_abschlag(projekt, (dach, '5000'), (fassade, '4000')))
        alt = _teilentwurf(dach)
        services.beleg_festschreiben(beleg_id=alt.pk)
        Belegposition.objects.filter(beleg=alt, ist_abzug=True).update(
            einzelpreis=D('-5000'))

        entwurf = _teilentwurf(fassade)
        assert services.gegenprobe_rechnen(entwurf) is None
        entwurf.delete()
        Abnahme.objects.filter(positionen=fassade).delete()
        _stimmt(_schluss(projekt), '7175.70')


class TestFruehereFehler:
    """Mit dem alten Verhalten weicht die Gegenprobe ab, und die Rechnung
    lässt sich nicht festschreiben."""

    def _gesperrt(self, rechnung):
        assert not services.gegenprobe_rechnen(rechnung).stimmt
        with pytest.raises(services.FakturaError):
            services.beleg_festschreiben(beleg_id=rechnung.pk)

    def test_abschlag_nicht_abgesetzt(self, projekt):  # noqa: F811
        dach, _ = _auftrag(projekt)
        _offen_zahlen(_abschlag(projekt, (dach, '3000')))
        rechnung = services.beleg_anlegen(
            projekt=projekt, typ=BelegTyp.RECHNUNG,
            rechnungsart=Rechnungsart.SCHLUSS, leistungsdatum=TAG)
        _zeile(rechnung, '10', 'Dach', '10000', '19.00', dach)

        self._gesperrt(rechnung)

    def test_zahlung_auf_alle_positionen_verteilt(self, projekt,  # noqa: F811
                                                  monkeypatch):
        """8.222,22 statt 6.000."""
        dach, fassade = _auftrag(projekt)
        abschlag = _abschlag(projekt, (dach, '5000'), (fassade, '4000'))
        services.beleg_festschreiben(beleg_id=_teilentwurf(dach).pk)
        _offen_zahlen(abschlag)

        def alter_rest(abzug):
            quelle = abzug.abgesetzte_position
            brutto = services.belegsummen(quelle.beleg).brutto
            bezahlt = abschlagsmodul.vereinnahmt(quelle.beleg)
            return rechnen.auf_cent(
                quelle.einzelpreis * (brutto - bezahlt) / brutto)
        monkeypatch.setattr(abschlagsmodul, 'abschlagsrest', alter_rest)
        rechnung = _schluss(projekt)

        assert services.belegsummen(rechnung).netto == D('8222.22')
        self._gesperrt(rechnung)

    def test_zuschlag_ausgelassen(self, projekt):  # noqa: F811
        """5.300 statt 5.150."""
        dach, fassade = _auftrag(projekt, zuschlag='3')
        _offen_zahlen(_abschlag(projekt, (dach, '5000'), (fassade, '4000')))
        teil = _teilentwurf(dach)
        Belegposition.objects.filter(beleg=teil, ist_abzug=True).update(
            einzelpreis=D('-5000'))
        teil = Beleg.objects.get(pk=teil.pk)

        assert services.belegsummen(teil).netto == D('5300')
        self._gesperrt(teil)

    def test_zu_niedrig(self, projekt):  # noqa: F811
        """Auch in die andere Richtung: 1.000 zu viel abgesetzt."""
        dach, _ = _auftrag(projekt)
        _offen_zahlen(_abschlag(projekt, (dach, '3000')))
        rechnung = _schluss(projekt)
        Belegposition.objects.filter(beleg=rechnung, ist_abzug=True).update(
            einzelpreis=D('-4000'))

        self._gesperrt(Beleg.objects.get(pk=rechnung.pk))
