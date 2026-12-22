"""Ausgegebene Angebote: offen, angenommen oder nicht beauftragt.

Die Annahme ergibt sich aus dem Auftrag oder der Rechnung, die aus dem
Angebot entsteht. Alles Übrige trägt der Benutzer ein
(``Angebotsverfolgung``). Ein Angebot ohne Ergebnis gilt nach
``ABLAUF_NACH_TAGEN`` als nicht beauftragt, damit Liste und Trefferquote auch
ohne Pflege stimmen.
"""

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal

from django.db import transaction
from django.db.models import (
    Case,
    CharField,
    Exists,
    OuterRef,
    Q,
    QuerySet,
    TextChoices,
    Value,
    When,
)
from django.db.models.functions import Coalesce, Greatest
from django.utils import timezone

from core import rechnen

from ..models import (
    Angebotsergebnis,
    Angebotsverfolgung,
    Beleg,
    BelegStatus,
    BelegTyp,
)
from .fehler import FalscherStatus
from .summen import nettosummen

NULL = Decimal('0.00')

#: Tage nach dem Belegdatum, ab denen ein Angebot ohne Antwort nachzufassen
#: ist. Festgelegt.
NACHFASSEN_AB_TAGEN = 14

#: Tage nach dem Belegdatum oder der letzten Wiedervorlage, nach denen ein
#: Angebot ohne Ergebnis als nicht beauftragt gilt. Festgelegt; ein halbes
#: Jahr liegt über den üblichen Bindefristen.
ABLAUF_NACH_TAGEN = 180


class Angebotsstand(TextChoices):
    """Stand eines ausgegebenen Angebots (R-219)."""

    OFFEN = 'offen', 'offen'
    ANGENOMMEN = 'angenommen', 'angenommen'
    VERLOREN = 'verloren', 'nicht beauftragt'
    ERSETZT = 'ersetzt', 'ersetzt'


def mit_angebotsstand(angebote: QuerySet, stichtag: date | None = None
                      ) -> QuerySet:
    """Ergänzt ``stand`` an ausgegebenen Angeboten (R-219), leer am Entwurf.

    Der Folgebeleg geht dem eingetragenen Ergebnis vor: Ein später doch
    erteilter Auftrag macht ein abgelehntes Angebot zum angenommenen.
    """
    stichtag = stichtag or timezone.localdate()
    folgebeleg = (Beleg.objects
                  .filter(vorgaenger=OuterRef('pk'),
                          typ__in=(BelegTyp.AUFTRAG, BelegTyp.RECHNUNG))
                  .exclude(status=BelegStatus.STORNIERT))
    abgelaufen = Q(bezugstag__lt=stichtag - timedelta(days=ABLAUF_NACH_TAGEN))
    # Das Ergebnis über Coalesce, weil der LEFT JOIN ohne Eintrag NULL liefert.
    return angebote.annotate(
        ergebnis=Coalesce('verfolgung__ergebnis', Value('')),
        bezugstag=Greatest('belegdatum', Coalesce(
            'verfolgung__wiedervorlage_am', 'belegdatum')),
    ).annotate(stand=Case(
        When(status=BelegStatus.ENTWURF, then=Value('')),
        When(Exists(folgebeleg), then=Value(Angebotsstand.ANGENOMMEN)),
        When(ergebnis=Angebotsergebnis.ANGENOMMEN,
             then=Value(Angebotsstand.ANGENOMMEN)),
        When(ergebnis=Angebotsergebnis.ERSETZT,
             then=Value(Angebotsstand.ERSETZT)),
        When(~Q(ergebnis=''), then=Value(Angebotsstand.VERLOREN)),
        When(abgelaufen | Q(projekt__abgeschlossen=True),
             then=Value(Angebotsstand.VERLOREN)),
        default=Value(Angebotsstand.OFFEN),
        output_field=CharField(),
    ))


def _ausgegebene() -> QuerySet:
    """Ausgegebene Angebote. Das Festschreiben setzt das Belegdatum; ohne
    Datum sind nur Zeilen, die an den Services vorbei entstanden sind."""
    return Beleg.objects.filter(
        typ=BelegTyp.ANGEBOT, status=BelegStatus.FESTGESCHRIEBEN,
        belegdatum__isnull=False)


@dataclass(frozen=True)
class OffenesAngebot:
    """Ausgegebenes Angebot ohne Auftrag und ohne Ergebnis."""

    beleg: Beleg
    netto: Decimal
    stichtag: date

    @property
    def verfolgung(self) -> Angebotsverfolgung | None:
        return getattr(self.beleg, 'verfolgung', None)

    @property
    def wiedervorlage_am(self) -> date | None:
        return self.verfolgung and self.verfolgung.wiedervorlage_am

    @property
    def tage(self) -> int:
        return (self.stichtag - self.beleg.belegdatum).days

    @property
    def nachfassen_am(self) -> date:
        """Wiedervorlage, sonst Belegdatum plus ``NACHFASSEN_AB_TAGEN``."""
        return self.wiedervorlage_am or (
            self.beleg.belegdatum + timedelta(days=NACHFASSEN_AB_TAGEN))

    @property
    def ist_faellig(self) -> bool:
        return self.nachfassen_am <= self.stichtag


