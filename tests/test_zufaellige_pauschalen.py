"""Zufällige Abläufe mit pauschalen Abschlägen und einer Schlussrechnung, in
die der Benutzer die Leistung einträgt, ohne Auftragsposition wie in der
Maske.

Der Benutzer versucht auch, was die Leistung zweimal berechnete: Rechnung aus
dem Auftrag neben Abschlägen oder nach der Schlussrechnung, Teilabnahme und
Abschlag nach der Schlussrechnung. Auf Hinweise verzichtet er auf den Beleg.
Am Ende hat der Kunde genau die beauftragte Leistung bezahlt; stimmt das
nicht, fehlte eine Sperre oder ein Hinweis.
"""

from dataclasses import dataclass, field
from decimal import Decimal as D

import pytest
from django.db import transaction

from faktura import services
from faktura.models import (
    Abnahme,
    Abnahmeart,
    Beleg,
    Belegposition,
    BelegStatus,
    BelegTyp,
    Rechnungsart,
    Zeilenart,
)
from faktura.services.abschlaege import (
    von_hand_abgesetzt,
    weitere_auftraege,
)
from tests.ablaeufe import (
    STARTWERTE,
    TAG,
    Befund,
    Spiel,
    Welt,
    cent,
    entwurf_loeschen,
    neu_schreiben,
    neues_projekt,
)
from tests.test_zufaellige_ablaeufe import zahlen

pytestmark = pytest.mark.django_db


@dataclass
class Pauschalwelt(Welt):
    #: Auftragspositionen, alle zu leisten wie beauftragt.
    vertrag: list = field(default_factory=list)
    #: In Schlussrechnungen eingetragene Auftragspositionen, je Rechnung.
    eingetragen: dict = field(default_factory=dict)
    #: Trägt die Leistung mit „Leistung aus dem Auftrag“ ein, sonst von Hand.
    mit_knopf: bool = False

    def beschreibung(self):
        return [f'Auftrag {p.beleg_id} Pos. {p.position}: {p.menge} '
                f'{p.einheit} x {p.einzelpreis}' for p in self.vertrag]

    def festschreiben(self, beleg, **felder):
        """Mit Blick auf die Hinweise der Versandseite. Gehört ein Abschlag
        zu einem anderen laufenden Auftrag, geht die Rechnung hinaus."""
        if hinweise := services.rechnungshinweise(beleg):
            vorgaenger = beleg.vorgaenger
            while vorgaenger and vorgaenger.typ == BelegTyp.RECHNUNG:
                vorgaenger = vorgaenger.vorgaenger
            if (beleg.rechnungsart == Rechnungsart.ABSCHLAG
                    or vorgaenger is None
                    or not weitere_auftraege(vorgaenger)):
                raise services.FalscherStatus(f'Hinweis beachtet: {hinweise}')
        return super().festschreiben(beleg, **felder)

    def fertig(self):
        """Endgültig berechnete Auftragspositionen, auch in Entwürfen."""
        fertig = {pk for rechnung, pks in self.eingetragen.items()
                  if self._gilt(rechnung) for pk in pks}
        return fertig | set(Belegposition.objects.filter(
            beleg__projekt=self.projekt, beleg__typ=BelegTyp.RECHNUNG,
            beleg__rechnungsart__in=Rechnungsart.endgueltige(),
            ist_abzug=False, auftragsposition__isnull=False).exclude(
            beleg__status=BelegStatus.STORNIERT)
            .values_list('auftragsposition', flat=True))

    def _gilt(self, rechnung):
        """Auch als Neufassung."""
        beleg = Beleg.objects.filter(pk=rechnung).first()
        while beleg is not None and beleg.status == BelegStatus.STORNIERT:
            beleg = beleg.nachfolger.filter(typ=BelegTyp.RECHNUNG).first()
        return beleg is not None

    def offen(self):
        fertig = self.fertig()
        return [p for p in self.vertrag if p.pk not in fertig]


def _wert(positionen):
    return sum((cent(p.menge * p.einzelpreis) for p in positionen), D('0'))


def _versuchen(w, z, beleg):
    """Schreibt fest oder löscht den abgelehnten Entwurf, manchmal bleibt er
    liegen."""
    if z.random() < 0.2:
        return f'bleibt Entwurf {beleg.pk}'
    try:
        with transaction.atomic():
            w.festschreiben(beleg)
        return f'{beleg.rechnungsart} {beleg.pk} festgeschrieben'
    except SPIEL.abgelehnt as fehler:
        text = f'{beleg.rechnungsart} {beleg.pk} gelöscht: {fehler}'
        beleg.delete()
        return text


