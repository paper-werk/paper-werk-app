"""Liest eine E-Rechnung in UBL-Syntax (OASIS UBL 2.1, ``Invoice-2``).

``drafthorse`` kennt kein UBL, deshalb direkt über lxml. Die Pfade folgen der
Zuordnung der Geschäftsbegriffe in Peppol BIS Billing 3.0
(https://docs.peppol.eu/poacc/billing/3.0/syntax/ubl-invoice/tree/), die auch
für XRechnung gilt. Dokumentenart, Währung, Zeilen und Pflichtangaben prüft
``erechnung``.

Eine Gutschrift ist in UBL ein eigenes Dokument (``CreditNote-2``) und wird
abgelehnt wie Typ 381 in CII.
"""

from datetime import date
from decimal import Decimal, InvalidOperation

from core import rechnen

from .erechnung import (
    Angaben,
    ERechnungFehler,
    GeleseneRechnung,
    nettobetrag,
    pflicht,
    position,
    steuersaetze_text,
    typ_pruefen,
    waehrung_pruefen,
)

_UBL = 'urn:oasis:names:specification:ubl:schema:xsd:'
RECHNUNG = f'{{{_UBL}Invoice-2}}Invoice'
GUTSCHRIFT = f'{{{_UBL}CreditNote-2}}CreditNote'

#: Wurzelelemente, an denen ``erechnung.lesen`` UBL erkennt.
WURZELN = (RECHNUNG, GUTSCHRIFT)

_NAMESPACES = {'cac': f'{_UBL}CommonAggregateComponents-2',
               'cbc': f'{_UBL}CommonBasicComponents-2'}


def _text(element, pfad: str) -> str:
    """Text des ersten Treffers, leer ohne Treffer."""
    return (element.findtext(pfad, '', _NAMESPACES) or '').strip()


def _alle(element, pfad: str) -> list[str]:
    return [text for e in element.findall(pfad, _NAMESPACES)
            if (text := (e.text or '').strip())]


def _zahl(element, pfad: str) -> Decimal | None:
    text = _text(element, pfad)
    if not text:
        return None
    try:
        wert = Decimal(text)
    except InvalidOperation:
        wert = None
    if wert is None or not wert.is_finite():
        raise ERechnungFehler(f'„{text}“ ist keine Zahl ({pfad}).')
    return wert


def _datum(element, pfad: str) -> date | None:
    """Datum ohne die in UBL zulässige Zeitzone ("2026-08-30+02:00")."""
    text = _text(element, pfad)
    if not text:
        return None
    try:
        return date.fromisoformat(text[:10])
    except ValueError as fehler:
        raise ERechnungFehler(f'„{text}“ ist kein Datum ({pfad}).') from fehler


def lesen(wurzel, *, aus_pdf: bool) -> GeleseneRechnung:
    """Wie ``erechnung.lesen``, ab dem geparsten Wurzelelement."""
    if wurzel.tag == GUTSCHRIFT:
        typ_pruefen('381')
    typ = _text(wurzel, 'cbc:InvoiceTypeCode')
    typ_pruefen(typ)
    waehrung_pruefen(_text(wurzel, 'cbc:DocumentCurrencyCode'))

    partei = 'cac:AccountingSupplierParty/cac:Party/'
    summen = 'cac:LegalMonetaryTotal/'
    brutto = _zahl(wurzel, f'{summen}cbc:TaxInclusiveAmount')
    abgesetzt = _zahl(wurzel, f'{summen}cbc:PrepaidAmount') or Decimal('0')

    return GeleseneRechnung(
        aus_pdf=aus_pdf,
        nummer=pflicht(_text(wurzel, 'cbc:ID'), 'die Rechnungsnummer (BT-1)'),
        datum=pflicht(_datum(wurzel, 'cbc:IssueDate'),
                      'das Rechnungsdatum (BT-2)'),
        # Der Handelsname (BT-28) nur ersatzweise, weil der Lieferant unter
        # seinem Firmennamen gesucht wird.
        lieferant=pflicht(
            _text(wurzel, f'{partei}cac:PartyLegalEntity/cbc:RegistrationName')
            or _text(wurzel, f'{partei}cac:PartyName/cbc:Name'),
            'der Name des Lieferanten (BT-27)'),
        betrag_netto=nettobetrag(
            _zahl(wurzel, f'{summen}cbc:TaxExclusiveAmount'),
            _zahl(wurzel, f'{summen}cbc:LineExtensionAmount')),
        positionen=_positionen(wurzel),
        sonstiges=_sonstiges(wurzel, typ, partei, summen),
        projektreferenz=_text(wurzel, 'cac:ProjectReference/cbc:ID'),
        betrag_brutto=rechnen.auf_cent(brutto) if brutto is not None else None,
        faellig_am=_faellig_am(wurzel),
        abgesetzt=rechnen.auf_cent(abgesetzt),
    )