def offene_angebote(stichtag: date | None = None) -> list[OffenesAngebot]:
    """Offene Angebote nach dem Tag, an dem nachzufassen ist, der früheste
    zuerst."""
    stichtag = stichtag or timezone.localdate()
    offen = mit_angebotsstand(_ausgegebene(), stichtag).filter(
        stand=Angebotsstand.OFFEN)
    netto = nettosummen(offen.values('pk'))
    angebote = [
        OffenesAngebot(beleg=beleg, netto=netto.get(beleg.pk, NULL),
                       stichtag=stichtag)
        for beleg in offen.select_related(
            'verfolgung', 'ansprechpartner', 'kunde', 'projekt__kunde')
        .prefetch_related('ansprechpartner__kontaktwege',
                          'kunde__kontaktwege',
                          'projekt__kunde__kontaktwege')]
    return sorted(angebote, key=lambda a: (a.nachfassen_am,
                                           a.beleg.belegdatum, a.beleg.pk))


@dataclass
class Angebotsmenge:
    """Anzahl und Netto einer Gruppe von Angeboten."""

    titel: str = ''
    anzahl: int = 0
    netto: Decimal = NULL

    def hinzu(self, netto: Decimal) -> None:
        self.anzahl += 1
        self.netto += netto


@dataclass
class Angebotserfolg:
    """Angebote eines Zeitraums nach ihrem Stand (R-220)."""

    angenommen: Angebotsmenge = field(
        default_factory=lambda: Angebotsmenge('Angenommen'))
    verloren: Angebotsmenge = field(
        default_factory=lambda: Angebotsmenge('Nicht beauftragt'))
    offen: Angebotsmenge = field(
        default_factory=lambda: Angebotsmenge('Offen'))
    #: Die nicht beauftragten nach Grund, der größte Betrag zuerst.
    gruende: list[Angebotsmenge] = field(default_factory=list)

    @staticmethod
    def _quote(teil, rest) -> int | None:
        gesamt = teil + rest
        if not gesamt:
            return None
        return int(rechnen.auf_stufe(
            Decimal(teil) / Decimal(gesamt) * 100, Decimal('1')))

    @property
    def quote(self) -> int | None:
        """Anteil der angenommenen an den entschiedenen Angeboten in
        Prozent, ``None`` ohne entschiedenes Angebot."""
        return self._quote(self.angenommen.anzahl, self.verloren.anzahl)

    @property
    def quote_netto(self) -> int | None:
        """Wie ``quote``, nach Nettobetrag der Angebote."""
        return self._quote(self.angenommen.netto, self.verloren.netto)

    @property
    def entschieden(self) -> int:
        return self.angenommen.anzahl + self.verloren.anzahl


def angebotserfolg(*, seit: date | None = None, bis: date | None = None,
                   stichtag: date | None = None) -> Angebotserfolg:
    """Heutiger Stand der Angebote mit Belegdatum im Zeitraum, ohne
    ersetzte. Ohne Angabe die letzten zwölf Monate."""
    stichtag = stichtag or timezone.localdate()
    bis = bis or stichtag
    seit = seit or bis - timedelta(days=365)
    angebote = mit_angebotsstand(
        _ausgegebene().filter(belegdatum__gte=seit, belegdatum__lte=bis),
        stichtag).exclude(stand=Angebotsstand.ERSETZT)
    netto = nettosummen(angebote.values('pk'))

    erfolg = Angebotserfolg()
    ziel = {Angebotsstand.ANGENOMMEN: erfolg.angenommen,
            Angebotsstand.VERLOREN: erfolg.verloren,
            Angebotsstand.OFFEN: erfolg.offen}
    gruende: dict[str, Angebotsmenge] = {}
    for pk, stand, ergebnis in angebote.values_list('pk', 'stand', 'ergebnis'):
        betrag = netto.get(pk, NULL)
        ziel[stand].hinzu(betrag)
        if stand == Angebotsstand.VERLOREN:
            gruende.setdefault(ergebnis, Angebotsmenge(
                Angebotsergebnis(ergebnis).label if ergebnis
                else 'Ohne Ergebnis abgelaufen')).hinzu(betrag)
    erfolg.gruende = sorted(gruende.values(),
                            key=lambda g: (-g.netto, g.titel))
    return erfolg


@transaction.atomic
def angebotsstand_eintragen(*, angebot_ids: Iterable[int], ergebnis: str = '',
                            wiedervorlage_am: date | None = None,
                            notiz: str | None = None) -> int:
    """Trägt Ergebnis oder Wiedervorlage an ausgegebenen Angeboten ein und
    gibt deren Anzahl zurück.

    Ein Ergebnis löscht die Wiedervorlage. ``notiz=None`` lässt vorhandene
    Notizen unverändert, für den Eintrag an mehreren Angeboten.
    """
    ergebnis = Angebotsergebnis(ergebnis).value if ergebnis else ''
    angebote = list(Beleg.objects.select_for_update().filter(
        pk__in=list(angebot_ids)).order_by('pk'))
    for angebot in angebote:
        if (angebot.typ != BelegTyp.ANGEBOT
                or angebot.status != BelegStatus.FESTGESCHRIEBEN):
            raise FalscherStatus(
                f'{angebot} ist kein ausgegebenes Angebot.')
    for angebot in angebote:
        eintrag, _ = Angebotsverfolgung.objects.get_or_create(angebot=angebot)
        if ergebnis != eintrag.ergebnis:
            eintrag.ergebnis_am = timezone.localdate() if ergebnis else None
        eintrag.ergebnis = ergebnis
        eintrag.wiedervorlage_am = None if ergebnis else wiedervorlage_am
        if notiz is not None:
            eintrag.notiz = notiz.strip()
        eintrag.save()
    return len(angebote)
