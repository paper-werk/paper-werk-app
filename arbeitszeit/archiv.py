"""Monatslisten der Arbeitszeit im Archiv (Paperless).

Derselbe Ablauf wie bei den Belegen (``faktura/services/archivierung.py``):
Beim Monatsabschluss entsteht je Person ein ``Monatslistendokument`` mit
PDF; nach dem Commit wird es ohne Warten hochgeladen. Die Dokumentnummer
setzt ``arbeitszeit_archivieren``. Ist das Archiv nicht erreichbar, bleibt
der Abschluss bestehen, und derselbe Befehl holt den Upload nach.

HTTP-Client, Namensauflösung und Abfrage der Aufgabe kommen aus
``faktura/archiv.py``.
"""

import logging
import time

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from erfassung.formate import personenname
from faktura import archiv
from faktura.archiv import ArchivFehler

from .models import Monatslistendokument, monatsname
from .monat import Monat

logger = logging.getLogger(__name__)

#: Dokumenttyp in Paperless; ``paperless_einrichten`` legt ihn an.
DOKUMENTTYP = 'Arbeitszeitnachweis'


def titel(dokument: Monatslistendokument) -> str:
    """``Arbeitszeit Dezember 2026 Hans Halle (14)``."""
    teile = ['Arbeitszeit', monatsname(dokument.monat),
             personenname(dokument.benutzer)]
    if dokument.benutzer.personalnummer:
        teile.append(f'({dokument.benutzer.personalnummer})')
    return ' '.join(teile)


def hochladen(dokument: Monatslistendokument) -> str:
    """Lädt das PDF hoch und gibt die Task-ID zurück. Datum im Archiv ist
    der letzte Tag des Monats, damit eine Dezemberliste im alten Jahr
    abgelegt wird."""
    monat = Monat(dokument.monat.year, dokument.monat.month)
    felder = {'title': titel(dokument),
              'created': monat.letzter.isoformat()}
    if nummer := archiv.nummer_fuer('document_types', DOKUMENTTYP):
        felder['document_type'] = str(nummer)
    pfad = settings.PAPERLESS_SPEICHERPFAD
    if pfad and (nummer := archiv.nummer_fuer('storage_paths', pfad)):
        felder['storage_path'] = str(nummer)

    try:
        with dokument.pdf.open('rb') as datei:
            inhalt = datei.read()
    except FileNotFoundError as fehler:
        raise ArchivFehler(f'{titel(dokument)}: Die Datei fehlt im '
                           f'Ablageverzeichnis.') from fehler
    return archiv.ablegen(dokument.pdf.name.rsplit('/', 1)[-1], inhalt,
                          felder, bezeichnung=titel(dokument))


def archivieren(dokument_id: int, *, warten: bool = True
                ) -> Monatslistendokument:
    """Lädt die Monatsliste hoch und speichert die Dokumentnummer.

    Idempotent wie ``beleg_archivieren``: mit ``paperless_id`` nichts zu
    tun, mit ``paperless_task_id`` nur die Aufgabe abfragen, sonst
    hochladen.
    """
    dokument = Monatslistendokument.objects.select_related('benutzer').get(
        pk=dokument_id)
    if not archiv.ist_eingerichtet() or dokument.paperless_id is not None:
        return dokument
    if not dokument.paperless_task_id:
        aufgabe = hochladen(dokument)
        Monatslistendokument.objects.filter(pk=dokument.pk).update(
            paperless_task_id=aufgabe)
        dokument.paperless_task_id = aufgabe
        logger.info('%s ans Archiv übergeben (Aufgabe %s).',
                    titel(dokument), aufgabe)
        if not warten:
            return dokument
    return _aufgabe_aufloesen(dokument)


def _aufgabe_aufloesen(dokument: Monatslistendokument
                       ) -> Monatslistendokument:
    """Fragt die Aufgabe bis ``PAPERLESS_WARTEZEIT`` ab. Erfolg setzt
    ``paperless_id``; nur ein Fehlschlag löscht die Task-ID, weil nur dann
    ein neuer Upload kein Duplikat erzeugt."""
    grenze = time.monotonic() + settings.PAPERLESS_WARTEZEIT
    while True:
        zustand, nummer, meldung = archiv.aufgabe_abfragen(
            dokument.paperless_task_id)
        if zustand == 'success':
            jetzt = timezone.now()
            Monatslistendokument.objects.filter(pk=dokument.pk).update(
                paperless_task_id='', paperless_id=nummer,
                archiviert_am=jetzt)
            dokument.paperless_task_id = ''
            dokument.paperless_id = nummer
            dokument.archiviert_am = jetzt
            return dokument
        if zustand == 'failure':
            Monatslistendokument.objects.filter(pk=dokument.pk).update(
                paperless_task_id='')
            dokument.paperless_task_id = ''
            raise ArchivFehler(
                f'{titel(dokument)}: Das Archiv hat abgelehnt; {meldung}')
        if zustand == 'unbekannt':
            logger.warning('%s: Das Archiv kennt Aufgabe %s nicht mehr.',
                           titel(dokument), dokument.paperless_task_id)
            return dokument
        if time.monotonic() >= grenze:
            return dokument
        time.sleep(1)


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
