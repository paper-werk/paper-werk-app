"""Zweiter Rechenweg für Schluss- und Teilschlussrechnung (R-228).

Grundlage ist die Zahlung statt der Abzugszeile: Bezahlte Abschläge,
Teilschlussrechnungen und Schlussrechnung ergeben zusammen die gesamte
Leistung. Von der Leistung dieser Rechnung geht also ab, was auf die
abgerechneten Abschläge bezahlt und noch in keiner früheren Rechnung
abgesetzt ist.

Importiert nichts aus ``abschlaege.py``, damit ein Fehler dort nicht auf
beiden Wegen auftritt. Gemeinsam sind nur Rundung und Belegsumme.
"""

from dataclasses import dataclass
from decimal import Decimal

from core import rechnen

from ..models import (
    Abnahme,
    Abnahmeart,
    Beleg,
    Belegposition,
    BelegStatus,
    BelegTyp,
    Rechnungsart,
    Zeilenart,
)
from .summen import _summen

NULL = Decimal('0')


@dataclass(frozen=True)
class Gegenprobe:
    """Ergebnis, brutto."""

    erwartet: Decimal
    rechnung: Decimal
    #: Ein Cent je beteiligter Abzugszeile, weil dort einzeln gerundet wird.
    toleranz: Decimal

    @property
    def stimmt(self) -> bool:
        return abs(self.erwartet - self.rechnung) <= self.toleranz


def _netto(position) -> Decimal:
    return position.menge * position.einzelpreis


def _trifft(zuschlag, position) -> bool:
    nummern = [n.strip() for n in zuschlag.zuschlag_auf.split(',')]
    return any(not n or position.position == n
               or position.position.startswith(f'{n}.') for n in nummern)


def _gewicht(position, zuschlaege) -> Decimal:
    """Brutto der Leistung samt ihren Zuschlägen, ungerundet."""
    netto = _netto(position)
    return netto * (1 + position.steuersatz_dezimal / 100) + sum(
        (netto * z.zuschlag_prozent / 100 * (1 + z.steuersatz_dezimal / 100)
         for z in zuschlaege if _trifft(z, position)), NULL)


def _ohne_zuschlag_abgesetzt(absetzungen, leistungen, zuschlaege) -> bool:
    """Ob eine frühere Rechnung eine Leistung ohne ihren Zuschlag abgesetzt
    hat (Bestand); der Rest verteilt sich dann nicht nach den Gewichten."""
    for pk, position in leistungen.items():
        zeilen = [z for z in absetzungen
                  if z.abgesetzte_position_id == pk and not z.ist_abschlagsrest]
        if (zeilen and any(_trifft(z, position) for z in zuschlaege)
                and -_summen(zeilen).netto == _summen([position]).netto):
            return True
    return False


