"""Monatsliste als PDF und Ablage im Archiv beim Monatsabschluss."""

import hashlib
import io
from datetime import date, time
from unittest.mock import patch

import pytest
from django.core.management import call_command
from django.urls import reverse
from pypdf import PdfReader

from arbeitszeit import abschluss, archiv, monat, pdf
from arbeitszeit.models import Arbeitstag, Monatslistendokument
from core import gruppen
from faktura.archiv import Ablage, ArchivFehler, Metadaten
from faktura.models import Firma

NOV = monat.Monat(2026, 11)
PDF = reverse('arbeitszeit_pdf')
LISTE = reverse('arbeitszeit_monatsliste')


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
    return Firma.objects.create(name='Holzbau Huber', strasse='Weg 1',
                                plz='84028', ort='Landshut')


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
def eingerichtet(settings):
    settings.PAPERLESS_URL = 'http://archiv.invalid'
    settings.PAPERLESS_TOKEN = 'geheim'
    settings.PAPERLESS_ARCHIVIERUNG = True
    settings.PAPERLESS_TIMEOUT = 1
    settings.PAPERLESS_WARTEZEIT = 0
    settings.PAPERLESS_SPEICHERPFAD = ''
    return settings


def zwei_tage(person):
    """Je 7:00 bis 16:00 mit 30 Minuten Pause: 2 × 8:30 = 17:00 Stunden."""
    for tag in (3, 4):
        Arbeitstag.objects.create(benutzer=person, datum=date(2026, 11, tag),
                                  beginn=time(7), ende=time(16),
                                  pause_minuten=30)


def pdf_text(daten: bytes) -> str:
    return ''.join(seite.extract_text() for seite in
                   PdfReader(io.BytesIO(daten)).pages)


# ── PDF ───────────────────────────────────────────────────────────────────

def test_dateiname(hans, django_user_model):
    assert (pdf.dateiname(monat.monatsliste(hans, NOV))
            == 'Arbeitszeit_2026-11_14_Hans_Halle.pdf')
    joerg = django_user_model.objects.create_user(
        username='joerg', first_name='Jörg', last_name='Müßig')
    assert (pdf.dateiname(monat.monatsliste(joerg, NOV))
            == 'Arbeitszeit_2026-11_Joerg_Muessig.pdf')


def test_pdf_enthaelt_kopf_tage_und_summe(hans, firma):
    zwei_tage(hans)
    text = pdf_text(pdf.monatsliste_als_pdf(monat.monatsliste(hans, NOV)))
    for erwartet in ('Holzbau Huber', 'Hans Halle', '14', 'November 2026',
                     'Di 03.11.', '7:00', '16:00', '0:30', '8:30',
                     '17:00', '17,00'):
        assert erwartet in text


def test_pdf_herunterladen(leitung, hans):
    zwei_tage(hans)
    antwort = leitung.get(PDF, {'monat': NOV.text, 'person': hans.pk})
    assert antwort.status_code == 200
    assert antwort['Content-Type'] == 'application/pdf'
    assert 'Arbeitszeit_2026-11_14_Hans_Halle.pdf' in antwort[
        'Content-Disposition']
    assert antwort.content.startswith(b'%PDF')


def test_pdf_ohne_recht_nur_die_eigene_liste(halle, hans):
    antwort = halle.get(PDF, {'monat': NOV.text, 'person': hans.pk})
    assert antwort.status_code == 200
    assert 'Hans' not in antwort['Content-Disposition']


def test_personenseite_verweist_auf_das_pdf(leitung, hans):
    zwei_tage(hans)
    antwort = leitung.get(LISTE, {'monat': NOV.text, 'person': hans.pk})
    assert antwort.context['pdf_url'].startswith(PDF)


# ── Ablage beim Abschluss ─────────────────────────────────────────────────

def test_abschluss_legt_je_person_ein_pdf_ab(hans, anna, django_user_model):
    zwei_tage(hans)
    zwei_tage(anna)
    django_user_model.objects.create_user(username='ohne_tage')

    abschluss.abschliessen(NOV, anna)

    dokumente = Monatslistendokument.objects.order_by('benutzer__last_name')
    assert [d.benutzer for d in dokumente] == [anna, hans]
    for dokument in dokumente:
        assert dokument.monat == date(2026, 11, 1)
        with dokument.pdf.open('rb') as datei:
            inhalt = datei.read()
        assert hashlib.sha256(inhalt).hexdigest() == dokument.pdf_sha256
        assert '17:00' in pdf_text(inhalt)


def test_erneuter_abschluss_legt_ein_weiteres_pdf_ab(hans):
    zwei_tage(hans)
    abschluss.abschliessen(NOV, hans)
    erstes = Monatslistendokument.objects.get()
    abschluss.oeffnen(NOV, hans)
    Arbeitstag.objects.create(benutzer=hans, datum=date(2026, 11, 5),
                              beginn=time(7), ende=time(12))
    abschluss.abschliessen(NOV, hans)

    assert Monatslistendokument.objects.count() == 2
    assert Monatslistendokument.objects.filter(pk=erstes.pk).exists()
    neues = Monatslistendokument.objects.exclude(pk=erstes.pk).get()
    with neues.pdf.open('rb') as datei:
        # 17:00 plus 5:00 = 22:00
        assert '22:00' in pdf_text(datei.read())


def test_ohne_pdf_kein_abschluss(hans):
    zwei_tage(hans)
    with patch('arbeitszeit.pdf.monatsliste_als_pdf',
               side_effect=RuntimeError('kein Pango')), \
            pytest.raises(RuntimeError):
        abschluss.abschliessen(NOV, hans)
    assert not abschluss.ist_abgeschlossen(NOV)
    assert not Monatslistendokument.objects.exists()


