"""Archivierung eines Objekts aus jedem Zwischenzustand, für Belege
(``faktura/services/archivierung.py``) und Monatslisten
(``arbeitszeit/archiv.py``).

Das Objekt hat die Felder ``archiv_id`` und ``archiv_aufgabe``. Geschrieben
wird mit ``QuerySet.update()``, weil ``save()`` festgeschriebene Belege
ablehnt.
"""

import logging
import time
from collections.abc import Callable

from django.conf import settings
from django.db import transaction

from .. import archiv
from .gemeinsam import Ablage, ArchivFehler

logger = logging.getLogger(__name__)


def archivieren(objekt, *, bezeichnung: str,
                hochladen: Callable[[], Ablage],
                vermerken: Callable[[int], object], warten: bool = True):
    """Lädt das Dokument hoch und speichert die Dokumentnummer.

    Idempotent aus jedem Zwischenzustand:

    * ``archiv_id`` gesetzt: nichts zu tun.
    * ``archiv_aufgabe`` gesetzt: Status abfragen, nie erneut hochladen,
      weil Paperless die Datei ein zweites Mal ablegte.
    * sonst: hochladen. Ein synchrones Archiv (Nextcloud) liefert die ID
      sofort, ein asynchrones (Paperless) eine Aufgabe.

    ``vermerken(archiv_id)`` speichert die Dokumentnummer und gibt das Objekt
    mit dem neuen Stand zurück. ``warten=False`` kehrt nach dem Upload sofort
    zurück, auch bei einem asynchronen Archiv.
    """
    if objekt.archiv_id is not None:
        return objekt
    if not objekt.archiv_aufgabe:
        ablage = hochladen()
        if ablage.archiv_id is not None:
            logger.info('%s liegt im Archiv als Dokument %s.', bezeichnung,
                        ablage.archiv_id)
            return vermerken(ablage.archiv_id)
        _aufgabe_setzen(objekt, ablage.aufgabe)
        logger.info('%s ans Archiv übergeben (Aufgabe %s).', bezeichnung,
                    ablage.aufgabe)
        if not warten:
            return objekt
    return _aufgabe_aufloesen(objekt, bezeichnung, vermerken)


def _aufgabe_setzen(objekt, aufgabe: str) -> None:
    type(objekt)._base_manager.filter(pk=objekt.pk).update(
        archiv_aufgabe=aufgabe)
    objekt.archiv_aufgabe = aufgabe


def _aufgabe_aufloesen(objekt, bezeichnung: str,
                       vermerken: Callable[[int], object]):
    """Fragt die Aufgabe bis ``PAPERLESS_WARTEZEIT`` ab. Ohne Ergebnis bleibt
    die Task-ID gesetzt, und der nächste Lauf fragt erneut."""
    grenze = time.monotonic() + settings.PAPERLESS_WARTEZEIT
    while True:
        zustand, nummer, meldung = archiv.aufgabe_abfragen(
            objekt.archiv_aufgabe)
        if zustand == 'success':
            # Zusammen, weil ohne Task-ID und Dokumentnummer der nächste
            # Lauf ein zweites Mal hochlüde.
            with transaction.atomic():
                ergebnis = vermerken(nummer)
                type(objekt)._base_manager.filter(pk=objekt.pk).update(
                    archiv_aufgabe='')
            ergebnis.archiv_aufgabe = ''
            logger.info('%s liegt im Archiv als Dokument %s.', bezeichnung,
                        nummer)
            return ergebnis
        if zustand == 'failure':
            # Nur nach einem fehlgeschlagenen Task ist ein neuer Upload
            # sicher; deshalb wird die Task-ID nur hier gelöscht.
            _aufgabe_setzen(objekt, '')
            raise ArchivFehler(
                f'{bezeichnung}: Das Archiv hat abgelehnt; {meldung}')
        if zustand == 'unbekannt':
            # Kein neuer Upload, weil ein von Paperless gelöschter Task nicht
            # bedeutet, dass das Dokument fehlt.
            logger.warning(
                '%s: Das Archiv kennt Aufgabe %s nicht mehr. Bitte dort '
                'nachsehen, ob das Dokument vorhanden ist, und den Vermerk '
                'von Hand setzen.', bezeichnung, objekt.archiv_aufgabe)
            return objekt
        if time.monotonic() >= grenze:
            logger.info(
                '%s: Das Archiv verarbeitet noch (Aufgabe %s). Die '
                'Dokumentnummer holt der nächste Lauf.', bezeichnung,
                objekt.archiv_aufgabe)
            return objekt
        time.sleep(1)
