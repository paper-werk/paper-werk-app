"""Beträge in PDF, E-Rechnung und Versandseite: Storno mit Abzügen, Titel
ohne Steuer, Kleinunternehmer."""

import re
from datetime import date
from decimal import Decimal as D

import pytest
from django.urls import reverse

from faktura import facturx, pdf, services
from faktura.models import (
    Beleg,
    BelegTyp,
    Firma,
    Kontakt,
    Projekt,
    Rechnungsart,
    Zeilenart,
)
from faktura.models.einheit import PAUSCHAL
from faktura.steuerfall import Steuerfall

pytestmark = pytest.mark.django_db

TAG = date(2026, 11, 2)


@pytest.fixture
def firma(db):
    return Firma.objects.create(
        name='Zimmerei Beispiel GmbH', strasse='Weg 1', plz='84028',
        ort='Landshut', steuernummer='132/218/40391', ust_id='DE123456789',
        iban='DE02120300000000202051')


@pytest.fixture
def projekt(firma):
    kunde = Kontakt.anlegen(
        nummer='K-9500', name='Bauherr GmbH', strasse='Am Platz 1',
        plz='84028', ort='Landshut', ust_id='DE111222333')
    return Projekt.objects.create(nummer='2026-950', bezeichnung='Halle',
                                  kunde=kunde)


def _rechnung(projekt, *preise, art=Rechnungsart.NORMAL, satz='19.00',
              typ=BelegTyp.RECHNUNG):
    beleg = services.beleg_anlegen(
        projekt=projekt, typ=typ, rechnungsart=art, leistungsdatum=TAG,
        leistungsdatum_bis=TAG)
    for preis in preise:
        services.position_hinzufuegen(
            beleg=beleg, bezeichnung='Dach', menge=D('1'), einheit=PAUSCHAL,
            einzelpreis=D(preis), steuersatz=satz)
    return beleg


def _text(beleg):
    html = pdf.beleg_als_html(Beleg.objects.get(pk=beleg.pk))
    return ' '.join(re.sub(r'<[^>]+>', ' ', html).split())


def test_storno_der_schlussrechnung_zeigt_die_abschlaege(projekt):
    """10.000 minus Abschlag 4.000. Regression: Das Storno zeigte -10.000
    und darunter die Summe -6.000."""
    abschlag = services.beleg_festschreiben(
        beleg_id=_rechnung(projekt, '4000', art=Rechnungsart.ABSCHLAG).pk)
    services.zahlung_verbuchen(beleg_id=abschlag.pk, datum=TAG,
                               betrag=D('4760'))
    schluss = _rechnung(projekt, '10000', art=Rechnungsart.SCHLUSS)
    services.abschlaege_absetzen(beleg_id=schluss.pk)
    services.beleg_festschreiben(beleg_id=schluss.pk)
    storno, _ = services.rechnung_korrigieren(beleg_id=schluss.pk)

    text = _text(storno)

    assert '-10.000,00' in text
    assert re.search(r'(?<![-\d.])4\.000,00', text)
    assert '-6.000,00' in text


def test_storno_mit_einbehalt_ohne_doppeltes_minus(projekt):
    """Abschlag 10.000, Einbehalt 10 %: Zahlbetrag 10.900."""
    projekt.einbehalt_prozent = D('10')
    projekt.save()
    abschlag = services.beleg_festschreiben(
        beleg_id=_rechnung(projekt, '10000', art=Rechnungsart.ABSCHLAG).pk)
    storno, _ = services.rechnung_korrigieren(beleg_id=abschlag.pk)

    text = _text(storno)
    xml = facturx.xml_erzeugen(Beleg.objects.get(pk=storno.pk)).decode()

    assert '--' not in text
    assert '-10.900,00' in text
    assert 'Zahlbetrag 10.900,00 EUR' in xml


def test_versandseite_nennt_den_zahlbetrag(projekt, admin_client):
    projekt.einbehalt_prozent = D('10')
    projekt.save()
    abschlag = _rechnung(projekt, '10000', art=Rechnungsart.ABSCHLAG)

    antwort = admin_client.get(reverse(
        'admin:faktura_abschlagsrechnung_detail_versenden',
        args=[abschlag.pk]))

    assert antwort.context['summe'] == D('10900.00')


def _titel(beleg):
    services.position_hinzufuegen(
        beleg=beleg, position='01', bezeichnung='Rohbau', menge=D('0'),
        einheit='', einzelpreis=D('0'), steuersatz='19.00',
        zeilenart=Zeilenart.TITEL)


def test_titel_ohne_leeren_steueranteil(projekt):
    beleg = _rechnung(projekt, '1000', satz='7.00')
    _titel(beleg)

    summen = services.belegsummen(Beleg.objects.get(pk=beleg.pk))

    assert [a.satz for a in summen.anteile] == [D('7.00')]
    assert summen.brutto == D('1070.00')


def test_steuerfall_mit_titel_festschreibbar(projekt):
    """Regression: Der Steuersatz des Titels, in der Maske nicht sichtbar,
    verhinderte jede Rechnung nach § 13b mit Titeln."""
    beleg = _rechnung(projekt, '1000', satz='0.00')
    _titel(beleg)
    Beleg.objects.filter(pk=beleg.pk).update(
        steuerfall=Steuerfall.INLAND_13B)

    fest = services.beleg_festschreiben(beleg_id=beleg.pk)

    assert services.belegsummen(fest).brutto == D('1000.00')


@pytest.mark.parametrize('kleinunternehmer', [True, False])
def test_angebot_des_kleinunternehmers(projekt, firma, kleinunternehmer):
    firma.kleinunternehmer = kleinunternehmer
    firma.save()
    angebot = _rechnung(projekt, '1000', typ=BelegTyp.ANGEBOT, art='',
                        satz='0.00' if kleinunternehmer else '19.00')

    assert ('gesetzlichen Umsatzsteuer' in _text(angebot)) is not (
        kleinunternehmer)