@pytest.mark.parametrize('warten_beim_festschreiben', [False, True])
def test_archivierung_nach_dem_commit(hans, anna, settings,
                                      django_capture_on_commit_callbacks,
                                      warten_beim_festschreiben):
    """Je Monatsliste ein Upload ohne Warten, auch mit
    ``PAPERLESS_WARTEN_BEIM_FESTSCHREIBEN``, weil sich die Wartezeit mit
    der Zahl der Personen im Request addiert."""
    settings.PAPERLESS_WARTEN_BEIM_FESTSCHREIBEN = warten_beim_festschreiben
    zwei_tage(hans)
    zwei_tage(anna)
    with patch('arbeitszeit.archiv.archivieren') as archivieren, \
            django_capture_on_commit_callbacks(execute=True):
        abschluss.abschliessen(NOV, hans)
    assert sorted(a.args[0] for a in archivieren.call_args_list) == sorted(
        Monatslistendokument.objects.values_list('pk', flat=True))
    assert all(a.kwargs == {'warten': False}
               for a in archivieren.call_args_list)


def test_abgelegtes_pdf_nur_fuer_berechtigte(client, konto, hans):
    zwei_tage(hans)
    abschluss.abschliessen(NOV, hans)
    adresse = reverse('arbeitszeit_abgelegtes_pdf',
                      args=[Monatslistendokument.objects.get().pk])

    client.force_login(konto(gruppen.ARBEITSZEIT, 'halle'))
    assert client.get(adresse).status_code == 404
    client.force_login(konto(gruppen.PROJEKTLEITUNG, 'leitung'))
    antwort = client.get(adresse)
    assert antwort.status_code == 200
    assert b''.join(antwort.streaming_content).startswith(b'%PDF')


# ── Archiv ────────────────────────────────────────────────────────────────

@pytest.fixture
def dokument(hans):
    zwei_tage(hans)
    abschluss.abschliessen(NOV, hans)
    return Monatslistendokument.objects.get()


def test_archivieren_uebergibt_titel_und_datum(eingerichtet, dokument):
    with patch('faktura.archiv.ablegen',
               return_value=Ablage(aufgabe='aufgabe-1')) as ab, \
            patch('faktura.archiv.aufgabe_abfragen',
                  return_value=('success', 815, '')):
        ergebnis = archiv.archivieren(dokument.pk)

    name, inhalt, metadaten = ab.call_args.args
    assert name.startswith('Arbeitszeit_2026-11_14_Hans_Halle')
    assert inhalt.startswith(b'%PDF')
    assert metadaten == Metadaten(
        titel='Arbeitszeit November 2026 Hans Halle (14)',
        dokumenttyp='Arbeitszeitnachweis', datum=date(2026, 11, 30),
        person='Hans Halle', personalnummer='14')
    dokument.refresh_from_db()
    assert (ergebnis.archiv_id, dokument.archiv_id) == (815, 815)
    assert dokument.archiv_aufgabe == ''
    assert dokument.archiviert_am is not None


def test_synchrones_archiv_vermerkt_sofort(eingerichtet, dokument):
    """Liefert das Archiv die ID beim Upload (Nextcloud), entsteht keine
    Aufgabe und keine Abfrage."""
    with patch('faktura.archiv.ablegen',
               return_value=Ablage(archiv_id=900)), \
            patch('faktura.archiv.aufgabe_abfragen') as frage:
        ergebnis = archiv.archivieren(dokument.pk, warten=False)

    frage.assert_not_called()
    dokument.refresh_from_db()
    assert (ergebnis.archiv_id, dokument.archiv_id) == (900, 900)
    assert dokument.archiv_aufgabe == ''
    assert dokument.archiviert_am is not None


def test_archivieren_ist_idempotent(eingerichtet, dokument):
    Monatslistendokument.objects.filter(pk=dokument.pk).update(
        archiv_id=815)
    with patch('faktura.archiv.ablegen') as ab:
        archiv.archivieren(dokument.pk)
    ab.assert_not_called()


def test_offene_aufgabe_wird_nicht_erneut_hochgeladen(eingerichtet, dokument):
    Monatslistendokument.objects.filter(pk=dokument.pk).update(
        archiv_aufgabe='aufgabe-1')
    with patch('faktura.archiv.ablegen') as ab, \
            patch('faktura.archiv.aufgabe_abfragen',
                  return_value=('pending', None, '')):
        ergebnis = archiv.archivieren(dokument.pk)
    ab.assert_not_called()
    assert ergebnis.archiv_aufgabe == 'aufgabe-1'


def test_abgelehnte_aufgabe_wird_freigegeben(eingerichtet, dokument):
    with patch('faktura.archiv.ablegen',
               return_value=Ablage(aufgabe='aufgabe-1')), \
            patch('faktura.archiv.aufgabe_abfragen',
                  return_value=('failure', None, 'Duplikat')), \
            pytest.raises(ArchivFehler):
        archiv.archivieren(dokument.pk)
    dokument.refresh_from_db()
    assert (dokument.archiv_aufgabe, dokument.archiv_id) == ('', None)


def test_ohne_archiv_bleibt_das_dokument_liegen(dokument):
    with patch('faktura.archiv.ablegen') as ab:
        archiv.archivieren(dokument.pk)
    ab.assert_not_called()


def test_nachlauf(eingerichtet, dokument):
    with patch('arbeitszeit.archiv.archivieren') as archivieren:
        call_command('arbeitszeit_archivieren', stdout=io.StringIO())
    archivieren.assert_called_once_with(dokument.pk, warten=False)
