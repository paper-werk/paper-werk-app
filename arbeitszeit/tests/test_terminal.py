"""Terminal: Kommen, Gehen, PIN, Rechte."""

from datetime import date, datetime, time

import pytest
from django.contrib.auth.hashers import make_password
from django.urls import reverse
from django.utils import timezone

from arbeitszeit import terminal
from arbeitszeit.models import Arbeitstag
from core import gruppen
from faktura.models import Firma

UEBERSICHT = reverse('arbeitszeit_terminal')
TAG = date(2026, 12, 2)


def um(stunde, minute=0):
    return datetime(2026, 12, 2, stunde, minute,
                    tzinfo=timezone.get_current_timezone())


def seite(person):
    return reverse('arbeitszeit_terminal_person', args=[person.pk])


@pytest.fixture
def hans(django_user_model):
    return django_user_model.objects.create_user(
        username='hans', first_name='Hans', last_name='Halle',
        personalnummer='1002')


@pytest.fixture
def geraet(client, konto):
    """Angemeldet mit dem Konto des Terminals."""
    client.force_login(konto(gruppen.TERMINAL, 'terminal'))
    return client


@pytest.fixture
def mit_pin(db):
    return Firma.objects.create(name='Holzbau', strasse='Weg 1', plz='84028',
                                ort='Landshut', terminal_pin=True)


# ── Ablauf ────────────────────────────────────────────────────────────────

def test_kommen_legt_den_tag_an(hans):
    tag = terminal.kommen(hans, um(6, 58))
    assert (tag.datum, tag.beginn, tag.ende) == (TAG, time(6, 58), None)


def test_gehen_setzt_ende_pause_und_dauer(hans):
    terminal.kommen(hans, um(6, 58))
    tag = terminal.gehen(hans, 45, um(16, 5))
    tag.refresh_from_db()
    assert (tag.ende, tag.pause_minuten, tag.dauer_minuten) == (
        time(16, 5), 45, 502)


def test_zweimal_kommen_wird_abgelehnt(hans):
    terminal.kommen(hans, um(7))
    with pytest.raises(terminal.TerminalFehler):
        terminal.kommen(hans, um(8))
    assert Arbeitstag.objects.count() == 1


def test_gehen_ohne_kommen_wird_abgelehnt(hans):
    with pytest.raises(terminal.TerminalFehler):
        terminal.gehen(hans, 0, um(16))


def test_zweimal_gehen_wird_abgelehnt(hans):
    terminal.kommen(hans, um(7))
    terminal.gehen(hans, 30, um(16))
    with pytest.raises(terminal.TerminalFehler):
        terminal.gehen(hans, 30, um(17))
    assert Arbeitstag.objects.get().ende == time(16)


def test_gehen_in_derselben_minute_wird_abgelehnt(hans):
    terminal.kommen(hans, um(7))
    with pytest.raises(terminal.TerminalFehler):
        terminal.gehen(hans, 0, um(7))


def test_pause_laenger_als_anwesenheit_wird_abgelehnt(hans):
    terminal.kommen(hans, um(7))
    with pytest.raises(terminal.TerminalFehler):
        terminal.gehen(hans, 30, um(7, 20))
    assert Arbeitstag.objects.get().ende is None


@pytest.mark.parametrize('ende, erwartet', [
    (time(16), 30),
    # Anwesenheit nicht länger als die übliche Pause: 0.
    (time(7, 30), 0),
    (time(7, 31), 30),
])
def test_pause_beim_gehen(hans, ende, erwartet):
    tag = terminal.kommen(hans, um(7))
    assert terminal.pause_beim_gehen(tag, ende) == erwartet


def test_am_terminal_nur_aktive_mit_personalnummer(hans, django_user_model):
    django_user_model.objects.create_user(username='ohne-nummer')
    django_user_model.objects.create_user(
        username='ausgeschieden', personalnummer='0007', is_active=False)
    assert list(terminal.personen()) == [hans]


def test_staende(hans, django_user_model):
    anna = django_user_model.objects.create_user(
        username='anna', first_name='Anna', personalnummer='1003')
    terminal.kommen(hans, um(7))
    staende = {s.person: s.zustand for s in terminal.staende(TAG)}
    assert staende == {anna: 'offen', hans: 'anwesend'}


# ── PIN ───────────────────────────────────────────────────────────────────

def test_pin_richtig(hans):
    hans.pin = make_password('4711')
    terminal.pin_pruefen(hans, '4711')


def test_ohne_hinterlegte_pin_kein_buchen(hans):
    with pytest.raises(terminal.TerminalFehler):
        terminal.pin_pruefen(hans, '4711')


def test_nach_fuenf_fehlversuchen_gesperrt(hans):
    hans.pin = make_password('4711')
    for _ in range(terminal.FEHLVERSUCHE):
        with pytest.raises(terminal.TerminalFehler):
            terminal.pin_pruefen(hans, '0000')
    assert terminal.gesperrt(hans)
    with pytest.raises(terminal.TerminalFehler):
        terminal.pin_pruefen(hans, '4711')


def test_richtige_pin_setzt_den_zaehler_zurueck(hans):
    hans.pin = make_password('4711')
    for _ in range(terminal.FEHLVERSUCHE - 1):
        with pytest.raises(terminal.TerminalFehler):
            terminal.pin_pruefen(hans, '0000')
    terminal.pin_pruefen(hans, '4711')
    with pytest.raises(terminal.TerminalFehler):
        terminal.pin_pruefen(hans, '0000')
    assert not terminal.gesperrt(hans)


