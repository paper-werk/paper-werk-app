"""Monatsabschluss: Sperre auf allen Schreibwegen, Öffnen, LODAS-Bedingung.

Kein Test läuft als Superuser, weil der alle Rechte hat und Lücken in der
Rechteprüfung so nicht auffallen.
"""

from datetime import date, time

import pytest
from django.contrib.auth.hashers import make_password
from django.core.exceptions import ValidationError
from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from arbeitszeit import abschluss, monat, terminal
from arbeitszeit.models import Arbeitstag, MonatGesperrt, Monatsabschluss
from core import gruppen
from faktura.models import Firma

NOV = monat.Monat(2026, 11)
TAG = date(2026, 11, 10)
NACH_NOV = date(2026, 12, 1)

LISTE = reverse('arbeitszeit_monatsliste')
ABSCHLUSS = reverse('arbeitszeit_abschluss')
LODAS = reverse('arbeitszeit_lodas')
ANLEGEN = reverse('admin:arbeitszeit_arbeitstag_add')
ARBEITSTAGE = reverse('admin:arbeitszeit_arbeitstag_changelist')


def aendern(tag):
    return reverse('admin:arbeitszeit_arbeitstag_change', args=[tag.pk])


def loeschen(tag):
    return reverse('admin:arbeitszeit_arbeitstag_delete', args=[tag.pk])


def sperren(datum):
    """Schließt den Monat von ``datum`` ohne Service ab, auch den laufenden
    Monat, den ``abschluss.abschliessen`` ablehnt."""
    Monatsabschluss.objects.update_or_create(
        monat=datum.replace(day=1), defaults={'abgeschlossen': True})


@pytest.fixture
def hans(django_user_model):
    return django_user_model.objects.create_user(
        username='hans', first_name='Hans', last_name='Halle',
        personalnummer='14')


@pytest.fixture
def leitung(client, konto):
    person = konto(gruppen.PROJEKTLEITUNG, 'leitung')
    client.force_login(person)
    client.person = person
    return client


@pytest.fixture
def halle(client, konto):
    person = konto(gruppen.ARBEITSZEIT, 'halle')
    client.force_login(person)
    client.person = person
    return client


@pytest.fixture
def firma(db):
    return Firma.objects.create(
        name='Holzbau', strasse='Weg 1', plz='84028', ort='Landshut',
        datev_beraternummer='1234567', datev_mandantennummer='12345',
        lohnart_arbeitszeit='200')


def tag_von(person, datum=TAG):
    return Arbeitstag.objects.create(benutzer=person, datum=datum,
                                     beginn=time(7), ende=time(16),
                                     pause_minuten=30)


# ── Abschließen und Öffnen ────────────────────────────────────────────────

def test_abschliessen_haelt_benutzer_und_zeitpunkt_fest(hans):
    eintrag = abschluss.abschliessen(NOV, hans, heute=NACH_NOV)
    assert abschluss.ist_abgeschlossen(NOV)
    assert eintrag.monat == date(2026, 11, 1)
    assert eintrag.abgeschlossen_von == hans
    assert eintrag.abgeschlossen_am is not None
    assert eintrag.history.first().history_user == hans


@pytest.mark.parametrize('heute, erlaubt', [
    (date(2026, 11, 30), False),   # letzter Tag des Monats
    (date(2026, 12, 1), True),     # Erster des Folgemonats
])
def test_abschliessen_erst_nach_monatsende(hans, heute, erlaubt):
    assert abschluss.abschliessbar(NOV, heute) is erlaubt
    if erlaubt:
        abschluss.abschliessen(NOV, hans, heute=heute)
    else:
        with pytest.raises(abschluss.AbschlussFehler):
            abschluss.abschliessen(NOV, hans, heute=heute)
    assert abschluss.ist_abgeschlossen(NOV) is erlaubt


def test_zweimal_abschliessen_wird_abgelehnt(hans):
    abschluss.abschliessen(NOV, hans, heute=NACH_NOV)
    with pytest.raises(abschluss.AbschlussFehler):
        abschluss.abschliessen(NOV, hans, heute=NACH_NOV)


def test_oeffnen_ohne_abschluss_wird_abgelehnt(hans):
    with pytest.raises(abschluss.AbschlussFehler):
        abschluss.oeffnen(NOV, hans)


def test_offen_hebt_die_sperre_auf(hans, django_user_model):
    buero = django_user_model.objects.create_user(username='buero')
    abschluss.abschliessen(NOV, hans, heute=NACH_NOV)
    eintrag = abschluss.oeffnen(NOV, buero)

    assert not abschluss.ist_abgeschlossen(NOV)
    assert (eintrag.geoeffnet_von, eintrag.abgeschlossen_von) == (buero, hans)
    assert [h.history_user for h in eintrag.history.all()] == [buero, hans]
    tag_von(hans)  # wieder möglich


