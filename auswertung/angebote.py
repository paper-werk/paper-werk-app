"""Seite "Offene Angebote": ausgegebene Angebote ohne Auftrag, zuerst die, an
denen nachzufassen ist. Darunter das Ergebnis der letzten zwölf Monate.

Regeln und Beträge aus ``faktura.services`` (R-219, R-220).
"""

from decimal import Decimal
from urllib.parse import urlencode

from django.contrib import admin
from django.core.exceptions import PermissionDenied
from django.shortcuts import render
from django.urls import reverse

from faktura import services as faktura_services

RECHT = 'faktura.view_angebot'

NULL = Decimal('0.00')


def offene_angebote(request):
    """Seite "Offene Angebote". Das Ergebnis der letzten zwölf Monate nur mit
    dem Recht auf Auswertungen."""
    darf = request.user.has_perm
    if not darf(RECHT):
        raise PermissionDenied

    seite = reverse('offene_angebote')
    offene = faktura_services.offene_angebote()
    zeilen = []
    for angebot in offene:
        beleg = angebot.beleg
        kunde = faktura_services.anschriftgeber(beleg)
        zeilen.append({
            'angebot': angebot,
            'kunde': kunde,
            'person': beleg.ansprechpartner,
            'stand_url': (reverse('admin:faktura_angebot_stand') + '?'
                          + urlencode({'angebote': beleg.pk,
                                       'zurueck': seite})
                          if darf('faktura.change_angebot') else ''),
        })

    faellig = [a for a in offene if a.ist_faellig]
    return render(request, 'admin/offene_angebote.html', {
        **admin.site.each_context(request),
        'title': 'Offene Angebote',
        'hilfe_anker': 'offene-angebote',
        'zeilen': zeilen,
        'faellig': len(faellig),
        'summe_faellig': sum((a.netto for a in faellig), NULL),
        'summe_offen': sum((a.netto for a in offene), NULL),
        'erfolg': (faktura_services.angebotserfolg()
                   if darf('faktura.controlling_ansehen') else None),
        'nachfassen_ab': faktura_services.NACHFASSEN_AB_TAGEN,
    })
