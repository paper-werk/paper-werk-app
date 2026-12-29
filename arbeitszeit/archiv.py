"""Monatslisten der Arbeitszeit im Archiv (``faktura/archiv/``).

Derselbe Ablauf wie bei den Belegen (``faktura/services/archivierung.py``):
Beim Monatsabschluss entsteht je Person ein ``Monatslistendokument`` mit
PDF; nach dem Commit wird es ohne Warten hochgeladen. Liefert das Archiv
die Dokumentnummer nicht sofort (Paperless), setzt sie
``arbeitszeit_archivieren``. Ist das Archiv nicht erreichbar, bleibt
der Abschluss bestehen, und derselbe Befehl holt den Upload nach.

Der Ablauf steht in ``faktura/archiv/ablauf.py``.
"""

import logging

from django.db import transaction
from django.utils import timezone

from erfassung.formate import personenname
from faktura import archiv
from faktura.archiv import ArchivFehler, Metadaten, ablauf

from .models import Monatslistendokument, monatsname
from .monat import Monat

logger = logging.getLogger(__name__)

#: Dokumenttyp im Archiv; in Paperless legt ihn ``paperless_einrichten``
#: an, in Nextcloud ist es der Ordner.
DOKUMENTTYP = 'Arbeitszeitnachweis'


def titel(dokument: Monatslistendokument) -> str:
    """``Arbeitszeit Dezember 2026 Hans Halle (14)``."""
    teile = ['Arbeitszeit', monatsname(dokument.monat),
             personenname(dokument.benutzer)]
    if dokument.benutzer.personalnummer:
        teile.append(f'({dokument.benutzer.personalnummer})')
    return ' '.join(teile)


def metadaten_fuer(dokument: Monatslistendokument) -> Metadaten:
    """Datum im Archiv ist der letzte Tag des Monats, damit eine
    Dezemberliste im alten Jahr abgelegt wird."""
    monat = Monat(dokument.monat.year, dokument.monat.month)
    return Metadaten(titel=titel(dokument), dokumenttyp=DOKUMENTTYP,
                     datum=monat.letzter,
                     person=personenname(dokument.benutzer),
                     personalnummer=dokument.benutzer.personalnummer)


def hochladen(dokument: Monatslistendokument) -> archiv.Ablage:
    """Lädt das PDF hoch; Ergebnis wie ``faktura.archiv.ablegen``."""

    try:
        with dokument.pdf.open('rb') as datei:
            inhalt = datei.read()
    except FileNotFoundError as fehler:
        raise ArchivFehler(f'{titel(dokument)}: Die Datei fehlt im '
                           f'Ablageverzeichnis.') from fehler
    return archiv.ablegen(dokument.pdf.name.rsplit('/', 1)[-1], inhalt,
                          metadaten_fuer(dokument),
                          bezeichnung=titel(dokument))


def archivieren(dokument_id: int, *, warten: bool = True
                ) -> Monatslistendokument:
    """Lädt die Monatsliste hoch und speichert die Dokumentnummer
    (``faktura.archiv.ablauf.archivieren``)."""
    dokument = Monatslistendokument.objects.select_related('benutzer').get(
        pk=dokument_id)
    if not archiv.ist_eingerichtet():
        return dokument
    return ablauf.archivieren(
        dokument, bezeichnung=titel(dokument),
        hochladen=lambda: hochladen(dokument),
        vermerken=lambda nummer: _vermerken(dokument, nummer),
        warten=warten)


def _vermerken(dokument: Monatslistendokument, nummer: int
               ) -> Monatslistendokument:
    dokument.archiv_id = nummer
    dokument.archiviert_am = timezone.now()
    dokument.save(update_fields=['archiv_id', 'archiviert_am'])
    return dokument


def archivierung_anstossen(dokument_id: int) -> None:
    """``on_commit``-Callback nach dem Monatsabschluss.

    Lädt ohne Warten hoch, unabhängig von
    ``PAPERLESS_WARTEN_BEIM_FESTSCHREIBEN``: Die Callbacks aller
    Monatslisten laufen nacheinander im Request, die Wartezeit je Aufgabe
    addiert sich mit der Zahl der Personen und kann das Timeout des
    Workers überschreiten. Die Task-ID bleibt an der Monatsliste, die
    Dokumentnummer setzt ``arbeitszeit_archivieren``. Fängt jede
    Exception, weil der Abschluss bereits gespeichert ist.
    """
    try:
        archivieren(dokument_id, warten=False)
    except Exception:
        logger.exception('Archivierung der Monatsliste %s gescheitert.',
                         dokument_id)


def nach_commit_archivieren(dokument: Monatslistendokument) -> None:
    transaction.on_commit(lambda: archivierung_anstossen(dokument.pk))
