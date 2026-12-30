"""Prüfung der Schluss- und Teilschlussrechnung vor dem Festschreiben.

Die Schlussrechnung ist die abschließende Forderung; eine falsche lässt sich
danach nur mit Storno berichtigen. Drei Stufen:

* **Sperren**: Die Zahlen widersprechen sich. Ohne Möglichkeit zum
  Übergehen; jede nennt den Weg, der den Widerspruch auflöst.
* **Hinweise**: Es kann Absicht sein, etwa ein nicht bezahlter Abschlag.
* **Bestätigung** des Bruttobetrags durch den Benutzer, immer. Bleibt die
  Leistung unter dem Auftrag, dazu die des Fehlbetrags (R-229,
  ``vollstaendigkeit.py``), weil die Gegenprobe eine zu niedrig angesetzte
  Leistung nicht erkennt.

``beleg_festschreiben`` ruft ``pruefe_schlussrechnung`` auf, damit die Prüfung
auch für die API gilt; die Versandmaske zeigt dieselbe Prüfung.
"""

from collections import Counter
from dataclasses import dataclass
from decimal import Decimal

from django.db.models import F, Min, Q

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
from .abzuege import abzuege_nach_steuer, zahlbetrag
from .fehler import (
    AbschlagNichtAbgesetzt,
    FakturaError,
    LeistungFehlt,
    PruefungNichtBestaetigt,
    RechnungWiderspruechlich,
)
from .gegenprobe import gegenprobe_rechnen
from .rechnungshinweise import (
    abweichender_steuerfall,
    gemischter_zuschlag,
    ohne_preis,
    warnungen_zuerst,
)
from .regie import offene_regiepositionen
from .summen import belegsummen, leistungssummen, positionssumme
from .vollstaendigkeit import (
    Auftragsvergleich,
    abschlagshinweise,
    auftragsvergleich,
    ohne_bezug_berechnet,
    pruefe_alle_abgesetzt,
    pruefe_grundlage,
    pruefe_nicht_schlussgerechnet,
)
from .zahlungen import nicht_zugeordnete_zahlungen

NULL = Decimal('0.00')

#: Einzeln genannte Positionen über dem Auftrag.
HOECHSTENS = 5


@dataclass(frozen=True)
class Abschlagsstand:
    """Zeile des Rechenwegs, netto."""

    abschlag: Beleg
    gestellt: Decimal
    bezahlt: Decimal
    #: In dieser Rechnung abgesetzt, nach Abzug des nicht bezahlten Teils.
    abgesetzt: Decimal


@dataclass(frozen=True)
class Schlusspruefung:
    rechnung: Beleg
    abschlaege: list[Abschlagsstand]
    leistung: Decimal
    netto: Decimal
    steuer: Decimal
    brutto: Decimal
    #: Nach der Steuer abgezogen, etwa die Umlage: Text und Betrag, positiv.
    abzuege: list[tuple[str, Decimal]]
    #: Brutto nach diesen Abzügen (R-191); er wird bestätigt.
    zahlbetrag: Decimal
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
        raise LeistungFehlt(
            'Die Rechnung enthält keine Leistung. Mit „Leistung aus dem '
            'Auftrag“ oder „Erbrachte Leistungen hinzufügen“ übernehmen.')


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
PRUEFUNGEN = (pruefe_grundlage, pruefe_nicht_schlussgerechnet,
              pruefe_abschlaege_abgesetzt,
              pruefe_alle_abgesetzt, pruefe_reste_aktuell, _pruefe_leistung,
              _pruefe_nicht_doppelt)


def _sperren(rechnung: Beleg) -> list[FakturaError]:
    gefunden = []
    for pruefung in PRUEFUNGEN:
        if pruefung is pruefe_alle_abgesetzt and any(
                isinstance(f, AbschlagNichtAbgesetzt) for f in gefunden):
            # Nennt dieselben Abschläge.
            continue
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
        projekt=rechnung.projekt_id, typ=BelegTyp.AUFTRAG,
        geaendert_am__gt=erster).order_by('nummer'))


def _anderer_steuerfall(rechnung: Beleg) -> list[str]:
    """Abgesetzte Abschläge mit einem Steuerfall ohne Umsatzsteuer, wenn die
    Rechnung keinen hat; umgekehrt sperrt ``beleg_festschreiben``."""
    if rechnung.steuerfall:
        return []
    return [
        erweiterungen.Warnung(
            f'{a.nummer} hat den Steuerfall „{a.get_steuerfall_display()}“, '
            f'diese Rechnung „{rechnung.get_steuerfall_display()}“')
        for a in Beleg.objects.filter(
            positionen__absetzungen__beleg=rechnung)
        .exclude(steuerfall='').distinct().order_by('pk')]