# ── Seiten ────────────────────────────────────────────────────────────────

def test_kommen_und_gehen_ueber_die_seite(geraet, hans):
    antwort = geraet.post(seite(hans), {'aktion': 'kommen'})
    assert antwort.status_code == 302
    assert Arbeitstag.objects.get().ende is None

    tag = Arbeitstag.objects.get()
    tag.beginn = time(0, 0)
    tag.save()
    antwort = geraet.post(seite(hans), {'aktion': 'gehen', 'pause': '0'})
    assert antwort.status_code == 302
    assert Arbeitstag.objects.get().ende is not None


def test_mit_pin_wird_ohne_pin_nicht_gebucht(geraet, hans, mit_pin):
    hans.pin = make_password('4711')
    hans.save()
    assert geraet.post(seite(hans), {'aktion': 'kommen'}).status_code == 400
    assert geraet.post(seite(hans), {'aktion': 'kommen',
                                     'pin': '1234'}).status_code == 400
    assert not Arbeitstag.objects.exists()

    antwort = geraet.post(seite(hans), {'aktion': 'kommen', 'pin': '4711'})
    assert antwort.status_code == 302
    assert Arbeitstag.objects.filter(benutzer=hans).exists()


def test_uebersicht_zeigt_die_personen(geraet, hans):
    antwort = geraet.get(UEBERSICHT)
    assert antwort.status_code == 200
    assert [k['person'] for k in antwort.context['kacheln']] == [hans]


def test_ohne_personalnummer_keine_seite(geraet, django_user_model):
    ohne = django_user_model.objects.create_user(username='ohne')
    assert geraet.get(seite(ohne)).status_code == 404


def test_terminalkonto_sieht_keine_liste(geraet):
    liste = reverse('admin:arbeitszeit_arbeitstag_changelist')
    assert geraet.get(liste).status_code == 403


def test_ohne_recht_kein_terminal(client, konto, hans):
    client.force_login(konto(gruppen.ARBEITSZEIT, 'halle'))
    assert client.get(UEBERSICHT).status_code == 403
    assert client.post(seite(hans), {'aktion': 'kommen'}).status_code == 403
    assert not Arbeitstag.objects.exists()


def test_ohne_anmeldung_zur_anmeldung(client, db):
    antwort = client.get(UEBERSICHT)
    assert antwort.status_code == 302
    assert reverse('admin:login') in antwort['Location']


# ── PIN im Benutzerformular ──────────────────────────────────────────────

def test_pin_wird_als_hash_gespeichert(verwaltung, hans):
    adresse = reverse('admin:core_user_change', args=[hans.pk])
    daten = {'username': hans.username, 'personalnummer': '1002',
             'neue_pin': '4711', 'is_active': 'on',
             'date_joined_0': '01.12.2026', 'date_joined_1': '08:00:00'}
    antwort = verwaltung.post(adresse, daten)
    assert antwort.status_code == 302, antwort.context['adminform'].form.errors
    hans.refresh_from_db()
    assert hans.pin and hans.pin != '4711'
    terminal.pin_pruefen(hans, '4711')

    daten.update(neue_pin='', pin_entfernen='on')
    verwaltung.post(adresse, daten)
    hans.refresh_from_db()
    assert hans.pin == ''


# ── Korrektur ─────────────────────────────────────────────────────────────

def test_korrektur_entfernt_zuerst_das_ende(hans):
    terminal.kommen(hans, um(7))
    terminal.gehen(hans, 30, um(16))
    terminal.korrigieren(hans, TAG)
    tag = Arbeitstag.objects.get()
    assert (tag.beginn, tag.ende, tag.pause_minuten, tag.dauer_minuten) == (
        time(7), None, 0, 0)


def test_korrektur_nach_kommen_entfernt_den_tag(hans):
    terminal.kommen(hans, um(7))
    terminal.korrigieren(hans, TAG)
    assert not Arbeitstag.objects.exists()
    assert Arbeitstag.history.filter(history_type='-').count() == 1


def test_korrektur_ohne_eintrag_wird_abgelehnt(hans):
    with pytest.raises(terminal.TerminalFehler):
        terminal.korrigieren(hans, TAG)


def test_korrektur_nur_fuer_heute(hans):
    terminal.kommen(hans, um(7))
    with pytest.raises(terminal.TerminalFehler):
        terminal.korrigieren(hans, date(2026, 12, 3))
    assert Arbeitstag.objects.exists()


def test_korrektur_verlangt_immer_die_pin(geraet, hans):
    """Auch ohne PIN-Abfrage beim Buchen."""
    hans.pin = make_password('4711')
    hans.save()
    geraet.post(seite(hans), {'aktion': 'kommen'})
    assert geraet.post(seite(hans), {'aktion': 'korrektur'}).status_code == 400
    assert geraet.post(seite(hans), {'aktion': 'korrektur',
                                     'pin': '1234'}).status_code == 400
    assert Arbeitstag.objects.exists()

    antwort = geraet.post(seite(hans), {'aktion': 'korrektur', 'pin': '4711'})
    assert antwort.status_code == 302
    assert not Arbeitstag.objects.exists()


def test_korrektur_ohne_hinterlegte_pin_nicht_moeglich(geraet, hans):
    geraet.post(seite(hans), {'aktion': 'kommen'})
    assert geraet.post(seite(hans), {'aktion': 'korrektur',
                                     'pin': '4711'}).status_code == 400
    assert Arbeitstag.objects.exists()
