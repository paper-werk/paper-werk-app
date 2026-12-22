"""Seite "Einbehalte": einbehaltene Beträge mit dem Ende ihrer Frist.

Oben die Einbehalte an Schluss- und Teilschlussrechnungen, die frühesten
zuerst, unten die Sicherheitseinbehalte der Abschläge je Projekt, die mit der
Schlussrechnung gefordert werden. Beträge aus ``faktura.services``.
"""

from decimal import Decimal

from django.contrib import admin
from django.core.exceptions import PermissionDenied
from django.shortcuts import render
from django.urls import reverse

from faktura import services as faktura_services
from faktura.models import proxy_fuer

RECHT = 'faktura.view_zahlung'

NULL = Decimal('0.00')


def _anforderung_url(einbehalt) -> str:
    """Versandmaske der Rechnung mit dem Text zum Einbehalt."""
    beleg = einbehalt.beleg
    name = proxy_fuer(beleg.typ, beleg.rechnungsart)._meta.model_name
    aktion = ('detail_erneut_versenden' if beleg.versendet_am
              else 'detail_versenden')
    return (reverse(f'admin:faktura_{name}_{aktion}', args=[beleg.pk])
            + '?einbehalt')


def einbehalte(request):
    """Seite "Einbehalte"."""
    if not request.user.has_perm(RECHT):
        raise PermissionDenied

    darf = request.user.has_perm
    schluss = faktura_services.einbehalte()
    abschlaege = faktura_services.sicherheitseinbehalte()
    zeilen = []
    for einbehalt in schluss:
        beleg = einbehalt.beleg
        name = proxy_fuer(beleg.typ, beleg.rechnungsart)._meta.model_name
        zeilen.append({
            'einbehalt': einbehalt,
            'kunde': beleg.kunde or (beleg.projekt and beleg.projekt.kunde),
            'rechnung_url': reverse('rechnungsakte', args=[beleg.pk]),
            'anforderung_url': (_anforderung_url(einbehalt)
                                if darf(f'faktura.change_{name}') else ''),
        })

    return render(request, 'admin/einbehalte.html', {
        **admin.site.each_context(request),
        'title': 'Einbehalte',
        'hilfe_anker': 'einbehalte',
        'zeilen': zeilen,
        'abschlaege': abschlaege,
        'summe_frei': sum((e.betrag for e in schluss if e.ist_frei), NULL),
        'summe_laufend': sum((e.betrag for e in schluss if not e.ist_frei),
                             NULL),
        'summe_abschlaege': sum((a.betrag for a in abschlaege), NULL),
        'darf_auszahlen': request.user.has_perms([
            'faktura.add_zahlung', 'faktura.change_zahlungszuordnung']),
    })
