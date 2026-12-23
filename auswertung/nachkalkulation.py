"""Seite "Nachkalkulation": gebrauchte Zeit je Einheit und Leistung.

Grundlage sind Auftragspositionen abgeschlossener Projekte, auf die Zeit
erfasst ist. Gleich benannte Positionen mit gleicher Einheit bilden eine
Leistung. Positionen in Stunden bleiben außen vor, weil sich dort kein
Zeitbedarf je Einheit ergibt.

Nur abgeschlossene Projekte, weil bei laufenden Zeit und Menge noch nicht
zusammenpassen.
"""

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from urllib.parse import urlencode

from django.contrib import admin
from django.core.exceptions import PermissionDenied
from django.db.models import Sum
from django.shortcuts import render
from django.urls import reverse
from django.utils import timezone
from unfold.widgets import INPUT_CLASSES

from core import rechnen
from erfassung.formate import dauer_zeigen
from erfassung.models import Erfassungszeile, zeit_ist_aufwand_bedingung
from faktura import formate
from faktura import services as faktura_services
from faktura.models import Belegposition
from faktura.models import einheit as einheit_tabelle

#: Wie die Kalkulation, weil die Seite deren Stunden zeigt.
RECHT = 'faktura.view_positionskalkulation'

#: Stunden je Einheit auf Tausendstel, das sind 3,6 Sekunden. Zeitansätze für
#: Kleinteile liegen unter einer Hundertstelstunde.
STUNDEN_JE_EINHEIT = Decimal('0.001')

#: Einzeln aufgeführte Aufträge je Leistung, der jüngste zuerst.
AUFTRAEGE_EINZELN = 5

#: Auswahl nach Auftragsdatum: URL-Wert, Beschriftung, Jahre.
ZEITRAEUME = (('', 'Alle', None), ('1', '12 Monate', 1), ('3', '3 Jahre', 3))


def stunden_je_einheit(minuten: int, menge: Decimal) -> Decimal:
    """R-214."""
    return rechnen.auf_stufe(Decimal(minuten) / 60 / menge, STUNDEN_JE_EINHEIT)


@dataclass(frozen=True)
class Position:
    """Auftragsposition mit erfasster Zeit."""

    position: Belegposition
    #: Abgerechnete Menge (R-008), ohne Abrechnung die beauftragte.
    menge: Decimal
    minuten: int
    #: Geplante Minuten für ``menge`` (R-208), ``None`` ohne geplante Stunden.
    soll_minuten: int | None

    @property
    def gebraucht(self) -> Decimal:
        return stunden_je_einheit(self.minuten, self.menge)

    @property
    def auftrag_url(self) -> str:
        return reverse('auftragsakte', args=[self.position.beleg_id])


@dataclass
class Leistung:
    """Positionen gleicher Bezeichnung und Einheit."""

    bezeichnung: str
    einheit: str
    positionen: list[Position] = field(default_factory=list)

    @property
    def einheit_anzeige(self) -> str:
        return einheit_tabelle.anzeige(self.einheit)

    @property
    def auftraege(self) -> int:
        return len({p.position.beleg_id for p in self.positionen})

    @property
    def menge(self) -> Decimal:
        return sum((p.menge for p in self.positionen), Decimal('0'))

    @property
    def minuten(self) -> int:
        return sum(p.minuten for p in self.positionen)

    @property
    def zeit(self) -> str:
        return dauer_zeigen(self.minuten)

    @property
    def gebraucht(self) -> Decimal:
        """Stunden je Einheit über alle Positionen (R-214)."""
        return stunden_je_einheit(self.minuten, self.menge)

    @property
    def _geplante(self) -> list[Position]:
        return [p for p in self.positionen if p.soll_minuten is not None]

    @property
    def kalkuliert(self) -> Decimal | None:
        """Geplante Stunden je Einheit über die kalkulierten Positionen
        (R-215)."""
        geplante = self._geplante
        if not geplante:
            return None
        return stunden_je_einheit(sum(p.soll_minuten for p in geplante),
                                  sum(p.menge for p in geplante))

    @property
    def abweichung(self) -> int | None:
        """Gebrauchte gegen geplante Zeit derselben Positionen in ganzen
        Prozent (R-216), positiv bei Mehrverbrauch."""
        geplante = self._geplante
        soll = sum(p.soll_minuten for p in geplante)
        if not soll:
            return None
        ist = sum(p.minuten for p in geplante)
        return int(rechnen.auf_stufe(Decimal(ist - soll) * 100 / soll,
                                     Decimal('1')))

    @property
    def einzeln(self) -> list[Position]:
        return self.positionen[:AUFTRAEGE_EINZELN]

    @property
    def weitere(self) -> int:
        return max(len(self.positionen) - AUFTRAEGE_EINZELN, 0)


def _schluessel(position: Belegposition) -> tuple[str, str]:
    return ' '.join(position.bezeichnung.split()).casefold(), position.einheit


