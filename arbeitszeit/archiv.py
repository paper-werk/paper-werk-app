"""Monatslisten der Arbeitszeit im Archiv (``faktura/archiv/``).

Derselbe Ablauf wie bei den Belegen (``faktura/services/archivierung.py``):
Beim Monatsabschluss entsteht je Person ein ``Monatslistendokument`` mit
PDF; nach dem Commit wird es ohne Warten hochgeladen. Liefert das Archiv
die Dokumentnummer nicht sofort (Paperless), setzt sie
``arbeitszeit_archivieren``. Ist das Archiv nicht erreichbar, bleibt
der Abschluss bestehen, und derselbe Befehl holt den Upload nach.

Upload und Abfrage der Aufgabe kommen aus ``faktura/archiv/``.
"""

import logging
import time

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from erfassung.formate import personenname
from faktura import archiv
from faktura.archiv import ArchivFehler, Metadaten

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
    """Lädt die Monatsliste hoch und speichert die Dokumentnummer.

    Idempotent wie ``beleg_archivieren``: mit ``archiv_id`` nichts zu
    tun, mit ``archiv_aufgabe`` nur die Aufgabe abfragen, sonst
    hochladen.
    """
    dokument = Monatslistendokument.objects.select_related('benutzer').get(
        pk=dokument_id)
    if not archiv.ist_eingerichtet() or dokument.archiv_id is not None:
        return dokument
    if not dokument.archiv_aufgabe:
        ablage = hochladen(dokument)
        if ablage.archiv_id is not None:
            return _vermerken(dokument, ablage.archiv_id)
        Monatslistendokument.objects.filter(pk=dokument.pk).update(
            archiv_aufgabe=ablage.aufgabe)
        dokument.archiv_aufgabe = ablage.aufgabe
        logger.info('%s ans Archiv übergeben (Aufgabe %s).',
                    titel(dokument), ablage.aufgabe)
        if not warten:
            return dokument
    return _aufgabe_aufloesen(dokument)


def _vermerken(dokument: Monatslistendokument, nummer: int
               ) -> Monatslistendokument:
    """Speichert die Dokumentnummer und leert die Aufgabe."""
    jetzt = timezone.now()
    Monatslistendokument.objects.filter(pk=dokument.pk).update(
        archiv_aufgabe='', archiv_id=nummer, archiviert_am=jetzt)
    dokument.archiv_aufgabe = ''
    dokument.archiv_id = nummer
    dokument.archiviert_am = jetzt
    return dokument


def _aufgabe_aufloesen(dokument: Monatslistendokument
                       ) -> Monatslistendokument:
    """Fragt die Aufgabe bis ``PAPERLESS_WARTEZEIT`` ab. Erfolg setzt
    ``archiv_id``; nur ein Fehlschlag löscht die Task-ID, weil nur dann
    ein neuer Upload kein Duplikat erzeugt."""
    grenze = time.monotonic() + settings.PAPERLESS_WARTEZEIT
    while True:
        zustand, nummer, meldung = archiv.aufgabe_abfragen(
            dokument.archiv_aufgabe)
        if zustand == 'success':
            return _vermerken(dokument, nummer)
        if zustand == 'failure':
            Monatslistendokument.objects.filter(pk=dokument.pk).update(
                archiv_aufgabe='')
            dokument.archiv_aufgabe = ''
            raise ArchivFehler(
                f'{titel(dokument)}: Das Archiv hat abgelehnt; {meldung}')
        if zustand == 'unbekannt':
            logger.warning('%s: Das Archiv kennt Aufgabe %s nicht mehr.',
                           titel(dokument), dokument.archiv_aufgabe)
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
