"""Importdatei der Arbeitszeit für DATEV LODAS (ASCII-Schnittstelle).

Die Kanzlei liest die Datei in LODAS ein; eine Direktübertragung an DATEV
gibt es nicht. Aufbau nach dem Schnittstellenhandbuch LODAS:

* Textdatei in Windows-1252, Zeilenende CR LF.
* Je Datei ein Mandant und ein Abrechnungsmonat.
* ``[Allgemein]`` mit Ziel, Berater- und Mandantennummer und den Formaten,
  ``[Satzbeschreibung]`` mit Satzart 1 auf ``u_lod_bwd_buchung_standard``,
  ``[Bewegungsdaten]`` mit einer Zeile je Person: Abrechnungszeitraum
  (``01.MM.JJJJ``), Personalnummer, Lohnart, Bearbeitungsschlüssel 1
  (Stunden), Stunden des Monats mit zwei Nachkommastellen (R-197).

Ohne Abschnitt ``[Entfernen]``, weil er auch die in der Kanzlei erfassten
Buchungen des Monats löscht. LODAS hängt Bewegungsdaten an vorhandene an;
eine zweite Übergabe desselben Monats verdoppelt die Stunden.

Das Format ist gegen das Handbuch von 2008 geprüft. Vor dem ersten Einsatz
in einer Kanzlei mit einem Testimport prüfen.
"""

import re
from dataclasses import dataclass
from decimal import Decimal

from core.rechnen import auf_cent
from erfassung.formate import personenname
from faktura.models import Firma

from .monat import Monat, monatssummen

TABELLE = 'u_lod_bwd_buchung_standard'
FELDER = ['abrechnung_zeitraum#bwd', 'pnr#bwd', 'la_eigene#bwd', 'bs_nr#bwd',
          'bs_wert_butab#bwd']
#: Bearbeitungsschlüssel "Stunden".
BS_STUNDEN = 1
KODIERUNG = 'cp1252'
ZEILENENDE = '\r\n'

#: Personalnummer in LODAS: höchstens fünf Ziffern.
PERSONALNUMMER = re.compile(r'^\d{1,5}$')


def stunden(minuten: int) -> Decimal:
    """R-197: Minuten als Stunden, kaufmännisch auf zwei Nachkommastellen."""
    return auf_cent(Decimal(minuten) / 60)


def stunden_text(minuten: int) -> str:
    return f'{stunden(minuten):.2f}'.replace('.', ',')


def fehlende_angaben(firma: Firma | None) -> list[str]:
    """Bezeichnungen der fehlenden Angaben an der eigenen Firma."""
    if firma is None:
        return ['Firma']
    return [firma._meta.get_field(name).verbose_name
            for name in ('datev_beraternummer', 'datev_mandantennummer',
                         'lohnart_arbeitszeit')
            if not getattr(firma, name)]


@dataclass(frozen=True)
class Ausgelassen:
    name: str
    grund: str


@dataclass(frozen=True)
class Datei:
    name: str
    inhalt: bytes
    personen: int
    ausgelassen: list[Ausgelassen]


def ausgelassen(monat: Monat) -> list[Ausgelassen]:
    """Personen mit Arbeitszeit im Monat, die nicht in die Datei kommen."""
    ergebnis = []
    for summe in monatssummen(monat):
        nummer = summe.person.personalnummer
        if not nummer:
            ergebnis.append(Ausgelassen(personenname(summe.person),
                                        'ohne Personalnummer'))
        elif not PERSONALNUMMER.match(nummer):
            ergebnis.append(Ausgelassen(personenname(summe.person),
                                        f'Personalnummer {nummer} ist für '
                                        f'LODAS zu lang oder nicht numerisch'))
    return ergebnis


def datei(monat: Monat) -> Datei:
    """Die Importdatei für ``monat``. Setzt voraus, dass
    ``fehlende_angaben`` leer ist."""
    firma = Firma.aktuelle()
    zeitraum = f'{monat.erster:%d.%m.%Y}'
    zeilen = [
        '[Allgemein]',
        'Ziel=LODAS',
        f'BeraterNr={firma.datev_beraternummer}',
        f'MandantenNr={firma.datev_mandantennummer}',
        'Feldtrennzeichen=;',
        'Zahlenkomma=,',
        'Datumsformat=TT.MM.JJJJ',
        '',
        '[Satzbeschreibung]',
        f'1;{TABELLE};{";".join(FELDER)};',
        '',
        '[Bewegungsdaten]',
    ]
    personen = 0
    summen = sorted(monatssummen(monat),
                    key=lambda s: s.person.personalnummer.zfill(5))
    for summe in summen:
        nummer = summe.person.personalnummer
        if not PERSONALNUMMER.match(nummer) or not summe.summe_minuten:
            continue
        zeilen.append(f'1;{zeitraum};{nummer};{firma.lohnart_arbeitszeit};'
                      f'{BS_STUNDEN};{stunden_text(summe.summe_minuten)};')
        personen += 1

    inhalt = ZEILENENDE.join(zeilen) + ZEILENENDE
    name = (f'LODAS_{firma.datev_beraternummer}_{firma.datev_mandantennummer}'
            f'_{monat.text}.txt')
    return Datei(name, inhalt.encode(KODIERUNG), personen, ausgelassen(monat))
