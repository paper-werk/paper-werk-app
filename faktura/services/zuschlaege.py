"""Titel und Zuschläge auf Grundlage der Positionsnummer.

**Bezug über die Nummer.** Ein Titel "01" fasst alle Zeilen zusammen, deren
Nummer mit "01." beginnt, entsprechend der Gliederung eines
Leistungsverzeichnisses. Ein Zuschlag bezieht sich auf Präfixe: leer auf
alle Leistungen, "01" auf den Titel 01, "01.0020" auf genau diese Position,
"10, 20" auf beide. Eine zusätzlich zu pflegende Zuordnung entfällt.

**Basis eines Zuschlags** (R-180) sind die Positionsnetti (R-001) der
bezogenen Leistungen, ohne optionale (R-178), ohne Abzugszeilen, nie ein
anderer Zuschlag. Der Betrag ist Basis mal Satz durch 100, auf den Cent
gerundet, als Einzelpreis bei Menge 1, damit Summen, SQL und E-Rechnung
ihn ohne Sonderfall verarbeiten.

**Mit dem Satz 0** hat ein Zuschlag einen festen Betrag, der nicht
nachgerechnet wird: der Betrag eines Zuschlags aus Abschlägen in der
(Teil-)Schlussrechnung (``abschlaege._zuschlaege_aus_abschlaegen``). Wie jeder
Zuschlag zählt er nicht zur Basis eines anderen.

**Ein optionaler Zuschlag** ("Samstag 50 %") hat den Betrag 0 und im PDF
nur Satz und Bezug, weil der Anteil der Basis erst bei der Abrechnung
feststeht. Wie jede Option wird er nicht automatisch in die Rechnung
übernommen; ``optionale_zuschlaege`` zeigt die offenen in der
Rechnungsmaske.

**Die Titelsumme** (R-181) ist nur Anzeige im PDF: die Positionsnetti aller
Leistungen und Zuschläge des Titels, ohne optionale. Sie geht in keine
Belegsumme, weil die Positionen dort bereits zählen.
"""

from dataclasses import dataclass
from decimal import Decimal

from core import rechnen
from core.optimistic_locking import version_erhoehen

from ..models import Beleg, Belegposition, BelegStatus, BelegTyp, Zeilenart
from .summen import positionssumme


def bezugsnummern(auf: str) -> list[str]:
    """Die Nummern aus „Zuschlag auf“, durch Komma getrennt."""
    return [n for teil in auf.split(',') if (n := teil.strip())]


def gehoert_zu(nummer: str, auf: str) -> bool:
    """Ob die Positionsnummer unter eine der Nummern in ``auf`` fällt:
    dieselbe oder eine, die mit ihr und einem Punkt beginnt. "01" trifft
    "01.0010", nicht "010"; leer trifft alle."""
    nummern = bezugsnummern(auf)
    return not nummern or any(
        nummer == n or nummer.startswith(n + '.') for n in nummern)


def bezug_auf(ziele, uebrige) -> str:
    """„Zuschlag auf“, das alle ``ziele`` trifft und keine der ``uebrige``n
    Nummern; ein Titel, wo er genügt."""
    nummern = []
    for ziel in ziele:
        teile = ziel.split('.')
        for i in range(1, len(teile) + 1):
            nummer = '.'.join(teile[:i])
            if not any(gehoert_zu(u, nummer) for u in uebrige):
                break
        nummern.append(nummer)
    return ', '.join(dict.fromkeys(nummern))


