"""Schreibt die Datenausgabe als ZIP.

Aufbau::

    LIESMICH.txt            Umfang, Format, Auffälligkeiten
    spalten.csv             Bezeichnung, Art und Beschreibung je Spalte
    tabellen/<app>/*.csv    eine Datei je Modell
    dokumente/…             PDF und XML unter ihrem Speicherpfad
    pruefsummen.sha256      SHA-256 aller übrigen Dateien (``sha256sum -c``)

Dazu kommen Dateien, die eine App über ``erweiterungen.ausgabedatei``
beisteuert.

CSV mit Semikolon, Dezimalkomma und UTF-8 mit BOM: so öffnet Excel die Datei
in deutscher Einstellung ohne Import-Assistenten.
"""

import csv
import hashlib
import json
import re
import zipfile
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date, datetime, time
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.db import connection, transaction
from django.template.loader import render_to_string
from django.utils import timezone

from core import erweiterungen
from core.version import VERSION

from .tabellen import Bereich, Spalte, Tabelle, bereiche, protokoll

BLOCK = 1 << 20

#: Zeichen am Anfang eines Textes, mit denen Excel ihn als Formel liest.
#: Telefonnummern (``+49 …``) und negative Zahlen sind ausgenommen.
FORMEL = re.compile(r'^(?:[=@\t\r]|[+-](?![\d\s(]))')

SPALTENKOPF = ('tabelle', 'spalte', 'bezeichnung', 'art', 'verweis',
               'beschreibung')
PROTOKOLLKOPF = ('zeitpunkt', 'benutzer', 'art', 'objektart', 'objekt_id',
                 'objekt', 'text')
VORGANG = {1: 'angelegt', 2: 'geändert', 3: 'gelöscht'}


@dataclass(frozen=True)
class Auswahl:
    """Umfang einer Ausgabe. ``von`` und ``bis`` schließen beide Tage ein und
    gelten für Tabellen mit ``Ausgaberegel.datum``; ``labels=None`` steht für
    alle Bereiche."""

    von: date | None = None
    bis: date | None = None
    labels: tuple[str, ...] | None = None
    dokumente: bool = True

    def bereiche(self) -> list[Bereich]:
        return [b for b in bereiche()
                if self.labels is None or b.schluessel in self.labels]

    def tabellen(self) -> list[Tabelle]:
        """Tabellen der Bereiche, davor die Benutzer, auf die sie
        verweisen."""
        return [Tabelle(get_user_model()),
                *(t for b in self.bereiche() for t in b.tabellen)]


@dataclass
class Bericht:
    """Ergebnis einer Ausgabe."""

    #: ``(Pfad, Titel, Zeilen)`` je Tabelle.
    tabellen: list[tuple[str, str, int]] = field(default_factory=list)
    #: ``(Pfad, Titel)`` der Dateien aus ``erweiterungen.ausgabedatei``.
    weitere: list[tuple[str, str]] = field(default_factory=list)
    dokumente: int = 0
    #: Eingetragene Dateien, die im Speicher fehlen.
    fehlend: list[str] = field(default_factory=list)
    #: Dateien, deren Prüfsumme vom gespeicherten Wert abweicht.
    abweichend: list[str] = field(default_factory=list)

    @property
    def zeilen(self) -> int:
        return sum(anzahl for _, _, anzahl in self.tabellen)


@dataclass(frozen=True)
class Umfang:
    """Zeilen, Dokumente und deren Größe in Byte."""

    zeilen: int
    dokumente: int
    groesse: int


def dateiname(auswahl: Auswahl) -> str:
    zeitraum = ''.join(f'-{wort}-{tag:%Y-%m-%d}' for wort, tag in
                       (('ab', auswahl.von), ('bis', auswahl.bis)) if tag)
    return f'paper-werk-daten-{timezone.localdate():%Y-%m-%d}{zeitraum}.zip'


def _zeitpunkt(wert: datetime) -> str:
    if timezone.is_aware(wert):
        wert = timezone.localtime(wert)
    return f'{wert:%d.%m.%Y %H:%M:%S}'


