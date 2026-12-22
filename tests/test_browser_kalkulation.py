"""Browsertests der Kalkulation: Rechenansatz, laufende Beträge, Katalogsuche,
Verschieben und der Weg zwischen Beleg und Kalkulation."""

from decimal import Decimal as D

import pytest
from django.urls import reverse
from playwright.sync_api import expect

from faktura import services
from faktura.models import (
    Belegposition,
    BelegTyp,
    Firma,
    Kalkulationszeile,
    Katalogposition,
    Positionskalkulation,
)
from tests.browserhilfen import _anmelden

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture
def position(chefin, kunde):
    Firma.objects.update(aufschlag_vorgabe=D('20'))
    beleg = services.beleg_anlegen(
        kunde=kunde, typ=BelegTyp.ANGEBOT, betreff='Innenausbau')
    return services.position_hinzufuegen(
        beleg=beleg, bezeichnung='Einbaukästen', menge=D('20'),
        einzelpreis=D('15.00'), steuersatz='19.00', position='10')


@pytest.fixture
def kalkulation(position):
    kalkulation = services.neue_kalkulation(position)
    kalkulation.save()
    for nummer, (abschnitt, bezeichnung, menge, ansatz, preis) in enumerate([
            ('material', 'Platte', '0.1125', '0,15*0,15*5', '20'),
            ('lohn', 'Montage', '2', '', '60'),
            ('lohn', 'Einrichten', '1', '', '60')]):
        Kalkulationszeile.objects.create(
            kalkulation=kalkulation, abschnitt=abschnitt, reihenfolge=nummer,
            bezeichnung=bezeichnung, menge=D(menge), menge_ansatz=ansatz,
            preis=D(preis))
    return kalkulation


@pytest.fixture
def seite(page, live_server, chefin):
    page.set_viewport_size({'width': 1366, 'height': 1100})
    _anmelden(page, live_server.url)

    def oeffnen(pfad):
        page.goto(live_server.url + pfad)
        page.wait_for_load_state('networkidle')
        return page

    return oeffnen


def _adresse(kalkulation):
    return reverse('admin:faktura_positionskalkulation_change',
                   args=[kalkulation.pk])


def _wert(page, name):
    return page.locator(f'[data-wert="{name}"]').first


def test_vom_beleg_zur_kalkulation_und_zurueck(seite, position):
    """Der Link sichert die offene Änderung am Beleg, „Sichern“ führt mit dem
    neuen Einheitspreis dorthin zurück."""
    angebot = reverse('admin:faktura_angebot_change', args=[position.beleg_id])
    page = seite(angebot)
    page.fill('#id_positionen-0-menge', '10')
    page.locator('.field-kalkulationsverweis a').first.click()
    page.wait_for_url('**/positionskalkulation/add/**')
    assert Belegposition.objects.get(pk=position.pk).menge == 10
    expect(page.locator('[name=menge]')).to_have_value('10')

    page.fill('[name=lohn-0-bezeichnung]', 'Montage')
    # Vorgabe beim Lohn ist der Bezug „gesamt“: 10 × 60 ÷ 10.
    page.fill('[name=lohn-0-menge]', '(4+1)*2')
    page.fill('[name=lohn-0-preis]', '60')
    page.press('[name=lohn-0-preis]', 'Tab')
    expect(_wert(page, 'einheitspreis')).to_have_text('60,00 EUR')
    assert not Positionskalkulation.objects.exists()

    page.click('button[name=_save]')
    page.wait_for_url(f'**{angebot}*')
    page.wait_for_load_state('networkidle')

    expect(page.locator('#id_positionen-0-einzelpreis')).to_have_value(
        '60.00')
    expect(page.locator('.field-kalkulationsverweis').first).to_contain_text(
        '60,00 EUR')


def test_ergebnis_im_feld_rechnung_beim_bearbeiten(seite, kalkulation):
    page = seite(_adresse(kalkulation))
    menge = page.locator('[name=material-0-menge]')
    expect(menge).to_have_value('0,1125')

    menge.focus()
    expect(menge).to_have_value('0,15*0,15*5')
    menge.fill('0,2*0,2*5')
    menge.press('Tab')

    expect(menge).to_have_value('0,2')
    # 0,2 × 20 × 1,2
    expect(page.locator('tbody.form-group:has([name=material-0-menge]) '
                        'td.field-betrag .readonly')).to_have_text('4,8000')
    menge.focus()
    expect(menge).to_have_value('0,2*0,2*5')
    menge.blur()
    page.click('button[name=_continue]')
    page.wait_for_load_state('networkidle')

    zeile = Kalkulationszeile.objects.get(bezeichnung='Platte')
    assert (zeile.menge, zeile.menge_ansatz) == (D('0.2'), '0,2*0,2*5')


def test_fehler_am_feld_waehrend_der_eingabe(seite, kalkulation):
    page = seite(_adresse(kalkulation))
    menge = page.locator('[name=lohn-0-menge]')
    menge.fill('5/0')
    menge.press('Tab')

    expect(page.locator('td:has([name=lohn-0-menge]) .pw-feldfehler')
           ).to_be_visible()
    expect(page.locator('[data-rechenhinweis]')).to_be_visible()

    menge.fill('5/2')
    menge.press('Tab')

    expect(page.locator('td:has([name=lohn-0-menge]) .pw-feldfehler')
           ).to_have_count(0)
    expect(page.locator('[data-rechenhinweis]')).to_be_hidden()


def test_verschieben_und_sichern(seite, kalkulation):
    page = seite(_adresse(kalkulation))
    zeilen = page.locator('#lohn-group tbody.original')
    zeilen.nth(1).locator('.cursor-move').drag_to(
        zeilen.nth(0), target_position={'x': 20, 'y': 4})
    page.click('button[name=_continue]')
    page.wait_for_load_state('networkidle')

    assert page.locator('.errornote').count() == 0
    assert [z.bezeichnung for z in kalkulation.zeilen.filter(
        abschnitt='lohn')] == ['Einrichten', 'Montage']


def test_auswahl_im_katalog_fuellt_die_zeile(seite, kalkulation):
    Katalogposition.objects.create(
        bezeichnung='KVH 8/20', einheit='MTQ', einkaufspreis=D('412.50'))
    page = seite(_adresse(kalkulation))
    gruppe = page.locator('tbody.form-group:has([name=material-1-menge])')
    gruppe.locator('.select2-selection').click()
    page.keyboard.type('KVH')
    page.locator('.select2-results__option', has_text='KVH 8/20').click()

    expect(page.locator('[name=material-1-bezeichnung]')).to_have_value(
        'KVH 8/20')
    expect(page.locator('[name=material-1-preis]')).to_have_value('412,50')
    expect(page.locator('[name=material-1-menge]')).to_be_focused()
