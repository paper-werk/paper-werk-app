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
    daten = {'datum': '20.03.2026', 'betrag': betrag, 'erstattet': '0.00',
             'zahlungsart': 'ueberweisung', 'kunde': '', 'zahlername': '',
             'verwendungszweck': '', 'referenz': '', 'notiz': '', **kopf,
             'zuordnungen-TOTAL_FORMS': str(len(zeilen)),
             'zuordnungen-INITIAL_FORMS': str(vorhanden),
             'zuordnungen-MIN_NUM_FORMS': '0',
             'zuordnungen-MAX_NUM_FORMS': '1000'}
    for i, zeile in enumerate(zeilen):
        werte = {'betrag': '0.00', 'skonto': '0.00', 'kuerzung': '0.00',
                 'einbehalten': '0.00', 'einbehalten_bis': '', 'notiz': '',
                 **zeile}
        daten |= {f'zuordnungen-{i}-{name}': str(wert)
                  for name, wert in werte.items()}
    return daten


@pytest.fixture
def rechnungen(kunde):  # noqa: F811
    return [_schluss(_auftrag(_projekt(kunde), '100.00')) for _ in range(2)]


NEU = reverse('admin:faktura_zahlung_add')


@pytest.mark.parametrize('gezahlt, betraege', [
    ('100.00', ['119.00']),
    ('119.00', ['119.00', '119.00']),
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
    antwort = buero.post(NEU, _daten('238.00', *(
        {'beleg': r.pk, 'betrag': '119.00'} for r in rechnungen)))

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
    zeilen = [
        {'id': a.pk, 'zahlung': zahlung.pk, 'beleg': abschlag.pk,
         'betrag': '4760.00'},
        {'id': b.pk, 'zahlung': zahlung.pk, 'beleg': andere.pk,
         'betrag': '11305.00', 'einbehalten': '595.00',
         'einbehalten_bis': '01.03.2031'}]

    antwort = buero.post(url, _daten(
        '16065.00', *zeilen, vorhanden=2,
        version_beim_laden=zahlung.version))

    assert antwort.status_code == 302, [
        f.formset.errors for f in antwort.context['inline_admin_formsets']]
    b.refresh_from_db()
    assert b.einbehalten_bis == date(2031, 3, 1)


def _aendern(client, zahlung, betrag, *zeilen):
    """Ändert die Maske; die erste Zeile ist die vorhandene Zuordnung."""
    zahlung.refresh_from_db()
    vorhanden = zahlung.zuordnungen.get()
    erste = {'id': vorhanden.pk, 'beleg': vorhanden.beleg_id, **zeilen[0]}
    return client.post(
        reverse('admin:faktura_zahlung_change', args=[zahlung.pk]),
        _daten(betrag, *({'zahlung': zahlung.pk, **z}
                         for z in (erste, *zeilen[1:])),
               vorhanden=1, version_beim_laden=zahlung.version))


def test_umverteilen_in_einem_schritt(buero, rechnungen):
    """119,00 auf A, danach 59,00 auf A und 60,00 auf B."""
    a, b = rechnungen
    zahlung = services.zahlung_verbuchen(
        beleg_id=a.pk, datum=date(2026, 3, 20), betrag=D('119.00'))

    antwort = _aendern(buero, zahlung, '119.00', {'betrag': '59.00'},
                       {'beleg': b.pk, 'betrag': '60.00'})

    assert antwort.status_code == 302
    assert [services.offener_betrag(r) for r in rechnungen] == [
        D('60.00'), D('59.00')]


def test_kuerzung_nach_der_schlussrechnung_bleibt(buero, kunde):  # noqa: F811
    """Den gekürzten Teil fordert die Schlussrechnung; als gezahlt verbucht
    fehlte er dort."""
    auftrag = _auftrag(_projekt(kunde))
    abschlag = _abschlag(auftrag, '1000.00')
    zahlung = services.zahlung_verbuchen(
        beleg_id=abschlag.pk, datum=date(2026, 3, 20), betrag=D('1000.00'),
        kuerzung=D('190.00'))
    _schluss(auftrag)

    antwort = _aendern(buero, zahlung, '1190.00', {'betrag': '1190.00'})

    assert antwort.status_code == 200
    assert zahlung.zuordnungen.get().betrag == D('1000.00')


def test_zahlung_ohne_betrag_nur_mit_einbehalt(buero, rechnungen):
    assert buero.post(NEU, _daten('0.00')).status_code == 200
    antwort = buero.post(NEU, _daten('0.00', {
        'beleg': rechnungen[0].pk, 'einbehalten': '119.00'}))

    assert antwort.status_code == 302
    assert services.offener_betrag(rechnungen[0]) == 0


class TestAbgesetzterAbschlag:
    """1.190,00 auf den Abschlag, den die Schlussrechnung absetzt. Gelöst und
    ihr zugeordnet zählte die Zahlung zweimal."""

    @pytest.fixture
    def zahlung(self, kunde):  # noqa: F811
        auftrag = _auftrag(_projekt(kunde))
        zahlung = services.zahlung_verbuchen(
            beleg_id=_abschlag(auftrag, '1000.00').pk,
            datum=date(2026, 3, 20), betrag=D('1190.00'))
        self.schluss = _schluss(auftrag)
        return zahlung

    @pytest.mark.parametrize('zeile', [
        {'betrag': '600.00'}, {'betrag': '1190.00', 'DELETE': 'on'}])
    def test_senken_und_loesen(self, buero, zahlung, zeile):
        antwort = _aendern(buero, zahlung, '1190.00', zeile)

        assert antwort.status_code == 200
        assert zahlung.zuordnungen.get().betrag == D('1190.00')

    def test_zahlung_loeschen(self, verwaltung, zahlung):
        url = reverse('admin:faktura_zahlung_delete', args=[zahlung.pk])

        assert verwaltung.post(url, {'post': 'yes'}).status_code == 403

    def test_nach_storno_der_schlussrechnung_frei(self, buero, zahlung):
        _, neu = services.rechnung_korrigieren(beleg_id=self.schluss.pk)
        neu.delete()

        antwort = _aendern(buero, zahlung, '1190.00', {'betrag': '600.00'})

        assert antwort.status_code == 302