def _faellig_am(wurzel) -> date | None:
    return (_datum(wurzel, 'cbc:DueDate')
            or _datum(wurzel, 'cac:PaymentMeans/cbc:PaymentDueDate'))


def _positionen(wurzel) -> list:
    zeilen = []
    for zeile in wurzel.findall('cac:InvoiceLine', _NAMESPACES):
        menge = zeile.find('cbc:InvoicedQuantity', _NAMESPACES)
        zeilen.append(position(
            bezeichnung=_text(zeile, 'cac:Item/cbc:Name'),
            menge=_zahl(zeile, 'cbc:InvoicedQuantity'),
            einheit=menge.get('unitCode', '') if menge is not None else '',
            preis=_zahl(zeile, 'cac:Price/cbc:PriceAmount'),
            basis=_zahl(zeile, 'cac:Price/cbc:BaseQuantity'),
            betrag=_zahl(zeile, 'cbc:LineExtensionAmount')))
    return [z for z in zeilen if z is not None]


def _umsatzsteuer(wurzel) -> Decimal | None:
    """BT-117 als Summe je Satz, ersatzweise BT-110."""
    je_satz = [_zahl(z, 'cbc:TaxAmount') for z in wurzel.findall(
        'cac:TaxTotal/cac:TaxSubtotal', _NAMESPACES)]
    vorhanden = [z for z in je_satz if z is not None]
    if vorhanden:
        return rechnen.auf_cent(sum(vorhanden, Decimal('0')))
    return _zahl(wurzel, 'cac:TaxTotal/cbc:TaxAmount')


def _steuerkennung(wurzel, partei: str, *, ust_id: bool) -> str:
    """USt-IdNr. (Steuerschema "VAT") oder Steuernummer (jedes andere)."""
    for eintrag in wurzel.findall(f'{partei}cac:PartyTaxScheme', _NAMESPACES):
        if (_text(eintrag, 'cac:TaxScheme/cbc:ID') == 'VAT') is ust_id:
            return _text(eintrag, 'cbc:CompanyID')
    return ''


def _sonstiges(wurzel, typ: str, partei: str, summen: str) -> dict[str, str]:
    """Dieselben Angaben in derselben Reihenfolge wie aus CII."""
    angaben = Angaben()
    merken = angaben.merken
    adresse = f'{partei}cac:PostalAddress/'

    angaben.dokumentenart(typ)
    merken('Bruttobetrag', _zahl(wurzel, f'{summen}cbc:TaxInclusiveAmount'))
    merken('Umsatzsteuer', _umsatzsteuer(wurzel))
    merken('Abgesetzte Abschläge',
           _zahl(wurzel, f'{summen}cbc:PrepaidAmount') or None)
    merken('Zahlbetrag', _zahl(wurzel, f'{summen}cbc:PayableAmount'))
    merken('Steuersätze', steuersaetze_text(
        _zahl(z, 'cac:TaxCategory/cbc:Percent') for z in wurzel.findall(
            'cac:TaxTotal/cac:TaxSubtotal', _NAMESPACES)))

    merken('Leistungsdatum',
           _datum(wurzel, 'cac:Delivery/cbc:ActualDeliveryDate')
           or _datum(wurzel, 'cac:InvoicePeriod/cbc:EndDate'))
    merken('Fällig am', _faellig_am(wurzel))
    merken('Zahlungsbedingungen', _text(wurzel, 'cac:PaymentTerms/cbc:Note'))

    merken('IBAN', _text(
        wurzel, 'cac:PaymentMeans/cac:PayeeFinancialAccount/cbc:ID'))
    merken('Anschrift', ', '.join(t for t in (
        _text(wurzel, f'{adresse}cbc:StreetName'),
        ' '.join(t for t in (_text(wurzel, f'{adresse}cbc:PostalZone'),
                             _text(wurzel, f'{adresse}cbc:CityName')) if t),
        _text(wurzel, f'{adresse}cac:Country/cbc:IdentificationCode')) if t))
    merken('USt-IdNr.', _steuerkennung(wurzel, partei, ust_id=True))
    merken('Steuernummer', _steuerkennung(wurzel, partei, ust_id=False))

    merken('Bestellnummer', _text(wurzel, 'cac:OrderReference/cbc:ID'))
    merken('Projektreferenz', _text(wurzel, 'cac:ProjectReference/cbc:ID'))
    merken('Leitweg-ID', _text(wurzel, 'cbc:BuyerReference'))
    merken('Anmerkungen', ' | '.join(_alle(wurzel, 'cbc:Note')))
    return angaben
