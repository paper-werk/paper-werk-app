"""Zwei Rechnungsentwürfe zu einem zusammenfügen.

Die Positionen werden verschoben, nicht kopiert: Erfassungszeilen,
Fremdleistungen und Regiepositionen verweisen auf die Rechnungsposition und
bleiben dadurch berechnet.
"""

from dataclasses import dataclass

from django.db import transaction

from core.optimistic_locking import version_erhoehen

from ..models import (
    Beleg,
    Belegposition,
    BelegTyp,
    Rechnungsart,
    Zeilenart,
)
from ..positionsnummer import naechste_nummern, sortierschluessel
from .anlegen import anschriftgeber
from .fehler import FakturaError, NichtZusammenfuegbar
from .vollstaendigkeit import pruefe_ohne_abschlaege
from .zuschlaege import bezugsnummern, zuschlaege_nachrechnen


@dataclass(frozen=True)
class Zusammenfuegung:
    beleg: Beleg
    #: Bezeichnung der gelöschten Rechnung.
    geloescht: str
    anzahl: int
    #: Das Angebot, aus dem die gelöschte Rechnung entstand, wenn es dadurch
    #: seinen einzigen Folgebeleg verliert und wieder als offen gilt.
    angebot_ohne_folge: Beleg | None = None


def ist_zusammenfuegbar(beleg: Beleg) -> bool:
    """Entwurf einer gewöhnlichen Rechnung, der nie eine Nummer hatte."""
    return (beleg.typ == BelegTyp.RECHNUNG
            and beleg.rechnungsart == Rechnungsart.NORMAL
            and not beleg.loeschsperre)


def zusammenfuegen_pruefen(eine: Beleg, andere: Beleg) -> None:
    """Wirft ``NichtZusammenfuegbar`` mit dem Grund."""
    if eine.pk == andere.pk:
        raise NichtZusammenfuegbar('Zwei verschiedene Rechnungen auswählen.')
    for beleg in (eine, andere):
        if not ist_zusammenfuegbar(beleg):
            raise NichtZusammenfuegbar(
                f'{beleg}: Zusammenfügen lassen sich nur Entwürfe '
                f'gewöhnlicher Rechnungen.')
        # Danach wäre der Vorgänger, an dem die Sperre hängt, nicht mehr
        # sicher erkennbar.
        try:
            pruefe_ohne_abschlaege(beleg)
        except FakturaError as fehler:
            raise NichtZusammenfuegbar(str(fehler)) from fehler
    if _kunde(eine) != _kunde(andere):
        raise NichtZusammenfuegbar(
            'Die Rechnungen gehören zu verschiedenen Kunden.')
    if eine.steuerfall != andere.steuerfall:
        raise NichtZusammenfuegbar(
            'Die Rechnungen haben verschiedene Steuerfälle.')
    if _umlage(eine) != _umlage(andere):
        raise NichtZusammenfuegbar(
            'Die Projekte der Rechnungen haben verschiedene Umlagen.')
    saetze = [_zuschlaege_auf_alles(b) for b in (eine, andere)]
    if _schluessel(saetze[0]) != _schluessel(saetze[1]):
        name = (saetze[0] or saetze[1])[0].bezeichnung
        raise NichtZusammenfuegbar(
            f'Der Zuschlag „{name}“ gilt für alle Positionen und beträfe '
            f'danach auch die der anderen Rechnung. Vorher bei „Zuschlag '
            f'auf“ die Nummern eintragen oder ihn löschen.')


def _kunde(beleg: Beleg):
    """Ohne Kunden zählt die von Hand eingetragene Anschrift."""
    kunde = anschriftgeber(beleg)
    return kunde.pk if kunde else ' '.join(beleg.empfaenger.split()).casefold()


def _umlage(beleg: Beleg):
    projekt = beleg.projekt
    if projekt is None or projekt.umlage_prozent is None:
        return None
    return projekt.umlage_prozent, projekt.umlage_grundlage


def _zuschlaege_auf_alles(beleg: Beleg) -> list[Belegposition]:
    return list(beleg.positionen.filter(
        zeilenart=Zeilenart.ZUSCHLAG, zuschlag_auf=''))


def _schluessel(zuschlaege) -> list[tuple]:
    return sorted((z.bezeichnung, z.zuschlag_prozent, z.steuersatz, z.optional)
                  for z in zuschlaege)


