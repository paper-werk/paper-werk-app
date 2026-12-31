"""Leistung, die über zwei Wege abgerechnet würde: gewöhnliche Rechnung neben
Abschlägen, Rechnung oder Abschlag nach der Schlussrechnung. Zu jeder Sperre
ein Test, der dem genannten Weg folgt.

Positionen der Schlussrechnung ohne ``auftragsposition``, weil die Maske das
Feld nicht hat.
"""

from decimal import Decimal as D

import pytest
from django.core.exceptions import ValidationError
from django.urls import reverse

from faktura import services
from faktura.models import (
    Abnahme,
    Beleg,
    BelegStatus,
    BelegTyp,
    Kontakt,
    Projekt,
    Rechnungsart,
)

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
    sperre,
    zahlen,
    zuschlag,
)

pytestmark = pytest.mark.django_db


@pytest.fixture
def projekt(db):
    kunde = Kontakt.anlegen(nummer='K-9100', name='Bauherr GmbH',
                            strasse='Am Platz 1', plz='84028', ort='Landshut')
    return Projekt.objects.create(nummer='2026-900', bezeichnung='Haus',
                                  kunde=kunde)


def dach(projekt, preis='10000', text='Dach', **felder):
    return auftrag(projekt, leistung('10', text, '1', preis), **felder)


def von_hand(projekt=None, *zeilen, art=Rechnungsart.NORMAL, **felder):
    beleg = services.beleg_anlegen(
        projekt=projekt, typ=BelegTyp.RECHNUNG, rechnungsart=art,
        leistungsdatum=TAG, **felder)
    for zeile in zeilen or [leistung('10', 'Dach', '1', '10000')]:
        services.position_hinzufuegen(beleg=beleg, **zeile)
    return beleg


def aus(beleg):
    """„Rechnung erzeugen“ an Auftrag oder Angebot."""
    neu = services.beleg_umwandeln(beleg_id=beleg.pk,
                                   neuer_typ=BelegTyp.RECHNUNG)
    neu.leistungsdatum = neu.steuerliches_leistungsdatum = TAG
    neu.save()
    return neu


def schluss_von_hand(abnahme_, preis='10000', text='Dach'):
    beleg = rechnung(abnahme_)
    services.position_hinzufuegen(beleg=beleg, **leistung(
        '50', text, '1', preis))
    return beleg


def anzahlung(projekt, preis='3000'):
    return abschlag(projekt, leistung('1', 'Anzahlung', '1', preis))


def versandseite(client, beleg, art='rechnung'):
    return client.get(reverse(f'admin:faktura_{art}_detail_versenden',
                              args=[beleg.pk])).content.decode()


