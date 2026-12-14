"""Typen, die alle Archivsysteme teilen."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal


class ArchivFehler(Exception):
    """Das Archiv war nicht erreichbar oder hat abgelehnt; kapselt
    ``requests``-Fehler für den Aufrufer."""


@dataclass(frozen=True)
class Metadaten:
    """Eigenschaften eines Dokuments, unabhängig vom Archivsystem.

    Jedes System bildet sie auf seine Mittel ab: Paperless auf Dokumenttyp,
    Korrespondent und Custom Fields, Nextcloud auf Ordner, Dateiname und
    WebDAV-Properties. Leere Werte werden nicht übertragen.
    """

    #: Anzeigename und Grundlage des Dateinamens, etwa
    #: "Rechnung R-2026-0042 - Muster GmbH".
    titel: str
    #: Name des Dokumenttyps, etwa "Rechnung" oder "Arbeitszeitnachweis".
    dokumenttyp: str = ''
    #: Belegart, etwa "Stornorechnung"; feiner als der Dokumenttyp.
    belegart: str = ''
    #: Datum des Dokuments; bestimmt das Jahr der Ablage.
    datum: date | None = None
    #: Kunde oder Lieferant.
    korrespondent: str = ''
    kundennummer: str = ''
    belegnummer: str = ''
    projektnummer: str = ''
    #: Bezeichnung des Projekts.
    projekt: str = ''
    #: Person und Personalnummer, etwa bei Arbeitszeitnachweisen.
    person: str = ''
    personalnummer: str = ''
    #: Bruttobetrag in Euro, nur bei Belegen mit Preisen.
    gesamtbetrag: Decimal | None = None
    faellig_am: date | None = None


@dataclass(frozen=True)
class Ablage:
    """Ergebnis eines Uploads.

    Synchrone Systeme (Nextcloud) liefern sofort die ``archiv_id``.
    Asynchrone (Paperless) liefern eine ``aufgabe``, deren Ergebnis
    ``aufgabe_abfragen`` später liefert.
    """

    archiv_id: int | None = None
    aufgabe: str = ''
