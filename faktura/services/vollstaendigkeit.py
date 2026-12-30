"""Vollständigkeit der Abrechnung gegen Aufträge und Abschläge (R-229).

Die Gegenprobe (``gegenprobe.py``) rechnet mit der Leistung, die in der
Rechnung steht. Hier wird geprüft, ob das alles ist: jeder Abschlag
abgesetzt, jede Leistung aus Auftrag und Abschlägen enthalten, die Zuschläge
wie im Auftrag.

Liest Aufträge und Abschläge selbst und verwendet die Auswahl aus
``abschlaege.py`` nicht, weil sich eine Lücke dort sonst wiederholte.
"""

import re
from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal

from django.db.models import Q

from core import erweiterungen, rechnen

from ..models import (
    Abnahme,
    Abnahmeart,
    Abzugsgrundlage,
    Beleg,
    Belegposition,
    BelegStatus,
    BelegTyp,
    Rechnungsart,
    Zeilenart,
)
from .abschlaege import (
    hat_leistungsbezug,
    schlussrechnung_zu,
    von_hand_abgesetzt,
    weitere_auftraege,
)
from .fehler import FalscherStatus, ProjektFehlt, RechnungWiderspruechlich
from .summen import positionssumme
from .zuschlaege import gehoert_zu

NULL = Decimal('0.00')

#: Weg für einen Nachtrag, dessen Hauptauftrag schon schlussgerechnet ist.
FOLGEAUFTRAG = ('Den Nachtrag wieder öffnen, „Nachtrag zu“ leeren und mit '
                'eigener Abnahme abrechnen.')


def _netto(position: Belegposition) -> Decimal:
    return positionssumme(menge=position.menge,
                          einzelpreis=position.einzelpreis)


def _summe(positionen) -> Decimal:
    return sum((_netto(p) for p in positionen), NULL)


# ── Grundlage: Projekt und festgeschriebene Aufträge ─────────────────────


def pruefe_grundlage(rechnung: Beleg) -> None:
    """Abschlags-, Teilschluss- und Schlussrechnung nur mit Projekt, weil
    Abschläge darüber gefunden werden, und nur gegen festgeschriebene
    Aufträge, weil Auftragssumme und Einbehaltsgrenze sonst fehlen."""
    if not rechnung.projekt_id:
        raise ProjektFehlt()
    offen = (Beleg.objects
             .filter(projekt=rechnung.projekt_id, typ=BelegTyp.AUFTRAG,
                     status=BelegStatus.ENTWURF)
             .exclude(nummer__isnull=True, nachtrag_zu__isnull=True)
             .order_by('pk').first())
    if offen is not None:
        raise FalscherStatus(
            f'{offen} ist wieder geöffnet. Zuerst festschreiben.'
            if offen.nummer else
            f'Nachtrag {offen} ist noch Entwurf. Zuerst festschreiben oder '
            f'löschen.')


# ── Abschläge ────────────────────────────────────────────────────────────


def nicht_abgesetzt(projekt_id, rechnung: Beleg | None = None
                    ) -> list[Belegposition]:
    """Leistungen festgeschriebener Abschläge des Projekts, die weder
    ``rechnung`` noch eine festgeschriebene Rechnung absetzt."""
    abzuege = Belegposition.objects.filter(
        Q(beleg__status=BelegStatus.FESTGESCHRIEBEN)
        | Q(beleg=rechnung.pk if rechnung else None),
        beleg__projekt=projekt_id, beleg__typ=BelegTyp.RECHNUNG,
        ist_abzug=True)
    von_hand = list(abzuege.filter(abgesetzte_position=None)
                    .values_list('bezeichnung', flat=True))
    negativ = von_hand_abgesetzt(projekt_id)
    erledigt = abzuege.filter(ist_abschlagsrest=False,
                              abgesetzte_position__isnull=False)
    return [p for p in Belegposition.objects.filter(
                beleg__projekt=projekt_id, beleg__typ=BelegTyp.RECHNUNG,
                beleg__rechnungsart=Rechnungsart.ABSCHLAG,
                beleg__status=BelegStatus.FESTGESCHRIEBEN,
                zeilenart=Zeilenart.LEISTUNG, ist_abzug=False)
            .exclude(pk__in=erledigt.values('abgesetzte_position'))
            .select_related('beleg', 'auftragsposition')
            .order_by('beleg__belegdatum', 'beleg__pk', 'sortierung')
            if not any(p.beleg.nummer in text for text in von_hand)
            and p.beleg.nummer not in negativ]


def _nummern(positionen) -> str:
    return ', '.join(dict.fromkeys(p.beleg.nummer for p in positionen))


