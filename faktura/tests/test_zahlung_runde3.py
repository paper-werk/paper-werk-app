"""Offener Betrag nach einer Teilschlussrechnung, Einbehaltsgrenze beim
Folgeauftrag, Hinweise vor einer Mahnung."""

from decimal import Decimal as D

import pytest
from django.core.exceptions import ValidationError

from faktura import services
from faktura.models import Beleg, BelegStatus, BelegTyp, Zahlung

from .test_teilschluss_zahlung import (  # noqa: F401
    TAG,
    _abschlag,
    _auftrag,
    _teilschluss,
    projekt,
)

pytestmark = pytest.mark.django_db


def gewoehnlich(projekt, preis='10000'):  # noqa: F811
    r = services.beleg_anlegen(projekt=projekt, typ=BelegTyp.RECHNUNG,
                               leistungsdatum=TAG)
    services.position_hinzufuegen(
        beleg=r, bezeichnung='Dach', menge=D('1'), einheit='LS',
        einzelpreis=D(preis), steuersatz='19.00')
    return services.beleg_festschreiben(beleg_id=r.pk)


def hinweise(rechnung):
    Beleg.objects.filter(pk=rechnung.pk).update(faellig_am=TAG)
    return services.mahnungshinweise(
        services.mahnung_erstellen(beleg_id=rechnung.pk, stufe=1))


class TestKuerzungNachTeilschluss:

    def test_an_vorhandener_zahlung(self, projekt):  # noqa: F811
        """Regression: Die nachgetragene Kürzung galt als vor der
        Teilschlussrechnung erfasst; der Abschlag forderte 555,56 zu viel."""
        dach, fassade = _auftrag(projekt, 'Dach', 'Fassade')
        ab = _abschlag(projekt, (dach, '5000'), (fassade, '4000'))
        zuordnung = services.zahlung_verbuchen(
            beleg_id=ab.pk, datum=TAG, betrag=D('5000')).zuordnungen.get()
        _teilschluss(dach)
        vorher = services.offener_betrag(ab)

        zuordnung.kuerzung = D('1000')
        with pytest.raises(ValidationError) as fehler:
            zuordnung.full_clean()
        assert 'kuerzung' in fehler.value.message_dict

        services.zahlung_verbuchen(beleg_id=ab.pk, datum=TAG, betrag=D('0'),
                                   kuerzung=D('1000'))
        assert services.offener_betrag(
            Beleg.objects.get(pk=ab.pk)) == vorher - D('1000')

    def test_vor_der_teilschlussrechnung_aenderbar(self, projekt):  # noqa: F811
        dach, fassade = _auftrag(projekt, 'Dach', 'Fassade')
        ab = _abschlag(projekt, (dach, '5000'), (fassade, '4000'))
        zuordnung = services.zahlung_verbuchen(
            beleg_id=ab.pk, datum=TAG, betrag=D('5000')).zuordnungen.get()
        zuordnung.kuerzung = D('1000')
        zuordnung.full_clean()

    @pytest.mark.parametrize('fassade_, kuerzung', [
        ('4000', '1000'), ('777', '235.23'), ('4000', '333.33')])
    def test_ausgeglichen_bleibt_ausgeglichen(self, projekt, fassade_,  # noqa: F811
                                              kuerzung):
        """Regression: Ein Cent blieb offen und ließ sich mahnen."""
        dach, fassade = _auftrag(projekt, 'Dach', 'Fassade')
        ab = _abschlag(projekt, (dach, '5000'), (fassade, fassade_))
        services.zahlung_verbuchen(
            beleg_id=ab.pk, datum=TAG, kuerzung=D(kuerzung),
            betrag=services.offener_betrag(ab) - D(kuerzung))
        _teilschluss(dach)
        ab = Beleg.objects.get(pk=ab.pk)
        assert services.offener_betrag(ab) == 0
        assert services.zahlungsstand(ab) == services.ZAHLUNGSSTAND_BEZAHLT


def test_grenze_nur_aus_offenen_auftraegen(projekt):  # noqa: F811
    """10 % Einbehalt, höchstens 5 % des Auftrags. Regression: Mit dem
    schlussgerechneten ersten Auftrag galt die doppelte Grenze."""
    projekt.einbehalt_prozent, projekt.einbehalt_grenze = D('10'), D('5')
    projekt.save()
    dach, = _auftrag(projekt, 'Dach')
    assert _abschlag(projekt, (dach, '10000')).einbehalt == D('500')
    s = services.beleg_anlegen(projekt=projekt, typ=BelegTyp.RECHNUNG,
                               rechnungsart='schluss', leistungsdatum=TAG)
    services.abschlaege_absetzen(beleg_id=s.pk)
    pruefung = services.schluss_pruefen(s)
    services.beleg_festschreiben(
        beleg_id=s.pk, betrag_bestaetigt=pruefung.zahlbetrag,
        fehlbetrag_bestaetigt=pruefung.fehlbetrag)

    anbau, = _auftrag(projekt, 'Anbau')
    assert _abschlag(projekt, (anbau, '10000')).einbehalt == D('500')


