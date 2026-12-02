"""Kommen und Gehen am Terminal.

Das Terminal ist ein Tablet in Halle oder Werkstatt, angemeldet mit einem
Konto, das nur ``RECHT_TERMINAL`` hat. Personen wählen ihren Namen und
tippen „Kommen“ oder „Gehen“; erfasst wird die Uhrzeit des Servers, auf die
Minute abgeschnitten, damit die Uhr des Geräts keine Rolle spielt.

Am Terminal stehen alle aktiven Benutzer mit Personalnummer. Erfasst wird
nur der heutige Tag; Korrekturen erfolgen in der Liste „Arbeitstage“.

Mit ``Firma.terminal_pin`` weist sich jede Person beim Buchen mit ihrer PIN
aus (``User.pin``, Hash wie ein Passwort). Die Korrektur des letzten
Schritts (``korrigieren``) verlangt die PIN immer, damit nur die Person
selbst eine fremde Fehlbuchung zurücknimmt. Nach ``FEHLVERSUCHE`` falschen
Eingaben ist die Person ``SPERRE`` Sekunden am Terminal gesperrt; der Zähler
liegt im Cache ``drosselung``, den alle Worker teilen.
"""

from dataclasses import dataclass
from datetime import datetime

from django.contrib.auth import get_user_model
from django.contrib.auth.hashers import check_password
from django.core.cache import caches
from django.db import transaction
from django.utils import timezone

from faktura.models import Firma

from .models import Arbeitstag, dauer_in_minuten

FEHLVERSUCHE = 5
SPERRE = 15 * 60

#: Vorbelegung der Pause ohne angelegte Firma, wie der Feldwert dort.
PAUSE_OHNE_FIRMA = 30


class TerminalFehler(Exception):
    """Buchung abgelehnt; der Text wird am Terminal angezeigt."""


@dataclass(frozen=True)
class Stand:
    """Stand einer Person heute: ``offen`` (noch nicht gekommen),
    ``anwesend`` oder ``gegangen``."""

    person: object
    tag: Arbeitstag | None

    @property
    def zustand(self) -> str:
        if self.tag is None:
            return 'offen'
        return 'anwesend' if self.tag.ende is None else 'gegangen'


def jetzt() -> datetime:
    """Ortszeit, auf die Minute abgeschnitten."""
    return timezone.localtime().replace(second=0, microsecond=0)


def pause_vorgabe() -> int:
    """Übliche Pause des Betriebs aus der eigenen Firma."""
    firma = Firma.aktuelle()
    return firma.pause_vorgabe_minuten if firma else PAUSE_OHNE_FIRMA


def pin_abfragen() -> bool:
    firma = Firma.aktuelle()
    return bool(firma and firma.terminal_pin)


def personen():
    """Alle aktiven Benutzer mit Personalnummer, nach Vornamen, weil man
    sich im Betrieb beim Vornamen kennt."""
    return (get_user_model().objects
            .filter(is_active=True)
            .exclude(personalnummer='')
            .order_by('first_name', 'last_name', 'username'))


def staende(datum=None) -> list[Stand]:
    """Stand jeder Person am Terminal für ``datum`` (Vorgabe heute)."""
    datum = datum or timezone.localdate()
    tage = {t.benutzer_id: t
            for t in Arbeitstag.objects.filter(datum=datum)}
    return [Stand(person, tage.get(person.pk)) for person in personen()]


def stand(person, datum=None) -> Stand:
    datum = datum or timezone.localdate()
    return Stand(person, Arbeitstag.objects.filter(
        benutzer=person, datum=datum).first())


def pause_beim_gehen(tag: Arbeitstag, ende) -> int:
    """Vorbelegung der Pause beim Gehen: die übliche Pause, bei kürzerer
    Anwesenheit 0, weil die Pause sonst die ganze Zeit aufzehrte."""
    vorgabe = pause_vorgabe()
    anwesend = dauer_in_minuten(tag.beginn, ende, 0)
    return vorgabe if anwesend > vorgabe else 0


