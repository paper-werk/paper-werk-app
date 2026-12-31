"""Zufällige Abrechnung mit Zuschlägen, neben gewöhnlichen Rechnungen und mit
neu geschriebenen Teilschlussrechnungen.

Jeder Abschlag und jede gewöhnliche Rechnung berechnet neu erbrachte Leistung,
ein Teil davon mit einem optionalen Zuschlag („Samstag“). Teilschluss- und
Schlussrechnung vervollständigen die beauftragte Menge. Invarianten:

* Vor dem Festschreiben einer (Teil-)Schlussrechnung gibt es weder einen
  Fehlbetrag noch die Meldung „mehr als erwartet“.
* Am Ende hat der Kunde jede erbrachte Leistung samt Zuschlägen genau einmal
  bezahlt.
"""

from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal as D

import pytest

from faktura import services
from faktura.models import (
    Abnahme,
    Abnahmeart,
    BelegTyp,
    Rechnungsart,
    Zeilenart,
)
from tests.ablaeufe import (
    STARTWERTE,
    TAG,
    Befund,
    Spiel,
    Welt,
    cent,
    netto,
    neues_projekt,
    zahlung_loesen,
)

pytestmark = pytest.mark.django_db


@dataclass
class Zuschlagswelt(Welt):
    vertrag: list = field(default_factory=list)
    nebenkosten: D = D('0')
    #: Erbrachte Menge je Auftragsposition (pk).
    erbracht: dict = field(default_factory=lambda: defaultdict(D))
    #: Netto der Leistung mit Zuschlag „Samstag“.
    samstag: D = D('0')
    #: „Erschwernis“ 10 % in jedem Abschlag auf das Dach: berechnete Menge und
    #: ob ein Teilbetrag darunter ist, der für die ganze Pauschale steht.
    erschwernis: bool = False
    dach_menge: D = D('0')
    dach_teilbetrag: bool = False
    #: Mit Teilschlussrechnung berechnete Auftragspositionen.
    abgenommen: set = field(default_factory=set)

    def beschreibung(self):
        return [f'{p.position} {p.menge.normalize():f} {p.einheit} zu '
                f'{p.einzelpreis}{" optional" if p.optional else ""}'
                for p in self.vertrag] + [
            f'Nebenkosten {self.nebenkosten}, Umlage '
            f'{self.projekt.umlage_prozent}, erbracht '
            f'{[str(m) for m in self.erbracht.values()]}, '
            f'Samstag auf {self.samstag}, Erschwernis {self.erschwernis} auf '
            f'{self.dach_menge} Dach, Teilbetrag {self.dach_teilbetrag}']

    def soll(self):
        leistung = sum((cent(self.erbracht[p.pk] * p.einzelpreis)
                        for p in self.vertrag), D('0'))
        dach = next(p for p in self.vertrag if p.position == '20')
        menge = D('1') if self.dach_teilbetrag else self.dach_menge
        umlage = self.projekt.umlage_prozent or D('0')
        return (leistung * (1 + (self.nebenkosten - umlage) / 100)
                + self.samstag / 2 + cent(menge * dach.einzelpreis) / 10)


def zuschlag(beleg, text, prozent, auf='', optional=False):
    services.position_hinzufuegen(
        beleg=beleg, bezeichnung=text, menge=D('1'), einheit='',
        einzelpreis=D('0'), steuersatz='19.00', zeilenart=Zeilenart.ZUSCHLAG,
        zuschlag_prozent=prozent, zuschlag_auf=auf, optional=optional)


def welt(z):
    projekt = neues_projekt()
    if z.random() < 0.3:
        projekt.umlage_prozent, projekt.umlage_bezeichnung = D('2'), 'Umlage'
        projekt.save()
    auftrag = services.beleg_anlegen(projekt=projekt, typ=BelegTyp.AUFTRAG)
    for nummer, text, einheit, menge, preis, optional in (
            ('10', 'Montage', 'HUR', z.choice((20, 40)), z.choice((50, 80)), 0),
            ('20', 'Dach', 'LS', 1, z.choice((5000, 9990)), 0),
            ('30', 'Putz', 'MTK', z.choice((60, 100)), '23.70', 0),
            ('40', 'Dachfenster', 'C62', 1, 700, 1)):
        services.position_hinzufuegen(
            beleg=auftrag, position=nummer, bezeichnung=text, menge=D(menge),
            einheit=einheit, einzelpreis=D(preis), steuersatz='19.00',
            optional=bool(optional))
    nebenkosten = z.choice((D('0'), D('3'), D('4.5')))
    if nebenkosten:
        zuschlag(auftrag, 'Nebenkosten', nebenkosten)
    if z.random() < 0.8:
        zuschlag(auftrag, 'Samstag', D('50'), '10', optional=True)
    erschwernis = z.random() < 0.4
    if erschwernis and z.random() < 0.5:
        zuschlag(auftrag, 'Erschwernis', D('10'), '20', optional=True)
    auftrag = services.beleg_festschreiben(beleg_id=auftrag.pk)
    return Zuschlagswelt(
        projekt=projekt, nebenkosten=nebenkosten, erschwernis=erschwernis,
        vertrag=list(auftrag.positionen.filter(
            zeilenart=Zeilenart.LEISTUNG).order_by('sortierung')))


