"""Vollständigkeit der Abrechnung gegen Aufträge und Abschläge (R-229).

Die Gegenprobe (``gegenprobe.py``) rechnet mit den Abschlägen, die in der
Rechnung stehen. Hier wird geprüft, ob das alle sind.

Liest Aufträge und Abschläge selbst und verwendet die Auswahl aus
``abschlaege.py`` nicht, weil sich eine Lücke dort sonst wiederholte.
"""




from ..models import (
    Beleg,
    BelegStatus,
    BelegTyp,
)
from .fehler import FalscherStatus, ProjektFehlt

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