#: Darstellung je Python-Typ; alles Übrige ist Text.
DARSTELLUNG: dict[type, Callable[..., str]] = {
    bool: lambda wert: 'ja' if wert else 'nein',
    int: str,
    Decimal: lambda wert: f'{wert:f}'.replace('.', ','),
    float: lambda wert: repr(wert).replace('.', ','),
    datetime: _zeitpunkt,
    date: lambda wert: f'{wert:%d.%m.%Y}',
    time: lambda wert: f'{wert:%H:%M}',
    dict: lambda wert: json.dumps(wert, ensure_ascii=False),
    list: lambda wert: json.dumps(wert, ensure_ascii=False),
}


def _text(wert, spalte: Spalte | None = None) -> str:
    """Wert als Text für die CSV-Datei."""
    if wert is None or wert == '':
        return ''
    if spalte is not None and spalte.auswahl:
        wert = spalte.auswahl.get(wert, wert)
    if darstellung := DARSTELLUNG.get(type(wert)):
        return darstellung(wert)
    text = str(wert)
    if spalte is not None:
        if spalte.art == 'Zahl':
            return text.replace('.', ',')
        if spalte.art == 'Datei':
            text = f'dokumente/{text}'
    return f"'{text}" if FORMEL.match(text) else text


class _Schreiber:
    """Schreibt Einträge ins ZIP und sammelt ihre Prüfsummen."""

    def __init__(self, ziel):
        self.zip = zipfile.ZipFile(ziel, 'w', allowZip64=True)
        self.pruefsummen: dict[str, str] = {}
        self.zeit = timezone.localtime().timetuple()[:6]

    @contextmanager
    def eintrag(self, pfad: str, *, komprimiert: bool = True):
        """Liefert eine Funktion ``schreiben(bytes)`` für den Eintrag."""
        info = zipfile.ZipInfo(pfad, date_time=self.zeit)
        info.compress_type = (zipfile.ZIP_DEFLATED if komprimiert
                              else zipfile.ZIP_STORED)
        info.external_attr = 0o644 << 16
        pruefsumme = hashlib.sha256()
        with self.zip.open(info, 'w', force_zip64=True) as datei:
            def schreiben(daten: bytes) -> None:
                pruefsumme.update(daten)
                datei.write(daten)
            yield schreiben
        self.pruefsummen[pfad] = pruefsumme.hexdigest()

    def datei(self, pfad: str, inhalt: bytes) -> None:
        with self.eintrag(pfad) as schreiben:
            schreiben(inhalt)

    def tabelle(self, pfad: str, kopf: Iterable[str],
                zeilen: Iterable[Iterable[str]]) -> int:
        """Schreibt eine CSV-Datei und gibt die Anzahl der Zeilen zurück."""
        anzahl = 0
        with self.eintrag(pfad) as schreiben:
            class Ausgabe:
                @staticmethod
                def write(text: str) -> None:
                    schreiben(text.encode('utf-8'))

            schreiben(b'\xef\xbb\xbf')
            tabelle = csv.writer(Ausgabe, delimiter=';')
            tabelle.writerow(kopf)
            for zeile in zeilen:
                tabelle.writerow(zeile)
                anzahl += 1
        return anzahl

    def schliessen(self) -> None:
        zeilen = ''.join(f'{summe}  {pfad}\n'
                         for pfad, summe in self.pruefsummen.items())
        self.zip.writestr(zipfile.ZipInfo('pruefsummen.sha256', self.zeit),
                          zeilen.encode('utf-8'))
        self.zip.close()


def _dokumente(auswahl: Auswahl) -> Iterator[tuple]:
    """``(Speicher, Name, gespeicherte Prüfsumme oder '')`` ohne Wiederholungen.

    Die Prüfsumme steht nach Konvention in ``<feld>_sha256``.
    """
    gesehen = set()
    for tabelle in auswahl.tabellen():
        felder = {f.name for f in tabelle.meta.concrete_fields}
        for feld in tabelle.dateifelder:
            summe = f'{feld.name}_sha256'
            spalten = [feld.name, *([summe] if summe in felder else [])]
            menge = (tabelle.datensaetze(auswahl.von, auswahl.bis)
                     .exclude(**{f'{feld.name}__isnull': True})
                     .exclude(**{feld.name: ''}).order_by('pk'))
            for name, *rest in menge.values_list(*spalten).iterator(
                    chunk_size=2000):
                if name not in gesehen:
                    gesehen.add(name)
                    yield feld.storage, name, (rest[0] if rest else '')