class TestRechnungNebenAbschlag:
    """10.000 neben 3.000 Anzahlung statt 7.000."""

    def test_projekt_ohne_auftrag(self, projekt, buero):
        a = anzahlung(projekt)
        r = von_hand(projekt)

        hinweis, = services.rechnungshinweise(r)

        assert a.nummer in hinweis
        assert a.nummer in versandseite(buero, r)

    @pytest.mark.parametrize('ohne', ['rechnung', 'abschlag'])
    def test_ohne_projekt(self, projekt, ohne):
        a = anzahlung(projekt)
        if ohne == 'rechnung':
            r = aus(auftrag(None, leistung('10', 'Dach', '1', '10000'),
                            kunde=projekt.kunde))
        else:
            # Bestand aus Versionen ohne Projektpflicht.
            Beleg.objects.filter(pk=a.pk).update(projekt=None,
                                                 kunde=projekt.kunde)
            r = aus(dach(projekt))

        hinweis, = services.rechnungshinweise(r)
        assert a.nummer in hinweis

    def test_auftrag_ohne_projekt(self, projekt):
        """Rechnung in einem Projekt, Abschlag in einem anderen."""
        anderes = Projekt.objects.create(nummer='2026-901', bezeichnung='Hof',
                                         kunde=projekt.kunde)
        anzahlung(anderes)
        assert services.rechnungshinweise(von_hand(projekt)) == []
        a = auftrag(None, leistung('10', 'Dach', '1', '10000'),
                    kunde=projekt.kunde)

        r = von_hand(projekt, leistung('10', 'Dach', '1', '10000',
                                       pos(a, '10')))

        assert len(services.rechnungshinweise(r)) == 1

    def test_abgesetzter_abschlag_still(self, projekt):
        a = dach(projekt)
        ab = anzahlung(projekt)
        s = fest(schluss_von_hand(abnahme(a)))

        hinweis, = services.rechnungshinweise(von_hand(
            projekt, leistung('10', 'Reparatur', '1', '200')))
        assert s.nummer in hinweis and ab.nummer not in hinweis

    def test_abschlag_eines_anderen_auftrags_still(self, projekt):
        """Beide mit Bezug: der Abschlag zum Dach, die Rechnung zum Zaun."""
        a = dach(projekt)
        zaun = dach(projekt, '5000', 'Zaun')
        abschlag(projekt, leistung('10', 'Dach', '1', '3000', pos(a, '10')))

        r = aus(zaun)

        assert services.rechnungshinweise(r) == []
        assert fest(r).nummer

    def test_aus_der_liste_erst_nach_der_pruefung(self, projekt,
                                                  buero):
        anzahlung(projekt)
        r = von_hand(projekt)
        liste = reverse('admin:faktura_rechnung_changelist')
        daten = {'action': 'action_festschreiben', '_selected_action': [r.pk]}

        antwort = buero.post(liste, daten, follow=True)

        r.refresh_from_db()
        assert r.ist_entwurf
        assert '„Versenden“' in antwort.content.decode()
        buero.post(reverse('admin:faktura_rechnung_detail_versenden',
                           args=[r.pk]), {'nur_festschreiben': '1'})
        r.refresh_from_db()
        assert r.status == BelegStatus.FESTGESCHRIEBEN


class TestSammelrechnung:
    """Rechnung an den Kunden ohne Projekt mit Leistung aus Projekten."""

    def test_abschlag_des_projekts(self, projekt):
        a = dach(projekt)
        anzahlung(projekt)
        r = von_hand(None, leistung('10', 'Dach', '1', '10000', pos(a, '10')),
                     kunde=projekt.kunde)

        hinweis, = services.rechnungshinweise(r)
        assert '2026-900' in hinweis

    def test_ohne_abschlag_der_anderen_projekte(self, projekt):
        """Das Projekt der Leistung steht fest: Abschläge anderer Projekte des
        Kunden sind nicht gemeint."""
        a = dach(projekt)
        anzahlung(Projekt.objects.create(
            nummer='2026-901', bezeichnung='Hof', kunde=projekt.kunde))
        r = von_hand(None, leistung('10', 'Dach', '1', '10000', pos(a, '10')),
                     kunde=projekt.kunde)

        assert services.rechnungshinweise(r) == []

    def test_umlage_des_projekts(self, projekt):
        projekt.umlage_prozent, projekt.umlage_bezeichnung = D('2'), 'Umlage'
        projekt.save()
        a = dach(projekt)
        r = von_hand(None, leistung('10', 'Dach', '1', '10000', pos(a, '10')),
                     kunde=projekt.kunde)
        hinweis, = services.rechnungshinweise(r)
        assert 'Umlage 2 %' in hinweis

        services.position_hinzufuegen(beleg=r, **zuschlag(
            '90', 'Umlage', '-2'))
        services.zuschlaege_nachrechnen(r)
        assert services.rechnungshinweise(r) == []
        assert netto(r) == D('9800')

    def test_zusammenfuegen_umgeht_die_sperre_nicht(self, projekt):
        """Entwurf aus dem Auftrag neben einem Abschlag und eine Rechnung aus
        einem anderen Projekt, 10.300 statt 5.300."""
        gesperrt = aus(dach(projekt))
        anzahlung(projekt, '5000')
        anderes = Projekt.objects.create(
            nummer='2026-901', bezeichnung='Hof', kunde=projekt.kunde)
        klein = von_hand(anderes, leistung('10', 'Reparatur', '1', '300'))

        with pytest.raises(services.NichtZusammenfuegbar,
                           match='Schlussrechnung'):
            services.rechnungen_zusammenfuegen(
                bleibt_id=klein.pk, entfaellt_id=gesperrt.pk)


