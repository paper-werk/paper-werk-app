"""Hinweise zu Leistung, die eine frühere Rechnung schon berechnet. Regression:
Meldungen über Mengen, die belegt oder berechnet sind."""

from decimal import Decimal as D

import pytest

from erfassung.models import Eingangsrechnung, Fremdleistung
from erfassung.services import in_rechnung_uebernehmen
from erfassung.services.abrechnen import (
    abweichende_mengen,
    schon_ohne_erfassung_berechnet,
)
from faktura import services
from faktura.models import BelegTyp, Kontakt, Projekt, Rechnungsart

from .test_schluss_vollstaendig import TAG, Buero
from .test_uebernahme_betraege import projekt  # noqa: F401

pytestmark = pytest.mark.django_db


@pytest.fixture
def buero(projekt):  # noqa: F811
    return Buero(projekt)


def _gewoehnlich(zeilen):
    beleg, _ = in_rechnung_uebernehmen(
        zeilen=zeilen, rechnungsart=Rechnungsart.NORMAL)
    return beleg


@pytest.mark.parametrize('menge, meldet', [('15', False), ('10', True)])
def test_gekuerzt_um_das_schon_berechnete(buero, menge, meldet):
    """65 m² erfasst, 50 davon mit „Rechnung erzeugen“ berechnet. Der Hinweis
    verlangt 15 m², danach fehlt nichts."""
    putz, = buero.auftrag(('Putz', '100', 'MTK', '100'))
    n = services.beleg_umwandeln(beleg_id=putz.beleg_id,
                                 neuer_typ=BelegTyp.RECHNUNG)
    n.positionen.update(menge=D('50'))
    buero.fest(n)
    beleg = _gewoehnlich(buero.erfassen(putz, menge='65'))
    assert schon_ohne_erfassung_berechnet(beleg)

    beleg.positionen.update(menge=D(menge))

    assert bool(abweichende_mengen(beleg)) is meldet


def test_schlussrechnung_mit_erfasster_leistung_aus_abschlag(buero):
    """Die 6 Std der Schlussrechnung sind am Abschlag erfasst."""
    std, dach = buero.auftrag(('Montage', '6', 'HUR', '50'),
                              ('Dach', '1', 'LS', '5000'))
    buero.abschlag(buero.erfassen(std, stunden=6))
    s = buero.aus_auftrag(buero.abnahme(dach))
    s = buero.fest(s)

    beleg = _gewoehnlich(buero.erfassen(std, stunden=4))

    assert not [h for h in schon_ohne_erfassung_berechnet(beleg)
                if s.nummer in h or 'nicht aus der Erfassung' in h]


@pytest.mark.parametrize('dach, rinne', [
    ('1886.64', '518.61'), ('5382.40', '8636.51'), ('7741.90', '2564.42')])
@pytest.mark.parametrize('bezahlt', [True, False])
def test_bezahlter_abschlag_ohne_rest_von_einem_cent(buero, dach, rinne,
                                                      bezahlt):
    """Umlage vom Brutto, eine Leistung in der Teilschlussrechnung
    abgesetzt, der Abschlag ist ausgeglichen."""
    Projekt.objects.filter(pk=buero.projekt.pk).update(
        umlage_prozent=D('1.7'), umlage_grundlage='brutto',
        umlage_bezeichnung='Umlage')
    buero.projekt.refresh_from_db()
    a, b, c = buero.auftrag(('Dach', '1', 'LS', dach),
                            ('Rinne', '1', 'LS', rinne),
                            ('Gaube', '1', 'LS', '2000'))
    e = services.beleg_anlegen(projekt=buero.projekt, typ=BelegTyp.RECHNUNG,
                               rechnungsart=Rechnungsart.ABSCHLAG)
    for p in (a, b):
        services.position_hinzufuegen(
            beleg=e, bezeichnung=p.bezeichnung, menge=D('0.37'),
            einheit='LS', einzelpreis=p.einzelpreis, steuersatz='19.00',
            auftragsposition=p)
    buero.fest(e, zahlen=bezahlt)
    buero.fest(buero.abnahme(a, a))
    s = buero.aus_auftrag(buero.abnahme(a))

    assert bool(services.offene_abgesetzte_abschlaege(s)) is not bezahlt


@pytest.mark.parametrize('einheit', ['H87', 'TNE'])
def test_fremdleistung_auf_option_ohne_rechnung(buero, einheit):
    """Container je Stück als Option, der Entsorger berechnet nach Tonnen.
    Regression: In anderer Einheit kein Hinweis."""
    dach, = buero.auftrag(('Dach', '1', 'LS', '20000'))
    nachtrag = services.nachtrag_anlegen(beleg_id=dach.beleg_id)
    services.position_hinzufuegen(
        beleg=nachtrag, bezeichnung='Container', menge=D('1'), einheit='H87',
        einzelpreis=D('300'), steuersatz='19.00', optional=True)
    services.beleg_festschreiben(beleg_id=nachtrag.pk)
    lieferant = Kontakt.objects.create(name='Entsorger', ist_kunde=False,
                                       ist_lieferant=True)
    eingang = Eingangsrechnung.objects.create(
        lieferant=lieferant, nummer='L-1', datum=TAG, betrag_netto=D('400'))
    Fremdleistung.objects.create(
        rechnung=eingang, projekt=buero.projekt,
        auftragsposition=nachtrag.positionen.get(), bezeichnung='Container',
        einheit=einheit, menge=D('2'), einkaufspreis=D('200'))
    s = buero.abnahme(dach)
    services.auftragsleistung_uebernehmen(
        beleg_id=s.pk, mengen={dach.pk: D('1')},
        stand=services.auftragsleistung_stand(
            services.offene_auftragspositionen(s)))

    assert any('Fremdleistungen ohne Rechnung' in h
               for h in services.schluss_pruefen(s).hinweise)
