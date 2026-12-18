"""Katalogpositionen, auf die Leistung erfasst ist: „In der Erfassung“ und
Preis bleiben, bis die Abrechnung sie nicht mehr braucht."""

from datetime import date, time
from decimal import Decimal

import pytest
from django.core.exceptions import ValidationError
from django.urls import reverse
from django.utils import timezone

from erfassung import services
from erfassung.models import Erfassungszeile
from erfassung.ressourcen import LeistungWidget


@pytest.fixture
def zeile(projekt, zeitleistung, mitarbeiter):
    return Erfassungszeile.objects.create(
        datum=date(2026, 12, 1), von=time(8), bis=time(10), projekt=projekt,
        leistung=zeitleistung, benutzer=mitarbeiter, beschreibung='Montage')


def _abwaehlen(leistung):
    leistung.kontierbar = False
    leistung.full_clean()


def test_offene_leistung_sperrt_das_abwaehlen(zeile, zeitleistung):
    with pytest.raises(ValidationError) as fehler:
        _abwaehlen(zeitleistung)
    assert 'kontierbar' in fehler.value.error_dict


def test_auf_einem_rechnungsentwurf_ebenso(zeile, zeitleistung,
                                           entwurfsposition):
    Erfassungszeile.objects.update(abgerechnet_in=entwurfsposition)
    with pytest.raises(ValidationError):
        _abwaehlen(zeitleistung)


def test_abgerechnet_laesst_sie_sich_abwaehlen(zeile, zeitleistung,
                                               festgeschriebene_position):
    Erfassungszeile.objects.update(abgerechnet_in=festgeschriebene_position)
    _abwaehlen(zeitleistung)


def test_nicht_abrechenbare_leistung_sperrt_nicht(zeile, zeitleistung):
    """Sie wird nie abgerechnet und sperrte sonst für immer."""
    Erfassungszeile.objects.update(abrechenbar=False)
    _abwaehlen(zeitleistung)


def test_eine_schon_abgewaehlte_bleibt_bearbeitbar(zeile, zeitleistung):
    type(zeitleistung).objects.update(kontierbar=False)
    zeitleistung.bezeichnung = 'Montage vor Ort'
    _abwaehlen(zeitleistung)


def test_der_preis_bleibt_auch_nach_der_abrechnung(
        zeile, zeitleistung, festgeschriebene_position):
    """Ein Storno kann die Leistung wieder öffnen."""
    Erfassungszeile.objects.update(abgerechnet_in=festgeschriebene_position)
    zeitleistung.fester_preis = None
    with pytest.raises(ValidationError) as fehler:
        _abwaehlen(zeitleistung)
    assert 'fester_preis' in fehler.value.error_dict


class TestAusblenden:

    @pytest.fixture(autouse=True)
    def ausgeblendet(self, zeitleistung):
        type(zeitleistung).objects.filter(pk=zeitleistung.pk).update(
            ausgeblendet_am=timezone.localdate())

    def _angeboten(self, client, adresse):
        feld = client.get(adresse).context['adminform'].form.fields['leistung']
        return set(feld.queryset)

    def test_fehlt_in_der_erfassung(self, admin_client, zeitleistung,
                                    mengenleistung):
        adresse = reverse('admin:erfassung_erfassungszeile_add')
        assert self._angeboten(admin_client, adresse) == {mengenleistung}

    def test_bleibt_an_der_gespeicherten_zeile(self, admin_client, zeile,
                                               zeitleistung):
        adresse = reverse('admin:erfassung_erfassungszeile_change',
                          args=[zeile.pk])
        assert zeitleistung in self._angeboten(admin_client, adresse)

    def test_fehlt_im_stundenimport(self, zeitleistung):
        with pytest.raises(ValueError):
            LeistungWidget().clean('Montage')

    def test_bleibt_abrechenbar(self, zeile):
        vorschau = services.abrechnungsvorschau(Erfassungszeile.objects.all())
        assert vorschau.positionen[0].einzelpreis == Decimal('68.00')


def test_gleichnamiger_artikel_stoert_den_stundenimport_nicht(zeitleistung):
    type(zeitleistung).objects.create(bezeichnung='Montage', kontierbar=False)
    assert LeistungWidget().clean('Montage') == zeitleistung
