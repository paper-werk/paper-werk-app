"""Prüfung der Schluss- und Teilschlussrechnung vor dem Festschreiben.

Die Schlussrechnung ist die abschließende Forderung; eine falsche lässt sich
danach nur mit Storno berichtigen. Drei Stufen:

* **Sperren**: Die Zahlen widersprechen sich. Ohne Möglichkeit zum
  Übergehen; jede nennt den Weg, der den Widerspruch auflöst.
* **Hinweise**: Es kann Absicht sein, etwa ein nicht bezahlter Abschlag.
* **Bestätigung** des Bruttobetrags durch den Benutzer, immer. Bleibt die
  Leistung unter dem Auftrag, dazu die des Fehlbetrags (R-229), weil die
  Gegenprobe eine zu niedrig angesetzte Leistung nicht erkennt.

``beleg_festschreiben`` ruft ``pruefe_schlussrechnung`` auf, damit die Prüfung
auch für die API gilt; die Versandmaske zeigt dieselbe Prüfung.
"""

from collections import Counter
from dataclasses import dataclass, field
from decimal import Decimal

from django.db.models import Min, Q

from core import erweiterungen, rechnen

from ..models import (
    Beleg,
    Belegposition,
    BelegStatus,
    BelegTyp,
    Rechnungsart,
    Zeilenart,
)
from .abschlaege import (
    ABSETZENDE,
    abschlaege_anderer_auftraege,
    offene_abgesetzte_abschlaege,
    pruefe_abschlaege_abgesetzt,
    pruefe_reste_aktuell,
    vereinnahmt,
)
from .fehler import (
    FakturaError,
    PruefungNichtBestaetigt,
    RechnungWiderspruechlich,
)
from .gegenprobe import gegenprobe_rechnen
from .regie import offene_regiepositionen
from .summen import belegsummen, leistungssummen, positionssumme
from .zahlungen import nicht_zugeordnete_zahlungen

NULL = Decimal('0.00')


@dataclass(frozen=True)
class Abschlagsstand:
    """Zeile des Rechenwegs, netto."""

    abschlag: Beleg
    gestellt: Decimal
    bezahlt: Decimal
    #: In dieser Rechnung abgesetzt, nach Abzug des nicht bezahlten Teils.
    abgesetzt: Decimal


@dataclass(frozen=True)
class Auftragsvergleich:
    """Leistung aller Rechnungen gegen den Auftrag, netto, ohne Zuschläge und
    ohne optionale Positionen (R-229)."""

    #: Je Auftragsposition, was zum Auftrag fehlt.
    fehlend: list[tuple[Belegposition, Decimal]] = field(default_factory=list)
    #: Über dem Auftrag oder ohne Auftragsposition.
    mehr: Decimal = NULL
    #: Positionen mit negativem Preis ohne Auftragsposition, positiv, etwa
    #: eine Obergrenze.
    minderung: Decimal = NULL

    @property
    def fehlbetrag(self) -> Decimal:
        return sum((betrag for _, betrag in self.fehlend), NULL)


@dataclass(frozen=True)
class Schlusspruefung:
    rechnung: Beleg
    abschlaege: list[Abschlagsstand]
    leistung: Decimal
    netto: Decimal
    steuer: Decimal
    brutto: Decimal
    sperren: list[FakturaError]
    hinweise: list[str]
    vergleich: Auftragsvergleich

    @property
    def abgesetzt(self) -> Decimal:
        return self.netto - self.leistung

    @property
    def fehlbetrag(self) -> Decimal:
        return self.vergleich.fehlbetrag


def zu_pruefen(beleg: Beleg) -> bool:
    return (beleg.typ == BelegTyp.RECHNUNG
            and beleg.rechnungsart in ABSETZENDE)


# ── Sperren ──────────────────────────────────────────────────────────────


def _pruefe_leistung(rechnung: Beleg) -> None:
    if not rechnung.positionen.filter(
            ist_abzug=False, zeilenart=Zeilenart.LEISTUNG).exists():
        raise RechnungWiderspruechlich(
            'Die Rechnung enthält keine Leistung. Ein Guthaben des Kunden '
            'mit „Nachlass gewähren“ an der letzten Rechnung ausgleichen.')


def _pruefe_nicht_doppelt(rechnung: Beleg) -> None:
    """Jede Abschlagsposition je Steuersatz höchstens einmal abgesetzt
    (R-167)."""
    eigene = rechnung.positionen.filter(
        abgesetzte_position__isnull=False).values('abgesetzte_position')
    zeilen = (Belegposition.objects
              .filter(Q(beleg=rechnung)
                      | Q(beleg__status=BelegStatus.FESTGESCHRIEBEN),
                      beleg__typ=BelegTyp.RECHNUNG, ist_abschlagsrest=False,
                      abgesetzte_position__in=eigene)
              .values_list('abgesetzte_position__beleg__nummer',
                           'abgesetzte_position', 'steuersatz'))
    doppelt = sorted({zeile[0] for zeile, n in Counter(zeilen).items()
                      if n > 1})
    if doppelt:
        raise RechnungWiderspruechlich(
            f'Doppelt abgesetzt: {", ".join(doppelt)}. Diesen Entwurf '
            f'löschen und neu anlegen.')


