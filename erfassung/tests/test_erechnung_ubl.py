"""E-Rechnungen in UBL-Syntax (``erfassung/ubl.py``)."""

from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse

from erfassung import erechnung
from erfassung.models import Eingangsrechnung
from erfassung.services import eingangsrechnung_aus_xml, erechnung_befund

BEISPIELE = Path(__file__).resolve().parents[2] / 'beispiele' / 'e-rechnung'
SCHLUSSRECHNUNG = (BEISPIELE / 'geruestbau-118-schlussrechnung.xml').read_bytes()


def _lesen(*ersetzen) -> erechnung.GeleseneRechnung:
    """Die Schlussrechnung mit ersetzten Stellen, jede genau einmal da."""
    xml = SCHLUSSRECHNUNG.decode('utf-8')
    for alt, neu in ersetzen:
        assert xml.count(alt) == 1, alt
        xml = xml.replace(alt, neu)
    return erechnung.lesen(xml.encode('utf-8'))


class TestLesen:

    def test_dieselbe_rechnung_wie_in_cii(self):
        ubl = erechnung.lesen((BEISPIELE / 'isartal-4714-ubl.xml').read_bytes())
        cii = erechnung.lesen(
            (BEISPIELE / 'isartal-4711-regelfall.xml').read_bytes())

        assert ubl.positionen == cii.positionen
        assert (ubl.lieferant, ubl.betrag_netto, ubl.betrag_brutto) == (
            cii.lieferant, cii.betrag_netto, cii.betrag_brutto)

    def test_kopf(self):
        gelesen = _lesen()

        assert gelesen.nummer == 'GB-2026-118'
        assert gelesen.datum == date(2026, 11, 30)
        assert gelesen.faellig_am == date(2026, 12, 30)
        # BT-27, nicht der Handelsname (BT-28).
        assert gelesen.lieferant == 'Lechner Gerüstbau GmbH'
        assert gelesen.projektreferenz == '2026-042'
        # Volle Leistung (BT-109); der Abschlag steht getrennt (BT-113).
        assert gelesen.betrag_netto == Decimal('8000.00')
        assert gelesen.betrag_brutto == Decimal('9520.00')
        assert gelesen.abgesetzt == Decimal('5950.00')

    def test_zeilen_mit_preisbasis(self):
        """300,00 je 100 m² sind 3,00 je m²."""
        geruest, miete = _lesen().positionen

        assert (geruest.menge, geruest.einheit, geruest.einzelpreis,
                geruest.betrag) == (Decimal('640'), 'MTK', Decimal('9.5000'),
                                    Decimal('6080.00'))
        assert (miete.einzelpreis, miete.betrag) == (
            Decimal('3.0000'), Decimal('1920.00'))

    def test_sonstiges(self):
        sonstiges = _lesen().sonstiges

        assert sonstiges['Dokumentenart'] == erechnung.RECHNUNGSARTEN['877']
        assert sonstiges['Umsatzsteuer'] == '1520.00'
        assert sonstiges['Abgesetzte Abschläge'] == '5950.00'
        assert sonstiges['Zahlbetrag'] == '3570.00'
        assert sonstiges['Steuersätze'] == '19,00 %'
        assert sonstiges['Leistungsdatum'] == '27.11.2026'
        assert sonstiges['IBAN'] == 'DE02120300000000202051'
        assert sonstiges['Anschrift'] == 'Industriestraße 9, 84030 Ergolding, DE'
        assert sonstiges['USt-IdNr.'] == 'DE823456789'
        assert sonstiges['Steuernummer'] == '132/456/78901'
        assert sonstiges['Bestellnummer'] == 'BST-2026-0142'
        assert 'GB-2026-097' in sonstiges['Anmerkungen']

    def test_handelsname_ersatzweise(self):
        assert _lesen((
            '<cbc:RegistrationName>Lechner Gerüstbau GmbH'
            '</cbc:RegistrationName>', '')).lieferant == 'Gerüstbau Lechner'

    def test_datum_mit_zeitzone(self):
        assert _lesen(('2026-11-30', '2026-11-30+01:00')).datum == date(
            2026, 11, 30)

    def test_faelligkeit_aus_der_zahlungsanweisung(self):
        gelesen = _lesen(
            ('<cbc:DueDate>2026-12-30</cbc:DueDate>', ''),
            ('<cbc:PaymentMeansCode>58</cbc:PaymentMeansCode>',
             '<cbc:PaymentMeansCode>58</cbc:PaymentMeansCode>'
             '<cbc:PaymentDueDate>2026-12-15</cbc:PaymentDueDate>'))
        assert gelesen.faellig_am == date(2026, 12, 15)

    @pytest.mark.parametrize(('alt', 'neu', 'erwartet'), [
        ('>877<', '>389<', '389'),
        ('>EUR</cbc:DocumentCurrencyCode>', '>CHF</cbc:DocumentCurrencyCode>',
         'CHF'),
        ('<cbc:ID>GB-2026-118</cbc:ID>', '', 'BT-1'),
        ('<cbc:IssueDate>2026-11-30', '<cbc:IssueDate>30.11.2026',
         'IssueDate'),
        ('>9.50<', '>9,50<', 'PriceAmount'),
        ('>9.50<', '>NaN<', 'PriceAmount'),
    ])
    def test_abgewiesen(self, alt, neu, erwartet):
        with pytest.raises(erechnung.ERechnungFehler) as fehler:
            _lesen((alt, neu))
        assert erwartet in str(fehler.value)

    def test_gutschrift(self):
        """In UBL ein eigenes Dokument, abgelehnt wie Typ 381 in CII."""
        with pytest.raises(erechnung.ERechnungFehler, match='Gutschrift'):
            erechnung.lesen(
                b'<CreditNote xmlns="urn:oasis:names:specification:ubl:'
                b'schema:xsd:CreditNote-2"/>')

    def test_entities_werden_nicht_aufgeloest(self, tmp_path):
        """Eine Datei von außen darf keine lokalen Dateien einlesen."""
        geheim = tmp_path / 'geheim.txt'
        geheim.write_text('streng geheim', encoding='utf-8')
        xml = SCHLUSSRECHNUNG.decode('utf-8').replace(
            '<Invoice ', f'<!DOCTYPE Invoice [<!ENTITY x SYSTEM '
            f'"{geheim.as_uri()}">]><Invoice ', 1).replace(
            'BV Turnhalle', '&x;')
        assert 'streng geheim' not in str(
            erechnung.lesen(xml.encode('utf-8')).sonstiges)


@pytest.mark.django_db
class TestBisInDieDatenbank:

    def test_eingangsrechnung(self, projekt):
        rechnung, _ = eingangsrechnung_aus_xml(
            daten=SCHLUSSRECHNUNG, projekt=projekt)

        assert rechnung.betrag_netto == Decimal('8000.00')
        assert rechnung.rest == Decimal('0.00')
        assert rechnung.positionen.count() == 2

    def test_befund_fuer_das_archiv(self):
        befund = erechnung_befund(SCHLUSSRECHNUNG)
        assert befund.erechnung
        assert befund.lesbar

    def test_die_maske_warnt_vor_doppelten_kosten(self, leitung):
        from django.contrib.messages import WARNING, get_messages

        antwort = leitung.post(
            reverse('admin:erfassung_eingangsrechnung_liste_erechnung'),
            {'datei': SimpleUploadedFile('r.xml', SCHLUSSRECHNUNG),
             'projekt': ''})

        assert Eingangsrechnung.objects.get().nummer == 'GB-2026-118'
        warnungen = [str(m) for m in get_messages(antwort.wsgi_request)
                     if m.level == WARNING]
        assert any('5.950,00' in w for w in warnungen)
