"""Schlussrechnungen, denen Leistung fehlt oder die sie doppelt enthalten,
obwohl die Beträge in sich stimmen. Jeder Fall ging vorher ohne passenden
Hinweis hinaus; netto, von Hand gerechnet."""

from datetime import time, timedelta
from decimal import Decimal as D

import pytest
from django.contrib.auth import get_user_model

from erfassung.models import Erfassungszeile
from erfassung.services import in_rechnung_uebernehmen, zeile_erfassen
from faktura import services
from faktura.models import (
    Abnahme,
    Abnahmeart,
    Beleg,
    BelegTyp,
    Katalogposition,
    Rechnungsart,
)

from .test_uebernahme_betraege import TAG, projekt  # noqa: F401

pytestmark = pytest.mark.django_db


class Buero:
    """Die Schritte über die Aktionen des Programms."""

    def __init__(self, projekt):  # noqa: F811
        self.projekt = projekt
        self.person = get_user_model().objects.create_user(username='monteur')
        self.tag = TAG

    def auftrag(self, *zeilen):
        b = services.beleg_anlegen(projekt=self.projekt, typ=BelegTyp.AUFTRAG)
        for text, menge, einheit, preis in zeilen:
            services.position_hinzufuegen(
                beleg=b, bezeichnung=text, menge=D(menge), einheit=einheit,
                einzelpreis=D(preis), steuersatz='19.00')
        services.beleg_festschreiben(beleg_id=b.pk)
        return list(b.positionen.order_by('sortierung'))

    def erfassen(self, position=None, katalog=None, stunden=None, menge=None):
        self.tag += timedelta(days=1)
        umfang = ({'von': time(6), 'bis': time(6 + stunden)} if stunden
                  else {'menge': D(menge)})
        return Erfassungszeile.objects.filter(pk=zeile_erfassen(
            projekt=self.projekt, benutzer=self.person, beschreibung='',
            datum=self.tag, auftragsposition=position, leistung=katalog,
            **umfang).pk)

    def fest(self, beleg, zahlen=True):
        beleg = Beleg.objects.get(pk=beleg.pk)
        beleg.leistungsdatum = beleg.leistungsdatum_bis = TAG
        beleg.save()
        pruefung = (services.schluss_pruefen(beleg)
                    if services.zu_pruefen(beleg) else None)
        beleg = services.beleg_festschreiben(
            beleg_id=beleg.pk, mengen_bestaetigt=True, **({
                'betrag_bestaetigt': pruefung.zahlbetrag,
                'fehlbetrag_bestaetigt': pruefung.fehlbetrag}
                if pruefung else {}))
        if zahlen and (offen := services.offener_betrag(beleg)):
            services.zahlung_verbuchen(beleg_id=beleg.pk, datum=TAG,
                                       betrag=offen)
        return beleg

    def abschlag(self, *gruppen):
        b = None
        for zeilen in gruppen:
            b, _ = in_rechnung_uebernehmen(
                zeilen=zeilen, beleg=b, rechnungsart=Rechnungsart.ABSCHLAG)
        return self.fest(b)

    def abschlag_von_hand(self, text, preis):
        b = services.beleg_anlegen(
            projekt=self.projekt, typ=BelegTyp.RECHNUNG,
            rechnungsart=Rechnungsart.ABSCHLAG)
        services.position_hinzufuegen(
            beleg=b, bezeichnung=text, menge=D('1'), einheit='LS',
            einzelpreis=D(preis), steuersatz='19.00')
        return self.fest(b)

    def duplizieren(self, beleg):
        return self.fest(services.beleg_duplizieren(beleg_id=beleg.pk).beleg)

    def abnahme(self, position, *teil):
        a = Abnahme.objects.create(
            auftrag=position.beleg, abgenommen_am=TAG,
            art=Abnahmeart.TEIL if teil else Abnahmeart.GESAMT)
        a.positionen.set(teil)
        return services.rechnung_aus_abnahme(abnahme_id=a.pk)

    def aus_auftrag(self, beleg):
        offene = services.offene_auftragspositionen(beleg)
        services.auftragsleistung_uebernehmen(
            beleg_id=beleg.pk, mengen={o.position.pk: o.offen for o in offene},
            stand=services.auftragsleistung_stand(offene))
        return beleg


@pytest.fixture
def buero(projekt):  # noqa: F811
    return Buero(projekt)


@pytest.fixture
def geruest():
    return Katalogposition.objects.create(
        bezeichnung='Gerüst umsetzen', einheit='LS', fester_preis=D('500'),
        kontierbar=True)


