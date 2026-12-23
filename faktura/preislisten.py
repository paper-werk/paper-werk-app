"""Preislisten der Lieferanten: Format, Rabatt und Gültigkeit.

Ein Leser übersetzt die Originaldatei eines Lieferanten in eine
``Preisliste``. Er wird mit ``core.erweiterungen.preislistenformat``
registriert und am Lieferanten gewählt (``Kontakt.preislistenformat``).
Abgleich, Prüfung und Vorschau sind dieselben wie bei einer Datei mit den
Spalten der Vorlage (``katalogimport.ArtikelResource``).
"""

import logging
from collections.abc import Iterator
from dataclasses import dataclass, fields
from datetime import date
from decimal import Decimal

from core import erweiterungen, rechnen

logger = logging.getLogger(__name__)

#: Nachkommastellen eines Einkaufspreises.
EINKAUFSPREIS_STUFE = Decimal('0.0001')

#: So viele Zeilen vom Anfang der Datei dürfen vor der Kopfzeile stehen.
ZEILEN_BIS_ZUM_KOPF = 20


class ImportAbgelehnt(ValueError):
    """Die Datei als Ganzes ist nicht einlesbar."""


@dataclass(frozen=True, kw_only=True)
class Preiszeile:
    """Ein Artikel. Die Werte sind Zellinhalte und werden wie die einer
    Vorlage gelesen und geprüft.

    Preis ist entweder ``einkaufspreis`` oder ``listenpreis``; aus dem
    Listenpreis wird mit dem Rabatt am Lieferanten der Einkaufspreis (R-210).
    ``verpackungseinheit`` gehört zum Schlüssel des Artikels. Sie bleibt leer
    bei Listen, in denen jede Artikelnummer nur einmal vorkommt: Eine
    geänderte Packungsgröße ergäbe sonst einen neuen Artikel.
    """

    #: Zeile der Originaldatei, für Fehlermeldungen.
    nummer: int
    artikelnummer: object
    bezeichnung: object
    einheit: object
    einkaufspreis: object = None
    listenpreis: object = None
    rabattgruppe: object = None
    langtext: object = None
    verpackungseinheit: object = None


#: Spalten, die ein Leser füllt.
SPALTEN = tuple(f.name for f in fields(Preiszeile) if f.name != 'nummer')


@dataclass(frozen=True)
class Preisliste:
    zeilen: list[Preiszeile]
    gueltig_ab: date | None = None
    gueltig_bis: date | None = None


def lesen(schluessel: str, dataset) -> tuple[str, Preisliste]:
    """Name des Formats und Inhalt der Datei.

    ``dataset`` ist das ``tablib.Dataset`` der Originaldatei, Zeile 1 in
    ``headers``. ``ImportAbgelehnt``, wenn das Format nicht installiert ist
    oder nicht zur Datei passt.
    """
    format_ = erweiterungen.preislistenformate().get(schluessel)
    if format_ is None:
        raise ImportAbgelehnt(
            f'Format „{schluessel}“ ist nicht installiert. Am Lieferanten ein '
            f'anderes wählen.')
    try:
        return format_.name, format_.leser(dataset)
    except ImportAbgelehnt as e:
        raise ImportAbgelehnt(
            f'Keine Preisliste im Format „{format_.name}“. {e}') from e
    except Exception as e:
        # Fremder Code auf einer fremden Datei: Der Benutzer braucht das
        # Format, die Ursache steht im Log.
        logger.exception('Preislistenformat %s', schluessel)
        raise ImportAbgelehnt(
            f'Keine Preisliste im Format „{format_.name}“.') from e


def zeilen_ab_kopf(dataset, spalten) -> Iterator[tuple[int, dict]]:
    """Zeilen unter der Kopfzeile als Zeilennummer und Werte je Spalte.

    Kopfzeile ist die erste, die alle ``spalten`` enthält; Titelzeilen davor
    und Leerzeilen entfallen. Weitere Spalten der Datei werden mitgeliefert.
    """
    kopf = None
    for nummer, werte in enumerate([dataset.headers or [], *dataset], 1):
        if kopf is not None:
            if any(str(wert).strip() for wert in werte if wert is not None):
                yield nummer, dict(zip(kopf, werte, strict=False))
            continue
        namen = [str(wert or '').strip() for wert in werte]
        if set(spalten) <= set(namen):
            kopf = namen
        elif nummer >= ZEILEN_BIS_ZUM_KOPF:
            break
    if kopf is None:
        raise ImportAbgelehnt('Erwartete Spalten: ' + ', '.join(spalten))


def einkaufspreis(listenpreis: Decimal, rabatt: Decimal) -> Decimal:
    """R-210."""
    return rechnen.auf_stufe(listenpreis * (100 - rabatt) / 100,
                             EINKAUFSPREIS_STUFE)


def formatauswahl(gewaehlt: str) -> list[tuple[str, str]]:
    """Choices für ``Kontakt.preislistenformat``. Ein gewähltes, nicht mehr
    installiertes Format bleibt in der Auswahl, weil das Sichern des Kontakts
    es sonst leert."""
    formate = erweiterungen.preislistenformate()
    auswahl = [('', 'Spalten der Vorlage')]
    auswahl += sorted(((f.schluessel, f.name) for f in formate.values()),
                      key=lambda eintrag: eintrag[1].lower())
    if gewaehlt and gewaehlt not in formate:
        auswahl.append((gewaehlt, f'{gewaehlt} (nicht installiert)'))
    return auswahl
