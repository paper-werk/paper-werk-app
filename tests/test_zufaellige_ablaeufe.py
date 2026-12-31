"""Zufällige Abfolgen von Abschlägen, Storno, Zahlungen und Schlussrechnung.

Die übrigen Tests prüfen einzelne Schritte und ausgewählte Abfolgen. Hier
erzeugt ein Zufallsgenerator die Abfolge; geprüft werden Invarianten, die
nach jeder gelten müssen:

* Ein festgeschriebener Beleg ändert seinen Inhalt nicht mehr.
* Eine Abschlagsposition ist höchstens einmal abgesetzt.
* Eine Rechnung und ihr Storno ergeben zusammen null.
* Der Ablauf lässt sich immer zu Ende führen: Reste berechnen, alles
  festschreiben, alles bezahlen.
* Am Ende hat der Kunde genau die geleistete Menge bezahlt, mit den
  Zuschlägen ihres Auftrags, Umlage und Steuer.
* Was die Schlussprüfung meldet, ist nach der Berichtigung behoben. In einer
  schlichten Ausgangslage meldet sie nichts.

Der Benutzer in diesen Abläufen kennt die geleistete Menge und berichtigt sie
in der Schlussrechnung (``_berichtigen``). Zuschläge ändert er nur für die
Umlage bei zwei Steuersätzen, die er selbst aufteilen muss.

Der Sollbetrag kommt aus Auftrag und Leistung und nicht aus ``services``.
Eine Ablehnung (``FakturaError``, ``ValidationError``) ist unterwegs
zulässig, beim Abschluss des Ablaufs ein Fehler. Umfang und Wiederholung
eines Befunds: ``ablaeufe.py``.
"""

from dataclasses import dataclass, field
from decimal import ROUND_DOWN
from decimal import Decimal as D

import pytest
from django.db import transaction