def _offene_teilabnahme(position: Belegposition) -> Abnahme | None:
    """Teilabnahme der Auftragsposition ohne festgeschriebene Rechnung."""
    if not position.auftragsposition_id:
        return None
    return (Abnahme.objects
            .filter(art=Abnahmeart.TEIL, positionen=position.auftragsposition)
            .exclude(rechnungen__status=BelegStatus.FESTGESCHRIEBEN).first())


def _leistung_bleibt_offen(rechnung: Beleg) -> bool:
    """Ob nach dieser Rechnung noch beauftragte Leistung abzurechnen ist."""
    hier = defaultdict(Decimal)
    for p in rechnung.positionen.filter(ist_abzug=False,
                                        auftragsposition__isnull=False):
        hier[p.auftragsposition_id] += p.menge
    return any(p.offene_menge > hier[p.pk]
               # Von Hand eingetragene Leistung mindert die offene Menge nicht.
               and schlussrechnung_zu(p.beleg) is None
               for p in Belegposition.objects.filter(
                   beleg__projekt=rechnung.projekt_id,
                   beleg__typ=BelegTyp.AUFTRAG,
                   beleg__status=BelegStatus.FESTGESCHRIEBEN,
                   zeilenart=Zeilenart.LEISTUNG, optional=False,
                   einzelpreis__gt=0).select_related('beleg'))


def _teilabnahmen_ohne_rechnung(rechnung: Beleg) -> list[Abnahme]:
    """Teilabnahmen des schlussgerechneten Auftrags, deren Leistung weder
    abgerechnet ist noch in dieser Rechnung steht. Danach ließen sie sich
    nicht mehr abrechnen (``pruefe_nicht_schlussgerechnet``). Auch Optionen,
    weil die Abnahme den Abruf belegt und ``auftragsvergleich`` eine nicht
    berechnete Option nicht nennt."""
    teil = Abnahme.objects.filter(art=Abnahmeart.TEIL).exclude(
        rechnungen__status=BelegStatus.FESTGESCHRIEBEN)
    teil = (teil.filter(auftrag=rechnung.abnahme.auftrag_id)
            if rechnung.abnahme_id else
            teil.filter(auftrag__projekt=rechnung.projekt_id))
    hier = defaultdict(Decimal)
    for p in rechnung.positionen.filter(ist_abzug=False,
                                        auftragsposition__isnull=False):
        hier[p.auftragsposition_id] += p.menge
    return [a for a in teil.order_by('pk')
            if any(p.offene_menge > hier[p.pk] for p in a.positionen.filter(
                zeilenart=Zeilenart.LEISTUNG))]


def pruefe_alle_abgesetzt(rechnung: Beleg) -> None:
    """Die Schlussrechnung setzt jeden Abschlag des Projekts ab, ebenso die
    Teilschlussrechnung über die letzte offene Leistung, weil danach keine
    Rechnung mehr folgt."""
    offen = nicht_abgesetzt(rechnung.projekt_id, rechnung)
    if rechnung.rechnungsart == Rechnungsart.TEILSCHLUSS:
        if offen and not _leistung_bleibt_offen(rechnung):
            weg = ('Diesen Entwurf löschen und die Teilabnahme auf '
                   '„Gesamtabnahme“ umstellen.')
            if schlussrechnung_zu(rechnung.abnahme.auftrag):
                # Je Auftrag nur eine Gesamtabnahme.
                weg = f'Diesen Entwurf und die Teilabnahme löschen. {FOLGEAUFTRAG}'
            elif rechnung.abnahme.auftrag.abnahmen.filter(
                    art=Abnahmeart.GESAMT).exists():
                weg = ('Diesen Entwurf und die vorhandene Gesamtabnahme '
                       'löschen, dann die Teilabnahme auf „Gesamtabnahme“ '
                       'umstellen.')
            raise RechnungWiderspruechlich(
                f'Letzte offene Leistung des Projekts, nicht abgesetzt: '
                f'{_nummern(offen)}. {weg}')
        return
    # Bestand aus Versionen, die mehrere Entwürfe je Projekt zuließen.
    entwurf = Beleg.objects.filter(
        status=BelegStatus.ENTWURF, typ=BelegTyp.RECHNUNG,
        positionen__abgesetzte_position__in=offen).exclude(
        pk=rechnung.pk).order_by('pk').first()
    if entwurf is not None:
        raise RechnungWiderspruechlich(
            f'{_nummern(offen)} ist in {entwurf} abgesetzt. Einen der beiden '
            f'Entwürfe löschen, dann „Abschläge absetzen“ ausführen.')
    for abnahme in (*(_offene_teilabnahme(p) for p in offen),
                    *_teilabnahmen_ohne_rechnung(rechnung)):
        if abnahme is not None:
            loeschen = ('' if abnahme.rechnungen.exists() else
                        ' Oder die Teilabnahme löschen und „Abschläge '
                        'absetzen“ ausführen.')
            raise RechnungWiderspruechlich(
                f'{abnahme} ist noch nicht abgerechnet. Diesen Entwurf '
                f'löschen und zuerst die Teilabnahme abrechnen.{loeschen}')
    if offen:
        raise RechnungWiderspruechlich(
            f'Nicht abgesetzt: {_nummern(offen)}. Zuerst „Abschläge '
            f'absetzen“ ausführen.')


