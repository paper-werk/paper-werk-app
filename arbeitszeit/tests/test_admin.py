"""Seite „Arbeitstage“ mit den Gruppen des Betriebs.

Kein Test läuft als Superuser, weil der alle Rechte hat und Lücken in der
Rechteprüfung so nicht auffallen.
"""

from datetime import date, time

import pytest
from django.urls import reverse

from arbeitszeit.models import Arbeitstag
from core import gruppen
from faktura.models import Firma

LISTE = reverse('admin:arbeitszeit_arbeitstag_changelist')
ANLEGEN = reverse('admin:arbeitszeit_arbeitstag_add')

TAG = date(2026, 12, 2)


def aendern(tag):
    return reverse('admin:arbeitszeit_arbeitstag_change', args=[tag.pk])


@pytest.fixture
def halle(client, konto):
    """Person, die nur ihre Arbeitszeit erfasst."""
    person = konto(gruppen.ARBEITSZEIT, 'halle')
    client.force_login(person)
    client.person = person
    return client


@pytest.fixture
def leitung(client, konto):
    person = konto(gruppen.PROJEKTLEITUNG, 'leitung')
    client.force_login(person)
    client.person = person
    return client


@pytest.fixture
def kollege(django_user_model):
    return django_user_model.objects.create_user(
        username='kollege', first_name='Karl', last_name='Kollege')


def formular(**werte):
    daten = {'datum': '02.12.2026', 'beginn': '07:00', 'ende': '16:00',
             'pause_minuten': '30'}
    daten.update(werte)
    return daten


def test_eigener_tag_gehoert_dem_angemeldeten(halle):
    antwort = halle.post(ANLEGEN, formular())
    assert antwort.status_code == 302
    tag = Arbeitstag.objects.get()
    assert tag.benutzer == halle.person
    assert tag.dauer_minuten == 510


def test_person_ist_ohne_recht_nicht_setzbar(halle, kollege):
    halle.post(ANLEGEN, formular(benutzer=kollege.pk))
    assert Arbeitstag.objects.get().benutzer == halle.person


def test_zweiter_eintrag_am_selben_tag_ist_ein_feldfehler(halle):
    halle.post(ANLEGEN, formular())
    antwort = halle.post(ANLEGEN, formular(beginn='08:00'))
    assert antwort.status_code == 200
    assert 'datum' in antwort.context['adminform'].form.errors
    assert Arbeitstag.objects.count() == 1


def test_ohne_recht_nur_eigene_tage(halle, kollege):
    Arbeitstag.objects.create(benutzer=kollege, datum=TAG, beginn=time(7, 0))
    eigener = Arbeitstag.objects.create(benutzer=halle.person, datum=TAG,
                                        beginn=time(7, 0))
    antwort = halle.get(LISTE)
    assert list(antwort.context['cl'].queryset) == [eigener]
    fremd = Arbeitstag.objects.get(benutzer=kollege)
    assert halle.get(aendern(fremd)).status_code == 302


def test_ohne_recht_kein_fremder_verlauf(halle, kollege):
    fremd = Arbeitstag.objects.create(benutzer=kollege, datum=TAG,
                                      beginn=time(7, 0))
    eigener = Arbeitstag.objects.create(benutzer=halle.person, datum=TAG,
                                        beginn=time(8, 0))

    def verlauf(tag):
        return halle.get(reverse('admin:arbeitszeit_arbeitstag_history',
                                 args=[tag.pk])).status_code

    assert verlauf(fremd) == 403
    assert verlauf(eigener) == 200


def test_ohne_recht_kein_loeschen(halle):
    tag = Arbeitstag.objects.create(benutzer=halle.person, datum=TAG,
                                    beginn=time(7, 0))
    adresse = reverse('admin:arbeitszeit_arbeitstag_delete', args=[tag.pk])
    assert halle.get(adresse).status_code == 403


def test_nur_arbeitszeit_sonst_nichts(halle):
    assert halle.get(reverse('admin:faktura_rechnung_changelist')).status_code == 403
    assert halle.get(
        reverse('admin:erfassung_erfassungszeile_changelist')).status_code == 403


def test_leitung_erfasst_fuer_andere(leitung, kollege):
    antwort = leitung.post(ANLEGEN, formular(benutzer=kollege.pk))
    assert antwort.status_code == 302
    assert Arbeitstag.objects.get().benutzer == kollege


def test_leitung_sieht_alle(leitung, kollege):
    Arbeitstag.objects.create(benutzer=kollege, datum=TAG, beginn=time(7, 0))
    Arbeitstag.objects.create(benutzer=leitung.person, datum=TAG,
                              beginn=time(7, 0))
    assert leitung.get(LISTE).context['cl'].result_count == 2


def test_pause_vorbelegt_aus_der_firma(halle):
    antwort = halle.get(ANLEGEN)
    assert antwort.context['adminform'].form.initial['pause_minuten'] == 30

    Firma.objects.create(name='Holzbau', strasse='Weg 1', plz='84028',
                         ort='Landshut', pause_vorgabe_minuten=45)
    antwort = halle.get(ANLEGEN)
    assert antwort.context['adminform'].form.initial['pause_minuten'] == 45