def _pruefe_gegenprobe(rechnung: Beleg) -> None:
    from ..formate import euro

    probe = gegenprobe_rechnen(rechnung)
    if probe is not None and not probe.stimmt:
        raise RechnungWiderspruechlich(
            f'Leistung minus bezahlte Abschläge ergibt '
            f'{euro(probe.erwartet)} brutto, die Rechnung '
            f'{euro(probe.rechnung)}. Zahlungen und Abschläge des Projekts '
            f'prüfen.')


#: In der Reihenfolge der Anzeige. Die Gegenprobe zuletzt, weil sie bei jeder
#: der übrigen Sperren ebenfalls abweicht.
PRUEFUNGEN = (pruefe_abschlaege_abgesetzt, pruefe_reste_aktuell,
              _pruefe_leistung, _pruefe_nicht_doppelt)


def _sperren(rechnung: Beleg) -> list[FakturaError]:
    gefunden = []
    for pruefung in PRUEFUNGEN:
        try:
            pruefung(rechnung)
        except FakturaError as fehler:
            gefunden.append(fehler)
    if not gefunden:
        try:
            _pruefe_gegenprobe(rechnung)
        except FakturaError as fehler:
            gefunden.append(fehler)
    return gefunden


# ── Vergleich mit dem Auftrag und Hinweise ───────────────────────────────


def _auftragspositionen(rechnung: Beleg):
    """Positionen, die diese Rechnung zusammen mit den früheren abrechnet:
    bei der Teilschlussrechnung die der Teilabnahme, sonst die des
    abgenommenen Auftrags mit Nachträgen, ohne Abnahme alle des Projekts."""
    positionen = Belegposition.objects.filter(
        beleg__typ=BelegTyp.AUFTRAG,
        beleg__status=BelegStatus.FESTGESCHRIEBEN,
        zeilenart=Zeilenart.LEISTUNG, optional=False)
    if rechnung.rechnungsart == Rechnungsart.TEILSCHLUSS:
        return positionen.filter(
            pk__in=rechnung.abnahme.positionen.all())
    if rechnung.abnahme_id:
        auftrag = rechnung.abnahme.auftrag_id
        return positionen.filter(Q(beleg=auftrag)
                                 | Q(beleg__nachtrag_zu=auftrag))
    if rechnung.projekt_id:
        return positionen.filter(beleg__projekt=rechnung.projekt_id)
    return positionen.none()


def _netto(position: Belegposition) -> Decimal:
    return positionssumme(menge=position.menge,
                          einzelpreis=position.einzelpreis)


def auftragsvergleich(rechnung: Beleg) -> Auftragsvergleich:
    """Je Auftragsposition und nicht als Summe, weil Mehrleistung an einer
    Stelle sonst eine vergessene Leistung an anderer verdeckte."""
    auftrag = {p.pk: p for p in _auftragspositionen(rechnung)
               .select_related('beleg').order_by('beleg', 'sortierung')}
    if not auftrag:
        return Auftragsvergleich()
    berechnet: dict[int, Decimal] = {}
    mehr = minderung = NULL
    for p in Belegposition.objects.filter(
            Q(beleg=rechnung)
            | Q(auftragsposition__in=auftrag,
                beleg__status=BelegStatus.FESTGESCHRIEBEN),
            beleg__typ=BelegTyp.RECHNUNG,
            beleg__rechnungsart__in=Rechnungsart.endgueltige(),
            zeilenart=Zeilenart.LEISTUNG, ist_abzug=False):
        if p.auftragsposition_id in auftrag:
            berechnet[p.auftragsposition_id] = berechnet.get(
                p.auftragsposition_id, NULL) + _netto(p)
        elif _netto(p) < 0:
            minderung -= _netto(p)
        else:
            mehr += _netto(p)
    fehlend = []
    for pk, p in auftrag.items():
        differenz = berechnet.get(pk, NULL) - _netto(p)
        if differenz < 0:
            fehlend.append((p, -differenz))
        else:
            mehr += differenz
    return Auftragsvergleich(fehlend=fehlend, mehr=mehr, minderung=minderung)


def _geaenderte_auftraege(rechnung: Beleg) -> list[Beleg]:
    """Aufträge, die nach dem ersten Abschlag wieder geöffnet wurden."""
    if not rechnung.projekt_id:
        return []
    erster = Beleg.objects.filter(
        projekt=rechnung.projekt_id, typ=BelegTyp.RECHNUNG,
        rechnungsart=Rechnungsart.ABSCHLAG,
        status=BelegStatus.FESTGESCHRIEBEN,
    ).aggregate(zeitpunkt=Min('festgeschrieben_am'))['zeitpunkt']
    if erster is None:
        return []
    return list(Beleg.objects.filter(
        pk__in=_auftragspositionen(rechnung).values('beleg'),
        geaendert_am__gt=erster).order_by('nummer'))


