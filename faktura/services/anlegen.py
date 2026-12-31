"""Belege anlegen, mit Stammdaten füllen, kopieren und umwandeln.

Die Stammdaten werden einmal beim Anlegen kopiert; danach ist der Beleg
von ihnen unabhängig.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal

from django.db import transaction

from core import erweiterungen
from core.optimistic_locking import version_erhoehen

from ..models import (
    Adressverwendung,
    Beleg,
    Belegposition,
    BelegStatus,
    BelegTyp,
    Kontakt,
    Projekt,
    Rechnungsart,
    Zeilenart,
)
from ..models import einheit as einheit_tabelle
from ..positionsnummer import naechste_nummern
from .fehler import (
    EntwurfVorhanden,
    FalscherStatus,
    MengeFehlt,
    ProjektFehlt,
    UngueltigerBetrag,
)
from .kalkulation import kalkulationen_kopieren
from .zuschlaege import (
    bezug_auf,
    bezugsnummern,
    gehoert_zu,
    zuschlaege_nachrechnen,
)


def anschriftgeber(beleg: Beleg) -> Kontakt | None:
    """Kunde, aus dem die Anschrift des Belegs stammt: der Kunde selbst oder
    der des Projekts, sonst None (Anschrift von Hand).

    Einzige Implementierung, weil verstreute
    ``beleg.kunde or beleg.projekt.kunde`` voneinander abwichen.
    """
    if beleg.kunde_id:
        return beleg.kunde
    if beleg.projekt_id:
        return beleg.projekt.kunde
    return None


def offener_abrechnungsentwurf(projekt_id, ausser: int | None = None
                               ) -> Beleg | None:
    """Ältester Entwurf einer Abschlags-, Teilschluss- oder Schlussrechnung
    des Projekts; ``ausser`` ist die ID eines Belegs, der nicht zählt."""
    if not projekt_id:
        return None
    return (Beleg.objects
            .filter(projekt=projekt_id, typ=BelegTyp.RECHNUNG,
                    rechnungsart__in=Rechnungsart.gegen_auftrag(),
                    status=BelegStatus.ENTWURF)
            .exclude(pk=ausser).order_by('pk').first())


def pruefe_nacheinander(projekt_id, rechnungsart: str,
                        ausser: int | None = None) -> None:
    """Je Projekt höchstens ein Entwurf einer Rechnung gegen den Auftrag.

    Abschlags- und Schlussrechnung bauen aufeinander auf. Ein Abschlag, der
    erst nach dem Anlegen der Schlussrechnung festgeschrieben wird, wäre dort
    nicht abgesetzt und würde doppelt gefordert. Je Projekt, weil der Auftrag
    nur an den Positionen steht und dort fehlen kann.
    """
    if rechnungsart not in Rechnungsart.gegen_auftrag():
        return
    if not projekt_id:
        raise ProjektFehlt()
    entwurf = offener_abrechnungsentwurf(projekt_id, ausser)
    if entwurf is not None:
        raise EntwurfVorhanden(entwurf)


@transaction.atomic
def beleg_anlegen(
    *, kunde: Kontakt | None = None, projekt: Projekt | None = None, typ: str,
    betreff: str = '', **felder
) -> Beleg:
    """Legt einen Entwurf an und kopiert die Stammdaten hinein.

    Kunde oder Projekt oder keins (dann Anschrift von Hand). Eine Rechnung
    ohne Art wird eine gewöhnliche.
    """
    if typ == BelegTyp.RECHNUNG:
        felder.setdefault('rechnungsart', Rechnungsart.NORMAL)
        pruefe_nacheinander(projekt.pk if projekt else None,
                            felder['rechnungsart'])

    beleg = Beleg(
        kunde=kunde,
        projekt=projekt,
        typ=typ,
        status=BelegStatus.ENTWURF,
        betreff=betreff,
        **felder,
    )
    beleg.full_clean(exclude=['nummer'], validate_unique=False)

    quelle = anschriftgeber(beleg)
    if quelle is not None:
        stammdaten_uebernehmen(beleg=beleg, kunde=quelle)
    beleg.save()
    return beleg


#: Anschrift je Belegart; alle übrigen Belegarten erhalten die
#: Rechnungsanschrift.
VERWENDUNG_JE_BELEGART = {
    BelegTyp.ANGEBOT: Adressverwendung.POST,
    BelegTyp.AUFTRAG: Adressverwendung.POST,
    BelegTyp.LIEFERSCHEIN: Adressverwendung.LIEFERUNG,
    BelegTyp.REGIEBERICHT: Adressverwendung.POST,
}

#: Erlaubte Umwandlungen je Belegart. Aus einem Lieferschein entsteht keine
#: Rechnung, weil er keine Preise hat; sie kommt aus dem Auftrag.
UMWANDLUNGEN = {
    BelegTyp.ANGEBOT: (BelegTyp.AUFTRAG, BelegTyp.LIEFERSCHEIN,
                       BelegTyp.RECHNUNG),
    BelegTyp.AUFTRAG: (BelegTyp.LIEFERSCHEIN, BelegTyp.RECHNUNG),
    BelegTyp.RECHNUNG: (BelegTyp.LIEFERSCHEIN,),
}

#: Belegarten, die durch Umwandeln entstehen.
ZIELE_DER_UMWANDLUNG = tuple(dict.fromkeys(
    ziel for ziele in UMWANDLUNGEN.values() for ziel in ziele))


def umwandelbar(beleg: Beleg, neuer_typ: str) -> bool:
    """Ob die Belegart in ``neuer_typ`` umgewandelt werden kann, ohne Prüfung
    des Status. Ein Abschlag nicht, weil er eine Anzahlung ist und keine
    Lieferung abrechnet."""
    if (beleg.typ == BelegTyp.RECHNUNG
            and beleg.rechnungsart not in Rechnungsart.endgueltige()):
        return False
    return neuer_typ in UMWANDLUNGEN.get(beleg.typ, ())


def verwendung_fuer(typ: str) -> str:
    return VERWENDUNG_JE_BELEGART.get(typ, Adressverwendung.RECHNUNG)


def stammdatenwerte(kunde: Kontakt, typ: str = BelegTyp.RECHNUNG) -> dict:
    """Werte des Kunden für einen neuen Beleg, nach Feldname am Beleg.

    Einzige Liste dafür: Service, Übernahme im Admin und der JSON-Endpunkt
    für JavaScript lesen sie. Eine explizite Zuordnung, weil Feldnamen
    abweichen (``kaeuferreferenz`` wird ``leitweg_id``).

    Die Anschrift folgt der Belegart (``VERWENDUNG_JE_BELEGART``), als
    Freitext und strukturiert, weil zwei verschiedene Anschriften auf einem
    Beleg der Widerspruch wären, vor dem ``empfaenger_abweichungen`` warnt.
    Fehlt die passende Anschrift, gilt die Standardanschrift. Der
    Hauptansprechpartner wird
    als Verweis und "z. Hd."-Zeile übernommen, seine E-Mail hat Vorrang.
    """
    person = kunde.standardansprechpartner
    verwendung = verwendung_fuer(typ)
    anschrift = kunde.beleganschrift(verwendung)
    return {
        'empfaenger': kunde.anschriftfeld_fuer(person, verwendung),
        'ansprechpartner': person,
        'empfaenger_name': kunde.empfaengername(verwendung),
        'empfaenger_strasse': anschrift.strasse if anschrift else '',
        'empfaenger_plz': anschrift.plz if anschrift else '',
        'empfaenger_ort': anschrift.ort if anschrift else '',
        'empfaenger_land': anschrift.land if anschrift else 'DE',
        'empfaenger_ust_id': kunde.ust_id,
        'empfaenger_email': (person.email if person and person.email
                             else kunde.email),
        'zahlungsziel_tage': kunde.zahlungsziel_tage,
        'leitweg_id': kunde.kaeuferreferenz,
        'steuerfall': kunde.steuerfall,
    }


def stammdaten_uebernehmen(
    *, beleg: Beleg, kunde: Kontakt, ausser: Iterable[str] = ()
) -> None:
    """Kopiert Anschrift und Konditionen des Kunden in den Beleg, auch für
    Belege aus dem Formular des Admins.

    ``ausser`` enthält die vom Benutzer geänderten Felder
    (``form.changed_data``), die erhalten bleiben. Eine Regel "nur leere
    Felder" wurde verworfen, weil Felder mit Default (Zahlungsziel 14, Land
    'DE') nie leer sind und das Zahlungsziel des Kunden nie übernommen
    würde.

    Ändert nur die Instanz; der Aufrufer speichert.
    """
    angefasst = set(ausser)
    for name, wert in stammdatenwerte(kunde, beleg.typ).items():
        if name in angefasst:
            continue
        setattr(beleg, name, wert)


#: Strukturierte Anschriftsfelder mit ihrer Bezeichnung in der Meldung.
#: Ohne Land, weil "DE" im Anschriftfeld eines Inlandsbelegs fehlt.
ANSCHRIFTSFELDER = [
    ('empfaenger_name', 'Name'),
    ('empfaenger_strasse', 'Straße'),
    ('empfaenger_plz', 'PLZ'),
    ('empfaenger_ort', 'Ort'),
]


def _vergleichsform(text: str) -> str:
    """Normalisiert auf Kleinschreibung und einfache Leerzeichen."""
    return ' '.join(text.split()).casefold()


def empfaenger_abweichungen(beleg: Beleg) -> list[str]:
    """Vergleicht die strukturierte Anschrift (XML) mit dem freien
    Empfängerfeld (PDF).

    Beide sollen dieselbe Anschrift enthalten; erzwungen wird es nicht. Die
    Regel ist bewusst einfach: Jede gefüllte strukturierte Angabe muss im
    freien Text vorkommen, Zusätze im Text sind erlaubt. Ändert nichts und
    liefert nur Befunde, leer, wenn alles passt.
    """
    # Ein leeres Empfängerfeld gehört zu einem unfertigen Entwurf; das
    # Festschreiben meldet es.
    if not beleg.empfaenger.strip():
        return []

    text = _vergleichsform(beleg.empfaenger)
    befunde = []

    for feldname, bezeichnung in ANSCHRIFTSFELDER:
        wert = (getattr(beleg, feldname) or '').strip()
        if not wert:
            continue
        if _vergleichsform(wert) not in text:
            befunde.append(f'{bezeichnung} "{wert}" steht nicht im Empfängerfeld')

    # Ohne strukturierte Anschrift zerlegt facturx.py den Freitext
    # heuristisch, was nur bei gewöhnlichen deutschen Anschriften
    # zuverlässig ist.
    if not (beleg.empfaenger_name or '').strip():
        befunde.append('für die E-Rechnung fehlt der Name')

    return befunde


def freie_nummer(beleg: Beleg, weitere: Iterable[str] = ()) -> str | int:
    """Nächste Positionsnummer hinter denen des Belegs und ``weitere``: reine
    Ziffern in 10er-Schritten, sonst nach ``naechste_nummern``."""
    vergeben = [*beleg.positionen.values_list('position', flat=True), *weitere]
    if all(n.isdigit() for n in vergeben):
        return max((int(n) for n in vergeben), default=0) + 10
    (nummer,) = naechste_nummern(vergeben, 1)
    return nummer


def position_hinzufuegen(
    *, beleg: Beleg, bezeichnung: str, menge: Decimal | None,
    einzelpreis: Decimal | None = None, steuersatz: str = '',
    einheit: str = einheit_tabelle.VORGABE,
    position: str | int | None = None,
    langtext: str = '', auftragsposition=None,
    ist_abzug: bool = False, leistung_von=None, leistung_bis=None,
    abgesetzte_position=None, ist_abschlagsrest: bool = False,
    optional: bool = False, zeilenart: str = Zeilenart.LEISTUNG,
    zuschlag_prozent: Decimal | None = None, zuschlag_auf: str = '',
    fremdschluessel: str = '', lieferant=None,
) -> Belegposition:
    """Fügt eine Position an. Ohne Nummer bei ganzen Zahlen die höchste plus
    10, damit Positionen dazwischen passen; sonst die nächste nach
    ``positionsnummer.naechste_nummern``.

    ``menge`` darf nur im Regiebericht ``None`` sein
    (``Belegposition.menge_fehlt``), sonst ``MengeFehlt``.

    ``einzelpreis`` und ``steuersatz`` sind an Wertbelegen Pflicht, sonst
    ``PreisFehlt``; an Belegarten ohne Preise werden sie nicht gespeichert.

    ``optional`` nur an Angebot und Auftrag. Die Menge wird hier nicht
    validiert; im Formular verlangt ``Belegposition.clean`` mindestens
    0,001, an einer optionalen Position und im Regiebericht auch 0.

    ``zeilenart``: Titel und Text ohne Menge und Preis, der Zuschlag mit
    ``zuschlag_prozent`` und ``zuschlag_auf``; sein Betrag wird berechnet,
    ``einzelpreis`` wird ignoriert. Jede neue Zeile berechnet die Zuschläge
    des Belegs neu."""
    if optional and beleg.typ not in BelegTyp.mit_optionen():
        raise UngueltigerBetrag(
            f'Optionale Positionen gibt es nur in Angebot und Auftrag, '
            f'nicht in {beleg.get_typ_display()}.')
    if position is None:
        position = freie_nummer(beleg)

    if menge is None and beleg.typ not in BelegTyp.mit_offener_menge():
        raise MengeFehlt(f'Position „{bezeichnung}“ braucht eine Menge.')

    neu = Belegposition.objects.create(
        beleg=beleg,
        position=position,
        bezeichnung=bezeichnung,
        langtext=langtext,
        menge=Decimal('0') if menge is None else menge,
        menge_fehlt=menge is None,
        einheit=einheit,
        einzelpreis=einzelpreis,
        steuersatz=steuersatz,
        fremdschluessel=fremdschluessel,
        lieferant=lieferant,
        auftragsposition=auftragsposition,
        ist_abzug=ist_abzug,
        leistung_von=leistung_von,
        leistung_bis=leistung_bis,
        abgesetzte_position=abgesetzte_position,
        ist_abschlagsrest=ist_abschlagsrest,
        optional=optional,
        zeilenart=zeilenart,
        zuschlag_prozent=zuschlag_prozent,
        zuschlag_auf=zuschlag_auf,
    )
    if zuschlaege_nachrechnen(beleg) and zeilenart == Zeilenart.ZUSCHLAG:
        neu.refresh_from_db()
    return neu


def _nummer_aus_auftrag(beleg: Beleg, auftragsposition) -> str | None:
    """Positionsnummer der Auftragsposition, damit die Rechnung die Ordnung
    des LV behält.

    ``None``, wenn es keine gibt oder sie auf ``beleg`` bereits vergeben
    ist; dann vergibt ``position_hinzufuegen`` die nächste freie. Wie bei
    der Abnahme.
    """
    if auftragsposition is None:
        return None
    if beleg.positionen.filter(position=auftragsposition.position).exists():
        return None
    return auftragsposition.position


def anfuegen_oder_kumulieren(beleg: Beleg, *, kumulierbar: bool, **felder
                             ) -> Belegposition:
    """Fügt eine Position an oder erhöht die vorhandene derselben
    Auftragsposition.

    Kumuliert wird zum Preis der Auftragsposition (``kumulierbar``), wenn
    der Beleg schon eine Leistungsposition zu ihr mit gleicher Einheit,
    gleichem Preis und Steuersatz hat: Menge addiert, Zeitraum erweitert. Sonst entstünde
    bei zweimaligem Übernehmen eine zweite Position mit fortlaufender
    Nummer, die nicht im Auftrag steht. Eine von Hand geänderte Position
    (Preis, Einheit, Satz) bleibt unberührt; dann wird angefügt.

    Gerundet wird je Übernahme: Zeit zweimal übernommen ergibt die Summe
    zweier gerundeter Mengen.
    """
    auftrag = felder['auftragsposition']
    if kumulierbar and auftrag is not None:
        vorhanden = (beleg.positionen
                     .filter(auftragsposition=auftrag,
                             zeilenart=Zeilenart.LEISTUNG,
                             ist_abzug=False, ist_abschlagsrest=False,
                             einheit=felder['einheit'],
                             einzelpreis=felder['einzelpreis'],
                             steuersatz=felder['steuersatz'])
                     .order_by('sortierung', 'pk').first())
        if vorhanden is not None:
            vorhanden.menge += felder['menge']
            tage_von = [t for t in (vorhanden.leistung_von,
                                    felder['leistung_von']) if t]
            tage_bis = [t for t in (vorhanden.leistung_bis,
                                    felder['leistung_bis']) if t]
            vorhanden.leistung_von = min(tage_von, default=None)
            vorhanden.leistung_bis = max(tage_bis, default=None)
            vorhanden.save(update_fields=['menge', 'leistung_von',
                                          'leistung_bis'])
            zuschlaege_nachrechnen(beleg)
            return vorhanden
    return position_hinzufuegen(
        beleg=beleg, position=_nummer_aus_auftrag(beleg, auftrag), **felder)


def titel_ergaenzen(beleg: Beleg) -> list[Belegposition]:
    """Legt die Titel der Aufträge an, unter denen Positionen des Belegs
    stehen, soweit der Beleg die Nummer noch nicht hat.

    Ein Titel gehört zu einer Position, wenn seine Nummer Präfix ihrer
    Nummer ist („2“ zu „2.20“, „01“ und „01.02“ zu „01.02.0010“), dieselbe
    Regel wie ``titelsummen``. Gesucht wird in den Aufträgen der
    Auftragspositionen. Ohne den Titel fehlten in einer Rechnung aus
    erbrachter Leistung Überschrift und Zwischensumme. Texte werden nicht
    übernommen, weil sie meist Vorbemerkungen des Auftrags sind.
    """
    positionen = list(beleg.positionen.select_related('auftragsposition'))
    vergeben = {p.position for p in positionen}
    auftraege = {p.auftragsposition.beleg_id for p in positionen
                 if p.auftragsposition_id and not p.ist_abzug}
    if not auftraege:
        return []

    titel = (Belegposition.objects
             .filter(beleg_id__in=auftraege, zeilenart=Zeilenart.TITEL)
             .exclude(position='')
             .order_by('beleg_id', 'sortierung'))
    angelegt = []
    for t in titel:
        if t.position in vergeben:
            continue
        if not any(p.position.startswith(t.position + '.')
                   for p in positionen
                   if p.auftragsposition_id and not p.ist_abzug):
            continue
        angelegt.append(position_hinzufuegen(
            beleg=beleg, position=t.position, bezeichnung=t.bezeichnung,
            langtext=t.langtext, zeilenart=Zeilenart.TITEL,
            menge=Decimal('0'), einzelpreis=Decimal('0'),
            steuersatz=t.steuersatz))
        vergeben.add(t.position)
    return angelegt


def zuschlaege_ergaenzen(beleg: Beleg) -> list[Belegposition]:
    """Legt die Zuschläge der Aufträge an („Nebenkosten 3 %“), die sich auf
    eine Position des Belegs mit Auftragsbezug beziehen, und die Umlage vom
    Netto des Projekts (``umlage_ergaenzen``).

    Bezug wie bei ``zuschlagsbasis``: „Zuschlag auf“ leer oder Präfixe der
    Positionsnummer. Enthält der Beleg Leistungen, für die der Zuschlag nicht
    vereinbart ist (anderer Auftrag, ohne Auftragsposition), stehen dort die
    Nummern der eigenen (``bezug_auf``), auch an einer vorhandenen Zeile.
    Übergangen werden optionale Zuschläge, die ``optionale_zuschlaege`` als
    Hinweis anbietet, und solche, die der Beleg für eine der bezogenen
    Positionen schon hat (``_zuschlagszeile``); dessen Betrag rechnet
    ``zuschlaege_nachrechnen`` auf die Positionen des Belegs neu. Die
    Positionsnummer des Auftrags bleibt, sofern frei.

    Die Umlage zuletzt, weil ein Zuschlag des Auftrags die Umlage unter
    anderer Bezeichnung enthalten kann und ``umlage_ergaenzen`` dann keine
    zweite Zeile anlegt.
    """
    from .abzuege import umlage_ergaenzen

    angelegt = auftragszuschlaege_ergaenzen(beleg)
    umlage = umlage_ergaenzen(beleg)
    if umlage is not None:
        angelegt.append(umlage)
    return angelegt


def auftragszuschlaege_ergaenzen(beleg: Beleg, *, nur_vorhandene: bool = False
                                 ) -> list[Belegposition]:
    """Der Teil von ``zuschlaege_ergaenzen`` ohne die Umlage;
    ``nur_vorhandene`` passt nur den Bezug vorhandener Zeilen an."""
    angelegt = []
    positionen = list(beleg.positionen.select_related('auftragsposition'))
    bezogen = [p for p in positionen
               if p.auftragsposition_id and not p.ist_abzug]
    auftraege = {p.auftragsposition.beleg_id for p in bezogen}
    if not auftraege:
        return angelegt

    leistungen = [p for p in positionen
                  if p.zeilenart == Zeilenart.LEISTUNG and not p.ist_abzug]
    vergeben = {p.position for p in positionen}
    zuschlaege = (Belegposition.objects
                  .filter(beleg_id__in=auftraege, zeilenart=Zeilenart.ZUSCHLAG,
                          optional=False)
                  .order_by('beleg_id', 'sortierung'))
    # Derselbe Zuschlag auf alles in mehreren Aufträgen ist eine Zeile.
    gleiche: dict[tuple, list[Belegposition]] = {}
    for z in zuschlaege:
        gleiche.setdefault(
            (z.pk,) if z.zuschlag_auf else
            (z.bezeichnung.strip().casefold(), z.zuschlag_prozent,
             z.steuersatz), []).append(z)
    zugeordnet = set()
    for z, *weitere in gleiche.values():
        ab = {z.beleg_id, *(w.beleg_id for w in weitere)}
        ziele = [p.position for p in bezogen
                 if p.auftragsposition.beleg_id in ab
                 and gehoert_zu(p.auftragsposition.position, z.zuschlag_auf)]
        if not ziele:
            continue
        if not z.zuschlag_auf and len(auftraege) == 1:
            # Eine Minderung ohne Auftragsposition, etwa eine Obergrenze,
            # kappt auch die Grundlage.
            ziele += [p.position for p in leistungen
                      if not p.auftragsposition_id and p.einzelpreis < 0]
        uebrige = [p.position for p in leistungen if p.position not in ziele]
        # Die Zeile mit dem Satz eines gleichnamigen gehört zu diesem.
        fremde_saetze = {
            w.zuschlag_prozent for w in zuschlaege
            if w.bezeichnung.strip().casefold()
            == z.bezeichnung.strip().casefold()} - {z.zuschlag_prozent}
        vorhanden = _zuschlagszeile(
            [p for p in positionen if p.pk not in zugeordnet
             and p.zuschlag_prozent not in fremde_saetze], z, ziele)
        if vorhanden is not None:
            zugeordnet.add(vorhanden.pk)
            _bezug_anpassen(vorhanden, leistungen, ziele, uebrige)
            continue
        if nur_vorhandene:
            continue
        auf = z.zuschlag_auf
        if (any(gehoert_zu(n, auf) for n in uebrige)
                or not all(gehoert_zu(n, auf) for n in ziele)):
            auf = bezug_auf(ziele, uebrige)
        angelegt.append(position_hinzufuegen(
            beleg=beleg,
            position=None if z.position in vergeben or not z.position
            else z.position,
            bezeichnung=z.bezeichnung, langtext=z.langtext,
            zeilenart=Zeilenart.ZUSCHLAG, menge=Decimal('1'),
            einheit=z.einheit, einzelpreis=Decimal('0.00'),
            steuersatz=z.steuersatz, zuschlag_prozent=z.zuschlag_prozent,
            zuschlag_auf=auf))
        vergeben.add(angelegt[-1].position)
    if angelegt or zugeordnet:
        # Auch, wenn sich nur der Bezug geändert hat.
        zuschlaege_nachrechnen(beleg)
    return angelegt


def _bezug_anpassen(zeile: Belegposition, leistungen, ziele, uebrige) -> None:
    """Nimmt Leistungen aus, für die der Zuschlag nicht vereinbart ist, und
    ergänzt später hinzugekommene. Fehlt eine, die es beim Anlegen der Zeile
    schon gab, hat der Benutzer eingegrenzt; das bleibt
    (``zuschlaege_mit_luecken``). Ebenso bleibt die Nummer einer anderen
    Leistung, die er dazugeschrieben hat: ``bezug_auf`` nennt keine."""
    auf = zeile.zuschlag_auf
    dazu = [n for n in uebrige if n in bezugsnummern(auf)]
    ziele = [*ziele, *dazu]
    uebrige = [n for n in uebrige if n not in dazu]
    fehlend = {n for n in ziele if not gehoert_zu(n, auf)}
    von_hand = any(p.position in fehlend and p.pk < zeile.pk
                   for p in leistungen)
    trifft_andere = any(gehoert_zu(n, auf) for n in uebrige)
    if not trifft_andere and (von_hand or not fehlend or not uebrige):
        return
    gemeint = [n for n in ziele if n not in fehlend] if von_hand else ziele
    zeile.zuschlag_auf = bezug_auf(gemeint, [
        p.position for p in leistungen if p.position not in gemeint])
    zeile.save(update_fields=['zuschlag_auf'])


def _zuschlagszeile(positionen, zuschlag: Belegposition, ziele
                    ) -> Belegposition | None:
    """Vorhandene Zeile zu diesem Zuschlag des Auftrags: gleiche Bezeichnung
    und Bezug auf eine seiner Leistungen, zuerst mit gleichem Satz."""
    name = zuschlag.bezeichnung.strip().casefold()
    zeilen = [p for p in positionen
              if p.zeilenart == Zeilenart.ZUSCHLAG and not p.ist_abzug
              and p.bezeichnung.strip().casefold() == name
              and any(gehoert_zu(n, p.zuschlag_auf) for n in ziele)]
    return min(zeilen, default=None, key=lambda p: (
        p.zuschlag_prozent != zuschlag.zuschlag_prozent, p.sortierung))


@transaction.atomic
def nachtrag_anlegen(*, beleg_id: int) -> Beleg:
    """Legt einen Nachtrag zu einem festgeschriebenen Hauptauftrag als
    leeren Entwurf an.

    Ohne Positionen, weil ein Nachtrag nur Zusätzliches enthält und eine
    Kopie die Auftragssumme verdoppelte. Zuordnung und Stammdaten wie bei
    jedem Beleg über ``beleg_anlegen``.
    """
    haupt = Beleg.objects.get(pk=beleg_id)

    if haupt.typ != BelegTyp.AUFTRAG:
        raise FalscherStatus(
            f'{haupt} ist kein Auftrag; ein Nachtrag gehört zu einem '
            f'Auftrag.'
        )
    if haupt.ist_nachtrag:
        raise FalscherStatus(
            f'{haupt} ist selbst ein Nachtrag. Nachträge zeigen alle auf '
            f'denselben Hauptauftrag; legen Sie den nächsten dort an.'
        )
    if haupt.status != BelegStatus.FESTGESCHRIEBEN:
        raise FalscherStatus(
            f'{haupt} ist noch ein Entwurf. Solange der Auftrag nicht steht, '
            f'wird er geändert und nicht nachgetragen.'
        )

    nummer = haupt.nachtraege.count() + 1
    nachtrag = beleg_anlegen(
        projekt=haupt.projekt,
        kunde=haupt.kunde if haupt.projekt_id is None else None,
        typ=BelegTyp.AUFTRAG,
        betreff=f'{nummer}. Nachtrag zu {haupt.nummer}',
    )
    nachtrag.nachtrag_zu = haupt
    nachtrag.save(update_fields=['nachtrag_zu'])
    return nachtrag


@dataclass(frozen=True)
class AndereAnschrift:
    """Abweichung des Empfängers eines Folgebelegs vom Kontakt."""

    herkunft: Beleg
    aktuell: str
    vorschlag: str
    #: Bezeichnung der Verwendung, etwa "Rechnungsanschrift".
    bezeichnung: str


def andere_anschrift(beleg: Beleg) -> AndereAnschrift | None:
    """Abweichung eines umgewandelten Entwurfs von der Anschrift, die der
    Kontakt für diese Belegart vorsieht, sonst None.

    Das Umwandeln kopiert den Empfänger unverändert. Ein automatischer
    Austausch ließe sich am Beleg nicht erkennen; deshalb nur Befund, die
    Übernahme löst der Benutzer aus (``anschrift_uebernehmen``).
    """
    if (beleg.status != BelegStatus.ENTWURF or not beleg.vorgaenger_id
            or beleg.typ not in ZIELE_DER_UMWANDLUNG
            or beleg.vorgaenger.typ == beleg.typ):
        return None
    kunde = anschriftgeber(beleg)
    if kunde is None:
        return None
    verwendung = verwendung_fuer(beleg.typ)
    if kunde.beleganschrift(verwendung) is None:
        return None
    vorschlag = kunde.anschriftfeld_fuer(beleg.ansprechpartner, verwendung)
    if _vergleichsform(beleg.empfaenger) == _vergleichsform(vorschlag):
        return None
    return AndereAnschrift(
        herkunft=beleg.vorgaenger, aktuell=beleg.empfaenger,
        vorschlag=vorschlag, bezeichnung=Adressverwendung(verwendung).label)


@transaction.atomic
def anschrift_uebernehmen(*, beleg_id: int) -> AndereAnschrift:
    """Ersetzt den Empfänger des Entwurfs durch die Anschrift laut Kontakt,
    Freitext und strukturierte Felder gemeinsam, damit PDF und XML
    übereinstimmen."""
    beleg = Beleg.objects.select_for_update().get(pk=beleg_id)
    abweichung = andere_anschrift(beleg)
    if abweichung is None:
        raise FalscherStatus(
            f'{beleg}: Die Anschrift weicht nicht vom Kontakt ab oder der '
            f'Beleg ist kein Entwurf mehr.')

    kunde = anschriftgeber(beleg)
    verwendung = verwendung_fuer(beleg.typ)
    anschrift = kunde.beleganschrift(verwendung)
    Beleg.objects.filter(pk=beleg.pk).update(
        empfaenger=abweichung.vorschlag,
        empfaenger_name=kunde.empfaengername(verwendung),
        empfaenger_strasse=anschrift.strasse,
        empfaenger_plz=anschrift.plz,
        empfaenger_ort=anschrift.ort,
        empfaenger_land=anschrift.land,
    )
    version_erhoehen(Beleg, beleg.pk)
    return abweichung


@transaction.atomic
def beleg_umwandeln(*, beleg_id: int, neuer_typ: str) -> Beleg:
    """Wandelt um (``UMWANDLUNGEN``): kopiert, ändert den Typ und setzt den
    Vorgänger. Row Lock, damit aus einem Angebot nicht zwei gleichzeitige
    Aufrufe je eine Rechnung erzeugen."""
    original = Beleg.objects.select_for_update().get(pk=beleg_id)

    if not umwandelbar(original, neuer_typ):
        raise FalscherStatus(
            f'Aus {original} entsteht kein Beleg der Art '
            f'"{BelegTyp(neuer_typ).label}".')

    if original.status != BelegStatus.FESTGESCHRIEBEN:
        raise FalscherStatus(
            f'Nur festgeschriebene Belege werden umgewandelt. {original} hat '
            f'den Status "{original.get_status_display()}".'
        )
    # Lokaler Import, weil abschlaege.py dieses Modul importiert.
    from .abschlaege import schlussrechnung_zu, ueber_schlussrechnung
    if (original.typ == BelegTyp.AUFTRAG and neuer_typ == BelegTyp.RECHNUNG
            and ueber_schlussrechnung(original)):
        if schluss := schlussrechnung_zu(original, mit_entwurf=True):
            raise FalscherStatus(
                f'Zu {original} gibt es {schluss} als Schlussrechnung.')
        haupt = original.nachtrag_zu
        if haupt and (schluss := schlussrechnung_zu(haupt)):
            from .vollstaendigkeit import FOLGEAUFTRAG
            raise FalscherStatus(
                f'Zu {original} gibt es Abschläge, {haupt} ist schon mit '
                f'{schluss} schlussgerechnet. {FOLGEAUFTRAG}')
        raise FalscherStatus(
            f'Zu {original} gibt es Abschläge oder Teilabnahmen. '
            f'Abrechnen mit einer Schlussrechnung aus der Abnahme.')

    if original.typ == BelegTyp.ANGEBOT and (folge := folgebeleg(original)):
        raise FalscherStatus(
            f'Aus {original} gibt es schon {folge}. Für einen weiteren '
            f'Auftrag das Angebot duplizieren.')

    kopie = _beleg_kopieren(
        original, typ=neuer_typ, vorgaenger=original,
        betreff=original.betreff,
        als_auftragsposition=(original.typ == BelegTyp.AUFTRAG
                              and neuer_typ == BelegTyp.RECHNUNG),
    )
    if neuer_typ == BelegTyp.RECHNUNG:
        from .abzuege import umlage_ergaenzen
        umlage_ergaenzen(kopie)
    if original.typ == BelegTyp.RECHNUNG:
        # Lieferdatum ist das Leistungsdatum der Rechnung, bei einem Zeitraum
        # dessen Ende. Kopf- und Fußtext sprechen von Rechnung und Zahlung.
        kopie.leistungsdatum = (original.steuerliches_leistungsdatum
                                or original.leistungsdatum_bis
                                or original.leistungsdatum)
        kopie.leistungsdatum_bis = None
        kopie.steuerliches_leistungsdatum = None
        kopie.kopftext = ''
        kopie.fusstext = ''
        kopie.save()
    return kopie


def folgebeleg(angebot: Beleg) -> Beleg | None:
    """Auftrag oder Rechnung aus dem Angebot, auch als Neufassung einer
    stornierten Rechnung, sonst ``None``."""
    offen = [angebot.pk]
    while offen:
        folgen = list(Beleg.objects.filter(
            vorgaenger__in=offen,
            typ__in=(BelegTyp.AUFTRAG, BelegTyp.RECHNUNG)).order_by('pk'))
        for folge in folgen:
            if folge.status != BelegStatus.STORNIERT:
                return folge
        offen = [f.pk for f in folgen]
    return None


def projektbindung(beleg: Beleg) -> str:
    """Warum der Beleg nicht in ein anderes Projekt kann, sonst leer.

    Abschläge werden über das Projekt gefunden. Zieht der Auftrag um, setzt
    seine Schlussrechnung die Abschläge des alten Projekts nicht ab; zieht
    eine Rechnung um, fehlt ihre Leistung im alten.
    """
    from .abschlaege import hat_abschlaege

    if not beleg.pk or not beleg.projekt_id:
        return ''
    if beleg.typ == BelegTyp.AUFTRAG:
        if hat_abschlaege(beleg) or Beleg.objects.filter(
                typ=BelegTyp.RECHNUNG,
                positionen__auftragsposition__beleg=beleg).exclude(
                status=BelegStatus.STORNIERT).exists():
            return 'Zu dem Auftrag gibt es Rechnungen.'
        if beleg.abnahmen.exists():
            return 'Zu dem Auftrag gibt es eine Abnahme.'
        for nachtrag in beleg.nachtraege.filter(projekt=beleg.projekt_id):
            if projektbindung(nachtrag):
                return f'Zu {nachtrag} gibt es Rechnungen oder eine Abnahme.'
    if beleg.typ == BelegTyp.RECHNUNG and (
            beleg.positionen.filter(auftragsposition__isnull=False).exists()
            or beleg.positionen.filter(regiepositionen__isnull=False).exists()
            or any(_hat_erfassung(p) or erweiterungen.hat_besonderen_bezug(p)
                   for p in beleg.positionen.all())):
        return ('Positionen gehören zu Auftrag oder Leistungen des '
                'bisherigen Projekts.')
    return ''


def _hat_erfassung(position: Belegposition) -> bool:
    """Über die Reverse Relation, weil faktura nicht von erfassung abhängt."""
    return Belegposition.objects.filter(
        pk=position.pk, erfassung__isnull=False).exists()


@dataclass(frozen=True)
class Duplikat:
    """Ergebnis von ``beleg_duplizieren`` mit den nicht übernommenen
    Positionen."""

    beleg: Beleg
    #: Nicht übernommene Positionen aus erfassten Leistungen.
    ausgelassen: int = 0
    #: Nummern übernommener Positionen, deren erfasste Zeilen das Original
    #: berechnet.
    erfasst: tuple[str, ...] = ()


#: Duplizierbare Belegarten. Ohne Schlussrechnung, weil ein Duplikat die
#: Abschläge ein zweites Mal absetzte.
DUPLIZIERBAR = {
    (BelegTyp.ANGEBOT, ''),
    (BelegTyp.RECHNUNG, Rechnungsart.NORMAL),
    (BelegTyp.RECHNUNG, Rechnungsart.ABSCHLAG),
}


@transaction.atomic
def beleg_duplizieren(*, beleg_id: int) -> Duplikat:
    """Neuer Beleg derselben Art mit Inhalt und Positionen als Entwurf. Nicht
    aus einer stornierten Rechnung: Ihre Fremdleistungen und Regiepositionen
    zeigen auf die Neufassung (``_leistungen_umhaengen``) und wären hier nicht
    mehr zu erkennen.

    Für ein weiteres Angebot an einen anderen Kunden, die Neuauflage eines
    alten oder die nächste Rechnung gleichen Inhalts. Die Nummer vergibt das
    Festschreiben.

    **Vorgänger** ist der Vorgänger des Originals, damit die Kopie neben dem
    Original steht: Eine Rechnung aus einem Auftrag bleibt in dessen Akte,
    ein Angebot ohne Vorgänger bleibt ohne. Ein Verweis auf das Original
    verhinderte über ``PROTECT`` dessen Löschung. Bei der Neufassung eines
    stornierten Abschlags der Vorgänger des ersten Abschlags, weil die Kopie
    sonst als weitere Neufassung dessen Abschlagsnummer trüge
    (``Beleg.abschlagsreihe``).

    **Bei Rechnungen:**

    * Positionen aus der **Leistungserfassung** werden aus einer
      festgeschriebenen Rechnung als gewöhnliche Positionen ohne Bezug zu den
      Zeiten übernommen, weil der Bezug an der Zeile liegt
      (``Erfassungszeile.abgerechnet_in``) und eine Zeile nur auf einer
      Rechnung abgerechnet ist. Aus einem Entwurf nicht: Wird er gelöscht,
      sind die Zeiten wieder offen und würden neben dem Duplikat ein zweites
      Mal berechnet.
    * Positionen aus **Fremdleistungen** und **Regieberichten** werden nicht
      übernommen, weil beide nur einmal berechnet werden.
    * Der Bezug zur **Auftragsposition** wird übernommen; beim
      Festschreiben prüft ``_pruefe_mengen``, ob mehr abgerechnet wird als
      beauftragt.
    """
    original = Beleg.objects.get(pk=beleg_id)
    if (original.typ, original.rechnungsart) not in DUPLIZIERBAR:
        raise FalscherStatus(
            f'{original} lässt sich nicht duplizieren; das geht bei '
            f'Angeboten, Rechnungen und Abschlagsrechnungen.'
        )
    if original.status == BelegStatus.STORNIERT:
        raise FalscherStatus(
            f'{original} ist storniert. Die Neufassung duplizieren.')
    pruefe_nacheinander(original.projekt_id, original.rechnungsart)

    positionen = list(original.positionen.all())
    uebernommen = [p for p in positionen
                   if not p.regiepositionen.exists()
                   and not erweiterungen.hat_besonderen_bezug(p)
                   and not (original.ist_entwurf
                            and _hat_erfassung(p))]

    vorgaenger = original.vorgaenger
    while (vorgaenger is not None
           and original.rechnungsart == Rechnungsart.ABSCHLAG
           and vorgaenger.typ == BelegTyp.RECHNUNG
           and vorgaenger.rechnungsart == Rechnungsart.ABSCHLAG):
        vorgaenger = vorgaenger.vorgaenger

    kopie = _beleg_kopieren(
        original, typ=original.typ, vorgaenger=vorgaenger,
        betreff=original.betreff,
        rechnungsart=original.rechnungsart or None,
        positionen=uebernommen,
        mit_auftragsbezug=True,
    )
    # Felder, die _beleg_kopieren für das Umwandeln auslässt, die beim
    # Duplikat aber übernommen werden, weil es an dieselbe Person geht.
    kopie.ansprechpartner = original.ansprechpartner
    kopie.empfaenger_email = original.empfaenger_email
    kopie.save(update_fields=['ansprechpartner', 'empfaenger_email'])
    return Duplikat(beleg=kopie,
                    ausgelassen=len(positionen) - len(uebernommen),
                    erfasst=tuple(p.position for p in uebernommen
                                  if _hat_erfassung(p)))


def _beleg_kopieren(
    original: Beleg, *, typ: str, vorgaenger: Beleg | None, betreff: str,
    vorzeichen: Decimal = Decimal('1'),
    rechnungsart: str | None = None,
    positionen: Iterable[Belegposition] | None = None,
    mit_auftragsbezug: bool = False,
    als_auftragsposition: bool = False,
) -> Beleg:
    """Entwurf mit Empfängerdaten und Positionen aus dem Original, ohne
    Rückgriff auf die aktuellen Stammdaten.

    Ohne Rechnungsart, weil sie von der Zielart abhängt: Ein Storno hat
    keine, eine Rechnung aus einem Angebot ist eine gewöhnliche.

    ``positionen``: nur diese Positionen. ``mit_auftragsbezug``: auch
    ``auftragsposition``, beim Duplizieren und bei der Neufassung.
    ``als_auftragsposition``: die Leistungen des Originals sind die
    Auftragspositionen der Kopie.

    **Optionale Positionen** nur in Belegarten mit optionalen Positionen
    (Angebot, Auftrag). Rechnung und Lieferschein enthalten nur Erbrachtes;
    eine abgerufene Option wird wie jede Leistung abgerechnet.

    **Belegarten ohne Preise** erhalten keine Zuschläge, Abzugs- und
    Restzeilen, weil diese nur einen Betrag enthalten, und an den übrigen
    Positionen weder Preis noch Steuersatz
    (``Belegposition.ohne_preis_nach_belegart``).
    """
    if positionen is None:
        positionen = original.positionen.all()
    if typ not in BelegTyp.mit_optionen():
        positionen = [p for p in positionen if not p.optional]
    if typ not in BelegTyp.wertbelege():
        positionen = [p for p in positionen
                      if p.zeilenart != Zeilenart.ZUSCHLAG
                      and not p.ist_abzug and not p.ist_abschlagsrest]
    if typ == BelegTyp.RECHNUNG and rechnungsart is None:
        rechnungsart = Rechnungsart.NORMAL

    kopie = Beleg.objects.create(
        kunde=original.kunde,
        projekt=original.projekt,
        typ=typ,
        rechnungsart=rechnungsart or '',
        status=BelegStatus.ENTWURF,
        vorgaenger=vorgaenger,
        betreff=betreff,
        empfaenger=original.empfaenger,
        empfaenger_name=original.empfaenger_name,
        empfaenger_strasse=original.empfaenger_strasse,
        empfaenger_plz=original.empfaenger_plz,
        empfaenger_ort=original.empfaenger_ort,
        empfaenger_land=original.empfaenger_land,
        empfaenger_ust_id=original.empfaenger_ust_id,
        zahlungsziel_tage=original.zahlungsziel_tage,
        kopftext=original.kopftext,
        fusstext=original.fusstext,
        leitweg_id=original.leitweg_id,
        bestellnummer=original.bestellnummer,
        steuerfall=original.steuerfall,
        leistungsdatum=original.leistungsdatum,
        leistungsdatum_bis=original.leistungsdatum_bis,
        # Leer bei Angebot und Auftrag; dann setzt save() einen Wert.
        steuerliches_leistungsdatum=original.steuerliches_leistungsdatum,
    )
    if typ == BelegTyp.STORNO:
        # Das Storno spiegelt die Abzüge nach der Steuer, wie die Positionen;
        # nachgerechnet wird es nicht. Jede andere Kopie rechnet sie im
        # Entwurf neu (``zuschlaege_nachrechnen`` unten).
        Beleg.objects.filter(pk=kopie.pk).update(
            umlage_nach_steuer=original.umlage_nach_steuer * vorzeichen,
            umlage_text=original.umlage_text,
            einbehalt=original.einbehalt * vorzeichen,
            einbehalt_text=original.einbehalt_text)
        kopie.refresh_from_db()

    kopien = [
        Belegposition(
            beleg=kopie,
            position=p.position,
            # Sortierschlüssel explizit, weil bulk_create kein save()
            # aufruft.
            sortierung=p.sortierung,
            bezeichnung=p.bezeichnung,
            langtext=p.langtext,
            menge=p.menge,
            einheit=p.einheit,
            # Beim Storno negativ, weil die Stornorechnung die Rechnung
            # aufhebt.
            einzelpreis=(None if p.einzelpreis is None
                         else p.einzelpreis * vorzeichen),
            steuersatz=p.steuersatz,
            # Der Fremdschlüssel für die Zuordnung von Fremdleistungen zur
            # Auftragsposition.
            fremdschluessel=p.fremdschluessel,
            lieferant_id=p.lieferant_id,
            ist_abzug=p.ist_abzug,
            # Auch im Storno, wo die Restzeile die der Rechnung aufhebt;
            # beide zählen nicht zum Umsatz (R-174).
            ist_abschlagsrest=p.ist_abschlagsrest,
            leistung_von=p.leistung_von,
            leistung_bis=p.leistung_bis,
            optional=p.optional,
            zeilenart=p.zeilenart,
            zuschlag_prozent=p.zuschlag_prozent,
            zuschlag_auf=p.zuschlag_auf,
            # Der Verweis der Absetzung nur in eine neue Rechnung
            # (Korrekturentwurf), die den Abschlag weiter absetzt. Ein Storno
            # spiegelt die Absetzung; mit Verweis zählte es selbst als
            # Absetzung.
            abgesetzte_position=(p.abgesetzte_position
                                 if typ == BelegTyp.RECHNUNG else None),
            # Im Storno ohne ``auftragsposition``, weil eine Stornoposition
            # eine positive Menge hat und sonst ein zweites Mal gegen das
            # Kontingent zählte. In jeder anderen Rechnung mit, sonst fehlt
            # sie im Kontingent und in der Schlussrechnung.
            auftragsposition=(
                p if als_auftragsposition
                and p.zeilenart == Zeilenart.LEISTUNG
                else p.auftragsposition if mit_auftragsbezug else None),
        )
        for p in positionen
    ]
    for position in kopien:
        position.ohne_preis_nach_belegart(typ)
    Belegposition.objects.bulk_create(kopien)
    # In der Rechnung bezieht sich der Zuschlag auf ihre Positionen, ohne
    # die nicht übernommenen optionalen.
    zuschlaege_nachrechnen(kopie)
    kalkulationen_kopieren(original, kopie)

    return kopie
