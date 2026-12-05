"""Monatsabschluss der Arbeitszeit.

Ein abgeschlossener Monat ist für den ganzen Betrieb gesperrt: Arbeitstage
dieses Monats lassen sich weder anlegen noch ändern noch löschen. Die
Sperre prüft ``Arbeitstag`` selbst (``save()``, ``clean()`` und
``pre_delete``), damit jeder Schreibweg sie einhält. Die LODAS-Datei gibt
es nur für abgeschlossene Monate, damit ein übergebener Monat nicht mit
geänderten Stunden ein zweites Mal übergeben wird.

Schnittstelle für weitere Schreibwege (Übernahme vom Handy):
``speichern(tag)`` und ``loeschen(tag)`` werfen ``MonatGesperrt`` vor jeder
anderen Prüfung, danach ``ValidationError``.
"""

from django.db import transaction
from django.utils import timezone

from .models import Arbeitstag, MonatGesperrt, Monatsabschluss, monat_pruefen
from .monat import Monat

__all__ = ['AbschlussFehler', 'MonatGesperrt', 'abschliessen',
           'abschliessbar', 'ist_abgeschlossen', 'loeschen', 'oeffnen',
           'speichern', 'stand']


class AbschlussFehler(Exception):
    """Abschließen oder Öffnen abgelehnt; der Text wird angezeigt."""


def stand(monat: Monat) -> Monatsabschluss | None:
    """Der Datensatz des Monats; ``None``, solange er nie abgeschlossen
    wurde."""
    return Monatsabschluss.objects.filter(monat=monat.erster).first()


def ist_abgeschlossen(monat: Monat) -> bool:
    return Monatsabschluss.objects.filter(
        monat=monat.erster, abgeschlossen=True).exists()


def abschliessbar(monat: Monat, heute=None) -> bool:
    """Ein Monat lässt sich ab dem Ersten des Folgemonats abschließen, weil
    ein laufender Monat sonst auch das Terminal sperrte."""
    heute = heute or timezone.localdate()
    return monat.letzter < heute


@transaction.atomic
def abschliessen(monat: Monat, benutzer, heute=None) -> Monatsabschluss:
    """Schließt ``monat`` ab. Wirft ``AbschlussFehler`` im laufenden Monat
    und bei einem bereits abgeschlossenen Monat."""
    if not abschliessbar(monat, heute):
        raise AbschlussFehler(
            f'{monat.name} lässt sich erst ab dem '
            f'{monat.nachher.erster:%d.%m.%Y} abschließen.')
    # Kein get_or_create, weil das Anlegen einen Eintrag ohne Benutzer in
    # die Änderungsgeschichte schriebe.
    eintrag = (Monatsabschluss.objects.select_for_update()
               .filter(monat=monat.erster).first()
               or Monatsabschluss(monat=monat.erster))
    if eintrag.abgeschlossen:
        raise AbschlussFehler(f'{monat.name} ist schon abgeschlossen.')
    eintrag.abgeschlossen = True
    eintrag.abgeschlossen_am = timezone.now()
    eintrag.abgeschlossen_von = benutzer
    eintrag._history_user = benutzer
    eintrag.save()
    return eintrag


@transaction.atomic
def oeffnen(monat: Monat, benutzer) -> Monatsabschluss:
    """Hebt den Abschluss von ``monat`` auf. Wirft ``AbschlussFehler``, wenn
    der Monat nicht abgeschlossen ist."""
    eintrag = (Monatsabschluss.objects.select_for_update()
               .filter(monat=monat.erster, abgeschlossen=True).first())
    if eintrag is None:
        raise AbschlussFehler(f'{monat.name} ist nicht abgeschlossen.')
    eintrag.abgeschlossen = False
    eintrag.geoeffnet_am = timezone.now()
    eintrag.geoeffnet_von = benutzer
    eintrag._history_user = benutzer
    eintrag.save()
    return eintrag


@transaction.atomic
def speichern(tag: Arbeitstag) -> Arbeitstag:
    """Prüft und speichert einen Arbeitstag.

    Wirft ``MonatGesperrt``, wenn der Monat (oder bei einer Änderung der
    bisherige Monat) abgeschlossen ist, sonst ``ValidationError`` aus
    ``full_clean()``.
    """
    tag.sperre_pruefen()
    tag.full_clean()
    tag.save()
    return tag


@transaction.atomic
def loeschen(tag: Arbeitstag) -> None:
    """Löscht einen Arbeitstag. Wirft ``MonatGesperrt`` in einem
    abgeschlossenen Monat."""
    monat_pruefen(tag.datum)
    tag.delete()
