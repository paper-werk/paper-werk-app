"""Abschläge in der Schluss- und Teilschlussrechnung absetzen.

**Umfang.** Abgesetzt werden alle gestellten Abschläge (festgeschrieben,
nicht storniert), ohne Schalter. Netto abgesetzt wird nur Vereinnahmtes
(§ 14 Abs. 5 Satz 2 UStG): Unter jeder Absetzung steht der nicht bezahlte
Teil des Abschlags (gekürzt oder offen) als positive Zeile
``ist_abschlagsrest``, die nicht abgesetzt wird. Gefordert wird dieser Rest
mit einem späteren Abschlag (Rest aus AB 1 in AB 2) oder mit dieser
Rechnung. Mit ihrem Festschreiben erlischt die Abschlagsforderung
(``abgerechnet_in``), und der Abschlag ist kein offener Posten mehr.
Beispiel: Abschlag 50.000, bezahlt 40.000; abgesetzt -50.000 und +10.000,
im PDF eine Zeile "gestellt 50.000, bezahlt 40.000 ... -40.000"
(``abzugsblock``). Für nicht voll bezahlte Abschläge zeigt die Versandseite
einen Hinweis (``offene_abgesetzte_abschlaege``).

**Abhängigkeit von Zahlungen.** Der Rest kann sich nach dem Absetzen ändern.
``abschlaege_absetzen`` aktualisiert ihn bei jedem Aufruf, das
Festschreiben lehnt eine veraltete Restzeile ab
(``veraltete_abschlagsreste``).

**Zuschläge.** Eine Leistung wird samt ihrem Anteil an den Zuschlägen des
Abschlags abgesetzt ("Dach 5.000 mit Nebenkosten 3 %": -5.150), damit die
Teilschlussrechnung den Zuschlag ihrer Teilleistung mit absetzt und kein
Zuschlag für sich übrig bleibt (``_absetzungen``).

**Zuordnung.** Eine Abschlagsposition, die auf eine Auftragsposition der
Teilleistung verweist, gehört in deren Teilschlussrechnung. Alle übrigen,
auch Pauschalabschläge ohne Positionsbezug, in die Schlussrechnung.

**Genau einmal.** Jede Abzugszeile verweist auf die abgesetzte
Abschlagsposition (``abgesetzte_position``). Abgesetzt ist, was eine nicht
stornierte Rechnung so referenziert; Entwürfe zählen mit, damit zwei
Entwürfe denselben Abschlag nicht doppelt anrechnen. Nach Storno der
Schlussrechnung ist der Abschlag wieder verfügbar.

**Berechnung** wie jede Position: Menge mal negativer Preis, Steuer je Satz.
Das PDF fasst sie je Abschlag unter den Leistungen zusammen (§ 14 Abs. 5
Satz 2 UStG), die E-Rechnung enthält sie als BT-113 (``facturx``).
"""

import re
from dataclasses import dataclass
from decimal import Decimal

from django.db import transaction
from django.db.models import Count, F, Q

from core import rechnen

from ..models import (
    Abnahme,
    Abnahmeart,
    Beleg,
    Belegposition,
    BelegStatus,
    BelegTyp,
    Leistungsart,
    Rechnungsart,
    Zeilenart,
)
from ..models.einheit import PAUSCHAL
from .anlegen import (
    freie_nummer,
    position_hinzufuegen,
    titel_ergaenzen,
    zuschlaege_ergaenzen,
)
from .fehler import (
    AbschlagNichtAbgesetzt,
    AbsetzungVeraltet,
    EntwurfVorhanden,
    FalscherStatus,
)
from .summen import _summen, belegsummen, positionssumme
from .zuschlaege import bezug_auf, gehoert_zu, zuschlaege_nachrechnen

#: Rechnungsarten, die Abschläge absetzen.
ABSETZENDE = (Rechnungsart.SCHLUSS, Rechnungsart.TEILSCHLUSS)


def anrechenbare_abschlagspositionen(rechnung: Beleg) -> list[Belegposition]:
    """Abschlagspositionen, die diese Rechnung absetzen muss: noch nicht
    abgesetzt und nach E9 ihr zugeordnet. Zuschläge nur, soweit eine
    ältere Teilschlussrechnung sie nicht mit abgesetzt hat
    (``_nachzuholende_zuschlaege``)."""
    if not rechnung.projekt_id:
        return []
    kandidaten = (
        Belegposition.objects
        .filter(beleg__typ=BelegTyp.RECHNUNG,
                beleg__rechnungsart=Rechnungsart.ABSCHLAG,
                beleg__status=BelegStatus.FESTGESCHRIEBEN,
                beleg__projekt=rechnung.projekt_id,
                ist_abzug=False)
        # Titel und Text haben keinen Betrag, ein Zuschlag wird mit seinen
        # Leistungen abgesetzt.
        .exclude(zeilenart__in=(*Zeilenart.ohne_betrag(), Zeilenart.ZUSCHLAG))
        .exclude(absetzungen__beleg__status__in=(BelegStatus.ENTWURF,
                                                 BelegStatus.FESTGESCHRIEBEN))
        .exclude(beleg__nummer__in=von_hand_abgesetzt(rechnung.projekt_id))
        .select_related('beleg')
        .order_by('beleg__belegdatum', 'beleg__pk', 'sortierung')
    )
    teil = (rechnung.abnahme_id is not None
            and rechnung.abnahme.art == Abnahmeart.TEIL)
    if teil:
        return list(kandidaten.filter(
            auftragsposition__in=rechnung.abnahme.positionen.all()))

    # Die Schlussrechnung setzt alle übrigen ab, ausgenommen Positionen
    # einer Teilleistung, deren Teilschlussrechnung noch aussteht und sie
    # selbst absetzt.
    ausstehend = (Abnahme.objects
                  .filter(art=Abnahmeart.TEIL, positionen__isnull=False)
                  .exclude(rechnungen__status=BelegStatus.FESTGESCHRIEBEN))
    return [*kandidaten.exclude(
                auftragsposition__in=ausstehend.values('positionen')),
            *_nachzuholende_zuschlaege(rechnung)]


def _anteile(zuschlag: Belegposition, positionen) -> dict[int, Decimal]:
    """Betrag des Zuschlags je Leistung (pk), auf die er rechnet, nach deren
    Netto. Je Leistung auf den Cent, der Rundungsrest in der letzten."""
    leistungen = [
        (p.pk, positionssumme(menge=p.menge, einzelpreis=p.einzelpreis))
        for p in positionen
        if p.zeilenart == Zeilenart.LEISTUNG and not p.ist_abzug
        and gehoert_zu(p.position, zuschlag.zuschlag_auf)]
    leistungen = [(pk, netto) for pk, netto in leistungen if netto]
    basis = sum((netto for _, netto in leistungen), Decimal('0.00'))
    rest = positionssumme(menge=zuschlag.menge,
                          einzelpreis=zuschlag.einzelpreis)
    if not basis or not rest:
        return {}
    betrag, anteile = rest, {}
    for pk, netto in leistungen[:-1]:
        anteile[pk] = rechnen.auf_cent(betrag * netto / basis)
        rest -= anteile[pk]
    anteile[leistungen[-1][0]] = rest
    return anteile


def _zuschlaege(positionen) -> list[Belegposition]:
    return [p for p in positionen if p.zeilenart == Zeilenart.ZUSCHLAG]


@dataclass(frozen=True)
class Absetzung:
    """Betrag, mit dem eine Abschlagsposition abgesetzt wird, je Steuersatz."""

    menge: Decimal
    einheit: str
    einzelpreis: Decimal
    steuersatz: str
    #: Bezeichnungen der enthaltenen Zuschläge.
    zuschlaege: tuple[str, ...] = ()


def _absetzungen(quelle: Belegposition) -> list[Absetzung]:
    """Eine Zeile mit der Leistung und ihrem Anteil an den Zuschlägen des
    Abschlags. Hat ein Zuschlag einen anderen Steuersatz als die Leistung,
    steht sein Anteil in einer eigenen Zeile zur selben Leistung."""
    positionen = list(quelle.beleg.positionen.all())
    if quelle.zeilenart == Zeilenart.ZUSCHLAG:
        return [Absetzung(
            Decimal('1'), quelle.einheit or PAUSCHAL,
            -_nachzuholen(quelle, positionen), quelle.steuersatz)]

    je_satz: dict[str, Decimal] = {}
    namen: dict[str, list[str]] = {}
    for zuschlag in _zuschlaege(positionen):
        anteil = _anteile(zuschlag, positionen).get(quelle.pk)
        if anteil:
            satz = zuschlag.steuersatz
            je_satz[satz] = je_satz.get(satz, Decimal('0.00')) + anteil
            namen.setdefault(satz, []).append(zuschlag.bezeichnung)
    eigener = je_satz.pop(quelle.steuersatz, None)
    if eigener is None:
        zeilen = [Absetzung(quelle.menge, quelle.einheit, -quelle.einzelpreis,
                            quelle.steuersatz)]
    else:
        netto = positionssumme(menge=quelle.menge,
                               einzelpreis=quelle.einzelpreis)
        zeilen = [Absetzung(Decimal('1'), PAUSCHAL, -(netto + eigener),
                            quelle.steuersatz,
                            tuple(namen[quelle.steuersatz]))]
    return zeilen + [
        Absetzung(Decimal('1'), PAUSCHAL, -betrag, satz, tuple(namen[satz]))
        for satz, betrag in je_satz.items() if betrag]