class TestMehrereAuftraege:
    """Dach 50.000 mit Anzahlung ohne Auftragsbezug, Zaun 5.000."""

    @pytest.fixture
    def zaun(self, projekt):
        dach(projekt, '50000')
        zaun = dach(projekt, '5000', 'Zaun')
        anzahlung(projekt)
        return zaun

    def test_rechnung_mit_hinweis(self, zaun):
        r = aus(zaun)

        assert len(services.rechnungshinweise(r)) == 1
        assert netto(fest(r)) == D('5000')

    def test_schlussrechnung_nennt_den_abschlag(self, zaun):
        """Die Schlussrechnung setzt die 3.000 ab. Auf dem genannten Weg
        5.000."""
        s = schluss_von_hand(abnahme(zaun), '5000', 'Zaun')
        assert any('ohne Auftragsbezug' in h
                   for h in services.schluss_pruefen(s).hinweise)

        s.delete()
        assert netto(fest(aus(zaun))) == D('5000')

    def test_ein_auftrag_bleibt_gesperrt(self, projekt):
        """Der Zaun ist ganz berechnet, die Anzahlung gehört zum Dach."""
        a = dach(projekt, '50000')
        fest(aus(dach(projekt, '5000', 'Zaun')))
        anzahlung(projekt)

        with pytest.raises(services.FalscherStatus):
            aus(a)