def pruefe_nicht_schlussgerechnet(rechnung: Beleg) -> None:
    """Keine Teilschlussrechnung über Leistung, die eine Schlussrechnung schon
    abrechnet; deren von Hand eingetragene Positionen mindern die offene Menge
    des Auftrags nicht. Zulässig bleibt die Neufassung einer
    Teilschlussrechnung, die erst nach der Schlussrechnung storniert ist."""
    if rechnung.rechnungsart != Rechnungsart.TEILSCHLUSS:
        return
    for auftrag in Beleg.objects.filter(
            positionen__teilabnahmen=rechnung.abnahme).distinct():
        schluss = schlussrechnung_zu(auftrag)
        if schluss is not None and not Beleg.objects.filter(
                typ=BelegTyp.STORNO, vorgaenger__abnahme=rechnung.abnahme,
                festgeschrieben_am__gt=schluss.festgeschrieben_am).exists():
            raise RechnungWiderspruechlich(
                f'{auftrag} ist mit {schluss} schlussgerechnet. Diesen '
                f'Entwurf löschen. Fehlt dort eine Leistung, dafür eine '
                f'gewöhnliche Rechnung anlegen.')


def pruefe_ohne_abschlaege(rechnung: Beleg) -> None:
    """Eine gewöhnliche Rechnung aus Auftrag oder Angebot setzt keine
    Abschläge ab und fordert nicht, was eine Schlussrechnung abrechnet. Von
    Hand angelegte werden nicht geprüft (``rechnungshinweise``), ebenso
    Abschläge ohne Bezug bei mehreren Aufträgen im Projekt."""
    vorgaenger = rechnung.vorgaenger
    #: Storno, zu dem dieser Entwurf die Neufassung ist.
    neufassung = None
    while vorgaenger is not None and vorgaenger.typ == BelegTyp.RECHNUNG:
        neufassung = neufassung or vorgaenger.nachfolger.filter(
            typ=BelegTyp.STORNO).first()
        vorgaenger = vorgaenger.vorgaenger
    if vorgaenger is None or vorgaenger.typ not in (BelegTyp.AUFTRAG,
                                                    BelegTyp.ANGEBOT):
        return
    folgen = list(vorgaenger.nachfolger.filter(typ=BelegTyp.AUFTRAG))
    for auftrag in (vorgaenger, *folgen):
        schluss = schlussrechnung_zu(auftrag, mit_entwurf=True)
        if schluss is None or (
                neufassung and schluss.festgeschrieben_am
                and neufassung.festgeschrieben_am
                > schluss.festgeschrieben_am):
            continue
        raise RechnungWiderspruechlich(
            f'Zu {auftrag} gibt es {schluss} als Schlussrechnung. Diesen '
            f'Entwurf löschen. Fehlt dort eine Leistung, dafür eine '
            f'gewöhnliche Rechnung anlegen.')
    if neufassung:
        # Neben Abschlägen, die nach dem Original kamen, bleibt es beim
        # Hinweis, damit sich das Original berichtigen lässt.
        return
    if not rechnung.projekt_id:
        return
    auftraege = {vorgaenger.pk, *(a.pk for a in folgen)}
    unklar = bool(weitere_auftraege(vorgaenger))
    offen = [p for p in nicht_abgesetzt(rechnung.projekt_id)
             if (not unklar if p.auftragsposition is None
                 else p.auftragsposition.beleg_id in auftraege)]
    if offen:
        # Eine Abnahme gibt es nur am Auftrag.
        auftrag = ('' if vorgaenger.typ == BelegTyp.AUFTRAG or folgen else
                   f', aus {vorgaenger} einen Auftrag erzeugen')
        raise RechnungWiderspruechlich(
            f'Zu {vorgaenger} gibt es Abschläge, die diese Rechnung nicht '
            f'absetzt: {_nummern(offen)}. Diesen Entwurf löschen{auftrag} und '
            f'mit der Schlussrechnung aus der Abnahme abrechnen.')