def leistungen(*, seit: date | None = None, suche: str = '',
               einheit: str = '') -> list[Leistung]:
    """Zeitbedarf je Leistung, die mit den meisten Stunden zuerst.

    ``seit`` begrenzt auf Aufträge ab diesem Belegdatum, ``suche`` auf
    Bezeichnungen, die alle Wörter enthalten, ``einheit`` auf einen
    UN/ECE-Code. Fünf Abfragen, unabhängig von der Zahl der Positionen.
    """
    zeilen = (Erfassungszeile.objects
              .filter(zeit_ist_aufwand_bedingung(),
                      projekt__abgeschlossen=True,
                      auftragsposition__isnull=False))
    if seit is not None:
        zeilen = zeilen.filter(auftragsposition__beleg__belegdatum__gte=seit)
    if einheit:
        zeilen = zeilen.filter(auftragsposition__einheit=einheit)
    for wort in suche.split():
        zeilen = zeilen.filter(auftragsposition__bezeichnung__icontains=wort)
    minuten = dict(zeilen.values('auftragsposition_id')
                   .annotate(minuten=Sum('dauer_minuten'))
                   .values_list('auftragsposition_id', 'minuten'))

    positionen = list(Belegposition.objects.filter(pk__in=minuten)
                      .select_related('beleg')
                      .order_by('-beleg__belegdatum', '-beleg_id',
                                'sortierung'))
    abgerechnet = faktura_services.abgerechnete_mengen(positionen)
    mengen = {p.pk: abgerechnet.get(p.pk) or p.menge for p in positionen}
    soll = faktura_services.sollwerte(positionen, mengen=mengen)

    ergebnis: dict[tuple, Leistung] = {}
    for position in positionen:
        # Optionale Positionen ohne Abrechnung haben Menge 0, Gutschriften
        # eine negative.
        if mengen[position.pk] <= 0:
            continue
        leistung = ergebnis.setdefault(_schluessel(position), Leistung(
            bezeichnung=position.bezeichnung, einheit=position.einheit))
        plan = soll.get(position.pk)
        leistung.positionen.append(Position(
            position=position, menge=mengen[position.pk],
            minuten=minuten[position.pk],
            soll_minuten=plan.minuten if plan else None))
    return sorted(ergebnis.values(), key=lambda z: (-z.minuten, z.bezeichnung))


def verweis_zur_kalkulation(request, position: Belegposition
                            ) -> list[tuple[str, str]]:
    """Zeitbedarf derselben Leistung für den Kopf der Kalkulation
    (``core.erweiterungen.kalkulationsverweise``)."""
    if not request.user.has_perm(RECHT):
        return []
    for leistung in leistungen(suche=position.bezeichnung,
                               einheit=position.einheit):
        if _schluessel(leistung.positionen[0].position) == _schluessel(position):
            anzahl = leistung.auftraege
            return [(
                f'Gebraucht: {formate.menge(leistung.gebraucht)} Std/'
                f'{leistung.einheit_anzeige} in {anzahl} '
                f'{"Auftrag" if anzahl == 1 else "Aufträgen"}',
                f'{reverse("nachkalkulation")}?'
                + urlencode({'suche': leistung.bezeichnung}))]
    return []


def _zeitraum(wert: str) -> tuple[str, date | None]:
    """Gewählter Zeitraum und sein Beginn; ein unbekannter Wert gilt als
    "Alle"."""
    for kennung, _, jahre in ZEITRAEUME:
        if kennung == wert and jahre:
            heute = timezone.localdate()
            # Der 29. Februar fällt in Nichtschaltjahren auf den 28.
            tag = min(heute.day, 28) if heute.month == 2 else heute.day
            return kennung, heute.replace(year=heute.year - jahre, day=tag)
    return '', None


def _zeitraumauswahl(gewaehlt: str, suche: str) -> Iterable[dict]:
    for kennung, titel, _ in ZEITRAEUME:
        werte = {name: wert for name, wert in
                 (('zeitraum', kennung), ('suche', suche)) if wert}
        yield {'titel': titel, 'aktiv': kennung == gewaehlt,
               'url': '?' + urlencode(werte)}


def nachkalkulation(request):
    """Seite "Nachkalkulation"."""
    if not request.user.has_perm(RECHT):
        raise PermissionDenied

    zeitraum, seit = _zeitraum(request.GET.get('zeitraum', ''))
    suche = request.GET.get('suche', '').strip()

    return render(request, 'admin/nachkalkulation.html', {
        **admin.site.each_context(request),
        'title': 'Nachkalkulation',
        'hilfe_anker': 'nachkalkulation',
        'leistungen': leistungen(seit=seit, suche=suche),
        'zeitraum': zeitraum,
        'zeitraeume': list(_zeitraumauswahl(zeitraum, suche)),
        'suche': suche,
        'feldklassen': ' '.join(INPUT_CLASSES),
    })
