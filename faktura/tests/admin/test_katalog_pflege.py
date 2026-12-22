"""Pflege des Leistungskatalogs im Admin: Recht an Einkaufspreisen, Filter
und die Aktionen der Liste."""

from datetime import timedelta
from decimal import Decimal as D

import pytest
from django.contrib.admin.models import LogEntry
from django.contrib.auth.models import Group
from django.core.management import call_command
from django.urls import reverse
from django.utils import timezone

from core import gruppen
from erfassung.models import Erfassungszeile
from faktura.models import Firma, Katalogposition, Kontakt, Projekt

LISTE = 'admin:faktura_katalogposition_changelist'


@pytest.fixture
def lieferant(db):
    return Kontakt.anlegen(nummer='K-7000', name='Baustoffe Beispiel GmbH',
                           ist_lieferant=True)


@pytest.fixture
def artikel(lieferant):
    """Berechneter Preis, fester Preis und eine eigene Leistung."""
    def anlegen(bezeichnung, **felder):
        return Katalogposition.objects.create(
            bezeichnung=bezeichnung, kontierbar=False, **felder)

    return {
        'berechnet': anlegen('Balken', lieferant=lieferant,
                             fremdschluessel='4711',
                             einkaufspreis=D('77.1234'), aufschlag=D('20')),
        'fest': anlegen('Latte', lieferant=lieferant, fremdschluessel='4712',
                        einkaufspreis=D('10'), fester_preis=D('13.50')),
        'eigen': anlegen('Beratung', fester_preis=D('95')),
    }


def _aktion(client, aktion, positionen, abfrage='', **daten):
    return client.post(reverse(LISTE) + abfrage, {
        'action': aktion, 'index': '0',
        '_selected_action': [p.pk for p in positionen], **daten})


def _bezeichnungen(antwort):
    return {p.bezeichnung for p in antwort.context['cl'].result_list}


def _betroffene(seite):
    """Bezeichnungen auf der Bestätigungsseite einer Aktion."""
    stelle = [titel for titel, _ in seite.context['spalten']].index(
        'Bezeichnung')
    return {zeile[stelle][0] for zeile in seite.context['zeilen']}


class TestRechtAnEinkaufspreisen:

    def test_nur_die_projektleitung_erhaelt_es(self, db):
        call_command('faktura_rechte', verbosity=0)
        recht = 'einkaufspreise_katalogposition'
        haben = Group.objects.filter(permissions__codename=recht)
        assert [g.name for g in haben] == [gruppen.PROJEKTLEITUNG]

    def test_das_buero_bekommt_einkaufspreise_nirgends(self, buero, artikel):
        position = artikel['berechnet']
        seiten = [
            buero.get(reverse(LISTE)),
            buero.get(reverse('admin:faktura_katalogposition_change',
                               args=[position.pk])),
            buero.get(reverse('admin:faktura_katalogposition_daten'),
                       {'katalog': position.pk}),
            buero.get(reverse('admin:faktura_katalogposition_suche'),
                       {'term': 'Balken'}),
        ]
        for antwort in seiten:
            assert antwort.status_code == 200
            inhalt = antwort.content.decode()
            assert '77,12' not in inhalt and '77.12' not in inhalt
            assert 'name="aufschlag"' not in inhalt
        # Den Verkaufspreis sieht es.
        assert '92,55' in seiten[0].content.decode()
        assert '92,55' in seiten[1].content.decode()

    def test_auch_nicht_ueber_einen_filter_in_der_adresse(self, buero, artikel):
        antwort = buero.get(reverse(LISTE), {'einkaufspreis__gt': '50'})
        assert antwort.status_code == 400

    def test_die_projektleitung_sieht_sie(self, leitung, artikel):
        inhalt = leitung.get(reverse(LISTE)).content.decode()
        assert '77,1234' in inhalt

    def test_speichern_im_buero_laesst_sie_stehen(self, buero, artikel):
        position = artikel['berechnet']
        antwort = buero.post(
            reverse('admin:faktura_katalogposition_change', args=[position.pk]),
            {'bezeichnung': 'Balken neu', 'einheit': 'C62',
             'steuersatz': '19.00', 'lieferant': position.lieferant_id,
             'fremdschluessel': '4711', 'verpackungseinheit': '',
             'langtext': '', 'notiz': '', 'fester_preis': '',
             'ausgeblendet_am': '',
             # Nicht in der Maske, darf nicht wirken.
             'einkaufspreis': '1', 'aufschlag': '1'})
        assert antwort.status_code == 302
        position.refresh_from_db()
        assert position.bezeichnung == 'Balken neu'
        assert position.einkaufspreis == D('77.1234')
        assert position.aufschlag == D('20')

    @pytest.mark.django_db
    @pytest.mark.parametrize('konto_, sichtbar', [('buero', False),
                                                  ('leitung', True)])
    def test_der_standardaufschlag_ebenso(self, request, konto_, sichtbar):
        client = request.getfixturevalue(konto_)
        inhalt = client.get(reverse('admin:faktura_firma_change', args=[
            Firma.objects.get().pk])).content.decode()
        assert ('name="aufschlag_vorgabe"' in inhalt) is sichtbar

    def test_aufschlag_setzen_nur_mit_recht(self, buero, artikel):
        _aktion(buero, 'aufschlag_setzen', artikel.values(),
                bestaetigt='ja', aufschlag='30')
        artikel['berechnet'].refresh_from_db()
        assert artikel['berechnet'].aufschlag == D('20')


