"""Regiebericht: Positionen ohne Preis, offene Menge im Entwurf, PDF."""

import datetime
from decimal import Decimal

import pytest
from django.urls import reverse

from faktura import pdf, services
from faktura.models import (
    Beleg,
    Belegposition,
    BelegStatus,
    BelegTyp,
    Projekt,
    Regiebericht,
    proxy_fuer,
)

pytestmark = pytest.mark.django_db

TAG = datetime.date(2026, 9, 1)


@pytest.fixture
def projekt(kunde):
    return Projekt.objects.create(
        nummer='2026-077', bezeichnung='Anbau', kunde=kunde)


@pytest.fixture
def bericht(projekt):
    beleg = services.beleg_anlegen(projekt=projekt, typ=BelegTyp.REGIEBERICHT)
    services.position_hinzufuegen(
        beleg=beleg, bezeichnung='Balkenlage', menge=Decimal('6'),
        einheit='HUR', leistung_von=TAG, langtext='zwei Personen je 3 Std')
    return beleg


def _offen(bericht):
    return services.position_hinzufuegen(
        beleg=bericht, bezeichnung='Material 10/16', menge=None, leistung_von=TAG)


def _formular(projekt, *zeilen, vorhanden=0, **felder):
    daten = {
        'projekt': projekt.pk, 'kunde': '', 'betreff': 'Regie',
        'empfaenger': 'Muster GmbH', 'belegdatum': '2026-09-02',
        'leistungsdatum': '', 'leistungsdatum_bis': '',
        'kopftext': '', 'fusstext': '', '_continue': '1',
        'positionen-TOTAL_FORMS': str(len(zeilen)),
        'positionen-INITIAL_FORMS': str(vorhanden),
        'positionen-MIN_NUM_FORMS': '0',
        'positionen-MAX_NUM_FORMS': '1000', **felder}
    for i, zeile in enumerate(zeilen):
        for name, wert in {
                'id': '', 'beleg': '', 'katalog': '', 'position': '',
                'langtext': '', 'menge': '', 'einheit': 'C62',
                'leistung_von': '', 'leistung_bis': '', **zeile}.items():
            daten[f'positionen-{i}-{name}'] = wert
    return daten


class TestBelegart:

    def test_proxy_und_eigenschaften(self, bericht):
        assert proxy_fuer(BelegTyp.REGIEBERICHT) is Regiebericht
        assert Regiebericht.objects.get().pk == bericht.pk
        assert not bericht.ist_wertbeleg

    def test_kein_preis_und_keine_summe(self, bericht):
        services.position_hinzufuegen(
            beleg=bericht, bezeichnung='OSB', menge=Decimal('25'),
            einheit='MTK', einzelpreis=Decimal('9.90'), steuersatz='19.00')

        assert set(bericht.positionen.values_list(
            'einzelpreis', 'steuersatz')) == {(None, '')}
        assert services.belegsummen(bericht).brutto == Decimal('0.00')
        summe = services.summe_ueber(Beleg.objects.all())
        assert (summe.anzahl, summe.ohne_wert) == (0, 1)

    def test_eigener_nummernkreis_und_wieder_oeffnen(self, bericht):
        fest = services.beleg_festschreiben(
            beleg_id=bericht.pk, belegdatum=TAG)

        assert fest.nummer == 'RB-2026-0001'
        offen = services.beleg_wiedereroeffnen(beleg_id=fest.pk)
        assert (offen.status, offen.nummer) == (
            BelegStatus.ENTWURF, 'RB-2026-0001')


class TestOffeneMenge:

    def test_festschreiben_verlangt_die_menge(self, bericht):
        position = _offen(bericht)

        with pytest.raises(services.MengeFehlt):
            services.beleg_festschreiben(beleg_id=bericht.pk)
        bericht.refresh_from_db()
        assert (bericht.status, bericht.nummer) == (BelegStatus.ENTWURF, None)

        position.menge = Decimal('8.5')
        position.save()
        services.beleg_festschreiben(beleg_id=bericht.pk)

    def test_null_ist_eine_menge(self, bericht):
        position = services.position_hinzufuegen(
            beleg=bericht, bezeichnung='Stützbock', menge=Decimal('0'),
            einheit='HUR')

        assert not position.menge_fehlt
        position.full_clean()
        services.beleg_festschreiben(beleg_id=bericht.pk)
        assert '<td class="menge">0</td>' in pdf.beleg_als_html(bericht)

    def test_andere_belegart_verlangt_eine_menge(self, projekt):
        beleg = services.beleg_anlegen(
            projekt=projekt, typ=BelegTyp.LIEFERSCHEIN)

        with pytest.raises(services.MengeFehlt):
            services.position_hinzufuegen(
                beleg=beleg, bezeichnung='Balken', menge=None)


