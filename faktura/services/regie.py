"""Abrechnung von Regieberichten: offene Positionen und ihre Übernahme in eine
Rechnung.

Jede Regieposition wird genau einmal berechnet oder von der Berechnung
ausgenommen (``Belegposition.regie_berechnet_in``, ``nicht_berechnen``). Der
Stand eines Berichts ergibt sich daraus und wird nicht gespeichert.

Übernommen wird nur in die gewöhnliche Rechnung. Abschlags- und
Schlussrechnung rechnen den Auftrag ab, Regie steht außerhalb davon.
"""

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from django.db import transaction
from django.db.models import F, Q, QuerySet
from django.db.models.functions import Coalesce
from django.utils import timezone

from ..models import (
    Beleg,
    Belegposition,
    BelegStatus,
    BelegTyp,
    Katalogposition,
    Rechnungsart,
    Zeilenart,
)
from ..models import einheit as einheit_tabelle
from ..models import steuersatz as steuersatz_tabelle
from .anlegen import (
    auftragszuschlaege_ergaenzen,
    beleg_anlegen,
    position_hinzufuegen,
)
from .fehler import FalscherStatus, StundensatzFehlt

#: Leistungsposition ohne Rechnung und nicht von der Berechnung ausgenommen.
OFFEN = Q(zeilenart=Zeilenart.LEISTUNG, regie_berechnet_in__isnull=True,
          nicht_berechnen=False)


def regiepositionen(projekt=None) -> QuerySet[Belegposition]:
    """Positionen ausgegebener Regieberichte nach Tag, ohne Datum am Ende."""
    positionen = Belegposition.objects.filter(
        beleg__typ=BelegTyp.REGIEBERICHT,
        beleg__status=BelegStatus.FESTGESCHRIEBEN,
        zeilenart=Zeilenart.LEISTUNG)
    if projekt is not None:
        positionen = positionen.filter(beleg__projekt=projekt)
    return positionen.order_by(
        F('leistung_von').asc(nulls_last=True), 'beleg__nummer',
        'sortierung', 'pk')


def offene_regiepositionen(projekt=None) -> QuerySet[Belegposition]:
    """Regiepositionen ohne Rechnung, auch ohne Entwurf, und nicht von der
    Berechnung ausgenommen."""
    return regiepositionen(projekt).filter(OFFEN)


def regieberichte_im_entwurf(projekt) -> QuerySet[Beleg]:
    """Entwürfe des Projekts mit offenen Positionen, auch wieder geöffnete.
    Übernehmen lassen sie sich erst nach dem Festschreiben."""
    return Beleg.objects.filter(
        projekt=projekt, typ=BelegTyp.REGIEBERICHT,
        status=BelegStatus.ENTWURF,
        pk__in=Belegposition.objects.filter(OFFEN).values('beleg'),
    ).order_by('pk')


#: Tage nach der Leistung, ab denen offene Regie auf der Startseite steht.
#: § 15 Abs. 4 VOB/B verlangt Stundenlohnrechnungen längstens alle vier Wochen.
REGIE_ABRECHNEN_NACH_TAGEN = 28


@dataclass(frozen=True)
class LiegendeRegie:
    """Offene Regieleistungen, die abzurechnen sind (R-221)."""

    berichte: int
    #: Nur Positionen in Stunden; Material hat andere Einheiten.
    stunden: Decimal
    aelteste: date


def liegende_regie(stichtag: date | None = None) -> LiegendeRegie | None:
    """Offene Regiepositionen, deren Leistung ``REGIE_ABRECHNEN_NACH_TAGEN``
    oder länger zurückliegt, ``None`` ohne solche. Eine Position ohne Tag
    zählt ab dem Belegdatum."""
    stichtag = stichtag or timezone.localdate()
    positionen = list(
        offene_regiepositionen()
        .annotate(tag=Coalesce('leistung_von', 'beleg__belegdatum'))
        .filter(tag__lte=stichtag - timedelta(days=REGIE_ABRECHNEN_NACH_TAGEN)))
    if not positionen:
        return None
    return LiegendeRegie(
        berichte=len({p.beleg_id for p in positionen}),
        stunden=sum((p.menge for p in positionen if ist_stunde(p)),
                    Decimal('0')),
        aelteste=min(p.tag for p in positionen))


