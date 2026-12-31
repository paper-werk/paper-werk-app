"""Zufällige Übernahmen erfasster Leistung in Rechnungen.

Stunden, Mengen, Fremdleistungen und Regiepositionen werden in zufälliger
Folge erfasst und übernommen, Rechnungen dazwischen gelöscht, storniert, neu
geschrieben und zusammengefügt. Invarianten:

* Eine Leistung steht auf höchstens einer Rechnung, und nur auf einer
  gültigen.
* Eine Rechnungsposition aus erfasster Leistung hat deren Menge.
* Am Ende hat der Kunde jede Leistung genau einmal bezahlt.
"""

from dataclasses import dataclass, field
from datetime import date, time
from decimal import Decimal as D

import pytest
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError

from erfassung.models import Eingangsrechnung, Erfassungszeile, Fremdleistung
from erfassung.services import (
    ErfassungError,
    in_rechnung_uebernehmen,
    zeile_erfassen,
)
from faktura import services
from faktura.models import (
    BelegNichtAenderbar,
    Belegposition,
    BelegTyp,
    Katalogposition,
    Kontakt,
    Rechnungsart,
    Zeilenart,
)
from tests.ablaeufe import (
    LEBENDIG,
    STARTWERTE,
    TAG,
    Befund,
    Spiel,
    Welt,
    cent,
    entwurf_loeschen,
    netto,
    neu_schreiben,
    neues_projekt,
)

pytestmark = pytest.mark.django_db

ABGELEHNT = (services.FakturaError, ErfassungError, ValidationError,
             BelegNichtAenderbar)


@dataclass
class Leistungswelt(Welt):
    vertrag: list = field(default_factory=list)
    zuschlag: D = D('0')
    person: object = None
    eingang: object = None
    regiesatz: object = None

    def beschreibung(self):
        return [*(f'Auftrag Pos. {p.position}: {p.menge.normalize():f} '
                  f'{p.einheit} x {p.einzelpreis:.2f}' for p in self.vertrag),
                f'Zuschlag {self.zuschlag} %']

    def zeilen(self, **filter_):
        return Erfassungszeile.objects.filter(
            projekt=self.projekt, **filter_).order_by('pk')

    def fremd(self, **filter_):
        return Fremdleistung.objects.filter(
            projekt=self.projekt, **filter_).order_by('pk')

    def regie(self):
        return services.regiepositionen(self.projekt)

    def pruefen(self):
        super().pruefen()
        mengen = {}
        for art, posten in (('Zeile', self.zeilen(abgerechnet_in__isnull=False)),
                            ('Fremd', self.fremd(abgerechnet_in__isnull=False))):
            for p in posten.select_related('abgerechnet_in__beleg'):
                ziel = p.abgerechnet_in
                if ziel.beleg.status not in LEBENDIG:
                    raise Befund(f'{art} {p.pk} hängt an {ziel.beleg}')
                if ziel.einheit == _einheit(p):
                    mengen.setdefault(ziel, []).append(_menge(p))
        for r in self.regie().filter(regie_berechnet_in__isnull=False):
            ziel = r.regie_berechnet_in
            if ziel.beleg.status not in LEBENDIG:
                raise Befund(f'Regieposition {r.pk} hängt an {ziel.beleg}')
            mengen.setdefault(ziel, []).append(r.menge)
        for ziel, teile in mengen.items():
            schluss = ziel.beleg.rechnungsart == Rechnungsart.SCHLUSS
            # Die Schlussrechnung führt unter derselben Position auch die
            # Mengen aus den Abschlägen auf.
            if (sum(teile) > ziel.menge if schluss
                    else sum(teile) != ziel.menge):
                raise Befund(f'{ziel.beleg} Pos. {ziel.position}: '
                             f'{ziel.menge} statt {sum(teile)}')

    def geschuldet(self):
        summe = sum((cent(_menge(z) * z.auftragsposition.einzelpreis)
                     for z in self.zeilen()), D('0'))
        summe += cent(summe * self.zuschlag / 100)
        for f in self.fremd():
            p = f.auftragsposition
            preis = (p.einzelpreis if p is not None and p.einheit == f.einheit
                     else f.einkaufspreis)
            summe += cent(f.menge * preis)
        return summe + sum((cent(r.menge * self.regiesatz.einzelpreis)
                            for r in self.regie()), D('0'))