class TestMaske:

    def test_anlegen_mit_leerer_menge(self, verwaltung, projekt):
        antwort = verwaltung.post(
            reverse('admin:faktura_regiebericht_add'), _formular(
                projekt,
                {'bezeichnung': 'Balkenlage', 'menge': '6', 'einheit': 'HUR',
                 'leistung_von': '2026-09-01'},
                {'bezeichnung': 'Material 10/16'},
                {'bezeichnung': 'Stützbock', 'menge': '0',
                 'einheit': 'HUR'}))

        assert antwort.status_code == 302, antwort.context['errors']
        beleg = Regiebericht.objects.get()
        assert list(beleg.positionen.values_list(
            'bezeichnung', 'menge', 'menge_fehlt', 'leistung_von')) == [
                ('Balkenlage', Decimal('6'), False, TAG),
                ('Material 10/16', Decimal('0'), True, None),
                ('Stützbock', Decimal('0'), False, None)]

    def test_leere_menge_bleibt_leer_und_gilt_nicht_als_aenderung(
            self, verwaltung, bericht):
        position = _offen(bericht)
        url = reverse('admin:faktura_regiebericht_change', args=[bericht.pk])

        formset = verwaltung.get(url).context[
            'inline_admin_formsets'][0].formset
        zeile = next(f for f in formset.forms if f.instance.pk == position.pk)
        neu = next(f for f in formset.forms if f.instance.pk is None)

        assert zeile['menge'].value() is None
        assert neu['menge'].value() is None
        assert not zeile.fields['menge'].has_changed(
            zeile.initial['menge'], '')

    def test_negative_menge_wird_abgelehnt(self, verwaltung, projekt):
        antwort = verwaltung.post(
            reverse('admin:faktura_regiebericht_add'),
            _formular(projekt, {'bezeichnung': 'Balken', 'menge': '-1'}))

        assert antwort.status_code == 200
        (formset,) = [f.formset for f in antwort.context[
            'inline_admin_formsets']]
        assert len(formset.forms[0].errors['menge']) == 1
        assert not Belegposition.objects.exists()

    def test_lieferschein_verlangt_weiter_eine_menge(self, verwaltung, projekt):
        antwort = verwaltung.post(
            reverse('admin:faktura_lieferschein_add'),
            _formular(projekt, {'bezeichnung': 'Balken', 'menge': '0'}))

        assert antwort.status_code == 200
        assert not Belegposition.objects.exists()


class TestVersandseite:

    @pytest.mark.parametrize('typ, entsperrbar, mit_betrag', [
        (BelegTyp.REGIEBERICHT, True, False),
        (BelegTyp.LIEFERSCHEIN, False, False),
        (BelegTyp.RECHNUNG, False, True),
        (BelegTyp.ANGEBOT, True, True),
    ])
    def test_betrag_und_wiedereroeffnen_nach_belegart(
            self, verwaltung, projekt, typ, entsperrbar, mit_betrag):
        beleg = services.beleg_anlegen(projekt=projekt, typ=typ)
        services.position_hinzufuegen(
            beleg=beleg, bezeichnung='Balken', menge=Decimal('1'),
            einzelpreis=Decimal('100.00'), steuersatz='19.00')
        name = proxy_fuer(typ, beleg.rechnungsart)._meta.model_name

        antwort = verwaltung.get(
            f'/admin/faktura/{name}/{beleg.pk}/versenden/')
        inhalt = antwort.content.decode()

        assert antwort.context['entsperrbar'] is entsperrbar
        assert ('&nbsp;EUR' in inhalt) is mit_betrag
        assert ('Wieder öffnen' in inhalt) is entsperrbar


class TestPdf:

    def test_datum_und_offene_menge(self, bericht):
        _offen(bericht)

        html = pdf.beleg_als_html(bericht)

        assert '01.09.2026' in html
        assert 'class="unterschrift"' in html
        assert '<td class="menge"></td>' in html
        assert 'class="preis"' not in html

    def test_ohne_datum_keine_spalte(self, projekt):
        beleg = services.beleg_anlegen(
            projekt=projekt, typ=BelegTyp.REGIEBERICHT)
        services.position_hinzufuegen(
            beleg=beleg, bezeichnung='Balken', menge=Decimal('1'))

        assert 'class="datum"' not in pdf.beleg_als_html(beleg)

    def test_laesst_sich_rendern(self, mit_pdf, bericht, settings, tmp_path):
        settings.MEDIA_ROOT = tmp_path

        fest = services.beleg_festschreiben(beleg_id=bericht.pk)

        assert fest.pdf.read(5) == b'%PDF-'
