"""Kalkulation einer Position: Rechenregeln R-200 bis R-206, R-208 und R-209,
Übernahme des Einheitspreises, Vorlagen und Kopien.

``kalkulation_berechnen`` ist die einzige Stelle der Rechenregeln und liest
keine Datenbank, damit die Maske ungespeicherte Eingaben mit denselben Regeln
rechnet.
"""

from collections.abc import Iterable
from dataclasses import dataclass, field
from decimal import Decimal

from django.db import transaction

from core import rechnen
from core.optimistic_locking import version_erhoehen

from ..models import (
    Abschnitt,
    Beleg,
    Belegposition,
    Bezug,
    Kalkulationsvorlage,
    Kalkulationszeile,
    Katalogposition,
    Positionskalkulation,
    Vorlagenzeile,
    Zeilenart,
)
from ..models import einheit as einheit_tabelle
from ..models.kalkulation import (
    MIT_KALKULATION,
    KalkulationBasis,
    KalkulationszeileBasis,
)
from ..models.stammdaten import Firma
from .fehler import FalscherStatus, UngueltigerBetrag
from .zuschlaege import zuschlaege_nachrechnen

#: Rundungsstufen: Menge wie ``MengenFeld``, Preis und Betrag wie
#: ``KalkulationszeileBasis.preis``.
MENGE = Decimal('0.000001')
BETRAG = Decimal('0.0001')

HUNDERT = Decimal('100')

#: Kleinster Preis, der nicht mehr in ``Belegposition.einzelpreis`` passt.
PREIS_GRENZE = Decimal('1e10')

#: Felder, die beim Übernehmen und Kopieren gleich bleiben.
ZUSCHLAGSFELDER = tuple(f'zuschlag_{a}' for a in Abschnitt.values)
ZEILENFELDER = tuple(
    f.name for f in KalkulationszeileBasis._meta.local_fields)


@dataclass(frozen=True)
class Zeilenwerte:
    menge: Decimal
    """Ansatzmenge mit Verschnitt (R-200)."""
    preis: Decimal
    """Preis mit Zuschlag (R-201)."""
    betrag: Decimal
    """Betrag je Einheit der Position (R-202)."""


@dataclass(frozen=True)
class Kalkulationswerte:
    zeilen: list[Zeilenwerte]
    je_abschnitt: dict[str, Decimal]
    summe: Decimal = field(default=Decimal('0'))

    @property
    def einheitspreis(self) -> Decimal | None:
        """R-204. ``None`` ohne Zeilen, damit eine leere Kalkulation den
        Preis der Position nicht auf 0 setzt."""
        return rechnen.auf_cent(self.summe) if self.zeilen else None

    def abweichung(self, einzelpreis: Decimal) -> Decimal:
        """Preis der Position minus kalkulierter Preis (R-205); 0 ohne
        Zeilen."""
        preis = self.einheitspreis
        return Decimal('0.00') if preis is None else einzelpreis - preis


def _ansatzmenge(zeile: KalkulationszeileBasis) -> Decimal:
    """R-200."""
    return rechnen.auf_stufe(
        zeile.menge * (HUNDERT + zeile.verschnitt) / HUNDERT, MENGE)


def zeilenwerte(zeile: KalkulationszeileBasis, *, zuschlag: Decimal | None,
                kalkulierte_menge: Decimal) -> Zeilenwerte:
    """R-200 bis R-202 für eine Zeile. ``zuschlag`` ist der des Abschnitts;
    ``None`` rechnet ohne jeden Zuschlag (R-206)."""
    if zuschlag is None:
        zuschlag = Decimal('0')
    elif zeile.zuschlag is not None:
        zuschlag = zeile.zuschlag
    menge = _ansatzmenge(zeile)
    preis = rechnen.auf_stufe(
        zeile.preis * (HUNDERT + zuschlag) / HUNDERT, BETRAG)
    betrag = menge * preis
    if zeile.bezug == Bezug.GESAMT:
        betrag /= kalkulierte_menge
    return Zeilenwerte(menge=menge, preis=preis,
                       betrag=rechnen.auf_stufe(betrag, BETRAG))