def _nachzuholen(zuschlag: Belegposition, positionen) -> Decimal:
    """Anteil des Zuschlags an Leistungen, die ohne ihn abgesetzt sind.

    Rechnungen aus Versionen, die Zuschläge für sich absetzten: Die
    Teilschlussrechnung ließ sie aus, die Schlussrechnung muss sie weiter
    absetzen. Erkannt daran, dass die Absetzung der Leistung genau ihr Netto
    ist, obwohl Zuschläge auf sie rechnen.
    """
    anteile = _anteile(zuschlag, positionen)
    if not anteile:
        return Decimal('0.00')
    abgesetzt: dict[int, Decimal] = {}
    for zeile in Belegposition.objects.filter(
            abgesetzte_position__in=anteile, ist_abschlagsrest=False,
            beleg__typ=BelegTyp.RECHNUNG,
            beleg__status__in=(BelegStatus.ENTWURF,
                               BelegStatus.FESTGESCHRIEBEN)):
        pk = zeile.abgesetzte_position_id
        abgesetzt[pk] = abgesetzt.get(pk, Decimal('0.00')) - positionssumme(
            menge=zeile.menge, einzelpreis=zeile.einzelpreis)
    netto = {p.pk: positionssumme(menge=p.menge, einzelpreis=p.einzelpreis)
             for p in positionen if p.pk in abgesetzt}
    gesamt = {pk: sum((_anteile(z, positionen).get(pk, Decimal('0.00'))
                       for z in _zuschlaege(positionen)), Decimal('0.00'))
              for pk in abgesetzt}
    return sum((anteile[pk] for pk, betrag in abgesetzt.items()
                if gesamt[pk] and betrag == netto[pk]), Decimal('0.00'))


def _nachzuholende_zuschlaege(rechnung: Beleg) -> list[Belegposition]:
    """Zuschläge von Abschlägen des Projekts, die eine Teilschlussrechnung
    ausgelassen hat (``_nachzuholen``) und keine Rechnung für sich absetzt."""
    zuschlaege = (
        Belegposition.objects
        .filter(beleg__typ=BelegTyp.RECHNUNG,
                beleg__rechnungsart=Rechnungsart.ABSCHLAG,
                beleg__status=BelegStatus.FESTGESCHRIEBEN,
                beleg__projekt=rechnung.projekt_id,
                beleg__positionen__absetzungen__isnull=False,
                zeilenart=Zeilenart.ZUSCHLAG)
        .exclude(absetzungen__beleg__status__in=(BelegStatus.ENTWURF,
                                                 BelegStatus.FESTGESCHRIEBEN))
        .exclude(beleg__nummer__in=von_hand_abgesetzt(rechnung.projekt_id))
        .select_related('beleg').distinct()
        .order_by('beleg__belegdatum', 'beleg__pk', 'sortierung'))
    return [z for z in zuschlaege
            if _nachzuholen(z, list(z.beleg.positionen.all()))]


def von_hand_abgesetzt(projekt_id) -> set[str]:
    """Abschläge, die eine Abzugszeile ohne Verweis bereits absetzt
    (manuell eingetragen oder Altdaten vor ``abgesetzte_position``).
    Erkannt an der Abschlagsnummer im Text der Zeile.

    Nur zur Vermeidung doppelter Absetzung, ohne Zuordnung. Regression:
    Eine neue Teilschluss- oder Schlussrechnung setzte einen Abschlag ein
    zweites Mal ab, den eine ältere Schlussrechnung bereits abgesetzt
    hatte.

    Die Maske kennt ``ist_abzug`` nicht; eine negative Position mit der
    Nummer gilt deshalb auch als Absetzung, wenn sie den gestellten oder den
    bezahlten Betrag erreicht. Darunter ist es eine Minderung. Nicht in einem
    Abschlag: „abzüglich 1. Abschlag“ macht dort aus dem Leistungsstand den
    Zuwachs, der erste bleibt abzusetzen.
    """
    return _mit_abzugszeile(projekt_id) | _mit_negativer_position(projekt_id)


def _nennt(text: str, nummer: str) -> bool:
    return bool(re.search(rf'(?<![\w-]){re.escape(nummer)}(?![\w-])', text))


def _mit_negativer_position(projekt_id) -> set[str]:
    zeilen = list(Belegposition.objects.filter(
        beleg__projekt=projekt_id, beleg__typ=BelegTyp.RECHNUNG,
        beleg__status__in=(BelegStatus.ENTWURF, BelegStatus.FESTGESCHRIEBEN),
        beleg__rechnungsart__in=Rechnungsart.endgueltige(),
        zeilenart=Zeilenart.LEISTUNG, ist_abzug=False, einzelpreis__lt=0,
        auftragsposition=None))
    if not zeilen:
        return set()
    abschlaege = Beleg.objects.filter(
        projekt=projekt_id, typ=BelegTyp.RECHNUNG,
        rechnungsart=Rechnungsart.ABSCHLAG,
        status=BelegStatus.FESTGESCHRIEBEN)
    ergebnis = set()
    for abschlag in abschlaege:
        abgezogen = -sum((positionssumme(menge=z.menge,
                                         einzelpreis=z.einzelpreis)
                          for z in zeilen
                          if _nennt(z.bezeichnung, abschlag.nummer)),
                         Decimal('0'))
        summen = belegsummen(abschlag)
        bezahlt = (summen.netto * vereinnahmt(abschlag) / summen.brutto
                   if summen.brutto else Decimal('0'))
        # Ein Euro für gerundete Beträge.
        if abgezogen > 0 and abgezogen >= (bezahlt or summen.netto) - 1:
            ergebnis.add(abschlag.nummer)
    return ergebnis


def _mit_abzugszeile(projekt_id) -> set[str]:
    texte = list(
        Belegposition.objects
        .filter(beleg__projekt=projekt_id, ist_abzug=True,
                abgesetzte_position__isnull=True,
                # Ohne Storno, weil es die Absetzung nur spiegelt.
                beleg__typ=BelegTyp.RECHNUNG,
                beleg__status__in=(BelegStatus.ENTWURF,
                                   BelegStatus.FESTGESCHRIEBEN))
        .values_list('bezeichnung', flat=True))
    if not texte:
        return set()
    nummern = (Beleg.objects
               .filter(projekt=projekt_id, typ=BelegTyp.RECHNUNG,
                       rechnungsart=Rechnungsart.ABSCHLAG)
               .exclude(nummer__isnull=True)
               .values_list('nummer', flat=True))
    return {n for n in nummern
            if any(_nennt(text, n) for text in texte)}


@transaction.atomic
def abschlaege_absetzen(*, beleg_id: int) -> list[Belegposition]:
    """Fügt fehlende Abzugszeilen ein; idempotent."""
    rechnung = Beleg.objects.select_for_update().get(pk=beleg_id)
    if rechnung.status != BelegStatus.ENTWURF:
        raise FalscherStatus(f'{rechnung} ist festgeschrieben.')
    if rechnung.rechnungsart not in ABSETZENDE:
        raise FalscherStatus(
            f'Abschläge setzt die Schluss- bzw. Teilschlussrechnung ab, '
            f'nicht {rechnung}.')

    quellen = anrechenbare_abschlagspositionen(rechnung)
    zusaetzlich = neben_frueherer_fassung(rechnung, quellen)
    _zusaetzliche_leistung(rechnung, zusaetzlich)
    if rechnung.rechnungsart == Rechnungsart.SCHLUSS:
        _leistung_aus_abschlaegen(
            rechnung, [q for q in quellen if q not in zusaetzlich])
    _zuschlaege_aus_abschlaegen(rechnung, quellen)

    # Nummern hinter denen der Aufträge, damit diese für die Leistung frei
    # bleiben.
    auftragsnummern = list(
        Belegposition.objects
        .filter(beleg__typ=BelegTyp.AUFTRAG, beleg__projekt=rechnung.projekt_id,
                beleg__status=BelegStatus.FESTGESCHRIEBEN)
        .values_list('position', flat=True))
    # Vorab, weil ``_nachzuholen`` die vorhandenen Absetzungen liest.
    absetzungen = {q.pk: _absetzungen(q) for q in quellen}
    angelegt = []
    for quelle in quellen:
        abschlag = quelle.beleg
        bezeichnung = (f'{abschlag.rechnungsbezeichnung} {abschlag.nummer} '
                       f'vom {abschlag.belegdatum:%d.%m.%Y}')
        if abschlag.positionen.filter(ist_abzug=False).count() > 1:
            bezeichnung += f': {quelle.bezeichnung}'
        for absetzung in absetzungen[quelle.pk]:
            zusatz = (f' mit {", ".join(absetzung.zuschlaege)}'
                      if absetzung.zuschlaege else '')
            angelegt.append(position_hinzufuegen(
                beleg=rechnung, bezeichnung=bezeichnung + zusatz,
                position=freie_nummer(rechnung, auftragsnummern),
                menge=absetzung.menge, einheit=absetzung.einheit,
                einzelpreis=absetzung.einzelpreis,
                steuersatz=absetzung.steuersatz,
                ist_abzug=True, abgesetzte_position=quelle,
            ))
    _reste_abgleichen(rechnung)
    titel_ergaenzen(rechnung)
    zuschlaege_ergaenzen(rechnung)
    zuschlaege_nachrechnen(rechnung)
    return angelegt


