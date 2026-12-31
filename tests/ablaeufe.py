"""Zufällige Abläufe: Würfeln, Ausführen, Kürzen und Beschreiben.

Ein ``Spiel`` nennt die Ausgangslage, die möglichen Schritte mit ihrem
Gewicht und den Abschluss. Verwendet in ``test_zufaellige_ablaeufe.py`` und
``test_zufaellige_uebernahmen.py``.

Umfang über Umgebungsvariablen: ``ABLAEUFE`` (Anzahl je Test), ``ABLAUF_AB``
(erster Startwert), ``ABLAUF_KUERZEN``. Ein Befund nennt Startwert und Schritte; ``ABLAEUFE=1
ABLAUF_AB=<Startwert>`` wiederholt ihn.

Ohne Hypothesis, weil jeder Ablauf Datenbankzugriffe macht und das Kürzen
über ganze Schritte genügt.
"""

import copy
import os
import random
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP
from decimal import Decimal as D

import pytest
from django.core.exceptions import ValidationError
from django.db import transaction

from faktura import services
from faktura.models import (
    Beleg,
    BelegNichtAenderbar,
    Belegposition,
    BelegStatus,
    BelegTyp,
    Firma,
    Kontakt,
    Projekt,
    Rechnungsart,
    Zahlungszuordnung,
)

ANZAHL = int(os.environ.get('ABLAEUFE', '6'))
AB = int(os.environ.get('ABLAUF_AB', '1'))
#: ``ABLAUF_KUERZEN=0`` gibt den Ablauf ungekürzt aus, das Kürzen dauert.
KUERZEN = os.environ.get('ABLAUF_KUERZEN', '1') != '0'
STARTWERTE = range(AB, AB + ANZAHL)

TAG = date(2026, 11, 2)
CENT = D('0.01')
LEBENDIG = (BelegStatus.ENTWURF, BelegStatus.FESTGESCHRIEBEN)


class Befund(AssertionError):
    """Verletzte Invariante."""


def cent(betrag):
    return betrag.quantize(CENT, rounding=ROUND_HALF_UP)


def netto(beleg):
    return services.belegsummen(Beleg.objects.get(pk=beleg.pk)).netto


@dataclass
class Schritt:
    """Ein Schritt mit eigenem Startwert, damit er beim Kürzen dieselben
    Werte zieht, auch wenn Schritte davor entfallen."""

    name: str
    startwert: int


