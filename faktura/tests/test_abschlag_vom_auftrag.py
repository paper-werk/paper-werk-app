"""Vom Auftrag zum Abschlag, und Aufträge löschen."""

import pytest
from django.db.models import ProtectedError
from django.urls import reverse

from faktura import services
from faktura.models import Beleg

from .test_vollstaendigkeit import (  # noqa: F401
    abnahme,
    abschlag,
    abschlagsentwurf,
    auftrag,
    fest,
    leistung,
    pos,
    projekt,
    rechnung,
)

pytestmark = pytest.mark.django_db


@pytest.fixture
def dach(projekt):  # noqa: F811
    return auftrag(projekt, leistung('10', 'Dach', '1', '10000'))


def _klick(client, beleg):
    return client.get(reverse('admin:faktura_auftrag_detail_abschlag',
                              args=[beleg.pk]))


def test_oeffnet_die_maske_mit_projekt(dach, admin_client):
    antwort = _klick(admin_client, dach)

    assert antwort.url == (reverse('admin:faktura_abschlagsrechnung_add')
                           + f'?projekt={dach.projekt_id}')
    assert (f'<option value="{dach.projekt_id}" selected'
            in admin_client.get(antwort.url).content.decode())


def test_fuehrt_zum_vorhandenen_entwurf(dach, admin_client):
    entwurf = abschlagsentwurf(dach.projekt,
                               leistung('10', 'Abschlag', '1', '3000'))

    assert f'/{entwurf.pk}/' in _klick(admin_client, dach).url


def test_nicht_nach_der_schlussrechnung(dach, admin_client):
    abschlag(dach.projekt, leistung('10', 'Dach', '1', '10000',
                                    pos(dach, '10')))
    fest(rechnung(abnahme(dach)))

    assert _klick(admin_client, dach).status_code == 403


@pytest.mark.parametrize('berechnet', [False, True])
def test_wieder_geoeffneten_auftrag_loeschen(dach, admin_client, berechnet):
    if berechnet:
        abschlag(dach.projekt, leistung('10', 'Dach', '1', '3000',
                                        pos(dach, '10')))
    services.beleg_wiedereroeffnen(beleg_id=dach.pk)

    admin_client.post(reverse('admin:faktura_auftrag_delete',
                              args=[dach.pk]), {'post': 'yes'})

    assert Beleg.objects.filter(pk=dach.pk).exists() is berechnet
    if berechnet:
        with pytest.raises(ProtectedError):
            Beleg.objects.get(pk=dach.pk).delete()


def test_fehlende_bestaetigung_ist_markiert(dach, admin_client,
                                             mit_bestaetigung):
    """„Nur festschreiben“ ohne Haken und ohne Empfänger. Regression: Rot war
    der Empfänger, den nur der Mailversand braucht."""
    abschlag(dach.projekt, leistung('10', 'Dach', '1', '3000',
                                    pos(dach, '10')))
    s = rechnung(abnahme(dach))
    adresse = reverse('admin:faktura_schlussrechnung_detail_versenden',
                      args=[s.pk])

    antwort = admin_client.post(adresse, {'nur_festschreiben': '1', 'an': ''})

    inhalt = antwort.content.decode()
    s.refresh_from_db()
    assert s.ist_entwurf
    assert not antwort.context['form'].errors
    haken = inhalt.split('name="betrag_bestaetigt"')[1].split('>')[0]
    assert 'aria-invalid' in haken and 'checked' not in haken