def _neue_leistung(w, z, beleg, *, teilbetrag):
    """1 bis 3 Positionen mit neuer Leistung. Gibt den Text zurück."""
    texte, samstag = [], False
    # Mehr als beauftragt nur gelegentlich, und erst nach der ganzen Menge.
    # Nicht bei der Pauschale, weil ein Teilbetrag keine Menge nennt.
    moeglich = [p for p in w.vertrag if p.optional
                or w.erbracht[p.pk] < p.menge
                or p.einheit != 'LS' and z.random() < 0.15]
    if w.erschwernis and not teilbetrag:
        # Aus dem Auftrag berechnet, ist offen, ob der Zuschlag dort gilt.
        moeglich = [p for p in moeglich if p.position != '20']
    if not moeglich:
        raise services.FalscherStatus('keine offene Leistung')
    for p in z.sample(moeglich, min(len(moeglich), z.randint(1, 3))):
        offen = p.menge - w.erbracht[p.pk]
        anteil = z.choice((D('0.1'), D('0.25'), D('0.5')))
        menge = p.menge * anteil
        if not p.optional and 0 < offen < menge:
            menge = offen
        preis, zeile = p.einzelpreis, menge
        if (p.einheit == 'LS' and teilbetrag and offen > 0
                and z.random() < 0.5):
            # „1 psch, 2.000 von 10.000“
            zeile, preis = D('1'), cent(menge * p.einzelpreis)
        if p.optional:
            menge = zeile = D(z.randint(1, 2))
        services.position_hinzufuegen(
            beleg=beleg, position=p.position, bezeichnung=p.bezeichnung,
            menge=zeile, einheit=p.einheit, einzelpreis=preis,
            steuersatz=p.steuersatz, auftragsposition=p)
        w.erbracht[p.pk] += menge
        if p.position == '10' and z.random() < 0.5:
            samstag = True
            w.samstag += cent(menge * p.einzelpreis)
        texte.append(f'{p.bezeichnung} {menge.normalize():f}'
                     + (' als Teilbetrag' if zeile != menge else '')
                     + (' Samstag' if samstag and p.position == '10' else ''))
        if p.position == '20' and w.erschwernis:
            w.dach_menge += menge
            w.dach_teilbetrag |= zeile != menge
    if samstag:
        zuschlag(beleg, 'Samstag', D('50'), '10')
    if w.erschwernis and beleg.positionen.filter(
            bezeichnung='Dach').exists():
        zuschlag(beleg, 'Erschwernis', D('10'), '20')
    services.zuschlaege_ergaenzen(beleg)
    services.zuschlaege_nachrechnen(beleg)
    return ', '.join(texte)


def _bezahlen(z, beleg):
    offen = services.offener_betrag(beleg)
    betrag = {0: D('0'), 1: cent(offen / 2)}.get(z.randrange(6), offen)
    if betrag > 0:
        services.zahlung_verbuchen(beleg_id=beleg.pk, datum=TAG, betrag=betrag)
    return f', {betrag} von {offen} bezahlt'


def _rechnung(w, z, art):
    beleg = services.beleg_anlegen(
        projekt=w.projekt, typ=BelegTyp.RECHNUNG, rechnungsart=art,
        leistungsdatum=TAG, leistungsdatum_bis=TAG,
        steuerliches_leistungsdatum=(
            None if art == Rechnungsart.ABSCHLAG else TAG))
    text = _neue_leistung(w, z, beleg, teilbetrag=art == Rechnungsart.ABSCHLAG)
    beleg = w.festschreiben(beleg, mengen_bestaetigt=True)
    return f'{beleg.nummer}: {text}, netto {netto(beleg)}{_bezahlen(z, beleg)}'


def abschlag(w, z):
    return _rechnung(w, z, Rechnungsart.ABSCHLAG)


def gewoehnlich(w, z):
    return _rechnung(w, z, Rechnungsart.NORMAL)


