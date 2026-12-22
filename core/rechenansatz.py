"""Rechenansatz: Rechnung aus Zahlen in einem Eingabefeld, ``(6+6+4,2)*3``.

Grammatik::

    summe   = produkt { ("+" | "-") produkt }
    produkt = faktor { ("*" | "/") faktor }
    faktor  = { "+" | "-" } ( zahl | "(" summe ")" )
    zahl    = Ziffern [ "," Ziffern ] | "," Ziffern

Ein "=" am Anfang wird überlesen (Gewohnheit aus Excel). Der Punkt ist ein
Fehler, weil "1.250" als Tausend oder als Dezimalzahl lesbar ist.

Eigener Parser, weil ``eval`` beliebigen Code ausführt und ``ast`` die
deutsche Schreibweise nicht liest. Gerechnet wird mit ``Fraction``, damit das
Ergebnis genau einmal gerundet wird: ``1/3*6`` ist 2. Verworfen: ``Decimal``,
das jede Division auf 28 Stellen kürzt.
"""

import re
from decimal import Decimal
from fractions import Fraction

#: Zeichen je Ansatz; zugleich ``max_length`` der Felder, die ihn speichern.
MAX_LAENGE = 200

#: Klammerebenen. Der Parser ist rekursiv; ohne Grenze führte eine Eingabe
#: aus lauter "(" zum ``RecursionError``.
MAX_TIEFE = 20

_ZAHL = r'[0-9]+(?:,[0-9]+)?|,[0-9]+'
_TEIL = re.compile(rf'\s*({_ZAHL}|[-+*/()])')
_NUR_ZAHL = re.compile(rf'\s*=?\s*(?:{_ZAHL})\s*')


class AnsatzFehler(ValueError):
    """Der Ansatz ist nicht auswertbar; die Meldung ist für den Benutzer."""


def auswerten(text: str, stellen: int) -> Decimal:
    """Ergebnis des Ansatzes, kaufmännisch auf ``stellen`` gerundet.

    :raises AnsatzFehler: bei ungültiger Rechnung und negativem Ergebnis
    """
    if len(text) > MAX_LAENGE:
        raise AnsatzFehler(f'Höchstens {MAX_LAENGE} Zeichen.')
    leser = _Leser(_zerlegen(text))
    wert = leser.summe()
    if leser.teil is not None:
        raise AnsatzFehler(f'„{leser.teil}“ passt hier nicht.')
    if wert < 0:
        raise AnsatzFehler('Das Ergebnis ist negativ.')
    # Kaufmännisch, ganzzahlig gerechnet: abrunden(x + 1/2). Gilt, weil der
    # Wert nicht negativ ist.
    ganz = (wert * 10 ** stellen + Fraction(1, 2)).__floor__()
    return Decimal(ganz).scaleb(-stellen)


def ist_rechnung(text: str) -> bool:
    """Ob der Text mehr als eine Zahl enthält und als Ansatz aufzubewahren
    ist."""
    return bool(text.strip()) and not _NUR_ZAHL.fullmatch(text)


def _zerlegen(text: str) -> list[str]:
    text = text.strip().removeprefix('=').rstrip()
    if not text:
        raise AnsatzFehler('Zahl oder Rechnung eingeben.')
    teile, ort = [], 0
    while ort < len(text):
        treffer = _TEIL.match(text, ort)
        if treffer is None:
            zeichen = text[ort:].lstrip()[0]
            if zeichen == '.':
                raise AnsatzFehler('Dezimalstellen mit Komma, ohne '
                                   'Tausenderpunkt.')
            raise AnsatzFehler(f'„{zeichen}“ ist hier nicht erlaubt.')
        teile.append(treffer[1])
        ort = treffer.end()
    return teile


class _Leser:
    """Rekursiver Abstieg über die Teile; ``teil`` ist der nächste."""

    def __init__(self, teile: list[str]):
        self._teile = iter(teile)
        self._tiefe = 0
        self._weiter()

    def _weiter(self) -> None:
        self.teil = next(self._teile, None)

    def summe(self) -> Fraction:
        wert = self._produkt()
        while self.teil in ('+', '-'):
            plus = self.teil == '+'
            self._weiter()
            rechts = self._produkt()
            wert = wert + rechts if plus else wert - rechts
        return wert

    def _produkt(self) -> Fraction:
        wert = self._faktor()
        while self.teil in ('*', '/'):
            mal = self.teil == '*'
            self._weiter()
            rechts = self._faktor()
            if not mal and rechts == 0:
                raise AnsatzFehler('Division durch null.')
            wert = wert * rechts if mal else wert / rechts
        return wert

    def _faktor(self) -> Fraction:
        vorzeichen = 1
        while self.teil in ('+', '-'):
            if self.teil == '-':
                vorzeichen = -vorzeichen
            self._weiter()
        if self.teil is None:
            raise AnsatzFehler('Die Rechnung ist unvollständig.')
        if self.teil == '(':
            return vorzeichen * self._klammer()
        if self.teil in ')*/':
            raise AnsatzFehler(f'„{self.teil}“ passt hier nicht.')
        wert = Fraction(self.teil.replace(',', '.'))
        self._weiter()
        return vorzeichen * wert

    def _klammer(self) -> Fraction:
        self._tiefe += 1
        if self._tiefe > MAX_TIEFE:
            raise AnsatzFehler('Zu viele Klammern ineinander.')
        self._weiter()
        wert = self.summe()
        if self.teil != ')':
            raise AnsatzFehler('Es fehlt eine schließende Klammer.')
        self._weiter()
        self._tiefe -= 1
        return wert
