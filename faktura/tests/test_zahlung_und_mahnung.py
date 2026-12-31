"""Mahnung, Nachlass und Schlussrechnung neben Zahlungen, die erst später
eingehen oder nicht zugeordnet sind. Sollwerte von Hand gerechnet."""

from datetime import timedelta
from decimal import Decimal as D

import pytest
from django.urls import reverse
from django.utils import timezone

from faktura import services
from faktura.models import (
    Beleg,
    BelegTyp,
    Firma,
    Kontakt,
    Projekt,
    Rechnungsart,
    Zahlung,
)

pytestmark = pytest.mark.django_db


@pytest.fixture
def kunde(db):
    Firma.objects.create(
        name='Zimmerei Beispiel GmbH', strasse='Weg 1', plz='84028',
        ort='Landshut', steuernummer='132/218/40391')
    return Kontakt.anlegen(nummer='K-9200', name='Bauherr GmbH',
                           strasse='Am Platz 1', plz='84028', ort='Landshut',
                           email='bauherr@example.com')


def _rechnung(kunde, *saetze, projekt=None, art=Rechnungsart.NORMAL):
    """Je Satz eine Position zu 1.000 netto, seit 30 Tagen fällig."""
    tag = timezone.localdate() - timedelta(days=60)
    beleg = services.beleg_anlegen(
        kunde=None if projekt else kunde, projekt=projekt,
        typ=BelegTyp.RECHNUNG,
        rechnungsart=art, leistungsdatum=tag,
        leistungsdatum_bis=tag)
    for satz in saetze or ('19.00',):
        services.position_hinzufuegen(
            beleg=beleg, bezeichnung=f'Leistung {satz}', menge=D('1'),
            einheit='LS', einzelpreis=D('1000'), steuersatz=satz)
    beleg = services.beleg_festschreiben(beleg_id=beleg.pk, belegdatum=tag)
    Beleg.objects.filter(pk=beleg.pk).update(
        faellig_am=tag + timedelta(days=30))
    return Beleg.objects.get(pk=beleg.pk)


def _zahlen(beleg, betrag):
    services.zahlung_verbuchen(beleg_id=beleg.pk, betrag=D(betrag),
                               datum=timezone.localdate())


class TestMahnung:

    @pytest.mark.parametrize('gezahlt', ['1190', '1000'])
    def test_festgeschrieben_nach_zahlung_nicht_versendet(
            self, kunde, gezahlt, mailoutbox):
        """Regression: Die Mahnung ging mit dem alten Betrag hinaus."""
        rechnung = _rechnung(kunde)
        mahnung = services.mahnung_erstellen(beleg_id=rechnung.pk, stufe=1)
        services.beleg_festschreiben(beleg_id=mahnung.pk)
        _zahlen(rechnung, gezahlt)

        with pytest.raises(services.FalscherStatus):
            services.beleg_versenden(beleg_id=mahnung.pk,
                                     an='bauherr@example.com')

        assert mailoutbox == []

    def test_ohne_zahlung_versendet(self, kunde, mailoutbox):
        rechnung = _rechnung(kunde)
        mahnung = services.mahnung_erstellen(beleg_id=rechnung.pk, stufe=1)
        services.beleg_festschreiben(beleg_id=mahnung.pk)

        services.beleg_versenden(beleg_id=mahnung.pk,
                                 an='bauherr@example.com')

        assert len(mailoutbox) == 1

    @pytest.mark.parametrize('text, fehler', [
        ('Unsere Rechnung {}', services.UngueltigerBetrag),
        ('Offener Betrag', services.UngueltigerBetrag),
    ])
    def test_geaenderter_text_umgeht_die_pruefung_nicht(
            self, kunde, text, fehler):
        """1.000 von 1.190 bezahlt, die Mahnung fordert noch 1.190."""
        rechnung = _rechnung(kunde)
        mahnung = services.mahnung_erstellen(beleg_id=rechnung.pk, stufe=1)
        zeile = services.korrektur.forderungszeile(mahnung)
        zeile.bezeichnung = text.format(rechnung.nummer)
        zeile.save()
        _zahlen(rechnung, '1000')

        with pytest.raises(fehler):
            services.beleg_festschreiben(beleg_id=mahnung.pk)

    def test_geaenderter_text_mit_nummer_ist_erlaubt(self, kunde):
        rechnung = _rechnung(kunde)
        mahnung = services.mahnung_erstellen(beleg_id=rechnung.pk, stufe=1)
        zeile = services.korrektur.forderungszeile(mahnung)
        zeile.bezeichnung = f'Unsere Rechnung {rechnung.nummer}'
        zeile.save()

        services.beleg_festschreiben(beleg_id=mahnung.pk)