def gestellt_am(rechnung: Beleg):
    """Zeitpunkt der ersten Fassung. „Stornieren und neu schreiben“ macht aus
    einer früheren Rechnung keine spätere."""
    while (rechnung.vorgaenger_id
           and rechnung.vorgaenger.typ == BelegTyp.RECHNUNG):
        rechnung = rechnung.vorgaenger
    return rechnung.festgeschrieben_am


def neben_frueherer_fassung(rechnung: Beleg, quellen) -> list[Belegposition]:
    """Abschlagspositionen, die gestellt wurden, während eine inzwischen
    stornierte Fassung dieser (Teil-)Schlussrechnung galt. Deren Leistung war
    berechnet, der Abschlag fordert also weitere. Ein Abschlag nach dem Storno
    gehört dagegen zur Leistung der Neufassung."""
    if not rechnung.abnahme_id:
        return []
    zeiten = list(Beleg.objects.filter(
        abnahme=rechnung.abnahme_id, typ=BelegTyp.RECHNUNG,
        rechnungsart=rechnung.rechnungsart, status=BelegStatus.STORNIERT,
        nachfolger__typ=BelegTyp.STORNO)
        .exclude(pk=rechnung.pk)
        .values_list('festgeschrieben_am', 'nachfolger__festgeschrieben_am'))
    return [q for q in quellen if q.auftragsposition_id and any(
        von and bis and von < gestellt_am(q.beleg) < bis
        for von, bis in zeiten)]


def _zusaetzliche_leistung(rechnung: Beleg, quellen) -> list[Belegposition]:
    """Je Auftragsposition, Einheit und Preis eine Position mit der Menge aus
    den Abschlägen, neben der schon berechneten Leistung. In der Einheit des
    Auftrags höchstens zu dessen Preis, wie im ``auftragsvergleich``."""
    gruppen: dict[tuple, list[Belegposition]] = {}
    for q in quellen:
        vertrag = q.auftragsposition
        preis = (min(q.einzelpreis, vertrag.einzelpreis)
                 if q.einheit == vertrag.einheit else q.einzelpreis)
        gruppen.setdefault((vertrag, q.einheit, preis, q.steuersatz),
                           []).append(q)
    return [position_hinzufuegen(
        beleg=rechnung, bezeichnung=gruppe[0].bezeichnung,
        langtext=gruppe[0].langtext,
        menge=sum((q.menge for q in gruppe), Decimal('0')),
        einheit=einheit, einzelpreis=preis, steuersatz=satz,
        auftragsposition=vertrag,
        leistung_von=min((q.leistung_von for q in gruppe if q.leistung_von),
                         default=None),
        leistung_bis=max((q.leistung_bis for q in gruppe if q.leistung_bis),
                         default=None),
    ) for (vertrag, einheit, preis, satz), gruppe in gruppen.items()]


def hat_leistungsbezug(quelle: Belegposition) -> bool:
    """Ob eine Abschlagsposition eine Leistung abrechnet: mit Bezug auf eine
    Auftragsposition, in einer Einheit mit der Erfassungsart Menge oder Zeit
    oder mit erfassten Zeiten und Fremdleistungen. Ein pauschaler Betrag
    ohne diesen Bezug ("Leistungsstand 1, psch") fordert nur Geld an; die
    Leistung wird in der Schlussrechnung eingetragen."""
    if quelle.auftragsposition_id:
        return True
    if quelle.einheit and quelle.erfassungsart != Leistungsart.PAUSCHALE:
        return True
    # Über die Reverse Relations der Erfassung, ohne Import, weil faktura
    # nicht von erfassung abhängt.
    return (Belegposition.objects.filter(pk=quelle.pk)
            .filter(Q(erfassung__isnull=False)
                    | Q(fremdleistungen__isnull=False))
            .exists())


def gesamtmenge(vertrag: Belegposition, gruppe) -> Decimal:
    """Leistung einer Auftragsposition aus ihren Abschlagspositionen (R-179).

    In der Einheit des Auftrags die Summe der Mengen, bei abweichendem Preis
    höchstens die offene Menge, damit zweimal 5.000 von einer Pauschale zu
    18.000 eine Pauschale ergeben. Mit einer anderen Einheit darunter (500
    pauschal auf 40 m²) die ganze offene Menge.

    Eine andere Einheit zum selben Einzelpreis (0,3 pauschal auf 1 Stück) ist
    nur anders bezeichnet und zählt mit ihrer Menge.

    Bei einer Option zum Auftragspreis jeder Abruf, auch über ihre Menge
    hinaus. Mit anderem Preis oder anderer Einheit wie oben, weil es dann ein
    Teilbetrag ist; ohne beauftragte Menge ist sie nicht bestimmbar, und
    ``auftragsvergleich`` nennt den Betrag als fehlend.

    Regression: Ein abweichender Preis galt als Teilbetrag. Nach einer
    Preisänderung im Auftrag berechnete die Schlussrechnung alle beauftragten
    statt der erbrachten Stunden.
    """
    if not gruppe:
        return Decimal('0')
    menge = sum((p.menge for p in gruppe), Decimal('0'))
    if any(p.einheit != vertrag.einheit
           and p.einzelpreis != vertrag.einzelpreis for p in gruppe):
        return vertrag.offene_menge
    if all(p.einzelpreis == vertrag.einzelpreis for p in gruppe):
        return menge
    if vertrag.optional and not vertrag.menge:
        return menge
    return min(menge, vertrag.offene_menge)


def _leistung_aus_abschlaegen(rechnung: Beleg, quellen) -> list[Belegposition]:
    """Positionen der vollen Leistung für die Schlussrechnung (§ 14 Abs. 5
    Satz 2 UStG), auch der bereits mit Abschlägen berechneten. Deren Zeiten
    sind am Abschlag abgerechnet und werden nicht erneut übernommen; ohne
    diesen Schritt bestünde die Schlussrechnung nur aus Abzügen.

    Je Leistung **eine** Position mit der Gesamtmenge (R-179):

    * **Auf eine Auftragsposition, in deren Einheit** (6 Analysen, dann
      4; "Leistungsphasen 1-4, 1 psch, 5.000 von 18.000"): die Summe der
      Mengen aus allen Abschlägen zum Preis des Auftrags. Bei abweichendem
      Preis höchstens die offene Menge (``gesamtmenge``).
    * **Auf eine Auftragsposition, in anderer Einheit** (Teilbetrag,
      "500 pauschal" auf 40 m²): die Auftragsposition mit offener Menge und
      Preis, weil der Teilbetrag keine Menge nennt.
    * **Ohne Auftragsposition**, in einer Einheit mit Menge oder Zeit oder
      mit Erfassung: die Summe der Mengen, zusammengefasst über
      Bezeichnung, Einheit, Preis und Satz.
    * **Pauschal ohne Auftragsposition** ("Leistungsstand 1, psch"): keine
      Position, weil nur Geld angefordert wurde; die Leistung wird manuell
      eingetragen.
    * **Auf eine schon ganz berechnete Auftragsposition, zu anderem Preis**:
      mit der Menge aus dem Abschlag, weil keine mehr offen ist
      (``_zusaetzliche_leistung``).

    Zuschläge: ``_zuschlaege_aus_abschlaegen``.

    Die Positionsnummer kommt von der Auftragsposition, damit die Ordnung
    eines Leistungsverzeichnisses erhalten bleibt. Abgesetzt wird darunter
    je Abschlagsposition.
    """
    # Ein nachzuholender Zuschlag wird nur abgesetzt; seine Leistung steht in
    # einer früheren Teilschlussrechnung.
    quellen = [q for q in quellen if q.zeilenart != Zeilenart.ZUSCHLAG]
    je_auftrag: dict[int, list[Belegposition]] = {}
    frei: dict[tuple, list[Belegposition]] = {}
    for quelle in quellen:
        if quelle.auftragsposition_id:
            je_auftrag.setdefault(quelle.auftragsposition_id, []).append(quelle)
        elif hat_leistungsbezug(quelle):
            frei.setdefault((quelle.bezeichnung, quelle.einheit,
                             quelle.einzelpreis, quelle.steuersatz),
                            []).append(quelle)

    # Bei erneutem Absetzen kommt nur dazu, was die neuen Abschläge an der
    # Gesamtmenge ändern.
    schon_abgesetzt: dict[int, list[Belegposition]] = {}
    for abzug in (rechnung.positionen
                  .filter(ist_abzug=True, ist_abschlagsrest=False,
                          abgesetzte_position__auftragsposition__in=je_auftrag)
                  .select_related('abgesetzte_position')):
        quelle = abzug.abgesetzte_position
        schon_abgesetzt.setdefault(
            quelle.auftragsposition_id, []).append(quelle)
    zeilen, zusaetzlich = [], []
    for gruppe in je_auftrag.values():
        vertrag = gruppe[0].auftragsposition
        alt = schon_abgesetzt.get(vertrag.pk, [])
        menge = (gesamtmenge(vertrag, [*alt, *gruppe])
                 - gesamtmenge(vertrag, alt))
        if menge > 0:
            zeilen.append((vertrag, gruppe, menge))
        elif vertrag.menge and not vertrag.offene_menge:
            zusaetzlich += gruppe
    for gruppe in frei.values():
        zeilen.append((gruppe[0], gruppe,
                       sum((p.menge for p in gruppe), Decimal('0'))))

    angelegt = []
    for vorlage, gruppe, menge in zeilen:
        vertrag = vorlage if vorlage.beleg.typ == BelegTyp.AUFTRAG else None
        belegt = set(rechnung.positionen.values_list('position', flat=True))
        wunsch = vertrag.position if vertrag else None
        von = [p.leistung_von for p in gruppe if p.leistung_von]
        bis = [p.leistung_bis for p in gruppe if p.leistung_bis]
        angelegt.append(position_hinzufuegen(
            beleg=rechnung, bezeichnung=vorlage.bezeichnung,
            langtext=vorlage.langtext, menge=menge,
            einheit=vorlage.einheit, einzelpreis=vorlage.einzelpreis,
            steuersatz=vorlage.steuersatz,
            auftragsposition=vertrag,
            position=None if wunsch in belegt else wunsch,
            leistung_von=min(von, default=None),
            leistung_bis=max(bis, default=None),
        ))
    return [*angelegt, *_zusaetzliche_leistung(rechnung, zusaetzlich)]