@transaction.atomic
def rechnungen_zusammenfuegen(*, bleibt_id: int,
                              entfaellt_id: int) -> Zusammenfuegung:
    """Hängt die Positionen von ``entfaellt`` an ``bleibt`` und löscht
    ``entfaellt``.

    Kopfdaten und Texte sind die der bleibenden Rechnung, ihr
    Leistungszeitraum umfasst danach beide. Ein Zuschlag auf alle Leistungen
    muss in beiden gleich sein und bleibt einmal stehen, damit die Summe der
    Beträge der beiden Rechnungen entspricht.
    """
    # In fester Reihenfolge gesperrt, sonst Deadlock bei zwei gleichzeitigen
    # Aufrufen mit vertauschten Rollen.
    belege = {b.pk: b for b in Beleg.objects.select_for_update().filter(
        pk__in=[bleibt_id, entfaellt_id]).order_by('pk')}
    if len(belege) != 2:
        raise NichtZusammenfuegbar('Zwei verschiedene Rechnungen auswählen.')
    bleibt, entfaellt = belege[bleibt_id], belege[entfaellt_id]
    zusammenfuegen_pruefen(bleibt, entfaellt)

    for doppelt in _zuschlaege_auf_alles(entfaellt):
        doppelt.delete()
    positionen = list(entfaellt.positionen.all())
    neu = _neue_nummern(bleibt, positionen)
    for p in positionen:
        nummer = _umgesetzt(p.position, neu)
        # update(), weil save() die Werte neu ableitete; an der Position
        # ändern sich nur Beleg und Nummer.
        Belegposition.objects.filter(pk=p.pk).update(
            beleg=bleibt, position=nummer,
            sortierung=sortierschluessel(nummer),
            zuschlag_auf=', '.join(_umgesetzt(n, neu) for n in
                                   bezugsnummern(p.zuschlag_auf)))

    angebot = _vorgaenger_uebernehmen(bleibt, entfaellt)
    _zeitraum_erweitern(bleibt, entfaellt)
    bleibt.save()
    version_erhoehen(Beleg, bleibt.pk)
    zuschlaege_nachrechnen(bleibt)
    bezeichnung = str(entfaellt)
    entfaellt.delete()
    bleibt.refresh_from_db()
    return Zusammenfuegung(beleg=bleibt, geloescht=bezeichnung,
                           anzahl=len(positionen), angebot_ohne_folge=angebot)


def _oberste(nummer: str) -> str:
    return nummer.split('.')[0]


def _neue_nummern(bleibt: Beleg, positionen) -> dict[str, str]:
    """Neue oberste Ordnungszahl je alter: Aus „01.0010“ wird „03.0010“, aus
    „10“ wird „30“. So bleiben Titel, ihre Positionen und der Bezug eines
    Zuschlags zusammen."""
    vergeben = {_oberste(n) for n in bleibt.positionen.values_list(
        'position', flat=True)}
    alte = list(dict.fromkeys(_oberste(p.position) for p in sorted(
        positionen, key=lambda p: p.sortierung)))
    breite = max((len(n) for n in vergeben if n.startswith('0')), default=0)
    neue = naechste_nummern(vergeben, len(alte))
    return {alt: neu.zfill(breite)
            for alt, neu in zip(alte, neue, strict=True)}


def _umgesetzt(nummer: str, neu: dict[str, str]) -> str:
    if not nummer:
        return nummer
    oberste, punkt, rest = nummer.partition('.')
    return neu.get(oberste, oberste) + punkt + rest


def _vorgaenger_uebernehmen(bleibt: Beleg, entfaellt: Beleg) -> Beleg | None:
    """Übernimmt den Vorgänger, wenn die bleibende Rechnung keinen hat.
    Rückgabe: ein Angebot, das keinen Folgebeleg mehr hat."""
    vorgaenger = entfaellt.vorgaenger
    if vorgaenger is None or vorgaenger == bleibt.vorgaenger:
        return None
    if bleibt.vorgaenger is None:
        bleibt.vorgaenger = vorgaenger
        return None
    weitere = vorgaenger.nachfolger.exclude(pk=entfaellt.pk).exists()
    return (vorgaenger if vorgaenger.typ == BelegTyp.ANGEBOT and not weitere
            else None)


def _zeitraum_erweitern(bleibt: Beleg, entfaellt: Beleg) -> None:
    tage = [t for b in (bleibt, entfaellt)
            for t in (b.leistungsdatum, b.leistungsdatum_bis) if t]
    if not tage:
        return
    # Vorbelegt aus dem Ende des Zeitraums (``Beleg.save``) folgt das
    # steuerliche Datum dem neuen; ein eingetragenes bleibt.
    if bleibt.steuerliches_leistungsdatum == (
            bleibt.leistungsdatum_bis or bleibt.leistungsdatum):
        bleibt.steuerliches_leistungsdatum = None
    bleibt.leistungsdatum = min(tage)
    bleibt.leistungsdatum_bis = max(tage) if max(tage) != min(tage) else None
