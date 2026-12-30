"""Hinweise zur gewöhnlichen Rechnung vor dem Festschreiben.

Keine Sperren, weil jeder Fall gewollt sein kann. Die Schluss- und
Teilschlussrechnung prüft ``schlusspruefung.py``.
"""

from django.db.models import Sum

from core import erweiterungen

from ..models import Beleg, BelegStatus, BelegTyp, Rechnungsart
from .abschlaege import ganz_abgerechnete
from .summen import belegsummen


def rechnungshinweise(rechnung: Beleg) -> list[str]:
    if (rechnung.typ != BelegTyp.RECHNUNG
            or rechnung.rechnungsart != Rechnungsart.NORMAL):
        return []
    texte = [*_offene_abschlaege(rechnung), *_abweichende_regie(rechnung)]
    if (rechnung.vorgaenger_id
            and rechnung.vorgaenger.typ == BelegTyp.AUFTRAG):
        # Die Positionen kommen aus dem Auftrag, nicht aus der Erfassung,
        # deren Zeilen deshalb offen bleiben.
        texte += erweiterungen.schlusshinweise(rechnung)
    return texte


def _offene_abschlaege(rechnung: Beleg) -> list[str]:
    """Abschläge des Projekts, die eine Rechnung gegen einen Auftrag nicht
    absetzt."""
    from ..formate import euro

    if not (rechnung.projekt_id and rechnung.positionen.filter(
            auftragsposition__isnull=False).exists()):
        return []
    abschlaege = list(Beleg.objects.filter(
        projekt=rechnung.projekt_id, typ=BelegTyp.RECHNUNG,
        rechnungsart=Rechnungsart.ABSCHLAG,
        status=BelegStatus.FESTGESCHRIEBEN).order_by('belegdatum', 'pk'))
    erledigt = ganz_abgerechnete([a.pk for a in abschlaege])
    return [f'{a.rechnungsbezeichnung} {a.nummer} über '
            f'{euro(belegsummen(a).netto)} netto wird hier nicht abgesetzt. '
            f'Den Auftrag mit einer Schlussrechnung abrechnen'
            for a in abschlaege if a.pk not in erledigt]


def _abweichende_regie(rechnung: Beleg) -> list[str]:
    """Positionen, deren Regiebericht nach der Übernahme geändert wurde."""
    texte = []
    for p in (rechnung.positionen.filter(regiepositionen__isnull=False)
              .distinct().order_by('sortierung')):
        bericht = p.regiepositionen.aggregate(menge=Sum('menge'))['menge']
        gleiche_einheit = not p.regiepositionen.exclude(
            einheit=p.einheit).exists()
        if bericht != p.menge or not gleiche_einheit:
            texte.append(
                f'Position {p.position} {p.bezeichnung}: im Regiebericht '
                f'{bericht.normalize():f}, hier {p.menge.normalize():f} '
                f'{p.einheit_anzeige}')
    return texte