def umfang(auswahl: Auswahl) -> Umfang:
    """Umfang einer Auswahl, ohne Zeilen und Dokumente zu laden."""
    zeilen = protokoll([b.schluessel for b in auswahl.bereiche()],
                       auswahl.von, auswahl.bis).count()
    zeilen += sum(t.datensaetze(auswahl.von, auswahl.bis).count()
                  for t in auswahl.tabellen())
    anzahl = groesse = 0
    if auswahl.dokumente:
        for speicher, name, _ in _dokumente(auswahl):
            anzahl += 1
            try:
                groesse += speicher.size(name)
            except OSError:
                pass
    return Umfang(zeilen, anzahl, groesse)


def _dokumente_schreiben(schreiber: _Schreiber, auswahl: Auswahl,
                         bericht: Bericht) -> None:
    for speicher, name, erwartet in _dokumente(auswahl):
        pfad = f'dokumente/{name}'
        try:
            quelle = speicher.open(name, 'rb')
        except OSError:
            bericht.fehlend.append(pfad)
            continue
        # PDFs sind schon komprimiert.
        with quelle, schreiber.eintrag(
                pfad, komprimiert=not name.endswith('.pdf')) as schreiben:
            while block := quelle.read(BLOCK):
                schreiben(block)
        bericht.dokumente += 1
        if erwartet and schreiber.pruefsummen[pfad] != erwartet:
            bericht.abweichend.append(pfad)


@contextmanager
def _momentaufnahme():
    """Liest alle Tabellen im selben Stand. Innerhalb einer Transaktion
    (Tests) ist die Isolationsstufe nicht mehr änderbar."""
    if connection.in_atomic_block:
        yield
        return
    with transaction.atomic(), connection.cursor() as zeiger:
        zeiger.execute(
            'SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
        yield


def ausgeben(ziel, auswahl: Auswahl | None = None) -> Bericht:
    """Schreibt die Ausgabe in die Binärdatei ``ziel``.

    Fehlende und veränderte Dokumente brechen die Ausgabe nicht ab; sie stehen
    im Bericht und in ``LIESMICH.txt``.
    """
    auswahl = auswahl or Auswahl()
    bericht = Bericht()
    schreiber = _Schreiber(ziel)
    beschreibung: list[tuple[str, ...]] = []

    with _momentaufnahme():
        for tabelle in auswahl.tabellen():
            spalten = [*tabelle.spalten, *tabelle.berechnete]
            pfad = f'tabellen/{tabelle.name}.csv'
            anzahl = schreiber.tabelle(
                pfad, [s.name for s in spalten],
                ([_text(wert, spalte) for wert, spalte
                  in zip(zeile, spalten, strict=True)]
                 for zeile in tabelle.zeilen(auswahl.von, auswahl.bis)))
            bericht.tabellen.append((pfad, tabelle.titel, anzahl))
            beschreibung += [
                (tabelle.name, s.name, s.bezeichnung, s.art, s.verweis,
                 s.beschreibung) for s in spalten]

        labels = [b.schluessel for b in auswahl.bereiche()]
        pfad = 'tabellen/protokoll.csv'
        anzahl = schreiber.tabelle(pfad, PROTOKOLLKOPF, (
            [_text(e.action_time), _text(e.user.get_username()),
             VORGANG.get(e.action_flag, ''), str(e.content_type.name),
             _text(e.object_id), _text(e.object_repr),
             _text(e.get_change_message())]
            for e in protokoll(labels, auswahl.von, auswahl.bis).iterator(
                chunk_size=2000)))
        bericht.tabellen.append((pfad, 'Verlauf der Datensätze', anzahl))

        if auswahl.dokumente:
            _dokumente_schreiben(schreiber, auswahl, bericht)
        for label in labels:
            for erzeugen in erweiterungen.ausgabedateien(label):
                for pfad, titel, inhalt in erzeugen(auswahl):
                    schreiber.datei(pfad, inhalt)
                    bericht.weitere.append((pfad, titel))

    schreiber.tabelle('spalten.csv', SPALTENKOPF, beschreibung)
    schreiber.datei('LIESMICH.txt', render_to_string(
        'core/datenausgabe/liesmich.txt', {
            'auswahl': auswahl,
            'bereiche': auswahl.bereiche(),
            'bericht': bericht,
            'jetzt': timezone.localtime(),
            'app_version': VERSION,
        }).replace('\n', '\r\n').encode('utf-8-sig'))
    schreiber.schliessen()
    return bericht
