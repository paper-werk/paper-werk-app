"""Leistung aus dem Auftrag in die Schluss- und Teilschlussrechnung
übernehmen.

Aus Abschlägen übernimmt die Schlussrechnung nur, was dort als Leistung steht
(``abschlaege_absetzen``). Nach einem pauschalen Abschlag fehlt die Leistung;
von Hand eingetragen hat sie keinen Bezug zum Auftrag, und
``auftragsvergleich`` meldet sie als Fehlbetrag. Nicht automatisch
übernommen, weil die erbrachte Leistung vom Auftrag abweichen kann: Der
Benutzer wählt Positionen und Mengen.
"""

from dataclasses import dataclass
from decimal import Decimal

from django.db import transaction
from django.db.models import F, Q, Sum

from .. import formate
from ..models import (
    Beleg,
    Belegposition,
    BelegStatus,
    BelegTyp,
    Rechnungsart,
    Zeilenart,
)
from .abschlaege import (
    ABSETZENDE,
    anrechenbare_abschlagspositionen,
    schlussrechnung_zu,
)
from .anlegen import (
    anfuegen_oder_kumulieren,
    titel_ergaenzen,
    zuschlaege_ergaenzen,
)
from .fehler import (
    AbschlagNichtAbgesetzt,
    FalscherStatus,
    StandVeraltet,
    UngueltigerBetrag,
)
from .festschreiben import abgerechnete_mengen
from .summen import positionssumme
from .vollstaendigkeit import (
    auftragspositionen_zu,
    gleiche_ohne_bezug,
    nicht_abgesetzt,
)

NULL = Decimal('0')


@dataclass(frozen=True)
class OffeneAuftragsposition:
    position: Belegposition
    #: In früheren Rechnungen und in diesem Entwurf, ohne Abschläge.
    berechnet: Decimal
    #: Wo die Leistung schon steht, ohne dass ``berechnet`` sie zählt: andere
    #: Entwürfe, Zeilen ohne Bezug zum Auftrag oder in anderer Einheit.
    hinweise: tuple[str, ...] = ()

    @property
    def offen(self) -> Decimal:
        return self.position.menge - self.berechnet


def nimmt_auftragsleistung_auf(rechnung: Beleg) -> bool:
    return (rechnung.typ == BelegTyp.RECHNUNG
            and rechnung.rechnungsart in ABSETZENDE
            and rechnung.ist_aenderbar and rechnung.projekt_id is not None)


def offene_auftragspositionen(rechnung: Beleg) -> list[OffeneAuftragsposition]:
    """Leistungen des Auftrags mit Nachträgen, die weder abgerechnet sind noch
    in dieser Rechnung stehen, auch optionale. Bei der Teilschlussrechnung nur
    die der Teilabnahme.

    Ohne Positionen aus einem Abschlag, den diese Rechnung nicht absetzt, weil
    ihn eine Teilschlussrechnung absetzen muss. Würde die Teilabnahme
    gelöscht, trüge „Abschläge absetzen“ die Leistung ein zweites Mal ein.
    """
    if not nimmt_auftragsleistung_auf(rechnung):
        return []
    positionen = list(auftragspositionen_zu(rechnung).filter(
        zeilenart=Zeilenart.LEISTUNG))
    schlussgerechnet = {
        b for b in {p.beleg for p in positionen}
        if schlussrechnung_zu(b) is not None}
    im_abschlag = {p.auftragsposition_id for p in nicht_abgesetzt(
        rechnung.projekt_id, rechnung)}
    positionen = [p for p in positionen if p.beleg not in schlussgerechnet
                  and p.pk not in im_abschlag]
    frueher = abgerechnete_mengen(positionen)
    hier = {
        (z['auftragsposition'], z['einheit']): z['menge']
        for z in rechnung.positionen
        .filter(auftragsposition__isnull=False, ist_abzug=False)
        .values('auftragsposition', 'einheit').annotate(menge=Sum('menge'))
        .order_by()}
    von_hand: dict[str, str] = {}
    for zeile in rechnung.positionen.filter(
            auftragsposition=None, ist_abzug=False,
            zeilenart=Zeilenart.LEISTUNG):
        von_hand.setdefault(zeile.bezeichnung.strip().casefold(),
                            zeile.position)
    frueher_ohne_bezug = gleiche_ohne_bezug(rechnung)
    andere_einheit: dict[int, list[Belegposition]] = {}
    for zeile in (Belegposition.objects
                  .filter(Q(beleg=rechnung)
                          | Q(beleg__status=BelegStatus.FESTGESCHRIEBEN,
                              beleg__rechnungsart__in=Rechnungsart
                              .endgueltige()),
                          beleg__typ=BelegTyp.RECHNUNG,
                          auftragsposition__in=positionen, ist_abzug=False)
                  .exclude(einheit=F('auftragsposition__einheit'))
                  .select_related('beleg').order_by('beleg__pk')):
        andere_einheit.setdefault(zeile.auftragsposition_id, []).append(zeile)
    entwuerfe: dict[int, list[Beleg]] = {}
    for zeile in (Belegposition.objects
                  .filter(auftragsposition__in=positionen, ist_abzug=False,
                          beleg__typ=BelegTyp.RECHNUNG,
                          beleg__status=BelegStatus.ENTWURF)
                  .exclude(beleg=rechnung).select_related('beleg')
                  .order_by('beleg')):
        entwuerfe.setdefault(zeile.auftragsposition_id, []).append(zeile.beleg)

    ergebnis = []
    for p in positionen:
        berechnet = (frueher.get(p.pk, NULL)
                     + hier.get((p.pk, p.einheit), NULL))
        nur_preis = p.optional and not p.menge
        if berechnet >= p.menge and not (nur_preis and not berechnet):
            continue
        hinweise = [f'Steht in {e}'
                    for e in dict.fromkeys(entwuerfe.get(p.pk, []))]
        if nummer := von_hand.get(p.bezeichnung.strip().casefold()):
            hinweise.append(f'Steht hier schon als Position {nummer}')
        hinweise += [
            f'In {b} berechnet, ohne Bezug zum Auftrag'
            for b in frueher_ohne_bezug.get(
                p.bezeichnung.strip().casefold(), [])]
        hinweise += [
            f'{formate.menge(z.menge)} {z.einheit_anzeige} für '
            f'{formate.euro(positionssumme(menge=z.menge, einzelpreis=z.einzelpreis))} '
            f'netto schon in '
            f'{"dieser Rechnung" if z.beleg_id == rechnung.pk else z.beleg}'
            for z in andere_einheit.get(p.pk, [])]
        ergebnis.append(OffeneAuftragsposition(p, berechnet, tuple(hinweise)))
    return ergebnis