def _anderer_steuersatz(rechnung: Beleg) -> list[str]:
    """Positionen mit einem anderen Steuersatz als im Auftrag, ohne die eines
    Steuerfalls ohne Umsatzsteuer; der Auftragsvergleich rechnet netto."""
    from ..formate import prozent

    if rechnung.steuerfall:
        return []
    return [
        erweiterungen.Warnung(
            f'Position {p.position} {p.bezeichnung}: '
            f'{prozent(p.steuersatz_dezimal)} Umsatzsteuer, im Auftrag '
            f'{prozent(p.auftragsposition.steuersatz_dezimal)}')
        for p in rechnung.positionen.filter(
            ist_abzug=False, auftragsposition__isnull=False,
            auftragsposition__beleg__steuerfall='')
        .exclude(steuersatz=F('auftragsposition__steuersatz'))
        .select_related('auftragsposition').order_by('sortierung')]


def _hinweise(rechnung: Beleg, vergleich: Auftragsvergleich) -> list[str]:
    from ..formate import euro

    texte = []
    if (betrag := zahlbetrag(rechnung)) < 0:
        texte.append(erweiterungen.Warnung(
            f'Guthaben des Kunden: {euro(-betrag)}, zu erstatten'))
    texte += ohne_preis(rechnung)
    texte += [f'{euro(p.betrag)} netto mehr als erwartet: {p.text}'
              for p in vergleich.zuviel[:HOECHSTENS]]
    if rest := vergleich.zuviel[HOECHSTENS:]:
        texte.append(f'{euro(sum((p.betrag for p in rest), NULL))} netto mehr '
                     f'als erwartet: weitere {len(rest)} Positionen')
    texte += [f'{euro(p.betrag)} netto abgezogen: {p.text}'
              for p in vergleich.abgezogen]
    texte += [f'{euro(p.betrag)} netto weniger als in Abschlägen berechnet: '
              f'{p.text}' for p in vergleich.unter_abschlag]
    texte += _anderer_steuersatz(rechnung)
    texte += ohne_bezug_berechnet(rechnung)
    texte += _anderer_steuerfall(rechnung)
    texte += abweichender_steuerfall(rechnung)
    texte += gemischter_zuschlag(rechnung)
    if rechnung.projekt_id:
        regie = offene_regiepositionen(rechnung.projekt).count()
        if regie:
            texte.append(f'Regieleistungen ohne Rechnung: {regie}')
    texte += erweiterungen.schlusshinweise(rechnung)
    texte += abschlagshinweise(rechnung)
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
    return warnungen_zuerst(texte)


def _abschlagsstaende(rechnung: Beleg) -> list[Abschlagsstand]:
    abgesetzt: dict[Beleg, Decimal] = {}
    for p in (rechnung.positionen
              .filter(abgesetzte_position__isnull=False)
              .select_related('abgesetzte_position__beleg')):
        abschlag = p.abgesetzte_position.beleg
        abgesetzt[abschlag] = abgesetzt.get(
            abschlag, NULL) - positionssumme(menge=p.menge,
                                             einzelpreis=p.einzelpreis)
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
        abzuege=abzuege_nach_steuer(rechnung),
        zahlbetrag=zahlbetrag(rechnung, summen.brutto),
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

    if betrag != pruefung.zahlbetrag:
        raise PruefungNichtBestaetigt(
            f'Rechnungsbetrag {euro(pruefung.zahlbetrag)} prüfen und '
            f'bestätigen.')
    if pruefung.fehlbetrag and fehlbetrag != pruefung.fehlbetrag:
        raise PruefungNichtBestaetigt(
            f'Fehlbetrag {euro(pruefung.fehlbetrag)} zum Auftrag prüfen und '
            f'bestätigen.')


def _vermerk(pruefung: Schlusspruefung) -> str:
    from ..formate import euro

    zeilen = [f'Betrag {euro(pruefung.zahlbetrag)} brutto bestätigt.']
    if pruefung.fehlbetrag:
        zeilen.append(f'{euro(pruefung.fehlbetrag)} netto unter dem Auftrag '
                      f'bestätigt.')
    return '\n'.join([*zeilen, *pruefung.hinweise])