def _von_hand_berechnet(rechnung: Beleg):
    """Von Hand eingetragene Leistungen ohne Auftragsposition in endgültigen
    Rechnungen des Projekts. Sie mindern die offene Menge des Auftrags nicht.
    Ohne Regie und Leistung aus der Erfassung, weil diese neben dem Auftrag
    stehen, und ohne die Schlussrechnung eines anderen Auftrags. Ohne Projekt
    die Rechnungen aus demselben Auftrag oder Angebot.

    Dazu gehören im Bestand die Rechnungen, die Versionen bis 0.2.9 aus einem
    Auftrag erzeugt haben."""
    positionen = Belegposition.objects.filter(
        Q(beleg__projekt=rechnung.projekt_id) if rechnung.projekt_id else
        Q(beleg__vorgaenger=rechnung.vorgaenger_id or 0),
        beleg__typ=BelegTyp.RECHNUNG,
        beleg__status=BelegStatus.FESTGESCHRIEBEN,
        beleg__rechnungsart__in=Rechnungsart.endgueltige(),
        zeilenart=Zeilenart.LEISTUNG, ist_abzug=False,
        auftragsposition=None, regiepositionen=None,
        erfassung=None, fremdleistungen=None)
    if rechnung.abnahme_id:
        positionen = positionen.exclude(
            Q(beleg__rechnungsart=Rechnungsart.SCHLUSS)
            & Q(beleg__abnahme__isnull=False)
            & ~Q(beleg__abnahme__auftrag=rechnung.abnahme.auftrag_id))
    return (positionen.exclude(beleg=rechnung.pk).select_related('beleg')
            .order_by('beleg__pk', 'sortierung'))


def gleiche_ohne_bezug(rechnung: Beleg) -> dict[str, list[Beleg]]:
    """Rechnungen zu ``_von_hand_berechnet``, nach Bezeichnung
    (``casefold``)."""
    ergebnis: dict[str, list[Beleg]] = defaultdict(list)
    for p in _von_hand_berechnet(rechnung):
        belege = ergebnis[p.bezeichnung.strip().casefold()]
        if p.beleg not in belege:
            belege.append(p.beleg)
    return dict(ergebnis)


def ohne_bezug_berechnet(rechnung: Beleg) -> list[str]:
    """Hinweise zu früheren Rechnungen des Projekts mit Leistungen oder
    Anzahlungen ohne Bezug zum Auftrag; keine Prüfung kann sie zuordnen. An
    der gewöhnlichen Rechnung nur, wenn sie selbst Auftrag oder Angebot
    abrechnet.
    Gleiche Bezeichnungen mit der Position."""
    from ..formate import euro

    # Positionen aus einem Angebot haben selbst keinen Bezug.
    aus_angebot = (rechnung.vorgaenger is not None
                   and rechnung.vorgaenger.typ == BelegTyp.ANGEBOT)
    eigene = rechnung.positionen.filter(zeilenart=Zeilenart.LEISTUNG,
                                        ist_abzug=False)
    if not aus_angebot:
        eigene = eigene.filter(auftragsposition__isnull=False)
    if not eigene.exists() and rechnung.rechnungsart == Rechnungsart.NORMAL:
        return []
    frueher = gleiche_ohne_bezug(rechnung)
    texte, genannt = [], set()
    for p in eigene.order_by('sortierung'):
        if belege := frueher.get(p.bezeichnung.strip().casefold()):
            texte.append(
                f'Position {p.position} {p.bezeichnung}: steht auch in '
                f'{", ".join(str(b) for b in belege)}, dort ohne Bezug zum '
                f'Auftrag')
            genannt |= {b.pk for b in belege}
    betraege: dict[Beleg, Decimal] = {}
    for p in _von_hand_berechnet(rechnung):
        betraege[p.beleg] = betraege.get(p.beleg, NULL) + _netto(p)
    return texte + [
        f'{beleg}: {euro(betrag)} netto ohne Bezug zum Auftrag. Prüfen, ob '
        f'eine Anzahlung oder Leistung hier noch einmal steht'
        for beleg, betrag in betraege.items()
        if beleg.pk not in genannt and betrag > 0]


# ── Leistungen und Zuschläge ─────────────────────────────────────────────


@dataclass(frozen=True)
class Posten:
    text: str
    #: Netto, positiv.
    betrag: Decimal


@dataclass(frozen=True)
class Auftragsvergleich:
    """Rechnung gegen das, was Auftrag und Abschläge erwarten lassen."""

    fehlend: list[Posten] = field(default_factory=list)
    zuviel: list[Posten] = field(default_factory=list)
    #: Negative Positionen ohne Auftragsposition, etwa eine Obergrenze.
    abgezogen: list[Posten] = field(default_factory=list)

    @property
    def fehlbetrag(self) -> Decimal:
        return sum((p.betrag for p in self.fehlend), NULL)


def auftragspositionen_zu(rechnung: Beleg):
    """Leistungen und Zuschläge, die diese Rechnung zusammen mit den früheren
    abrechnet: bei der Teilschlussrechnung die der Teilabnahme, sonst die des
    abgenommenen Auftrags mit Nachträgen, ohne Abnahme alle des Projekts."""
    positionen = Belegposition.objects.filter(
        beleg__typ=BelegTyp.AUFTRAG,
        beleg__status=BelegStatus.FESTGESCHRIEBEN,
    ).select_related('beleg').order_by('beleg__pk', 'sortierung')
    if rechnung.rechnungsart == Rechnungsart.TEILSCHLUSS:
        return positionen.filter(pk__in=rechnung.abnahme.positionen.all())
    if rechnung.abnahme_id:
        auftrag = rechnung.abnahme.auftrag_id
        return positionen.filter(Q(beleg=auftrag)
                                 | Q(beleg__nachtrag_zu=auftrag))
    if rechnung.projekt_id:
        return positionen.filter(beleg__projekt=rechnung.projekt_id)
    return positionen.none()