@dataclass
class Welt:
    """Projekt mit Belegen und den Prüfungen nach jedem Schritt."""

    projekt: Projekt
    protokoll: list = field(default_factory=list)
    #: Inhalt festgeschriebener Belege beim Festschreiben.
    inhalt: dict = field(default_factory=dict)
    abgelehnt: Counter = field(default_factory=Counter)
    #: Rückzahlung außerhalb der Rechnungen, brutto und negativ.
    guthaben: D = D('0')

    def beschreibung(self) -> list[str]:
        return []

    def rechnungen(self, *arten, status=LEBENDIG):
        belege = Beleg.objects.filter(
            projekt=self.projekt, typ=BelegTyp.RECHNUNG, status__in=status)
        if arten:
            belege = belege.filter(rechnungsart__in=arten)
        return list(belege.order_by('pk'))

    def feste(self, *arten):
        return self.rechnungen(*arten, status=(BelegStatus.FESTGESCHRIEBEN,))

    def entwuerfe(self, *arten):
        return self.rechnungen(*arten, status=(BelegStatus.ENTWURF,))

    def hat_schluss(self):
        return bool(self.rechnungen(Rechnungsart.SCHLUSS))

    def festschreiben(self, beleg, **felder):
        beleg = services.beleg_festschreiben(beleg_id=beleg.pk, **felder)
        self.inhalt[beleg.pk] = _inhalt(beleg)
        return beleg

    def pruefen(self):
        for beleg in Beleg.objects.filter(projekt=self.projekt).exclude(
                status=BelegStatus.ENTWURF):
            ist = _inhalt(beleg)
            if self.inhalt.setdefault(beleg.pk, ist) != ist:
                raise Befund(f'{beleg} hat sich nach dem Festschreiben geändert')
        mehrfach = Counter(Belegposition.objects.filter(
            beleg__projekt=self.projekt, beleg__typ=BelegTyp.RECHNUNG,
            beleg__status__in=LEBENDIG, ist_abzug=True,
            ist_abschlagsrest=False, abgesetzte_position__isnull=False)
            .values_list('abgesetzte_position', 'steuersatz'))
        if any(n > 1 for n in mehrfach.values()):
            raise Befund('Abschlagsposition mehrfach abgesetzt')

    def alles_bezahlen(self):
        for beleg in self.feste():
            if (offen := services.offener_betrag(beleg)) > 0:
                services.zahlung_verbuchen(beleg_id=beleg.pk, datum=TAG,
                                           betrag=offen)

    def bezahlt_pruefen(self, soll_netto, summanden=0):
        """Zahlungen und Skonto gegen den Sollbetrag. Gerundet wird je Beleg,
        je Zeile und je Summand des Sollbetrags."""
        bezahlt = sum((z.betrag + z.skonto for z in
                       Zahlungszuordnung.objects.filter(
                           beleg__projekt=self.projekt)), D('0'))
        # Übersteigen Anzahlungen den Rest, ist die Rechnung ein Guthaben.
        bezahlt += sum((min(services.belegsummen(b).brutto, D('0'))
                        for b in self.feste(*Rechnungsart.endgueltige())),
                       D('0'))
        bezahlt += self.guthaben
        soll = cent(soll_netto * D('1.19'))
        spielraum = CENT * (2 + summanden + Belegposition.objects.filter(
            beleg__projekt=self.projekt, beleg__typ=BelegTyp.RECHNUNG).count())
        if abs(bezahlt - soll) > spielraum:
            raise Befund(f'Bezahlt {bezahlt}, geschuldet {soll}, '
                         f'Unterschied {bezahlt - soll}')


def _inhalt(beleg):
    return (beleg.nummer, beleg.belegdatum, beleg.umlage_nach_steuer,
            beleg.einbehalt, tuple(beleg.positionen.order_by('pk').values_list(
                'position', 'bezeichnung', 'menge', 'einheit', 'einzelpreis',
                'steuersatz', 'ist_abzug', 'auftragsposition_id',
                'abgesetzte_position_id')))


def neues_projekt() -> Projekt:
    if not Firma.objects.exists():
        Firma.objects.create(
            name='Zimmerei Beispiel GmbH', strasse='Weg 1', plz='84028',
            ort='Landshut', steuernummer='132/218/40391')
    kunde = Kontakt.anlegen(nummer='K-9100', name='Bauherr GmbH',
                            strasse='Am Platz 1', plz='84028', ort='Landshut')
    return Projekt.objects.create(nummer='2026-900', bezeichnung='Halle',
                                  kunde=kunde)


def zahlung_loesen(zuordnung):
    """Wie das Löschen der Zeile in der Zahlungsmaske."""
    if absetzend := zuordnung.absetzung():
        raise ValidationError(f'{absetzend} setzt den Abschlag ab.')
    zuordnung.zahlung.delete()


def neu_schreiben(w, z, **felder):
    """„Stornieren und neu schreiben“ ohne Änderung; Zahlungen vorher
    gelöst."""
    feste = w.feste()
    if not feste:
        return 'keine Rechnung'
    alt = z.choice(feste)
    for zuordnung in alt.zahlungszuordnungen.all():
        zahlung_loesen(zuordnung)
    vorher = netto(alt)
    storno, neu = services.rechnung_korrigieren(beleg_id=alt.pk)
    if netto(storno) + vorher != 0:
        raise Befund(f'{alt} und {storno} heben sich nicht auf')
    if netto(neu) != vorher:
        raise Befund(f'Neufassung von {alt}: {netto(neu)} statt {vorher}')
    if z.random() < 0.8:
        w.festschreiben(neu, **felder)
    return f'{alt.rechnungsart} {alt.nummer}'