def kalkulation_berechnen(
        kopf: KalkulationBasis, zeilen: Iterable[KalkulationszeileBasis],
        kalkulierte_menge: Decimal) -> Kalkulationswerte:
    """Beträge und Summen (R-200 bis R-204), ohne Datenbankzugriff.

    Summiert werden die gerundeten Beträge (R-203), damit die angezeigten
    Zeilen die angezeigte Summe ergeben.
    """
    werte = []
    je_abschnitt = dict.fromkeys(Abschnitt.values, Decimal('0.0000'))
    for zeile in zeilen:
        wert = zeilenwerte(zeile, zuschlag=kopf.zuschlag(zeile.abschnitt),
                           kalkulierte_menge=kalkulierte_menge)
        werte.append(wert)
        je_abschnitt[zeile.abschnitt] += wert.betrag
    return Kalkulationswerte(zeilen=werte, je_abschnitt=je_abschnitt,
                             summe=sum(je_abschnitt.values(), Decimal('0')))


def kalkulationswerte(kalkulation: Positionskalkulation) -> Kalkulationswerte:
    """``kalkulation_berechnen`` für die gespeicherte Kalkulation."""
    return kalkulation_berechnen(
        kalkulation, kalkulation.zeilen.all(), kalkulation.menge)


def kalkulationsabweichung(kalkulation: Positionskalkulation) -> Decimal:
    """R-205 für die gespeicherte Kalkulation."""
    return kalkulationswerte(kalkulation).abweichung(
        kalkulation.position.einzelpreis)


@dataclass(frozen=True)
class Sollwerte:
    """Geplanter Aufwand einer Position für ihre ganze Menge."""

    minuten: int | None
    """Arbeitszeit (R-208); ``None`` ohne Lohnzeile in Stunden."""
    einkauf: Decimal | None
    """Einkauf von Material und Fremdleistung (R-209); ``None`` ohne solche
    Zeilen."""
    kalkulation_id: int | None = None


def einkauf_je_einheit(zeilen: Iterable[KalkulationszeileBasis],
                       kalkulierte_menge: Decimal) -> Decimal:
    """Material und Fremdleistung je Einheit der Position ohne Zuschlag
    (R-206)."""
    return sum((zeilenwerte(zeile, zuschlag=None,
                            kalkulierte_menge=kalkulierte_menge).betrag
                for zeile in zeilen if zeile.abschnitt != Abschnitt.LOHN),
               Decimal('0.0000'))


def sollwerte_berechnen(kalkulation: Positionskalkulation,
                        zeilen: Iterable[KalkulationszeileBasis],
                        menge: Decimal) -> Sollwerte:
    """R-208 und R-209 für ``menge`` Einheiten der Position, ohne
    Datenbankzugriff.

    Stunden werden erst in der Summe gerundet, auf ganze Minuten, weil sie
    mit erfassten Minuten verglichen werden.
    """
    zeilen = list(zeilen)
    lohn = [z for z in zeilen if z.abschnitt == Abschnitt.LOHN
            and z.einheit == einheit_tabelle.STUNDE]
    stunden = sum((_ansatzmenge(z) * menge
                   / (kalkulation.menge if z.bezug == Bezug.GESAMT else 1)
                   for z in lohn), Decimal('0'))
    mit_einkauf = any(z.abschnitt != Abschnitt.LOHN for z in zeilen)
    return Sollwerte(
        minuten=int(rechnen.auf_stufe(stunden * 60, Decimal('1')))
        if lohn else None,
        einkauf=rechnen.auf_cent(
            einkauf_je_einheit(zeilen, kalkulation.menge) * menge)
        if mit_einkauf else None,
        kalkulation_id=kalkulation.pk)