def netto(beleg):
    return services.belegsummen(Beleg.objects.get(pk=beleg.pk)).netto


def test_pauschale_aus_dupliziertem_abschlag(buero, geruest):
    """Zweimal 500 bezahlt, einmal in der Schlussrechnung: 9.500 statt
    10.000."""
    dach, = buero.auftrag(('Dach', '1', 'LS', '10000'))
    erster = buero.abschlag(buero.erfassen(katalog=geruest, menge='1'))
    buero.duplizieren(erster)
    s = buero.aus_auftrag(buero.abnahme(dach))
    assert netto(s) == D('9500')

    pruefung = services.schluss_pruefen(s)
    assert pruefung.fehlbetrag == D('500')
    assert pruefung.vergleich.zuviel == []


def test_zusatz_von_hand_einmal_eingetragen(buero):
    dach, = buero.auftrag(('Dach', '1', 'LS', '10000'))
    for _ in range(2):
        buero.abschlag_von_hand('Zusatzarbeiten', '500')
    s = buero.aus_auftrag(buero.abnahme(dach))

    def eintragen():
        services.position_hinzufuegen(
            beleg=s, bezeichnung='Zusatzarbeiten', menge=D('1'), einheit='LS',
            einzelpreis=D('500'), steuersatz='19.00')
        return services.schluss_pruefen(s)

    assert eintragen().fehlbetrag == D('500')
    pruefung = eintragen()
    assert pruefung.fehlbetrag == 0 and pruefung.vergleich.zuviel == []


def test_regie_verdeckt_keine_fehlende_pauschale(buero, geruest):
    dach, = buero.auftrag(('Dach', '1', 'LS', '10000'))
    erster = buero.abschlag(buero.erfassen(dach, menge='0.3'),
                            buero.erfassen(katalog=geruest, menge='1'))
    buero.duplizieren(erster)
    s = buero.aus_auftrag(buero.abnahme(dach))
    assert services.schluss_pruefen(s).fehlbetrag == D('500')

    regie = Katalogposition.objects.create(
        bezeichnung='Regiestunde', einheit='HUR', fester_preis=D('60'),
        kontierbar=True)
    in_rechnung_uebernehmen(
        zeilen=buero.erfassen(katalog=regie, stunden=10), beleg=s)
    pruefung = services.schluss_pruefen(s)
    assert pruefung.fehlbetrag == D('500')
    # Erfasstes neben dem Auftrag ist belegt.
    assert pruefung.vergleich.zuviel == []


@pytest.mark.parametrize('weg', ['teilabnahme', 'rechnung'])
def test_stunden_schon_ohne_erfassung_berechnet(buero, weg):
    """40 Stunden aus dem Auftrag berechnet, dieselben 40 in der
    Schlussrechnung aus der Erfassung: 4.000 zu viel."""
    montage, dach = buero.auftrag(('Montage', '100', 'HUR', '100'),
                                  ('Dach', '1', 'LS', '10000'))
    for _ in range(4):
        buero.erfassen(montage, stunden=10)
    if weg == 'teilabnahme':
        r = buero.abnahme(dach, montage)
    else:
        r = services.beleg_umwandeln(beleg_id=dach.beleg_id,
                                     neuer_typ=BelegTyp.RECHNUNG)
        r.positionen.filter(auftragsposition=dach).delete()
    r.positionen.update(menge=40)
    assert not any('ohne Rechnung' in h for h in (
        services.schluss_pruefen(r).hinweise if weg == 'teilabnahme'
        else services.rechnungshinweise(r)))
    r = buero.fest(r)

    s = buero.abnahme(dach)
    in_rechnung_uebernehmen(zeilen=Erfassungszeile.objects.all(), beleg=s)
    assert any(r.nummer in h for h in services.schluss_pruefen(s).hinweise)


def test_duplizierter_abschlag_und_erfasste_stunden(buero):
    montage, = buero.auftrag(('Montage', '30', 'HUR', '100'))
    buero.duplizieren(buero.abschlag(buero.erfassen(montage, stunden=10)))
    zweite = buero.erfassen(montage, stunden=10)
    s = buero.abnahme(montage)
    in_rechnung_uebernehmen(zeilen=zweite, beleg=s)
    assert any('30' in h and 'erfasst 20' in h
               for h in services.schluss_pruefen(s).hinweise)


