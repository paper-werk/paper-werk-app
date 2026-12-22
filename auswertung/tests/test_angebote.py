"""Seite "Offene Angebote", Zwischenseite „Stand eintragen“ und die Aufgabe
auf der Startseite. Die Regeln prüft
``faktura/tests/test_angebotsverfolgung.py``."""

from datetime import timedelta
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.urls import reverse
from django.utils import timezone

from auswertung import aufgaben
from faktura import services
from faktura.models import (
    Angebotsergebnis,
    Angebotsverfolgung,
    Beleg,
    BelegTyp,
    Kontakt,
    Kontaktweg,
    Projekt,
)

pytestmark = pytest.mark.django_db

SEITE = reverse('offene_angebote')
STAND = reverse('admin:faktura_angebot_stand')
LISTE = reverse('admin:faktura_angebot_changelist')


@pytest.fixture
def projekt(db):
    kunde = Kontakt.anlegen(nummer='K-5500', name='Bauherr Huber',
                            strasse='Am Hang 3', plz='84028', ort='Landshut')
    Kontaktweg.objects.create(kontakt=kunde, art='telefon',
                              wert='0871 555 123')
    return Projekt.objects.create(nummer='2026-550', bezeichnung='Carport',
                                  kunde=kunde)


@pytest.fixture
def anlegen(projekt):
    """Ausgegebenes Angebot über 1.000,00 netto, ``tage`` alt."""
    def _anlegen(tage=20):
        beleg = services.beleg_anlegen(projekt=projekt, typ=BelegTyp.ANGEBOT,
                                       betreff='Carport')
        services.position_hinzufuegen(
            beleg=beleg, bezeichnung='Carport', menge=Decimal('1'),
            einheit='LS', einzelpreis=Decimal('1000.00'), steuersatz='19.00')
        beleg = services.beleg_festschreiben(beleg_id=beleg.pk)
        Beleg.objects.filter(pk=beleg.pk).update(
            belegdatum=timezone.localdate() - timedelta(days=tage))
        return Beleg.objects.get(pk=beleg.pk)
    return _anlegen


def _mit_rechten(client, *rechte):
    person = get_user_model().objects.create_user(
        'azubi', password='geheim12345', is_staff=True)
    person.user_permissions.set(Permission.objects.filter(
        content_type__app_label='faktura', codename__in=rechte))
    client.force_login(person)
    return client


class TestSeite:

    def test_faellige_und_offene_getrennt(self, buero, anlegen):
        faellig, frisch = anlegen(tage=20), anlegen(tage=3)

        antwort = buero.get(SEITE)

        assert [z['angebot'].beleg.pk for z in antwort.context['zeilen']] == [
            faellig.pk, frisch.pk]
        assert antwort.context['faellig'] == 1
        assert antwort.context['summe_faellig'] == Decimal('1000.00')
        assert antwort.context['summe_offen'] == Decimal('2000.00')

    def test_mit_telefon_des_kunden(self, buero, anlegen):
        anlegen()
        assert 'tel:0871 555 123' in buero.get(SEITE).content.decode()

    def test_leer(self, buero):
        assert buero.get(SEITE).context['zeilen'] == []

    def test_nur_mit_recht(self, client):
        assert _mit_rechten(client).get(SEITE).status_code == 403

    def test_ohne_aenderungsrecht_kein_eintragen(self, client, anlegen):
        anlegen()
        client = _mit_rechten(client, 'view_angebot')

        zeile, = client.get(SEITE).context['zeilen']
        assert zeile['stand_url'] == ''

    def test_trefferquote_nur_mit_recht_auf_auswertungen(self, client,
                                                         anlegen):
        anlegen()
        client = _mit_rechten(client, 'view_angebot')
        assert client.get(SEITE).context['erfolg'] is None

    def test_trefferquote_fuer_die_leitung(self, leitung, anlegen):
        services.angebotsstand_eintragen(angebot_ids=[anlegen().pk],
                                         ergebnis=Angebotsergebnis.PREIS)
        assert leitung.get(SEITE).context['erfolg'].quote == 0