class TestNachDerSchlussrechnung:

    def test_teilschlussrechnung(self, projekt):
        """Die eingetippte Leistung mindert die offene Menge nicht; 10.000 ein
        zweites Mal."""
        a = dach(projekt)
        fest(schluss_von_hand(abnahme(a)))
        teil = rechnung(abnahme(a, pos(a, '10')))
        assert 'gewöhnliche Rechnung' in sperre(teil)

        teil.delete()
        assert fest(von_hand(
            projekt, leistung('10', 'Vergessen', '1', '200'))).nummer

    @pytest.mark.parametrize('weg', ['abrechnen', 'loeschen'])
    def test_teilabnahme_ohne_rechnung_zuerst(self, projekt, weg):
        """Nach der Schlussrechnung wäre sie nicht mehr abzurechnen."""
        a = auftrag(projekt, leistung('10', 'Dach', '1', '10000'),
                    leistung('20', 'Rinne', '1', '1000'))
        teil, gesamt = abnahme(a, pos(a, '10')), abnahme(a)
        schluss = schluss_von_hand(gesamt, '1000', 'Rinne')
        assert 'noch nicht abgerechnet' in sperre(schluss)

        schluss.delete()
        if weg == 'abrechnen':
            assert netto(fest(rechnung(teil))) == D('10000')
        else:
            teil.delete()
        schluss = schluss_von_hand(gesamt, '1000', 'Rinne')
        assert netto(fest(schluss)) == D('1000')

    @pytest.mark.parametrize('weg', ['abrechnen', 'loeschen'])
    def test_abgenommene_option_ohne_rechnung_zuerst(self, projekt, weg):
        """Die Teilabnahme belegt den Abruf der Option. Regression: Die
        Schlussrechnung ging ohne die 2.000 hinaus."""
        a = auftrag(projekt, leistung('10', 'Dach', '1', '10000'),
                    leistung('20', 'Gaube', '1', '2000', optional=True))
        teil, gesamt = abnahme(a, pos(a, '20')), abnahme(a)
        schluss = schluss_von_hand(gesamt)
        assert 'noch nicht abgerechnet' in sperre(schluss)

        schluss.delete()
        if weg == 'abrechnen':
            r = rechnung(teil)
            services.position_hinzufuegen(
                beleg=r, **leistung('10', 'Gaube', '1', '2000',
                                      bezug=pos(a, '20')))
            assert netto(fest(r)) == D('2000')
        else:
            teil.delete()
        assert netto(fest(schluss_von_hand(gesamt))) == D('10000')

    @pytest.mark.parametrize('abgerechnet', [True, False])
    def test_pauschaler_abschlag_wenn_alles_abgerechnet_ist(
            self, projekt, abgerechnet):
        """Dach schlussgerechnet, der spätere Nachtrag über eine
        Teilschlussrechnung. Regression: kein Hinweis."""
        a = dach(projekt)
        s = fest(schluss_von_hand(abnahme(a)))
        n = auftrag(projekt, leistung('10', 'Gaube', '1', '2000'),
                    nachtrag_zu=a)
        if abgerechnet:
            fest(rechnung(abnahme(a, pos(n, '10'))))
        ab = abschlagsentwurf(projekt, leistung('1', 'Abschlag', '1', '500'))
        assert any(s.nummer in h
                   for h in services.rechnungshinweise(ab)) is abgerechnet

    def test_umstellen_neben_vorhandener_gesamtabnahme(self, projekt):
        """Regression: Umstellen scheiterte an der zweiten Gesamtabnahme, die
        Meldung nannte sie nicht."""
        a = dach(projekt)
        gesamt, teil = abnahme(a), abnahme(a, pos(a, '10'))
        anzahlung(projekt)
        entwurf = rechnung(teil)
        assert 'vorhandene Gesamtabnahme' in sperre(entwurf)

        entwurf.delete()
        gesamt.delete()
        teil.art = 'gesamt'
        teil.full_clean()
        teil.save()
        teil.positionen.clear()
        assert netto(schluss_von_hand(teil)) == D('7000')

    def test_neufassung_der_teilschlussrechnung(self, projekt):
        a = auftrag(projekt, leistung('10', 'Dach', '1', '10000'),
                    leistung('20', 'Rinne', '1', '1000'))
        teil = fest(rechnung(abnahme(a, pos(a, '10'))))
        fest(schluss_von_hand(abnahme(a), '1000', 'Rinne'))

        _, neu = services.rechnung_korrigieren(beleg_id=teil.pk)

        assert netto(fest(neu)) == D('10000')

    @pytest.mark.parametrize('festgeschrieben', [True, False])
    def test_alter_entwurf_aus_dem_auftrag(self, projekt,
                                           festgeschrieben):
        a = dach(projekt)
        alt = aus(a)
        schluss = schluss_von_hand(abnahme(a))
        if festgeschrieben:
            fest(schluss)

        assert 'als Schlussrechnung' in sperre(alt)
        alt.delete()

    @pytest.mark.parametrize('storno_zuerst', [True, False])
    def test_neufassung_einer_rechnung_aus_dem_auftrag(self, projekt,
                                                       storno_zuerst):
        """Rechnung über das Dach, Schlussrechnung über die Rinne. Ist die
        Rechnung bei der Schlussrechnung schon storniert, steht das Dach dort
        mit und die Neufassung forderte es noch einmal; danach storniert, ist
        sie nur eine Berichtigung."""
        a = auftrag(projekt, leistung('10', 'Dach', '1', '10000'),
                    leistung('20', 'Rinne', '1', '1000'))
        r = aus(a)
        r.positionen.filter(position='20').delete()
        fest(r)
        gesamt = abnahme(a)
        if storno_zuerst:
            _, neu = services.rechnung_korrigieren(beleg_id=r.pk)
            fest(schluss_von_hand(gesamt, '11000', 'Dach und Rinne'))
            assert 'als Schlussrechnung' in sperre(neu)
        else:
            fest(schluss_von_hand(gesamt, '1000', 'Rinne'))
            _, neu = services.rechnung_korrigieren(beleg_id=r.pk)
            assert netto(fest(neu)) == D('10000')

    def test_abschlag_nennt_die_schlussrechnung(self, projekt,
                                                buero):
        a = dach(projekt)
        schluss = fest(schluss_von_hand(abnahme(a)))
        entwurf = abschlagsentwurf(projekt, leistung('1', 'Abschlag', '1',
                                                     '3000'))

        hinweis, = services.rechnungshinweise(entwurf)

        assert schluss.nummer in hinweis
        assert schluss.nummer in versandseite(buero, entwurf,
                                              'abschlagsrechnung')

    def test_folgeauftrag_still(self, projekt):
        """Abschlag zum zweiten Auftrag, mit und ohne Bezug."""
        fest(schluss_von_hand(abnahme(dach(projekt))))
        zaun = dach(projekt, '5000', 'Zaun')
        for bezug in (pos(zaun, '10'), None):
            entwurf = abschlagsentwurf(
                projekt, leistung('1', 'Abschlag', '1', '1000', bezug))
            assert services.rechnungshinweise(entwurf) == []
            fest(entwurf)