def test_summe_ueber_der_liste(leitung, kollege):
    """R-194: Summe der Dauer aller gefilterten Tage, ohne Tage ohne Ende."""
    Arbeitstag.objects.create(benutzer=kollege, datum=TAG,
                              beginn=time(7, 0), ende=time(16, 0),
                              pause_minuten=30)
    Arbeitstag.objects.create(benutzer=kollege, datum=date(2026, 12, 3),
                              beginn=time(6, 45), ende=time(15, 0),
                              pause_minuten=45)
    Arbeitstag.objects.create(benutzer=kollege, datum=date(2026, 12, 4),
                              beginn=time(7, 0))
    antwort = leitung.get(LISTE)
    assert antwort.context['zeitsumme'] == '16:00'

    antwort = leitung.get(LISTE, {'datum__day': '2', 'datum__month': '12',
                                  'datum__year': '2026'})
    assert antwort.context['zeitsumme'] == '8:30'


def test_veraltete_version_wird_nicht_gespeichert(halle):
    tag = Arbeitstag.objects.create(benutzer=halle.person, datum=TAG,
                                    beginn=time(7, 0))
    stand = tag.version
    tag.ende = time(12, 0)
    tag.save()

    antwort = halle.post(aendern(tag), formular(
        ende='16:00', version_beim_laden=str(stand)))
    assert antwort.status_code == 200
    tag.refresh_from_db()
    assert tag.ende == time(12, 0)


def test_neu_hinzufuegen_belegt_person_und_folgetag_vor(leitung, kollege):
    antwort = leitung.post(ANLEGEN, formular(benutzer=kollege.pk,
                                             _addanother='1'))
    assert antwort.status_code == 302
    folgemaske = leitung.get(antwort['Location'])
    vorbelegt = folgemaske.context['adminform'].form.initial
    assert str(vorbelegt['benutzer']) == str(kollege.pk)
    assert vorbelegt['datum'] == '03.12.2026'


def test_personenfilter_zeigt_namen(leitung, kollege, django_user_model):
    """Voller Name statt Benutzername; nur Personen mit Einträgen."""
    anna = django_user_model.objects.create_user(
        username='anna@example.invalid', first_name='Anna', last_name='Adler')
    django_user_model.objects.create_user(username='ohne-eintrag')
    for person in (kollege, anna):
        Arbeitstag.objects.create(benutzer=person, datum=TAG,
                                  beginn=time(7, 0))
    antwort = leitung.get(LISTE)
    filter_ = next(f for f in antwort.context['cl'].filter_specs
                   if getattr(f, 'field_path', '') == 'benutzer')
    assert filter_.lookup_choices == [(anna.pk, 'Anna Adler'),
                                      (kollege.pk, 'Karl Kollege')]


def test_ohne_recht_kein_personenfilter(halle):
    Arbeitstag.objects.create(benutzer=halle.person, datum=TAG,
                              beginn=time(7, 0))
    antwort = halle.get(LISTE)
    assert not any(getattr(f, 'field_path', '') == 'benutzer'
                   for f in antwort.context['cl'].filter_specs)


def test_text_wird_gespeichert(halle):
    halle.post(ANLEGEN, formular(text='Dachstuhl Musterweg\nAbbund'))
    assert Arbeitstag.objects.get().text == 'Dachstuhl Musterweg\nAbbund'


def test_text_in_der_liste(halle):
    Arbeitstag.objects.create(benutzer=halle.person, datum=TAG,
                              beginn=time(7, 0), text='Abbund Halle')
    assert 'Abbund Halle' in halle.get(LISTE).content.decode()


@pytest.fixture
def erzeugter_tag(leitung, kollege):
    return Arbeitstag.objects.create(
        benutzer=kollege, datum=TAG, beginn=time(7, 0), ende=time(16, 0),
        pause_minuten=30, text='aus Tätigkeiten', erzeugt=True)


def test_erzeugt_ist_per_post_nicht_setzbar(halle):
    halle.post(ANLEGEN, formular(erzeugt='on'))
    assert Arbeitstag.objects.get().erzeugt is False


def test_erzeugter_tag_oeffnet_nur_zum_lesen(leitung, erzeugter_tag):
    antwort = leitung.get(aendern(erzeugter_tag))
    assert antwort.status_code == 200
    assert not antwort.context['has_change_permission']


def test_erzeugter_tag_nicht_aenderbar(leitung, erzeugter_tag, kollege):
    leitung.post(aendern(erzeugter_tag), formular(
        benutzer=kollege.pk, ende='12:00',
        version_beim_laden=str(erzeugter_tag.version)))
    erzeugter_tag.refresh_from_db()
    assert erzeugter_tag.ende == time(16, 0)


def test_erzeugter_tag_nicht_loeschbar(leitung, erzeugter_tag):
    adresse = reverse('admin:arbeitszeit_arbeitstag_delete',
                      args=[erzeugter_tag.pk])
    assert leitung.post(adresse, {'post': 'yes'}).status_code == 403
    assert Arbeitstag.objects.filter(pk=erzeugter_tag.pk).exists()


def test_erzeugter_tag_nicht_per_sammelaktion_loeschbar(
        leitung, erzeugter_tag, kollege):
    normal = Arbeitstag.objects.create(benutzer=kollege, datum=date(2026, 12, 3),
                                       beginn=time(7, 0))
    leitung.post(LISTE, {'action': 'delete_selected', 'post': 'yes',
                         '_selected_action': [erzeugter_tag.pk, normal.pk]})
    assert Arbeitstag.objects.count() == 2