def _name(position: Belegposition) -> str:
    return (f'{position.beleg.nummer}, Position {position.position} '
            f'{position.bezeichnung}')


def _soll(position: Belegposition, abschlagszeilen, teilschluss=()
          ) -> Decimal:
    """Betrag des Auftrags, oder was Abschläge darüber hinaus berechnet
    haben (Mehrmenge, abgerufene Option).

    Deren Mengen zählen zum Preis des Auftrags, höchstens mit dem Betrag, den
    die Abschläge gefordert haben: Zweimal 40 m² zum halben Preis sind keine
    80 m². Was nach einer Teilschlussrechnung (``teilschluss``, deren Zeilen)
    mit Abschlag berechnet ist, kommt zu deren Leistung dazu.
    """
    def berechnet(zeilen) -> Decimal:
        zum_auftragspreis = sum(
            (rechnen.auf_cent(z.menge * position.einzelpreis)
             if z.einheit == position.einheit else _netto(z)
             for z in zeilen), NULL)
        return max(min(_summe(zeilen), zum_auftragspreis), NULL)

    auftrag = NULL if position.optional else _netto(position)
    aus_abschlaegen = berechnet(abschlagszeilen)
    hoechstens = (max(auftrag, aus_abschlaegen) if aus_abschlaegen > 0
                  else auftrag)
    if teilschluss:
        letzte = max(z.beleg.festgeschrieben_am for z in teilschluss)
        spaeter = [z for z in abschlagszeilen
                   if z.beleg.festgeschrieben_am > letzte]
        if spaeter:
            hoechstens = max(hoechstens,
                             _summe(teilschluss) + berechnet(spaeter))
    return hoechstens


def _leistungen(rechnung: Beleg, eigene) -> Auftragsvergleich:
    """Je Auftragsposition und nicht als Summe, weil Mehrleistung an einer
    Stelle sonst eine vergessene Leistung an anderer verdeckte."""
    auftrag = {p.pk: p for p in auftragspositionen_zu(rechnung).filter(
        zeilenart=Zeilenart.LEISTUNG)}
    if not auftrag:
        return Auftragsvergleich()
    ist = defaultdict(Decimal)
    zeilen = defaultdict(int)
    abschlaege = defaultdict(list)
    rechnungen = defaultdict(set)
    teilschluss = defaultdict(list)
    for p in Belegposition.objects.filter(
            Q(beleg=rechnung) | Q(beleg__status=BelegStatus.FESTGESCHRIEBEN),
            auftragsposition__in=auftrag, beleg__typ=BelegTyp.RECHNUNG,
            zeilenart=Zeilenart.LEISTUNG, ist_abzug=False,
            ).select_related('beleg'):
        if p.beleg.rechnungsart == Rechnungsart.ABSCHLAG:
            abschlaege[p.auftragsposition_id].append(p)
        else:
            ist[p.auftragsposition_id] += _netto(p)
            rechnungen[p.auftragsposition_id].add(p.beleg_id)
            if (p.beleg.rechnungsart == Rechnungsart.TEILSCHLUSS
                    and p.beleg_id != rechnung.pk):
                teilschluss[p.auftragsposition_id].append(p)
        zeilen[p.auftragsposition_id] += 1
    ergebnis = Auftragsvergleich()
    for pk, p in auftrag.items():
        soll = _soll(p, abschlaege[pk], teilschluss[pk])
        differenz = ist[pk] - soll
        # Ein Cent je Zeile, weil einzeln gerundet wird.
        if abs(differenz) <= rechnen.CENT * zeilen[pk]:
            continue
        if differenz < 0:
            ergebnis.fehlend.append(_fehlende_leistung(p, -differenz,
                                                       rechnung))
        elif not p.optional:
            ergebnis.zuviel.append(Posten(_name(p), differenz))
        elif len(rechnungen[pk]) > 1 and p.menge and ist[pk] > _netto(p):
            # Mehr als die Menge der Option abzurufen ist üblich, in mehreren
            # Rechnungen kann es dieselbe Leistung sein.
            ergebnis.zuviel.append(Posten(
                f'{_name(p)} (optional), in {len(rechnungen[pk])} Rechnungen',
                ist[pk] - max(_netto(p), soll)))
    # Neben dem Auftrag Erfasstes ist belegt, hier oder im Abschlag; auch
    # Pauschalen aus Abschlägen, die ``_ohne_auftragsposition`` verlangt.
    # Eine Menge von Hand kann dagegen dieselbe Leistung wie im Auftrag sein.
    belegt = _aus_erfassung(eigene)
    abgesetzt = _ohne_bezug_abgesetzt(rechnung)
    erfasst = _aus_erfassung(abgesetzt)
    in_abschlaegen = {_schluessel(p) for p in abgesetzt
                      if p.pk in erfasst or not hat_leistungsbezug(p)}
    ergebnis.zuviel.extend(
        Posten(f'{p.bezeichnung}, ohne Auftragsposition'
               if p.auftragsposition is None else
               f'{p.bezeichnung}, gehört zu {p.auftragsposition.beleg}',
               _netto(p))
        for p in eigene if p.auftragsposition_id not in auftrag
        and _netto(p) > 0 and p.pk not in belegt
        and (p.auftragsposition_id or _schluessel(p) not in in_abschlaegen))
    ergebnis.abgezogen.extend(
        Posten(p.bezeichnung, -_netto(p))
        for p in eigene if p.auftragsposition_id not in auftrag
        and _netto(p) < 0)
    return ergebnis