def gegenprobe_rechnen(rechnung: Beleg) -> Gegenprobe | None:
    """Vergleicht die Rechnung mit Leistung minus Zahlungen; ``None``, wenn
    der Bestand keinen eindeutigen Sollbetrag ergibt."""
    positionen = list(Belegposition.objects.filter(beleg=rechnung))
    betrag = _summen(positionen).brutto
    leistung = _summen([p for p in positionen if not p.ist_abzug]).brutto
    # Von Hand eingetragene Abzüge ohne Verweis gelten, wie sie sind.
    von_hand = [p for p in positionen
                if p.ist_abzug and not p.abgesetzte_position_id]
    erwartet = leistung + _summen(von_hand).brutto
    zeilen = len(positionen)
    if not rechnung.projekt_id:
        return Gegenprobe(erwartet, betrag, rechnen.CENT)

    lebend = Belegposition.objects.filter(
        beleg__projekt=rechnung.projekt_id, beleg__typ=BelegTyp.RECHNUNG,
        ist_abzug=True)
    texte = list(lebend.filter(abgesetzte_position=None)
                 .exclude(beleg__status=BelegStatus.STORNIERT)
                 .values_list('bezeichnung', flat=True))
    # Negative Leistungspositionen, weil die Maske keine Abzugszeilen kennt.
    # Im Abschlag mindern sie nur diesen.
    minderungen = list(Belegposition.objects.filter(
        beleg__projekt=rechnung.projekt_id, beleg__typ=BelegTyp.RECHNUNG,
        beleg__rechnungsart__in=Rechnungsart.endgueltige(),
        zeilenart=Zeilenart.LEISTUNG, ist_abzug=False, einzelpreis__lt=0,
        auftragsposition=None)
        .exclude(beleg__status=BelegStatus.STORNIERT))
    in_teilabnahme = set(Abnahme.objects.filter(
        auftrag__projekt=rechnung.projekt_id, art=Abnahmeart.TEIL)
        .exclude(positionen=None)
        .exclude(rechnungen__status=BelegStatus.FESTGESCHRIEBEN)
        .values_list('positionen', flat=True))
    eigene_teilleistung = (
        set(rechnung.abnahme.positionen.values_list('pk', flat=True))
        if rechnung.rechnungsart == Rechnungsart.TEILSCHLUSS
        and rechnung.abnahme_id else None)

    abschlaege = Beleg.objects.filter(
        projekt=rechnung.projekt_id, typ=BelegTyp.RECHNUNG,
        rechnungsart=Rechnungsart.ABSCHLAG,
        status=BelegStatus.FESTGESCHRIEBEN,
    ).prefetch_related('positionen', 'zahlungszuordnungen')
    for abschlag in abschlaege:
        bezahlt = sum((z.betrag + z.skonto
                       for z in abschlag.zahlungszuordnungen.all()), NULL)
        gemindert = -sum((_netto(p) for p in minderungen
                          if abschlag.nummer in p.bezeichnung), NULL)
        gestellt = _summen(abschlag.positionen.all())
        anteil = bezahlt / gestellt.brutto if bezahlt and gestellt.brutto else 1
        if (any(abschlag.nummer in text for text in texte)
                # Ein Euro für gerundete Beträge; darunter eine Minderung.
                or gemindert > 0
                and gemindert >= gestellt.netto * anteil - 1):
            continue
        leistungen = {p.pk: p for p in abschlag.positionen.all()
                      if p.zeilenart == Zeilenart.LEISTUNG and not p.ist_abzug}
        zuschlaege = [p for p in abschlag.positionen.all()
                      if p.zeilenart == Zeilenart.ZUSCHLAG]
        frueher = list(lebend.filter(
            abgesetzte_position__beleg=abschlag,
            beleg__status=BelegStatus.FESTGESCHRIEBEN)
            .exclude(beleg=rechnung))
        erledigt = {z.abgesetzte_position_id for z in frueher
                    if not z.ist_abschlagsrest}
        offen = [p for pk, p in leistungen.items() if pk not in erledigt]
        if eigene_teilleistung is None:
            hier = [p for p in offen
                    if p.auftragsposition_id not in in_teilabnahme]
        else:
            hier = [p for p in offen
                    if p.auftragsposition_id in eigene_teilleistung]
        verwiesen = any(p.abgesetzte_position_id in
                        {q.pk for q in abschlag.positionen.all()}
                        for p in positionen if p.abgesetzte_position_id)
        if not hier and not verwiesen:
            continue
        if ((eigene_teilleistung is not None or len(hier) < len(offen))
                and _ohne_zuschlag_abgesetzt(frueher, leistungen, zuschlaege)):
            return None

        uebrig = bezahlt + _summen(frueher).brutto
        if hier and len(hier) < len(offen):
            gesamt = sum((_gewicht(p, zuschlaege) for p in offen), NULL)
            if not gesamt:
                return None
            uebrig = uebrig * sum((_gewicht(p, zuschlaege) for p in hier),
                                  NULL) / gesamt
        erwartet -= uebrig
        zeilen += len(frueher)

    return Gegenprobe(rechnen.auf_cent(erwartet), betrag,
                      rechnen.CENT * (zeilen + 1))
