"""Dokumente von Lieferanten im Archiv, für Fremdangebote und E-Rechnungen.

Gemeinsamer Ablauf für Modelle mit Datei, ``archiv_id`` und
``archiv_aufgabe``, nach dem Muster von ``faktura.services.beleg_archivieren``.
"""

import logging
import re
from collections.abc import Callable
from dataclasses import dataclass

from django.db import transaction

from faktura import archiv

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Ablageart:
    """Was die Ablage über ein Modell wissen muss."""

    modell: type
    #: Name des ``FileField``.
    datei: str
    #: ``objekt -> archiv.Metadaten``
    metadaten: Callable
    #: Filter für Datensätze, deren Dokument ins Archiv gehört.
    bereit: dict

    def offen(self):
        """Datensätze, deren Dokument noch keine Nummer im Archiv hat."""
        return self.modell.objects.filter(
            archiv_id__isnull=True, **self.bereit).exclude(**{self.datei: ''})

    def anstossen(self, pk: int) -> None:
        """Archiviert nach dem Commit und fängt jede Exception, weil der
        Datensatz schon gespeichert ist; den Upload holt
        ``eingang_archivieren`` nach."""
        def ausfuehren():
            try:
                self.archivieren(pk)
            except Exception:
                logger.exception('Archivierung von %s %s gescheitert.',
                                 self.modell.__name__, pk)
        transaction.on_commit(ausfuehren)

    def archivieren(self, pk: int):
        """Lädt das Dokument hoch oder fragt eine offene Aufgabe einmal ab.
        Idempotent."""
        objekt = self.modell.objects.get(pk=pk)
        if (not archiv.ist_eingerichtet()
                or not self.offen().filter(pk=pk).exists()):
            return objekt

        if objekt.archiv_aufgabe:
            zustand, nummer, meldung = archiv.aufgabe_abfragen(
                objekt.archiv_aufgabe)
            if zustand == 'success':
                return self._vermerken(objekt, archiv_id=nummer)
            if zustand == 'failure':
                # Nur dann erzeugt ein neuer Upload kein Duplikat.
                self._vermerken(objekt)
                raise archiv.ArchivFehler(
                    f'{objekt}: Das Archiv hat abgelehnt; {meldung}')
            return objekt

        feld = getattr(objekt, self.datei)
        with feld.open('rb') as datei:
            inhalt = datei.read()
        ablage = archiv.ablegen(
            feld.name.rsplit('/', 1)[-1], inhalt, self.metadaten(objekt),
            bezeichnung=str(objekt))
        return self._vermerken(objekt, archiv_id=ablage.archiv_id,
                               aufgabe=ablage.aufgabe)

    def _vermerken(self, objekt, *, archiv_id=None, aufgabe=''):
        werte = {'archiv_id': archiv_id, 'archiv_aufgabe': aufgabe}
        if archiv_id and archiv.systemname() == 'paperless':
            # Damit eine Übernahme desselben Dokuments den Datensatz findet.
            werte['paperless_id'] = archiv_id
        self.modell.objects.filter(pk=objekt.pk).update(**werte)
        for name, wert in werte.items():
            setattr(objekt, name, wert)
        return objekt


def dateiname_sauber(name: str, vorgabe: str) -> str:
    """Dateiname ohne Endung und Sonderzeichen für den Speicher."""
    return re.sub(r'[^\w-]+', '_', name.rsplit('.', 1)[0])[:60] or vorgabe


def paperless_bezug(paperless_id: int) -> dict:
    """Felder eines Datensatzes, der aus einem Dokument in Paperless entsteht.
    Ist Paperless das Archiv oder keines gewählt, ist es dasselbe Dokument."""
    if archiv.systemname() in ('', 'paperless'):
        return {'paperless_id': paperless_id, 'archiv_id': paperless_id}
    return {'paperless_id': paperless_id}


def datei_loeschen(datei) -> None:
    """Löscht die Datei eines gelöschten Datensatzes nach dem Commit. Die
    Kopie im Archiv bleibt."""
    if datei:
        speicher, name = datei.storage, datei.name
        transaction.on_commit(lambda: speicher.delete(name))
