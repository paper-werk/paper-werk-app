"""Hinweise an der gewöhnlichen Rechnung gegen ihren Auftrag. Jeder Fall ging
vorher mit falschem Betrag ohne Hinweis hinaus."""

import threading
from decimal import Decimal as D

import pytest
from django.db import connection

from faktura import services
from faktura.models import (
    Abzugsgrundlage,
    Beleg,
    BelegTyp,
    Kontakt,
    Projekt,
)

from .test_doppelte_abrechnung import aus, von_hand
from .test_vollstaendigkeit import (
    abschlag,
    auftrag,
    fest,
    leistung,
    pos,
    zuschlag,
)

pytestmark = pytest.mark.django_db


@pytest.fixture
def projekt(db):
    kunde = Kontakt.anlegen(nummer='K-9100', name='Bauherr GmbH',
                            strasse='Am Platz 1', plz='84028', ort='Landshut')
    return Projekt.objects.create(nummer='2026-900', bezeichnung='Haus',
                                  kunde=kunde)


def umlage(projekt, prozent='10'):
    projekt.umlage_prozent = prozent and D(prozent)
    projekt.umlage_grundlage = Abzugsgrundlage.NETTO
    projekt.umlage_bezeichnung = 'Bauwesenversicherung'
    projekt.save()


def nennt(rechnung, *teile):
    return any(all(t in h for t in teile)
               for h in services.rechnungshinweise(rechnung))


@pytest.fixture
def dach(projekt):
    return auftrag(projekt, leistung('10', 'Dach', '1', '10000'))


def test_auf_dem_geraden_weg_kein_hinweis(projekt):
    a = auftrag(projekt, leistung('10', 'Dach', '1', '10000'),
                leistung('20', 'Montage', '10', '100', einheit='HUR'),
                leistung('30', 'Gaube', '1', '900', optional=True),
                zuschlag('90', 'Nachlass', '-5'))
    erste = aus(a)
    assert services.rechnungshinweise(erste) == []
    erste.positionen.filter(position='20').delete()
    fest(erste)

    zweite = aus(a)
    zweite.positionen.filter(position='10').delete()
    assert services.rechnungshinweise(zweite) == []


class TestSchonBerechnet:

    def test_bestand_ohne_bezug(self, dach):
        """Versionen bis 0.2.9 setzten bei „Rechnung erzeugen“ keinen."""
        erste = aus(dach)
        erste.positionen.update(auftragsposition=None)
        erste = fest(erste)
        assert nennt(aus(dach), erste.nummer)

    def test_von_hand(self, projekt, dach):
        erste = fest(von_hand(projekt, leistung('10', 'Anzahlung', '1',
                                                '4000')))
        assert nennt(aus(dach), erste.nummer, '4.000,00')

    def test_ohne_projekt(self, projekt):
        a = auftrag(None, leistung('10', 'Dach', '1', '10000'),
                    kunde=projekt.kunde)
        erste = aus(a)
        erste.positionen.update(auftragsposition=None)
        erste = fest(erste)
        assert nennt(aus(a), erste.nummer)

    def test_in_anderer_einheit(self, projekt):
        a = auftrag(projekt, leistung('10', 'Montage', '10', '100',
                                      einheit='HUR'))
        erste = aus(a)
        erste.positionen.update(einheit='LS', menge=1, einzelpreis=1000)
        erste = fest(erste)
        assert nennt(aus(a), erste.nummer, '1.000,00')

    def test_option(self, projekt):
        a = auftrag(projekt, leistung('10', 'Dach', '1', '10000'),
                    leistung('20', 'Fenster', '1', '900', optional=True))
        zeile = leistung('20', 'Fenster', '1', '900', pos(a, '20'))
        erste = von_hand(projekt, zeile)
        assert not nennt(erste, 'optional')
        fest(erste)
        assert nennt(von_hand(projekt, zeile), 'optional')

    def test_angebot_nach_dem_zusammenfuegen(self, projekt):
        def angebot(text, preis):
            b = services.beleg_anlegen(projekt=projekt, typ=BelegTyp.ANGEBOT)
            services.position_hinzufuegen(
                beleg=b, **leistung('10', text, '1', preis))
            return fest(b)

        a, b = angebot('Dach', '1000'), angebot('Zaun', '2000')
        zusammen = fest(services.rechnungen_zusammenfuegen(
            bleibt_id=aus(a).pk, entfaellt_id=aus(b).pk).beleg)
        assert nennt(aus(Beleg.objects.get(pk=b.pk)), zusammen.nummer, 'Zaun')


