"""Vollständigkeit der Abrechnung gegen Aufträge und Abschläge (R-229).

Die Gegenprobe (``gegenprobe.py``) rechnet mit den Abschlägen, die in der
Rechnung stehen. Hier wird geprüft, ob das alle sind.

Liest Aufträge und Abschläge selbst und verwendet die Auswahl aus
``abschlaege.py`` nicht, weil sich eine Lücke dort sonst wiederholte.
"""

from collections import defaultdict
from decimal import Decimal

from django.db.models import Q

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
from .fehler import FalscherStatus, ProjektFehlt, RechnungWiderspruechlich
from .summen import positionssumme

NULL = Decimal('0.00')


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
            if not any(p.beleg.nummer in text for text in von_hand)]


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
               for p in Belegposition.objects.filter(
                   beleg__projekt=rechnung.projekt_id,
                   beleg__typ=BelegTyp.AUFTRAG,
                   beleg__status=BelegStatus.FESTGESCHRIEBEN,
                   zeilenart=Zeilenart.LEISTUNG, optional=False,
                   einzelpreis__gt=0))


def pruefe_alle_abgesetzt(rechnung: Beleg) -> None:
    """Die Schlussrechnung setzt jeden Abschlag des Projekts ab, ebenso die
    Teilschlussrechnung über die letzte offene Leistung, weil danach keine
    Rechnung mehr folgt."""
    offen = nicht_abgesetzt(rechnung.projekt_id, rechnung)
    if not offen:
        return
    if rechnung.rechnungsart == Rechnungsart.TEILSCHLUSS:
        if not _leistung_bleibt_offen(rechnung):
            raise RechnungWiderspruechlich(
                f'Letzte offene Leistung des Projekts, nicht abgesetzt: '
                f'{_nummern(offen)}. Diesen Entwurf löschen und die '
                f'Teilabnahme auf „Gesamtabnahme“ umstellen.')
        return
    for position in offen:
        abnahme = _offene_teilabnahme(position)
        if abnahme is not None:
            loeschen = ('' if abnahme.rechnungen.exists() else
                        ' Oder die Teilabnahme löschen und „Abschläge '
                        'absetzen“ ausführen.')
            raise RechnungWiderspruechlich(
                f'{position.beleg.nummer} gehört zu {abnahme}, noch nicht '
                f'abgerechnet. Diesen Entwurf löschen und zuerst die '
                f'Teilabnahme abrechnen.{loeschen}')
    raise RechnungWiderspruechlich(
        f'Nicht abgesetzt: {_nummern(offen)}. Zuerst „Abschläge absetzen“ '
        f'ausführen.')


def pruefe_ohne_abschlaege(rechnung: Beleg) -> None:
    """Eine gewöhnliche Rechnung aus Auftrag oder Angebot setzt keine
    Abschläge ab. Von Hand angelegte werden nicht geprüft."""
    vorgaenger = rechnung.vorgaenger
    if vorgaenger is None or vorgaenger.typ not in (BelegTyp.AUFTRAG,
                                                    BelegTyp.ANGEBOT):
        return
    auftraege = {vorgaenger.pk, *vorgaenger.nachfolger.filter(
        typ=BelegTyp.AUFTRAG).values_list('pk', flat=True)}
    offen = [p for p in nicht_abgesetzt(rechnung.projekt_id)
             if p.auftragsposition is None
             or p.auftragsposition.beleg_id in auftraege] \
        if rechnung.projekt_id else []
    if offen:
        raise RechnungWiderspruechlich(
            f'Zu {vorgaenger} gibt es Abschläge, die diese Rechnung nicht '
            f'absetzt: {_nummern(offen)}. Diesen Entwurf löschen und mit der '
            f'Schlussrechnung aus der Abnahme abrechnen.')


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
    kunde = rechnung.projekt.kunde_id if rechnung.projekt_id else None
    fremd = Beleg.objects.filter(
        projekt=None, kunde=kunde, typ=BelegTyp.RECHNUNG,
        rechnungsart=Rechnungsart.ABSCHLAG,
        status=BelegStatus.FESTGESCHRIEBEN) if kunde else []
    if fremd:
        texte.append('Abschläge an diesen Kunden ohne Projekt, nicht '
                     'abgesetzt: ' + ', '.join(b.nummer for b in fremd))
    return texte