# ── PIN ──────────────────────────────────────────────────────────────────

def _schluessel(person) -> str:
    return f'arbeitszeit-terminal-pin-{person.pk}'


def gesperrt(person) -> bool:
    return caches['drosselung'].get(_schluessel(person), 0) >= FEHLVERSUCHE


def pin_pruefen(person, pin: str) -> None:
    """Wirft ``TerminalFehler``, wenn die PIN fehlt oder falsch ist oder die
    Person nach zu vielen Fehlversuchen gesperrt ist."""
    if not person.pin:
        raise TerminalFehler('Keine PIN hinterlegt. Im Büro eine PIN '
                             'festlegen lassen.')
    cache = caches['drosselung']
    if gesperrt(person):
        raise TerminalFehler('Zu viele falsche PINs. In 15 Minuten wieder '
                             'versuchen oder im Büro melden.')
    if not check_password(pin or '', person.pin):
        try:
            cache.incr(_schluessel(person))
        except ValueError:
            cache.set(_schluessel(person), 1, SPERRE)
        raise TerminalFehler('PIN falsch.')
    cache.delete(_schluessel(person))


# ── Buchen ───────────────────────────────────────────────────────────────

@transaction.atomic
def kommen(person, zeitpunkt: datetime | None = None) -> Arbeitstag:
    """Legt den Arbeitstag mit Beginn an."""
    zeitpunkt = zeitpunkt or jetzt()
    if Arbeitstag.objects.select_for_update().filter(
            benutzer=person, datum=zeitpunkt.date()).exists():
        raise TerminalFehler('Für heute ist schon ein Beginn erfasst.')
    tag = Arbeitstag(benutzer=person, datum=zeitpunkt.date(),
                     beginn=zeitpunkt.time())
    tag.full_clean()
    tag.save()
    return tag


@transaction.atomic
def gehen(person, pause_minuten: int,
          zeitpunkt: datetime | None = None) -> Arbeitstag:
    """Setzt Ende und Pause des heutigen Arbeitstags."""
    zeitpunkt = zeitpunkt or jetzt()
    tag = (Arbeitstag.objects.select_for_update()
           .filter(benutzer=person, datum=zeitpunkt.date()).first())
    if tag is None:
        raise TerminalFehler('Für heute ist kein Beginn erfasst.')
    if tag.ende is not None:
        raise TerminalFehler('Für heute ist das Ende schon erfasst.')
    if zeitpunkt.time() <= tag.beginn:
        raise TerminalFehler('Gehen frühestens eine Minute nach dem Kommen.')
    tag.ende = zeitpunkt.time()
    tag.pause_minuten = pause_minuten
    anwesend = dauer_in_minuten(tag.beginn, tag.ende, 0)
    if pause_minuten >= anwesend:
        raise TerminalFehler(
            f'Pause muss kürzer sein als die Anwesenheit '
            f'({anwesend} Minuten).')
    tag.full_clean()
    tag.save()
    return tag


@transaction.atomic
def korrigieren(person, datum=None) -> str:
    """Nimmt den letzten Schritt des heutigen Tages zurück: ein erfasstes
    Ende wird entfernt (die Person ist wieder anwesend), sonst der ganze
    Tag (die Person ist abwesend). Gibt den Text der Bestätigung zurück.

    Nur am selben Tag; ältere Tage korrigiert die Person in der Liste oder
    das Büro. Die Änderungsgeschichte hält den Schritt fest.
    """
    datum = datum or timezone.localdate()
    tag = (Arbeitstag.objects.select_for_update()
           .filter(benutzer=person, datum=datum).first())
    if tag is None:
        raise TerminalFehler('Für heute ist nichts erfasst.')
    if tag.ende is not None:
        text = f'Gehen {tag.ende:%H:%M} entfernt'
        tag.ende = None
        tag.pause_minuten = 0
        tag.save()
    else:
        text = f'Kommen {tag.beginn:%H:%M} entfernt'
        tag.delete()
    return text