def test_erneut_abschliessen_nach_dem_oeffnen(hans):
    abschluss.abschliessen(NOV, hans, heute=NACH_NOV)
    abschluss.oeffnen(NOV, hans)
    abschluss.abschliessen(NOV, hans, heute=NACH_NOV)
    assert abschluss.ist_abgeschlossen(NOV)
    assert Monatsabschluss.objects.count() == 1


# ── Sperre im Modell ──────────────────────────────────────────────────────

def test_anlegen_im_abgeschlossenen_monat(hans):
    sperren(TAG)
    with pytest.raises(MonatGesperrt):
        tag_von(hans)
    assert not Arbeitstag.objects.exists()


def test_aendern_im_abgeschlossenen_monat(hans):
    tag = tag_von(hans)
    sperren(TAG)
    tag.ende = time(17)
    with pytest.raises(MonatGesperrt):
        tag.save()
    tag.refresh_from_db()
    assert tag.ende == time(16)


def test_loeschen_im_abgeschlossenen_monat(hans):
    tag = tag_von(hans)
    sperren(TAG)
    with pytest.raises(MonatGesperrt):
        tag.delete()
    with pytest.raises(MonatGesperrt), transaction.atomic():
        Arbeitstag.objects.all().delete()
    assert Arbeitstag.objects.count() == 1


@pytest.mark.parametrize('von, nach', [
    (TAG, date(2026, 12, 3)),           # heraus aus dem gesperrten Monat
    (date(2026, 12, 3), TAG),           # hinein
])
def test_verschieben_ueber_die_monatsgrenze(hans, von, nach):
    tag = tag_von(hans, von)
    sperren(TAG)
    tag.datum = nach
    with pytest.raises(MonatGesperrt):
        tag.save()


def test_andere_monate_bleiben_offen(hans):
    sperren(TAG)
    tag = tag_von(hans, date(2026, 10, 31))
    tag.ende = time(15)
    tag.save()
    tag_von(hans, date(2026, 12, 1)).delete()


def test_clean_meldet_die_sperre_am_datum(hans):
    sperren(TAG)
    tag = Arbeitstag(benutzer=hans, datum=TAG, beginn=time(7))
    with pytest.raises(ValidationError) as fehler:
        tag.full_clean()
    assert 'datum' in fehler.value.message_dict


# ── Schnittstelle für weitere Schreibwege ─────────────────────────────────

def test_speichern_meldet_monat_gesperrt(hans):
    sperren(TAG)
    with pytest.raises(MonatGesperrt) as fehler:
        abschluss.speichern(Arbeitstag(benutzer=hans, datum=TAG,
                                       beginn=time(7)))
    assert fehler.value.datum == TAG


def test_speichern_im_offenen_monat(hans):
    tag = abschluss.speichern(Arbeitstag(benutzer=hans, datum=TAG,
                                         beginn=time(7), ende=time(15, 30),
                                         pause_minuten=30))
    # 15:30 - 7:00 = 510 Minuten, minus 30 Minuten Pause
    assert tag.dauer_minuten == 480


def test_speichern_prueft_weiter_mit_full_clean(hans):
    with pytest.raises(ValidationError) as fehler:
        abschluss.speichern(Arbeitstag(benutzer=hans, datum=TAG,
                                       beginn=time(9), ende=time(8)))
    assert not isinstance(fehler.value, MonatGesperrt)


def test_loeschen_meldet_monat_gesperrt(hans):
    tag = tag_von(hans)
    sperren(TAG)
    with pytest.raises(MonatGesperrt):
        abschluss.loeschen(tag)
    assert Arbeitstag.objects.exists()


# ── Admin: Arbeitstage ────────────────────────────────────────────────────

def formular(**werte):
    daten = {'datum': '10.11.2026', 'beginn': '07:00', 'ende': '16:00',
             'pause_minuten': '30'}
    daten.update(werte)
    return daten


def test_admin_anlegen_im_abgeschlossenen_monat(leitung, hans):
    sperren(TAG)
    antwort = leitung.post(ANLEGEN, formular(benutzer=hans.pk))
    assert antwort.status_code == 200
    assert 'datum' in antwort.context['adminform'].form.errors
    assert not Arbeitstag.objects.exists()


def test_admin_aendern_im_abgeschlossenen_monat(leitung, hans):
    tag = tag_von(hans)
    sperren(TAG)
    assert leitung.get(aendern(tag)).status_code == 200  # lesen
    antwort = leitung.post(aendern(tag), formular(benutzer=hans.pk,
                                                  ende='18:00'))
    assert antwort.status_code == 403
    tag.refresh_from_db()
    assert tag.ende == time(16)