def sollwerte(positionen: Iterable[Belegposition], *,
              mengen: dict[int, Decimal] | None = None
              ) -> dict[int, Sollwerte]:
    """Sollwerte je Positions-ID, zwei Abfragen für alle Positionen.

    ``mengen`` je Positions-ID ersetzt die Menge der Position, etwa durch die
    abgerechnete. Positionen mit Menge 0 (optional) und Positionen ohne
    geplante Stunden und geplanten Einkauf fehlen im Ergebnis.
    """
    mengen = {p.pk: menge for p in positionen
              if (menge := (mengen or {}).get(p.pk, p.menge))}
    ergebnis = {}
    for kalkulation in (Positionskalkulation.objects
                        .filter(position_id__in=list(mengen))
                        .prefetch_related('zeilen')):
        soll = sollwerte_berechnen(kalkulation, kalkulation.zeilen.all(),
                                   mengen[kalkulation.position_id])
        if soll.minuten is not None or soll.einkauf is not None:
            ergebnis[kalkulation.position_id] = soll
    return ergebnis


def kalkulationsmenge(position: Belegposition) -> Decimal:
    """Vorgabe der kalkulierten Menge. Eine optionale Position darf Menge 0
    haben; gerechnet wird dann für 1."""
    return position.menge if position.menge > 0 else Decimal('1')


def aufschlag_vorgabe() -> Decimal:
    """Standardaufschlag der Firma, Vorgabe für Material und
    Fremdleistung."""
    firma = Firma.objects.first()
    return (firma.aufschlag_vorgabe if firma else None) or Decimal('0')


def neue_kalkulation(position: Belegposition) -> Positionskalkulation:
    """Ungespeicherte Kalkulation mit den Vorgaben für Menge und Zuschläge.

    :raises FalscherStatus: an Titel, Text, Zuschlag und Belegarten ohne
        Kalkulation
    """
    if (position.zeilenart != Zeilenart.LEISTUNG
            or position.beleg.typ not in MIT_KALKULATION):
        raise FalscherStatus('Kalkulieren lassen sich nur Leistungen in '
                             'Angebot und Auftrag.')
    aufschlag = aufschlag_vorgabe()
    return Positionskalkulation(
        position=position, menge=kalkulationsmenge(position),
        zuschlag_material=aufschlag, zuschlag_fremdleistung=aufschlag)


@transaction.atomic
def kalkulationspreis_uebernehmen(
        kalkulation: Positionskalkulation) -> Decimal | None:
    """Schreibt den Einheitspreis (R-204) in die Position und rechnet die
    Zuschläge des Belegs nach. Ohne Zeilen bleibt der Preis; Rückgabe ist
    der geschriebene Preis.

    Aufgerufen nach jedem Sichern der Kalkulation. Ein von Hand geänderter
    Preis der Position wird dabei überschrieben.

    :raises UngueltigerBetrag: wenn der Preis nicht in das Feld der Position
        passt
    """
    # Sperrt den Beleg, weil Zuschläge aus allen Positionen entstehen.
    beleg = Beleg.objects.select_for_update().get(
        pk=kalkulation.position.beleg_id)
    preis = kalkulationswerte(kalkulation).einheitspreis
    if preis is None:
        return None
    if preis >= PREIS_GRENZE:
        raise UngueltigerBetrag('Der Einheitspreis ist zu groß.')
    position = Belegposition.objects.get(pk=kalkulation.position_id)
    if position.einzelpreis != preis:
        position.einzelpreis = preis
        position.save(update_fields=['einzelpreis'])
        kalkulation.position.einzelpreis = preis
    zuschlaege_nachrechnen(beleg)
    return preis


def zeile_aus_katalog(artikel: Katalogposition, abschnitt: str) -> dict:
    """Werte einer Zeile aus einer Katalogposition.

    Mit Einkaufspreis gilt der Zuschlag des Abschnitts. Ohne ihn steht der
    Verkaufspreis in der Zeile, der den Aufschlag schon enthält; der
    Zuschlag ist dann 0. Ausgenommen Löhne: Der Stundensatz ist
    Kalkulationsgrundlage, der Abschnittszuschlag (Vorgabe 0) gilt.
    """
    mit_einkauf = artikel.einkaufspreis is not None
    preis = artikel.einkaufspreis if mit_einkauf else artikel.einzelpreis
    ohne_zuschlag = not mit_einkauf and abschnitt != Abschnitt.LOHN
    return {
        'katalogposition': artikel,
        'bezeichnung': artikel.bezeichnung,
        'einheit': artikel.einheit,
        'preis': preis if preis is not None else Decimal('0'),
        'preis_ansatz': '',
        'zuschlag': Decimal('0') if ohne_zuschlag else None,
        'bezug': Bezug.vorgabe(abschnitt),
    }