class TestEintragen:

    def test_von_der_seite_und_zurueck(self, buero, anlegen):
        angebot = anlegen()
        zeile, = buero.get(SEITE).context['zeilen']
        assert buero.get(zeile['stand_url']).status_code == 200

        antwort = buero.post(zeile['stand_url'], {
            'ergebnis': 'preis', 'wiedervorlage_am': '',
            'notiz': 'Zimmerei im Ort war billiger', 'zurueck': SEITE})

        assert (antwort.status_code, antwort.url) == (302, SEITE)
        eintrag = Angebotsverfolgung.objects.get(angebot=angebot)
        assert eintrag.ergebnis == Angebotsergebnis.PREIS
        assert eintrag.notiz == 'Zimmerei im Ort war billiger'
        assert buero.get(SEITE).context['zeilen'] == []

    def test_wiedervorlage(self, buero, anlegen):
        angebot = anlegen()
        morgen = timezone.localdate() + timedelta(days=1)

        buero.post(f'{STAND}?angebote={angebot.pk}', {
            'ergebnis': '', 'wiedervorlage_am': f'{morgen:%d.%m.%Y}',
            'notiz': ''})

        assert buero.get(SEITE).context['faellig'] == 0

    def test_vorhandener_eintrag_steht_im_formular(self, buero, anlegen):
        angebot = anlegen()
        services.angebotsstand_eintragen(
            angebot_ids=[angebot.pk], ergebnis=Angebotsergebnis.TERMIN,
            notiz='erst 2027')

        werte = buero.get(
            f'{STAND}?angebote={angebot.pk}').context['form'].initial

        assert (werte['ergebnis'], werte['notiz']) == ('termin', 'erst 2027')

    def test_kein_ruecksprung_auf_fremde_adressen(self, buero, anlegen):
        angebot = anlegen()

        antwort = buero.post(f'{STAND}?angebote={angebot.pk}', {
            'ergebnis': 'preis', 'zurueck': 'https://example.invalid/'})

        assert antwort.url == reverse('admin:faktura_angebot_change',
                                      args=[angebot.pk])

    def test_nur_mit_aenderungsrecht(self, client, anlegen):
        angebot = anlegen()
        client = _mit_rechten(client, 'view_angebot')
        assert client.get(
            f'{STAND}?angebote={angebot.pk}').status_code == 403

    @pytest.mark.parametrize('auswahl', ['', 'x', '999999'])
    def test_ohne_angebot(self, buero, auswahl):
        assert buero.get(f'{STAND}?angebote={auswahl}').status_code == 404

    def test_mehrere_aus_der_liste_behalten_ihre_notiz(self, buero, anlegen):
        angebote = [anlegen(), anlegen()]
        services.angebotsstand_eintragen(angebot_ids=[angebote[0].pk],
                                         notiz='ruft an')

        antwort = buero.post(LISTE, {
            'action': 'action_stand',
            '_selected_action': [a.pk for a in angebote]})
        buero.post(antwort.url, {'ergebnis': 'keine_antwort', 'notiz': ''})

        eintraege = Angebotsverfolgung.objects.order_by('angebot_id')
        assert [(e.ergebnis, e.notiz) for e in eintraege] == [
            ('keine_antwort', 'ruft an'), ('keine_antwort', '')]

    def test_aus_dem_angebot(self, buero, projekt, anlegen):
        """Der Punkt steht am ausgegebenen Angebot, am Entwurf nicht."""
        entwurf = services.beleg_anlegen(projekt=projekt,
                                         typ=BelegTyp.ANGEBOT, betreff='x')

        def aktion(beleg):
            return reverse('admin:faktura_angebot_detail_stand',
                           args=[beleg.pk])

        def maske(beleg):
            return buero.get(reverse('admin:faktura_angebot_change',
                                     args=[beleg.pk])).content.decode()

        angebot = anlegen()
        assert aktion(angebot) in maske(angebot)
        assert buero.get(aktion(angebot)).url.startswith(STAND)
        assert aktion(entwurf) not in maske(entwurf)


class TestListe:

    def test_filter_nach_stand(self, buero, anlegen):
        offen, verloren = anlegen(tage=5), anlegen(tage=200)

        def treffer(stand):
            return [b.pk for b in buero.get(
                LISTE, {'stand': stand}).context['cl'].result_list]

        assert treffer('offen') == [offen.pk]
        assert treffer('verloren') == [verloren.pk]


class TestAufgabe:

    def test_erst_ab_dem_14_tag(self, anlegen):
        anlegen(tage=13)
        assert aufgaben._nachzufassende_angebote() == []

        anlegen(tage=14)
        aufgabe, = aufgaben._nachzufassende_angebote()
        assert aufgabe.url == SEITE
        assert aufgabe.groesse == '1.000,00 €'