def _name(position: Belegposition) -> str:
    return position.bezeichnung.strip().casefold()


def _hochrechnung(rechnung: Beleg, quellen) -> dict[int, Decimal]:
    """Je Quelle (pk) Leistung zum Auftragspreis durch den Betrag der
    Abschläge, wenn diese Teilbeträge nennen („1 psch, 4.000 von 10.000“):
    Die (Teil-)Schlussrechnung enthält dann die ganze Leistung."""
    zusaetzlich = neben_frueherer_fassung(rechnung, quellen)
    gruppen: dict[Belegposition, list[Belegposition]] = {}
    for q in quellen:
        if q.auftragsposition_id and q not in zusaetzlich:
            gruppen.setdefault(q.auftragsposition, []).append(q)
    faktoren = {}
    for vertrag, gruppe in gruppen.items():
        if all(q.einzelpreis == vertrag.einzelpreis for q in gruppe):
            continue
        gefordert = sum((positionssumme(menge=q.menge,
                                        einzelpreis=q.einzelpreis)
                         for q in gruppe), Decimal('0.00'))
        leistung = gesamtmenge(vertrag, gruppe) * vertrag.einzelpreis
        if gefordert and leistung:
            faktoren |= {q.pk: leistung / gefordert for q in gruppe}
    return faktoren


@dataclass
class Zuschlagsanteil:
    """Zuschlag aus Abschlägen je Name und Steuersatz, soweit der Auftrag ihn
    für die Leistung nicht fest vorsieht."""

    zuschlaege: list[Belegposition]
    #: Je Leistung (pk) deren Betrag und der des Zuschlags darauf, netto und
    #: hochgerechnet (``_hochrechnung``).
    basis: dict[int, Decimal]
    betraege: dict[int, Decimal]
    #: In den Abschlägen berechnet, ohne Hochrechnung.
    gestellt: Decimal = Decimal('0.00')

    @property
    def betrag(self) -> Decimal:
        return rechnen.auf_cent(sum(self.betraege.values(), Decimal('0')))


def zuschlagsanteile(rechnung: Beleg, quellen
                     ) -> dict[tuple[str, str], Zuschlagsanteil]:
    """Anteile der Zuschläge an den Leistungen in ``quellen``."""
    fest: dict[int, list[Belegposition]] = {}
    anteile: dict[tuple[str, str], Zuschlagsanteil] = {}
    faktoren = _hochrechnung(rechnung, quellen)
    # Trägt nur ein Teil der Abschläge einer Leistung den Zuschlag, ist offen,
    # für wie viel er gilt; dann ohne Hochrechnung.
    ohne: dict[tuple, set] = {}
    for quelle in quellen:
        positionen = list(quelle.beleg.positionen.all())
        vertrag = quelle.auftragsposition
        if vertrag and vertrag.beleg_id not in fest:
            fest[vertrag.beleg_id] = list(Belegposition.objects.filter(
                beleg=vertrag.beleg_id, zeilenart=Zeilenart.ZUSCHLAG,
                optional=False))
        vereinbart = {_name(z) for z in fest[vertrag.beleg_id]
                      if gehoert_zu(vertrag.position, z.zuschlag_auf)
                      } if vertrag else set()
        for zuschlag in _zuschlaege(positionen):
            betrag = _anteile(zuschlag, positionen).get(quelle.pk)
            if not betrag or _name(zuschlag) in vereinbart:
                continue
            anteil = anteile.setdefault(
                (_name(zuschlag), zuschlag.steuersatz),
                Zuschlagsanteil([], {}, {}))
            if zuschlag not in anteil.zuschlaege:
                anteil.zuschlaege.append(zuschlag)
            anteil.gestellt += betrag
            anteil.basis[quelle.pk] = positionssumme(
                menge=quelle.menge, einzelpreis=quelle.einzelpreis)
            anteil.betraege[quelle.pk] = anteil.betraege.get(
                quelle.pk, Decimal('0.00')) + betrag
    for schluessel, anteil in anteile.items():
        ohne[schluessel] = {q.auftragsposition_id for q in quellen
                            if q.pk not in anteil.betraege}
        for q in quellen:
            if q.pk in anteil.betraege and (
                    q.auftragsposition_id not in ohne[schluessel]):
                faktor = faktoren.get(q.pk, 1)
                anteil.basis[q.pk] *= faktor
                anteil.betraege[q.pk] *= faktor
    return anteile


def berechnete_zuschlaege(auftrag: Beleg
                          ) -> dict[int, dict[int, Decimal]]:
    """Je Rechnung (pk) der Betrag je Zuschlag (pk) des Auftrags, netto, nur
    für die Anzeige.

    Eine Zuschlagszeile der Rechnung hat keinen Verweis auf den Auftrag.
    Zugeordnet wird über die Bezeichnung und die Leistungen, auf die sie
    rechnet, anteilig, weil eine Rechnung mehrere Aufträge enthalten kann.
    Ein Zuschlag, den der Auftrag nicht hat, etwa die Umlage, fehlt.
    """
    vereinbart = [z for z in auftrag.positionen.order_by('sortierung', 'pk')
                  if z.zeilenart == Zeilenart.ZUSCHLAG]
    if not vereinbart:
        return {}
    ergebnis: dict[int, dict[int, Decimal]] = {}
    for rechnung in Beleg.objects.filter(
            typ=BelegTyp.RECHNUNG,
            positionen__auftragsposition__beleg=auftrag).distinct(
            ).prefetch_related('positionen__auftragsposition'):
        positionen = list(rechnung.positionen.all())
        eigene = {p.pk: p.auftragsposition for p in positionen
                  if p.auftragsposition_id and not p.ist_abzug
                  and p.auftragsposition.beleg_id == auftrag.pk}
        je = ergebnis.setdefault(rechnung.pk, {})
        for zeile in _zuschlaege(positionen):
            gleiche = [z for z in vereinbart if _name(z) == _name(zeile)]
            if not gleiche:
                continue
            for pk, betrag in _anteile(zeile, positionen).items():
                if pk in eigene:
                    # Gleichnamige Zuschläge je Titel unterscheidet der Bezug.
                    ziel = next(
                        (z for z in gleiche if gehoert_zu(
                            eigene[pk].position, z.zuschlag_auf)), gleiche[0])
                    je[ziel.pk] = je.get(ziel.pk, Decimal('0.00')) + betrag
    return ergebnis