def _einheit(posten):
    return (posten.einheit if isinstance(posten, Fremdleistung)
            else posten.auftragsposition.einheit)


def _menge(posten):
    if isinstance(posten, Erfassungszeile) and posten.leistungsart == 'zeit':
        return D(posten.dauer_minuten) / 60
    return posten.menge


# ── Schritte ─────────────────────────────────────────────────────────────


def stunden_oder_menge(w, z):
    vertrag = z.choice(w.vertrag)
    felder = ({'von': time(8), 'bis': time(z.randint(9, 17),
                                           z.choice([0, 15, 30, 45]))}
              if vertrag.einheit == 'HUR'
              else {'menge': D(z.randint(1, 60)) / 4})
    zeile = zeile_erfassen(
        projekt=w.projekt, benutzer=w.person, auftragsposition=vertrag,
        datum=date(2026, 9, z.randint(1, 28)), beschreibung='Montage', **felder)
    return f'{vertrag.position}: {_menge(zeile)} {vertrag.einheit}'


def fremdleistung(w, z):
    if w.zuschlag:
        # Ein Zuschlag auf alles beträfe auch Leistung ohne Auftrag, je
        # nachdem, mit welcher sie auf einer Rechnung steht.
        return 'nicht mit Zuschlag'
    vertrag = z.choice([None, *w.vertrag])
    einheit = z.choice(['C62', vertrag.einheit] if vertrag else ['C62'])
    posten = Fremdleistung.objects.create(
        rechnung=w.eingang, projekt=w.projekt, auftragsposition=vertrag,
        bezeichnung=z.choice(['Kran', 'Gerüst']), einheit=einheit,
        menge=D(z.randint(1, 20)),
        einkaufspreis=D(z.randint(100, 9000)) / 100)
    return f'{posten.menge} {einheit} an {vertrag and vertrag.position}'


def regiebericht(w, z):
    if w.zuschlag:
        return 'nicht mit Zuschlag'
    beleg = services.beleg_anlegen(projekt=w.projekt, typ=BelegTyp.REGIEBERICHT)
    for i in range(z.randint(1, 2)):
        services.position_hinzufuegen(
            beleg=beleg, bezeichnung=f'Regie {i}', einheit='HUR',
            menge=D(z.randint(1, 30)) / 2, leistung_von=TAG)
    services.beleg_festschreiben(beleg_id=beleg.pk)
    return str(beleg.positionen.count())


def _auswahl(z, posten):
    posten = list(posten)
    return z.sample(posten, k=z.randint(1, len(posten))) if posten else []


def uebernehmen(w, z):
    """„Erbrachte Leistungen hinzufügen“: neue Rechnung oder vorhandener
    Entwurf."""
    zeilen = _auswahl(z, w.zeilen(abgerechnet_in__isnull=True))
    fremd = _auswahl(z, w.fremd(abgerechnet_in__isnull=True))
    if not zeilen and not fremd:
        return 'nichts offen'
    ziele = w.entwuerfe()
    if ziele and z.random() < 0.5:
        beleg = z.choice(ziele)
        in_rechnung_uebernehmen(zeilen=zeilen, fremdleistungen=fremd,
                                beleg=beleg)
        art = f'in {beleg.rechnungsart} {beleg.pk}'
    else:
        arten = [Rechnungsart.NORMAL] * 3 + [Rechnungsart.ABSCHLAG]
        if z.random() < 0.3 and not w.hat_schluss():
            arten.append(Rechnungsart.SCHLUSS)
        art = z.choice(arten)
        beleg, _ = in_rechnung_uebernehmen(
            zeilen=zeilen, fremdleistungen=fremd, rechnungsart=art)
        _datieren(beleg)
        art = f'neu {art} {beleg.pk}'
        if z.random() < 0.3:
            _fest(w, beleg)
    return f'{len(zeilen)} Zeilen, {len(fremd)} fremd, {art}'