def _fehlende_leistung(position: Belegposition, betrag: Decimal,
                       rechnung: Beleg) -> Posten:
    """Mit den Zuschlägen des Auftrags darauf, die mit der Leistung fehlen.
    ``_zuschlaege`` rechnet nur auf Leistungen, die in der Rechnung stehen."""
    text = _name(position)
    prozent = sum((z.zuschlag_prozent for z in Belegposition.objects.filter(
        beleg=position.beleg_id, zeilenart=Zeilenart.ZUSCHLAG, optional=False)
        if gehoert_zu(position.position, z.zuschlag_auf)), NULL)
    if prozent:
        text += ' mit Zuschlägen'
    entwurf = Beleg.objects.filter(
        status=BelegStatus.ENTWURF, typ=BelegTyp.RECHNUNG,
        positionen__auftragsposition=position).exclude(
        pk=rechnung.pk).order_by('pk').first()
    if entwurf is not None:
        text += f', steht in {entwurf}'
    return Posten(text, betrag + rechnen.auf_cent(betrag * prozent / 100))


def _schluessel(position: Belegposition) -> tuple[str, str]:
    return position.bezeichnung.strip().casefold(), position.einheit


def _aus_erfassung(positionen) -> set[int]:
    """IDs der Positionen mit erfasster Leistung oder Fremdleistung."""
    return set(Belegposition.objects.filter(
        Q(erfassung__isnull=False) | Q(fremdleistungen__isnull=False),
        pk__in=[p.pk for p in positionen]).values_list('pk', flat=True))


def _ohne_bezug_abgesetzt(rechnung: Beleg) -> list[Belegposition]:
    """Abgesetzte Abschlagspositionen ohne Auftragsposition, die keine Zahlung
    sind (``ZAHLUNG``)."""
    return list(dict.fromkeys(
        z.abgesetzte_position for z in rechnung.positionen.filter(
            abgesetzte_position__isnull=False, ist_abschlagsrest=False,
            abgesetzte_position__auftragsposition=None)
        .select_related('abgesetzte_position__beleg').order_by('sortierung')
        if hat_leistungsbezug(z.abgesetzte_position)
        or not ZAHLUNG.search(z.abgesetzte_position.bezeichnung)))


def _ohne_auftragsposition(rechnung: Beleg, eigene) -> Auftragsvergleich:
    """Leistungen ohne Auftragsposition aus den abgesetzten Abschlägen, je
    Bezeichnung und Einheit: Was dort mehr berechnet ist als hier, fehlt.

    Ob eine Pauschale („Zusätzliche Anfahrt“) eine Leistung ist, zeigt sich
    daran, dass ihr Abschlag auch Leistungen des Auftrags enthält, dass eine
    gleichnamige erfasst ist oder dass sie hier steht. Die übrigen nennt nur
    ein Hinweis (``_pauschalen_ohne_leistung``). Je Bezeichnung, damit andere
    Leistung, etwa Regie, eine fehlende nicht verdeckt."""
    gruppen = defaultdict(list)
    for p in _ohne_bezug_abgesetzt(rechnung):
        gruppen[_schluessel(p)].append(p)
    hier = defaultdict(list)
    for p in eigene:
        hier[_schluessel(p)].append(p)
    mit_bezug = set(rechnung.positionen.filter(
        abgesetzte_position__auftragsposition__isnull=False)
        .values_list('abgesetzte_position__beleg', flat=True))

    def anteil(positionen, vorzeichen) -> Decimal:
        return sum((max(_netto(p) * vorzeichen, NULL)
                    for p in positionen), NULL)

    belegt = _aus_erfassung(eigene)
    ergebnis = Auftragsvergleich()
    for schluessel, gruppe in gruppen.items():
        vorhanden = hier[schluessel]
        if not (vorhanden or any(
                p.beleg_id in mit_bezug or hat_leistungsbezug(p)
                for p in gruppe)):
            continue
        namen = ', '.join(dict.fromkeys(
            f'{p.bezeichnung} ({p.beleg.nummer})' for p in gruppe))
        # Ein Cent je Zeile, weil einzeln gerundet wird.
        spielraum = rechnen.CENT * len(gruppe)
        plus = anteil(gruppe, 1) - anteil(vorhanden, 1)
        minus = anteil(gruppe, -1) - anteil(vorhanden, -1)
        if plus > spielraum:
            ergebnis.fehlend.append(Posten(namen, plus))
        elif -plus > spielraum and not any(p.pk in belegt for p in vorhanden):
            ergebnis.zuviel.append(Posten(namen, -plus))
        if minus > spielraum:
            ergebnis.zuviel.append(Posten(f'{namen} nicht abgezogen', minus))
    return ergebnis


