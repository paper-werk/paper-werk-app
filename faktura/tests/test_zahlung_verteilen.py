"""Zahlungsmaske: verteilt wird höchstens das Gezahlte, und vorhandene Zeilen
bleiben sicherbar."""

from datetime import date
from decimal import Decimal as D

import pytest
from django.urls import reverse

from faktura import services
from faktura.models import Zahlung, Zahlungszuordnung
from faktura.tests.test_einbehalt_forderung import (
    _abschlag,
    _auftrag,
    _projekt,
    _schluss,
    kunde,  # noqa: F401
)

pytestmark = pytest.mark.django_db


def _daten(betrag, *zeilen, vorhanden=0, **kopf):
    """POST-Daten; ``zeilen`` sind Felder je Zuordnung."""
    daten = {'datum': '20.03.2026', 'betrag': betrag, 'erstattet': '0,00',
             'zahlungsart': 'ueberweisung', 'kunde': '', 'zahlername': '',
             'verwendungszweck': '', 'referenz': '', 'notiz': '', **kopf,
             'zuordnungen-TOTAL_FORMS': str(len(zeilen)),
             'zuordnungen-INITIAL_FORMS': str(vorhanden),
             'zuordnungen-MIN_NUM_FORMS': '0',
             'zuordnungen-MAX_NUM_FORMS': '1000'}
    for i, zeile in enumerate(zeilen):
        werte = {'betrag': '0,00', 'skonto': '0,00', 'kuerzung': '0,00',
                 'einbehalten': '0,00', 'einbehalten_bis': '', 'notiz': '',
                 **zeile}
        daten |= {f'zuordnungen-{i}-{name}': str(wert)
                  for name, wert in werte.items()}
    return daten


@pytest.fixture
def rechnungen(kunde):  # noqa: F811
    return [_schluss(_auftrag(_projekt(kunde), '100.00')) for _ in range(2)]


NEU = reverse('admin:faktura_zahlung_add')


@pytest.mark.parametrize('gezahlt, betraege', [
    ('100,00', ['119,00']),
    ('119,00', ['119,00', '119,00']),
])
def test_mehr_als_gezahlt_wird_abgelehnt(buero, rechnungen, gezahlt, betraege):
    antwort = buero.post(NEU, _daten(gezahlt, *(
        {'beleg': r.pk, 'betrag': b}
        for r, b in zip(rechnungen, betraege, strict=False))))

    assert antwort.status_code == 200
    formset = antwort.context['inline_admin_formsets'][0].formset
    assert formset.non_form_errors()
    assert not Zahlung.objects.exists()


def test_genau_verteilt_geht(buero, rechnungen):
    antwort = buero.post(NEU, _daten('238,00', *(
        {'beleg': r.pk, 'betrag': '119,00'} for r in rechnungen)))

    assert antwort.status_code == 302
    assert [services.offener_betrag(r) for r in rechnungen] == [0, 0]


def test_frist_nachtragen_neben_abgerechnetem_abschlag(buero, kunde):  # noqa: F811
    """Eine Zahlung für Abschlag und Schlussrechnung. Ist der Abschlag danach
    abgerechnet, blockierte seine unveränderte Zeile die ganze Maske."""
    auftrag = _auftrag(_projekt(kunde))
    abschlag = _abschlag(auftrag, '4000.00')
    andere = _schluss(_auftrag(_projekt(kunde)))
    zahlung = Zahlung.objects.create(datum=date(2026, 3, 20),
                                     betrag=D('16065.00'))
    a = Zahlungszuordnung.objects.create(
        zahlung=zahlung, beleg=abschlag, betrag=D('4760.00'))
    b = Zahlungszuordnung.objects.create(
        zahlung=zahlung, beleg=andere, betrag=D('11305.00'),
        einbehalten=D('595.00'))
    _schluss(auftrag)
    zahlung.refresh_from_db()
    url = reverse('admin:faktura_zahlung_change', args=[zahlung.pk])
    version = buero.get(url).context['adminform'].form.initial
    zeilen = [
        {'id': a.pk, 'zahlung': zahlung.pk, 'beleg': abschlag.pk,
         'betrag': '4.760,00'},
        {'id': b.pk, 'zahlung': zahlung.pk, 'beleg': andere.pk,
         'betrag': '11.305,00', 'einbehalten': '595,00',
         'einbehalten_bis': '01.03.2031'}]

    antwort = buero.post(url, _daten(
        '16.065,00', *zeilen, vorhanden=2,
        version_beim_laden=version.get('version_beim_laden',
                                       zahlung.version)))

    assert antwort.status_code == 302, [
        f.formset.errors for f in antwort.context['inline_admin_formsets']]
    b.refresh_from_db()
    assert b.einbehalten_bis == date(2031, 3, 1)