def test_admin_loeschen_im_abgeschlossenen_monat(leitung, hans):
    tag = tag_von(hans)
    sperren(TAG)
    assert leitung.post(loeschen(tag), {'post': 'yes'}).status_code == 403
    leitung.post(ARBEITSTAGE, {'action': 'delete_selected',
                               '_selected_action': [tag.pk], 'post': 'yes'})
    assert Arbeitstag.objects.filter(pk=tag.pk).exists()


def test_admin_loeschen_im_offenen_monat(leitung, hans):
    tag = tag_von(hans)
    sperren(date(2026, 10, 1))
    assert leitung.post(loeschen(tag), {'post': 'yes'}).status_code == 302
    assert not Arbeitstag.objects.exists()


def test_eigene_tage_im_abgeschlossenen_monat(halle):
    tag = tag_von(halle.person, date(2026, 11, 11))
    sperren(TAG)
    antwort = halle.post(ANLEGEN, formular())
    assert antwort.status_code == 200
    assert halle.post(aendern(tag), formular(datum='11.11.2026',
                                             ende='18:00')).status_code == 403
    assert Arbeitstag.objects.count() == 1


# ── Terminal ──────────────────────────────────────────────────────────────

@pytest.fixture
def geraet(client, konto):
    client.force_login(konto(gruppen.TERMINAL, 'terminal'))
    return client


def test_terminal_kommen_im_abgeschlossenen_monat(geraet, hans):
    sperren(timezone.localdate())
    seite = reverse('arbeitszeit_terminal_person', args=[hans.pk])
    assert geraet.post(seite, {'aktion': 'kommen'}).status_code == 400
    assert not Arbeitstag.objects.exists()


def test_terminal_gehen_und_korrektur_im_abgeschlossenen_monat(geraet, hans):
    hans.pin = make_password('4711')
    hans.save()
    heute = timezone.localdate()
    Arbeitstag.objects.create(benutzer=hans, datum=heute, beginn=time(0))
    sperren(heute)
    seite = reverse('arbeitszeit_terminal_person', args=[hans.pk])

    assert geraet.post(seite, {'aktion': 'gehen',
                               'pause': '0'}).status_code == 400
    assert geraet.post(seite, {'aktion': 'korrektur',
                               'pin': '4711'}).status_code == 400
    tag = Arbeitstag.objects.get()
    assert tag.ende is None


def test_terminal_korrigieren_meldet_die_sperre(hans):
    heute = timezone.localdate()
    Arbeitstag.objects.create(benutzer=hans, datum=heute, beginn=time(7),
                              ende=time(8))
    sperren(heute)
    with pytest.raises(MonatGesperrt):
        terminal.korrigieren(hans, heute)


# ── Seiten ────────────────────────────────────────────────────────────────

def test_abschliessen_und_oeffnen_ueber_die_seite(leitung):
    antwort = leitung.post(ABSCHLUSS, {'monat': NOV.text,
                                       'aktion': 'abschliessen'})
    assert antwort.status_code == 302
    assert abschluss.ist_abgeschlossen(NOV)
    assert Monatsabschluss.objects.get().abgeschlossen_von == leitung.person

    leitung.post(ABSCHLUSS, {'monat': NOV.text, 'aktion': 'oeffnen'})
    assert not abschluss.ist_abgeschlossen(NOV)
    antwort = leitung.get(LISTE, {'monat': NOV.text})
    assert antwort.context['abschliessbar']
    assert b'x-ref="abschliessen"' in antwort.content


def test_abschliessen_nur_mit_recht(halle):
    assert halle.post(ABSCHLUSS, {'monat': NOV.text,
                                  'aktion': 'abschliessen'}).status_code == 403
    assert not abschluss.ist_abgeschlossen(NOV)


def test_abschliessen_nicht_per_get(leitung):
    assert leitung.get(ABSCHLUSS, {'monat': NOV.text}).status_code == 405


def test_lodas_nur_fuer_abgeschlossene_monate(leitung, firma, hans):
    tag_von(hans)
    assert leitung.get(LODAS, {'monat': NOV.text}).status_code == 302
    abschluss.abschliessen(NOV, hans)
    antwort = leitung.get(LODAS, {'monat': NOV.text})
    assert antwort.status_code == 200
    # 9 Stunden minus 30 Minuten Pause = 8,50 Stunden
    assert antwort.content.endswith(b'1;01.11.2026;14;200;1;8,50;\r\n')
    abschluss.oeffnen(NOV, hans)
    assert leitung.get(LODAS, {'monat': NOV.text}).status_code == 302


def test_uebersicht_zeigt_den_abschluss(leitung, hans):
    tag_von(hans)
    abschluss.abschliessen(NOV, hans)
    antwort = leitung.get(LISTE, {'monat': NOV.text})
    assert antwort.context['abschluss'].abgeschlossen
