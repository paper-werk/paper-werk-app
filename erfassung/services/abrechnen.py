"""Erfasste Leistung und Fremdleistung in Rechnungen übernehmen.

Drei verschiedene Mengen:

* **Übernehmbar:** abrechenbar und auf keiner Rechnung, auch keinem
  Entwurf, sonst stünde die Zeile doppelt darauf (``abrechnungsvorschau``,
  ``offene_leistungen``).
* **Noch nicht abgerechnet:** auch Zeilen auf einem Entwurf, weil er noch
  nichts fordert (``NOCH_NICHT_ABGERECHNET``, ``entwuerfe_zaehlen=True``).
* **Änderbar:** nur Zeilen auf keiner Rechnung
  (``Erfassungszeile.ist_gesperrt``).

Auf die Viertelstunde gerundet wird die Summe je Leistung, nie die einzelne
Zeile.
"""

import os
import re
from dataclasses import dataclass, field
from decimal import Decimal

from django.db import transaction
from django.db.models import Q

from core import erweiterungen, rechnen
from faktura.models import (
    Beleg,
    Belegposition,
    BelegStatus,
    BelegTyp,
    Leistungsart,
    Rechnungsart,
    Zeilenart,
)
from faktura.models import einheit as einheit_tabelle

from ..formate import dauer_zeigen, personenname
from ..models import Erfassungszeile, Fremdleistung, Zustand
from .fehler import MehrereProjekte, NichtsAbzurechnen, ZielUngeeignet

#: Bedingung "noch nicht abgerechnet": an keiner Belegposition oder an
#: einer auf einem Entwurf. Zählte der Entwurf als abgerechnet, fiele die
#: Leistung aus dem Offenen und, weil Entwürfe dort nicht zählen, auch aus
#: dem Fakturierten. ``abgerechnet_in`` zeigt auf die Belegposition.
#:
#: Der Entwurfsteil ist eine Subquery, weil ``abgerechnet_in__beleg`` jede
#: Zeile vor dem Filtern mit Position und Beleg joint; bei 75.000 Zeilen
#: (zehn Jahre) für null Treffer (Lasttest). Die Subquery ermittelt die
#: wenigen Entwurfspositionen einmal.
NOCH_NICHT_ABGERECHNET = (
    Q(abgerechnet_in__isnull=True)
    | Q(abgerechnet_in__in=Belegposition.objects.filter(
        beleg__status=BelegStatus.ENTWURF))
)

#: Rundungsstufe der Zeitsumme.
VIERTELSTUNDE = 15


