"""Vollständigkeit der Schluss- und Teilschlussrechnung
(``services.vollstaendigkeit``). Sollwerte von Hand gerechnet, netto.

Zu jeder Sperre ein Test, der dem genannten Weg bis zur festgeschriebenen
Rechnung folgt, zu den üblichen Fällen einer, dass weder Sperre noch Hinweis
erscheint.
"""

import threading
from datetime import date, time
from decimal import Decimal as D

import pytest
from django.contrib.auth import get_user_model
from django.db import connection
from django.urls import reverse

from faktura import services
from faktura.models import (
    Abnahme,
    Abnahmeart,
    Beleg,
    Belegposition,
    BelegStatus,
    BelegTyp,
    Katalogposition,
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


def auftrag(projekt, *zeilen, nachtrag_zu=None, **felder):
    beleg = (services.nachtrag_anlegen(beleg_id=nachtrag_zu.pk)
             if nachtrag_zu else
             services.beleg_anlegen(projekt=projekt, typ=BelegTyp.AUFTRAG,
                                    **felder))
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


def unauffaellig(beleg):
    p = pruefung(beleg)
    return p.sperren == [] and p.hinweise == [] and p.fehlbetrag == 0


class TestUeblicheFaelle:
    """Weder Sperre noch Hinweis noch Fehlbetrag."""

    def test_reine_abschlagszahlungen(self, projekt):
        """10.000 - 3.000 - 2.000."""
        a = auftrag(projekt, leistung('10', 'Dach', '1', '10000'))
        abschlag(projekt, leistung('1', 'Abschlagszahlung', '1', '3000'))
        abschlag(projekt, leistung('1', 'Abschlagszahlung', '1', '2000'))
        schluss = rechnung(abnahme(a))
        eintragen(schluss, leistung('10', 'Dach', '1', '10000', pos(a, '10')))

        assert netto(schluss) == D('5000')
        assert unauffaellig(schluss)

    def test_teilbetraege_einer_pauschale(self, projekt):
        """18.000 - 5.000 - 4.000."""
        a = auftrag(projekt, leistung('10', 'Planung', '1', '18000'))
        for betrag in ('5000', '4000'):
            abschlag(projekt, leistung('10', 'Planung', '1', betrag,
                                       pos(a, '10')))
        schluss = rechnung(abnahme(a))

        assert netto(schluss) == D('9000')
        assert unauffaellig(schluss)

    def test_teilpreis_auf_die_ganze_flaeche(self, projekt):
        """Zweimal 40 m² zu 20 statt 50: 2.000 - 1.600."""
        a = auftrag(projekt, leistung('10', 'Putz', '40', '50',
                                      einheit='MTK'))
        for _ in range(2):
            abschlag(projekt, leistung('10', 'Putz', '40', '20',
                                       pos(a, '10'), 'MTK'))
        schluss = rechnung(abnahme(a))

        assert netto(schluss) == D('400')
        assert unauffaellig(schluss)

    @pytest.mark.parametrize('prozent', ['3', '-2.5'])
    def test_mengenabschlaege_mit_nebenkosten(self, projekt, prozent):
        """6 + 4 von 10 Std, alles bezahlt."""
        a = auftrag(projekt, leistung('10', 'Montage', '10', '33.33',
                                      einheit='HUR'),
                    zuschlag('90', 'Nebenkosten', prozent))
        for menge in ('6', '4'):
            abschlag(projekt, leistung('10', 'Montage', menge, '33.33',
                                       pos(a, '10'), 'HUR'))
        schluss = rechnung(abnahme(a))

        assert abs(netto(schluss)) <= D('0.01')
        assert unauffaellig(schluss)

    def test_nachtrag_ohne_zuschlaege(self, projekt):
        a = auftrag(projekt, leistung('10', 'Dach', '1', '10000'))
        n = auftrag(projekt, leistung('10', 'Gaube', '1', '4000'),
                    nachtrag_zu=a)
        abschlag(projekt, leistung('10', 'Dach', '1', '10000', pos(a, '10')),
                 leistung('20', 'Gaube', '1', '4000', pos(n, '10')))
        schluss = rechnung(abnahme(a))

        assert netto(schluss) == 0
        assert unauffaellig(schluss)

    def test_nachtrag_mit_denselben_nebenkosten(self, projekt):
        a = auftrag(projekt, leistung('10', 'Dach', '1', '10000'),
                    zuschlag('90', 'Nebenkosten', '3'))
        n = auftrag(projekt, leistung('10', 'Gaube', '1', '4000'),
                    zuschlag('90', 'Nebenkosten', '3'), nachtrag_zu=a)
        for p in (pos(a, '10'), pos(n, '10')):
            abschlag(projekt, leistung('10', p.bezeichnung, '1',
                                       p.einzelpreis, p))
        schluss = rechnung(abnahme(a))

        assert netto(schluss) == 0
        assert unauffaellig(schluss)

    @pytest.mark.parametrize('umlage', ['1.1', None])
    def test_teilschluss_mit_umlage_und_zuschlag(self, projekt, umlage):
        """Dach und Fassade auf einem Abschlag, Teilschluss über das Dach,
        danach die Schlussrechnung: alles bezahlt."""
        projekt.umlage_prozent = D(umlage) if umlage else None
        projekt.save()
        a = auftrag(projekt, leistung('10', 'Dach', '1', '10000'),
                    leistung('20', 'Fassade', '1', '8000'),
                    zuschlag('90', 'Nebenkosten', '3'))
        abschlag(projekt, *(leistung(p.position, p.bezeichnung, '1',
                                     p.einzelpreis, p)
                            for p in (pos(a, '10'), pos(a, '20'))))
        teil = rechnung(abnahme(a, pos(a, '10')))
        assert (netto(teil), unauffaellig(teil)) == (0, True)
        fest(teil)
        schluss = rechnung(abnahme(a))
        assert (netto(schluss), unauffaellig(schluss)) == (0, True)

    def test_optionaler_zuschlag(self, projekt):
        """Von Hand übernommen: 50 % Samstag auf die Montage."""
        samstag = zuschlag('91', 'Samstag', '50', '10') | {'optional': True}
        a = auftrag(projekt, leistung('10', 'Montage', '1', '1000'), samstag)
        schluss = rechnung(abnahme(a))
        eintragen(schluss, leistung('10', 'Montage', '1', '1000',
                                    pos(a, '10')),
                  zuschlag('91', 'Samstag', '50', '10'))

        assert netto(schluss) == D('1500')
        assert unauffaellig(schluss)


class TestAbschlaege:
    """Teil A."""

    def _mit_teilabnahme(self, projekt):
        """Dach 10.000 mit 5.000 Abschlag und Teilabnahme ohne Rechnung,
        Fassade 10.000; Entwurf der Schlussrechnung über alles."""
        a = auftrag(projekt, leistung('10', 'Dach', '1', '10000'),
                    leistung('20', 'Fassade', '1', '10000'))
        abschlag(projekt, leistung('10', 'Dach', '1', '5000', pos(a, '10')))
        teil = abnahme(a, pos(a, '10'))
        gesamt = abnahme(a)
        schluss = rechnung(gesamt)
        eintragen(schluss, *(leistung(p.position, p.bezeichnung, '1',
                                      '10000', p) for p in a.positionen.all()))
        return a, teil, gesamt, schluss

    def test_teilabnahme_loeschen_und_absetzen(self, projekt):
        """20.000 ohne Absetzung ist gesperrt; danach 15.000."""
        _, teil, _, schluss = self._mit_teilabnahme(projekt)
        assert 'Teilabnahme löschen' in sperre(schluss)

        teil.delete()
        # Die Leistung kommt mit dem Absetzen aus dem Abschlag dazu.
        schluss.positionen.filter(bezeichnung='Dach').delete()
        services.abschlaege_absetzen(beleg_id=schluss.pk)

        assert netto(schluss) == D('15000')
        fest(schluss)

    def test_teilabnahme_zuerst_abrechnen(self, projekt):
        """5.000 + 10.000."""
        a, teil, gesamt, schluss = self._mit_teilabnahme(projekt)
        sperre(schluss)

        schluss.delete()
        t = rechnung(teil)
        assert netto(t) == D('5000')
        fest(t)
        schluss = rechnung(gesamt)
        eintragen(schluss, leistung('20', 'Fassade', '1', '10000',
                                    pos(a, '20')))
        assert netto(schluss) == D('10000')
        fest(schluss)

    def test_nach_storno_der_teilschlussrechnung(self, buero, projekt):
        """Neufassung gelöscht: Aus derselben Abnahme entsteht wieder eine
        Rechnung, und die Schlussrechnung verweist darauf, nicht auf das
        Löschen der Abnahme."""
        a, teil, _, schluss = self._mit_teilabnahme(projekt)
        schluss.delete()
        _, neu = services.rechnung_korrigieren(
            beleg_id=fest(rechnung(teil)).pk)
        neu.delete()

        schluss = rechnung(Abnahme.objects.get(art=Abnahmeart.GESAMT))
        eintragen(schluss, leistung('20', 'Fassade', '1', '10000',
                                    pos(a, '20')))
        text = sperre(schluss)
        assert 'abrechnen' in text and 'löschen und „Absch' not in text
        schluss.delete()

        antwort = buero.get(reverse('admin:faktura_abnahme_detail_rechnung',
                                    args=[teil.pk]))
        assert antwort.status_code == 302
        t = Beleg.objects.get(abnahme=teil, status=BelegStatus.ENTWURF)
        assert netto(t) == D('5000')
        fest(t)

    def test_abschlag_nach_der_teilschlussrechnung(self, projekt):
        """2 Std nach der Teilschlussrechnung über 10 Std bezahlt: Die
        Schlussrechnung setzt sie ab, 10.000 + 2.000 - 2.000."""
        a = auftrag(projekt, leistung('10', 'Dach', '10', '1000',
                                      einheit='HUR'),
                    leistung('20', 'Fassade', '1', '10000'))
        fest(rechnung(abnahme(a, pos(a, '10'))))
        abschlag(projekt, leistung('10', 'Dach', '2', '1000', pos(a, '10'),
                                   'HUR'))
        schluss = rechnung(abnahme(a))
        eintragen(schluss, leistung('20', 'Fassade', '1', '10000',
                                    pos(a, '20')))

        assert netto(schluss) == D('10000')
        fest(schluss, mengen_bestaetigt=True)

    def test_letzte_teilschlussrechnung(self, projekt):
        """Dach und Fassade je 10.000, Abschlagszahlung 3.000 ohne Bezug.
        Nach dem Umstellen der letzten Teilabnahme 10.000 + 7.000."""
        a = auftrag(projekt, leistung('10', 'Dach', '1', '10000'),
                    leistung('20', 'Fassade', '1', '10000'))
        abschlag(projekt, leistung('1', 'Abschlagszahlung', '1', '3000'))
        erste = rechnung(abnahme(a, pos(a, '10')))
        assert any('3.000,00' in h for h in pruefung(erste).hinweise)
        fest(erste)
        letzte = abnahme(a, pos(a, '20'))
        entwurf = rechnung(letzte)
        assert 'Gesamtabnahme' in sperre(entwurf)

        entwurf.delete()
        letzte.art = Abnahmeart.GESAMT
        letzte.full_clean()
        letzte.save()
        letzte.positionen.clear()
        schluss = rechnung(letzte)
        eintragen(schluss, leistung('20', 'Fassade', '1', '10000',
                                    pos(a, '20')))
        assert netto(schluss) == D('7000')
        fest(schluss)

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

    def test_bestand_abschlag_ohne_projekt(self, projekt):
        """Wird an der Schlussrechnung desselben Kunden genannt."""
        a = auftrag(projekt, leistung('10', 'Dach', '1', '10000'))
        alt = abschlag(projekt, leistung('1', 'Abschlagszahlung', '1',
                                         '3000'))
        Beleg.objects.filter(pk=alt.pk).update(projekt=None,
                                               kunde=projekt.kunde)
        schluss = rechnung(abnahme(a))

        assert any(alt.nummer in h for h in pruefung(schluss).hinweise)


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


class TestLeistungen:
    """Teil C."""

    def test_pauschale_ohne_bezug_fehlt(self, projekt):
        """Dach 10.000 und Anfahrt 500 bezahlt; die Schlussrechnung setzt
        beides ab, führt aber nur das Dach auf."""
        a = auftrag(projekt, leistung('10', 'Dach', '1', '10000'))
        abschlag(projekt, leistung('10', 'Dach', '1', '10000', pos(a, '10')),
                 leistung('20', 'Anfahrt', '1', '500'))
        schluss = rechnung(abnahme(a))
        assert netto(schluss) == D('-500')
        assert pruefung(schluss).fehlbetrag == D('500')

        eintragen(schluss, leistung('40', 'Anfahrt', '1', '500'))
        assert netto(schluss) == 0
        assert pruefung(schluss).fehlbetrag == 0

    def test_minderung_ohne_bezug_fehlt(self, projekt):
        a = auftrag(projekt, leistung('10', 'Dach', '1', '10000'))
        abschlag(projekt, leistung('10', 'Dach', '1', '10000', pos(a, '10')),
                 leistung('20', 'Minderung Kratzer', '1', '-500'))
        schluss = rechnung(abnahme(a))

        assert [z.betrag for z in pruefung(schluss).vergleich.zuviel] == [
            D('500')]
        eintragen(schluss, leistung('40', 'Minderung Kratzer', '1', '-500'))
        assert pruefung(schluss).vergleich.zuviel == []

    def test_menge_ohne_bezug_kommt_von_selbst(self, projekt):
        """10 Std ohne Auftragsposition übernimmt die Schlussrechnung; sie
        gleichen die fehlende Pauschale nicht aus."""
        a = auftrag(projekt, leistung('10', 'Dach', '1', '10000'))
        abschlag(projekt, leistung('10', 'Dach', '1', '10000', pos(a, '10')),
                 leistung('20', 'Regie', '10', '60', einheit='HUR'),
                 leistung('30', 'Anfahrt', '1', '500'))

        schluss = rechnung(abnahme(a))

        assert netto(schluss) == D('-500')
        assert pruefung(schluss).fehlbetrag == D('500')

    def test_option_in_der_teilabnahme(self, projekt):
        """12.000 - 7.000: Die Option steht mit der Menge des Abschlags in
        der Rechnung."""
        a = auftrag(projekt, leistung('10', 'Dach', '1', '10000'),
                    leistung('20', 'Dämmung', '1', '2000', optional=True))
        abschlag(projekt, leistung('10', 'Dach', '1', '5000', pos(a, '10')),
                 leistung('20', 'Dämmung', '1', '2000', pos(a, '20')))

        teil = rechnung(abnahme(a, pos(a, '10'), pos(a, '20')))

        assert netto(teil) == D('5000')
        assert pruefung(teil).fehlbetrag == 0

    def test_option_aus_dem_abschlag_fehlt(self, projekt):
        a = auftrag(projekt, leistung('10', 'Dach', '1', '10000'),
                    leistung('20', 'Dämmung', '1', '2000', optional=True))
        abschlag(projekt, leistung('20', 'Dämmung', '1', '2000',
                                   pos(a, '20')))
        schluss = rechnung(abnahme(a))
        eintragen(schluss, leistung('10', 'Dach', '1', '10000', pos(a, '10')))
        assert unauffaellig(schluss)

        schluss.positionen.filter(bezeichnung='Dämmung').delete()

        assert pruefung(schluss).fehlbetrag == D('2000')

    def test_mehrmenge_in_der_teilabnahme(self, projekt):
        """120 von 100 Std bezahlt, Gerüst 5.000: 17.000 - 12.000."""
        a = auftrag(projekt, leistung('10', 'Montage', '100', '100',
                                      einheit='HUR'),
                    leistung('20', 'Gerüst', '1', '5000'))
        abschlag(projekt, leistung('10', 'Montage', '120', '100',
                                   pos(a, '10'), 'HUR'))

        teil = rechnung(abnahme(a, *a.positionen.all()))

        assert netto(teil) == D('5000')
        with pytest.raises(services.MengeUeberschritten):
            fest(teil)
        fest(teil, mengen_bestaetigt=True)

    def test_mehrmenge_mit_abweichendem_preis(self, projekt):
        """60 Std zu 80 und 60 zu 90 bei 100 beauftragten zu 80: Die
        Schlussrechnung nimmt 100, es fehlen 20 x 80."""
        a = auftrag(projekt, leistung('10', 'Montage', '100', '80',
                                      einheit='HUR'))
        for preis in ('80', '90'):
            abschlag(projekt, leistung('10', 'Montage', '60', preis,
                                       pos(a, '10'), 'HUR'))
        schluss = rechnung(abnahme(a))
        assert pruefung(schluss).fehlbetrag == D('1600')

        schluss.positionen.filter(ist_abzug=False).update(menge=D('120'))
        assert pruefung(schluss).fehlbetrag == 0

    def test_minderung_als_nachtrag_nennt_die_position(self, projekt):
        a = auftrag(projekt, leistung('10', 'Dach', '1', '10000'))
        auftrag(projekt, leistung('10', 'Entfall Rinne', '1', '-1000'),
                nachtrag_zu=a)
        abschlag(projekt, leistung('10', 'Dach', '1', '5000', pos(a, '10')))
        schluss = rechnung(abnahme(a))

        assert any('Entfall Rinne' in h and '1.000,00' in h
                   for h in pruefung(schluss).hinweise)

    def test_abschlag_von_hand_neben_der_menge(self, projekt):
        """60 m² ohne Bezug bezahlt und alle 100 m² eingetragen: 6.000 mehr
        als erwartet."""
        a = auftrag(projekt, leistung('10', 'Dach', '100', '100',
                                      einheit='MTK'))
        abschlag(projekt, leistung('10', 'Dachfläche', '60', '100',
                                   einheit='MTK'))
        schluss = rechnung(abnahme(a))
        eintragen(schluss, leistung('40', 'Dach', '100', '100', pos(a, '10'),
                                    'MTK'))

        assert [z.betrag for z in pruefung(schluss).vergleich.zuviel] == [
            D('6000')]


class TestZuschlaege:
    """Teil D."""

    def _nachtrag(self, projekt, haupt, nachtrag=()):
        """Dach 10.000 und Gaube 4.000 als Nachtrag, beide bezahlt."""
        a = auftrag(projekt, leistung('10', 'Dach', '1', '10000'), *haupt)
        n = auftrag(projekt, leistung('10', 'Gaube', '1', '4000'), *nachtrag,
                    nachtrag_zu=a)
        for p in (pos(a, '10'), pos(n, '10')):
            abschlag(projekt, leistung('10', p.bezeichnung, '1',
                                       p.einzelpreis, p))
        return rechnung(abnahme(a))

    @pytest.mark.parametrize('haupt, nachtrag, zeilen', [
        # -500 nur auf das Dach
        (('Nachlass', '-5'), None, [('Nachlass', '10', '-500')]),
        (('Nebenkosten', '3'), None, [('Nebenkosten', '10', '300')]),
        (None, ('Nebenkosten', '3'), [('Nebenkosten', '20', '120')]),
        # 300 und 200, zwei Zeilen
        (('Nebenkosten', '3'), ('Nebenkosten', '5'),
         [('Nebenkosten', '10', '300'), ('Nebenkosten', '20', '200')]),
        # Derselbe Zuschlag bleibt eine Zeile auf alles.
        (('Nebenkosten', '3'), ('Nebenkosten', '3'),
         [('Nebenkosten', '', '420')]),
    ])
    def test_zuschlag_je_auftrag(self, projekt, haupt, nachtrag, zeilen):
        """Abschläge bezahlt: Die Schlussrechnung ergibt 0."""
        schluss = self._nachtrag(
            projekt, *([zuschlag('90', *z)] if z else []
                       for z in (haupt, nachtrag)))

        assert sorted((z.bezeichnung, z.zuschlag_auf, z.einzelpreis)
                      for z in schluss.positionen.filter(
                          zeilenart=Zeilenart.ZUSCHLAG)) == [
            (name, auf, D(betrag)) for name, auf, betrag in zeilen]
        assert netto(schluss) == 0
        assert unauffaellig(schluss)

    @pytest.mark.parametrize('name, satz, feld, betrag', [
        # -5 % auf 14.000 statt auf 10.000, 3 % ebenso
        ('Nachlass', '-5', 'fehlend', '200'),
        ('Nebenkosten', '3', 'zuviel', '120'),
    ])
    def test_von_hand_auf_alles_gestellt(self, projekt, name, satz, feld,
                                         betrag):
        schluss = self._nachtrag(projekt, [zuschlag('90', name, satz)])
        z = schluss.positionen.get(zeilenart=Zeilenart.ZUSCHLAG)
        z.zuschlag_auf = ''
        z.save()
        services.zuschlaege_nachrechnen(schluss)

        posten = getattr(pruefung(schluss).vergleich, feld)
        assert [p.betrag for p in posten] == [D(betrag)]

    def test_umbenannter_zuschlag(self, projekt):
        """Zuschlag des Auftrags nach dem Abschlag umbenannt: 300 doppelt."""
        a = auftrag(projekt, leistung('10', 'Planung', '1', '10000'),
                    zuschlag('90', 'Nebenkosten', '3'))
        abschlag(projekt, leistung('10', 'Planung', '1', '10000',
                                   pos(a, '10')))
        services.beleg_wiedereroeffnen(beleg_id=a.pk)
        z = Belegposition.objects.get(beleg=a, position='90')
        z.bezeichnung = 'Nebenkosten 3 %'
        z.save()
        fest(a)
        schluss = rechnung(abnahme(a))

        assert [v.betrag for v in pruefung(schluss).vergleich.zuviel] == [
            D('300')]
        schluss.positionen.filter(bezeichnung='Nebenkosten').delete()
        assert netto(schluss) == 0
        assert pruefung(schluss).vergleich.zuviel == []

    def test_umbenannte_umlage(self, projekt):
        """2 % zweimal abgezogen: 200 zu wenig."""
        projekt.umlage_prozent, projekt.umlage_bezeichnung = D('2'), 'Umlage'
        projekt.save()
        a = auftrag(projekt, leistung('10', 'Bau', '1', '10000'))
        abschlag(projekt, leistung('10', 'Bau', '1', '10000', pos(a, '10')))
        projekt.umlage_bezeichnung = 'Bauwesenversicherung'
        projekt.save()
        schluss = rechnung(abnahme(a))
        assert pruefung(schluss).fehlbetrag == D('200')

        schluss.positionen.filter(bezeichnung='Umlage').delete()
        assert netto(schluss) == 0
        assert unauffaellig(schluss)

    def test_zuschlag_auf_titel_trifft_keine_fremde_leistung(self, projekt):
        """10 % auf Titel 2: 2.10 ja, die von Hand ergänzte 2.20 nein."""
        a = auftrag(projekt, leistung('2.10', 'Bohrung', '1', '10000'),
                    zuschlag('2.90', 'Erschwernis', '10', '2'))
        schluss = rechnung(abnahme(a))
        eintragen(schluss, leistung('2.10', 'Bohrung', '1', '10000',
                                    pos(a, '2.10')),
                  leistung('2.20', 'Zusatz', '1', '1000'))

        z = schluss.positionen.get(zeilenart=Zeilenart.ZUSCHLAG)
        assert (z.zuschlag_auf, z.einzelpreis) == ('2.10', D('1000'))
        assert [p.betrag for p in pruefung(schluss).vergleich.zuviel] == [
            D('1000')]

    def test_bezug_waechst_mit(self, projekt):
        """Später übernommene Leistungen des Auftrags kommen zum Bezug
        dazu."""
        a = auftrag(projekt, leistung('10', 'Dach', '1', '10000'),
                    leistung('20', 'Rinne', '1', '1000'),
                    zuschlag('90', 'Nebenkosten', '3'))
        n = auftrag(projekt, leistung('10', 'Gaube', '1', '4000'),
                    nachtrag_zu=a)
        entwurf = abschlagsentwurf(projekt, leistung(
            '10', 'Dach', '1', '10000', pos(a, '10')))
        eintragen(entwurf, leistung('30', 'Gaube', '1', '4000',
                                    pos(n, '10')))
        eintragen(entwurf, leistung('20', 'Rinne', '1', '1000',
                                    pos(a, '20')))

        z = entwurf.positionen.get(zeilenart=Zeilenart.ZUSCHLAG)
        assert (z.zuschlag_auf, z.einzelpreis) == ('10, 20', D('330'))

    def test_von_hand_eingegrenzt_bleibt(self, projekt):
        """Nur ein Auftrag: „Zuschlag auf“ 10 bleibt beim Übernehmen, die
        Maske nennt die 20."""
        a = auftrag(projekt, leistung('10', 'Dach', '1', '10000'),
                    leistung('20', 'Rinne', '1', '1000'),
                    zuschlag('90', 'Nebenkosten', '3'))
        entwurf = abschlagsentwurf(projekt, leistung(
            '10', 'Dach', '1', '10000', pos(a, '10')))
        entwurf.positionen.filter(zeilenart=Zeilenart.ZUSCHLAG).update(
            zuschlag_auf='10')
        eintragen(entwurf, leistung('20', 'Rinne', '1', '1000',
                                    pos(a, '20')))

        z = entwurf.positionen.get(zeilenart=Zeilenart.ZUSCHLAG)
        assert z.zuschlag_auf == '10'
        assert services.zuschlaege_mit_luecken(entwurf) == [(z, ['20'])]

    def test_von_hand_eingegrenzt_neben_nachtrag(self, projekt):
        """Die 20 stand schon da, als auf 10 eingegrenzt wurde: Die später
        übernommene 30 kommt auch nicht dazu."""
        a = auftrag(projekt, leistung('10', 'Dach', '1', '10000'),
                    leistung('20', 'Rinne', '1', '1000'),
                    leistung('30', 'Fallrohr', '1', '500'),
                    zuschlag('90', 'Nebenkosten', '3'))
        n = auftrag(projekt, leistung('10', 'Gaube', '1', '4000'),
                    nachtrag_zu=a)
        entwurf = abschlagsentwurf(
            projekt, leistung('10', 'Dach', '1', '10000', pos(a, '10')),
            leistung('20', 'Rinne', '1', '1000', pos(a, '20')),
            leistung('40', 'Gaube', '1', '4000', pos(n, '10')))
        z = entwurf.positionen.get(zeilenart=Zeilenart.ZUSCHLAG)
        assert z.zuschlag_auf == '10, 20'
        assert services.zuschlaege_mit_luecken(entwurf) == []
        entwurf.positionen.filter(pk=z.pk).update(zuschlag_auf='10')
        eintragen(entwurf, leistung('30', 'Fallrohr', '1', '500',
                                    pos(a, '30')))

        z.refresh_from_db()
        assert (z.zuschlag_auf, z.einzelpreis) == ('10', D('300'))
        assert services.zuschlaege_mit_luecken(entwurf) == [(z, ['20', '30'])]

    @pytest.mark.parametrize('satz, betrag', [('-5', '-500'), ('3', '300')])
    @pytest.mark.parametrize('zusammen', [True, False])
    def test_leistung_ohne_auftrag(self, projekt, satz, betrag, zusammen):
        """Zukauf 2.600 neben Dach 10.000, im selben Schritt oder danach:
        Der Zuschlag des Auftrags rechnet nur auf das Dach."""
        a = auftrag(projekt, leistung('10', 'Dach', '1', '10000'),
                    zuschlag('90', 'Zuschlag', satz))
        zeilen = [leistung('10', 'Dach', '1', '10000', pos(a, '10')),
                  leistung('20', 'Zukauf', '1', '2600')]
        entwurf = abschlagsentwurf(projekt, *zeilen[:1 + zusammen])
        if not zusammen:
            eintragen(entwurf, zeilen[1])

        z = entwurf.positionen.get(zeilenart=Zeilenart.ZUSCHLAG)
        assert (z.zuschlag_auf, z.einzelpreis) == ('10', D(betrag))
        assert netto(entwurf) == D('12600') + D(betrag)
        zahlen(fest(entwurf))
        schluss = rechnung(abnahme(a))
        eintragen(schluss, zeilen[1])
        assert netto(schluss) == 0
        assert [p.text for p in pruefung(schluss).vergleich.zuviel] == [
            'Zukauf, ohne Auftragsposition']

    def test_obergrenze_kappt_die_grundlage(self, projekt):
        """Minderung ohne Auftragsposition: 3 % auf 9.000, nicht auf
        10.000."""
        a = auftrag(projekt, leistung('10', 'Planung', '100', '100',
                                      einheit='HUR'),
                    zuschlag('90', 'Nebenkosten', '3'))
        entwurf = abschlagsentwurf(
            projekt, leistung('10', 'Planung', '100', '100', pos(a, '10'),
                              'HUR'),
            leistung('20', 'Obergrenze 9.000', '1', '-1000'))

        z = entwurf.positionen.get(zeilenart=Zeilenart.ZUSCHLAG)
        assert (z.zuschlag_auf, z.einzelpreis) == ('', D('270'))

    def test_nachlass_als_umlage_neben_leistung_ohne_auftrag(self, projekt):
        """Der Nachlass des Auftrags enthält die Umlage. Auf dessen Leistung
        eingegrenzt kommt keine zweite dazu."""
        projekt.umlage_prozent, projekt.umlage_bezeichnung = D('2'), 'Umlage'
        projekt.save()
        a = auftrag(projekt, leistung('10', 'Dach', '1', '10000'),
                    zuschlag('90', 'Nachlass und Umlage', '-5'))
        entwurf = abschlagsentwurf(
            projekt, leistung('10', 'Dach', '1', '10000', pos(a, '10')),
            leistung('20', 'Zukauf', '1', '2600'))

        assert [z.einzelpreis for z in entwurf.positionen.filter(
            zeilenart=Zeilenart.ZUSCHLAG)] == [D('-500')]

    def test_regie_in_den_entwurf_mit_nachlass(self, projekt):
        """Dachstuhl 10.000 mit -5 %, danach 40 Std Regie zu 65: 12.100."""
        a = auftrag(projekt, leistung('10', 'Dachstuhl', '1', '10000'),
                    zuschlag('90', 'Nachlass', '-5'))
        entwurf = services.beleg_anlegen(
            projekt=projekt, typ=BelegTyp.RECHNUNG, leistungsdatum=TAG)
        eintragen(entwurf, leistung('10', 'Dachstuhl', '1', '10000',
                                    pos(a, '10')))
        bericht = services.beleg_anlegen(projekt=projekt,
                                         typ=BelegTyp.REGIEBERICHT)
        services.position_hinzufuegen(
            beleg=bericht, bezeichnung='Balken', menge=D('40'),
            einheit='HUR', leistung_von=TAG)
        fest(bericht, belegdatum=TAG)
        satz = Katalogposition.objects.create(
            bezeichnung='Regiestunde', einheit='HUR', fester_preis=D('65'))

        services.regie_uebernehmen(
            beleg_id=entwurf.pk, stundensatz=satz,
            position_ids=[p.pk for p in
                          services.offene_regiepositionen(projekt)])

        assert netto(entwurf) == D('12100')

    def test_hinweis_in_der_maske(self, buero, projekt):
        a = auftrag(projekt, leistung('10', 'Dach', '1', '10000'),
                    leistung('20', 'Rinne', '1', '1000'),
                    zuschlag('90', 'Nebenkosten', '3'))
        entwurf = abschlagsentwurf(
            projekt, leistung('10', 'Dach', '1', '10000', pos(a, '10')),
            leistung('20', 'Rinne', '1', '1000', pos(a, '20')))
        maske = reverse('admin:faktura_abschlagsrechnung_change',
                        args=[entwurf.pk])
        hinweis = 'rechnet nicht auf Position 20'
        antwort = buero.get(maske)
        assert antwort.status_code == 200
        assert hinweis not in antwort.content.decode()
        entwurf.positionen.filter(zeilenart=Zeilenart.ZUSCHLAG).update(
            zuschlag_auf='10')
        assert hinweis in buero.get(maske).content.decode()

    def test_gleichnamig_mit_anderem_satz(self, projekt):
        """Nachtrag zuerst übernommen: 5 % auf 4.000, danach -2,5 % auf
        10.000 aus dem Hauptauftrag."""
        a = auftrag(projekt, leistung('10', 'Dach', '1', '10000'),
                    zuschlag('90', 'Nebenkosten', '-2.5'))
        n = auftrag(projekt, leistung('10', 'Gaube', '1', '4000'),
                    zuschlag('90', 'Nebenkosten', '5'), nachtrag_zu=a)
        entwurf = abschlagsentwurf(projekt, leistung(
            '20', 'Gaube', '1', '4000', pos(n, '10')))
        eintragen(entwurf, leistung('10', 'Dach', '1', '10000',
                                    pos(a, '10')))

        assert sorted((z.zuschlag_auf, z.einzelpreis)
                      for z in entwurf.positionen.filter(
                          zeilenart=Zeilenart.ZUSCHLAG)) == [
            ('10', D('-250')), ('20', D('200'))]

    def test_zuschlag_schon_berechneter_leistung(self, projekt):
        """Die Gaube (Nachtrag, 10 % auf Position 10) ist bezahlt berechnet
        und hatte vorher einen Abschlag. Ihr Zuschlag trifft in der
        Schlussrechnung nicht Position 10 des Hauptauftrags."""
        a = auftrag(projekt, leistung('10', 'Dach', '1', '10000'))
        n = auftrag(projekt, leistung('10', 'Gaube', '10', '100',
                                      einheit='MTK'),
                    zuschlag('90', 'Erschwernis', '10', '10'), nachtrag_zu=a)
        rechnung_ = services.beleg_umwandeln(beleg_id=n.pk,
                                             neuer_typ=BelegTyp.RECHNUNG)
        rechnung_.leistungsdatum = rechnung_.steuerliches_leistungsdatum = TAG
        rechnung_.save()
        fest(rechnung_)
        abschlag(projekt, leistung('10', 'Gaube', '1', '500', pos(n, '10')))
        abschlag(projekt, leistung('10', 'Dach', '1', '5000', pos(a, '10')))
        schluss = rechnung(abnahme(a))

        assert not schluss.positionen.filter(
            zeilenart=Zeilenart.ZUSCHLAG).exists()
        # 10.000 - 5.000 - 550, die doppelt berechnet waren
        assert netto(schluss) == D('4450')

    def test_zuschlag_von_hand_folgt_seiner_leistung(self, projekt):
        """Im Abschlag über den Nachtrag von Hand 10 % auf Position 10. Hier
        hat die Gaube die 20: 10.000 + 4.000 + 400."""
        a = auftrag(projekt, leistung('10', 'Dach', '1', '10000'))
        n = auftrag(projekt, leistung('10', 'Gaube', '1', '4000'),
                    nachtrag_zu=a)
        abschlag(projekt, leistung('10', 'Dach', '1', '10000', pos(a, '10')))
        abschlag(projekt, leistung('10', 'Gaube', '1', '4000', pos(n, '10')),
                 zuschlag('90', 'Erschwernis', '10', '10'))
        schluss = rechnung(abnahme(a))

        z = schluss.positionen.get(zeilenart=Zeilenart.ZUSCHLAG)
        assert (z.zuschlag_auf, z.einzelpreis) == ('20', D('400'))
        assert netto(schluss) == 0

    @pytest.mark.parametrize('angehakt', [True, False])
    def test_zuschlag_in_der_teilabnahme(self, projekt, angehakt):
        """Gaube 1.000 mit 10 % Erschwernis neben Dach 10.000: 11.100, ob
        der Zuschlag angehakt ist oder nicht."""
        a = auftrag(projekt, leistung('10', 'Dach', '1', '10000'))
        n = auftrag(projekt, leistung('10', 'Gaube', '1', '1000'),
                    zuschlag('90', 'Erschwernis', '10', '10'), nachtrag_zu=a)
        positionen = [pos(a, '10'), pos(n, '10')] + (
            [pos(n, '90')] if angehakt else [])

        teil = rechnung(abnahme(a, *positionen))

        assert netto(teil) == D('11100')
        assert unauffaellig(teil)


class TestGewoehnlicheRechnung:
    """Teil E."""

    def test_entwurf_aus_dem_auftrag_vor_dem_abschlag(self, projekt):
        """10.000 neben 5.000 Abschlag ist gesperrt; über die Schlussrechnung
        5.000."""
        a = auftrag(projekt, leistung('10', 'Dach', '1', '10000'))
        entwurf = services.beleg_umwandeln(beleg_id=a.pk,
                                           neuer_typ=BelegTyp.RECHNUNG)
        entwurf.leistungsdatum = entwurf.steuerliches_leistungsdatum = TAG
        entwurf.save()
        abschlag(projekt, leistung('10', 'Dach', '1', '5000', pos(a, '10')))
        assert 'Schlussrechnung' in sperre(entwurf)

        entwurf.delete()
        schluss = rechnung(abnahme(a))
        assert netto(schluss) == D('5000')
        fest(schluss)

    def test_aus_dem_angebot(self, projekt):
        angebot = services.beleg_anlegen(projekt=projekt,
                                         typ=BelegTyp.ANGEBOT)
        services.position_hinzufuegen(beleg=angebot, **leistung(
            '10', 'Dach', '1', '10000'))
        fest(angebot)
        a = fest(services.beleg_umwandeln(beleg_id=angebot.pk,
                                          neuer_typ=BelegTyp.AUFTRAG))
        abschlag(projekt, leistung('10', 'Dach', '1', '5000', pos(a, '10')))

        with pytest.raises(services.FalscherStatus):
            services.beleg_umwandeln(beleg_id=angebot.pk,
                                     neuer_typ=BelegTyp.RECHNUNG)

    def test_von_hand_bleibt_frei(self, projekt):
        a = auftrag(projekt, leistung('10', 'Dach', '1', '10000'))
        abschlag(projekt, leistung('10', 'Dach', '1', '5000', pos(a, '10')))
        beleg = services.beleg_anlegen(projekt=projekt, typ=BelegTyp.RECHNUNG,
                                       leistungsdatum=TAG)
        eintragen(beleg, leistung('10', 'Reparatur', '1', '200'))

        assert fest(beleg).nummer


@pytest.mark.django_db(transaction=True)
def test_zahlung_waehrend_des_festschreibens(projekt, monkeypatch):
    """Teil F: Die Zahlung wartet auf das Festschreiben und passt danach nicht
    mehr zum angezeigten Stand; 5.950 gehen nicht doppelt ein."""
    a = auftrag(projekt, leistung('10', 'Dach', '1', '10000'))
    beleg = fest(abschlagsentwurf(projekt, leistung(
        '10', 'Dach', '1', '5000', pos(a, '10'))))
    schluss = rechnung(abnahme(a))
    laeuft, versucht = threading.Event(), threading.Event()
    fehler = []

    def langsam(_beleg):
        laeuft.set()
        versucht.wait(2)
    monkeypatch.setattr('faktura.services.festschreiben._dokument_ablegen',
                        langsam)

    def festschreiben():
        try:
            fest(schluss)
        finally:
            connection.close()

    def zahlung():
        laeuft.wait(10)
        try:
            services.zahlung_verbuchen(beleg_id=beleg.pk, datum=TAG,
                                       betrag=D('5950'), stand=D('5950'))
        except services.FakturaError as f:
            fehler.append(f)
        finally:
            versucht.set()
            connection.close()

    faeden = [threading.Thread(target=t) for t in (festschreiben, zahlung)]
    for t in faeden:
        t.start()
    for t in faeden:
        t.join(20)

    assert [type(f) for f in fehler] == [services.StandVeraltet]
    assert Beleg.objects.get(pk=schluss.pk).nummer
    assert services.offener_betrag(
        Beleg.objects.get(pk=schluss.pk)) == D('11900.00')


def test_negativer_abschlag(projekt):
    """50 Std bezahlt, danach -1.000 als Abschlag gestellt: Die Gegenprobe
    sperrt nicht. 5.000 - 5.000, die -1.000 sind weder bezahlt noch
    abgesetzt."""
    a = auftrag(projekt, leistung('10', 'Montage', '50', '100',
                                  einheit='HUR'))
    abschlag(projekt, leistung('10', 'Montage', '50', '100', pos(a, '10'),
                               'HUR'))
    abschlag(projekt, leistung('1', 'Korrektur', '1', '-1000'))
    schluss = rechnung(abnahme(a))

    assert netto(schluss) == 0
    fest(schluss)


class TestUmlageZweiSteuersaetze:

    @pytest.fixture
    def beleg(self, projekt):
        projekt.umlage_prozent, projekt.umlage_bezeichnung = D('2'), 'Umlage'
        projekt.save()
        a = auftrag(projekt, leistung('10', 'Bau', '1', '10000'),
                    leistung('20', 'Pflanzen', '1', '10000', satz='7.00'))
        return abschlagsentwurf(
            projekt, leistung('10', 'Bau', '1', '10000', pos(a, '10')),
            leistung('20', 'Pflanzen', '1', '10000', pos(a, '20'),
                     satz='7.00'))

    def test_keine_zeile_aber_ein_hinweis(self, beleg):
        assert not beleg.positionen.filter(
            zeilenart=Zeilenart.ZUSCHLAG).exists()
        assert services.fehlende_umlage(beleg)

    def test_je_satz_eine_zeile(self, projekt, beleg):
        """9.800 zu 19 % und 9.800 zu 7 %: 1.862 + 686. Die Schlussrechnung
        übernimmt beide Zeilen, Rest 0."""
        for nummer, auf, satz in (('91', '10', '19.00'), ('92', '20', '7.00')):
            services.position_hinzufuegen(beleg=beleg, **(
                zuschlag(nummer, 'Umlage', '-2', auf) | {'steuersatz': satz}))
        services.zuschlaege_nachrechnen(beleg)
        summen = services.belegsummen(Beleg.objects.get(pk=beleg.pk))
        assert (summen.netto, summen.steuer) == (D('19600'), D('2548'))

        zahlen(fest(beleg))
        schluss = rechnung(abnahme(Beleg.objects.get(typ=BelegTyp.AUFTRAG)))
        assert services.belegsummen(schluss).brutto == 0
        assert unauffaellig(schluss)


class TestErfassteMenge:
    """Die Teilschlussrechnung nimmt die beauftragte Menge (R-172)."""

    def _teil(self, projekt, stunden):
        from erfassung.services import zeile_erfassen

        a = auftrag(projekt, leistung('10', 'Montage', '10', '100',
                                      einheit='HUR'),
                    leistung('20', 'Planung', '1', '5000'))
        if stunden:
            zeile_erfassen(
                projekt=projekt, auftragsposition=pos(a, '10'),
                benutzer=get_user_model().objects.create_user(
                    username='monteur'),
                datum=date(2026, 10, 5), von=time(8), bis=time(8 + stunden),
                beschreibung='Montage')
        return rechnung(abnahme(a, *a.positionen.all()))

    @pytest.mark.parametrize('stunden, erwartet', [
        (6, True), (10, False),
        # Ohne erfasste Leistung wird nicht erfasst.
        (0, False)])
    def test_hinweis(self, projekt, stunden, erwartet):
        hinweise = pruefung(self._teil(projekt, stunden)).hinweise

        abweichung = [h for h in hinweise if 'Montage' in h]
        assert bool(abweichung) == erwartet
        if erwartet:
            assert '10 Std' in abweichung[0] and '6 Std' in abweichung[0]


class TestErfasstesOhneAuftragsposition:
    """Stunden auf Katalogpositionen zu 100, über die Übernahme."""

    @pytest.fixture
    def uebernehmen(self, projekt):
        from erfassung.models import Erfassungszeile
        from erfassung.services import in_rechnung_uebernehmen, zeile_erfassen
        person = get_user_model().objects.create_user(username='monteur')

        def _uebernehmen(art, tage, text='Montage', bezug=None, minuten=600):
            satz, _ = Katalogposition.objects.get_or_create(
                bezeichnung=text, defaults={
                    'einheit': 'HUR', 'fester_preis': D('100'),
                    'kontierbar': True})
            zeilen = [zeile_erfassen(
                projekt=projekt, benutzer=person, auftragsposition=bezug,
                leistung=None if bezug else satz, beschreibung=text,
                datum=date(2026, 10, tag), von=time(8),
                bis=time(8 + minuten // 60, minuten % 60)).pk
                for tag in tage]
            beleg, _ = in_rechnung_uebernehmen(
                zeilen=Erfassungszeile.objects.filter(pk__in=zeilen),
                rechnungsart=art)
            beleg.leistungsdatum = beleg.leistungsdatum_bis = TAG
            beleg.save()
            return beleg
        return _uebernehmen

    def test_geloeschte_zeile_fehlt(self, uebernehmen):
        """Abschlag 1.000 bezahlt, Schlussrechnung mit 50 Std Meister. Ohne
        die Zeile „Montage“ 4.000 statt 5.000."""
        zahlen(fest(uebernehmen(Rechnungsart.ABSCHLAG, [1])))
        schluss = uebernehmen(Rechnungsart.SCHLUSS, range(2, 7), 'Meister')
        assert netto(schluss) == D('5000')
        assert unauffaellig(schluss)

        schluss.positionen.get(bezeichnung='Montage', ist_abzug=False).delete()
        assert pruefung(schluss).fehlbetrag == D('1000')

        services.position_hinzufuegen(beleg=schluss, **leistung(
            '90', 'Montage', '10', '100', einheit='HUR'))
        assert netto(schluss) == D('5000')
        assert pruefung(schluss).fehlbetrag == 0

    @pytest.mark.parametrize('mit_auftrag', [False, True])
    def test_im_abschlag_gesenkt(self, projekt, uebernehmen, mit_auftrag,
                                 buero):
        """100 Std erfasst, Abschlag auf 80 gesenkt, danach 10 Std: 1.000
        statt 3.000. Der Hinweis nennt 2.000."""
        bezug = pos(auftrag(projekt, leistung(
            '10', 'Montage', '50', '100', einheit='HUR')), '10') \
            if mit_auftrag else None
        entwurf = uebernehmen(Rechnungsart.ABSCHLAG, range(1, 11),
                              bezug=bezug)
        entwurf.positionen.update(menge=D('80'))
        zahlen(fest(entwurf, mengen_bestaetigt=True))
        schluss = uebernehmen(Rechnungsart.SCHLUSS, [12], bezug=bezug)
        assert netto(schluss) == D('1000')

        hinweis = pruefung(schluss).hinweise[0]
        assert '2.000,00' in hinweis and hinweis.ist_warnung
        seite = buero.get(reverse(
            'admin:faktura_schlussrechnung_detail_versenden',
            args=[schluss.pk])).content.decode()
        assert '2.000,00' in seite

        zeile = schluss.positionen.filter(bezeichnung='Montage',
                                          ist_abzug=False).last()
        zeile.menge += 20
        zeile.save()
        assert netto(schluss) == D('3000')
        assert not any('zu wenig' in h for h in pruefung(schluss).hinweise)

    def test_je_abschlag_aufgerundet(self, uebernehmen):
        """Dreimal 70 Minuten, je Rechnung 1,25 Std."""
        for tag in (1, 2):
            zahlen(fest(uebernehmen(Rechnungsart.ABSCHLAG, [tag],
                                    minuten=70)))
        schluss = uebernehmen(Rechnungsart.SCHLUSS, [3], minuten=70)

        assert netto(schluss) == D('125')
        assert unauffaellig(schluss)


class TestUmlageJeSatzImAbschlag:
    """Umlage 2 %. Der Abschlag hat zwei Steuersätze und je Satz eine
    Umlagezeile; die Schlussrechnung nur einen Satz und eine Zeile auf alles.

    Regression: Beide Zeilen standen in der Schlussrechnung, die Umlage ging
    zweimal ab."""

    @pytest.fixture
    def projekt(self, projekt):
        projekt.umlage_prozent, projekt.umlage_bezeichnung = D('2'), 'Umlage'
        projekt.save()
        return projekt

    def _abschlag(self, projekt, *zeilen):
        entwurf = abschlagsentwurf(projekt, *zeilen)
        for i, z in enumerate(zeilen):
            services.position_hinzufuegen(beleg=entwurf, **(zuschlag(
                str(90 + i), 'Umlage', '-2', z['position'])
                | {'steuersatz': z['steuersatz']}))
        services.zuschlaege_nachrechnen(entwurf)
        zahlen(fest(entwurf))

    def test_neben_einer_anzahlung(self, projekt):
        """Pflanzen 10.000 zu 7 %, im Abschlag 3.000 und 1.000 Anzahlung zu
        19 %: 9.800 - 2.940 - 980."""
        a = auftrag(projekt, leistung('10', 'Pflanzen', '1', '10000',
                                      satz='7.00'))
        self._abschlag(projekt, leistung('10', 'Pflanzen', '1', '3000',
                                         pos(a, '10'), satz='7.00'),
                       leistung('20', 'Anzahlung', '1', '1000'))
        schluss = rechnung(abnahme(a))

        umlage = schluss.positionen.get(zeilenart=Zeilenart.ZUSCHLAG)
        assert (umlage.zuschlag_auf, umlage.einzelpreis) == ('', D('-200'))
        assert netto(schluss) == D('5880')

    def test_andere_leistung_schon_abgerechnet(self, projekt):
        """Der zweite Satz ist mit der Teilschlussrechnung abgerechnet."""
        a = auftrag(projekt, leistung('10', 'Pflanzen', '1', '10000',
                                      satz='7.00'),
                    leistung('20', 'Mauer', '1', '5000'))
        self._abschlag(projekt, leistung('10', 'Pflanzen', '1', '3000',
                                         pos(a, '10'), satz='7.00'),
                       leistung('20', 'Mauer', '1', '2000', pos(a, '20')))
        assert netto(fest(rechnung(abnahme(a, pos(a, '20'))))) == D('2940')
        schluss = rechnung(abnahme(a))

        assert netto(schluss) == D('6860')
        assert unauffaellig(schluss)


class TestFehlendeLeistung:

    @pytest.mark.parametrize('satz, betrag', [('3', '10300'), ('-5', '9500')])
    def test_mit_zuschlaegen(self, projekt, satz, betrag):
        """Fassade 10.000 fehlt samt ihrem Zuschlag."""
        a = auftrag(projekt, leistung('10', 'Dach', '1', '5000'),
                    leistung('20', 'Fassade', '1', '10000'),
                    zuschlag('90', 'Zuschlag', satz))
        abschlag(projekt, leistung('10', 'Dach', '1', '5000', pos(a, '10')))

        assert pruefung(rechnung(abnahme(a))).fehlbetrag == D(betrag)

    def test_steht_in_anderem_entwurf(self, projekt):
        a = auftrag(projekt, leistung('10', 'Dach', '1', '5000'),
                    leistung('20', 'Fassade', '1', '10000'))
        abschlag(projekt, leistung('10', 'Dach', '1', '5000', pos(a, '10')))
        entwurf = services.beleg_anlegen(
            projekt=projekt, typ=BelegTyp.RECHNUNG, leistungsdatum=TAG)
        eintragen(entwurf, leistung('20', 'Fassade', '1', '10000',
                                    pos(a, '20')))

        posten, = pruefung(rechnung(abnahme(a))).vergleich.fehlend
        assert str(entwurf) in posten.text

    def test_position_eines_anderen_auftrags(self, projekt):
        a = auftrag(projekt, leistung('10', 'Dach', '1', '5000'))
        b = auftrag(projekt, leistung('10', 'Zaun', '1', '2000'))
        schluss = rechnung(abnahme(a))
        eintragen(schluss, leistung('10', 'Dach', '1', '5000', pos(a, '10')),
                  leistung('20', 'Zaun', '1', '2000', pos(b, '10')))

        posten, = pruefung(schluss).vergleich.zuviel
        assert b.nummer in posten.text and 'ohne' not in posten.text


def test_guthaben_des_kunden(projekt):
    """80 m² bezahlt, Aufmaß 70: 1.000 netto, 1.190 brutto zurück."""
    a = auftrag(projekt, leistung('10', 'Putz', '100', '100', einheit='MTK'))
    abschlag(projekt, leistung('10', 'Putz', '80', '100', pos(a, '10'),
                               'MTK'))
    schluss = rechnung(abnahme(a))
    schluss.positionen.filter(ist_abzug=False).update(menge=D('70'))

    hinweis = pruefung(schluss).hinweise[0]

    assert '1.190,00' in hinweis and hinweis.ist_warnung
    fest(schluss)


@pytest.mark.parametrize('ziele, uebrige, auf', [
    (['10', '20'], ['30'], '10, 20'),
    (['01.10', '01.20'], ['02.10'], '01'),
    (['01.10', '01.20', '02.10'], ['01.30'], '01.10, 01.20, 02'),
    (['1.1.1', '1.1.2'], ['1.2'], '1.1'),
])
def test_bezug_so_kurz_wie_moeglich(ziele, uebrige, auf):
    from faktura.services.zuschlaege import bezug_auf, gehoert_zu

    assert bezug_auf(ziele, uebrige) == auf
    assert all(gehoert_zu(n, auf) for n in ziele)
    assert not any(gehoert_zu(n, auf) for n in uebrige)


def test_uebernommene_zeiten_ohne_hinweis(projekt):
    """Über die Erfassung: Abschlag 6 Std, Schlussrechnung mit den übrigen
    4."""
    from erfassung.models import Erfassungszeile
    from erfassung.services import in_rechnung_uebernehmen, zeile_erfassen

    a = auftrag(projekt, leistung('10', 'Montage', '10', '100',
                                  einheit='HUR'))
    person = get_user_model().objects.create_user(username='monteur')

    def uebernehmen(tag, bis, art):
        zeile = zeile_erfassen(
            projekt=projekt, auftragsposition=pos(a, '10'), benutzer=person,
            datum=date(2026, 10, tag), von=time(8), bis=time(bis),
            beschreibung='Montage')
        beleg, _ = in_rechnung_uebernehmen(
            zeilen=Erfassungszeile.objects.filter(pk=zeile.pk),
            rechnungsart=art)
        beleg.leistungsdatum = beleg.leistungsdatum_bis = TAG
        beleg.save()
        return beleg

    zahlen(fest(uebernehmen(5, 14, Rechnungsart.ABSCHLAG)))
    schluss = uebernehmen(6, 12, Rechnungsart.SCHLUSS)

    assert netto(schluss) == D('400')
    assert unauffaellig(schluss)