def _zeilen_kopieren(quelle, ziel) -> None:
    """Kopiert Zuschläge und Zeilen zwischen Vorlage und Kalkulation."""
    for name in ZUSCHLAGSFELDER:
        setattr(ziel, name, getattr(quelle, name))
    ziel.save()
    modell, kopf = (
        (Vorlagenzeile, 'vorlage') if isinstance(ziel, Kalkulationsvorlage)
        else (Kalkulationszeile, 'kalkulation'))
    modell.objects.bulk_create([
        modell(**{kopf: ziel},
               **{name: getattr(zeile, name) for name in ZEILENFELDER})
        for zeile in quelle.zeilen.select_related('katalogposition')])


@transaction.atomic
def vorlage_anlegen(kalkulation: Positionskalkulation) -> Kalkulationsvorlage:
    """Vorlage mit Zuschlägen und Zeilen der Kalkulation.

    Name ist die Bezeichnung der Position, bei Gleichheit mit laufender
    Nummer. Zeilen mit Bezug „gesamt“ behalten ihre Menge; sie gilt für die
    kalkulierte Menge und ist beim Übernehmen anzupassen.

    :raises FalscherStatus: wenn die Kalkulation keine Zeilen hat
    """
    if not kalkulation.zeilen.exists():
        raise FalscherStatus('Die Kalkulation hat keine Zeilen.')
    position = kalkulation.position
    vorlage = Kalkulationsvorlage(
        name=_freier_name(position.bezeichnung), einheit=position.einheit)
    _zeilen_kopieren(kalkulation, vorlage)
    return vorlage


def _freier_name(wunsch: str) -> str:
    laenge = Kalkulationsvorlage._meta.get_field('name').max_length
    name, nummer = wunsch[:laenge], 1
    while Kalkulationsvorlage.objects.filter(name=name).exists():
        nummer += 1
        zusatz = f' ({nummer})'
        name = wunsch[:laenge - len(zusatz)] + zusatz
    return name


@transaction.atomic
def vorlage_uebernehmen(kalkulation: Positionskalkulation,
                        vorlage: Kalkulationsvorlage) -> None:
    """Kopiert Zuschläge und Zeilen der Vorlage in eine leere Kalkulation
    und übernimmt den Preis.

    :raises FalscherStatus: wenn die Kalkulation schon Zeilen hat
    """
    if kalkulation.zeilen.exists():
        raise FalscherStatus('Die Kalkulation hat schon Zeilen.')
    kalkulation.vorlage_name = vorlage.name
    _zeilen_kopieren(vorlage, kalkulation)
    kalkulationspreis_uebernehmen(kalkulation)


def kalkulationen_kopieren(original: Beleg, kopie: Beleg) -> int:
    """Kopiert die Kalkulationen auf die Positionen gleicher Nummer, wenn
    das Ziel Angebot oder Auftrag ist; Rückgabe ist ihre Anzahl.

    Der Preis bleibt der kopierte: Ein von Hand gesetzter Angebotspreis geht
    in den Auftrag über, die Abweichung (R-205) bleibt sichtbar.
    """
    if kopie.typ not in MIT_KALKULATION:
        return 0
    ziele = {p.position: p for p in Belegposition.objects.filter(beleg=kopie)}
    anzahl = 0
    for quelle in Positionskalkulation.objects.filter(
            position__beleg=original).select_related('position'):
        ziel = ziele.get(quelle.position.position)
        if ziel is None:
            continue
        neu = Positionskalkulation(
            position=ziel, menge=quelle.menge,
            vorlage_name=quelle.vorlage_name)
        _zeilen_kopieren(quelle, neu)
        anzahl += 1
    if anzahl:
        version_erhoehen(Beleg, kopie.pk)
    return anzahl