def zuschlaege_auf_fremdem_auftrag(rechnung: Beleg) -> list[Belegposition]:
    """Zuschläge der Rechnung, die auch auf Positionen eines Auftrags rechnen,
    der diesen Zuschlag nicht vorsieht; für den Hinweis in der Maske.

    ``zuschlaege_ergaenzen`` begrenzt sie auf ihren Auftrag; hier bleiben die
    von Hand geänderten und die aus Entwürfen von vorher.
    """
    positionen = list(Belegposition.objects.filter(beleg=rechnung)
                      .select_related('auftragsposition'))
    bezogen = [p for p in positionen
               if p.zeilenart == Zeilenart.LEISTUNG and not p.ist_abzug
               and p.auftragsposition_id]
    auftraege = {p.auftragsposition.beleg_id for p in bezogen}
    if len(auftraege) < 2:
        return []
    vereinbart = list(Belegposition.objects.filter(
        beleg_id__in=auftraege, zeilenart=Zeilenart.ZUSCHLAG))

    def vorgesehen(zuschlag, position) -> bool:
        return any(
            v.beleg_id == position.auftragsposition.beleg_id
            and v.bezeichnung.strip().casefold()
            == zuschlag.bezeichnung.strip().casefold()
            and v.zuschlag_prozent == zuschlag.zuschlag_prozent
            and gehoert_zu(position.auftragsposition.position, v.zuschlag_auf)
            for v in vereinbart)

    namen = {v.bezeichnung.strip().casefold() for v in vereinbart}
    return [z for z in positionen
            if z.zeilenart == Zeilenart.ZUSCHLAG and not z.optional
            and z.zuschlag_prozent and z.bezeichnung.strip().casefold() in namen
            and any(gehoert_zu(p.position, z.zuschlag_auf)
                    and not vorgesehen(z, p) for p in bezogen)]


def zuschlaege_mit_luecken(rechnung: Beleg
                          ) -> list[tuple[Belegposition, list[str]]]:
    """Zuschläge, die nicht auf alle Leistungen rechnen, für die ihr Auftrag
    sie vorsieht, mit den Nummern dieser Leistungen; für den Hinweis in der
    Maske."""
    positionen = list(Belegposition.objects.filter(beleg=rechnung)
                      .select_related('auftragsposition'))
    bezogen = [p for p in positionen
               if p.zeilenart == Zeilenart.LEISTUNG and not p.ist_abzug
               and p.auftragsposition_id]
    zeilen = [p for p in positionen
              if p.zeilenart == Zeilenart.ZUSCHLAG and not p.ist_abzug]
    luecken: dict[int, tuple[Belegposition, list[str]]] = {}
    for z in Belegposition.objects.filter(
            beleg__in={p.auftragsposition.beleg_id for p in bezogen},
            zeilenart=Zeilenart.ZUSCHLAG, optional=False):
        name = z.bezeichnung.strip().casefold()
        ziele = [p.position for p in bezogen
                 if p.auftragsposition.beleg_id == z.beleg_id
                 and gehoert_zu(p.auftragsposition.position, z.zuschlag_auf)]
        eigene = [q for q in zeilen
                  if q.bezeichnung.strip().casefold() == name
                  and any(gehoert_zu(n, q.zuschlag_auf) for n in ziele)]
        fehlend = [n for n in ziele
                   if not any(gehoert_zu(n, q.zuschlag_auf) for q in eigene)]
        if eigene and fehlend:
            luecken.setdefault(eigene[0].pk, (eigene[0], []))[1].extend(fehlend)
    return list(luecken.values())


def zuschlaege_mit_anderem_steuersatz(positionen) -> list[Belegposition]:
    """Zuschläge auf Leistungen mit einem anderen Steuersatz als dem eigenen,
    ohne optionale. Die Steuer dieser Leistungen bliebe unverändert."""
    positionen = list(positionen)
    leistungen = [p for p in positionen
                  if p.zeilenart == Zeilenart.LEISTUNG and not p.ist_abzug
                  and not p.optional]
    return [z for z in positionen
            if z.zeilenart == Zeilenart.ZUSCHLAG and not z.ist_abzug
            and not z.optional and z.zuschlag_prozent
            and any(p.steuersatz != z.steuersatz
                    and gehoert_zu(p.position, z.zuschlag_auf)
                    for p in leistungen)]


def _netto(position: Belegposition) -> Decimal:
    return positionssumme(menge=position.menge,
                          einzelpreis=position.einzelpreis)