class TestMahnungshinweise:

    @pytest.mark.parametrize('betrag, genannt', [('11900', True),
                                                 ('500', False)])
    def test_zahlung_ohne_kunde(self, projekt, betrag, genannt):  # noqa: F811
        """Genannt bei gleichem Betrag, sonst stünde jede dort."""
        r = gewoehnlich(projekt)
        Zahlung.objects.create(datum=TAG, betrag=D(betrag),
                               zahlername='Bauherr GmbH')
        assert bool(hinweise(r)) is genannt

    def test_zahlung_an_stornierter_rechnung(self, projekt):  # noqa: F811
        """Bestand: Bezahlte Rechnungen ließen sich stornieren."""
        r = gewoehnlich(projekt)
        services.zahlung_verbuchen(beleg_id=r.pk, datum=TAG,
                                   betrag=D('11900'))
        neu = services.beleg_anlegen(projekt=projekt, typ=BelegTyp.RECHNUNG,
                                     leistungsdatum=TAG)
        services.position_hinzufuegen(
            beleg=neu, bezeichnung='Dach', menge=D('1'), einheit='LS',
            einzelpreis=D('10000'), steuersatz='19.00')
        Beleg.objects.filter(pk=neu.pk).update(vorgaenger=r)
        neu = services.beleg_festschreiben(beleg_id=neu.pk)
        Beleg.objects.filter(pk=r.pk).update(status=BelegStatus.STORNIERT)

        text, = hinweise(neu)
        assert r.nummer in text and '11.900,00' in text

    def test_nachlass_im_entwurf(self, projekt):  # noqa: F811
        r = gewoehnlich(projekt)
        services.rechnungskorrektur_erstellen(
            beleg_id=r.pk, betrag_netto=D('1000'), grund='Mangel',
            steuersatz='19.00')
        assert len(hinweise(r)) == 1


class TestZweimalGesendet:
    """„Zurück“ im Browser und noch einmal: gleiche Eingaben, neuer Stand."""

    def test_zahlung(self, projekt):  # noqa: F811
        r = gewoehnlich(projekt)

        def vermerken():
            services.zahlung_verbuchen(
                beleg_id=r.pk, datum=TAG, betrag=D('1500'),
                stand=services.offener_betrag(Beleg.objects.get(pk=r.pk)))

        vermerken()
        with pytest.raises(services.StandVeraltet):
            vermerken()
        assert services.offener_betrag(
            Beleg.objects.get(pk=r.pk)) == D('10400')

    def test_nachlass(self, projekt):  # noqa: F811
        r = gewoehnlich(projekt)

        def gewaehren():
            return services.rechnungskorrektur_erstellen(
                beleg_id=r.pk, betrag_netto=D('500'), grund='Mangel',
                steuersatz='19.00')

        erster = gewaehren()
        with pytest.raises(services.FalscherStatus):
            gewaehren()
        services.beleg_festschreiben(beleg_id=erster.pk)
        gewaehren()


def test_steuerfall_nur_am_auftrag(projekt):  # noqa: F811
    """Regression: Der Abschlag ging mit 19 % hinaus, ohne Hinweis."""
    dach, = _auftrag(projekt, 'Dach')
    Beleg.objects.filter(pk=dach.beleg_id).update(steuerfall='inland_13b')
    ab = services.beleg_anlegen(
        projekt=projekt, typ=BelegTyp.RECHNUNG, rechnungsart='abschlag',
        leistungsdatum=TAG, leistungsdatum_bis=TAG)
    services.position_hinzufuegen(
        beleg=ab, bezeichnung='Abschlag', menge=D('1'), einheit='LS',
        einzelpreis=D('2000'), steuersatz='19.00')
    assert services.rechnungshinweise(ab)[0].ist_warnung


def test_rechnung_von_hand_nach_der_schlussrechnung(projekt):  # noqa: F811
    dach, = _auftrag(projekt, 'Dach')
    s = services.beleg_anlegen(projekt=projekt, typ=BelegTyp.RECHNUNG,
                               rechnungsart='schluss', leistungsdatum=TAG)
    services.position_hinzufuegen(
        beleg=s, bezeichnung='Dach', menge=D('1'), einheit='LS',
        einzelpreis=D('10000'), steuersatz='19.00', auftragsposition=dach)
    s = services.beleg_festschreiben(
        beleg_id=s.pk,
        betrag_bestaetigt=services.schluss_pruefen(s).zahlbetrag)
    r = services.beleg_anlegen(projekt=projekt, typ=BelegTyp.RECHNUNG,
                               leistungsdatum=TAG)
    services.position_hinzufuegen(
        beleg=r, bezeichnung='Carport komplett', menge=D('1'), einheit='LS',
        einzelpreis=D('6000'), steuersatz='19.00')
    assert any(s.nummer in h for h in services.rechnungshinweise(r))