def auftragsleistung_stand(offene: list[OffeneAuftragsposition]) -> str:
    """Kennung der angebotenen Positionen und Mengen."""
    return ','.join(f'{o.position.pk}:{o.offen.normalize():f}' for o in offene)


@transaction.atomic
def auftragsleistung_uebernehmen(*, beleg_id: int, mengen: dict[int, Decimal],
                                 stand: str) -> list[Belegposition]:
    """Trägt die Mengen (Schlüssel: Auftragsposition) zum Preis des Auftrags
    ein, mit Bezug auf die Position, und ergänzt Titel, Zuschläge und Umlage.
    Eine schon vorhandene Zeile derselben Position wird erhöht.

    ``stand`` ist ``auftragsleistung_stand`` beim Anzeigen. Weicht er ab, wird
    nichts übernommen, damit ein doppelt gesendetes Formular die Leistung
    nicht zweimal einträgt.
    """
    rechnung = Beleg.objects.select_for_update().get(pk=beleg_id)
    if not nimmt_auftragsleistung_auf(rechnung):
        raise FalscherStatus(
            f'{rechnung} nimmt keine Leistung aus dem Auftrag auf; möglich '
            f'ist das nur im Entwurf einer Schluss- oder Teilschlussrechnung '
            f'mit Projekt.')
    pruefe_abschlaege_uebernommen(rechnung)
    offene = offene_auftragspositionen(rechnung)
    nach_id = {o.position.pk: o.position for o in offene}
    if (auftragsleistung_stand(offene) != stand
            or not mengen.keys() <= nach_id.keys()):
        raise StandVeraltet(
            'Die offene Leistung hat sich inzwischen geändert. Auswahl prüfen.')
    if any(menge <= 0 for menge in mengen.values()):
        raise UngueltigerBetrag('Die Menge muss größer als 0 sein.')

    abnahme = rechnung.abnahme
    angelegt = [
        anfuegen_oder_kumulieren(
            rechnung, kumulierbar=True, auftragsposition=p,
            bezeichnung=p.bezeichnung, langtext=p.langtext, menge=mengen[pk],
            einheit=p.einheit, einzelpreis=p.einzelpreis,
            steuersatz=p.steuersatz, fremdschluessel=p.fremdschluessel,
            lieferant=p.lieferant,
            leistung_von=abnahme.leistungsbeginn if abnahme else None,
            leistung_bis=abnahme.leistungsende if abnahme else None)
        for pk, p in nach_id.items() if pk in mengen]
    titel_ergaenzen(rechnung)
    zuschlaege_ergaenzen(rechnung)
    return angelegt


def pruefe_abschlaege_uebernommen(rechnung: Beleg) -> None:
    """Erst die Leistung aus den Abschlägen: „Abschläge absetzen“ danach trüge
    sie zusätzlich ein."""
    if anrechenbare_abschlagspositionen(rechnung):
        raise AbschlagNichtAbgesetzt('Zuerst „Abschläge absetzen“ ausführen.')
