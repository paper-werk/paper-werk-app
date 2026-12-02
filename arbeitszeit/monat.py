"""Monatsliste der Arbeitszeit je Person und Befunde zur Aufzeichnungsfrist.

Die Monatsliste zeigt jeden Kalendertag eines Monats mit Beginn, Ende,
Pause und Dauer sowie die Monatssumme (R-195). Sie ist die Grundlage für die
Übergabe an das Lohnprogramm und für eine Prüfung der Aufzeichnungen.

Befunde (R-196) sind Hinweise, nie Sperren:

* **nach Frist erfasst**: Der Tag wurde später als ``FRIST_TAGE``
  Kalendertage nach dem Arbeitstag angelegt (§ 17 MiLoG: spätestens am
  siebten Kalendertag).
* **ohne Ende**: vergangener Tag ohne Ende; seine Dauer ist 0 und fehlt in
  der Summe.
"""

import calendar
from dataclasses import dataclass, field
from datetime import date, timedelta

from django.contrib.auth import get_user_model
from django.db.models import Count, Sum
from django.utils import timezone

from .models import Arbeitstag

FRIST_TAGE = 7

NACH_FRIST = 'nach Frist erfasst'
OHNE_ENDE = 'ohne Ende'

MONATE = ['Januar', 'Februar', 'März', 'April', 'Mai', 'Juni', 'Juli',
          'August', 'September', 'Oktober', 'November', 'Dezember']
WOCHENTAGE = ['Mo', 'Di', 'Mi', 'Do', 'Fr', 'Sa', 'So']


@dataclass(frozen=True)
class Monat:
    jahr: int
    monat: int

    @classmethod
    def aus_text(cls, text: str | None, heute: date | None = None) -> 'Monat':
        """``JJJJ-MM``; ohne oder mit ungültiger Angabe der laufende Monat."""
        heute = heute or timezone.localdate()
        try:
            jahr, monat = (int(t) for t in (text or '').split('-'))
            date(jahr, monat, 1)
        except ValueError:
            return cls(heute.year, heute.month)
        return cls(jahr, monat)

    @property
    def erster(self) -> date:
        return date(self.jahr, self.monat, 1)

    @property
    def letzter(self) -> date:
        return date(self.jahr, self.monat,
                    calendar.monthrange(self.jahr, self.monat)[1])

    @property
    def vorher(self) -> 'Monat':
        tag = self.erster - timedelta(days=1)
        return Monat(tag.year, tag.month)

    @property
    def nachher(self) -> 'Monat':
        tag = self.letzter + timedelta(days=1)
        return Monat(tag.year, tag.month)

    @property
    def text(self) -> str:
        return f'{self.jahr}-{self.monat:02d}'

    @property
    def name(self) -> str:
        return f'{MONATE[self.monat - 1]} {self.jahr}'

    def tage(self):
        tag = self.erster
        while tag <= self.letzter:
            yield tag
            tag += timedelta(days=1)


def befunde(tag: Arbeitstag, heute: date | None = None) -> list[str]:
    """Befunde eines Arbeitstags (R-196)."""
    heute = heute or timezone.localdate()
    ergebnis = []
    angelegt = timezone.localdate(tag.angelegt_am)
    if angelegt > tag.datum + timedelta(days=FRIST_TAGE):
        ergebnis.append(NACH_FRIST)
    if tag.ende is None and tag.datum < heute:
        ergebnis.append(OHNE_ENDE)
    return ergebnis


@dataclass
class Tageszeile:
    datum: date
    tag: Arbeitstag | None
    befunde: list[str] = field(default_factory=list)

    @property
    def wochentag(self) -> str:
        return WOCHENTAGE[self.datum.weekday()]

    @property
    def wochenende(self) -> bool:
        return self.datum.weekday() >= 5


@dataclass
class Monatsliste:
    person: object
    monat: Monat
    zeilen: list[Tageszeile]

    @property
    def summe_minuten(self) -> int:
        """R-195: Summe der Dauer aller Tage des Monats."""
        return sum(z.tag.dauer_minuten for z in self.zeilen if z.tag)

    @property
    def arbeitstage(self) -> int:
        return sum(1 for z in self.zeilen if z.tag)

    @property
    def anzahl_befunde(self) -> int:
        return sum(1 for z in self.zeilen if z.befunde)


def monatsliste(person, monat: Monat, heute: date | None = None) -> Monatsliste:
    """Jeder Kalendertag des Monats mit dem Arbeitstag der Person, falls
    vorhanden."""
    tage = {t.datum: t for t in Arbeitstag.objects.filter(
        benutzer=person, datum__range=(monat.erster, monat.letzter))}
    zeilen = []
    for datum in monat.tage():
        tag = tage.get(datum)
        zeilen.append(Tageszeile(datum, tag, befunde(tag, heute) if tag else []))
    return Monatsliste(person, monat, zeilen)


@dataclass(frozen=True)
class Monatssumme:
    person: object
    arbeitstage: int
    summe_minuten: int
    befunde: int


def monatssummen(monat: Monat, heute: date | None = None) -> list[Monatssumme]:
    """Je Person mit Arbeitstagen im Monat: Zahl der Tage, Summe (R-195) und
    Zahl der Tage mit Befund (R-196). Summiert in der Datenbank, die Befunde
    in Python, weil die Frist in Ortszeit gerechnet wird."""
    heute = heute or timezone.localdate()
    bestand = Arbeitstag.objects.filter(
        datum__range=(monat.erster, monat.letzter))
    summen = (bestand.values('benutzer')
              .annotate(tage=Count('pk'), minuten=Sum('dauer_minuten')))
    mit_befund: dict[int, int] = {}
    for tag in bestand:
        if befunde(tag, heute):
            mit_befund[tag.benutzer_id] = mit_befund.get(tag.benutzer_id, 0) + 1
    personen = get_user_model().objects.in_bulk(
        [s['benutzer'] for s in summen])
    ergebnis = [Monatssumme(personen[s['benutzer']], s['tage'],
                            s['minuten'] or 0, mit_befund.get(s['benutzer'], 0))
                for s in summen]
    ergebnis.sort(key=lambda s: (s.person.last_name, s.person.first_name,
                                 s.person.username))
    return ergebnis
