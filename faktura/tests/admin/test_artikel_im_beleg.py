"""Lieferant und Artikelnummer an der Belegposition: Übernahme aus dem
Katalog, Anzeige in der Maske, nicht in PDF und E-Rechnung."""

from datetime import date
from decimal import Decimal as D

import pytest
from django.urls import reverse
from django.utils import timezone

from faktura import facturx, pdf, services
from faktura.models import (
    Abnahme,
    Abnahmeart,
    Beleg,
    BelegTyp,
    Einheit,
    Katalogposition,
    Kontakt,
    Projekt,
    Rechnungsart,
    Zeilenart,
)

pytestmark = pytest.mark.django_db

LIEFERANT = 'Baustoffe Beispiel GmbH'


@pytest.fixture
def lieferant():
    return Kontakt.anlegen(nummer='K-7000', name=LIEFERANT,
                           ist_lieferant=True)


@pytest.fixture
def artikel(lieferant):
    return Katalogposition.objects.create(
        bezeichnung='Balkenschuh', lieferant=lieferant,
        fremdschluessel='AB-4711', einkaufspreis=D('77.1234'),
        aufschlag=D('20'), kontierbar=False)


def _neu(client, art, kunde, artikel, **extra):
    """Neuer Beleg mit einer Zeile aus dem Katalog."""
    antwort = client.post(reverse(f'admin:faktura_{art}_add'), {
        'kunde': kunde.pk, 'betreff': 'Test', 'zahlungsziel_tage': '14',
        'positionen-TOTAL_FORMS': '1', 'positionen-INITIAL_FORMS': '0',
        'positionen-MIN_NUM_FORMS': '0', 'positionen-MAX_NUM_FORMS': '1000',
        'positionen-0-katalog': str(artikel.pk),
        'positionen-0-position': '10', 'positionen-0-menge': '1',
        'positionen-0-einheit': 'C62', 'positionen-0-steuersatz': '19.00',
        **extra}, follow=True)
    assert antwort.status_code == 200
    return Beleg.objects.latest('pk')


def _seite(client, beleg):
    from faktura.models import proxy_fuer
    name = proxy_fuer(beleg.typ, beleg.rechnungsart)._meta.model_name
    return client.get(reverse(f'admin:faktura_{name}_change',
                              args=[beleg.pk])).content.decode()


def _bezug(position):
    return position.lieferant, position.fremdschluessel


class TestUebernahme:

    @pytest.mark.parametrize('art', ['angebot', 'auftrag', 'rechnung',
                                     'lieferschein'])
    def test_aus_der_katalogsuche(self, buero, kunde, artikel, art):
        position = _neu(buero, art, kunde, artikel).positionen.get()
        assert _bezug(position) == (artikel.lieferant, 'AB-4711')

    @pytest.mark.parametrize('art', ['angebot', 'rechnung', 'lieferschein'])
    def test_einheit_nicht_zur_auswahl(self, buero, kunde, artikel, art):
        """Das Skript trägt die Einheit des Katalogs ein, auch wenn sie nicht
        zur Auswahl steht."""
        assert not Einheit.objects.get(pk='XPK').zur_auswahl
        Katalogposition.objects.update(einheit='XPK')
        beleg = _neu(buero, art, kunde, artikel,
                     **{'positionen-0-einheit': 'XPK'})
        assert beleg.positionen.get().einheit == 'XPK'

    def test_fremde_einheit_wird_abgelehnt(self, buero, kunde, artikel):
        buero.post(reverse('admin:faktura_angebot_add'), {
            'kunde': kunde.pk, 'zahlungsziel_tage': '14',
            'positionen-TOTAL_FORMS': '1', 'positionen-INITIAL_FORMS': '0',
            'positionen-0-katalog': str(artikel.pk),
            'positionen-0-menge': '1', 'positionen-0-einheit': 'XPK'})
        assert not Beleg.objects.exists()

    def test_eigene_leistung_hat_keinen_lieferanten(self, buero, kunde):
        eigene = Katalogposition.objects.create(
            bezeichnung='Stunde', fester_preis=D('50'))
        position = _neu(buero, 'angebot', kunde, eigene).positionen.get()
        assert _bezug(position) == (None, '')

    def test_geleerte_artikelnummer_entfernt_den_lieferanten(
            self, buero, kunde, artikel):
        angebot = _neu(buero, 'angebot', kunde, artikel)
        position = angebot.positionen.get()
        from django.contrib.admin import site

        from faktura.admin.gemeinsam import BelegpositionInline
        from faktura.models import Angebot
        inline = BelegpositionInline(Angebot, site)
        inline.mit_optionen = True
        anfrage = buero.get('/').wsgi_request
        Formular = inline.get_formset(anfrage, angebot).form
        form = Formular({
            'position': '10', 'bezeichnung': 'Balkenschuh', 'menge': '1',
            'einheit': 'C62', 'einzelpreis': '92.55', 'steuersatz': '19.00',
            'fremdschluessel': ''}, instance=position)
        assert form.is_valid(), form.errors
        assert form.instance.lieferant is None

    def test_titel_hat_keinen_lieferanten(self, kunde, artikel):
        beleg = services.beleg_anlegen(kunde=kunde, typ=BelegTyp.ANGEBOT)
        titel = services.position_hinzufuegen(
            beleg=beleg, bezeichnung='Titel', menge=D(0), einzelpreis=D(0),
            steuersatz='19.00', zeilenart=Zeilenart.TITEL,
            lieferant=artikel.lieferant)
        titel.refresh_from_db()
        assert titel.lieferant is None