def pauschale_abschlaege(auftrag: Beleg) -> list[Beleg]:
    """Abschläge ohne Auftragsposition, die zu diesem Hauptauftrag gehören:
    Eine Schluss- oder Teilschlussrechnung des Auftrags setzt sie ab, oder er
    ist der einzige Hauptauftrag des Projekts. Sonst steht nicht fest, zu
    welchem Auftrag sie gehören."""
    if not auftrag.projekt_id or auftrag.nachtrag_zu_id:
        return []
    ohne_bezug = Beleg.objects.filter(
        projekt=auftrag.projekt_id, typ=BelegTyp.RECHNUNG,
        rechnungsart=Rechnungsart.ABSCHLAG).exclude(
        positionen__in=Belegposition.objects.filter(
            auftragsposition__isnull=False))
    if Beleg.objects.filter(
            projekt=auftrag.projekt_id, typ=BelegTyp.AUFTRAG,
            nachtrag_zu=None).exclude(pk=auftrag.pk).exists():
        ohne_bezug = ohne_bezug.filter(
            positionen__absetzungen__in=Belegposition.objects.filter(
                beleg__abnahme__auftrag=auftrag).exclude(
                beleg__status=BelegStatus.STORNIERT))
    return list(ohne_bezug.distinct().order_by('belegdatum', 'pk'))


def _zuschlaege_aus_abschlaegen(rechnung: Beleg, quellen) -> None:
    """Zuschläge der (Teil-)Schlussrechnung zu den abgesetzten Leistungen.

    * **Fest im Auftrag** („Nebenkosten 3 %“): aus dem Auftrag, neu berechnet
      auf die Leistung dieser Rechnung (``zuschlaege_ergaenzen``).
    * **Nur im Abschlag, auf alle Leistungen** („Nebenkosten 3 %“): mit
      seinem Satz auf dieselben Leistungen, weil er auch auf die übrige gilt.
    * **Sonst**, also optional im Auftrag („Samstag 50 %“), auf einzelne
      Positionen, nur in einem Teil der Abschläge einer Leistung oder mit
      verschiedenen Sätzen: mit dem Betrag aus den Abschlägen
      (``_fester_zuschlag``). Der Satz gälte sonst für Stunden ohne Zuschlag.
      Gilt er hier nur für einen Teil der Leistung, nennt es ein Hinweis
      (``vollstaendigkeit.zuschlaege_auf_einen_teil``).

    Hat die Rechnung schon einen gleichnamigen mit Satz, etwa die Umlage des
    Projekts, bleibt es bei diesem.
    """
    # Ein nachzuholender Zuschlag wird nur abgesetzt; seine Leistung steht in
    # einer früheren Teilschlussrechnung.
    quellen = [q for q in quellen if q.zeilenart != Zeilenart.ZUSCHLAG]
    # Zuerst, weil „Zuschlag auf“ im Abschlag eine andere Position bezeichnen
    # kann als hier.
    zuschlaege_ergaenzen(rechnung)
    if not quellen:
        return
    im_auftrag = Belegposition.objects.filter(
        zeilenart=Zeilenart.ZUSCHLAG,
        beleg__in={p.auftragsposition.beleg_id for p in (
            *quellen, *rechnung.positionen.filter(ist_abzug=False)
            .select_related('auftragsposition'))
            if p.auftragsposition_id})
    vereinbart = {_name(z) for z in im_auftrag if not z.optional}
    optional = {_name(z) for z in im_auftrag if z.optional}
    mit_satz = {_name(z) for z in rechnung.positionen.filter(
        zeilenart=Zeilenart.ZUSCHLAG).exclude(zuschlag_prozent=0)}
    # Auch die schon abgesetzten, weil die Zeile den Betrag aller nennt.
    leistungen = [q for q in dict.fromkeys(
        [*abgesetzte_leistungen(rechnung), *quellen]) if hat_leistungsbezug(q)]
    neue = {q.pk for q in quellen}
    feste = set()
    for (name, satz), anteil in zuschlagsanteile(rechnung, leistungen).items():
        if name in vereinbart or name not in mit_satz and (
                name in optional or any(z.zuschlag_auf
                                        for z in anteil.zuschlaege)
                or _nur_teilweise(name, anteil, leistungen)):
            feste.add(name)
            _fester_zuschlag(rechnung, satz, anteil,
                             anlegen=bool(neue & set(anteil.betraege)))
    for z in (Belegposition.objects
              .filter(beleg__in={q.beleg_id for q in quellen},
                      zeilenart=Zeilenart.ZUSCHLAG)
              .order_by('beleg__belegdatum', 'beleg__pk', 'sortierung')):
        # Ein Zuschlag, dessen Leistungen eine Teilschlussrechnung schon
        # absetzt, steht mit ihnen dort.
        if _name(z) in vereinbart | feste or not neue & set(
                _anteile(z, list(z.beleg.positionen.all()))):
            continue
        auf = _bezug_hier(z, rechnung)
        if auf is not None:
            _zuschlag_uebernehmen(rechnung, z, auf=auf)


def abgesetzte_leistungen(rechnung: Beleg) -> list[Belegposition]:
    """Abschlagspositionen, die ``rechnung`` absetzt, ohne Zuschläge."""
    return list(dict.fromkeys(
        z.abgesetzte_position for z in rechnung.positionen.filter(
            abgesetzte_position__zeilenart=Zeilenart.LEISTUNG,
            ist_abschlagsrest=False)
        .select_related('abgesetzte_position__beleg',
                        'abgesetzte_position__auftragsposition__beleg')
        .order_by('sortierung')))


def _nur_teilweise(name: str, anteil: Zuschlagsanteil, leistungen) -> bool:
    """Ob die Abschläge einen Zuschlag mit verschiedenen Sätzen haben oder
    dieselbe Leistung einmal mit und einmal ohne ihn berechnen."""
    if len({z.zuschlag_prozent for z in Belegposition.objects.filter(
            beleg__in={q.beleg_id for q in leistungen},
            zeilenart=Zeilenart.ZUSCHLAG) if _name(z) == name}) > 1:
        return True
    je_leistung: dict = {}
    for q in leistungen:
        je_leistung.setdefault(
            q.auftragsposition_id or _name(q), set()).add(
                q.pk in anteil.betraege)
    return any(len(faelle) > 1 for faelle in je_leistung.values())


def _zuschlag_uebernehmen(rechnung: Beleg, vorlage: Belegposition,
                          **felder) -> Belegposition:
    """Mit der Nummer aus dem Abschlag, die meist die des Auftrags ist; eine
    fortlaufende träfe eine Nummer des Leistungsverzeichnisses."""
    auf = felder.pop('auf')
    belegt = set(rechnung.positionen.values_list('position', flat=True))
    return position_hinzufuegen(
        beleg=rechnung, bezeichnung=vorlage.bezeichnung,
        position=None if vorlage.position in belegt else vorlage.position,
        menge=Decimal('1'), einheit=vorlage.einheit,
        steuersatz=vorlage.steuersatz, zeilenart=Zeilenart.ZUSCHLAG,
        zuschlag_auf=auf, **({
            'langtext': vorlage.langtext, 'einzelpreis': Decimal('0.00'),
            'zuschlag_prozent': vorlage.zuschlag_prozent} | felder))


def _fester_zuschlag(rechnung: Beleg, satz: str, anteil: Zuschlagsanteil,
                     *, anlegen: bool) -> None:
    """Zuschlag mit dem Satz 0 und festem Betrag
    (``zuschlaege_nachrechnen``). Beim erneuten Absetzen erhält die vorhandene
    Zeile den Betrag aller Abschläge; eine gelöschte kommt nur mit einem neuen
    Abschlag (``anlegen``) wieder."""
    from ..formate import prozent

    vorlage = anteil.zuschlaege[0]
    text = ', '.join(dict.fromkeys(
        f'{prozent(z.zuschlag_prozent)} in {z.beleg.nummer}'
        for z in anteil.zuschlaege))
    vorhanden = next(
        (z for z in rechnung.positionen.filter(
            zeilenart=Zeilenart.ZUSCHLAG, zuschlag_prozent=0,
            steuersatz=satz) if _name(z) == _name(vorlage)), None)
    if vorhanden is not None:
        vorhanden.einzelpreis = anteil.betrag
        vorhanden.langtext = text
        vorhanden.save(update_fields=['einzelpreis', 'langtext'])
    elif anlegen:
        bezuege = [_bezug_hier(z, rechnung) or '' for z in anteil.zuschlaege]
        _zuschlag_uebernehmen(
            rechnung, vorlage,
            auf=(', '.join(dict.fromkeys(bezuege)) if all(bezuege) else ''),
            zuschlag_prozent=Decimal('0'), einzelpreis=anteil.betrag,
            langtext=text)


