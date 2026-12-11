"""Monatsliste (R-195, R-196) und LODAS-Datei (R-197)."""

from datetime import date, datetime, time
from decimal import Decimal

import pytest
from django.urls import reverse
from django.utils import timezone

from arbeitszeit import lodas, monat
from arbeitszeit.models import Arbeitstag, Monatsabschluss
from core import gruppen
from faktura.models import Firma

DEZ = monat.Monat(2026, 12)
HEUTE = date(2027, 1, 5)


def tag(person, datum, beginn, ende, pause=0, angelegt=None):
    eintrag = Arbeitstag.objects.create(benutzer=person, datum=datum,
                                        beginn=beginn, ende=ende,
                                        pause_minuten=pause)
    if angelegt:
        Arbeitstag.objects.filter(pk=eintrag.pk).update(angelegt_am=datetime(
            angelegt.year, angelegt.month, angelegt.day, 12,
            tzinfo=timezone.get_current_timezone()))
        eintrag.refresh_from_db()
    return eintrag


@pytest.fixture
def hans(django_user_model):
    return django_user_model.objects.create_user(
        username='hans', first_name='Hans', last_name='Halle',
        personalnummer='14')


@pytest.fixture
def anna(django_user_model):
    return django_user_model.objects.create_user(
        username='anna', first_name='Anna', last_name='Adler',
        personalnummer='7')


@pytest.fixture
def firma(db):
    return Firma.objects.create(
        name='Holzbau', strasse='Weg 1', plz='84028', ort='Landshut',
        datev_beraternummer='1234567', datev_mandantennummer='12345',
        lohnart_arbeitszeit='200')


# ── Monat ─────────────────────────────────────────────────────────────────

def test_monat_blaettern_ueber_den_jahreswechsel():
    assert DEZ.nachher == monat.Monat(2027, 1)
    assert monat.Monat(2027, 1).vorher == DEZ
    assert (DEZ.erster, DEZ.letzter) == (date(2026, 12, 1), date(2026, 12, 31))


@pytest.mark.parametrize('text, erwartet', [
    ('2026-02', monat.Monat(2026, 2)),
    ('2026-13', monat.Monat(2027, 1)),
    ('', monat.Monat(2027, 1)),
    ('quatsch', monat.Monat(2027, 1)),
])
def test_monat_aus_text(text, erwartet):
    assert monat.Monat.aus_text(text, HEUTE) == erwartet


# ── Monatsliste ───────────────────────────────────────────────────────────

def test_monatsliste_hat_jeden_kalendertag(hans):
    tag(hans, date(2026, 12, 2), time(7), time(16), 30)
    liste = monat.monatsliste(hans, DEZ, HEUTE)
    assert len(liste.zeilen) == 31
    assert liste.zeilen[1].tag is not None
    assert liste.zeilen[5].wochenende  # Sa 06.12.2026


def test_monatssumme(hans):
    """R-195: Summe der Dauer, Tage ohne Ende mit 0, Nachbarmonate nicht."""
    tag(hans, date(2026, 12, 1), time(7), time(16), 30)       # 510
    tag(hans, date(2026, 12, 2), time(6, 45), time(15), 45)   # 450
    tag(hans, date(2026, 12, 3), time(7), None)               # 0
    tag(hans, date(2026, 11, 30), time(7), time(16), 30)
    tag(hans, date(2027, 1, 1), time(7), time(16), 30)
    liste = monat.monatsliste(hans, DEZ, HEUTE)
    assert liste.summe_minuten == 960
    assert liste.arbeitstage == 3


@pytest.mark.parametrize('angelegt, nach_frist', [
    (date(2026, 12, 2), False),
    (date(2026, 12, 9), False),   # siebter Kalendertag danach
    (date(2026, 12, 10), True),
])
def test_befund_nach_frist(hans, angelegt, nach_frist):
    eintrag = tag(hans, date(2026, 12, 2), time(7), time(16),
                  angelegt=angelegt)
    assert (monat.NACH_FRIST in monat.befunde(eintrag, HEUTE)) is nach_frist


def test_befund_ohne_ende_nur_fuer_vergangene_tage(hans):
    gestern = tag(hans, date(2027, 1, 4), time(7), None)
    heute = tag(hans, HEUTE, time(7), None)
    assert monat.befunde(gestern, HEUTE) == [monat.OHNE_ENDE]
    assert monat.befunde(heute, HEUTE) == []


def test_monatssummen_je_person(hans, anna):
    # Angelegt am Tag selbst, damit kein Befund "nach Frist" (R-196) vom
    # Datum des Testlaufs abhängt.
    tag(hans, date(2026, 12, 1), time(7), time(16), 30,
        angelegt=date(2026, 12, 1))
    tag(hans, date(2026, 12, 2), time(7), None, angelegt=date(2026, 12, 2))
    tag(anna, date(2026, 12, 1), time(8), time(12),
        angelegt=date(2026, 12, 1))
    summen = {s.person: s for s in monat.monatssummen(DEZ, HEUTE)}
    assert (summen[hans].arbeitstage, summen[hans].summe_minuten,
            summen[hans].befunde) == (2, 510, 1)
    assert (summen[anna].arbeitstage, summen[anna].summe_minuten,
            summen[anna].befunde) == (1, 240, 0)
    assert [s.person for s in monat.monatssummen(DEZ, HEUTE)] == [anna, hans]


# ── Stunden (R-197) ──────────────────────────────────────────────────────