class TestWeitergabe:

    def test_angebot_auftrag_rechnung_storno(self, kunde, artikel):
        beleg = services.beleg_anlegen(kunde=kunde, typ=BelegTyp.ANGEBOT)
        services.position_hinzufuegen(
            beleg=beleg, bezeichnung='Balkenschuh', menge=D(2),
            einzelpreis=D('92.55'), steuersatz='19.00',
            fremdschluessel='AB-4711', lieferant=artikel.lieferant)
        for typ in (BelegTyp.AUFTRAG, BelegTyp.RECHNUNG):
            services.beleg_festschreiben(beleg_id=beleg.pk)
            beleg = services.beleg_umwandeln(beleg_id=beleg.pk, neuer_typ=typ)
            assert _bezug(beleg.positionen.get()) == (artikel.lieferant,
                                                      'AB-4711')

    def test_teilschlussrechnung_aus_der_abnahme(self, kunde, artikel):
        projekt = Projekt.objects.create(nummer='2026-1', bezeichnung='Halle',
                                         kunde=kunde)
        auftrag = services.beleg_anlegen(projekt=projekt, typ=BelegTyp.AUFTRAG)
        position = services.position_hinzufuegen(
            beleg=auftrag, bezeichnung='Balkenschuh', menge=D(2),
            einzelpreis=D('92.55'), steuersatz='19.00',
            fremdschluessel='AB-4711', lieferant=artikel.lieferant)
        services.beleg_festschreiben(beleg_id=auftrag.pk)
        abnahme = Abnahme.objects.create(
            auftrag=auftrag, art=Abnahmeart.TEIL, bezeichnung='Teil 1',
            leistungsbeginn=date(2026, 9, 1), leistungsende=date(2026, 9, 30),
            abgenommen_am=date(2026, 9, 30))
        abnahme.positionen.add(position)
        rechnung = services.rechnung_aus_abnahme(abnahme_id=abnahme.pk)
        assert rechnung.rechnungsart == Rechnungsart.TEILSCHLUSS
        assert _bezug(rechnung.positionen.get()) == (artikel.lieferant,
                                                     'AB-4711')