def entwurf_loeschen(w, z):
    entwuerfe = w.entwuerfe()
    if not entwuerfe:
        return 'kein Entwurf'
    beleg = z.choice(entwuerfe)
    text = f'{beleg.rechnungsart} {beleg.pk}'
    beleg.delete()
    return text


@dataclass(frozen=True)
class Spiel:
    #: Ausgangslage aus einem Zufallsgenerator.
    welt: Callable
    #: Schritt und Gewicht. Ein Schritt bekommt Welt und Zufallsgenerator
    #: und gibt den Text für das Protokoll zurück.
    schritte: dict
    abschluss: Callable
    #: Unterwegs zulässig, im Abschluss ein Befund.
    abgelehnt: tuple = (services.FakturaError, ValidationError,
                        BelegNichtAenderbar)
    #: Kleinste und größte Zahl der Schritte.
    schrittzahl: tuple = (5, 30)

    def wuerfeln(self, startwert) -> list[Schritt]:
        z = random.Random(f'schritte-{startwert}')
        namen = [s.__name__ for s in self.schritte]
        return [Schritt(name, z.randrange(10**9)) for name in z.choices(
            namen, list(self.schritte.values()), k=z.randint(*self.schrittzahl))]

    def ausfuehren(self, startwert, schritte):
        """Spielt die Schritte in einer Transaktion durch, die danach
        zurückgerollt wird. Gibt Befund (leer, wenn keiner) und Welt
        zurück."""
        nach_name = {s.__name__: s for s in self.schritte}
        w, befund = None, ''
        with transaction.atomic():
            try:
                w = self.welt(random.Random(startwert))
                for schritt in schritte:
                    vorher = copy.deepcopy(w.__dict__)
                    try:
                        with transaction.atomic():
                            text = nach_name[schritt.name](
                                w, random.Random(schritt.startwert))
                    except self.abgelehnt as fehler:
                        text = f'abgelehnt: {fehler}'
                        # Wie die Datenbank zurück auf den Stand davor.
                        w.__dict__.update(vorher)
                    w.protokoll.append(f'{schritt.name}: {text}')
                    w.pruefen()
                w.protokoll.append('Abschluss')
                self.abschluss(w, random.Random(f'abschluss-{startwert}'))
            except Befund as fehler:
                befund = str(fehler)
            except self.abgelehnt as fehler:
                befund = f'Abschluss abgelehnt: {fehler}'
            except Exception as fehler:  # noqa: BLE001
                befund = f'{type(fehler).__name__}: {fehler}'
            transaction.set_rollback(True)
        return befund, w

    def kuerzen(self, startwert, schritte):
        """Entfernt Schritte, solange ein Befund bleibt."""
        i = 0
        while i < len(schritte):
            kuerzer = schritte[:i] + schritte[i + 1:]
            if self.ausfuehren(startwert, kuerzer)[0]:
                schritte = kuerzer
            else:
                i += 1
        return schritte

    def pruefen(self, startwert):
        """Ein Ablauf als Test; der Befund nennt den gekürzten Ablauf."""
        schritte = self.wuerfeln(startwert)
        if not self.ausfuehren(startwert, schritte)[0]:
            return
        if KUERZEN:
            schritte = self.kuerzen(startwert, schritte)
        befund, w = self.ausfuehren(startwert, schritte)
        zeilen = [f'Startwert {startwert}: {befund}']
        if w is not None:
            zeilen += [f'  {t}' for t in w.beschreibung()]
            zeilen += [f'  {i}. {t}' for i, t in enumerate(w.protokoll, 1)]
        pytest.fail('\n'.join(zeilen), pytrace=False)