class TestListe:

    def test_ausgeblendete_nur_auf_wunsch(self, buero, artikel):
        heute = timezone.localdate()
        Katalogposition.objects.filter(pk=artikel['berechnet'].pk).update(
            ausgeblendet_am=heute)
        # Ein künftiges Datum sperrt noch nicht.
        Katalogposition.objects.filter(pk=artikel['fest'].pk).update(
            ausgeblendet_am=heute + timedelta(days=1))

        assert _bezeichnungen(buero.get(reverse(LISTE))) == {'Latte', 'Beratung'}
        assert _bezeichnungen(buero.get(reverse(LISTE), {
            'sichtbarkeit': 'erledigt'})) == {'Balken'}
        assert len(_bezeichnungen(buero.get(reverse(LISTE), {
            'sichtbarkeit': 'alle'}))) == 3

    def test_filter_nach_lieferant_und_preis(self, leitung, artikel, lieferant):
        def zeigt(**filter_):
            return _bezeichnungen(leitung.get(reverse(LISTE), filter_))

        assert zeigt(lieferant=lieferant.pk) == {'Balken', 'Latte'}
        assert zeigt(lieferant='eigene') == {'Beratung'}
        assert zeigt(preis='manuell') == {'Latte'}
        assert zeigt(preis='berechnet') == {'Balken'}

    def test_sucht_in_den_notizen(self, buero, artikel):
        Katalogposition.objects.filter(pk=artikel['fest'].pk).update(
            notiz='Aufschlag mit Meier abgestimmt')
        assert _bezeichnungen(buero.get(reverse(LISTE), {
            'q': 'Meier'})) == {'Latte'}