def zuschlagsbasis(positionen, auf: str) -> Decimal:
    """Basis eines Zuschlags mit diesem "auf" (R-180)."""
    return sum(
        (_netto(p) for p in positionen
         if p.zeilenart == Zeilenart.LEISTUNG and not p.optional
         and not p.ist_abzug and gehoert_zu(p.position, auf)),
        Decimal('0.00'))


def ohne_bezug(positionen) -> list[Belegposition]:
    """Zuschläge, deren "auf" keine Leistung trifft, auch keine optionale.
    Ihr Betrag wäre ohne Meldung 0,00, meist wegen eines Tippfehlers in der
    Nummer."""
    positionen = list(positionen)
    leistungen = [p.position for p in positionen
                  if p.zeilenart == Zeilenart.LEISTUNG and not p.ist_abzug]
    return [p for p in positionen
            if p.zeilenart == Zeilenart.ZUSCHLAG
            and not any(gehoert_zu(n, p.zuschlag_auf) for n in leistungen)]


def bezugsfehler(zuschlag: Belegposition) -> str:
    if zuschlag.zuschlag_auf:
        return (f'Keine Leistung mit der Nummer {zuschlag.zuschlag_auf} '
                f'oder darunter; der Zuschlag ergäbe 0,00.')
    return 'Der Beleg hat keine Leistung, auf die der Zuschlag rechnet.'


def zuschlagsbetrag(basis: Decimal, prozent: Decimal) -> Decimal:
    return rechnen.auf_cent(basis * prozent / Decimal('100'))


#: Belegarten, deren Zuschläge neu berechnet werden. Ohne Storno, weil es
#: die Beträge der Rechnung einschließlich Zuschlag spiegelt.
NACHZURECHNEN = (BelegTyp.ANGEBOT, BelegTyp.AUFTRAG, BelegTyp.RECHNUNG,
                 BelegTyp.GUTSCHRIFT)


def zuschlaege_nachrechnen(beleg: Beleg) -> list[Belegposition]:
    """Setzt den Betrag jedes Zuschlags auf Basis mal Satz, nur im Entwurf,
    danach Umlage nach Steuer und Einbehalt (``abzuege_nachrechnen``).
    Gibt die geänderten Zuschlagszeilen zurück; idempotent.

    Aufgerufen beim Speichern des Formulars, beim Anlegen per Service, beim
    Kopieren und vor dem Festschreiben, weil jede Änderung einer Position
    den Zuschlag ändern kann.
    """
    from .abzuege import abzuege_nachrechnen

    geaendert = _zuschlaege_nachrechnen(beleg)
    abzuege_nachrechnen(beleg)
    return geaendert


def _zuschlaege_nachrechnen(beleg: Beleg) -> list[Belegposition]:
    if beleg.status != BelegStatus.ENTWURF or beleg.typ not in NACHZURECHNEN:
        return []
    # Die meisten Belege haben keinen Zuschlag; dann genügt eine Abfrage,
    # ohne alle Positionen bei jeder neuen Zeile zu laden.
    if not beleg.positionen.filter(zeilenart=Zeilenart.ZUSCHLAG).exists():
        return []
    # Über den Manager, weil ``beleg.positionen.all()`` aus dem Formular
    # einen Prefetch-Cache vom Stand vor dem Speichern liefert.
    positionen = list(Belegposition.objects.filter(beleg=beleg))
    geaendert = []
    for zuschlag in positionen:
        if zuschlag.zeilenart != Zeilenart.ZUSCHLAG or (
                zuschlag.zuschlag_prozent == 0 and not zuschlag.optional):
            continue
        betrag = Decimal('0.00') if zuschlag.optional else zuschlagsbetrag(
            zuschlagsbasis(positionen, zuschlag.zuschlag_auf),
            zuschlag.zuschlag_prozent or Decimal('0'))
        if zuschlag.einzelpreis != betrag or zuschlag.menge != 1:
            # update(), weil der Betrag berechnet ist und save() nichts
            # prüft, was sich hier ändert.
            Belegposition.objects.filter(pk=zuschlag.pk).update(
                einzelpreis=betrag, menge=Decimal('1'))
            zuschlag.einzelpreis = betrag
            zuschlag.menge = Decimal('1')
            geaendert.append(zuschlag)
    if geaendert:
        version_erhoehen(Beleg, beleg.pk)
    return geaendert