def regie_uebernehmen(w, z):
    offen = _auswahl(z, services.offene_regiepositionen(w.projekt))
    if not offen:
        return 'nichts offen'
    felder = {'position_ids': [p.pk for p in offen], 'stundensatz': w.regiesatz}
    ziele = w.entwuerfe(Rechnungsart.NORMAL)
    if ziele and z.random() < 0.6:
        beleg = z.choice(ziele)
        services.regie_uebernehmen(beleg_id=beleg.pk, **felder)
    else:
        beleg = services.regie_in_neue_rechnung(projekt=w.projekt, **felder)
    return f'{len(offen)} in {beleg.pk}'


def bericht_oeffnen(w, z):
    """Regiebericht öffnen und unverändert wieder festschreiben."""
    berichte = sorted({p.beleg_id for p in w.regie()})
    if not berichte:
        return 'kein Bericht'
    pk = z.choice(berichte)
    services.beleg_wiedereroeffnen(beleg_id=pk)
    w.inhalt.pop(pk, None)
    services.beleg_festschreiben(beleg_id=pk)
    return str(pk)


def position_loeschen(w, z):
    positionen = list(Belegposition.objects.filter(
        beleg__in=w.entwuerfe(Rechnungsart.NORMAL, Rechnungsart.ABSCHLAG),
        zeilenart=Zeilenart.LEISTUNG).order_by('pk'))
    if not positionen:
        return 'keine Position'
    position = z.choice(positionen)
    text = f'{position.beleg_id} Pos. {position.position}'
    beleg = position.beleg
    position.delete()
    # Wie das Sichern der Maske.
    services.zuschlaege_nachrechnen(beleg)
    return text


def zusammenfuegen(w, z):
    entwuerfe = w.entwuerfe(Rechnungsart.NORMAL)
    if len(entwuerfe) < 2:
        return 'zu wenige Entwürfe'
    bleibt, entfaellt = z.sample(entwuerfe, 2)
    summe = netto(bleibt) + netto(entfaellt)
    services.rechnungen_zusammenfuegen(bleibt_id=bleibt.pk,
                                       entfaellt_id=entfaellt.pk)
    if abs(netto(bleibt) - summe) > D('0.01'):
        raise Befund(f'Zusammengefügt {netto(bleibt)} statt {summe}')
    return f'{entfaellt.pk} in {bleibt.pk}'


def entwurf_festschreiben(w, z):
    entwuerfe = w.entwuerfe()
    if not entwuerfe:
        return 'kein Entwurf'
    return str(_fest(w, z.choice(entwuerfe)))


def rechnung_neu_schreiben(w, z):
    return neu_schreiben(w, z, mengen_bestaetigt=True)


def abschlaege_absetzen(w, z):
    entwuerfe = w.entwuerfe(Rechnungsart.SCHLUSS)
    if not entwuerfe:
        return 'kein Entwurf'
    services.abschlaege_absetzen(beleg_id=entwuerfe[0].pk)
    return str(entwuerfe[0].pk)


def _datieren(beleg):
    beleg.refresh_from_db()
    beleg.leistungsdatum = beleg.leistungsdatum_bis = TAG
    beleg.save()


def _fest(w, beleg):
    return w.festschreiben(beleg, mengen_bestaetigt=True)


# ── Abschluss ────────────────────────────────────────────────────────────


def _entwuerfe_erledigen(w, z):
    """Ein leerer oder abgelehnter Entwurf wird gelöscht."""
    entwuerfe = w.entwuerfe()
    z.shuffle(entwuerfe)
    for beleg in entwuerfe:
        try:
            _datieren(beleg)
            _fest(w, beleg)
            w.protokoll.append(f'  festgeschrieben: {beleg.rechnungsart} '
                               f'{beleg.pk}')
        except ABGELEHNT as fehler:
            w.protokoll.append(f'  gelöscht: {beleg.rechnungsart}, {fehler}')
            beleg.delete()