class TestAuftragGeaendert:

    def test_preis_nach_dem_entwurf(self, projekt):
        a = auftrag(projekt, leistung('10', 'Montage', '10', '100',
                                      einheit='HUR'))
        r = aus(a)
        services.beleg_wiedereroeffnen(beleg_id=a.pk)
        assert nennt(r, a.nummer, 'geöffnet')

        a.positionen.update(einzelpreis=120)
        fest(a)
        assert nennt(r, a.nummer, 'geändert')
        assert nennt(r, '100,00', '120,00')

    def test_teilbetrag_ueber_den_preis(self, dach):
        """Der Auftrag gilt danach als ganz berechnet."""
        r = aus(dach)
        r.positionen.update(einzelpreis=4000)
        assert nennt(r, '4.000,00', '10.000,00')

    def test_minderung_im_nachtrag(self, projekt, dach):
        auftrag(projekt, leistung('20', 'Entfall Gaube', '1', '-2000'),
                nachtrag_zu=dach)
        assert nennt(aus(dach), 'Nachtrag', '-2.000,00')


class TestUmlage:

    def test_fehlt(self, projekt, dach):
        umlage(projekt)
        r = aus(dach)
        assert not nennt(r, 'Bauwesenversicherung')
        r.positionen.filter(zuschlag_prozent__isnull=False).delete()
        assert nennt(r, 'Bauwesenversicherung')
        services.zuschlaege_ergaenzen(r)
        assert not nennt(r, 'Bauwesenversicherung')

    @pytest.mark.parametrize('neu', [None, '5'])
    def test_anderer_satz(self, projekt, neu):
        """Projekt gewechselt oder Satz geändert, dann dupliziert."""
        umlage(projekt)
        r = von_hand(projekt)
        services.zuschlaege_ergaenzen(r)
        umlage(projekt, neu)
        assert nennt(Beleg.objects.get(pk=r.pk), 'Bauwesenversicherung')


def test_projektwechsel_mit_berechnetem_nachtrag(projekt, dach):
    """Regression: Der Hauptauftrag zog ohne den Abschlag des Nachtrags um,
    12.000 statt 10.000."""
    n = auftrag(projekt, leistung('20', 'Gaube', '1', '2000'),
                nachtrag_zu=dach)
    assert services.projektbindung(dach) == ''
    abschlag(projekt, leistung('1', 'Gaube', '1', '2000', pos(n, '20')))
    assert services.projektbindung(Beleg.objects.get(pk=dach.pk))


def _gleichzeitig(*aufrufe):
    """Startet alle Aufrufe zugleich; Ergebnis je Aufruf oder der Fehler."""
    start, ergebnis = threading.Barrier(len(aufrufe)), []

    def lauf(aufruf):
        try:
            start.wait(10)
            ergebnis.append(aufruf())
        except services.FakturaError as fehler:
            ergebnis.append(fehler)
        finally:
            connection.close()

    faeden = [threading.Thread(target=lauf, args=[a]) for a in aufrufe]
    for f in faeden:
        f.start()
    for f in faeden:
        f.join(30)
    return [e for e in ergebnis if not isinstance(e, services.FakturaError)]


@pytest.mark.django_db(transaction=True)
class TestGleichzeitig:

    def test_angebot_umwandeln(self, projekt):
        a = services.beleg_anlegen(projekt=projekt, typ=BelegTyp.ANGEBOT)
        services.position_hinzufuegen(
            beleg=a, **leistung('10', 'Dach', '1', '1000'))
        fest(a)
        assert len(_gleichzeitig(*[lambda: services.beleg_umwandeln(
            beleg_id=a.pk, neuer_typ=BelegTyp.RECHNUNG)] * 2)) == 1

    def test_mengen_beim_festschreiben(self, projekt, dach):
        entwuerfe = [aus(dach).pk, aus(dach).pk]
        assert len(_gleichzeitig(*[
            lambda pk=pk: services.beleg_festschreiben(beleg_id=pk)
            for pk in entwuerfe])) == 1