@dataclass(frozen=True)
class Titelsumme:
    titel: Belegposition
    netto: Decimal

    @property
    def text(self) -> str:
        return f'Summe Titel {self.titel.position} {self.titel.bezeichnung}'


def titelsummen(positionen) -> dict[int, list[Titelsumme]]:
    """Je Position die Titelsummen, die nach ihr stehen (nach der letzten
    Zeile des Titels, innere Titel zuerst). Schlüssel ist der Index in
    ``positionen`` (Reihenfolge des Belegs). Ein Titel ohne Unterpositionen
    erhält keine Summe (R-181)."""
    positionen = list(positionen)
    nach: dict[int, list[Titelsumme]] = {}
    for titel in positionen:
        if titel.zeilenart != Zeilenart.TITEL or not titel.position:
            continue
        zugehoerig = [
            (i, p) for i, p in enumerate(positionen)
            if p is not titel and not p.ist_abzug
            and p.position.startswith(titel.position + '.')]
        if not zugehoerig:
            continue
        netto = sum(
            (_netto(p) for _, p in zugehoerig
             if p.zeilenart in (Zeilenart.LEISTUNG, Zeilenart.ZUSCHLAG)
             and not p.optional),
            Decimal('0.00'))
        letzte = max(i for i, _ in zugehoerig)
        nach.setdefault(letzte, []).append(Titelsumme(titel, netto))
    for liste in nach.values():
        # Innerer Titel zuerst: "01.02" vor "01".
        liste.sort(key=lambda s: -len(s.titel.position))
    return nach


@dataclass(frozen=True)
class Zusammenstellungszeile:
    nummer: str
    text: str
    netto: Decimal
    ist_titel: bool = False


@dataclass(frozen=True)
class Zusammenstellung:
    zeilen: list[Zusammenstellungszeile]

    @property
    def hat_titel(self) -> bool:
        return any(z.ist_titel for z in self.zeilen)

    @property
    def netto(self) -> Decimal:
        return sum((z.netto for z in self.zeilen), Decimal('0.00'))


WEITERE_POSITIONEN = 'Weitere Positionen'


def zusammenstellung(positionen) -> Zusammenstellung:
    """Zeilen der Zusammenstellung (R-198), in der Reihenfolge des Belegs:
    je Titel der obersten Ebene seine Titelsumme (R-181); Leistungen unter
    keinem solchen Titel als eine Zeile "Weitere Positionen" an der Stelle
    der ersten; Zuschläge unter keinem Titel je als eigene Zeile. Ohne
    optionale und ohne Abzugszeilen; die Zeilen ergeben zusammen das Netto
    des Belegs (R-002).

    Oberste Ebene heißt: unter keinem anderen Titel, unabhängig von der
    Anzahl der Punkte in der Nummer."""
    positionen = list(positionen)
    titel = [p for p in positionen
             if p.zeilenart == Zeilenart.TITEL and p.position]
    oberste = [
        t for t in titel
        if not any(o is not t and t.position.startswith(o.position + '.')
                   for o in titel)]
    oberste_ids = {id(t) for t in oberste}
    # Über die Identität, weil die kumulierte Abschlagsrechnung Zeilen ohne
    # Primärschlüssel liefert.
    summen = {id(s.titel): s.netto
              for liste in titelsummen(positionen).values() for s in liste}

    def unter_titel(p) -> bool:
        return any(p.position.startswith(t.position + '.') for t in oberste)

    zeilen: list[Zusammenstellungszeile | None] = []
    weitere_an: int | None = None
    weitere = Decimal('0.00')
    for p in positionen:
        if p.ist_abzug:
            continue
        if id(p) in oberste_ids:
            if id(p) in summen:
                zeilen.append(Zusammenstellungszeile(
                    p.position, p.bezeichnung, summen[id(p)],
                    ist_titel=True))
            continue
        if p.optional or unter_titel(p):
            continue
        if p.zeilenart == Zeilenart.ZUSCHLAG:
            zeilen.append(Zusammenstellungszeile(
                p.position, p.bezeichnung, _netto(p)))
        elif p.zeilenart == Zeilenart.LEISTUNG:
            if weitere_an is None:
                weitere_an = len(zeilen)
                zeilen.append(None)
            weitere += _netto(p)
    if weitere_an is not None:
        zeilen[weitere_an] = Zusammenstellungszeile(
            '', WEITERE_POSITIONEN, weitere)
    return Zusammenstellung(zeilen)