def _zuschlaege(rechnung: Beleg, eigene) -> Auftragsvergleich:
    """Zuschläge je Auftrag auf dessen Leistungen in der Rechnung, dazu die
    Umlage vom Netto, gegen die Zuschlagszeilen der Rechnung. Für Leistungen
    ohne Auftragsposition ist keiner vereinbart."""
    ab = {p.auftragsposition.beleg_id for p in eigene if p.auftragsposition_id}
    ein_auftrag = len(ab) <= 1
    zuschlaege = list(
        Belegposition.objects.filter(
            Q(beleg__in=ab) | Q(beleg__in=auftragspositionen_zu(rechnung)
                                .values('beleg')),
            zeilenart=Zeilenart.ZUSCHLAG).select_related('beleg'))
    haupt = min((z.beleg_id for z in zuschlaege if not z.beleg.nachtrag_zu_id),
                default=None)
    optional = {z.bezeichnung.strip().casefold()
                for z in zuschlaege if z.optional}
    zeilen = [z for z in rechnung.positionen.filter(
        zeilenart=Zeilenart.ZUSCHLAG, ist_abzug=False)
        if z.bezeichnung.strip().casefold() not in optional]

    soll, anzahl = NULL, len(zeilen)
    for z in zuschlaege:
        if z.optional:
            continue
        basis = _summe(
            p for p in eigene
            if (p.auftragsposition.beleg_id == z.beleg_id
                and gehoert_zu(p.auftragsposition.position, z.zuschlag_auf)
                if p.auftragsposition_id
                # Nur Minderungen, wie in ``auftragszuschlaege_ergaenzen``; ganz
                # ohne Bezug gilt der Zuschlag des Hauptauftrags.
                else not z.zuschlag_auf and (
                    z.beleg_id in ab and ein_auftrag and p.einzelpreis < 0
                    if ab else z.beleg_id == haupt)))
        soll += rechnen.auf_cent(basis * z.zuschlag_prozent / 100)
        anzahl += 1
    projekt = rechnung.projekt
    if (projekt is not None and projekt.umlage_prozent
            and projekt.umlage_grundlage == Abzugsgrundlage.NETTO
            # Ein negativer Zuschlag auf alles gilt als die Umlage.
            and not any(z.zuschlag_prozent < 0 and not z.zuschlag_auf
                        for z in zuschlaege)):
        soll -= rechnen.auf_cent(_summe(eigene)
                                 * projekt.umlage_prozent / 100)
        anzahl += 1

    differenz = _summe(zeilen) - soll
    ergebnis = Auftragsvergleich()
    # Ein Cent je Zeile, weil einzeln gerundet wird.
    if abs(differenz) > rechnen.CENT * anzahl:
        (ergebnis.fehlend if differenz < 0 else ergebnis.zuviel).append(
            Posten('Zuschläge und Umlage', abs(differenz)))
    return ergebnis


def auftragsvergleich(rechnung: Beleg) -> Auftragsvergleich:
    """Was der (Teil-)Schlussrechnung gegenüber Auftrag und Abschlägen fehlt
    und was sie darüber hinaus fordert, netto."""
    eigene = list(rechnung.positionen
                  .filter(zeilenart=Zeilenart.LEISTUNG, ist_abzug=False)
                  .select_related('auftragsposition__beleg'))
    teile = [_leistungen(rechnung, eigene),
             _ohne_auftragsposition(rechnung, eigene),
             _zuschlaege(rechnung, eigene)]
    return Auftragsvergleich(
        fehlend=[p for t in teile for p in t.fehlend],
        zuviel=[p for t in teile for p in t.zuviel],
        abgezogen=[p for t in teile for p in t.abgezogen])


