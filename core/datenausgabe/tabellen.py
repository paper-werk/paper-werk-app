"""Tabellen der Datenausgabe, abgeleitet aus den Modellen.

Je Feld entsteht eine Spalte mit dem Namen des Feldes. Ein Fremdschlüssel
ergibt ``<feld>_id`` und, wenn das Ziel ein lesbares Kennzeichen hat
(``LESBAR``), eine zweite Spalte damit. Bezeichnung und Beschreibung stammen
aus ``verbose_name``, ``help_text`` und ``db_comment``.
"""

from collections.abc import Iterator
from dataclasses import dataclass, replace
from datetime import date

from django.apps import apps
from django.conf import settings
from django.contrib.admin.models import LogEntry
from django.db import models
from django.utils.functional import cached_property

from core import erweiterungen

#: Felder, deren Wert einen Datensatz für Menschen benennt; das erste
#: vorhandene steht neben dem Fremdschlüssel.
LESBAR = ('nummer', 'username')

#: Bestandteile von Feldnamen, die Zugangsdaten bezeichnen. Diese Felder gehen
#: nie in die Ausgabe, auch nicht über ``Ausgaberegel.nur``, weil Zusätze ohne
#: eigene Regel ausgegeben werden.
GEHEIM = {'passwort', 'password', 'kennwort', 'token', 'secret', 'geheimnis',
          'pin', 'hash', 'apikey'}

#: Präfix der Modelle von django-simple-history.
HISTORIE = 'Historical'

ARTEN = (
    (models.FileField, 'Datei'),
    (models.BooleanField, 'Ja/Nein'),
    (models.DateTimeField, 'Zeitpunkt'),
    (models.DateField, 'Datum'),
    (models.TimeField, 'Uhrzeit'),
    ((models.DecimalField, models.IntegerField, models.FloatField), 'Zahl'),
)


@dataclass(frozen=True)
class Spalte:
    """Spalte einer Tabelle. ``lookup`` ist der Pfad für ``values_list``,
    leer an berechneten Spalten."""

    name: str
    bezeichnung: str
    art: str
    beschreibung: str = ''
    verweis: str = ''
    lookup: str = ''
    auswahl: dict | None = None


def _beschreibung(feld) -> str:
    texte = (str(feld.help_text or ''), str(feld.db_comment or ''))
    return ' '.join(dict.fromkeys(t.strip() for t in texte if t.strip()))


def _art(feld) -> str:
    return next((art for klasse, art in ARTEN if isinstance(feld, klasse)),
                'Text')


def _ist_geheim(feld) -> bool:
    return not GEHEIM.isdisjoint(feld.name.lower().split('_'))


def _spalten(feld) -> Iterator[Spalte]:
    bezeichnung = str(feld.verbose_name)
    if not feld.is_relation:
        yield Spalte(feld.name, bezeichnung, _art(feld), _beschreibung(feld),
                     lookup=feld.name,
                     auswahl=dict(feld.flatchoices) or None)
        return
    ziel = feld.related_model._meta
    yield Spalte(feld.attname, bezeichnung, 'Verweis', _beschreibung(feld),
                 verweis=f'{ziel.app_label}/{ziel.model_name}',
                 lookup=feld.attname)
    vorhanden = {f.name for f in ziel.concrete_fields}
    if lesbar := next((name for name in LESBAR if name in vorhanden), None):
        yield Spalte(f'{feld.name}_{lesbar}', bezeichnung,
                     'Text', f'{ziel.get_field(lesbar).verbose_name} zu '
                             f'{feld.attname}.',
                     lookup=f'{feld.name}__{lesbar}')


