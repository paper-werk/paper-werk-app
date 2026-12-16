"""Archiv in einer Nextcloud, per WebDAV.

Ablage im Konto ``NEXTCLOUD_BENUTZER`` unter dem Pfad aus der Vorlage
``NEXTCLOUD_PFAD`` oder ``NEXTCLOUD_PFAD_<DOKUMENTTYP>`` (Platzhalter siehe
``ERSATZ``, Anleitung in ``docs/nextcloud-pfad.md``). Der Upload ist synchron: Nach dem ``PUT``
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
from string import Formatter
from urllib.parse import quote
from xml.sax.saxutils import escape

import requests
from django.conf import settings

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
    return bereinigen(titel) or 'Dokument'


def bereinigen(text: str) -> str:
    """Eine Pfadebene ohne unzulässige Zeichen, mit einfachen Leerzeichen,
    höchstens 180 Zeichen, ohne Punkte und Leerzeichen am Rand. Kann leer
    sein."""
    text = _UNZULAESSIG.sub('_', text)
    return ' '.join(text.split())[:180].strip(' .')


#: Platzhalter der Pfadvorlage mit dem festen Ersatz für einen leeren Wert.
#: Eine Ebene entfällt nie, damit sich der Pfad allein aus der Vorlage
#: ablesen lässt.
ERSATZ = {
    'jahr': 'ohne Datum',
    'monat': 'ohne Datum',
    'datum': 'ohne Datum',
    'dokumenttyp': 'ohne Dokumenttyp',
    'belegart': 'ohne Belegart',
    'nummer': 'ohne Nummer',
    'titel': 'ohne Titel',
    'kunde': 'ohne Kunde',
    'kundennummer': 'ohne Kundennummer',
    'projektnummer': 'ohne Projektnummer',
    'projekt': 'ohne Projekt',
    'person': 'ohne Person',
    'personalnummer': 'ohne Personalnummer',
}


def vorlage_fuer(dokumenttyp: str) -> tuple[str, str]:
    """``(variable, vorlage)``: die Vorlage des Dokumenttyps, sonst
    ``NEXTCLOUD_PFAD``."""
    eigene = settings.NEXTCLOUD_PFAD_JE_DOKUMENTTYP.get(dokumenttyp)
    if eigene and eigene[1]:
        return eigene
    return 'NEXTCLOUD_PFAD', settings.NEXTCLOUD_PFAD


def vorlagen() -> list[tuple[str, str]]:
    """Alle gesetzten Vorlagen als ``(variable, vorlage)``."""
    return [('NEXTCLOUD_PFAD', settings.NEXTCLOUD_PFAD),
            *(eigene for eigene in
              settings.NEXTCLOUD_PFAD_JE_DOKUMENTTYP.values() if eigene[1])]


def _ebenen(vorlage: str) -> list[list[tuple[str, str | None]]]:
    """Zerlegt die Vorlage in Ebenen aus ``(text, platzhalter)``.

    Ein führender Schrägstrich wird ignoriert. ``ValueError`` bei
    unbekanntem Platzhalter, Formatangabe, leerer Ebene oder fehlendem
    Platzhalter im Dateinamen.
    """
    teile = vorlage.strip().removeprefix('/').split('/')
    ebenen = []
    for teil in teile:
        if not teil.strip(' .'):
            raise ValueError('enthält eine leere Ebene')
        ebene = []
        for text, name, angabe, umwandlung in Formatter().parse(teil):
            if name is not None:
                if name not in ERSATZ:
                    raise ValueError(f'enthält den unbekannten Platzhalter '
                                     f'{{{name}}}')
                if angabe or umwandlung:
                    raise ValueError(f'enthält eine Formatangabe in '
                                     f'{{{name}...}}; erlaubt sind nur '
                                     f'Platzhalter wie {{{name}}}')
            ebene.append((text, name))
        ebenen.append(ebene)
    if all(name is None for _, name in ebenen[-1]):
        raise ValueError('hat keinen Platzhalter im Dateinamen (letzte '
                         'Ebene); alle Dateien hießen gleich')
    return ebenen


def vorlage_pruefen(vorlage: str) -> str:
    """Fehlerbeschreibung der Vorlage oder ''."""
    try:
        _ebenen(vorlage)
    except ValueError as fehler:
        return str(fehler)
    return ''


def werte(metadaten: Metadaten) -> dict[str, str]:
    """Werte der Platzhalter, bereinigt; leere Werte erhalten den Ersatz
    aus ``ERSATZ``."""
    datum = metadaten.datum
    roh = {
        'jahr': f'{datum.year}' if datum else '',
        'monat': f'{datum.month:02d}' if datum else '',
        'datum': datum.isoformat() if datum else '',
        'dokumenttyp': metadaten.dokumenttyp,
        'belegart': metadaten.belegart,
        'nummer': metadaten.belegnummer,
        'titel': metadaten.titel,
        'kunde': metadaten.korrespondent,
        'kundennummer': metadaten.kundennummer,
        'projektnummer': metadaten.projektnummer,
        'projekt': metadaten.projekt,
        'person': metadaten.person,
        'personalnummer': metadaten.personalnummer,
    }
    return {name: bereinigen(wert) or ERSATZ[name]
            for name, wert in roh.items()}


def pfad(metadaten: Metadaten) -> list[str]:
    """Pfad im Konto als Liste der Ebenen; die letzte ist der Dateiname
    ohne Endung."""
    variable, vorlage = vorlage_fuer(metadaten.dokumenttyp)
    try:
        ebenen = _ebenen(vorlage)
    except ValueError as fehler:
        raise ArchivFehler(f'{variable} {fehler}.') from None
    belegt = werte(metadaten)
    return [bereinigen(''.join(text + (belegt[name] if name else '')
                               for text, name in ebene))
            for ebene in ebenen]


def vorlagen_pruefen(app_configs, **kwargs):
    """Systemprüfung (``manage.py check``): meldet fehlerhafte Vorlagen,
    wenn Nextcloud das Archiv ist."""
    from django.core.checks import Error

    from . import systemname

    if systemname() != 'nextcloud':
        return []
    return [Error(f'{variable} {fehler}: "{vorlage}"',
                  hint=f'Erlaubte Platzhalter: '
                       f'{", ".join("{" + n + "}" for n in ERSATZ)}. '
                       f'Siehe docs/nextcloud-pfad.md.',
                  id='paperwerk.E001')
            for variable, vorlage in vorlagen()
            if (fehler := vorlage_pruefen(vorlage))]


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
        'belegart': metadaten.belegart,
        'korrespondent': metadaten.korrespondent,
        'kundennummer': metadaten.kundennummer,
        'belegnummer': metadaten.belegnummer,
        'projektnummer': metadaten.projektnummer,
        'projekt': metadaten.projekt,
        'person': metadaten.person,
        'personalnummer': metadaten.personalnummer,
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

    ``dateiname_alt`` (Name in ``media/``) wird nicht verwendet; der
    Dateiname kommt aus der Vorlage.
    """
    *teile, stamm = pfad(metadaten)
    _ordner_anlegen(teile)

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