def _vergleichen(w, beleg):
    p = services.schluss_pruefen(beleg)
    if p.sperren:
        if beleg.rechnungsart == Rechnungsart.TEILSCHLUSS:
            # Etwa die letzte offene Leistung, sie braucht die Gesamtabnahme.
            raise p.sperren[0]
        raise Befund(f'{beleg.rechnungsart} gesperrt: {p.sperren[0]}')
    if p.fehlbetrag:
        raise Befund(f'{beleg.rechnungsart} Fehlbetrag {p.fehlbetrag}: '
                     f'{p.vergleich.fehlend}')
    # Eine Option in mehreren Rechnungen wird immer genannt. Bei Mehrmenge
    # kann ein Abschlag vor einer gewöhnlichen Rechnung dieselbe Leistung sein.
    mehr = [f'Position {v.position} ' for v in w.vertrag
            if w.erbracht[v.pk] > v.menge]
    zuviel = [x for x in p.vergleich.zuviel if '(optional)' not in x.text
              and not any(m in x.text for m in mehr)]
    if zuviel:
        raise Befund(f'{beleg.rechnungsart} mehr als erwartet: {zuviel}')


def teilschluss(w, z):
    offen = [p for p in w.vertrag
             if p.pk not in w.abgenommen and not p.optional
             and p.offene_menge > 0]
    if not offen:
        return 'nichts offen'
    p = z.choice(offen)
    abnahme = Abnahme.objects.create(
        auftrag=p.beleg, art=Abnahmeart.TEIL, abgenommen_am=TAG)
    abnahme.positionen.add(p)
    beleg = services.rechnung_aus_abnahme(abnahme_id=abnahme.pk)
    _vergleichen(w, beleg)
    beleg = w.festschreiben(beleg, mengen_bestaetigt=True)
    w.abgenommen.add(p.pk)
    w.erbracht[p.pk] = max(w.erbracht[p.pk], p.menge)
    return (f'{beleg.nummer}: {p.bezeichnung}, netto {netto(beleg)}'
            f'{_bezahlen(z, beleg)}')


def neu_fassen(w, z):
    """Teilschluss- oder gewöhnliche Rechnung stornieren und neu schreiben,
    die Teilschlussrechnung auch neu aus der Abnahme."""
    feste = w.feste(Rechnungsart.TEILSCHLUSS, Rechnungsart.NORMAL)
    if not feste:
        return 'keine Rechnung'
    alt = z.choice(feste)
    for zuordnung in alt.zahlungszuordnungen.all():
        zahlung_loesen(zuordnung)
    _, neu = services.rechnung_korrigieren(beleg_id=alt.pk)
    text = f'{alt.rechnungsart} {alt.nummer}'
    if alt.rechnungsart == Rechnungsart.TEILSCHLUSS:
        if z.random() < 0.5:
            neu.delete()
            neu = services.rechnung_aus_abnahme(abnahme_id=alt.abnahme_id)
            text += ' neu aus der Abnahme'
            if services.schluss_pruefen(neu).fehlbetrag:
                # Nach einer gewöhnlichen Rechnung über dieselbe Position
                # schlägt die Abnahme nur die offene Menge vor.
                raise services.FalscherStatus('Fehlbetrag genannt')
        else:
            services.abschlaege_absetzen(beleg_id=neu.pk)
        _vergleichen(w, neu)
    neu = w.festschreiben(neu, mengen_bestaetigt=True)
    return f'{text}, jetzt {neu.nummer}, netto {netto(neu)}'


def abschluss(w, z):
    abnahme = Abnahme.objects.create(
        auftrag=w.vertrag[0].beleg, art=Abnahmeart.GESAMT, abgenommen_am=TAG)
    beleg = services.rechnung_aus_abnahme(abnahme_id=abnahme.pk)
    offene = services.offene_auftragspositionen(beleg)
    mengen = {o.position.pk: o.offen for o in offene
              if o.offen > 0 and not o.position.optional}
    if mengen:
        services.auftragsleistung_uebernehmen(
            beleg_id=beleg.pk, mengen=mengen,
            stand=services.auftragsleistung_stand(offene))
    beleg.refresh_from_db()
    if not beleg.positionen.filter(ist_abzug=False).exists():
        beleg.delete()
    else:
        w.protokoll.append('Schlussrechnung: ' + '; '.join(
            f'{p.menge.normalize():f} x {p.einzelpreis} {p.bezeichnung}'
            for p in beleg.positionen.order_by('sortierung')))
        _vergleichen(w, beleg)
        beleg = w.festschreiben(beleg, mengen_bestaetigt=True)
    for p in w.vertrag:
        if not p.optional:
            w.erbracht[p.pk] = max(w.erbracht[p.pk], p.menge)
    w.alles_bezahlen()
    w.bezahlt_pruefen(w.soll(), summanden=len(w.vertrag) + 3)


SPIEL = Spiel(welt=welt, abschluss=abschluss, schrittzahl=(2, 9), schritte={
    abschlag: 6, gewoehnlich: 2, teilschluss: 2, neu_fassen: 2})


@pytest.mark.parametrize('startwert', STARTWERTE)
def test_ablauf(startwert):
    SPIEL.pruefen(startwert)
