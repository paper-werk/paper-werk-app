"""Archiv in einer Nextcloud, per WebDAV.

Ablage unter ``<NEXTCLOUD_ORDNER>/<Jahr>/<Dokumenttyp>/<Titel>.pdf`` im
Konto ``NEXTCLOUD_BENUTZER``. Der Upload ist synchron: Nach dem ``PUT``
steht die Datei-ID (``oc:fileid``) fest und wird ``archiv_id``. Sie bleibt
gleich, wenn ein Benutzer die Datei verschiebt oder umbenennt; die Ansicht
``/f/<id>`` findet sie weiter.

Verhalten von Nextcloud (geprüft mit 35.0.4):

* ``MKCOL`` legt je Aufruf eine Ebene an und antwortet 405, wenn der Ordner
  existiert.
* ``PUT`` mit ``If-None-Match: *`` überschreibt nicht und antwortet 412,
  wenn die Datei existiert. Ein Überschreiben erzeugte in Nextcloud eine neue
  Version derselben Datei-ID; ein zweiter Beleg gleichen Titels hätte die
  ID des ersten.
* Eigene WebDAV-Properties (``PROPPATCH``) bleiben beim Verschieben
  erhalten. Benutzer sehen sie nicht; sie dienen Auswertungen und dem
  Wiederfinden.
* Gelöschte Dateien liegen im Papierkorb des Kontos.

Liegt unter dem Zielnamen schon eine Datei mit gleichem Inhalt, war es ein
früherer Versuch desselben Uploads (etwa ein Abbruch vor dem Speichern der
ID), und ihre ID wird übernommen. Bei anderem Inhalt erhält die neue Datei
den Zusatz " (2)", " (3)" usw.
"""

import hashlib
import logging
import re
import xml.etree.ElementTree as ET
from urllib.parse import quote
from xml.sax.saxutils import escape

import requests
from django.conf import settings
from django.utils import timezone

from .gemeinsam import Ablage, ArchivFehler, Metadaten

logger = logging.getLogger(__name__)

#: Namensraum der eigenen WebDAV-Properties.
NAMENSRAUM = 'https://paper-werk.de/ns'

_NS = {'d': 'DAV:', 'oc': 'http://owncloud.org/ns', 'pw': NAMENSRAUM}

#: Zeichen, die Nextcloud oder die Sync-Clients unter Windows nicht
#: annehmen.
_UNZULAESSIG = re.compile(r'[\\/:*?"<>|\x00-\x1f]')

#: Obergrenze für Zusätze " (n)" gleichnamiger Dateien.
_MAX_VERSUCHE = 50


def ist_eingerichtet() -> bool:
    """Ob URL, Benutzer und Passwort gesetzt sind."""
    return bool(settings.NEXTCLOUD_URL and settings.NEXTCLOUD_BENUTZER
                and settings.NEXTCLOUD_PASSWORT)


def adresse(archiv_id: int) -> str:
    """URL der Datei für den Browser (``/f/<id>``), nach Anmeldung in der
    Dateiansicht. ``NEXTCLOUD_ANSICHT_URL`` hat Vorrang, weil
    ``NEXTCLOUD_URL`` eine Adresse aus Sicht des Servers sein kann."""
    basis = settings.NEXTCLOUD_ANSICHT_URL or settings.NEXTCLOUD_URL
    if not basis:
        return ''
    return f'{basis}/f/{archiv_id}'


def dateiname(titel: str) -> str:
    """Dateiname ohne Endung aus dem Titel, ohne unzulässige Zeichen."""
    name = _UNZULAESSIG.sub('_', titel)
    name = ' '.join(name.split())[:180].strip(' .')
    return name or 'Dokument'


def ordner(metadaten: Metadaten) -> list[str]:
    """Ordnerpfad als Liste: Wurzel, Jahr des Dokuments, Dokumenttyp."""
    wurzel = [teil for teil in settings.NEXTCLOUD_ORDNER.split('/') if teil]
    jahr = (metadaten.datum or timezone.localdate()).year
    typ = dateiname(metadaten.dokumenttyp) if metadaten.dokumenttyp else 'Sonstiges'
    return [*wurzel, str(jahr), typ]


def _url(teile: list[str]) -> str:
    """WebDAV-URL eines Pfads im Konto, jede Ebene einzeln kodiert."""
    benutzer = quote(settings.NEXTCLOUD_BENUTZER, safe='')
    pfad = '/'.join(quote(teil, safe='') for teil in teile)
    return f'{settings.NEXTCLOUD_URL}/remote.php/dav/files/{benutzer}/{pfad}'


def _anfrage(methode: str, url: str, **optionen) -> requests.Response:
    """WebDAV-Anfrage mit Anmeldung und Timeout; Netzfehler werden zu
    ``ArchivFehler``, HTTP-Status prüft der Aufrufer."""
    try:
        return requests.request(
            methode, url,
            auth=(settings.NEXTCLOUD_BENUTZER, settings.NEXTCLOUD_PASSWORT),
            timeout=settings.NEXTCLOUD_TIMEOUT, **optionen)
    except requests.RequestException as fehler:
        raise ArchivFehler(f'{methode} {url} scheiterte: {fehler}') from fehler


def _ordner_anlegen(teile: list[str]) -> None:
    """Legt den Ordnerpfad Ebene für Ebene an; vorhandene Ebenen (405)
    sind kein Fehler."""
    for ende in range(1, len(teile) + 1):
        antwort = _anfrage('MKCOL', _url(teile[:ende]))
        if antwort.status_code not in (201, 405):
            raise ArchivFehler(
                f'Ordner {"/".join(teile[:ende])} ließ sich nicht anlegen '
                f'(HTTP {antwort.status_code}).')