from faktura import services
from faktura.models import (
    Abnahme,
    Abnahmeart,
    Abzugsgrundlage,
    Beleg,
    Belegposition,
    BelegStatus,
    BelegTyp,
    Rechnungsart,
    Zahlungszuordnung,
    Zeilenart,
)
from tests import ablaeufe
from tests.ablaeufe import (
    CENT,
    LEBENDIG,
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

pytestmark = pytest.mark.django_db

SCHLUSSARTEN = (Rechnungsart.SCHLUSS, Rechnungsart.TEILSCHLUSS)
UMLAGE = 'Umlage'
ZUKAUF = 'Zukauf'


@dataclass
class Auftragswelt(Welt):
    #: Auftragspositionen (Leistungen) festgeschriebener Aufträge.
    vertrag: list = field(default_factory=list)
    #: Geleistete Menge je Auftragsposition, auch über dem Auftrag; bei
    #: einer Option die abgerufene.
    geleistet: dict = field(default_factory=dict)
    #: Zuschläge je Auftrag: (Bezeichnung, Prozent, auf).
    zuschlaege: dict = field(default_factory=dict)
    haupt: int = 0
    schlicht: bool = False
    #: Zuschlag aller Aufträge der schlichten Ausgangslage.
    gemeinsam: D = D('0')
    zwei_saetze: bool = False
    texte: list = field(default_factory=list)

    def beschreibung(self):
        p = self.projekt
        return [*self.texte,
                f'Umlage {p.umlage_prozent} {p.umlage_grundlage}, Einbehalt '
                f'{p.einbehalt_prozent} bis {p.einbehalt_grenze} '
                f'{p.einbehalt_grundlage}, schlicht {self.schlicht}']

    @property
    def umlage_netto(self):
        p = self.projekt
        return (p.umlage_prozent if p.umlage_prozent
                and p.umlage_grundlage == Abzugsgrundlage.NETTO else D('0'))

    def in_teilabnahme(self, position):
        return position.teilabnahmen.filter(art=Abnahmeart.TEIL).exists()

    def zeilen(self, position, *arten, status=LEBENDIG, ohne=None):
        """Leistungszeilen auf eine Auftragsposition."""
        return list(Belegposition.objects.filter(
            auftragsposition=position, beleg__typ=BelegTyp.RECHNUNG,
            beleg__rechnungsart__in=arten, beleg__status__in=status,
            ist_abzug=False, zeilenart=Zeilenart.LEISTUNG)
            .exclude(beleg=ohne))

    def endgueltig(self, position, status=LEBENDIG, ohne=None):
        """Menge auf Rechnungen, die Leistung endgültig abrechnen."""
        return sum((z.menge for z in self.zeilen(
            position, *Rechnungsart.endgueltige(), status=status,
            ohne=ohne)), D('0'))

    def freie_menge(self, position):
        """Was sich noch in Rechnung stellen lässt."""
        abschlaege = sum(
            (z.menge if z.einheit == position.einheit
             and z.einzelpreis == position.einzelpreis
             else z.menge * z.einzelpreis / position.einzelpreis
             for z in self.zeilen(position, Rechnungsart.ABSCHLAG)), D('0'))
        return (self.geleistet[position.pk] - self.endgueltig(position)
                - abschlaege)

    def festschreiben(self, beleg, **felder):
        """Mehr als beauftragt bestätigt der Benutzer nur, wenn so viel
        geleistet ist."""
        felder.setdefault('mengen_bestaetigt', all(
            self.endgueltig(p, status=(BelegStatus.FESTGESCHRIEBEN,),
                            ohne=beleg)
            + sum((z.menge for z in self.zeilen(
                p, *Rechnungsart.endgueltige()) if z.beleg_id == beleg.pk),
                D('0')) <= self.geleistet[p.pk] for p in self.vertrag))
        return super().festschreiben(beleg, **felder)

    def zuschlagssaetze(self, position):
        """(Bezeichnung, Prozent) der Zuschläge auf diese Leistung."""
        return [(name, prozent)
                for name, prozent, auf in self.zuschlaege[position.beleg_id]
                if not auf or auf == position.position]

    def soll_brutto(self):
        """Geleistete Mengen zum Preis des Auftrags mit Zuschlägen, Umlage
        und Steuer; Zuschläge stehen zu 19 % im Auftrag."""
        netto = {'19.00': D('0'), '7.00': D('0')}
        for p in self.vertrag:
            betrag = cent(self.geleistet[p.pk] * p.einzelpreis)
            netto[p.steuersatz] += betrag * (1 - self.umlage_netto / 100)
            for _, prozent in self.zuschlagssaetze(p):
                netto['19.00'] += betrag * prozent / 100
        brutto = sum((n * (1 + D(satz) / 100) for satz, n in netto.items()),
                     D('0'))
        projekt = self.projekt
        # Zukauf ohne Auftragsposition: Umlage ja, Zuschläge nein.
        brutto += sum((z.einzelpreis * z.menge for z in
                       Belegposition.objects.filter(
                           beleg__projekt=projekt, beleg__status__in=LEBENDIG,
                           beleg__rechnungsart=Rechnungsart.NORMAL,
                           bezeichnung=ZUKAUF)), D('0')) \
            * (1 - self.umlage_netto / 100) * D('1.19')
        if projekt.umlage_prozent and not self.umlage_netto:
            brutto *= 1 - projekt.umlage_prozent / 100
        return cent(brutto)

    def bezahlt(self):
        return sum((z.betrag + z.skonto for z in
                    Zahlungszuordnung.objects.filter(
                        beleg__projekt=self.projekt)), D('0')) + sum(
            (min(services.zahlbetrag(b), D('0'))
             for b in self.feste(*SCHLUSSARTEN)), self.guthaben)


# ── Schritte ─────────────────────────────────────────────────────────────


def _zeile(beleg, vertrag, menge, preis, einheit=None):
    services.position_hinzufuegen(
        beleg=beleg, bezeichnung=vertrag.bezeichnung, menge=menge,
        einheit=einheit or vertrag.einheit, einzelpreis=preis,
        steuersatz=vertrag.steuersatz, auftragsposition=vertrag)


def _menge(z, vertrag, frei):
    """Zufällige Menge bis ``frei``, an einer Pauschale die ganze."""
    if vertrag.einheit == 'LS':
        return D('1') if frei >= 1 else D('0')
    return min(frei, D(z.randint(1, 40)) / 4).quantize(D('0.01'), ROUND_DOWN)


def _offene_menge(w, z):
    """Zufällige Leistung und Menge, die noch abzurechnen ist."""
    vertrag = z.choice(w.vertrag)
    return vertrag, _menge(z, vertrag, w.freie_menge(vertrag))


def abschlag(w, z):
    """Abschlag mit ein bis zwei Zeilen: Menge zum Vertragspreis, Teilbetrag
    oder Anzahlung ohne Auftragsbezug, auch neben Leistungen."""
    if w.hat_schluss():
        return 'Schlussrechnung vorhanden'
    zeilen = []
    for vertrag in z.sample(
            w.vertrag, k=min(len(w.vertrag), z.randint(1, 2))):
        frei = w.freie_menge(vertrag)
        if frei <= 0:
            continue
        # Eine Option in Teilbeträgen ließe offen, wie viel abgerufen ist.
        if not vertrag.optional and (vertrag.einheit == 'LS'
                                     or z.random() < 0.3):
            preis = cent(frei * vertrag.einzelpreis * z.randint(1, 9) / 10)
            if preis > 0 and preis != vertrag.einzelpreis:
                zeilen.append((vertrag, D('1'), preis, 'LS'))
        elif (menge := _menge(z, vertrag, frei)) > 0:
            zeilen.append((vertrag, menge, vertrag.einzelpreis, None))
    anzahlung = z.random() < 0.15
    if not zeilen and not anzahlung:
        return 'nichts offen'
    beleg = services.beleg_anlegen(
        projekt=w.projekt, typ=BelegTyp.RECHNUNG,
        rechnungsart=Rechnungsart.ABSCHLAG, leistungsdatum=TAG,
        leistungsdatum_bis=TAG)
    for vertrag, menge, preis, einheit in zeilen:
        _zeile(beleg, vertrag, menge, preis, einheit)
    if anzahlung:
        services.position_hinzufuegen(
            beleg=beleg, bezeichnung='Anzahlung', menge=D('1'), einheit='LS',
            einzelpreis=D(z.randint(1, 5)), steuersatz='19.00')
    if z.random() < 0.7:
        services.zuschlaege_ergaenzen(beleg)
        _umlage_je_satz(w, beleg)
    if z.random() < 0.8:
        w.festschreiben(beleg)
    return (', '.join(f'{v.position}: {m} x {p}' for v, m, p, _ in zeilen)
            + (' mit Anzahlung' if anzahlung else ''))


def rechnung(w, z):
    """Gewöhnliche Rechnung von Hand über einen Teil einer Leistung, manchmal
    mit Zukauf davor oder danach."""
    if w.hat_schluss():
        return 'Schlussrechnung vorhanden'
    vertrag, menge = _offene_menge(w, z)
    if w.in_teilabnahme(vertrag):
        return 'in Teilabnahme'
    if menge <= 0:
        return 'nichts offen'
    beleg = services.beleg_anlegen(
        projekt=w.projekt, typ=BelegTyp.RECHNUNG, leistungsdatum=TAG)
    zukauf = z.choice([None, None, 'davor', 'danach'])
    if zukauf == 'davor':
        _zukauf(beleg, z)
    _zeile(beleg, vertrag, menge, vertrag.einzelpreis)
    services.zuschlaege_ergaenzen(beleg)
    if zukauf == 'danach':
        _zukauf(beleg, z)
        services.zuschlaege_ergaenzen(beleg)
    _umlage_je_satz(w, beleg)
    if z.random() < 0.8:
        w.festschreiben(beleg)
    return (f'{vertrag.position}: {menge}'
            + (f' mit Zukauf {zukauf}' if zukauf else ''))


def _zukauf(beleg, z):
    services.position_hinzufuegen(
        beleg=beleg, bezeichnung=ZUKAUF, menge=D('1'), einheit='LS',
        einzelpreis=D(z.randint(100, 5000)), steuersatz='19.00')


def rechnung_aus_auftrag(w, z):
    """„Rechnung erzeugen“ am Auftrag, auch neben Abschlägen; die Umlage wird
    ergänzt."""
    auftrag = z.choice(sorted({p.beleg_id for p in w.vertrag}))
    beleg = services.beleg_umwandeln(beleg_id=auftrag,
                                     neuer_typ=BelegTyp.RECHNUNG)
    beleg.leistungsdatum = TAG
    beleg.save()
    services.zuschlaege_ergaenzen(beleg)
    _umlage_je_satz(w, beleg)
    if z.random() < 0.5:
        w.festschreiben(beleg)
    return f'Auftrag {auftrag}: {beleg.pk}'


def teilabnahme(w, z):
    """Teilabnahme einer Leistung und ihre Teilschlussrechnung."""
    if w.hat_schluss():
        return 'Schlussrechnung vorhanden'
    vertrag = z.choice(w.vertrag)
    if w.in_teilabnahme(vertrag):
        return 'schon abgenommen'
    abnahme = Abnahme.objects.create(
        auftrag_id=w.haupt, art=Abnahmeart.TEIL, abgenommen_am=TAG)
    abnahme.positionen.add(vertrag)
    if z.random() < 0.7:
        beleg = services.rechnung_aus_abnahme(abnahme_id=abnahme.pk)
        if z.random() < 0.7:
            _berichtigen(w, beleg)
            w.festschreiben(beleg)
    return f'{vertrag.beleg_id}/{vertrag.position}'


def entwurf_festschreiben(w, z):
    entwuerfe = w.entwuerfe()
    if not entwuerfe:
        return 'kein Entwurf'
    beleg = z.choice(entwuerfe)
    if beleg.rechnungsart in SCHLUSSARTEN:
        _berichtigen(w, beleg)
    return str(w.festschreiben(beleg))


def zahlen(w, z):
    """Ganz, in Teilen, mit Skonto oder am Abschlag gekürzt."""
    offen = [(b, o) for b in w.feste()
             if (o := services.offener_betrag(b)) > 0]
    if not offen:
        return 'nichts offen'
    beleg, betrag = z.choice(offen)
    teil = cent(betrag * z.randint(1, 9) / 10)
    felder = {}
    art = z.random()
    if art < 0.5:
        teil = betrag
    elif art < 0.65:
        felder['skonto'] = cent(betrag * D('0.02'))
        teil = betrag - felder['skonto']
    elif art < 0.8 and beleg.rechnungsart == Rechnungsart.ABSCHLAG:
        felder['kuerzung'] = betrag - teil
    if teil <= 0:
        return 'zu klein'
    services.zahlung_verbuchen(beleg_id=beleg.pk, datum=TAG, betrag=teil,
                               stand=betrag, **felder)
    return f'{beleg.nummer}: {teil} von {betrag} {felder}'


def _zuordnungen(w):
    return list(Zahlungszuordnung.objects.filter(
        beleg__projekt=w.projekt).order_by('pk'))


def zahlung_loesen(w, z):
    zuordnungen = _zuordnungen(w)
    if not zuordnungen:
        return 'keine Zahlung'
    zuordnung = z.choice(zuordnungen)
    text = str(zuordnung)
    ablaeufe.zahlung_loesen(zuordnung)
    return text


def zahlung_aendern(w, z):
    """Betrag einer Zahlung und ihrer Zuordnung senken oder erhöhen."""
    zuordnungen = _zuordnungen(w)
    if not zuordnungen:
        return 'keine Zahlung'
    zuordnung = z.choice(zuordnungen)
    alt = zuordnung.betrag
    neu = max(cent(alt * z.choice([5, 8, 11, 15]) / 10), CENT)
    zahlung = zuordnung.zahlung
    zahlung.betrag = max(neu, alt)
    zahlung.save()
    zuordnung.betrag = neu
    zuordnung.full_clean()
    zuordnung.save()
    zahlung.betrag = neu
    zahlung.full_clean()
    zahlung.save()
    return f'{zuordnung.beleg.nummer}: {alt} auf {neu}'


def _schlussrechnung(w):
    beleg = services.beleg_anlegen(
        projekt=w.projekt, typ=BelegTyp.RECHNUNG,
        rechnungsart=Rechnungsart.SCHLUSS, leistungsdatum=TAG)
    services.abschlaege_absetzen(beleg_id=beleg.pk)
    return beleg


def _umlage_je_satz(w, beleg):
    """Ersetzt bei zwei Steuersätzen die Zuschlagszeilen durch je eine auf
    jede Leistung, mit den Sätzen ihres Auftrags und der Umlage. Der Hinweis
    in der Maske verlangt das vom Benutzer."""
    if not w.umlage_netto or len(set(beleg.positionen.filter(
            zeilenart=Zeilenart.LEISTUNG, ist_abzug=False)
            .values_list('steuersatz', flat=True))) < 2:
        return
    beleg.positionen.filter(zeilenart=Zeilenart.ZUSCHLAG,
                            ist_abzug=False).delete()
    for p in list(beleg.positionen.filter(
            zeilenart=Zeilenart.LEISTUNG, ist_abzug=False)):
        saetze = [(name, prozent, '19.00') for name, prozent in
                  (w.zuschlagssaetze(p.auftragsposition)
                   if p.auftragsposition_id else [])]
        if w.umlage_netto:
            saetze.append((UMLAGE, -w.umlage_netto, p.steuersatz))
        for name, prozent, satz in saetze:
            services.position_hinzufuegen(
                beleg=beleg, bezeichnung=name, menge=D('1'), einheit='',
                einzelpreis=D('0'), steuersatz=satz,
                zeilenart=Zeilenart.ZUSCHLAG, zuschlag_prozent=prozent,
                zuschlag_auf=p.position)
    services.zuschlaege_nachrechnen(beleg)


def _mengen_berichtigen(w, beleg):
    """Setzt je Leistung die geleistete Menge, soweit keine andere Rechnung
    sie abrechnet."""
    teil = (set(beleg.abnahme.positionen.values_list('pk', flat=True))
            if beleg.rechnungsart == Rechnungsart.TEILSCHLUSS else None)
    for p in w.vertrag:
        ausstehend = w.in_teilabnahme(p) and not p.teilabnahmen.filter(
            rechnungen__status=BelegStatus.FESTGESCHRIEBEN).exists()
        if (p.pk not in teil) if teil is not None else ausstehend:
            continue
        ziel = w.geleistet[p.pk] - w.endgueltig(p, ohne=beleg)
        zeilen = [q for q in w.zeilen(p, *SCHLUSSARTEN)
                  if q.beleg_id == beleg.pk]
        ist = sum((q.menge for q in zeilen), D('0'))
        if ziel == ist:
            continue
        # Die Zeile bleibt, damit „Zuschlag auf“ ihre Nummer weiter trifft.
        for q in zeilen[1 if ziel > 0 else 0:]:
            q.delete()
        if ziel > 0 and zeilen:
            zeilen[0].menge = ziel
            zeilen[0].save()
        elif ziel > 0:
            _zeile(beleg, p, ziel, p.einzelpreis)
    for zuschlag in services.ohne_bezug(Belegposition.objects.filter(
            beleg=beleg)):
        zuschlag.delete()


def _berichtigen(w, beleg):
    """Was der Benutzer in der Schlussrechnung ändert. Danach nennt die
    Schlussprüfung nichts mehr."""
    _mengen_berichtigen(w, beleg)
    services.zuschlaege_ergaenzen(beleg)
    services.zuschlaege_nachrechnen(beleg)
    _umlage_je_satz(w, beleg)
    # Zu Recht als fehlend genannt: Eine andere Rechnung im Entwurf oder eine
    # Teilabnahme ohne Rechnung rechnet die Leistung noch ab.
    woanders = [p.bezeichnung for p in w.vertrag
                if any(q.beleg.ist_entwurf for q in w.zeilen(
                    p, *Rechnungsart.endgueltige(), ohne=beleg))
                or (w.in_teilabnahme(p) and not p.teilabnahmen.filter(
                    rechnungen__status=BelegStatus.FESTGESCHRIEBEN).exists())]
    if Beleg.objects.filter(pk__in={p.beleg_id for p in w.vertrag},
                            status=BelegStatus.ENTWURF).exists():
        # Gesperrt, bis der Auftrag wieder festgeschrieben ist.
        return
    vergleich = services.schluss_pruefen(beleg).vergleich
    zuviel = [p for p in vergleich.zuviel
              if w.schlicht or p.text.startswith('Zuschläge')]
    # Eine Anzahlung neben Leistungen bestätigt der Benutzer.
    posten = [p for p in (*vergleich.fehlend, *zuviel)
              if not p.text.startswith('Anzahlung')
              and not any(name in p.text for name in woanders)]
    if posten:
        raise Befund(f'Schlussprüfung meldet: {posten}')


def schlussrechnung(w, z):
    if w.hat_schluss():
        return 'Schlussrechnung vorhanden'
    beleg = _schlussrechnung(w)
    if z.random() < 0.5:
        _berichtigen(w, beleg)
    return f'Entwurf {beleg.pk}'


def erneut_absetzen(w, z):
    """„Abschläge absetzen“ im vorhandenen Entwurf."""
    entwuerfe = w.entwuerfe(*SCHLUSSARTEN)
    if not entwuerfe:
        return 'kein Entwurf'
    beleg = z.choice(entwuerfe)
    services.abschlaege_absetzen(beleg_id=beleg.pk)
    return f'Entwurf {beleg.pk}'


def auftrag_oeffnen(w, z):
    """Bleibt manchmal offen."""
    auftrag = z.choice(sorted({p.beleg_id for p in w.vertrag}))
    services.beleg_wiedereroeffnen(beleg_id=auftrag)
    w.inhalt.pop(auftrag, None)
    if z.random() < 0.5:
        _auftraege_schliessen(w)
    return str(auftrag)


def _auftraege_schliessen(w):
    for auftrag in Beleg.objects.filter(
            projekt=w.projekt, typ=BelegTyp.AUFTRAG,
            status=BelegStatus.ENTWURF, nummer__isnull=False).order_by('pk'):
        w.festschreiben(auftrag)


def nachtrag(w, z):
    """Nachtrag, festgeschrieben, solange es keine Schlussrechnung gibt."""
    if w.hat_schluss() or len({p.beleg_id for p in w.vertrag}) > 2:
        return 'nicht mehr'
    _auftraege_schliessen(w)
    beleg = services.nachtrag_anlegen(beleg_id=w.haupt)
    _auftrag_fuellen(w, z, beleg)
    return str(beleg.pk)


# ── Abschluss ────────────────────────────────────────────────────────────


def _entwuerfe_erledigen(w, z):
    """Schreibt die Entwürfe in zufälliger Reihenfolge fest. Abgelehnte löscht
    der Benutzer."""
    entwuerfe = w.entwuerfe()
    z.shuffle(entwuerfe)
    for beleg in entwuerfe:
        try:
            with transaction.atomic():
                if beleg.rechnungsart in SCHLUSSARTEN:
                    services.abschlaege_absetzen(beleg_id=beleg.pk)
                    _berichtigen(w, beleg)
                w.festschreiben(beleg)
            w.protokoll.append(f'  festgeschrieben: {beleg.rechnungsart}')
        except SPIEL.abgelehnt as fehler:
            w.protokoll.append(f'  gelöscht: {beleg.rechnungsart}, {fehler}')
            beleg.delete()


def _teilabnahmen_abrechnen(w):
    """Rechnet offene Teilabnahmen ab; ist eine die letzte Leistung und bleibt
    eine Anzahlung übrig, wird sie wie vorgeschlagen zur Gesamtabnahme."""
    for abnahme in Abnahme.objects.filter(
            auftrag__projekt=w.projekt, art=Abnahmeart.TEIL).order_by('pk'):
        p = abnahme.positionen.get()
        if abnahme.ist_abgerechnet:
            continue
        if p.offene_menge <= 0 and not w.zeilen(p, Rechnungsart.ABSCHLAG):
            # Übrige Mehrleistung geht über eine gewöhnliche Rechnung.
            continue
        if p.offene_menge <= 0 and not abnahme.rechnungen.exists():
            # Die beauftragte Menge ist berechnet, der Abschlag darüber geht in
            # die Schlussrechnung; ihre Sperre nennt diesen Weg.
            abnahme.delete()
            continue
        if p.optional and not w.zeilen(p, Rechnungsart.ABSCHLAG) \
                and not w.geleistet[p.pk]:
            # Hielte die Schlussrechnung auf.
            if not abnahme.rechnungen.exists():
                abnahme.delete()
            continue
        beleg = services.rechnung_aus_abnahme(abnahme_id=abnahme.pk)
        _berichtigen(w, beleg)
        try:
            with transaction.atomic():
                w.festschreiben(beleg)
        except services.RechnungWiderspruechlich as fehler:
            if 'Gesamtabnahme' not in str(fehler):
                raise
            w.protokoll.append(f'  umgestellt: {abnahme}')
            beleg.delete()
            abnahme.art = Abnahmeart.GESAMT
            abnahme.full_clean()
            abnahme.save()
            abnahme.positionen.clear()


def abschliessen(w, z):
    """Berechnet den Rest, schreibt alles fest, bezahlt alles und vergleicht
    mit dem Sollbetrag."""
    _auftraege_schliessen(w)
    _entwuerfe_erledigen(w, z)
    _teilabnahmen_abrechnen(w)
    if not w.hat_schluss():
        beleg = _schlussrechnung(w)
        _berichtigen(w, beleg)
        if beleg.positionen.filter(ist_abzug=False,
                                   zeilenart=Zeilenart.LEISTUNG).exists():
            w.festschreiben(beleg)
        else:
            beleg.delete()
    for p in w.vertrag:
        # Etwa nach dem Löschen eines Entwurfs, den die Schlussrechnung
        # schon berücksichtigt hatte.
        rest = w.geleistet[p.pk] - w.endgueltig(p)
        if rest > 0:
            beleg = services.beleg_anlegen(
                projekt=w.projekt, typ=BelegTyp.RECHNUNG, leistungsdatum=TAG)
            _zeile(beleg, p, rest, p.einzelpreis)
            services.zuschlaege_ergaenzen(beleg)
            _umlage_je_satz(w, beleg)
            w.festschreiben(beleg)
    w.alles_bezahlen()
    if not w.hat_schluss():
        # Übrig ist höchstens eine Anzahlung ohne Auftragsbezug, die der
        # Kunde zurückbekommt.
        beleg = _schlussrechnung(w)
        w.guthaben = services.belegsummen(beleg).brutto
        beleg.delete()
    w.pruefen()
    soll, bezahlt = w.soll_brutto(), w.bezahlt()
    # Gerundet wird je Beleg und Zeile.
    spielraum = CENT * (4 + Belegposition.objects.filter(
        beleg__projekt=w.projekt, beleg__typ=BelegTyp.RECHNUNG).count())
    if abs(bezahlt - soll) > spielraum:
        raise Befund(f'Bezahlt {bezahlt}, geschuldet {soll}, Unterschied '
                     f'{bezahlt - soll}')


def _auftrag_fuellen(w, z, beleg):
    """Ein bis drei Leistungen und Zuschläge, danach festgeschrieben."""
    zuschlaege = []
    for i in range(z.randint(1, 3)):
        einheit = z.choice(['HUR', 'MTK', 'LS'])
        pauschal = einheit == 'LS'
        services.position_hinzufuegen(
            beleg=beleg, position=str(10 * (i + 1)), einheit=einheit,
            bezeichnung=f'Leistung {beleg.pk}-{i + 1}',
            steuersatz=('19.00' if w.schlicht or not w.zwei_saetze
                        else z.choice(['19.00', '7.00'])),
            optional=not w.schlicht and i > 0 and z.random() < 0.2,
            menge=D('1') if pauschal else D(z.randint(4, 200)) / 4,
            einzelpreis=(D(z.randint(500, 20000)) if pauschal
                         else D(z.randint(500, 15000)) / 100))
    if w.schlicht:
        if w.gemeinsam:
            zuschlaege.append(('Nebenkosten', w.gemeinsam, ''))
    else:
        for name in ('Nebenkosten', 'Erschwernis'):
            if z.random() < 0.4:
                # Ein negativer auf alles gälte als die Umlage.
                zuschlaege.append((
                    name, z.choice([D('3'), D('5'), *(
                        [] if w.umlage_netto else [D('-2.5')])]),
                    z.choice(['', '10'])))
    for i, (name, prozent, auf) in enumerate(zuschlaege):
        services.position_hinzufuegen(
            beleg=beleg, position=str(90 + i), bezeichnung=name, menge=D('1'),
            einheit='', einzelpreis=D('0'), steuersatz='19.00',
            zeilenart=Zeilenart.ZUSCHLAG, zuschlag_prozent=prozent,
            zuschlag_auf=auf)
    beleg = w.festschreiben(beleg)
    w.zuschlaege[beleg.pk] = zuschlaege
    for p in beleg.positionen.filter(zeilenart=Zeilenart.LEISTUNG):
        p = Belegposition.objects.get(pk=p.pk)
        w.vertrag.append(p)
        menge = p.menge
        if p.optional:
            menge = z.choice([D('0'), p.menge])
        elif not w.schlicht and p.einheit != 'LS' and z.random() < 0.25:
            menge = p.menge + D(z.randint(1, 20)) / 4
        w.geleistet[p.pk] = menge
        w.texte.append(
            f'Auftrag {beleg.pk} Pos. {p.position}: {p.menge.normalize():f} '
            f'{p.einheit} x {p.einzelpreis:.2f}, {p.steuersatz} %'
            f'{", optional" if p.optional else ""}, geleistet '
            f'{menge.normalize():f}')
    if zuschlaege:
        w.texte.append(f'Auftrag {beleg.pk} Zuschläge: ' + ', '.join(
            f'{n} {p} auf {a or "alles"}' for n, p, a in zuschlaege))
    return beleg


def _welt(z):
    """Hauptauftrag, manchmal mit Nachtrag. In zwei von fünf Fällen schlicht:
    ein Steuersatz, überall dieselben Zuschläge, geleistet wie beauftragt."""
    w = Auftragswelt(neues_projekt())
    w.schlicht = z.random() < 0.4
    w.gemeinsam = z.choice([D('0'), D('3'), D('-2.5')])
    w.zwei_saetze = z.random() < 0.3
    projekt = w.projekt
    if z.random() < 0.4 and not (w.schlicht and w.gemeinsam < 0):
        projekt.umlage_prozent = z.choice([D('1.1'), D('2')])
        projekt.umlage_bezeichnung = UMLAGE
        projekt.umlage_grundlage = z.choice(Abzugsgrundlage.values)
    if z.random() < 0.4:
        projekt.einbehalt_prozent = z.choice([D('5'), D('10')])
        projekt.einbehalt_grenze = z.choice([None, D('5')])
        projekt.einbehalt_grundlage = z.choice(Abzugsgrundlage.values)
    projekt.save()
    beleg = _auftrag_fuellen(w, z, services.beleg_anlegen(
        projekt=projekt, typ=BelegTyp.AUFTRAG))
    w.haupt = beleg.pk
    if z.random() < 0.3:
        _auftrag_fuellen(w, z, services.nachtrag_anlegen(beleg_id=w.haupt))
    return w


SPIEL = Spiel(_welt, {
    abschlag: 8, rechnung: 2, rechnung_aus_auftrag: 1, teilabnahme: 2,
    entwurf_festschreiben: 4, entwurf_loeschen: 2, zahlen: 6,
    zahlung_loesen: 1, zahlung_aendern: 2, neu_schreiben: 5,
    schlussrechnung: 2, erneut_absetzen: 2, auftrag_oeffnen: 1, nachtrag: 1,
}, abschliessen)


@pytest.mark.parametrize('startwert', STARTWERTE)
def test_ablauf(startwert):
    SPIEL.pruefen(startwert)