#: Pauschalen, die nur eine Zahlung anfordern.
#: ``abschlag`` mit Wortgrenze, damit „Altputz abschlagen“ keine ist.
ZAHLUNG = re.compile(
    r'\b(teil)?abschl(ag(s\w*)?|äge)\b|zahlung|akonto|[aà][ -]?conto|'
    r'\brate\b|leistungsstand|fortschritt|teilbetrag|\d\s*(%|prozent)',
    re.IGNORECASE)


def _pauschalen_ohne_leistung(rechnung: Beleg) -> list[str]:
    """Abgesetzte Pauschalen ohne Auftragsposition, die eine Leistung nennen,
    die in der Rechnung fehlt, etwa eine von Hand berechnete Option: Der Abzug
    ginge zu Lasten der übrigen Leistung. Eine Warnung, wenn der Auftrag eine
    Position dieses Namens hat. Ohne die, die schon zum Fehlbetrag zählen
    (``_ohne_auftragsposition``)."""
    from ..formate import euro

    def namen(positionen) -> set[str]:
        return {p.bezeichnung.strip().casefold() for p in positionen.filter(
            zeilenart=Zeilenart.LEISTUNG)}

    mit_bezug = set(rechnung.positionen.filter(
        abgesetzte_position__auftragsposition__isnull=False)
        .values_list('abgesetzte_position__beleg', flat=True))
    offen = _ohne_bezug_abgesetzt(rechnung)
    im_fehlbetrag = {_schluessel(p) for p in offen
                     if p.beleg_id in mit_bezug or hat_leistungsbezug(p)}
    hier = namen(rechnung.positionen.filter(ist_abzug=False))
    auftrag = namen(auftragspositionen_zu(rechnung))
    texte = []
    for p in offen:
        name = p.bezeichnung.strip().casefold()
        if name in hier or _schluessel(p) in im_fehlbetrag:
            continue
        text = (f'„{p.bezeichnung}“ aus {p.beleg.nummer}, '
                f'{euro(_netto(p))} netto, wird abgezogen und steht nicht in '
                f'dieser Rechnung. War es eine Leistung, hier eintragen')
        texte.append(erweiterungen.Warnung(text) if name in auftrag else text)
    return texte


def _anderer_auftrag_moeglich(rechnung: Beleg) -> bool:
    """Ob ein Abschlag ohne Bezug zu einem anderen Hauptauftrag des Projekts
    gehören kann, auch zu einem im Entwurf."""
    auftrag = rechnung.abnahme.auftrag
    return bool(weitere_auftraege(auftrag)) or Beleg.objects.filter(
        projekt=rechnung.projekt_id, typ=BelegTyp.AUFTRAG,
        status=BelegStatus.ENTWURF, nachtrag_zu=None).exclude(
        pk=auftrag.nachtrag_zu_id or auftrag.pk).exists()


def abschlagshinweise(rechnung: Beleg) -> list[str]:
    """Abschläge, die diese Rechnung nicht absetzt, ohne dass das ein
    Widerspruch ist."""
    from ..formate import euro

    texte = []
    if (rechnung.rechnungsart == Rechnungsart.TEILSCHLUSS
            and _leistung_bleibt_offen(rechnung)):
        ohne_bezug = [p for p in nicht_abgesetzt(rechnung.projekt_id, rechnung)
                      if not p.auftragsposition_id]
        if ohne_bezug:
            texte.append(
                f'Erst mit der Schlussrechnung abgesetzt, weil ohne '
                f'Auftragsposition: {_nummern(ohne_bezug)}, '
                f'{euro(_summe(ohne_bezug))} netto')
    texte += _pauschalen_ohne_leistung(rechnung)
    if (rechnung.rechnungsart == Rechnungsart.SCHLUSS and rechnung.abnahme_id
            and _anderer_auftrag_moeglich(rechnung)):
        abgesetzt = Beleg.objects.filter(
            positionen__absetzungen__beleg=rechnung).exclude(
            positionen__auftragsposition__isnull=False).distinct()
        if abgesetzt:
            texte.append(
                f'Mehrere Aufträge im Projekt, hier abgesetzt ohne '
                f'Auftragsbezug: {", ".join(b.nummer for b in abgesetzt)}. '
                f'Gehört das zu einem anderen Auftrag, diesen Entwurf löschen '
                f'und {rechnung.abnahme.auftrag} mit „Rechnung erzeugen“ '
                f'abrechnen')
    kunde = rechnung.projekt.kunde_id if rechnung.projekt_id else None
    fremd = Beleg.objects.filter(
        projekt=None, kunde=kunde, typ=BelegTyp.RECHNUNG,
        rechnungsart=Rechnungsart.ABSCHLAG,
        status=BelegStatus.FESTGESCHRIEBEN) if kunde else []
    if fremd:
        texte.append('Abschläge an diesen Kunden ohne Projekt, nicht '
                     'abgesetzt: ' + ', '.join(b.nummer for b in fremd))
    return texte