def _gleicher_inhalt(url: str, inhalt: bytes) -> bool:
    """Ob die vorhandene Datei unter ``url`` denselben Inhalt hat."""
    antwort = _anfrage('GET', url)
    if antwort.status_code != 200:
        return False
    return (hashlib.sha256(antwort.content).digest()
            == hashlib.sha256(inhalt).digest())


def datei_id(url: str) -> int:
    """``oc:fileid`` der Datei unter ``url``."""
    anfrage = ('<?xml version="1.0"?>'
               '<d:propfind xmlns:d="DAV:" xmlns:oc="http://owncloud.org/ns">'
               '<d:prop><oc:fileid/></d:prop></d:propfind>')
    antwort = _anfrage('PROPFIND', url, data=anfrage.encode(),
                       headers={'Depth': '0',
                                'Content-Type': 'application/xml'})
    if antwort.status_code != 207:
        raise ArchivFehler(
            f'Die Datei-ID ließ sich nicht lesen (HTTP {antwort.status_code}).')
    try:
        wert = ET.fromstring(antwort.content).findtext('.//oc:fileid',
                                                       namespaces=_NS)
        return int(wert)
    except (ET.ParseError, TypeError, ValueError) as fehler:
        raise ArchivFehler(
            'Die Antwort enthält keine Datei-ID.') from fehler


def eigenschaften(metadaten: Metadaten) -> dict[str, str]:
    """WebDAV-Properties aus den Metadaten, nur mit Werten."""
    werte = {
        'titel': metadaten.titel,
        'dokumenttyp': metadaten.dokumenttyp,
        'datum': metadaten.datum.isoformat() if metadaten.datum else '',
        'korrespondent': metadaten.korrespondent,
        'belegnummer': metadaten.belegnummer,
        'projektnummer': metadaten.projektnummer,
        'gesamtbetrag': ('' if metadaten.gesamtbetrag is None
                         else f'{metadaten.gesamtbetrag:.2f}'),
        'faellig_am': (metadaten.faellig_am.isoformat()
                       if metadaten.faellig_am else ''),
    }
    return {name: wert for name, wert in werte.items() if wert}


def _eigenschaften_setzen(url: str, metadaten: Metadaten) -> None:
    """Schreibt die Properties. Scheitert es, bleibt die Datei abgelegt;
    die Properties sind eine Zugabe und kein Teil der Archivierung."""
    werte = eigenschaften(metadaten)
    props = ''.join(f'<pw:{name}>{escape(wert)}</pw:{name}>'
                    for name, wert in werte.items())
    anfrage = ('<?xml version="1.0"?>'
               f'<d:propertyupdate xmlns:d="DAV:" xmlns:pw="{NAMENSRAUM}">'
               f'<d:set><d:prop>{props}</d:prop></d:set></d:propertyupdate>')
    try:
        antwort = _anfrage('PROPPATCH', url, data=anfrage.encode(),
                           headers={'Content-Type': 'application/xml'})
    except ArchivFehler as fehler:
        logger.warning('Archiv: Eigenschaften von %s nicht gesetzt: %s',
                       url, fehler)
        return
    if antwort.status_code != 207:
        logger.warning('Archiv: Eigenschaften von %s nicht gesetzt (HTTP %s).',
                       url, antwort.status_code)


def ablegen(dateiname_alt: str, inhalt: bytes, metadaten: Metadaten, *,
            bezeichnung: str) -> Ablage:
    """Lädt das PDF hoch und gibt die Datei-ID zurück.

    ``dateiname_alt`` (Name in ``media/``) gilt nur, wenn der Titel fehlt.
    """
    teile = ordner(metadaten)
    _ordner_anlegen(teile)

    stamm = dateiname(metadaten.titel or dateiname_alt.rsplit('.', 1)[0])
    for versuch in range(1, _MAX_VERSUCHE + 1):
        name = stamm if versuch == 1 else f'{stamm} ({versuch})'
        url = _url([*teile, f'{name}.pdf'])
        antwort = _anfrage('PUT', url, data=inhalt, headers={
            'If-None-Match': '*', 'Content-Type': 'application/pdf'})
        if antwort.status_code in (201, 204):
            break
        if antwort.status_code == 412:
            if _gleicher_inhalt(url, inhalt):
                logger.info('Archiv: %s lag schon unter %s.', bezeichnung, url)
                break
            continue
        raise ArchivFehler(
            f'{bezeichnung} ließ sich nicht ablegen (HTTP '
            f'{antwort.status_code}).')
    else:
        raise ArchivFehler(
            f'{bezeichnung}: Unter "{stamm}" liegen schon {_MAX_VERSUCHE} '
            f'Dateien mit anderem Inhalt.')

    nummer = datei_id(url)
    _eigenschaften_setzen(url, metadaten)
    return Ablage(archiv_id=nummer)


def aufgabe_abfragen(aufgabe: str) -> tuple[str, int | None, str]:
    """Nextcloud arbeitet synchron und vergibt keine Aufgaben. Eine
    Aufgabe am Datensatz stammt aus einem anderen Archiv."""
    return 'unbekannt', None, (
        f'Aufgabe {aufgabe} stammt nicht aus Nextcloud; Nextcloud vergibt '
        f'keine Aufgaben.')