def abschliessen(w, z):
    """Stellt alles Offene in Rechnung, setzt offene Abschläge ab und
    vergleicht das Bezahlte mit der erfassten Leistung."""
    _entwuerfe_erledigen(w, z)
    if services.offene_regiepositionen(w.projekt).exists():
        beleg = services.regie_in_neue_rechnung(
            projekt=w.projekt, stundensatz=w.regiesatz, position_ids=[
                p.pk for p in services.offene_regiepositionen(w.projekt)])
        _datieren(beleg)
        _fest(w, beleg)
    zeilen = w.zeilen(abgerechnet_in__isnull=True)
    fremd = w.fremd(abgerechnet_in__isnull=True)
    if zeilen.exists() or fremd.exists():
        beleg, _ = in_rechnung_uebernehmen(zeilen=zeilen, fremdleistungen=fremd)
        _datieren(beleg)
        _fest(w, beleg)
    if not w.hat_schluss() and w.feste(Rechnungsart.ABSCHLAG):
        beleg = services.beleg_anlegen(
            projekt=w.projekt, typ=BelegTyp.RECHNUNG,
            rechnungsart=Rechnungsart.SCHLUSS, leistungsdatum=TAG)
        services.abschlaege_absetzen(beleg_id=beleg.pk)
        _fest(w, beleg)
    w.alles_bezahlen()
    w.pruefen()
    w.bezahlt_pruefen(w.geschuldet(), summanden=(
        w.zeilen().count() + w.fremd().count() + w.regie().count()))


def _welt(z):
    w = Leistungswelt(neues_projekt())
    w.zuschlag = z.choice([D('0'), D('0'), D('3'), D('-2.5')])
    w.person = get_user_model().objects.create_user(username='monteur')
    w.regiesatz = Katalogposition.objects.create(
        bezeichnung='Regiestunde', einheit='HUR', fester_preis=D('62.50'))
    w.eingang = Eingangsrechnung.objects.create(
        lieferant=Kontakt.objects.create(
            name='Lieferant', ist_kunde=False, ist_lieferant=True),
        nummer='1', datum=TAG, betrag_netto=D('100000'))
    auftrag = services.beleg_anlegen(projekt=w.projekt, typ=BelegTyp.AUFTRAG)
    for i in range(z.randint(1, 3)):
        services.position_hinzufuegen(
            beleg=auftrag, bezeichnung=f'Leistung {i + 1}', steuersatz='19.00',
            einheit=z.choice(['HUR', 'MTK']), menge=D(z.randint(5, 80)),
            einzelpreis=D(z.randint(500, 15000)) / 100)
    if w.zuschlag:
        services.position_hinzufuegen(
            beleg=auftrag, bezeichnung='Nebenkosten', menge=D('1'), einheit='',
            einzelpreis=D('0'), steuersatz='19.00',
            zeilenart=Zeilenart.ZUSCHLAG, zuschlag_prozent=w.zuschlag)
    auftrag = w.festschreiben(auftrag)
    w.vertrag = list(auftrag.positionen.filter(zeilenart=Zeilenart.LEISTUNG))
    for _ in range(z.randint(2, 6)):
        stunden_oder_menge(w, z)
    return w


SPIEL = Spiel(_welt, {
    stunden_oder_menge: 8, fremdleistung: 3, regiebericht: 2, uebernehmen: 8,
    regie_uebernehmen: 3, bericht_oeffnen: 1, position_loeschen: 2,
    zusammenfuegen: 5, entwurf_festschreiben: 3, entwurf_loeschen: 2,
    rechnung_neu_schreiben: 5, abschlaege_absetzen: 1,
}, abschliessen, ABGELEHNT)


@pytest.mark.parametrize('startwert', STARTWERTE)
def test_uebernahmen(startwert):
    SPIEL.pruefen(startwert)
