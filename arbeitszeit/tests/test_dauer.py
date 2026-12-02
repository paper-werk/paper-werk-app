"""Dauer eines Arbeitstags (R-193) und Prüfungen am Modell."""

from datetime import date, time

import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction

from arbeitszeit.models import Arbeitstag, dauer_in_minuten

TAG = date(2026, 12, 2)


@pytest.mark.parametrize('beginn, ende, pause, erwartet', [
    (time(7, 0), time(16, 0), 0, 540),
    # R-193: Pause wird abgezogen.
    (time(7, 0), time(16, 0), 45, 495),
    (time(6, 58), time(16, 5), 45, 502),
    # Ohne Ende: Person ist noch anwesend.
    (time(7, 0), None, 30, 0),
    (time(0, 0), time(23, 59), 0, 1439),
])
def test_dauer_in_minuten(beginn, ende, pause, erwartet):
    assert dauer_in_minuten(beginn, ende, pause) == erwartet


def test_sekunden_zaehlen_nicht():
    assert dauer_in_minuten(time(7, 0, 59), time(8, 0, 1), 0) == 60


@pytest.fixture
def person(django_user_model):
    return django_user_model.objects.create_user(username='zimmerer')


def test_save_speichert_die_dauer(person):
    tag = Arbeitstag.objects.create(benutzer=person, datum=TAG,
                                    beginn=time(7, 0), ende=time(16, 0),
                                    pause_minuten=30)
    tag.refresh_from_db()
    assert tag.dauer_minuten == 510
    assert tag.dauer == '8:30'


def test_ende_nachtragen_rechnet_neu(person):
    tag = Arbeitstag.objects.create(benutzer=person, datum=TAG,
                                    beginn=time(7, 0), pause_minuten=30)
    assert tag.dauer_minuten == 0
    tag.ende = time(15, 30)
    tag.save()
    tag.refresh_from_db()
    assert tag.dauer_minuten == 480


def test_ende_vor_beginn_wird_abgelehnt(person):
    tag = Arbeitstag(benutzer=person, datum=TAG, beginn=time(16, 0),
                     ende=time(7, 0))
    with pytest.raises(ValidationError) as fehler:
        tag.full_clean()
    assert 'ende' in fehler.value.message_dict


def test_ende_vor_beginn_sperrt_auch_die_datenbank(person):
    with pytest.raises(IntegrityError), transaction.atomic():
        Arbeitstag.objects.create(benutzer=person, datum=TAG,
                                  beginn=time(16, 0), ende=time(7, 0))


@pytest.mark.parametrize('pause', [540, 600])
def test_pause_nicht_laenger_als_anwesenheit(person, pause):
    tag = Arbeitstag(benutzer=person, datum=TAG, beginn=time(7, 0),
                     ende=time(16, 0), pause_minuten=pause)
    with pytest.raises(ValidationError) as fehler:
        tag.full_clean()
    assert 'pause_minuten' in fehler.value.message_dict


def test_ein_tag_je_person(person):
    Arbeitstag.objects.create(benutzer=person, datum=TAG, beginn=time(7, 0))
    zweiter = Arbeitstag(benutzer=person, datum=TAG, beginn=time(8, 0))
    with pytest.raises(ValidationError) as fehler:
        zweiter.full_clean()
    assert 'datum' in fehler.value.message_dict


def test_aendern_desselben_tags_ist_kein_doppel(person):
    tag = Arbeitstag.objects.create(benutzer=person, datum=TAG,
                                    beginn=time(7, 0))
    tag.ende = time(12, 0)
    tag.full_clean()


def test_aenderungen_stehen_in_der_geschichte(person):
    tag = Arbeitstag.objects.create(benutzer=person, datum=TAG,
                                    beginn=time(7, 0))
    tag.ende = time(16, 0)
    tag.save()
    assert tag.history.count() == 2
    assert tag.history.first().ende == time(16, 0)
