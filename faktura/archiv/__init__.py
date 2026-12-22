"""Archiv: Kopie erzeugter PDFs in einem Dokumentensystem. Wann ein Beleg
archiviert wird, entscheidet ``services``.

Maßgeblich bleiben die Dateien in ``media/`` mit ihren Prüfsummen
(``pruefe_belegarchiv``), weil Benutzer im Archiv Dokumente löschen können.

Systeme, gewählt mit ``ARCHIV_SYSTEM``:

``paperless``  Paperless-ngx (``paperless.py``), asynchron mit Task-ID.
               Gilt auch ohne ``ARCHIV_SYSTEM``, wenn
               ``PAPERLESS_ARCHIVIERUNG`` gesetzt ist.
``nextcloud``  Nextcloud per WebDAV (``nextcloud.py``), synchron.
leer           keine Archivierung.

Jedes System bietet ``ist_eingerichtet()``, ``ablegen(dateiname, inhalt,
metadaten, bezeichnung=...) -> Ablage``, ``aufgabe_abfragen(aufgabe)`` und
``adresse(archiv_id)``. Aufrufer verwenden nur dieses Modul.
"""

from django.conf import settings

from ..models import Beleg, BelegTyp
from . import nextcloud, paperless
from .gemeinsam import Ablage, ArchivFehler, Metadaten

# Namen der Custom Fields und Tags in Paperless, für den Eingangsweg
# (erfassung) und paperless_einrichten.
from .paperless import (
    FELD_FAELLIG_AM,
    FELD_GESAMTBETRAG,
    FELD_NETTOBETRAG,
    FELD_PROJEKTNUMMER,
    FELD_RECHNUNGSDATUM,
    FELD_RECHNUNGSNUMMER,
    TAG_ERECHNUNG,
    TAG_GESENDET,
    TAG_SENDEN,
)

__all__ = [
    'Ablage', 'ArchivFehler', 'Metadaten', 'DOKUMENTTYPEN', 'SYSTEME',
    'FELD_FAELLIG_AM', 'FELD_GESAMTBETRAG', 'FELD_NETTOBETRAG',
    'FELD_PROJEKTNUMMER', 'FELD_RECHNUNGSDATUM', 'FELD_RECHNUNGSNUMMER',
    'TAG_ERECHNUNG', 'TAG_GESENDET', 'TAG_SENDEN',
    'ablegen', 'aufgabe_abfragen', 'dokument_adresse', 'hochladen',
    'ist_eingerichtet', 'metadaten_fuer', 'system', 'systemname',
]

SYSTEME = {'paperless': paperless, 'nextcloud': nextcloud}

#: Dokumenttyp je Belegart, mit den Namen des Starterpakets von Paperless;
#: in Nextcloud der Platzhalter ``{dokumenttyp}`` und der Schlüssel von
#: ``NEXTCLOUD_PFAD_JE_DOKUMENTTYP``. Rechnung, Storno, Korrektur und
#: Mahnung teilen einen Typ, weil das Archiv nach Buchungsrelevanz ordnet;
#: gesucht wird über die Nummer im Titel.
#
# Im Code; wird ein Typ in Paperless umbenannt, entstehen Dokumente ohne Typ
# (mit Warnung). Langfristig gehört die Zuordnung in den Admin.
DOKUMENTTYPEN = {
    BelegTyp.ANGEBOT: 'Angebot',
    # Bezeichnung wie auf dem Beleg.
    BelegTyp.AUFTRAG: 'Auftragsbestätigung',
    BelegTyp.LIEFERSCHEIN: 'Lieferschein',
    BelegTyp.REGIEBERICHT: 'Regiebericht',
    BelegTyp.RECHNUNG: 'Rechnung',
    BelegTyp.STORNO: 'Rechnung',
    BelegTyp.GUTSCHRIFT: 'Rechnung',
    BelegTyp.MAHNUNG: 'Rechnung',
}


def systemname() -> str:
    """Name des gewählten Systems oder ''.

    ``PAPERLESS_ARCHIVIERUNG`` ohne ``ARCHIV_SYSTEM`` bedeutet Paperless, damit
    bestehende Installationen ohne Änderung der Konfiguration weiterlaufen.
    """
    name = (settings.ARCHIV_SYSTEM or '').strip().lower()
    if not name and settings.PAPERLESS_ARCHIVIERUNG:
        return 'paperless'
    return name


def system():
    """Modul des gewählten Systems oder None.

    Ein unbekannter Name ist ein Konfigurationsfehler und wird nicht
    stillschweigend als "aus" behandelt.
    """
    name = systemname()
    if not name:
        return None
    try:
        return SYSTEME[name]
    except KeyError:
        raise ArchivFehler(
            f'ARCHIV_SYSTEM="{name}" ist unbekannt; erlaubt sind '
            f'{", ".join(SYSTEME)} oder leer.') from None