class TestAbschlaegeUeberDerAuftragssumme:

    @pytest.mark.parametrize('betraege, anzahl', [
        (['6000', '4000'], 0), (['8000', '8000'], 1)])
    def test_ohne_auftragsbezug(self, projekt, betraege, anzahl):
        dach(projekt)
        for betrag in betraege:
            entwurf = abschlagsentwurf(projekt, leistung('1', 'Abschlag', '1',
                                                         betrag))
            hinweise = services.rechnungshinweise(entwurf)
            zahlen(fest(entwurf))

        assert len(hinweise) == anzahl

    def test_neben_der_rechnung(self, projekt):
        """Putz ganz berechnet, danach ein Abschlag darauf."""
        a = auftrag(projekt, leistung('10', 'Putz', '100', '100',
                                      einheit='MTK'))
        fest(aus(a))
        entwurf = abschlagsentwurf(projekt, leistung(
            '10', 'Putz', '20', '100', pos(a, '10'), 'MTK'))

        assert len(services.rechnungshinweise(entwurf)) == 1

    def test_nach_teilschluss_still(self, projekt):
        """Dach mit Abschlag und Teilschlussrechnung, danach die Rinne ganz:
        genau die Auftragssumme von 11.330 mit Nebenkosten."""
        from .test_vollstaendigkeit import zuschlag
        a = auftrag(projekt, leistung('10', 'Dach', '1', '10000'),
                    leistung('20', 'Rinne', '1', '1000'),
                    zuschlag('90', 'Nebenkosten', '3'))
        abschlag(projekt, leistung('10', 'Dach', '1', '4000', pos(a, '10')),
                 leistung('20', 'Rinne', '1', '400', pos(a, '20')))
        fest(rechnung(abnahme(a, pos(a, '10'))))
        entwurf = abschlagsentwurf(projekt, leistung(
            '20', 'Rinne', '1', '600', pos(a, '20')))

        assert services.rechnungshinweise(entwurf) == []

    def test_abgerufene_option_still(self, projekt):
        a = auftrag(projekt, leistung('10', 'Dach', '1', '10000'),
                    leistung('20', 'Gaube', '1', '4000', optional=True))
        entwurf = abschlagsentwurf(
            projekt, leistung('10', 'Dach', '1', '10000', pos(a, '10')),
            leistung('20', 'Gaube', '1', '4000', pos(a, '20')))

        assert services.rechnungshinweise(entwurf) == []