class TestAnzeige:

    @pytest.mark.parametrize('art', ['angebot', 'auftrag', 'rechnung',
                                     'abschlagsrechnung', 'schlussrechnung'])
    @pytest.mark.parametrize('festgeschrieben', [False, True])
    def test_an_jeder_belegart(self, buero, kunde, artikel, art,
                               festgeschrieben):
        arten = {'abschlagsrechnung': Rechnungsart.ABSCHLAG,
                 'schlussrechnung': Rechnungsart.SCHLUSS}
        typ = {'angebot': BelegTyp.ANGEBOT, 'auftrag': BelegTyp.AUFTRAG}.get(
            art, BelegTyp.RECHNUNG)
        projekt = Projekt.objects.create(nummer='2026-1', bezeichnung='Halle',
                                         kunde=kunde)
        zusatz = {'rechnungsart': arten[art]} if art in arten else {}
        beleg = services.beleg_anlegen(
            projekt=projekt, typ=typ, leistungsdatum=date(2026, 9, 1),
            **zusatz)
        services.position_hinzufuegen(
            beleg=beleg, bezeichnung='Balkenschuh', menge=D(1),
            einzelpreis=D('92.55'), steuersatz='19.00',
            fremdschluessel='AB-4711', lieferant=artikel.lieferant)
        if festgeschrieben:
            Beleg.objects.filter(pk=beleg.pk).update(status='festgeschrieben',
                                                     nummer='X-1')
            beleg.refresh_from_db()
        seite = _seite(buero, beleg)
        assert f'{LIEFERANT} AB-4711' in seite
        assert '77,12' not in seite, 'Einkaufspreis ohne Recht'

    def test_stand_im_katalog(self, leitung, kunde, artikel):
        beleg = _neu(leitung, 'rechnung', kunde, artikel)
        assert '77,1234' in _seite(leitung, beleg)

        Katalogposition.objects.update(einkaufspreis=D('80'))
        seite = _seite(leitung, beleg)
        assert '96,00 EUR' in seite
        assert beleg.positionen.get().einzelpreis == D('92.55')

        heute = timezone.localdate()
        Katalogposition.objects.update(ausgeblendet_am=heute)
        assert f'ausgeblendet ab {heute:%d.%m.%Y}' in _seite(leitung, beleg)

        Katalogposition.objects.all().delete()
        assert 'im Katalog nicht gefunden' in _seite(leitung, beleg)

    def test_abfragen_wachsen_nicht_mit_den_positionen(
            self, buero, kunde, artikel, django_assert_num_queries):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        beleg = services.beleg_anlegen(kunde=kunde, typ=BelegTyp.RECHNUNG)

        def dazu(anzahl):
            for _ in range(anzahl):
                services.position_hinzufuegen(
                    beleg=beleg, bezeichnung='Balkenschuh', menge=D(1),
                    einzelpreis=D('92.55'), steuersatz='19.00',
                    fremdschluessel='AB-4711', lieferant=artikel.lieferant)

        def kataloganfragen():
            with CaptureQueriesContext(connection) as abfragen:
                _seite(buero, beleg)
            return sum('FROM "faktura_katalogposition"' in a['sql']
                       for a in abfragen)

        dazu(1)
        vorher = kataloganfragen()
        dazu(5)
        assert kataloganfragen() == vorher


def test_nicht_in_pdf_und_erechnung(kunde, artikel):
    rechnung = services.beleg_anlegen(
        kunde=kunde, typ=BelegTyp.RECHNUNG, leistungsdatum=date(2026, 9, 1))
    services.position_hinzufuegen(
        beleg=rechnung, bezeichnung='Balkenschuh', menge=D(1),
        einzelpreis=D('92.55'), steuersatz='19.00',
        fremdschluessel='AB-4711', lieferant=artikel.lieferant)
    rechnung = services.beleg_festschreiben(beleg_id=rechnung.pk)
    ausgaben = [pdf.beleg_als_html(rechnung),
                facturx.xml_erzeugen(rechnung).decode()]
    for ausgabe in ausgaben:
        assert 'Balkenschuh' in ausgabe
        assert 'AB-4711' not in ausgabe
        assert LIEFERANT not in ausgabe


class TestKatalogsuche:

    def _treffer(self, client, begriff):
        return client.get(reverse('admin:faktura_katalogposition_suche'),
                          {'term': begriff}).json()['results']

    def test_eigene_leistungen_zuerst(self, buero, artikel):
        Katalogposition.objects.create(bezeichnung='Zubehör Balken',
                                       fester_preis=D('5'))
        texte = [t['titel'] for t in self._treffer(buero, 'balken')]
        assert texte == ['Zubehör Balken', 'Balkenschuh']

    def test_packungen_sind_unterscheidbar(self, buero, artikel):
        Katalogposition.objects.create(
            bezeichnung='Balkenschuh', lieferant=artikel.lieferant,
            fremdschluessel='AB-4711', verpackungseinheit='GP',
            einkaufspreis=D('300'), kontierbar=False)
        treffer = self._treffer(buero, 'AB-4711')
        assert len({t['text'] for t in treffer}) == 2
        assert {t['preis'] for t in treffer} == {'92,55 EUR', '300,00 EUR'}
        assert all(LIEFERANT in t['artikel'] for t in treffer)

    def test_am_lieferschein_ohne_preis(self, buero):
        for art, mit_preis in (('lieferschein', False), ('angebot', True)):
            seite = buero.get(
                reverse(f'admin:faktura_{art}_add')).content.decode()
            assert 'data-katalog-suche' in seite
            assert ('data-katalog-mit-preis' in seite) is mit_preis