class TestNichtZugeordnet:

    @pytest.mark.parametrize('felder, treffer', [
        ({'kunde': True}, True),
        ({'verwendungszweck': 'Danke, {}'}, True),
        ({'verwendungszweck': 'Miete', 'betrag': D('700')}, False),
        # Ohne Kunden der gleiche Betrag.
        ({'verwendungszweck': 'Dach'}, True),
        ({'kunde': True, 'erstattet': D('1190')}, False),
    ])
    def test_zahlung_mit_rest(self, kunde, felder, treffer):
        rechnung = _rechnung(kunde)
        werte = dict(felder)
        if werte.pop('kunde', None):
            werte['kunde'] = kunde
        if 'verwendungszweck' in werte:
            werte['verwendungszweck'] = werte['verwendungszweck'].format(
                rechnung.nummer)
        zahlung = Zahlung.objects.create(
            datum=timezone.localdate(), **{'betrag': D('1190'), **werte})

        gefunden = services.nicht_zugeordnete_zahlungen(rechnung)

        assert gefunden == ([zahlung] if treffer else [])

    def test_ganz_zugeordnet_ist_kein_treffer(self, kunde):
        rechnung = _rechnung(kunde)
        _zahlen(rechnung, '1190')

        assert services.nicht_zugeordnete_zahlungen(rechnung) == []

    def test_hinweis_an_der_schlussrechnung(self, kunde):
        projekt = Projekt.objects.create(
            nummer='2026-920', bezeichnung='Halle', kunde=kunde)
        _rechnung(kunde, projekt=projekt, art=Rechnungsart.ABSCHLAG)
        schluss = services.beleg_anlegen(
            projekt=projekt, typ=BelegTyp.RECHNUNG,
            rechnungsart=Rechnungsart.SCHLUSS,
            leistungsdatum=timezone.localdate())
        services.abschlaege_absetzen(beleg_id=schluss.pk)
        vorher = len(services.schluss_pruefen(schluss).hinweise)

        Zahlung.objects.create(datum=timezone.localdate(), betrag=D('1190'),
                               kunde=kunde)

        assert len(services.schluss_pruefen(schluss).hinweise) == vorher + 1


class TestNachlassSteuersatz:

    def test_ohne_angabe_der_satz_der_rechnung(self, kunde):
        """1.070 brutto zu 7 %, Nachlass 100 netto: offen 963."""
        rechnung = _rechnung(kunde, '7.00')
        korrektur = services.rechnungskorrektur_erstellen(
            beleg_id=rechnung.pk, betrag_netto=D('100'), grund='Kratzer')
        services.beleg_festschreiben(beleg_id=korrektur.pk)

        assert services.offener_betrag(rechnung) == D('963.00')

    def test_fremder_satz_wird_abgelehnt(self, kunde):
        rechnung = _rechnung(kunde, '7.00')

        with pytest.raises(services.UnzulaessigerSteuersatz):
            services.rechnungskorrektur_erstellen(
                beleg_id=rechnung.pk, betrag_netto=D('100'),
                grund='Kratzer', steuersatz='19.00')

    def test_fremder_satz_im_entwurf_geaendert(self, kunde):
        rechnung = _rechnung(kunde, '7.00')
        korrektur = services.rechnungskorrektur_erstellen(
            beleg_id=rechnung.pk, betrag_netto=D('100'), grund='Kratzer')
        korrektur.positionen.update(steuersatz='19.00')

        with pytest.raises(services.UnzulaessigerSteuersatz):
            services.beleg_festschreiben(beleg_id=korrektur.pk)

    def test_maske_bietet_nur_saetze_der_rechnung(self, kunde, admin_client):
        rechnung = _rechnung(kunde, '7.00', '0.00')

        antwort = admin_client.get(reverse(
            'admin:faktura_rechnung_detail_nachlass', args=[rechnung.pk]))

        assert [wert for wert, _ in
                antwort.context['form'].fields['steuersatz'].choices
                ] == ['7.00', '0.00']
