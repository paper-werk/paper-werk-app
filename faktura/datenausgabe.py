"""Regeln der Datenausgabe für ``faktura`` und das Belegverzeichnis
``belege.html``."""

from decimal import Decimal

from django.template.loader import render_to_string

from core import erweiterungen
from core.erweiterungen import Ausgaberegel, BerechneteSpalte, Berechnung

NULL = Decimal('0.00')


def _belegwerte(belege) -> dict[int, tuple]:
    """Netto (R-002), Steuer und Brutto (R-003) je Beleg mit Preisen."""
    from . import services

    netto = services.nettosummen(belege)
    return {pk: (netto[pk], brutto - netto[pk], brutto)
            for pk, brutto in services.bruttosummen(belege).items()}


def _positionswerte(positionen) -> dict[int, tuple]:
    from .services import POSITIONSNETTO

    return {pk: (netto,) for pk, netto in positionen.filter(
        einzelpreis__isnull=False).values_list('pk', POSITIONSNETTO)}


def belegverzeichnis(auswahl):
    """``belege.html``: Belege mit Links auf ihre Dokumente, ohne Paper-Werk
    im Browser lesbar."""
    from . import services
    from .models import Beleg, BelegStatus

    belege = Beleg.objects.exclude(status=BelegStatus.ENTWURF)
    if auswahl.von:
        belege = belege.filter(belegdatum__gte=auswahl.von)
    if auswahl.bis:
        belege = belege.filter(belegdatum__lte=auswahl.bis)
    brutto = services.bruttosummen(belege)
    zeilen = [{
        'beleg': beleg,
        'brutto': brutto.get(beleg.pk),
        'dateien': [
            (titel, f'dokumente/{datei.name}') for titel, datei in
            (('PDF', beleg.pdf), ('XML', beleg.xml))
            if auswahl.dokumente and datei.name],
    } for beleg in belege.select_related('projekt').order_by(
        '-belegdatum', '-pk')]
    yield 'belege.html', 'Verzeichnis der Belege', render_to_string(
        'faktura/datenausgabe/belege.html',
        {'zeilen': zeilen, 'auswahl': auswahl}).encode('utf-8')


def registrieren() -> None:
    """Aufgerufen in ``FakturaConfig.ready``."""
    erweiterungen.datenausgabe('faktura.beleg', Ausgaberegel(
        datum='belegdatum',
        berechnet=Berechnung(werte=_belegwerte, spalten=(
            BerechneteSpalte('netto', 'Netto',
                             'Summe der Positionen ohne optionale.'),
            BerechneteSpalte('steuer', 'Umsatzsteuer',
                             'Je Steuersatz auf Cent gerundet.'),
            BerechneteSpalte('brutto', 'Brutto', 'Netto und Umsatzsteuer.'),
        ))))
    erweiterungen.datenausgabe('faktura.belegposition', Ausgaberegel(
        datum='beleg__belegdatum', zahlen=('steuersatz',),
        berechnet=Berechnung(werte=_positionswerte, spalten=(
            BerechneteSpalte('netto', 'Netto',
                             'Menge mal Einzelpreis auf Cent gerundet, 0 bei '
                             'optionalen Positionen.'),
        ))))
    for modell, datum in {
        'belegfassung': 'beleg__belegdatum',
        'angebotsverfolgung': 'angebot__belegdatum',
        'positionskalkulation': 'position__beleg__belegdatum',
        'kalkulationszeile': 'kalkulation__position__beleg__belegdatum',
        'abnahme': 'abgenommen_am',
        'abnahme_positionen': 'abnahme__abgenommen_am',
        'zahlung': 'datum',
        'zahlungszuordnung': 'zahlung__datum',
    }.items():
        erweiterungen.datenausgabe(f'faktura.{modell}',
                                   Ausgaberegel(datum=datum))
    erweiterungen.datenausgabe('faktura.katalogposition',
                               Ausgaberegel(zahlen=('steuersatz',)))
    erweiterungen.ausgabedatei('faktura', belegverzeichnis)