RECHENWEG_TOLERANZ = Decimal('0.05')


def zuschlagsbeschreibung(zuschlag: Belegposition, positionen) -> str:
    """Rechenweg unter der Bezeichnung im PDF ("3 % auf 9.500,00"), damit
    der Betrag nachvollziehbar ist. Optional ohne Basis: "50 % auf
    Pos. 3.1". Leer bei festem Betrag (Satz 0)."""
    from ..formate import geld, prozent

    if not zuschlag.zuschlag_prozent:
        return ''

    satz = prozent(zuschlag.zuschlag_prozent or Decimal('0'))
    worauf = ''
    if zuschlag.zuschlag_auf:
        titel = next((p for p in positionen
                      if p.zeilenart == Zeilenart.TITEL
                      and p.position == zuschlag.zuschlag_auf), None)
        worauf = (f'Titel {zuschlag.zuschlag_auf}' if titel
                  else f'Pos. {zuschlag.zuschlag_auf}')
    if zuschlag.optional:
        return f'{satz} auf {worauf or "alle Leistungen"}'
    basis = zuschlagsbasis(positionen, zuschlag.zuschlag_auf)
    # Kumuliert ist der Betrag die Summe der einzelnen Abschläge. Passt er
    # nicht zur Basis, wäre "5 % auf …" eine falsche Rechnung; Rundung je
    # Abschlag bleibt innerhalb der Toleranz.
    erwartet = zuschlagsbetrag(basis, zuschlag.zuschlag_prozent or Decimal('0'))
    if abs(erwartet - zuschlag.einzelpreis) > RECHENWEG_TOLERANZ:
        return f'{satz} auf {worauf or "alle Leistungen"}'
    return f'{satz} auf {geld(basis)}' + (f' ({worauf})' if worauf else '')


def optionale_zuschlaege(rechnung: Beleg) -> list[Belegposition]:
    """Optionale Zuschläge der zugrunde liegenden Aufträge, die die Rechnung
    noch nicht enthält, für den Hinweis in der Maske.

    Zugrunde liegende Aufträge: der Vorgänger, der Auftrag der Abnahme, die
    Aufträge der Positionsbezüge, die festgeschriebenen des Projekts und
    jeweils ihre Nachträge. Ein Zuschlag gilt als enthalten, wenn die
    Rechnung einen mit gleicher Bezeichnung hat."""
    from django.db.models import Q

    kennungen = {rechnung.vorgaenger_id,
                 rechnung.abnahme.auftrag_id if rechnung.abnahme_id else None,
                 *rechnung.positionen.exclude(auftragsposition=None)
                 .values_list('auftragsposition__beleg_id', flat=True)}
    kennungen.discard(None)
    bedingung = Q(pk__in=kennungen) | Q(nachtrag_zu__in=kennungen)
    if rechnung.projekt_id:
        bedingung |= Q(projekt=rechnung.projekt_id)
    auftraege = Beleg.objects.filter(
        bedingung, typ=BelegTyp.AUFTRAG, status=BelegStatus.FESTGESCHRIEBEN)

    vorhanden = {p.bezeichnung.strip().casefold()
                 for p in rechnung.positionen.filter(
                     zeilenart=Zeilenart.ZUSCHLAG)}
    return [p for p in Belegposition.objects
            .filter(beleg__in=auftraege, zeilenart=Zeilenart.ZUSCHLAG,
                    optional=True)
            .select_related('beleg').order_by('beleg__nummer', 'sortierung')
            if p.bezeichnung.strip().casefold() not in vorhanden]