def nimmt_regie_auf(beleg: Beleg) -> bool:
    """Ob der Beleg Regiepositionen aufnimmt: Entwurf einer gewöhnlichen
    Rechnung mit Projekt."""
    return (beleg.typ == BelegTyp.RECHNUNG
            and beleg.rechnungsart == Rechnungsart.NORMAL
            and beleg.ist_aenderbar and beleg.projekt_id is not None)


def rechnungsentwuerfe_fuer_regie(projekt) -> QuerySet[Beleg]:
    """Entwürfe des Projekts, die Regiepositionen aufnehmen
    (``nimmt_regie_auf``), neueste zuerst."""
    return Beleg.objects.filter(
        projekt=projekt, typ=BelegTyp.RECHNUNG,
        rechnungsart=Rechnungsart.NORMAL,
        status=BelegStatus.ENTWURF).order_by('-erstellt_am')


@dataclass(frozen=True)
class Regiestand:
    """Abrechnungsstand der Positionen eines Regieberichts."""

    offen: int
    berechnet: int
    ausgenommen: int

    def __str__(self) -> str:
        if self.offen:
            return 'teilweise berechnet' if self.berechnet else 'offen'
        if self.berechnet:
            return 'berechnet'
        return 'wird nicht berechnet' if self.ausgenommen else ''


def stundensaetze() -> QuerySet[Katalogposition]:
    """Eigene Leistungen des Katalogs in Stunden mit Preis."""
    return Katalogposition.objects.auswaehlbar().filter(
        einheit=einheit_tabelle.STUNDE, einzelpreis__isnull=False,
        lieferant__isnull=True).order_by('bezeichnung')


def katalogartikel(positionen) -> dict[int, Katalogposition]:
    """Je Position der Artikel des Katalogs mit gleichem Lieferanten, gleicher
    Artikelnummer und Einheit, als Vorschlag für den Preis. Ohne Eintrag bei
    keinem oder mehreren Artikeln (Verpackungseinheiten)."""
    mit_artikel = [p for p in positionen
                   if p.lieferant_id and p.fremdschluessel]
    if not mit_artikel:
        return {}
    gefunden = defaultdict(list)
    for artikel in Katalogposition.objects.auswaehlbar().filter(
            einzelpreis__isnull=False,
            lieferant__in={p.lieferant_id for p in mit_artikel},
            fremdschluessel__in={p.fremdschluessel for p in mit_artikel}):
        gefunden[artikel.lieferant_id, artikel.fremdschluessel,
                 artikel.einheit].append(artikel)
    vorschlaege = {}
    for p in mit_artikel:
        treffer = gefunden[p.lieferant_id, p.fremdschluessel, p.einheit]
        if len(treffer) == 1:
            vorschlaege[p.pk] = treffer[0]
    return vorschlaege


@transaction.atomic
def regie_uebernehmen(*, beleg_id: int, position_ids,
                      stundensatz: Katalogposition | None = None,
                      preise: dict[int, Decimal] | None = None,
                      ) -> list[Belegposition]:
    """Hängt offene Regiepositionen des Projekts an den Rechnungsentwurf, je
    Regieposition eine Rechnungsposition.

    Stunden bekommen Preis und Steuersatz aus ``stundensatz``, alle übrigen
    Positionen den Preis aus ``preise`` (Schlüssel: Regieposition), ohne
    Eintrag 0,00. Der Langtext nennt Regiebericht und Tag statt des Langtexts
    der Regieposition, weil Namen und Aufteilung im Regiebericht stehen.

    Ein leerer Leistungszeitraum der Rechnung wird aus den Tagen der
    Positionen gesetzt. Ist eine Position nicht mehr offen, wird nichts
    übernommen.
    """
    preise = preise or {}
    beleg = Beleg.objects.select_for_update().get(pk=beleg_id)
    if not nimmt_regie_auf(beleg):
        raise FalscherStatus(
            f'{beleg} nimmt keine Regieleistungen auf; möglich ist das nur '
            f'im Entwurf einer gewöhnlichen Rechnung mit Projekt.')
    kennungen = set(position_ids)
    auswahl = list(offene_regiepositionen(beleg.projekt)
                   .filter(pk__in=kennungen)
                   .select_related('beleg')
                   .select_for_update(of=('self',)))
    if not auswahl or len(auswahl) != len(kennungen):
        raise FalscherStatus(
            'Die Auswahl ist veraltet. Seite neu laden und erneut auswählen.')
    if stundensatz is None and any(ist_stunde(p) for p in auswahl):
        raise StundensatzFehlt('Stundensatz auswählen.')

    _zeitraum_vorbelegen(beleg, auswahl)
    artikel = katalogartikel(auswahl)
    angelegt = []
    for regie in auswahl:
        if ist_stunde(regie):
            preis, satz = stundensatz.einzelpreis, stundensatz.steuersatz
        else:
            preis = preise.get(regie.pk) or Decimal('0.00')
            satz = (artikel[regie.pk].steuersatz if regie.pk in artikel
                    else steuersatz_tabelle.vorgabe())
        position = position_hinzufuegen(
            beleg=beleg, bezeichnung=regie.bezeichnung,
            langtext=_nachweis(regie), menge=regie.menge,
            einheit=regie.einheit, einzelpreis=preis, steuersatz=satz,
            leistung_von=regie.leistung_von,
            leistung_bis=regie.leistung_bis or regie.leistung_von,
            fremdschluessel=regie.fremdschluessel, lieferant=regie.lieferant)
        Belegposition.objects.filter(pk=regie.pk).update(
            regie_berechnet_in=position)
        angelegt.append(position)
    # Zuschläge eines Auftrags gelten nicht für Regie.
    auftragszuschlaege_ergaenzen(beleg, nur_vorhandene=True)
    return angelegt