def abschlag(w, z):
    """Pauschal oder auf eine Auftragsposition."""
    grund = w.offen() or w.vertrag
    beleg = services.beleg_anlegen(
        projekt=w.projekt, typ=BelegTyp.RECHNUNG,
        rechnungsart=Rechnungsart.ABSCHLAG, leistungsdatum=TAG,
        leistungsdatum_bis=TAG)
    bezug = z.choice(grund) if z.random() < 0.25 else None
    basis = cent(bezug.menge * bezug.einzelpreis) if bezug else _wert(grund)
    services.position_hinzufuegen(
        beleg=beleg, bezeichnung=bezug.bezeichnung if bezug else 'Abschlag',
        menge=D('1'), einheit='LS', steuersatz='19.00',
        einzelpreis=cent(basis * z.randint(1, 5) / 10),
        auftragsposition=bezug)
    return _versuchen(w, z, beleg)


def rechnung_aus_auftrag(w, z):
    auftrag = z.choice(sorted({p.beleg_id for p in w.vertrag}))
    beleg = services.beleg_umwandeln(beleg_id=auftrag,
                                     neuer_typ=BelegTyp.RECHNUNG)
    beleg.leistungsdatum = TAG
    beleg.save()
    return _versuchen(w, z, beleg)


def teilabnahme(w, z):
    vertrag = z.choice(w.vertrag)
    if vertrag.teilabnahmen.exists():
        return 'schon abgenommen'
    haupt = vertrag.beleg.nachtrag_zu or vertrag.beleg
    abnahme = Abnahme.objects.create(
        auftrag=haupt, art=Abnahmeart.TEIL, abgenommen_am=TAG)
    abnahme.positionen.add(vertrag)
    text = _versuchen(w, z, services.rechnung_aus_abnahme(
        abnahme_id=abnahme.pk))
    if not abnahme.rechnungen.exists():
        abnahme.delete()
    return f'{vertrag.beleg_id}/{vertrag.position}: {text}'


def _schluss(w, haupt):
    """Schlussrechnung aus der Gesamtabnahme, die offene Leistung von Hand
    eingetragen."""
    offen = [p for p in w.offen()
             if haupt.pk in (p.beleg_id, p.beleg.nachtrag_zu_id)]
    abnahme, _ = Abnahme.objects.get_or_create(
        auftrag=haupt, art=Abnahmeart.GESAMT,
        defaults={'abgenommen_am': TAG})
    beleg = services.rechnung_aus_abnahme(abnahme_id=abnahme.pk)
    vorhanden = {p.auftragsposition_id: p for p in beleg.positionen.filter(
        ist_abzug=False, zeilenart=Zeilenart.LEISTUNG)}
    w.eingetragen[beleg.pk] = set()
    if w.mit_knopf:
        _aus_auftrag(w, beleg, {p.pk: p.menge for p in offen})
        return beleg
    for p in offen:
        if zeile := vorhanden.get(p.pk):
            zeile.menge = p.menge
            zeile.save()
            continue
        services.position_hinzufuegen(
            beleg=beleg, bezeichnung=p.bezeichnung, menge=p.menge,
            einheit=p.einheit, einzelpreis=p.einzelpreis, steuersatz='19.00')
        w.eingetragen[beleg.pk].add(p.pk)
    return beleg


def _aus_auftrag(w, beleg, gewollt):
    """„Leistung aus dem Auftrag“: alle noch fehlenden Mengen."""
    offene = services.offene_auftragspositionen(beleg)
    mengen = {o.position.pk: o.offen for o in offene
              if o.position.pk in gewollt}
    if mengen:
        services.auftragsleistung_uebernehmen(
            beleg_id=beleg.pk, mengen=mengen,
            stand=services.auftragsleistung_stand(offene))
    hier = {p.auftragsposition_id: p.menge for p in beleg.positionen.filter(
        ist_abzug=False, auftragsposition__isnull=False)}
    in_teilabnahme = {
        p.auftragsposition_id for p in Belegposition.objects.filter(
            beleg__in=w.feste(Rechnungsart.ABSCHLAG),
            auftragsposition__teilabnahmen__isnull=False,
            absetzungen=None)}
    for pk, menge in gewollt.items():
        if pk in in_teilabnahme and pk not in hier:
            # Die Teilschlussrechnung muss den Abschlag absetzen.
            if not services.schluss_pruefen(beleg).sperren:
                raise Befund(f'Position {pk} fehlt ohne Sperre')
            return
        if hier.get(pk) != menge:
            raise Befund(f'Position {pk}: {hier.get(pk)} statt {menge}')
    if not any(w.eingetragen.values()) and not w.entwuerfe(
            Rechnungsart.NORMAL):
        if posten := services.schluss_pruefen(beleg).vergleich.fehlend:
            raise Befund(f'Fehlbetrag gemeldet: {posten}')