class Tabelle:
    """Ein Modell als Tabelle der Ausgabe."""

    def __init__(self, modell):
        self.modell = modell
        self.meta = modell._meta
        #: Historien richten sich nach der Regel ihres Modells.
        self.ist_historie = modell.__name__.startswith(HISTORIE)
        self.stamm = self.meta.model_name.removeprefix(HISTORIE.lower())
        self.regel = erweiterungen.ausgaberegel(
            f'{self.meta.app_label}.{self.stamm}')

    @property
    def name(self) -> str:
        """``faktura/beleg``, Historien ``erfassung/fremdleistung_aenderungen``."""
        return (f'{self.meta.app_label}/{self.stamm}'
                f'{"_aenderungen" if self.ist_historie else ""}')

    @property
    def titel(self) -> str:
        if self.ist_historie:
            return f'{self.modell.instance_type._meta.verbose_name_plural}: Änderungen'
        if self.meta.auto_created:
            return (f'{self.meta.auto_created._meta.verbose_name_plural}: '
                    f'Verknüpfungen')
        return str(self.meta.verbose_name_plural)

    @cached_property
    def spalten(self) -> list[Spalte]:
        nur, ohne = self.regel.nur, self.regel.ohne
        spalten = [
            spalte for feld in self.meta.concrete_fields
            if feld.name not in ohne and (not nur or feld.name in nur)
            and not _ist_geheim(feld)
            for spalte in _spalten(feld)]
        return [replace(s, art='Zahl') if s.name in self.regel.zahlen else s
                for s in spalten]

    @cached_property
    def berechnete(self) -> list[Spalte]:
        if self.ist_historie or not self.regel.berechnet:
            return []
        return [Spalte(s.name, s.bezeichnung, 'Zahl', s.beschreibung)
                for s in self.regel.berechnet.spalten]

    @cached_property
    def dateifelder(self) -> list[models.FileField]:
        """Dateien des Modells. Historien haben keine eigenen."""
        namen = {s.lookup for s in self.spalten}
        return [] if self.ist_historie else [
            f for f in self.meta.concrete_fields
            if isinstance(f, models.FileField) and f.name in namen]

    def datensaetze(self, von: date | None, bis: date | None):
        """Datensätze im Zeitraum. Ohne ``Ausgaberegel.datum`` alle, weil
        Stammdaten keinem Zeitraum zugeordnet sind."""
        menge = self.modell._base_manager.all()
        if feld := self.regel.datum:
            if von:
                menge = menge.filter(**{f'{feld}__gte': von})
            if bis:
                menge = menge.filter(**{f'{feld}__lte': bis})
        return menge

    def zeilen(self, von: date | None, bis: date | None) -> Iterator[tuple]:
        """Zeilen in der Reihenfolge von ``spalten`` und ``berechnete``."""
        menge = self.datensaetze(von, bis).order_by('pk')
        pfade = [s.lookup for s in self.spalten]
        if not self.berechnete:
            yield from menge.values_list(*pfade).iterator(chunk_size=2000)
            return
        werte = self.regel.berechnet.werte(menge.order_by())
        leer = (None,) * len(self.berechnete)
        for pk, *zeile in menge.values_list('pk', *pfade).iterator(
                chunk_size=2000):
            yield (*zeile, *werte.get(pk, leer))


@dataclass(frozen=True)
class Bereich:
    """Tabellen einer App, einzeln wählbar über ``--nur``."""

    schluessel: str
    titel: str
    tabellen: list[Tabelle]


def _app_labels() -> list[str]:
    zusaetze = {c.name: c.label for c in apps.get_app_configs()}
    return list(dict.fromkeys([
        *erweiterungen.fachliche_apps(),
        *(zusaetze[name] for name in settings.PAPERWERK_ZUSATZAPPS
          if name in zusaetze)]))


def bereiche() -> list[Bereich]:
    """Alle Bereiche mit mindestens einem Modell, in der Reihenfolge der
    Registrierung."""
    ergebnis = []
    for label in _app_labels():
        konfiguration = apps.get_app_config(label)
        tabellen = [Tabelle(m) for m in konfiguration.get_models(
                        include_auto_created=True)
                    if m._meta.managed and not m._meta.proxy]
        if tabellen:
            ergebnis.append(Bereich(
                label, str(konfiguration.verbose_name),
                sorted(tabellen, key=lambda t: t.name)))
    return ergebnis


def protokoll(labels, von: date | None, bis: date | None):
    """Einträge aus Djangos ``LogEntry`` zu Objekten der Apps ``labels``."""
    menge = LogEntry.objects.filter(content_type__app_label__in=labels)
    if von:
        menge = menge.filter(action_time__date__gte=von)
    if bis:
        menge = menge.filter(action_time__date__lte=bis)
    return menge.select_related('user', 'content_type').order_by('pk')