def aufgerundete_stunden(minuten: int) -> Decimal:
    """Ganze Minuten als Stunden, aufgerundet auf die Viertelstunde.

    Ganzzahlig gerechnet (``-(-m // 15)``), damit das Ergebnis in
    Viertelschritten exakt ist.
    """
    viertel = -(-int(minuten) // VIERTELSTUNDE)
    return Decimal(viertel) / 4


@dataclass(frozen=True)
class Abrechnungsposition:
    """Rechnungsposition aus erfasster Leistung, eine je Grundlage. Die
    Einzelzeilen stehen im Leistungsnachweis.

    ``grundlage`` ist eine Auftrags- oder eine Katalogposition; beide tragen
    Bezeichnung, Einheit, Preis und Steuersatz.
    """

    grundlage: object
    zeilen: list
    menge: Decimal
    #: Abgerechnete Zeit, 0 auf Positionen, die nicht in Stunden abgerechnet
    #: werden.
    minuten: int

    @property
    def bezeichnung(self) -> str:
        return self.grundlage.bezeichnung

    @property
    def einheit(self) -> str:
        return self.grundlage.einheit

    @property
    def einheit_anzeige(self) -> str:
        return einheit_tabelle.anzeige(self.einheit)

    @property
    def einzelpreis(self) -> Decimal:
        return self.grundlage.einzelpreis

    @property
    def steuersatz(self) -> str:
        return self.grundlage.steuersatz

    @property
    def fremdschluessel(self) -> str:
        return self.grundlage.fremdschluessel

    @property
    def lieferant(self):
        return self.grundlage.lieferant

    @property
    def auftragsposition(self) -> Belegposition | None:
        """Die Auftragsposition oder None bei einer Katalogposition.

        Wird beim Übernehmen in die Rechnungsposition übernommen. Erkannt an
        ``beleg_id``, ohne ``isinstance`` und den dafür nötigen Import.
        """
        return self.grundlage if getattr(self.grundlage, 'beleg_id', None) else None

    @property
    def summe(self) -> Decimal:
        return rechnen.auf_cent(self.menge * self.einzelpreis)

    @property
    def rohzeit(self) -> str:
        """Ungerundete Zeit, in der Vorschau neben der gerundeten Menge."""
        return dauer_zeigen(self.minuten)


@dataclass(frozen=True)
class Fremdposition:
    """Rechnungsposition aus weiterberechneten Fremdleistungen.

    Gebildet in ``_fremdpositionen`` zum Preis der Auftragsposition oder wie
    geliefert zum Einkaufspreis; die Fremdleistung hat keinen
    Verkaufspreis.
    """

    bezeichnung: str
    einheit: str
    einzelpreis: Decimal
    steuersatz: str
    menge: Decimal
    zeilen: list
    auftragsposition: Belegposition | None = None
    #: Preis aus der Auftragsposition; sonst der Einkaufspreis, den eine
    #: Rechnung ``gegen_auftrag`` nicht aufnimmt.
    zum_auftragspreis: bool = False
    #: Aus der Auftragsposition oder, wie geliefert, aus Fremdleistung und
    #: Eingangsrechnung.
    fremdschluessel: str = ''
    lieferant: object = None

    @property
    def einheit_anzeige(self) -> str:
        return einheit_tabelle.anzeige(self.einheit)

    @property
    def summe(self) -> Decimal:
        return rechnen.auf_cent(self.menge * self.einzelpreis)

    @property
    def einkauf(self) -> Decimal:
        """Einkaufspreis der Position, nur für die Vorschau."""
        return sum((z.einkauf_netto for z in self.zeilen), Decimal('0.00'))

    @property
    def spanne(self) -> Decimal:
        return self.summe - self.einkauf


@dataclass(frozen=True)
class Personenzeilen:
    """Zeilen einer Person zu einer Grundlage."""

    person: object
    zeilen: list

    @property
    def name(self) -> str:
        return personenname(self.person)

    @property
    def minuten(self) -> int:
        return sum(z.dauer_minuten for z in self.zeilen)

    @property
    def dauer(self) -> str:
        return dauer_zeigen(self.minuten)

    @property
    def menge(self) -> Decimal:
        return sum((z.menge or Decimal("0") for z in self.zeilen),
                   Decimal("0"))


@dataclass(frozen=True)
class Grundlagengruppe:
    """Zeilen einer Auftrags- oder Katalogposition, nach Personen
    gruppiert. Auf der Rechnung eine Position; die Personen sind eine Ebene
    der Auswahl."""

    grundlage: object
    personen: list

    @property
    def bezeichnung(self) -> str:
        return self.grundlage.bezeichnung

    @property
    def einheit(self) -> str:
        return self.grundlage.einheit

    @property
    def einheit_anzeige(self) -> str:
        return einheit_tabelle.anzeige(self.einheit)

    @property
    def einzelpreis(self) -> Decimal:
        return self.grundlage.einzelpreis

    @property
    def zeilen(self) -> list:
        return [z for p in self.personen for z in p.zeilen]

    @property
    def minuten(self) -> int:
        return sum(p.minuten for p in self.personen)

    @property
    def dauer(self) -> str:
        return dauer_zeigen(self.minuten)

    @property
    def ist_zeit(self) -> bool:
        return bool(self.zeilen) and self.zeilen[0].ist_zeitleistung

    @property
    def menge(self) -> Decimal:
        """Menge auf der Rechnung, gerundet wie in ``abrechnungsvorschau``."""
        if self.ist_zeit:
            return aufgerundete_stunden(self.minuten)
        return sum((p.menge for p in self.personen), Decimal("0"))

    @property
    def summe(self) -> Decimal:
        return rechnen.auf_cent(self.menge * self.einzelpreis)


@dataclass(frozen=True)
class Auftragsgruppe:
    """Offene Zeilen eines Auftrags; ``auftrag`` None für Zeilen auf
    Katalogpositionen ("Ohne Auftrag", in der Auswahl zuletzt)."""

    auftrag: object | None
    gruppen: list

    @property
    def bezeichnung(self) -> str:
        if self.auftrag is None:
            return "Ohne Auftrag"
        return f"{self.auftrag.nummer or 'Entwurf'} · {self.auftrag.betreff}" \
            if self.auftrag.betreff else (self.auftrag.nummer or "Auftrag")

    @property
    def zeilen(self) -> list:
        return [z for g in self.gruppen for z in g.zeilen]

    @property
    def summe(self) -> Decimal:
        return sum((g.summe for g in self.gruppen), Decimal("0.00"))


def offene_leistungen(projekt) -> list:
    """Abrechenbare Leistung des Vorhabens nach Auftrag, Position und
    Person, für die Maske "Erbrachte Leistungen hinzufügen".

    "Offen" wie in ``abrechnungsvorschau``, also ohne Zeilen auf Entwürfen.
    Beide Wege rufen ``in_rechnung_uebernehmen`` auf. Zeilen ohne Auftrag
    stehen am Ende.
    """
    zeilen = (
        Erfassungszeile.objects
        .filter(projekt=projekt)
        .im_zustand(Zustand.OFFEN)
        .select_related('leistung', 'auftragsposition__beleg', 'benutzer')
        .order_by('auftragsposition__beleg__nummer',
                  'auftragsposition__sortierung', 'datum', 'pk')
    )

    # Der Schlüssel enthält das Modell, weil Auftragsposition 7 und
    # Katalogposition 7 verschiedene Datensätze sind.
    nach_auftrag: dict = {}
    for zeile in zeilen:
        if not _abzurechnende_menge(zeile):
            # Gruppen mit Menge null entfallen, weil die Auswahl nichts
            # bewirkte.
            continue
        auftrag = (zeile.auftragsposition.beleg
                   if zeile.auftragsposition_id else None)
        schluessel = (('auftrag', zeile.auftragsposition_id)
                      if zeile.auftragsposition_id
                      else ('katalog', zeile.leistung_id))
        gruppen = nach_auftrag.setdefault(
            auftrag.pk if auftrag else None, (auftrag, {}))[1]
        personen = gruppen.setdefault(schluessel, (zeile.grundlage, {}))[1]
        personen.setdefault(zeile.benutzer_id,
                            (zeile.benutzer, []))[1].append(zeile)

    ergebnis = [
        Auftragsgruppe(
            auftrag=auftrag,
            gruppen=[
                Grundlagengruppe(
                    grundlage=grundlage,
                    personen=[Personenzeilen(person=person, zeilen=liste)
                              for person, liste in sorted(
                                  personen.values(),
                                  key=lambda p: personenname(p[0]))],
                )
                for grundlage, personen in gruppen.values()
            ],
        )
        for auftrag, gruppen in nach_auftrag.values()
    ]

    ergebnis.sort(key=lambda g: (g.auftrag is None,
                                 g.auftrag.nummer or '' if g.auftrag else ''))
    return ergebnis


@dataclass(frozen=True)
class Uebernahmevorschau:
    """Vorschau der Übernahme, ohne Änderungen."""

    positionen: list
    projekt: object | None
    uebergangen: list
    fremdpositionen: list = field(default_factory=list)

    @property
    def alle_positionen(self) -> list:
        """Positionen aus eigener Leistung, danach aus Fremdleistungen."""
        return [*self.positionen, *self.fremdpositionen]

    @property
    def netto(self) -> Decimal:
        return sum((p.summe for p in self.alle_positionen), Decimal('0'))

    @property
    def fremdkosten(self) -> Decimal:
        """Einkaufspreis der Fremdpositionen."""
        return sum((p.einkauf for p in self.fremdpositionen), Decimal('0.00'))

    @property
    def zeilenzahl(self) -> int:
        return sum(len(p.zeilen) for p in self.alle_positionen)

    @property
    def zum_einkaufspreis(self) -> int:
        """Fremdleistungen ohne Preis einer Auftragsposition; eine
        Rechnung ``gegen_auftrag`` übergeht sie."""
        return sum(len(p.zeilen) for p in self.fremdpositionen
                   if not p.zum_auftragspreis)


#: Gründe, aus denen eine Zeile nicht übernommen wird; sie werden je Zeile
#: angezeigt.
GRUND_NICHT_ABRECHENBAR = 'nicht abrechenbar'
GRUND_AUFWAND = 'Aufwand, abgerechnet wird die Menge'
GRUND_SCHON_ABGERECHNET = 'bereits abgerechnet'
GRUND_OHNE_UMFANG = 'ohne Zeit und ohne Menge'
GRUND_OHNE_WERT = 'ohne Menge oder ohne Betrag'
GRUND_NUR_RUECKGABE = ('Rückgabe ohne Lieferung in der Auswahl, als Position '
                       'mit negativem Preis eintragen')
GRUND_MINDERUNG = ('Gutschrift oder Rabatt des Lieferanten, als Position mit '
                   'negativem Preis eintragen')
#: Nur an Rechnungsarten ``Rechnungsart.gegen_auftrag``: Die Fremdleistung
#: käme zum Einkaufspreis auf die Rechnung.
GRUND_OHNE_AUFTRAGSPOSITION = 'ohne Auftragsposition'
GRUND_EINHEIT_ABWEICHEND = 'Einheit passt nicht zur Auftragsposition'


def grund_ohne_auftragspreis(fremdleistung) -> str | None:
    """Warum die Fremdleistung nicht zum Preis ihrer Auftragsposition
    abgerechnet würde, oder ``None``. Dieselbe Bedingung wie der erste Weg
    in ``_fremdpositionen``."""
    if fremdleistung.auftragsposition_id is None:
        return GRUND_OHNE_AUFTRAGSPOSITION
    if not _einheit_passt(fremdleistung.auftragsposition, fremdleistung):
        return GRUND_EINHEIT_ABWEICHEND
    return None


def nur_zum_auftragspreis(beleg) -> bool:
    """Nimmt die Rechnung Fremdleistungen nur zum Preis einer
    Auftragsposition auf (``Rechnungsart.gegen_auftrag``)?"""
    return beleg.rechnungsart in Rechnungsart.gegen_auftrag()


@dataclass(frozen=True)
class Fremdleistungsgruppe:
    """Offene Positionen einer Eingangsrechnung für die Auswahlmaske."""

    rechnung: object
    bezeichnung: str
    summe: Decimal
    positionen: list


@dataclass(frozen=True)
class Ausschluss:
    """Gleichartige offene Fremdleistungen, die eine Rechnung
    ``gegen_auftrag`` nicht aufnimmt; eine Zeile im Hinweis der Auswahl."""

    grund: str
    bezeichnung: str
    anzahl: int
    #: Bei abweichender Einheit: beide Einheiten und die Position.
    detail: str = ''


def _offene_fremdleistungen(projekt):
    return (
        Fremdleistung.objects
        .filter(projekt=projekt, weiterberechenbar=True,
                abgerechnet_in__isnull=True)
        .select_related('rechnung__lieferant', 'auftragsposition__beleg')
        .order_by('rechnung__datum', 'rechnung__nummer', 'pk')
    )


def offene_fremdleistungen(projekt, *, nur_auftragspreis: bool = False
                           ) -> list[Fremdleistungsgruppe]:
    """Noch nicht weiterberechnete Fremdleistungen des Vorhabens.

    Gegenstück zu ``offene_leistungen``, nach Eingangsrechnung gruppiert,
    weil Lieferant und Nummer sie identifizieren. Nicht abrechenbare
    Positionen entfallen, mit ``nur_auftragspreis`` auch die ohne Preis
    einer Auftragsposition (``nicht_uebernehmbare_fremdleistungen``).
    """
    positionen = _offene_fremdleistungen(projekt)
    if nur_auftragspreis:
        positionen = [p for p in positionen
                      if grund_ohne_auftragspreis(p) is None]

    nach_rechnung: dict = {}
    for position in positionen:
        gruppe = nach_rechnung.setdefault(position.rechnung_id, [])
        gruppe.append(position)

    ergebnis = []
    for teil in nach_rechnung.values():
        rechnung = teil[0].rechnung
        ergebnis.append(Fremdleistungsgruppe(
            rechnung=rechnung,
            bezeichnung=f'{rechnung.lieferant.name} · {rechnung.nummer}',
            # Zum Einkaufspreis; die Fremdleistung hat keinen Verkaufspreis.
            summe=sum((p.einkauf_netto for p in teil), Decimal('0.00')),
            positionen=teil,
        ))
    return ergebnis


def nicht_uebernehmbare_fremdleistungen(projekt) -> list[Ausschluss]:
    """Offene Fremdleistungen, die eine Rechnung ``gegen_auftrag`` nicht
    aufnimmt, gruppiert nach Grund und Leistung.

    Gruppiert wird nach Fremdschlüssel, ohne ihn nach Bezeichnung. Als
    Bezeichnung dient der gemeinsame Anfang bis zum letzten Komma, weil
    importierte Bezeichnungen je Zeile Probe oder Analyse anhängen
    („Asbest, Probe 1, Analyse 316014“).
    """
    gruppen: dict = {}
    for position in _offene_fremdleistungen(projekt):
        grund = grund_ohne_auftragspreis(position)
        if grund is None:
            continue
        detail = ''
        if grund == GRUND_EINHEIT_ABWEICHEND:
            auftrag = position.auftragsposition
            detail = (f'{position.einheit_anzeige}, Pos. {auftrag.position} '
                      f'hat {auftrag.einheit_anzeige}')
        schluessel = (grund, position.fremdschluessel or position.bezeichnung,
                      detail)
        gruppen.setdefault(schluessel, []).append(position.bezeichnung)

    ergebnis = [
        Ausschluss(grund=grund, bezeichnung=_gemeinsamer_anfang(texte),
                   anzahl=len(texte), detail=detail)
        for (grund, _, detail), texte in gruppen.items()
    ]
    ergebnis.sort(key=lambda a: (a.grund, a.bezeichnung))
    return ergebnis


def _gemeinsamer_anfang(texte: list[str]) -> str:
    if len(set(texte)) == 1:
        return texte[0]
    anfang = os.path.commonprefix(texte)
    if ', ' in anfang:
        anfang = anfang[:anfang.rindex(', ')]
    return anfang.strip() or texte[0]


def _liegt_auf_einem_entwurf(posten) -> bool:
    """``NOCH_NICHT_ABGERECHNET`` für ein geladenes Objekt in Python."""
    beleg = getattr(posten.abgerechnet_in, 'beleg', None)
    return beleg is not None and beleg.status == BelegStatus.ENTWURF


def abrechnungsvorschau(zeilen, fremdleistungen=None, *,
                        entwuerfe_zaehlen: bool = False,
                        nur_auftragspreis: bool = False) -> Uebernahmevorschau:
    """Fasst eine Auswahl zu Rechnungspositionen zusammen, ohne zu speichern.

    Gerundet wird je Leistung auf die Summe, nicht je Zeile::

        zwölf Zeilen zu 20 Minuten  = 240 Minuten gearbeitet
        auf die Summe aufgerundet   = 4,00 Std
        je Zeile aufgerundet        = 6,00 Std   <- 50 % mehr, zu Lasten
                                                    des Kunden

    Der Preis kommt aus Katalog oder Auftragsposition mit aktuellem Stand.
    Fremdleistungen desselben Vorhabens stehen in einer eigenen Liste.

    ``entwuerfe_zaehlen`` wählt die Menge (siehe Modul-Docstring): ``False``
    für das Übernehmen, damit Zeilen auf Entwürfen nicht doppelt auf eine
    Rechnung kommen; ``True`` für Auswertungen. Vorgabe ist ``False``, weil
    ein Fehler dort beim Kunden ankäme.

    ``nur_auftragspreis`` für Rechnungsarten ``gegen_auftrag``:
    Fremdleistungen ohne Preis einer Auftragsposition
    (``grund_ohne_auftragspreis``) gelten als übergangen.
    """
    if hasattr(zeilen, 'select_related'):
        zeilen = zeilen.select_related(
            'leistung__lieferant', 'auftragsposition__lieferant', 'projekt',
            'abgerechnet_in__beleg')
    zeilen = list(zeilen)

    uebergangen = []
    brauchbar = []
    for zeile in zeilen:
        if not zeile.abrechenbar:
            uebergangen.append((zeile, GRUND_NICHT_ABRECHENBAR))
        elif zeile.abgerechnet_in_id and not (
                entwuerfe_zaehlen and _liegt_auf_einem_entwurf(zeile)):
            uebergangen.append((zeile, GRUND_SCHON_ABGERECHNET))
        elif zeile.ist_aufwand:
            uebergangen.append((zeile, GRUND_AUFWAND))
        elif not _abzurechnende_menge(zeile):
            uebergangen.append((zeile, GRUND_OHNE_UMFANG))
        else:
            brauchbar.append(zeile)

    fremd_brauchbar = []
    for position in _als_liste(fremdleistungen):
        if not position.weiterberechenbar:
            uebergangen.append((position, GRUND_NICHT_ABRECHENBAR))
        elif position.abgerechnet_in_id and not (
                entwuerfe_zaehlen and _liegt_auf_einem_entwurf(position)):
            uebergangen.append((position, GRUND_SCHON_ABGERECHNET))
        elif position.einkauf_netto < 0:
            uebergangen.append((position, GRUND_MINDERUNG))
        elif position.menge <= 0 or position.einkauf_netto <= 0:
            # Stünde mit null auf der Rechnung, während die Kosten am
            # Projekt bleiben; deshalb als übergangen gemeldet.
            uebergangen.append((position, GRUND_OHNE_WERT))
        elif nur_auftragspreis and grund_ohne_auftragspreis(position):
            uebergangen.append((position, grund_ohne_auftragspreis(position)))
        else:
            fremd_brauchbar.append(position)

    projekte = {z.projekt_id: z.projekt for z in brauchbar}
    projekte.update({p.projekt_id: p.projekt for p in fremd_brauchbar})
    if len(projekte) > 1:
        namen = ', '.join(sorted(str(p) for p in projekte.values()))
        raise MehrereProjekte(
            f'Die Auswahl umfasst mehrere Projekte ({namen}). Bitte je '
            f'Projekt abrechnen.'
        )

    # Der Schlüssel enthält das Modell, damit Auftrags- und Katalogposition
    # mit gleicher ID getrennt bleiben.
    nach_grundlage = {}
    for zeile in brauchbar:
        schluessel = (('auftrag', zeile.auftragsposition_id)
                      if zeile.auftragsposition_id
                      else ('katalog', zeile.leistung_id))
        nach_grundlage.setdefault(schluessel, []).append(zeile)

    positionen = []
    for gruppe in nach_grundlage.values():
        erste = gruppe[0]
        minuten = 0
        if erste.leistungsart == Leistungsart.ZEIT:
            minuten = sum(z.dauer_minuten for z in gruppe)
            menge = aufgerundete_stunden(minuten)
        else:
            # Mit Rückgaben (negative Menge); mindestens das Gelieferte muss
            # übrig bleiben, weil keine Position eine negative Menge hat.
            menge = sum((z.menge or Decimal('0') for z in gruppe), Decimal('0'))
        if menge <= 0:
            uebergangen += [(z, GRUND_NUR_RUECKGABE) for z in gruppe]
            continue
        positionen.append(Abrechnungsposition(
            grundlage=erste.grundlage, zeilen=gruppe, menge=menge,
            minuten=minuten))

    positionen.sort(key=lambda p: p.bezeichnung)

    return Uebernahmevorschau(
        positionen=positionen,
        projekt=next(iter(projekte.values())) if len(projekte) == 1 else None,
        uebergangen=uebergangen,
        fremdpositionen=_fremdpositionen(fremd_brauchbar),
    )


def _als_liste(werte) -> list:
    """Wandelt None, QuerySet oder Liste in eine Liste.

    Nur Felder der Fremdleistung, weil ein falscher Name erst im SQL-Compiler
    als FieldError auffiele.
    """
    if werte is None:
        return []
    if hasattr(werte, 'select_related'):
        werte = werte.select_related(
            'projekt', 'auftragsposition__beleg',
            'auftragsposition__lieferant', 'abgerechnet_in__beleg',
            'rechnung__lieferant')
    return list(werte)


def _einheit_passt(auftragsposition, fremdleistung) -> bool:
    """Gleicher UN/ECE-Code; C62 und H87 sind beide Stück, E-Rechnungen
    verwenden den einen oder den anderen."""
    return (auftragsposition.einheit == fremdleistung.einheit
            or {auftragsposition.einheit, fremdleistung.einheit}
            <= einheit_tabelle.STUECKCODES)


def _fremdpositionen(positionen) -> list:
    """Fasst Fremdleistungen zu Rechnungspositionen zusammen, auf einem von
    zwei Wegen in dieser Reihenfolge:

    1. **Zum Preis der Auftragsposition**, wenn eine gewählt ist und die
       Einheit passt: Bezeichnung, Einheit, Preis und Steuersatz kommen von
       dort (der Vertrag), die Menge ist die Summe. Je Auftragsposition eine
       Rechnungsposition, wie bei den Stunden.
    2. **Wie geliefert, zum Einkaufspreis**, sonst. Gruppiert nach Bezeichnung,
       Einheit, Preis und Auftragsposition: vierzig Bodenproben desselben
       Pakets werden eine Zeile mit der Menge 40. Eine gewählte
       Auftragsposition bleibt als Bezug stehen, auch wenn ihr Preis wegen
       der Einheit nicht gilt. Rechnungsarten ``gegen_auftrag`` lassen
       diesen Weg nicht zu (``abrechnungsvorschau``).

    Beim zweiten Weg steht der Einkaufsbetrag auf der Rechnung. Ergibt Menge
    mal Preis ihn nicht auf den Cent (Rabatt auf der Zeile, Preis je 100 m),
    wird die Gruppe eine Pauschale über den Betrag mit der Menge in der
    Bezeichnung. Ein Aufschlag wird danach in der Rechnung gesetzt.
    """
    from faktura.models import steuersatz as steuersatz_tabelle

    gruppen: dict = {}
    for position in positionen:
        if grund_ohne_auftragspreis(position) is None:
            schluessel = ('auftrag', position.auftragsposition_id)
        else:
            schluessel = ('geliefert', position.bezeichnung, position.einheit,
                          position.einkaufspreis, position.auftragsposition_id)
        gruppen.setdefault(schluessel, []).append(position)

    ergebnis = []
    for schluessel, gruppe in gruppen.items():
        erste = gruppe[0]
        menge = sum((p.menge for p in gruppe), Decimal('0'))

        if schluessel[0] == 'auftrag':
            auftrag = erste.auftragsposition
            ergebnis.append(Fremdposition(
                bezeichnung=auftrag.bezeichnung,
                einheit=auftrag.einheit,
                einzelpreis=auftrag.einzelpreis,
                steuersatz=auftrag.steuersatz,
                menge=menge,
                zeilen=gruppe,
                auftragsposition=auftrag,
                zum_auftragspreis=True,
                fremdschluessel=auftrag.fremdschluessel,
                lieferant=auftrag.lieferant,
            ))
            continue

        einkauf = sum((p.einkauf_netto for p in gruppe), Decimal('0.00'))
        preis = rechnen.auf_cent(erste.einkaufspreis)
        if rechnen.auf_cent(menge * preis) == einkauf:
            bezeichnung, einheit = erste.bezeichnung, erste.einheit
        else:
            bezeichnung = (f'{erste.bezeichnung} ({menge.normalize():f} '
                           f'{erste.einheit_anzeige})'.replace(' )', ')'))
            menge, einheit, preis = Decimal('1'), einheit_tabelle.PAUSCHAL, einkauf
        ergebnis.append(Fremdposition(
            bezeichnung=bezeichnung,
            einheit=einheit,
            einzelpreis=preis,
            steuersatz=steuersatz_tabelle.vorgabe(),
            menge=menge,
            zeilen=gruppe,
            auftragsposition=erste.auftragsposition,
            fremdschluessel=_einheitlich(
                [p.fremdschluessel for p in gruppe]) or '',
            lieferant=_einheitlich(
                [p.rechnung.lieferant if p.rechnung_id
                 else None for p in gruppe]),
        ))

    ergebnis.sort(key=lambda p: p.bezeichnung)
    return ergebnis


def nicht_abgerechnet(rechnung: Beleg) -> list[str]:
    """Erfasste Leistung des Projekts auf keiner Rechnung. Bei der
    Teilschlussrechnung nur die ihrer Teilleistung.

    Bei der gewöhnlichen Rechnung aus Auftrag oder Angebot alle, weil deren
    Positionen nicht aus der Erfassung kommen. Sonst, auch am Abschlag, nur
    Zeilen zu derselben Auftragsposition oder Leistung wie eine Position ohne
    erfasste Zeilen oder mit einer höheren als der erfassten Menge: Dieselben
    Stunden ließen sich später noch einmal berechnen.
    """
    if not rechnung.projekt_id:
        return []
    zeilen = Erfassungszeile.objects.filter(
        projekt=rechnung.projekt_id).im_zustand(Zustand.OFFEN)
    fremd = _offene_fremdleistungen(rechnung.projekt)
    von_hand = False
    if rechnung.rechnungsart == Rechnungsart.TEILSCHLUSS:
        teil = rechnung.abnahme.positionen.all()
        zeilen = zeilen.filter(auftragsposition__in=teil)
        fremd = fremd.filter(auftragsposition__in=teil)
    elif rechnung.rechnungsart == Rechnungsart.ABSCHLAG or (
            rechnung.rechnungsart == Rechnungsart.NORMAL
            and (rechnung.vorgaenger is None or rechnung.vorgaenger.typ
                 not in (BelegTyp.AUFTRAG, BelegTyp.ANGEBOT))):
        von_hand = True
        eigene = rechnung.positionen.filter(pk__in=[
            p.pk for p in rechnung.positionen.filter(
                zeilenart=Zeilenart.LEISTUNG, ist_abzug=False)
            if p.menge > _erfasste_menge(p, p.erfassung, p.fremdleistungen)])
        namen = eigene.values('bezeichnung')
        vertrag = Q(auftragsposition__in=eigene.exclude(
            auftragsposition=None).values('auftragsposition'))
        zeilen = zeilen.filter(vertrag | Q(leistung__bezeichnung__in=namen))
        fremd = fremd.filter(vertrag | Q(bezeichnung__in=namen))
    # Schon aus dem Auftrag berechnet, ohne dass die Zeilen daran hängen.
    # Noch einmal übernommen, nennt es ``schon_ohne_erfassung_berechnet``.
    berechnet = set() if von_hand else {
        p.pk for p in Belegposition.objects.filter(
            Q(kontierungen__in=zeilen) | Q(fremdkontierungen__in=fremd))
        .distinct()
        if (menge := _berechnete_menge(p, rechnung)) and _erfasste_menge(
            p, p.kontierungen, p.fremdkontierungen) <= menge}
    fremd = fremd.exclude(auftragsposition__in=berechnet)
    texte = []
    offen = sum(1 for z in zeilen if _abzurechnende_menge(z)
                and z.auftragsposition_id not in berechnet)
    if offen:
        texte.append(f'Erfasste Leistungen ohne Rechnung: {offen}')
    if fremde := fremd.count():
        texte.append(f'Fremdleistungen ohne Rechnung: {fremde}')
    return texte


def offene_erfassung_je_position(positionen) -> dict[int, list[str]]:
    """Hinweis je Auftragsposition mit erfasster Leistung, die auf keiner
    Rechnung steht: Aus dem Auftrag übernommen, bliebe sie offen und ließe
    sich ein zweites Mal berechnen."""
    from faktura.formate import menge as zeigen

    zeilen: dict[int, list] = {}
    for z in Erfassungszeile.objects.filter(
            auftragsposition__in=positionen).im_zustand(Zustand.OFFEN):
        zeilen.setdefault(z.auftragsposition_id, []).append(z)
    fremd: dict[int, list] = {}
    for f in Fremdleistung.objects.filter(
            auftragsposition__in=positionen, weiterberechenbar=True,
            abgerechnet_in__isnull=True):
        fremd.setdefault(f.auftragsposition_id, []).append(f)
    texte = {}
    for p in positionen:
        eigene = zeilen.get(p.pk, [])
        menge = (
            aufgerundete_stunden(sum(z.dauer_minuten or 0 for z in eigene
                                     if z.leistungsart == Leistungsart.ZEIT))
            + sum((z.menge or Decimal('0') for z in eigene
                   if z.leistungsart != Leistungsart.ZEIT), Decimal('0'))
            + sum((f.menge for f in fremd.get(p.pk, [])
                   if _einheit_passt(p, f)), Decimal('0')))
        if menge > 0:
            texte[p.pk] = [
                f'Erfasst und nicht berechnet: {zeigen(menge)} '
                f'{p.einheit_anzeige}. Mit „Erbrachte Leistungen '
                f'hinzufügen“ übernehmen']
    return texte


def abgesetzte_abschlaege_im_zukauf(rechnung: Beleg) -> list[str]:
    """Eingangsrechnungen, die eigene Abschläge des Lieferanten absetzen. Sie
    stehen mit der vollen Leistung in der Erfassung; sind auch die Abschläge
    erfasst, wird die Leistung doppelt weiterberechnet."""
    from ..models import Eingangsrechnung

    return [f'{e} setzt Abschläge ab. Prüfen, ob diese schon berechnet sind'
            for e in Eingangsrechnung.objects.filter(
                positionen__abgerechnet_in__beleg=rechnung,
                notiz__contains='Abgesetzte Abschläge:')
            .distinct().order_by('pk')]


def schon_ohne_erfassung_berechnet(rechnung: Beleg) -> list[str]:
    """Erfasste Leistung, die eine frühere Rechnung schon ohne Bezug zur
    Erfassung berechnet, etwa nach „Rechnung erzeugen“ am Auftrag.

    Zu einer Auftragsposition nur, wenn damit mehr berechnet ist als erfasst;
    ohne Auftragsposition nach Bezeichnung und Einheit. An Schluss- und
    Teilschlussrechnung ohne Abschläge, deren Leistung dort noch einmal
    steht; duplizierte vergleicht ``abweichende_mengen``.
    """
    from faktura.formate import menge as zeigen

    texte = []
    for p in rechnung.positionen.filter(
            Q(erfassung__isnull=False) | Q(fremdleistungen__isnull=False),
            ist_abzug=False).distinct().order_by('sortierung'):
        vertrag = p.auftragsposition
        zeilen = _frueher_berechnet(p, rechnung)
        ohne = [z for z in zeilen if z.menge > _belegte_menge(z)]
        if not ohne:
            continue
        if vertrag and sum((z.menge for z in zeilen), p.menge) <= (
                _erfasste_menge(vertrag, vertrag.kontierungen,
                                vertrag.fremdkontierungen)):
            continue
        texte += [f'Position {p.position} {p.bezeichnung}: '
                  f'{zeigen(z.menge)} {z.einheit_anzeige} schon in {z.beleg}, '
                  f'dort nicht aus der Erfassung. Prüfen, ob es dieselbe '
                  f'Leistung ist' for z in ohne]
    return texte


def _frueher_berechnet(position, rechnung: Beleg) -> list[Belegposition]:
    """Positionen anderer Rechnungen über dieselbe Leistung in derselben
    Einheit, siehe ``schon_ohne_erfassung_berechnet``."""
    arten = (Rechnungsart.values if rechnung.rechnungsart in (
        Rechnungsart.NORMAL, Rechnungsart.ABSCHLAG)
        else Rechnungsart.endgueltige())
    frueher = Belegposition.objects.filter(
        beleg__typ=BelegTyp.RECHNUNG,
        beleg__status=BelegStatus.FESTGESCHRIEBEN,
        beleg__rechnungsart__in=arten,
        zeilenart=Zeilenart.LEISTUNG, ist_abzug=False,
        einheit=position.einheit).exclude(beleg=rechnung.pk)
    frueher = (
        frueher.filter(auftragsposition=position.auftragsposition_id)
        if position.auftragsposition_id else
        frueher.filter(auftragsposition=None, regiepositionen=None,
                       beleg__projekt=rechnung.projekt_id,
                       bezeichnung=position.bezeichnung))
    return list(frueher.select_related('beleg').order_by('pk'))


def _belegte_menge(position) -> Decimal:
    """Erfasste Menge einer Rechnungsposition. An der (Teil-)Schlussrechnung
    auch die der abgesetzten Abschläge, deren Leistung dort noch einmal
    steht."""
    quellen = Belegposition.objects.filter(
        absetzungen__beleg=position.beleg_id, einheit=position.einheit,
        auftragsposition=position.auftragsposition_id)
    if not position.auftragsposition_id:
        quellen = quellen.filter(bezeichnung=position.bezeichnung)
    return sum((_erfasste_menge(z, z.erfassung, z.fremdleistungen)
                for z in (position, *quellen.distinct())), Decimal('0'))


def eingangsrechnung_zweimal(rechnung: Beleg) -> list[str]:
    """Fremdleistungen aus zwei Eingangsrechnungen mit gleichem Datum, Betrag
    und gleicher Nummer ohne Sonderzeichen: meist dieselbe, einmal von Hand
    und einmal aus Paperless, unter zwei Schreibweisen des Lieferanten."""
    from ..models import Eingangsrechnung

    def kern(nummer: str) -> str:
        return re.sub(r'[\W_]', '', nummer).casefold()

    eigene = (Eingangsrechnung.objects
              .filter(positionen__abgerechnet_in__beleg=rechnung)
              .distinct().order_by('pk'))
    texte, genannt = [], set()
    for e in eigene:
        for andere in (Eingangsrechnung.objects
                       .filter(datum=e.datum, betrag_netto=e.betrag_netto,
                               positionen__abgerechnet_in__isnull=False)
                       .exclude(pk=e.pk).distinct().order_by('pk')):
            paar = frozenset((e.pk, andere.pk))
            if kern(andere.nummer) == kern(e.nummer) and paar not in genannt:
                genannt.add(paar)
                texte.append(f'{e} und {andere}: gleiche Nummer, gleiches '
                             f'Datum, gleicher Betrag. Prüfen, ob dieselbe '
                             f'Rechnung zweimal erfasst ist')
    return texte


def unter_einkaufspreis(rechnung: Beleg) -> list[str]:
    """Positionen mit Fremdleistungen, die weniger bringen als deren Einkauf,
    etwa eine Rechnung über fünf Proben, die als ein Stück zum Auftragspreis
    berechnet wird. Ohne den Einkaufspreis, den nicht jeder sehen darf."""
    from faktura.services import positionssumme

    texte = []
    for p in (rechnung.positionen.filter(fremdleistungen__isnull=False)
              .distinct().order_by('sortierung')):
        einkauf = sum((f.einkauf_netto for f in p.fremdleistungen.all()),
                      Decimal('0.00'))
        if positionssumme(menge=p.menge, einzelpreis=p.einzelpreis) < einkauf:
            texte.append(f'Position {p.position} {p.bezeichnung}: unter dem '
                         f'Einkaufspreis. Menge und Einheit der '
                         f'Fremdleistung prüfen')
    return texte


def abweichende_mengen(rechnung: Beleg) -> list[str]:
    """Hinweise zu Leistungen nach Zeit oder Menge, deren berechnete Menge von
    der erfassten abweicht. Ohne erfasste Leistung kein Hinweis, weil dann
    nicht erfasst wird.

    Gewöhnliche Rechnung und Abschlag: Positionen, deren Menge nach der
    Übernahme gesenkt wurde, ohne das, was eine frühere Rechnung schon ohne
    Erfassung berechnet (``schon_ohne_erfassung_berechnet``).

    Die Teilschlussrechnung nimmt die beauftragte Menge (R-172), an der
    Schlussrechnung schlägt „Leistung aus dem Auftrag“ sie vor; genannt wird
    jede Abweichung an einer Auftragsposition. Mehr als erfasst kann stimmen,
    weil nicht alles erfasst sein muss. Weniger steht rot: Die im Abschlag
    gesenkte Menge gilt in der Erfassung als berechnet.
    """
    if rechnung.rechnungsart == Rechnungsart.TEILSCHLUSS:
        return [text for p in rechnung.abnahme.positionen.filter(
                    zeilenart=Zeilenart.LEISTUNG)
                .order_by('beleg', 'sortierung')
                if p.erfassungsart != Leistungsart.PAUSCHALE
                for text in _mengenabweichung(
                    p, _erfasste_menge(p, p.kontierungen,
                                       p.fremdkontierungen),
                    _berechnete_menge(p, rechnung))]
    if rechnung.rechnungsart != Rechnungsart.SCHLUSS:
        return [text for p in rechnung.positionen.filter(
                    zeilenart=Zeilenart.LEISTUNG, ist_abzug=False)
                .order_by('sortierung')
                if p.erfassungsart != Leistungsart.PAUSCHALE
                and (erfasst := _erfasste_menge(
                    p, p.erfassung, p.fremdleistungen)) > p.menge
                and erfasst > p.menge + sum(
                    (max(z.menge - _belegte_menge(z), Decimal('0'))
                     for z in _frueher_berechnet(p, rechnung)), Decimal('0'))
                for text in _mengenabweichung(p, erfasst, p.menge)]

    eigene = list(rechnung.positionen.filter(
        zeilenart=Zeilenart.LEISTUNG, ist_abzug=False)
        .select_related('auftragsposition'))
    abgesetzt = [z.abgesetzte_position for z in rechnung.positionen.filter(
        abgesetzte_position__isnull=False, ist_abschlagsrest=False)
        .select_related('abgesetzte_position__auftragsposition')]
    gruppen: dict = {}
    for p in dict.fromkeys([*eigene, *abgesetzt]):
        vertrag = p.auftragsposition
        if (vertrag or p).erfassungsart != Leistungsart.PAUSCHALE:
            gruppen.setdefault(vertrag or (p.bezeichnung, p.einheit),
                               []).append(p)
    texte = []
    for gruppe in gruppen.values():
        vertrag = gruppe[0].auftragsposition
        if vertrag:
            # Dazu, was Teilschluss- und gewöhnliche Rechnungen berechnen.
            gruppe = vertrag.abrechnungen.filter(
                Q(beleg=rechnung)
                | Q(beleg__status=BelegStatus.FESTGESCHRIEBEN),
                beleg__typ=BelegTyp.RECHNUNG)
            berechnet = _berechnete_menge(vertrag, rechnung)
        else:
            berechnet = sum((p.menge for p in gruppe
                             if p.beleg_id == rechnung.pk), Decimal('0'))
        # Je Rechnungsposition, weil jede für sich aufgerundet wird.
        erfasst = sum((_erfasste_menge(p, p.erfassung, p.fremdleistungen)
                       for p in gruppe), Decimal('0'))
        if vertrag and erfasst <= berechnet:
            # Auch, was auf keiner Rechnung steht; mindestens die je
            # Übernahme gerundete Menge.
            erfasst = max(erfasst, min(berechnet, _erfasste_menge(
                vertrag, vertrag.kontierungen, vertrag.fremdkontierungen)))
        if erfasst > berechnet or vertrag:
            texte += _mengenabweichung(vertrag or gruppe[0], erfasst,
                                       berechnet)
        if vertrag and erfasst <= berechnet:
            texte += _im_abschlag_gesenkt(vertrag, gruppe, berechnet)
    return texte


def _im_abschlag_gesenkt(vertrag, zeilen, berechnet: Decimal) -> list[str]:
    """Abschläge mit weniger als der erfassten Menge, wenn die Schlussrechnung
    nur die Mengen der Abschläge enthält. Nicht erfasste Mengen anderer
    Abschläge verdecken das in der Summe."""
    from faktura.formate import menge as zeigen

    abschlaege = [z for z in zeilen
                  if z.beleg.rechnungsart == Rechnungsart.ABSCHLAG]
    if berechnet > sum((z.menge for z in abschlaege), Decimal('0')):
        return []
    return [f'Position {vertrag.position} {vertrag.bezeichnung}: in '
            f'{z.beleg} {zeigen(z.menge)} {z.einheit_anzeige} berechnet, '
            f'dafür erfasst {zeigen(erfasst)}'
            for z in abschlaege
            if (erfasst := _erfasste_menge(z, z.erfassung,
                                           z.fremdleistungen)) > z.menge]


def _erfasste_menge(position, zeilen, fremdleistungen) -> Decimal:
    """Menge der Zeilen und der Fremdleistungen in der Einheit der
    Position."""
    zeilen = list(zeilen.all().abzurechnen())
    return (
        aufgerundete_stunden(sum(z.dauer_minuten or 0 for z in zeilen
                                 if z.leistungsart == Leistungsart.ZEIT))
        + sum((z.menge or Decimal('0') for z in zeilen
               if z.leistungsart != Leistungsart.ZEIT), Decimal('0'))
        + sum((f.menge for f in fremdleistungen.filter(weiterberechenbar=True)
               if _einheit_passt(position, f)), Decimal('0')))


def _berechnete_menge(auftragsposition, rechnung: Beleg) -> Decimal:
    return auftragsposition.abgerechnete_menge + sum(
        (q.menge for q in rechnung.positionen.filter(
            auftragsposition=auftragsposition, ist_abzug=False)),
        Decimal('0'))


def _mengenabweichung(position, erfasst: Decimal,
                      berechnet: Decimal) -> list[str]:
    from faktura.formate import euro
    from faktura.formate import menge as zeigen
    from faktura.services import positionssumme

    if not erfasst or erfasst == berechnet:
        return []
    text = (f'Position {position.position} {position.bezeichnung}: berechnet '
            f'{zeigen(berechnet)} {position.einheit_anzeige}, erfasst '
            f'{zeigen(erfasst)} {position.einheit_anzeige}')
    if erfasst < berechnet:
        return [text]
    fehlt = positionssumme(menge=erfasst - berechnet,
                           einzelpreis=position.einzelpreis)
    return [erweiterungen.Warnung(
        f'{euro(fehlt)} netto zu wenig berechnet. {text}')]


def _einheitlich(werte: list):
    """Der gemeinsame Wert der Gruppe, sonst ``None``."""
    return werte[0] if all(w == werte[0] for w in werte) else None


def _abzurechnende_menge(zeile) -> Decimal:
    if zeile.leistungsart == Leistungsart.ZEIT:
        return Decimal(zeile.dauer_minuten)
    return zeile.menge or Decimal('0')


#: Rechnungsarten, die beim Übernehmen neu angelegt werden können. Ohne
#: Teilschlussrechnung, die nur aus einer Teilabnahme entsteht.
NEU_ANLEGBAR = (Rechnungsart.NORMAL, Rechnungsart.ABSCHLAG,
                Rechnungsart.SCHLUSS)


def _sperren(auswahl, modell):
    """Sperrt die Datensätze der Auswahl bis zum Ende der Transaktion und
    gibt die Auswahl mit dem Stand danach zurück.

    Wartet der Aufruf auf eine andere Übernahme, enthält der Stand deren
    ``abgerechnet_in``. Gesperrt wird in der Reihenfolge der IDs, damit zwei
    Übernahmen keinen Deadlock erzeugen.
    """
    ist_abfrage = hasattr(auswahl, 'select_related')
    kennungen = (list(auswahl.order_by().values_list('pk', flat=True))
                 if ist_abfrage else [z.pk for z in auswahl or ()])
    list(modell.objects.filter(pk__in=kennungen).order_by('pk')
         .select_for_update().values_list('pk', flat=True))
    if ist_abfrage:
        return auswahl.all()
    bestand = modell.objects.in_bulk(kennungen)
    return [bestand[k] for k in kennungen if k in bestand]


@transaction.atomic
def in_rechnung_uebernehmen(*, zeilen, fremdleistungen=None,
                            beleg: Beleg | None = None,
                            rechnungsart: str = Rechnungsart.NORMAL,
                            ) -> tuple[Beleg, Uebernahmevorschau]:
    """Schreibt die Auswahl als Positionen auf eine Rechnung.

    Ohne ``beleg`` entsteht ein neuer Entwurf zum Vorhaben, in der
    ``rechnungsart`` (gewöhnliche, Abschlags- oder Schlussrechnung), sonst
    werden die Positionen an einen vorhandenen Rechnungsentwurf desselben
    Empfängers gehängt. Gibt ``(beleg, vorschau)`` zurück, damit der
    Aufrufer melden kann, was übergangen wurde.

    Eine neue Schlussrechnung setzt die gestellten Abschläge ab, wie die aus
    einer Abnahme, damit sie den Betrag nicht doppelt fordert (§ 14 Abs. 5
    Satz 2 UStG).

    Beleg und Auswahl sind bis zum Ende der Transaktion gesperrt, damit zwei
    gleichzeitige Aufrufe dieselbe Leistung nicht zweimal berechnen.
    """
    from faktura.models import BelegTyp
    from faktura.services import (
        EntwurfVorhanden,
        abschlaege_absetzen,
        anfuegen_oder_kumulieren,
        beleg_anlegen,
        titel_ergaenzen,
        zuschlaege_ergaenzen,
    )

    if beleg is None and rechnungsart not in NEU_ANLEGBAR:
        raise ZielUngeeignet(
            f'Eine {Rechnungsart(rechnungsart).label} entsteht hier nicht.'
            if rechnungsart in Rechnungsart.values
            else f'Unbekannte Rechnungsart "{rechnungsart}".')

    if beleg is not None:
        # Neu geladen, weil der Beleg inzwischen festgeschrieben sein kann.
        beleg = Beleg.objects.select_for_update().filter(pk=beleg.pk).first()
        if beleg is None:
            raise ZielUngeeignet('Die gewählte Rechnung gibt es nicht mehr.')
    zeilen = _sperren(zeilen, Erfassungszeile)
    fremdleistungen = _sperren(fremdleistungen, Fremdleistung)

    art = beleg.rechnungsart if beleg is not None else rechnungsart
    gegen_auftrag = art in Rechnungsart.gegen_auftrag()
    vorschau = abrechnungsvorschau(zeilen, fremdleistungen,
                                   nur_auftragspreis=gegen_auftrag)
    if not vorschau.alle_positionen:
        if gegen_auftrag and any(
                grund in (GRUND_OHNE_AUFTRAGSPOSITION, GRUND_EINHEIT_ABWEICHEND)
                for _, grund in vorschau.uebergangen):
            raise NichtsAbzurechnen(
                f'Eine {Rechnungsart(art).label} nimmt Fremdleistungen nur '
                f'zum Preis einer Auftragsposition mit passender Einheit '
                f'auf. Bitte in der Liste der Fremdleistungen zuordnen.')
        raise NichtsAbzurechnen(
            'In der Auswahl steht nichts, was abgerechnet werden könnte.'
        )

    if beleg is None:
        try:
            beleg = beleg_anlegen(
                projekt=vorschau.projekt,
                typ=BelegTyp.RECHNUNG,
                rechnungsart=rechnungsart,
                betreff=(f'Leistungen {vorschau.projekt}'
                         if vorschau.projekt else ''),
            )
        except EntwurfVorhanden as fehler:
            raise ZielUngeeignet(str(fehler)) from fehler
        neu_angelegt = True
    else:
        neu_angelegt = False
        if not beleg.ist_aenderbar:
            raise ZielUngeeignet(
                f'{beleg} ist festgeschrieben und nimmt keine Positionen mehr '
                f'auf.'
            )
        # Auch im Service geprüft, weil ein Angebotsentwurf desselben
        # Vorhabens alle anderen Prüfungen bestünde.
        if beleg.typ != BelegTyp.RECHNUNG:
            raise ZielUngeeignet(
                f'{beleg} ist keine Rechnung. Erfasste Leistung lässt sich '
                f'nur in Rechnungen übernehmen.'
            )
        if beleg.projekt_id and vorschau.projekt and beleg.projekt_id != vorschau.projekt.pk:
            raise ZielUngeeignet(
                f'{beleg} gehört zu einem anderen Projekt.'
            )
        # Der Empfänger muss übereinstimmen, sonst wäre auch die
        # Sammelrechnung eines anderen Kunden ein Ziel. Ein Beleg mit von Hand
        # eingegebenem Empfänger ist nicht prüfbar und wird abgelehnt.
        ziel_kunde = beleg.kunde_id or (
            beleg.projekt.kunde_id if beleg.projekt_id else None)
        soll_kunde = vorschau.projekt.kunde_id if vorschau.projekt else None
        if ziel_kunde != soll_kunde:
            raise ZielUngeeignet(
                f'{beleg} ist an einen anderen Empfänger gerichtet.'
            )

    # Der Verweis zeigt auf die Belegposition, damit das Löschen einer
    # Position genau ihre Zeilen freigibt. Über update(), weil clean()
    # abgerechnete Zeilen sperrt.
    for position in vorschau.positionen:
        # Der Zeitraum der Position (BT-134/135): erster bis letzter Tag
        # ihrer Tätigkeiten. Die Tage selbst gehen nicht in die Rechnung.
        tage = [z.datum for z in position.zeilen]
        # Mit Auftragsposition immer zu deren Preis, also kumulierbar.
        angelegt = anfuegen_oder_kumulieren(
            beleg, kumulierbar=True,
            bezeichnung=position.bezeichnung,
            menge=position.menge,
            einheit=position.einheit,
            einzelpreis=position.einzelpreis,
            steuersatz=position.steuersatz,
            fremdschluessel=position.fremdschluessel,
            lieferant=position.lieferant,
            auftragsposition=position.auftragsposition,
            leistung_von=min(tage, default=None),
            leistung_bis=max(tage, default=None),
        )
        Erfassungszeile.objects.filter(
            pk__in=[z.pk for z in position.zeilen]
        ).update(abgerechnet_in=angelegt)

    for position in vorschau.fremdpositionen:
        # Wie bei den Stunden erstes bis letztes Leistungsdatum der Gruppe;
        # Fremdleistungen ohne Datum zählen nicht.
        tage = [z.leistungsdatum for z in position.zeilen if z.leistungsdatum]
        angelegt = anfuegen_oder_kumulieren(
            beleg, kumulierbar=position.zum_auftragspreis,
            bezeichnung=position.bezeichnung,
            menge=position.menge,
            einheit=position.einheit,
            einzelpreis=position.einzelpreis,
            steuersatz=position.steuersatz,
            fremdschluessel=position.fremdschluessel,
            lieferant=position.lieferant,
            auftragsposition=position.auftragsposition,
            leistung_von=min(tage, default=None),
            leistung_bis=max(tage, default=None),
        )
        Fremdleistung.objects.filter(
            pk__in=[z.pk for z in position.zeilen]
        ).update(abgerechnet_in=angelegt)

    titel_ergaenzen(beleg)
    zuschlaege_ergaenzen(beleg)
    if neu_angelegt and beleg.rechnungsart == Rechnungsart.SCHLUSS:
        abschlaege_absetzen(beleg_id=beleg.pk)

    return beleg, vorschau