def _bezug_hier(zuschlag: Belegposition, rechnung: Beleg) -> str | None:
    """„Zuschlag auf“ einer Zeile aus einem Abschlag mit den Nummern, die
    dieselben Leistungen in ``rechnung`` haben, ohne die, auf die dort schon
    eine gleichnamige Zeile rechnet: Die Umlage steht im Abschlag je
    Steuersatz, hier bei nur einem Satz auf alles. None, wenn keine bleibt
    oder alle schon abgerechnet sind. Fehlt eine Leistung ohne
    Auftragsposition, bleibt die Nummer und das Festschreiben meldet den
    Zuschlag ohne Leistung."""
    def leistungen(beleg):
        return list(Belegposition.objects.filter(
            beleg=beleg, zeilenart=Zeilenart.LEISTUNG, ist_abzug=False))

    vorhanden = [z.zuschlag_auf for z in rechnung.positionen.filter(
                     zeilenart=Zeilenart.ZUSCHLAG)
                 if z.bezeichnung.strip().casefold()
                 == zuschlag.bezeichnung.strip().casefold()]
    gemeint = {p.auftragsposition_id or p.bezeichnung
               for p in leistungen(zuschlag.beleg_id)
               if gehoert_zu(p.position, zuschlag.zuschlag_auf)}
    ziele, uebrige, erledigt = [], [], False
    for p in leistungen(rechnung):
        ist_ziel = not zuschlag.zuschlag_auf or (
            p.auftragsposition_id or p.bezeichnung) in gemeint
        if ist_ziel and any(gehoert_zu(p.position, auf) for auf in vorhanden):
            erledigt = True
            ist_ziel = False
        (ziele if ist_ziel else uebrige).append(p.position)
    if not ziele and (erledigt or {'', zuschlag.zuschlag_auf} & set(vorhanden)
                      or zuschlag.zuschlag_auf and all(
                          isinstance(g, int) for g in gemeint)):
        return None
    if not ziele or (all(gehoert_zu(n, zuschlag.zuschlag_auf) for n in ziele)
                     and not any(gehoert_zu(n, zuschlag.zuschlag_auf)
                                 for n in uebrige)):
        return zuschlag.zuschlag_auf
    return bezug_auf(ziele, uebrige)


#: Text der Restzeile in der Maske, direkt unter ihrer Absetzung, die die
#: Abschlagsnummer enthält. Neutral formuliert, weil der Rest mit einem
#: späteren Abschlag oder mit dieser Rechnung gefordert sein kann. Nicht im
#: PDF, siehe ``abzugsblock``.
RESTTEXT = 'davon nicht bezahlt, daher nicht abgesetzt'


@dataclass(frozen=True)
class Abzugszeile:
    """Zeile im Block "Bereits berechnete Abschläge" des PDFs."""

    bezeichnung: str
    steuersatz_dezimal: Decimal
    #: Abgesetzter Betrag, netto und negativ.
    betrag: Decimal


def abzugsblock(positionen) -> list[Abzugszeile]:
    """Abzugszeilen für das PDF, eine je Abschlag mit dem abgesetzten
    Betrag, die Restzeile darin enthalten.

    Je Abschlag, weil oben die Leistung steht und darunter nur, was mit
    welchem Abschlag berechnet ist. Getrennt nach Steuersatz, weil § 14
    Abs. 5 Satz 2 UStG die Steuer je Satz verlangt. Intern bleibt die
    Absetzung je Position, weil daran die Zuordnung zur
    Teilschlussrechnung hängt.

    Das PDF zeigt "gestellt 5.000,00, bezahlt 4.000,00 ... -4.000,00" wie
    eine manuell geschriebene Rechnung; eine zusätzliche positive Zeile
    wurde verworfen. Die Summe der Zeilen ist die Summe der Positionen.
    Eine Zeile ohne Verweis auf ihren Abschlag (manuell eingetragen, im
    Storno) erscheint einzeln.
    """
    # Ohne Eurozeichen, weil die Spaltenüberschrift "EUR" enthält.
    from ..formate import geld

    gruppen: dict[tuple, dict] = {}
    for p in positionen:
        if not p.ist_abzug:
            continue
        betrag = positionssumme(menge=p.menge, einzelpreis=p.einzelpreis)
        if not p.abgesetzte_position_id:
            gruppen[('einzeln', p.pk or id(p))] = {
                'text': p.bezeichnung, 'satz': p.steuersatz_dezimal,
                'gestellt': betrag, 'rest': Decimal('0.00')}
            continue
        abschlag = p.abgesetzte_position.beleg
        gruppe = gruppen.setdefault((abschlag.pk, p.steuersatz), {
            'text': (f'{abschlag.rechnungsbezeichnung} {abschlag.nummer} '
                     f'vom {abschlag.belegdatum:%d.%m.%Y}'),
            'satz': p.steuersatz_dezimal,
            'gestellt': Decimal('0.00'), 'rest': Decimal('0.00')})
        gruppe['rest' if p.ist_abschlagsrest else 'gestellt'] += betrag

    zeilen = []
    for g in gruppen.values():
        text = g['text']
        if g['rest'] and g['gestellt']:
            text += (f', gestellt {geld(-g["gestellt"])}, '
                     f'bezahlt {geld(-g["gestellt"] - g["rest"])}')
        zeilen.append(Abzugszeile(text, g['satz'], g['gestellt'] + g['rest']))
    return zeilen


def vereinnahmt(abschlag: Beleg) -> Decimal:
    """Auf den Abschlag eingegangener Betrag brutto: Zahlung plus Skonto,
    ohne Kürzung, die nur verschoben ist."""
    return sum((z.vereinnahmt for z in abschlag.zahlungszuordnungen.all()),
               Decimal('0.00'))


def _abgesetzt(abschlag: Beleg, *, rest: bool) -> Decimal:
    """Brutto der Absetzungen (negativ) oder Restzeilen festgeschriebener
    Rechnungen zu diesem Abschlag."""
    return _summen(Belegposition.objects.filter(
        abgesetzte_position__beleg=abschlag, ist_abschlagsrest=rest,
        beleg__typ=BelegTyp.RECHNUNG,
        beleg__status=BelegStatus.FESTGESCHRIEBEN)).brutto


def abschlagsrest(abzug: Belegposition) -> Decimal:
    """Nicht bezahlter Teil einer Abzugszeile, netto (R-174).

    Zahlungen gelten für den ganzen Abschlag; der unbezahlte Anteil am
    Brutto wird auf jede Absetzung gleich angewandt, je Zeile auf den Cent
    gerundet. Bei einer Position mit einem Satz ohne Rundungsrest
    (59.500 brutto, 47.600 bezahlt: 50.000 x 0,2 = 10.000).

    Was eine festgeschriebene Teilschlussrechnung abgesetzt hat, ist mit
    ihrer Restzeile abgerechnet und zählt auf beiden Seiten nicht mehr;
    spätere Zahlungen gelten nur den übrigen Positionen, wie in
    ``offener_betrag``.
    """
    abschlag = abzug.abgesetzte_position.beleg
    gestellt = belegsummen(abschlag).brutto
    brutto = gestellt + _abgesetzt(abschlag, rest=False)
    if brutto == 0:
        return Decimal('0.00')
    unbezahlt = gestellt - vereinnahmt(abschlag) - uebernommener_rest(abschlag)
    # Mit Vorzeichen, weil nach einer Teilschlussrechnung nur ein negativer
    # Zuschlag übrig sein kann.
    anteil = min(max(unbezahlt / brutto, Decimal('0')), Decimal('1'))
    netto = -positionssumme(menge=abzug.menge, einzelpreis=abzug.einzelpreis)
    return rechnen.auf_cent(netto * anteil)


def _soll_und_ist(rechnung: Beleg):
    """Je Absetzung der Rechnung (Absetzung, Sollwert des Rests, vorhandene
    Restzeile oder None), dazu die Restzeilen ohne Absetzung."""
    abzuege = list(
        rechnung.positionen
        .filter(ist_abzug=True, ist_abschlagsrest=False,
                abgesetzte_position__isnull=False)
        .select_related('abgesetzte_position__beleg'))
    # Mit Steuersatz, weil eine Leistung und ihr Zuschlag je Satz eine eigene
    # Absetzung haben können.
    reste = {(p.abgesetzte_position_id, p.steuersatz): p for p in
             rechnung.positionen.filter(ist_abschlagsrest=True)
             .select_related('abgesetzte_position__beleg')}
    paare = [(abzug, abschlagsrest(abzug),
              reste.pop((abzug.abgesetzte_position_id, abzug.steuersatz),
                        None))
             for abzug in abzuege]
    return paare, list(reste.values())