class TestMehrleistungNachTeilschluss:
    """100 Stunden zu 50 teilschlussgerechnet, danach 10 mehr mit Abschlag."""

    @pytest.fixture
    def montage(self, buero):
        montage, self.dach = buero.auftrag(('Montage', '100', 'HUR', '50'),
                                           ('Dach', '1', 'LS', '10000'))
        buero.fest(buero.abnahme(montage, montage))
        buero.abschlag(buero.erfassen(montage, stunden=10))
        return montage

    def test_gerader_weg(self, buero, montage):
        s = buero.aus_auftrag(buero.abnahme(montage))
        assert netto(s) == D('10000')
        assert services.schluss_pruefen(s).fehlbetrag == 0

    @pytest.mark.parametrize('menge, fehlt', [(None, '500'), ('5', '250')])
    def test_zeile_geloescht_oder_gesenkt(self, buero, montage, menge, fehlt):
        s = buero.aus_auftrag(buero.abnahme(montage))
        zeile = s.positionen.filter(auftragsposition=montage, ist_abzug=False)
        if menge:
            zeile.update(menge=D(menge))
        else:
            zeile.delete()
        assert services.schluss_pruefen(s).fehlbetrag == D(fehlt)

    def test_preis_im_auftrag_geaendert(self, buero, montage):
        services.beleg_wiedereroeffnen(beleg_id=montage.beleg_id)
        type(montage).objects.filter(pk=montage.pk).update(einzelpreis=49)
        services.beleg_festschreiben(beleg_id=montage.beleg_id)
        s = buero.aus_auftrag(buero.abnahme(montage))
        assert (netto(s) + services.schluss_pruefen(s).fehlbetrag
                == D('10000') - D('500') + D('490'))


@pytest.mark.parametrize('text, zahlung', [
    ('Altputz abschlagen', False), ('Abschlagszahlung', True),
    ('1. Abschlag', True), ('Teilabschlag Mai', True)])
def test_abschlagen_ist_keine_zahlung(buero, text, zahlung):
    dach, = buero.auftrag(('Dach', '1', 'LS', '10000'))
    buero.abschlag_von_hand(text, '800')
    s = buero.aus_auftrag(buero.abnahme(dach))
    assert any('800,00' in h and 'nicht in dieser' in h
               for h in services.schluss_pruefen(s).hinweise) is not zahlung


def test_rechnung_aus_dem_auftrag_mit_umlage(buero, projekt):  # noqa: F811
    projekt.umlage_prozent = D('2')
    projekt.umlage_bezeichnung = 'Bauwesenversicherung'
    projekt.umlage_grundlage = 'netto'
    projekt.save()
    dach, = buero.auftrag(('Dach', '1', 'LS', '10000'))
    r = services.beleg_umwandeln(beleg_id=dach.beleg_id,
                                 neuer_typ=BelegTyp.RECHNUNG)
    assert netto(r) == D('9800')


def test_gesenkte_menge_durch_andere_stunden_verdeckt(buero):
    """10 erfasst und auf 8 gesenkt, dazu 12 nicht erfasste: 20 berechnet,
    22 geleistet."""
    montage, = buero.auftrag(('Montage', '20', 'HUR', '100'))
    b, _ = in_rechnung_uebernehmen(
        zeilen=buero.erfassen(montage, stunden=10),
        rechnungsart=Rechnungsart.ABSCHLAG)
    b.positionen.update(menge=8)
    erster = buero.fest(b)
    zweiter = services.beleg_duplizieren(beleg_id=erster.pk).beleg
    zweiter.positionen.update(menge=12)
    buero.fest(zweiter)
    s = buero.abnahme(montage)
    assert any(erster.nummer in h and 'erfasst 10' in h
               for h in services.schluss_pruefen(s).hinweise)


def test_auswahl_nennt_schon_berechnetes(buero, admin_client):
    from django.urls import reverse

    montage, dach = buero.auftrag(('Montage', '100', 'HUR', '100'),
                                  ('Dach', '1', 'LS', '10000'))
    buero.erfassen(montage, stunden=10)
    s = buero.abnahme(dach)
    url = reverse('admin:faktura_schlussrechnung_detail_leistungen',
                  args=[s.pk])
    assert 'Schon berechnet' not in admin_client.get(url).content.decode()

    s.delete()
    r = buero.abnahme(dach, montage)
    r.positionen.update(menge=10)
    buero.fest(r)
    s = services.rechnung_aus_abnahme(
        abnahme_id=Abnahme.objects.get(art=Abnahmeart.GESAMT).pk)
    url = reverse('admin:faktura_schlussrechnung_detail_leistungen',
                  args=[s.pk])
    assert 'Schon berechnet: 10 Std' in admin_client.get(url).content.decode()