def ist_eingerichtet() -> bool:
    """Ob ein System gewählt und vollständig konfiguriert ist. Ohne diese
    Prüfung führte eine leere URL bei jedem Festschreiben zu einem
    Fehler."""
    gewaehlt = system()
    return bool(gewaehlt and gewaehlt.ist_eingerichtet())


def ablegen(dateiname: str, inhalt: bytes, metadaten: Metadaten, *,
            bezeichnung: str) -> Ablage:
    """Lädt ein PDF ins gewählte Archiv. Auch für Dokumente anderer Apps
    (Monatsliste der Arbeitszeit); ``bezeichnung`` erscheint in
    Fehlermeldungen."""
    gewaehlt = system()
    if gewaehlt is None:
        raise ArchivFehler('Kein Archiv eingerichtet (ARCHIV_SYSTEM).')
    return gewaehlt.ablegen(dateiname, inhalt, metadaten,
                            bezeichnung=bezeichnung)


def aufgabe_abfragen(aufgabe: str) -> tuple[str, int | None, str]:
    """Stand einer Aufgabe: ``(zustand, archiv_id, meldung)`` mit
    ``zustand`` in ``pending``, ``started``, ``success``, ``failure``,
    ``unbekannt``. Siehe ``paperless.aufgabe_abfragen``."""
    gewaehlt = system()
    if gewaehlt is None:
        raise ArchivFehler('Kein Archiv eingerichtet (ARCHIV_SYSTEM).')
    return gewaehlt.aufgabe_abfragen(aufgabe)


def dokument_adresse(objekt) -> str:
    """URL des Archivdokuments für den Browser, leer ohne Archivierung.
    Für alle Objekte mit ``archiv_id``, auch Eingangsrechnungen und
    Monatslisten."""
    if not objekt.archiv_id:
        return ''
    try:
        gewaehlt = system()
    except ArchivFehler:
        # Ein Link ist es nicht wert, die Seite scheitern zu lassen.
        return ''
    if gewaehlt is None:
        # Ohne gewähltes System bleiben vorhandene Verweise auf Paperless
        # bedienbar, wie vor der Auswahl über ARCHIV_SYSTEM.
        gewaehlt = paperless
    return gewaehlt.adresse(objekt.archiv_id)


def _kunde(beleg: Beleg):
    """Kunde des Belegs, direkt oder über das Projekt
    (``services.anschriftgeber``)."""
    from .. import services
    return services.anschriftgeber(beleg)


def _titel(beleg: Beleg) -> str:
    """Titel im Archiv: Belegnummer, nach der gesucht wird, dann der Kunde."""
    teile = [beleg.get_typ_display(), beleg.nummer or f'(Entwurf {beleg.pk})']
    if kunde := _kunde(beleg):
        teile.append(f'- {kunde}')
    return ' '.join(teile)


def metadaten_fuer(beleg: Beleg) -> Metadaten:
    """Metadaten eines Belegs."""
    # Lokaler Import, weil services archiv importiert.
    from .. import services

    kunde = _kunde(beleg)
    projekt = beleg.projekt if beleg.projekt_id else None
    return Metadaten(
        titel=_titel(beleg),
        dokumenttyp=DOKUMENTTYPEN.get(beleg.typ, ''),
        belegart=beleg.get_typ_display(),
        datum=beleg.belegdatum,
        korrespondent=kunde.name if kunde else '',
        kundennummer=kunde.nummer if kunde else '',
        belegnummer=beleg.nummer or '',
        projektnummer=projekt.nummer if projekt else '',
        projekt=projekt.bezeichnung if projekt else '',
        # Nur bei Wertbelegen, weil ein Lieferschein keine Preise zeigt.
        gesamtbetrag=(services.belegsummen(beleg).brutto
                      if beleg.ist_wertbeleg else None),
        faellig_am=beleg.faellig_am,
    )


def hochladen(beleg: Beleg) -> Ablage:
    """Lädt das PDF eines Belegs ins Archiv."""
    if not beleg.pdf:
        raise ArchivFehler(
            f'{beleg} hat kein Dokument. Ein Beleg wird beim Festschreiben '
            f'archiviert, nicht davor.'
        )
    try:
        beleg.pdf.open('rb')
        try:
            inhalt = beleg.pdf.read()
        finally:
            beleg.pdf.close()
    except FileNotFoundError as fehler:
        raise ArchivFehler(
            f'{beleg}: Das Dokument ist vermerkt, die Datei fehlt aber im '
            f'Ablageverzeichnis.'
        ) from fehler
    return ablegen(beleg.pdf.name.rsplit('/', 1)[-1], inhalt,
                   metadaten_fuer(beleg), bezeichnung=str(beleg))