def _reste_abgleichen(rechnung: Beleg) -> None:
    """Legt Restzeilen an, ändert ihren Betrag oder löscht sie, nach dem
    aktuellen Zahlungsstand."""
    paare, verwaiste = _soll_und_ist(rechnung)
    for abzug, soll, vorhanden in paare:
        if soll == 0:
            if vorhanden is not None:
                vorhanden.delete()
        elif vorhanden is None:
            belegt = set(rechnung.positionen.values_list('position', flat=True))
            # Direkt unter der Absetzung ("20.1" sortiert vor "21"); ist die
            # Nummer vergeben, ans Ende.
            nummer = f'{abzug.position}.1'
            position_hinzufuegen(
                beleg=rechnung, bezeichnung=RESTTEXT,
                menge=Decimal('1'), einheit=PAUSCHAL, einzelpreis=soll,
                steuersatz=abzug.steuersatz,
                position=None if nummer in belegt else nummer,
                ist_abzug=True, ist_abschlagsrest=True,
                abgesetzte_position=abzug.abgesetzte_position)
        elif vorhanden.menge != 1 or vorhanden.einzelpreis != soll:
            vorhanden.menge = Decimal('1')
            vorhanden.einzelpreis = soll
            vorhanden.save()
    for zeile in verwaiste:
        zeile.delete()


def veraltete_abschlagsreste(rechnung: Beleg) -> list[Beleg]:
    """Abschläge, deren Restzeile nicht mehr zu den Zahlungen passt, etwa
    nach einer späteren Zahlung. Leer, wenn alle stimmen."""
    paare, verwaiste = _soll_und_ist(rechnung)
    abweichend = {
        abzug.abgesetzte_position.beleg
        for abzug, soll, vorhanden in paare
        if soll != (positionssumme(menge=vorhanden.menge,
                                   einzelpreis=vorhanden.einzelpreis)
                    if vorhanden is not None else Decimal('0.00'))
    }
    abweichend |= {z.abgesetzte_position.beleg for z in verwaiste
                   if z.abgesetzte_position_id}
    return sorted(abweichend, key=lambda b: (b.belegdatum, b.pk))


def pruefe_reste_aktuell(rechnung: Beleg) -> None:
    """Nach einer späteren Zahlung ist die Restzeile veraltet, und die
    Rechnung forderte Bezahltes (R-174)."""
    veraltet = veraltete_abschlagsreste(rechnung)
    if veraltet:
        nummern = ', '.join(b.nummer or str(b) for b in veraltet)
        raise AbsetzungVeraltet(
            f'Die Zahlungen auf {nummern} haben sich seit dem Absetzen '
            f'geändert. „Abschläge absetzen“ erneut ausführen.')


#: Absetzung, die den Abschlag ausgleicht: in einer festgeschriebenen
#: Rechnung, ohne Storno (das sie nur spiegelt) und ohne Restzeile.
_ERLEDIGT = Q(positionen__absetzungen__beleg__typ=BelegTyp.RECHNUNG,
              positionen__absetzungen__beleg__status=BelegStatus.FESTGESCHRIEBEN,
              positionen__absetzungen__ist_abschlagsrest=False)


def absetzende_rechnung(abschlag: Beleg, *, mit_entwurf: bool = False
                        ) -> Beleg | None:
    """Erste festgeschriebene (Teil-)Schlussrechnung, die den Abschlag ganz
    oder teilweise absetzt."""
    status = [BelegStatus.FESTGESCHRIEBEN]
    if mit_entwurf:
        status.append(BelegStatus.ENTWURF)
    return (Beleg.objects
            .filter(typ=BelegTyp.RECHNUNG, status__in=status,
                    positionen__abgesetzte_position__beleg=abschlag)
            .order_by('pk').first())


def ganz_abgerechnete(belege) -> set[int]:
    """Abschläge, deren Leistungen alle in einer festgeschriebenen Schluss-
    oder Teilschlussrechnung abgesetzt sind und deren Forderung damit
    erloschen ist. Ohne Zuschläge, weil diese mit ihren Leistungen
    abgesetzt werden. Eine Abfrage, für die offenen Posten."""
    return set(
        Beleg.objects
        .filter(pk__in=belege, typ=BelegTyp.RECHNUNG,
                rechnungsart=Rechnungsart.ABSCHLAG)
        .annotate(
            gesamt=Count('positionen', filter=Q(positionen__ist_abzug=False)
                         & ~Q(positionen__zeilenart__in=(
                             *Zeilenart.ohne_betrag(), Zeilenart.ZUSCHLAG)),
                         distinct=True),
            erledigt=Count('positionen', filter=_ERLEDIGT
                           & ~Q(positionen__zeilenart=Zeilenart.ZUSCHLAG),
                           distinct=True))
        .filter(gesamt__gt=0, gesamt=F('erledigt'))
        .values_list('pk', flat=True))


def abgerechnet_in(abschlag: Beleg) -> Beleg | None:
    """(Teil-)Schlussrechnung, mit der die Forderung aus diesem Abschlag
    erloschen ist, None, solange eine Position offen ist. Bei mehreren die
    jüngste."""
    if (abschlag.typ != BelegTyp.RECHNUNG
            or abschlag.rechnungsart != Rechnungsart.ABSCHLAG
            or abschlag.pk not in ganz_abgerechnete([abschlag.pk])):
        return None
    return (Beleg.objects
            .filter(typ=BelegTyp.RECHNUNG,
                    status=BelegStatus.FESTGESCHRIEBEN,
                    positionen__abgesetzte_position__beleg=abschlag,
                    positionen__ist_abschlagsrest=False)
            .distinct().order_by('-belegdatum', '-pk').first())


def schlussrechnung_zu(auftrag: Beleg, *, mit_entwurf: bool = False
                       ) -> Beleg | None:
    """Schlussrechnung, die den Auftrag abrechnet.

    Eine ohne Abnahme gilt für die Aufträge des Projekts, die bei ihrem
    Festschreiben schon angelegt waren, eine aus der Gesamtabnahme für den
    Hauptauftrag und seine bis dahin angelegten Nachträge. Ein späterer
    Nachtrag oder Folgeauftrag bleibt frei.
    """
    status = [BelegStatus.FESTGESCHRIEBEN]
    if mit_entwurf:
        status.append(BelegStatus.ENTWURF)
    spaeter = (Q(festgeschrieben_am__isnull=True)
               | Q(festgeschrieben_am__gt=auftrag.erstellt_am))
    zugeordnet = Q(abnahme__auftrag=auftrag.pk)
    if auftrag.nachtrag_zu_id:
        zugeordnet |= spaeter & Q(abnahme__auftrag=auftrag.nachtrag_zu_id)
    if auftrag.projekt_id:
        zugeordnet |= spaeter & Q(abnahme__isnull=True,
                                  projekt=auftrag.projekt_id)
    return (Beleg.objects.filter(
        zugeordnet, typ=BelegTyp.RECHNUNG, status__in=status,
        rechnungsart=Rechnungsart.SCHLUSS).order_by('pk').first())


def weitere_auftraege(auftrag: Beleg) -> list[Beleg]:
    """Andere Hauptaufträge des Projekts, von denen noch etwas abzurechnen
    ist, auch für ein Angebot. Gibt es welche, steht nicht fest, zu welchem
    Auftrag ein Abschlag ohne Auftragsposition gehört."""
    if not auftrag.projekt_id:
        return []
    return [a for a in Beleg.objects.filter(
                projekt=auftrag.projekt_id, typ=BelegTyp.AUFTRAG,
                status=BelegStatus.FESTGESCHRIEBEN, nachtrag_zu=None)
            .exclude(pk=auftrag.nachtrag_zu_id or auftrag.pk).order_by('pk')
            if a.vorgaenger_id != auftrag.pk
            and schlussrechnung_zu(a) is None
            and any(p.offene_menge > 0 for p in a.positionen.filter(
                zeilenart=Zeilenart.LEISTUNG, optional=False))]


def hat_abschlaege(auftrag: Beleg) -> bool:
    """Ob der Auftrag mit Abschlägen abgerechnet wird, auch im Entwurf: ein
    Abschlag mit einer seiner Positionen, oder ein noch nicht abgerechneter
    des Projekts ohne Bezug auf irgendeinen Auftrag, der auch zu einem der
    ``weitere_auftraege`` gehören kann. Eine gewöhnliche Rechnung setzte sie
    nicht ab."""
    if _hat_eigene_abschlaege(auftrag):
        return True
    if not auftrag.projekt_id:
        return False
    ohne_bezug = set(
        Beleg.objects.filter(
            projekt=auftrag.projekt_id, typ=BelegTyp.RECHNUNG,
            rechnungsart=Rechnungsart.ABSCHLAG,
            status__in=(BelegStatus.ENTWURF, BelegStatus.FESTGESCHRIEBEN))
        .exclude(positionen__auftragsposition__isnull=False)
        .values_list('pk', flat=True))
    return bool(ohne_bezug - ganz_abgerechnete(ohne_bezug))