@pytest.mark.parametrize('minuten, erwartet', [
    (0, '0,00'),
    (1, '0,02'),
    (10, '0,17'),
    (30, '0,50'),
    (500, '8,33'),
    (9600, '160,00'),
    (9601, '160,02'),
])
def test_stunden_kaufmaennisch_auf_zwei_stellen(minuten, erwartet):
    assert lodas.stunden_text(minuten) == erwartet


def test_monatssumme_wird_einmal_gerundet(hans):
    """Drei Tage zu 8:20 sind 25:00, nicht dreimal 8,33."""
    for t in (1, 2, 3):
        tag(hans, date(2026, 12, t), time(7), time(15, 20))
    summe = monat.monatssummen(DEZ, HEUTE)[0].summe_minuten
    assert lodas.stunden(summe) == Decimal('25.00')


# ── Datei ────────────────────────────────────────────────────────────────

def zeilen(datei):
    text = datei.inhalt.decode('cp1252')
    assert text.endswith('\r\n')
    assert '\n' not in text.replace('\r\n', '')
    return text.split('\r\n')[:-1]


def test_dateiaufbau(firma, hans, anna):
    tag(hans, date(2026, 12, 1), time(7), time(16), 30)
    tag(hans, date(2026, 12, 2), time(7), time(15, 20))
    tag(anna, date(2026, 12, 1), time(8), time(12))
    datei = lodas.datei(DEZ)

    assert zeilen(datei) == [
        '[Allgemein]',
        'Ziel=LODAS',
        'BeraterNr=1234567',
        'MandantenNr=12345',
        'Feldtrennzeichen=;',
        'Zahlenkomma=,',
        'Datumsformat=TT.MM.JJJJ',
        '',
        '[Satzbeschreibung]',
        '1;u_lod_bwd_buchung_standard;abrechnung_zeitraum#bwd;pnr#bwd;'
        'la_eigene#bwd;bs_nr#bwd;bs_wert_butab#bwd;',
        '',
        '[Bewegungsdaten]',
        '1;01.12.2026;7;200;1;4,00;',
        '1;01.12.2026;14;200;1;16,83;',
    ]
    assert datei.name == 'LODAS_1234567_12345_2026-12.txt'
    assert datei.personen == 2


def test_ohne_gueltige_personalnummer_nicht_in_der_datei(
        firma, hans, django_user_model):
    ohne = django_user_model.objects.create_user(
        username='ohne', first_name='Otto', last_name='Ohne')
    lang = django_user_model.objects.create_user(
        username='lang', first_name='Lena', last_name='Lang',
        personalnummer='123456')
    for person in (hans, ohne, lang):
        tag(person, date(2026, 12, 1), time(7), time(16))
    datei = lodas.datei(DEZ)
    assert [z for z in zeilen(datei) if z.startswith('1;01.')] == [
        '1;01.12.2026;14;200;1;9,00;']
    assert {a.name for a in datei.ausgelassen} == {'Otto Ohne', 'Lena Lang'}


def test_ohne_stunden_keine_zeile(firma, hans):
    tag(hans, date(2026, 12, 1), time(7), None)
    assert not [z for z in zeilen(lodas.datei(DEZ)) if z.startswith('1;01.')]


def test_fehlende_angaben(db):
    assert lodas.fehlende_angaben(None) == ['Firma']
    firma = Firma(name='Holzbau', datev_beraternummer='1234567')
    assert len(lodas.fehlende_angaben(firma)) == 2


# ── Seiten ────────────────────────────────────────────────────────────────

LISTE = reverse('arbeitszeit_monatsliste')
DOWNLOAD = reverse('arbeitszeit_lodas')


@pytest.fixture
def halle(client, konto):
    person = konto(gruppen.ARBEITSZEIT, 'halle')
    client.force_login(person)
    client.person = person
    return client


@pytest.fixture
def leitung(client, konto):
    client.force_login(konto(gruppen.PROJEKTLEITUNG, 'leitung'))
    return client


def test_ohne_recht_nur_die_eigene_liste(halle, hans):
    tag(hans, date(2026, 12, 1), time(7), time(16))
    antwort = halle.get(LISTE, {'monat': '2026-12', 'person': hans.pk})
    assert antwort.status_code == 200
    assert antwort.context['person'] == halle.person
    assert antwort.context['liste'].arbeitstage == 0


def test_ohne_recht_kein_download(halle, firma):
    assert halle.get(DOWNLOAD, {'monat': '2026-12'}).status_code == 403


def test_leitung_sieht_die_uebersicht(leitung, hans, anna):
    tag(hans, date(2026, 12, 1), time(7), time(16))
    tag(anna, date(2026, 12, 1), time(7), time(16))
    antwort = leitung.get(LISTE, {'monat': '2026-12'})
    assert len(antwort.context['zeilen']) == 2


def test_download(leitung, firma, hans):
    tag(hans, date(2026, 12, 1), time(7), time(16), 30)
    Monatsabschluss.objects.create(monat=DEZ.erster, abgeschlossen=True)
    antwort = leitung.get(DOWNLOAD, {'monat': '2026-12'})
    assert antwort.status_code == 200
    assert 'LODAS_1234567_12345_2026-12.txt' in antwort['Content-Disposition']
    assert antwort.content.endswith(b'1;01.12.2026;14;200;1;8,50;\r\n')


def test_download_ohne_angaben_fuehrt_zur_liste(leitung, hans):
    antwort = leitung.get(DOWNLOAD, {'monat': '2026-12'})
    assert antwort.status_code == 302
    assert antwort['Location'].startswith(LISTE)
