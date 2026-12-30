"""Gemeinsame Hilfsfunktionen der Tests von faktura."""

from faktura.models import Projekt, Rechnungsart


def kunde_oder_projekt(kunde, rechnungsart=None) -> dict:
    """Felder für ``beleg_anlegen``: ein Projekt des Kunden für Rechnungen,
    die eines brauchen (``services.pruefe_nacheinander``), sonst der
    Kunde."""
    if rechnungsart not in Rechnungsart.gegen_auftrag():
        return {'kunde': kunde}
    projekt, _ = Projekt.objects.get_or_create(
        nummer='2026-990', defaults={'bezeichnung': 'Testprojekt',
                                     'kunde': kunde})
    return {'projekt': projekt}