class TestWege:
    """Der genannte Weg führt zur festgeschriebenen Rechnung."""

    def test_storno_ohne_projekt(self, projekt):
        """Bestand: Der Abschlag hat kein Projekt. Die Neufassung verlangt
        eines und wird dann abgesetzt."""
        a = dach(projekt)
        alt = fest(abschlagsentwurf(projekt, leistung('1', 'Abschlag', '1',
                                                      '3000')))
        Beleg.objects.filter(pk=alt.pk).update(projekt=None,
                                               kunde=projekt.kunde)

        _, neu = services.rechnung_korrigieren(beleg_id=alt.pk)
        assert 'Projekt' in sperre(neu)
        neu.kunde, neu.projekt = None, projekt
        neu.save()
        zahlen(fest(neu))

        assert netto(fest(schluss_von_hand(abnahme(a)))) == D('7000')

    def test_zweiter_entwurf_im_bestand(self, projekt,
                                        entwuerfe_nebeneinander):
        dach(projekt)
        anzahlung(projekt)
        erster = von_hand(projekt, art=Rechnungsart.SCHLUSS)
        services.abschlaege_absetzen(beleg_id=erster.pk)
        zweiter = von_hand(projekt, art=Rechnungsart.SCHLUSS)

        assert str(erster) in sperre(zweiter)
        erster.delete()
        services.abschlaege_absetzen(beleg_id=zweiter.pk)
        assert netto(fest(zweiter)) == D('7000')

    def test_nachtrag_nach_der_schlussrechnung(self, projekt,
                                               buero):
        """Ohne Abschlag „Rechnung erzeugen“ am Nachtrag. Mit einem als
        eigener Auftrag: 4.000 - 1.000."""
        a = dach(projekt)
        fest(schluss_von_hand(abnahme(a)))
        n = auftrag(projekt, leistung('10', 'Gaube', '1', '4000'),
                    nachtrag_zu=a)
        entwurf = aus(n)
        assert netto(entwurf) == D('4000')
        entwurf.delete()

        anzahlung(projekt, '1000')
        with pytest.raises(services.FalscherStatus, match='Nachtrag zu'):
            aus(n)
        teilabnahme = abnahme(a, pos(n, '10'))
        teil = rechnung(teilabnahme)
        assert '„Nachtrag zu“ leeren' in sperre(teil)

        teil.delete()
        teilabnahme.delete()
        services.beleg_wiedereroeffnen(beleg_id=n.pk)
        maske = reverse('admin:faktura_auftrag_change', args=[n.pk])
        formular = buero.get(maske).context['adminform'].form
        assert 'nachtrag_zu' in formular.fields
        n.refresh_from_db()
        n.nachtrag_zu = None
        n.full_clean()
        n.save()
        n = fest(n)
        assert netto(fest(schluss_von_hand(abnahme(n), '4000', 'Gaube'))
                     ) == D('3000')

    def test_hinweis_beim_anlegen_des_nachtrags(self, projekt,
                                                buero):
        a = dach(projekt)
        url = reverse('admin:faktura_auftrag_detail_nachtrag', args=[a.pk])
        fest(schluss_von_hand(abnahme(a)))

        antwort = buero.post(url, {'_form_submitted': 'on'}, follow=True)

        assert any('Folgeauftrag' in str(m)
                   for m in antwort.context['messages'])

    def test_nachlass_ueber_dem_rest(self, projekt):
        """10.000 - 9.500, danach 1.000 Minderung: -500."""
        a = dach(projekt)
        abschlag(projekt, leistung('10', 'Dach', '1', '9500', pos(a, '10')))
        s = fest(rechnung(abnahme(a)))
        with pytest.raises(services.UngueltigerBetrag, match='stornieren'):
            services.rechnungskorrektur_erstellen(
                beleg_id=s.pk, betrag_netto=D('1000'), grund='Mängel')

        _, neu = services.rechnung_korrigieren(beleg_id=s.pk)
        services.position_hinzufuegen(beleg=neu, **leistung(
            '60', 'Minderung', '1', '-1000'))

        assert netto(fest(neu)) == D('-500')

    def test_rechnung_aus_dem_angebot(self, projekt):
        angebot = services.beleg_anlegen(projekt=projekt,
                                         typ=BelegTyp.ANGEBOT)
        services.position_hinzufuegen(beleg=angebot, **leistung(
            '10', 'Dach', '1', '10000'))
        fest(angebot)
        entwurf = aus(angebot)
        anzahlung(projekt)
        assert 'einen Auftrag erzeugen' in sperre(entwurf)

        entwurf.delete()
        a = fest(services.beleg_umwandeln(beleg_id=angebot.pk,
                                          neuer_typ=BelegTyp.AUFTRAG))
        assert netto(fest(schluss_von_hand(abnahme(a)))) == D('7000')


def test_gesamtabnahme_nur_einmal(projekt):
    """Grund für den Weg über den eigenen Auftrag."""
    a = dach(projekt)
    abnahme(a)
    with pytest.raises(ValidationError):
        Abnahme(auftrag=a, abgenommen_am=TAG).full_clean()