def ueber_schlussrechnung(auftrag: Beleg) -> bool:
    """Ob der Auftrag über Abschläge oder Abnahmen abgerechnet wird oder ist,
    sodass eine gewöhnliche Rechnung daraus Berechnetes noch einmal
    forderte.

    Regression: Nach der Schlussrechnung mit von Hand eingetragener Leistung
    ließ sich der ganze Auftrag ein zweites Mal berechnen.
    """
    if _hat_eigene_abschlaege(auftrag) or (
            hat_abschlaege(auftrag) and not weitere_auftraege(auftrag)):
        return True
    if schlussrechnung_zu(auftrag, mit_entwurf=True):
        return True
    haupt = auftrag.nachtrag_zu or auftrag
    if schlussrechnung_zu(haupt):
        # Nachtrag, der nach der Schlussrechnung dazukam.
        return False
    return Beleg.objects.filter(
        typ=BelegTyp.RECHNUNG, rechnungsart=Rechnungsart.TEILSCHLUSS,
        abnahme__auftrag=haupt).exclude(
        status=BelegStatus.STORNIERT).exists()


def _hat_eigene_abschlaege(auftrag: Beleg) -> bool:
    return Beleg.objects.filter(
        typ=BelegTyp.RECHNUNG, rechnungsart=Rechnungsart.ABSCHLAG,
        status__in=(BelegStatus.ENTWURF, BelegStatus.FESTGESCHRIEBEN),
        positionen__auftragsposition__beleg=auftrag).exists()


def pruefe_abschlaege_abgesetzt(rechnung: Beleg) -> None:
    """Hält eine (Teil-)Schlussrechnung auf, die einen Abschlag nicht
    absetzt oder neben der ein Abschlag des Projekts noch Entwurf ist: Er
    würde danach festgeschrieben und doppelt gefordert.

    Regression: Ein zwischen Anlegen und Festschreiben gestellter Abschlag
    fehlte ohne Hinweis in der Schlussrechnung, ebenso alle Abschläge, wenn
    „Abschläge absetzen“ nicht ausgeführt war.
    """
    entwurf = (Beleg.objects
               .filter(projekt=rechnung.projekt_id, typ=BelegTyp.RECHNUNG,
                       rechnungsart=Rechnungsart.ABSCHLAG,
                       status=BelegStatus.ENTWURF)
               .order_by('pk').first()) if rechnung.projekt_id else None
    if entwurf is not None:
        raise EntwurfVorhanden(entwurf)

    fehlend = {p.beleg for p in anrechenbare_abschlagspositionen(rechnung)}
    if fehlend:
        nummern = ', '.join(
            b.nummer for b in sorted(fehlend,
                                     key=lambda b: (b.belegdatum, b.pk)))
        raise AbschlagNichtAbgesetzt(
            f'Nicht abgesetzt: {nummern}. Zuerst „Abschläge absetzen“ '
            f'ausführen.')


def uebernommener_rest(abschlag: Beleg) -> Decimal:
    """Brutto der Restzeilen festgeschriebener Rechnungen zu diesem
    Abschlag, also der anderweitig geforderte Teil. Relevant, solange der
    Abschlag nicht vollständig abgerechnet ist (Teilschluss vor Schluss)."""
    return _abgesetzt(abschlag, rest=True)


def abgesetztes_brutto(abschlag: Beleg) -> Decimal:
    """Brutto der Leistungen des Abschlags, die festgeschriebene
    Teilschlussrechnungen absetzen, ohne Rücksicht auf Gezahltes."""
    return -_summen(Belegposition.objects.filter(
        abgesetzte_position__beleg=abschlag, ist_abschlagsrest=False,
        beleg__typ=BelegTyp.RECHNUNG,
        beleg__status=BelegStatus.FESTGESCHRIEBEN)).brutto


def uebergegangene_forderung(abschlag: Beleg, zuordnungen=()) -> Decimal:
    """Teil des Zahlbetrags, den Teilschlussrechnungen abgesetzt oder neu
    gefordert haben und der am Abschlag nicht mehr offen ist (R-147).

    Umlage nach Steuer und Einbehalt gelten für den ganzen Abschlag und gehen
    im Verhältnis der abgesetzten Leistungen mit über, ebenso die Kürzungen
    der ``zuordnungen``, die vor der Teilschlussrechnung erfasst sind. Der
    dort bezahlte Teil bleibt, weil ``zahlungszuordnungen`` ihn schon
    ausgleicht.
    """
    from .abzuege import zahlbetrag

    zeilen = Belegposition.objects.filter(
        abgesetzte_position__beleg=abschlag, ist_abschlagsrest=False,
        beleg__typ=BelegTyp.RECHNUNG,
        beleg__status=BelegStatus.FESTGESCHRIEBEN).select_related('beleg')
    gestellt = belegsummen(abschlag).brutto
    abgesetzt = -_summen(zeilen).brutto
    if not abgesetzt or not gestellt:
        return Decimal('0.00')
    forderung = zahlbetrag(abschlag) * abgesetzt / gestellt - (
        abgesetzt - uebernommener_rest(abschlag))
    for z in zuordnungen:
        if z.kuerzung:
            vorher = -_summen([p for p in zeilen if p.beleg.festgeschrieben_am
                               < z.zahlung.erfasst_am]).brutto
            forderung -= z.kuerzung * (abgesetzt - vorher) / (
                gestellt - vorher)
    return rechnen.auf_cent(forderung)


@dataclass(frozen=True)
class OffenerAbschlag:
    abschlag: Beleg
    offen: Decimal

    def __str__(self) -> str:
        from ..formate import euro
        return (f'{self.abschlag.rechnungsbezeichnung} {self.abschlag.nummer}'
                f': {euro(self.offen)} nicht bezahlt, wird nicht '
                f'abgesetzt')


def offene_abgesetzte_abschlaege(rechnung: Beleg) -> list[OffenerAbschlag]:
    """Abgesetzte, nicht voll bezahlte Abschläge, für den Hinweis vor dem
    Festschreiben. Angegeben ist der nicht vereinnahmte Teil (gekürzt oder
    offen), den die Rechnung mit der Restzeile nicht absetzt (R-174), ohne
    den, den eine Teilschlussrechnung schon fordert."""
    from .abzuege import zahlbetrag

    abschlaege = {
        p.abgesetzte_position.beleg
        for p in rechnung.positionen.filter(abgesetzte_position__isnull=False)
        .select_related('abgesetzte_position__beleg')
    }
    befund = []
    for abschlag in sorted(abschlaege, key=lambda b: (b.belegdatum, b.pk)):
        # Gegen den Zahlbetrag, weil der Einbehalt vereinbart ist und über
        # die Restzeile ohnehin zurückkommt (R-190). Ohne Kürzungen, weil die
        # Rechnung sie fordert.
        uebergegangen = uebergegangene_forderung(abschlag)
        offen = zahlbetrag(abschlag) - vereinnahmt(abschlag) - uebergegangen
        # Ein Cent bleibt, weil die Teilschlussrechnung je Leistung rundet.
        if offen > (rechnen.CENT if uebergegangen else 0):
            befund.append(OffenerAbschlag(abschlag=abschlag, offen=offen))
    return befund


@dataclass(frozen=True)
class FremderAbschlag:
    """Abgesetzter Abschlag mit Positionen eines anderen Hauptauftrags."""

    abschlag: Beleg
    auftrag: Beleg

    def __str__(self) -> str:
        return (f'{self.abschlag.rechnungsbezeichnung} {self.abschlag.nummer}'
                f' zu {self.auftrag.nummer}')


def abschlaege_anderer_auftraege(rechnung: Beleg) -> list[FremderAbschlag]:
    """Abgesetzte Abschläge einer Schlussrechnung, deren Positionen über die
    Auftragsposition zu einem anderen Hauptauftrag gehören als ihre
    Gesamtabnahme; für den Hinweis vor dem Festschreiben.

    Die Schlussrechnung setzt alle Abschläge des Projekts ab
    (``anrechenbare_abschlagspositionen``). Ein Auftrag, der neben einem
    laufenden für sich schlussgerechnet wird, gehört in ein eigenes Projekt;
    der Hinweis zeigt, dass das nicht geschehen ist. Positionen ohne
    Auftragsposition werden nicht geprüft, weil ihr Auftrag nicht feststeht.
    """
    if (rechnung.abnahme_id is None
            or rechnung.abnahme.art != Abnahmeart.GESAMT):
        return []
    eigener = rechnung.abnahme.auftrag_id
    positionen = (
        rechnung.positionen
        .filter(abgesetzte_position__auftragsposition__isnull=False,
                ist_abschlagsrest=False)
        .select_related('abgesetzte_position__beleg',
                        'abgesetzte_position__auftragsposition__beleg'
                        '__nachtrag_zu'))
    befund = {}
    for p in positionen:
        auftrag = p.abgesetzte_position.auftragsposition.beleg
        hauptauftrag = auftrag.nachtrag_zu or auftrag
        if hauptauftrag.pk != eigener:
            abschlag = p.abgesetzte_position.beleg
            befund[(abschlag.pk, hauptauftrag.pk)] = FremderAbschlag(
                abschlag=abschlag, auftrag=hauptauftrag)
    return sorted(befund.values(),
                  key=lambda f: (f.abschlag.belegdatum, f.abschlag.pk))