class TestAktionen:

    def test_aufschlag_setzen(self, leitung, artikel):
        # Zuerst die Zwischenseite, sie ändert nichts.
        antwort = _aktion(leitung, 'aufschlag_setzen', artikel.values())
        assert antwort.status_code == 200
        artikel['berechnet'].refresh_from_db()
        assert artikel['berechnet'].aufschlag == D('20')

        _aktion(leitung, 'aufschlag_setzen', artikel.values(), bestaetigt='ja',
                aufschlag='30')
        for position in artikel.values():
            position.refresh_from_db()
        assert artikel['berechnet'].einzelpreis == D('100.26')
        assert artikel['fest'].aufschlag == D('30')
        assert artikel['fest'].einzelpreis == D('13.50')
        assert artikel['eigen'].aufschlag is None
        assert LogEntry.objects.count() == 2

    def test_ausblenden(self, buero, artikel):
        frueher = timezone.localdate() - timedelta(days=30)
        Katalogposition.objects.filter(pk=artikel['fest'].pk).update(
            ausgeblendet_am=frueher)

        _aktion(buero, 'ausblenden', artikel.values(),
                '?sichtbarkeit=alle', bestaetigt='ja')

        for position in artikel.values():
            position.refresh_from_db()
        assert artikel['berechnet'].ausgeblendet_am == timezone.localdate()
        assert artikel['fest'].ausgeblendet_am == frueher

    def test_einblenden(self, buero, artikel):
        gestern = timezone.localdate() - timedelta(days=1)
        Katalogposition.objects.update(ausgeblendet_am=gestern)
        _aktion(buero, 'einblenden', [artikel['fest']],
                '?sichtbarkeit=erledigt', bestaetigt='ja')
        offen = Katalogposition.objects.auswaehlbar()
        assert [p.bezeichnung for p in offen] == ['Latte']

    def test_alle_der_gefilterten_liste(self, buero, artikel, lieferant):
        """„Alle auswählen“ trifft die gefilterte Liste, nicht nur die
        angekreuzten Zeilen und nicht den übrigen Katalog."""
        _aktion(buero, 'ausblenden', [artikel['berechnet']],
                f'?lieferant={lieferant.pk}', bestaetigt='ja',
                select_across='1')
        offen = Katalogposition.objects.auswaehlbar()
        assert [p.bezeichnung for p in offen] == ['Beratung']


class TestLoeschen:

    def test_erst_bestaetigen_dann_nur_die_gefilterten(
            self, leitung, artikel, lieferant):
        angaben = {'select_across': '1'}
        seite = _aktion(leitung, 'delete_selected', [artikel['berechnet']],
                        f'?lieferant={lieferant.pk}', **angaben)
        assert seite.context['filter'] == [f'Lieferant: {lieferant.name}']
        assert _betroffene(seite) == {'Balken', 'Latte'}
        assert Katalogposition.objects.count() == 3

        _aktion(leitung, 'delete_selected', [artikel['berechnet']],
                f'?lieferant={lieferant.pk}', bestaetigt='ja', **angaben)
        assert [p.bezeichnung for p in Katalogposition.objects.all()] == [
            'Beratung']
        assert LogEntry.objects.count() == 2

    def test_mit_erfasster_leistung_bleibt(
            self, leitung, artikel, django_user_model):
        kunde = Kontakt.anlegen(nummer='K-7001', name='Bauherr')
        Erfassungszeile.objects.create(
            projekt=Projekt.objects.create(nummer='P-1', bezeichnung='Umbau',
                                           kunde=kunde),
            leistung=artikel['eigen'], menge=D('1'),
            benutzer=django_user_model.objects.first())
        seite = _aktion(leitung, 'delete_selected', artikel.values())
        assert _betroffene(seite) == {'Balken', 'Latte'}
        _aktion(leitung, 'delete_selected', artikel.values(), bestaetigt='ja')
        assert [p.bezeichnung for p in Katalogposition.objects.all()] == [
            'Beratung']

    def test_ohne_einkaufspreise_fuer_das_buero(self, buero, artikel):
        seite = _aktion(buero, 'ausblenden', artikel.values())
        assert '77,12' not in seite.content.decode()


def test_die_katalogsuche_laesst_ausgeblendete_aus(buero, artikel):
    Katalogposition.objects.filter(pk=artikel['berechnet'].pk).update(
        ausgeblendet_am=timezone.localdate())
    daten = buero.get(reverse('admin:faktura_katalogposition_suche')).json()
    assert {e['titel'] for e in daten['results']} == {'Beratung', 'Latte'}