def _hinweise(rechnung: Beleg, vergleich: Auftragsvergleich) -> list[str]:
    from ..formate import euro

    texte = []
    if vergleich.mehr > 0:
        texte.append(f'{euro(vergleich.mehr)} netto über dem Auftrag oder '
                     f'ohne Auftragsposition')
    if vergleich.minderung > 0:
        texte.append(f'{euro(vergleich.minderung)} netto abgezogen, ohne '
                     f'Auftragsposition')
    if rechnung.projekt_id:
        regie = offene_regiepositionen(rechnung.projekt).count()
        if regie:
            texte.append(f'Regieleistungen ohne Rechnung: {regie}')
    texte += erweiterungen.schlusshinweise(rechnung)
    texte += [f'{a}. Eingegangene Zahlung vorher vermerken'
              for a in offene_abgesetzte_abschlaege(rechnung)]
    texte += [f'{auftrag} nach dem ersten Abschlag wieder geöffnet'
              for auftrag in _geaenderte_auftraege(rechnung)]
    texte += [f'Abschlag eines anderen Auftrags: {a}'
              for a in abschlaege_anderer_auftraege(rechnung)]
    texte += [f'Zahlung vom {z.datum:%d.%m.%Y}: {euro(z.rest)} nicht '
              f'zugeordnet. Gehört sie zu einem Abschlag, vorher zuordnen'
              for z in nicht_zugeordnete_zahlungen(rechnung)]
    if gegenprobe_rechnen(rechnung) is None:
        texte.append('Gegenprobe nicht möglich: Eine frühere '
                     'Teilschlussrechnung hat Zuschläge nicht abgesetzt')
    return texte


def _abschlagsstaende(rechnung: Beleg) -> list[Abschlagsstand]:
    abgesetzt: dict[Beleg, Decimal] = {}
    for p in (rechnung.positionen
              .filter(abgesetzte_position__isnull=False)
              .select_related('abgesetzte_position__beleg')):
        abschlag = p.abgesetzte_position.beleg
        abgesetzt[abschlag] = abgesetzt.get(abschlag, NULL) - _netto(p)
    staende = []
    for abschlag in sorted(abgesetzt, key=lambda b: (b.belegdatum, b.pk)):
        summen = belegsummen(abschlag)
        anteil = (vereinnahmt(abschlag) / summen.brutto if summen.brutto
                  else NULL)
        staende.append(Abschlagsstand(
            abschlag=abschlag, gestellt=summen.netto,
            bezahlt=rechnen.auf_cent(summen.netto * anteil),
            abgesetzt=abgesetzt[abschlag]))
    return staende


def schluss_pruefen(rechnung: Beleg) -> Schlusspruefung:
    """Rechenweg, Sperren und Hinweise eines Entwurfs. Ändert nichts."""
    # Neu geladen, damit kein Prefetch-Cache alte Positionen liefert.
    rechnung = Beleg.objects.get(pk=rechnung.pk)
    summen = belegsummen(rechnung)
    vergleich = auftragsvergleich(rechnung)
    return Schlusspruefung(
        rechnung=rechnung,
        abschlaege=_abschlagsstaende(rechnung),
        leistung=leistungssummen(rechnung).netto,
        netto=summen.netto, steuer=summen.steuer, brutto=summen.brutto,
        sperren=_sperren(rechnung),
        hinweise=_hinweise(rechnung, vergleich),
        vergleich=vergleich,
    )


def pruefe_schlussrechnung(rechnung: Beleg, *,
                           betrag_bestaetigt: Decimal | None,
                           fehlbetrag_bestaetigt: Decimal | None) -> str:
    """Wirft die erste Sperre oder ``PruefungNichtBestaetigt``, wenn der
    Betrag oder der Fehlbetrag nicht in heutiger Höhe bestätigt ist. Gibt den
    Vermerk für ``Beleg.pruefvermerk`` zurück."""
    pruefung = schluss_pruefen(rechnung)
    if pruefung.sperren:
        raise pruefung.sperren[0]
    _pruefe_bestaetigung(pruefung, betrag_bestaetigt, fehlbetrag_bestaetigt)
    return _vermerk(pruefung)


def _pruefe_bestaetigung(pruefung: Schlusspruefung, betrag: Decimal | None,
                         fehlbetrag: Decimal | None) -> None:
    from ..formate import euro

    if betrag != pruefung.brutto:
        raise PruefungNichtBestaetigt(
            f'Rechnungsbetrag {euro(pruefung.brutto)} prüfen und '
            f'bestätigen.')
    if pruefung.fehlbetrag and fehlbetrag != pruefung.fehlbetrag:
        raise PruefungNichtBestaetigt(
            f'Fehlbetrag {euro(pruefung.fehlbetrag)} zum Auftrag prüfen und '
            f'bestätigen.')


def _vermerk(pruefung: Schlusspruefung) -> str:
    from ..formate import euro

    zeilen = [f'Betrag {euro(pruefung.brutto)} brutto bestätigt.']
    if pruefung.fehlbetrag:
        zeilen.append(f'{euro(pruefung.fehlbetrag)} netto unter dem Auftrag '
                      f'bestätigt.')
    return '\n'.join([*zeilen, *pruefung.hinweise])