def schlussrechnung(w, z):
    haupt = z.choice(list(Beleg.objects.filter(
        projekt=w.projekt, typ=BelegTyp.AUFTRAG, nachtrag_zu=None)
        .order_by('pk')))
    return _versuchen(w, z, _schluss(w, haupt))


def entwurf_festschreiben(w, z):
    entwuerfe = w.entwuerfe()
    if not entwuerfe:
        return 'kein Entwurf'
    beleg = z.choice(entwuerfe)
    if beleg.rechnungsart != Rechnungsart.NORMAL:
        w.festschreiben(beleg)
        return str(beleg.pk)
    return _versuchen(w, z, beleg)


def nachtrag(w, z):
    """Auch nach der Schlussrechnung."""
    if len({p.beleg_id for p in w.vertrag}) > 3:
        return 'nicht mehr'
    haupt = z.choice(w.vertrag).beleg
    haupt = haupt.nachtrag_zu or haupt
    beleg = services.nachtrag_anlegen(beleg_id=haupt.pk)
    _fuellen(w, z, beleg)
    return f'{beleg.pk} zu {haupt.pk}'


def _abgesetzt(beleg):
    if beleg.rechnungsart in (Rechnungsart.SCHLUSS, Rechnungsart.TEILSCHLUSS):
        services.abschlaege_absetzen(beleg_id=beleg.pk)


def abschliessen(w, z):
    for beleg in w.entwuerfe():
        try:
            with transaction.atomic():
                _abgesetzt(beleg)
                w.festschreiben(beleg)
            w.protokoll.append(f'  fest: {beleg.rechnungsart} {beleg.pk}')
        except SPIEL.abgelehnt as fehler:
            w.protokoll.append(f'  gelöscht: {beleg.rechnungsart}, {fehler}')
            beleg.delete()
    # Ohne Rechnung hielten sie die Schlussrechnung auf.
    for abnahme in Abnahme.objects.filter(auftrag__projekt=w.projekt,
                                          art=Abnahmeart.TEIL):
        if abnahme.ist_abgerechnet:
            continue
        if not abnahme.rechnungen.exists():
            abnahme.delete()
        elif any(p.offene_menge for p in abnahme.positionen.all()):
            _teilabnahme_abrechnen(w, abnahme)
    for haupt in Beleg.objects.filter(
            projekt=w.projekt, typ=BelegTyp.AUFTRAG, nachtrag_zu=None
            ).order_by('pk'):
        _abrechnen(w, haupt)
    w.alles_bezahlen()
    von_hand = von_hand_abgesetzt(w.projekt.pk)
    if uebrig := [b for b in w.feste(Rechnungsart.ABSCHLAG)
                  if services.abgerechnet_in(b) is None
                  and b.nummer not in von_hand]:
        # Alle Leistung ist über Teilschluss- oder gewöhnliche Rechnungen
        # berechnet; den Abschlag bekommt der Kunde zurück.
        w.protokoll.append(f'  übrig: {uebrig}')
        raise Befund(f'Abschläge nirgends abgesetzt: {uebrig}')
    w.pruefen()
    w.bezahlt_pruefen(_wert(w.vertrag), summanden=len(w.vertrag))


def _teilabnahme_abrechnen(w, abnahme):
    """Teilabnahme mit stornierter Rechnung; sie lässt sich nicht löschen."""
    beleg = services.rechnung_aus_abnahme(abnahme_id=abnahme.pk)
    try:
        with transaction.atomic():
            w.festschreiben(beleg)
    except services.RechnungWiderspruechlich as fehler:
        w.protokoll.append(f'  umgestellt: {fehler}')
        beleg.delete()
        if 'Gesamtabnahme' in str(fehler):
            abnahme.auftrag.abnahmen.filter(
                art=Abnahmeart.GESAMT, rechnungen=None).delete()
            abnahme.art = Abnahmeart.GESAMT
            abnahme.full_clean()
            abnahme.save()
            abnahme.positionen.clear()