@transaction.atomic
def regie_in_neue_rechnung(*, projekt, **auswahl) -> Beleg:
    """Legt einen Rechnungsentwurf des Projekts an und übernimmt die
    Regiepositionen; ``auswahl`` wie bei ``regie_uebernehmen``. Schlägt die
    Übernahme fehl, entsteht auch kein Entwurf."""
    beleg = beleg_anlegen(projekt=projekt, typ=BelegTyp.RECHNUNG,
                          betreff=f'Regieleistungen {projekt}')
    regie_uebernehmen(beleg_id=beleg.pk, **auswahl)
    return beleg


def ist_stunde(position: Belegposition) -> bool:
    return position.einheit == einheit_tabelle.STUNDE


def _nachweis(regie: Belegposition) -> str:
    """„Regiebericht RB-2026-0007, 01.09.2026 bis 02.09.2026“."""
    text = f'Regiebericht {regie.beleg.nummer}'
    if regie.leistung_von:
        text += f', {regie.leistung_von:%d.%m.%Y}'
        if regie.leistung_bis and regie.leistung_bis != regie.leistung_von:
            text += f' bis {regie.leistung_bis:%d.%m.%Y}'
    return text


def _zeitraum_vorbelegen(beleg: Beleg, auswahl: list[Belegposition]) -> None:
    if (beleg.leistungsdatum or beleg.leistungsdatum_bis
            or beleg.steuerliches_leistungsdatum):
        return
    tage = [t for p in auswahl for t in (p.leistung_von, p.leistung_bis) if t]
    if not tage:
        return
    beleg.leistungsdatum = min(tage)
    if max(tage) != min(tage):
        beleg.leistungsdatum_bis = max(tage)
    beleg.save()


@transaction.atomic
def berechnung_ausnehmen(*, beleg_id: int, position_ids) -> int:
    """Setzt ``nicht_berechnen`` an genau diesen Positionen des Regieberichts
    und entfernt es an den übrigen. Berechnete Positionen bleiben
    unverändert. Rückgabe: Zahl der geänderten Positionen."""
    ohne_rechnung = regiepositionen().filter(
        beleg=beleg_id, regie_berechnet_in__isnull=True).order_by()
    gewaehlt = ohne_rechnung.filter(pk__in=set(position_ids))
    neu = list(gewaehlt.filter(nicht_berechnen=False)
               .values_list('pk', flat=True))
    aufgehoben = list(ohne_rechnung.filter(nicht_berechnen=True)
                      .exclude(pk__in=set(position_ids))
                      .values_list('pk', flat=True))
    # Die Bedingung noch einmal, falls die Position inzwischen berechnet ist.
    offen = Belegposition.objects.filter(regie_berechnet_in__isnull=True)
    return (offen.filter(pk__in=neu).update(nicht_berechnen=True)
            + offen.filter(pk__in=aufgehoben).update(nicht_berechnen=False))