def _abrechnen(w, haupt):
    """Die übrige Leistung eines Hauptauftrags: Schlussrechnung, sonst auf
    dem Weg, den die Meldung nennt."""
    offen = [p for p in w.offen()
             if haupt.pk in (p.beleg_id, p.beleg.nachtrag_zu_id)]
    schluss = services.schlussrechnung_zu(haupt)
    if schluss is None:
        if offen or not _abschlaege_abgesetzt(w):
            beleg = _schluss(w, haupt)
            if beleg.positionen.filter(ist_abzug=False).exists():
                w.festschreiben(beleg)
                w.protokoll.append(f'  Schlussrechnung {beleg.pk}')
            else:
                beleg.delete()
        return
    for p in offen:
        if p.beleg_id != haupt.pk and p.beleg.erstellt_am > \
                schluss.festgeschrieben_am:
            continue
        # In der Schlussrechnung vergessen: gewöhnliche Rechnung von Hand.
        beleg = services.beleg_anlegen(
            projekt=w.projekt, typ=BelegTyp.RECHNUNG, leistungsdatum=TAG)
        services.position_hinzufuegen(
            beleg=beleg, bezeichnung=p.bezeichnung, menge=p.menge,
            einheit=p.einheit, einzelpreis=p.einzelpreis, steuersatz='19.00')
        w.eingetragen[beleg.pk] = {p.pk}
        if all(services.schlussrechnung_zu(q.beleg) for q in w.offen()):
            # Keine Schlussrechnung folgt mehr; der Hinweis nennt den
            # Abschlag, der Benutzer zieht ihn hier ab.
            for ab in w.feste(Rechnungsart.ABSCHLAG):
                if ab.nummer in von_hand_abgesetzt(w.projekt.pk) \
                        or services.abgerechnet_in(ab):
                    continue
                # Ohne den gekürzten Teil; den fordert diese Rechnung.
                summen = services.belegsummen(ab)
                gekuerzt = sum((z.kuerzung for z in
                                ab.zahlungszuordnungen.all()), D('0'))
                services.position_hinzufuegen(
                    beleg=beleg, bezeichnung=f'abzüglich {ab.nummer}',
                    menge=D('1'), einheit='LS', steuersatz='19.00',
                    einzelpreis=-cent(summen.netto
                                      * (1 - gekuerzt / summen.brutto)))
        # Trotz Hinweis auf die Schlussrechnung: Deren Meldung nennt diesen Weg.
        Welt.festschreiben(w, beleg)
        w.protokoll.append(f'  von Hand {beleg.pk}')
    offen = [p for p in w.offen()
             if haupt.pk in (p.beleg_id, p.beleg.nachtrag_zu_id)]
    for nachtrag_ in sorted({p.beleg for p in offen}, key=lambda b: b.pk):
        if all(p.beleg_id != nachtrag_.pk for p in w.offen()):
            # Mit seinem Abschlag in der Schlussrechnung des vorigen.
            continue
        try:
            with transaction.atomic():
                beleg = services.beleg_umwandeln(
                    beleg_id=nachtrag_.pk, neuer_typ=BelegTyp.RECHNUNG)
                beleg.leistungsdatum = TAG
                beleg.save()
                w.festschreiben(beleg)
            w.protokoll.append(f'  Rechnung zu Nachtrag {nachtrag_.pk}')
        except SPIEL.abgelehnt as fehler:
            w.protokoll.append(f'  Folgeauftrag {nachtrag_.pk}: {fehler}')
            w.inhalt.pop(nachtrag_.pk, None)
            services.beleg_wiedereroeffnen(beleg_id=nachtrag_.pk)
            folge = Beleg.objects.get(pk=nachtrag_.pk)
            folge.nachtrag_zu = None
            folge.full_clean()
            folge.save()
            folge = w.festschreiben(folge)
            for p in w.vertrag:
                p.beleg.refresh_from_db()
            w.festschreiben(_schluss(w, folge))


def _abschlaege_abgesetzt(w):
    return all(services.abgerechnet_in(b) is not None
               for b in w.feste(Rechnungsart.ABSCHLAG))


def _fuellen(w, z, beleg):
    for i in range(z.randint(1, 3)):
        pauschal = z.random() < 0.6
        services.position_hinzufuegen(
            beleg=beleg, position=str(10 * (i + 1)),
            bezeichnung=f'Leistung {beleg.pk}-{i + 1}',
            einheit='LS' if pauschal else 'HUR',
            menge=D('1') if pauschal else D(z.randint(4, 200)) / 4,
            einzelpreis=(D(z.randint(500, 20000)) if pauschal
                         else D(z.randint(3000, 15000)) / 100),
            steuersatz='19.00')
    beleg = w.festschreiben(beleg)
    w.vertrag += Belegposition.objects.filter(
        beleg=beleg).select_related('beleg')


def _welt(z):
    w = Pauschalwelt(neues_projekt())
    w.mit_knopf = z.random() < 0.5
    for _ in range(z.choice([1, 1, 2])):
        _fuellen(w, z, services.beleg_anlegen(
            projekt=w.projekt, typ=BelegTyp.AUFTRAG))
    return w


SPIEL = Spiel(_welt, {
    abschlag: 8, zahlen: 5, rechnung_aus_auftrag: 3, teilabnahme: 2,
    schlussrechnung: 2, entwurf_festschreiben: 3, entwurf_loeschen: 1,
    neu_schreiben: 2, nachtrag: 1,
}, abschliessen)


@pytest.mark.parametrize('startwert', STARTWERTE)
def test_ablauf(startwert):
    SPIEL.pruefen(startwert)
