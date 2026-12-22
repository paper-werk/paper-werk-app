"""Verfolgung ausgegebener Angebote im Admin: Spalte und Filter „Stand“,
Zwischenseite „Stand eintragen“ für ein oder mehrere Angebote.

Die Regeln stehen in ``services.angebote``.
"""

from urllib.parse import urlencode

from django import forms
from django.contrib import admin, messages
from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import path, reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from unfold.decorators import action as unfold_action
from unfold.widgets import (
    UnfoldAdminSelectWidget,
    UnfoldAdminSingleDateWidget,
    UnfoldAdminTextareaWidget,
)

from .. import services
from ..models import Angebotsergebnis, BelegStatus
from .gemeinsam import adresse_im_admin


class AngebotsstandForm(forms.Form):
    ergebnis = forms.ChoiceField(
        label='Ergebnis',
        choices=[('', 'Offen'), *Angebotsergebnis.choices],
        required=False,
        widget=UnfoldAdminSelectWidget,
        help_text='Entsteht aus dem Angebot ein Auftrag oder eine Rechnung, '
                  'gilt es ohne Eintrag als angenommen.',
    )
    wiedervorlage_am = forms.DateField(
        label='Wieder vorlegen am',
        required=False,
        widget=UnfoldAdminSingleDateWidget,
        help_text='Nur für offene Angebote.',
    )
    notiz = forms.CharField(
        label='Notiz',
        required=False,
        widget=UnfoldAdminTextareaWidget(
            attrs={'rows': 3, 'class': 'max-w-2xl'}),
        help_text='Nur intern.',
    )


class AngebotsstandFilter(admin.SimpleListFilter):
    """Stand ausgegebener Angebote (R-219). Ohne Entwürfe."""

    title = 'Stand'
    parameter_name = 'stand'

    def lookups(self, request, model_admin):
        return services.Angebotsstand.choices

    def queryset(self, request, queryset):
        if self.value() in services.Angebotsstand.values:
            return queryset.filter(stand=self.value())
        return queryset


class AngebotsverfolgungMixin:
    """Spalte, Listen- und Detailaktion am ``AngebotAdmin``."""

    def get_queryset(self, request):
        return services.mit_angebotsstand(super().get_queryset(request))

    @admin.display(description='Stand', ordering='stand')
    def angebotsstand(self, beleg):
        """Leer am Entwurf; bei einer Absage der eingetragene Grund."""
        if not beleg.stand:
            return ''
        if beleg.stand == services.Angebotsstand.VERLOREN and beleg.ergebnis:
            return Angebotsergebnis(beleg.ergebnis).label
        return services.Angebotsstand(beleg.stand).label

    def get_urls(self):
        return [
            path('stand/', self.admin_site.admin_view(self.ansicht_stand),
                 name='faktura_angebot_stand'),
            *super().get_urls(),
        ]

    def has_stand_permission(self, request, object_id=None):
        """Ohne Objekt geprüft, weil das ausgegebene Angebot selbst gesperrt
        ist."""
        if not self.has_change_permission(request):
            return False
        beleg = self._beleg_oder_none(object_id)
        return beleg is None or beleg.status == BelegStatus.FESTGESCHRIEBEN

    @unfold_action(
        description='Stand eintragen',
        icon='flag',
        permissions=['stand'],
        url_path='stand-eintragen',
    )  # type: ignore
    def detail_stand(self, request, object_id):
        return redirect(self._stand_url([object_id]))

    @admin.action(description='Stand eintragen', permissions=['stand'])
    def action_stand(self, request, queryset):
        """Für mehrere Angebote, etwa um einen Altbestand zu bereinigen."""
        ausgegeben = queryset.filter(status=BelegStatus.FESTGESCHRIEBEN)
        kennungen = list(ausgegeben.values_list('pk', flat=True))
        if not kennungen:
            self.message_user(request, 'Nur ausgegebene Angebote haben einen '
                              'Stand.', messages.WARNING)
            return None
        return redirect(self._stand_url(
            kennungen, zurueck=request.get_full_path()))

    @staticmethod
    def _stand_url(kennungen, **weitere) -> str:
        return (reverse('admin:faktura_angebot_stand') + '?' + urlencode(
            {'angebote': ','.join(str(k) for k in kennungen), **weitere}))

    def ansicht_stand(self, request):
        """Zwischenseite für die Angebote aus ``?angebote=1,2``."""
        if not self.has_stand_permission(request):
            raise PermissionDenied
        kennungen = [int(k) for k in request.GET.get('angebote', '').split(',')
                     if k.isdigit()]
        angebote = list(
            self.get_queryset(request)
            .filter(pk__in=kennungen, status=BelegStatus.FESTGESCHRIEBEN)
            .select_related('verfolgung', 'ansprechpartner', 'kunde',
                            'projekt__kunde')
            .order_by('belegdatum', 'pk'))
        if not angebote:
            raise Http404('Kein ausgegebenes Angebot gewählt.')
        einzeln = angebote[0] if len(angebote) == 1 else None

        zurueck = request.POST.get('zurueck') or request.GET.get('zurueck', '')
        if not url_has_allowed_host_and_scheme(
                zurueck, allowed_hosts={request.get_host()},
                require_https=request.is_secure()):
            zurueck = (adresse_im_admin(einzeln) if einzeln
                       else reverse('admin:faktura_angebot_changelist'))

        eintrag = getattr(einzeln, 'verfolgung', None)
        formular = AngebotsstandForm(request.POST or None, initial={
            'ergebnis': eintrag.ergebnis,
            'wiedervorlage_am': eintrag.wiedervorlage_am,
            'notiz': eintrag.notiz,
        } if eintrag else None)
        if request.method == 'POST' and formular.is_valid():
            daten = formular.cleaned_data
            try:
                # Eine leere Notiz an mehreren Angeboten ließe sonst die
                # vorhandenen verschwinden.
                services.angebotsstand_eintragen(
                    angebot_ids=[a.pk for a in angebote],
                    ergebnis=daten['ergebnis'],
                    wiedervorlage_am=daten['wiedervorlage_am'],
                    notiz=daten['notiz'] if einzeln else daten['notiz'] or None)
            except services.FakturaError as fehler:
                formular.add_error(None, str(fehler))
            else:
                text = self._stand_text(daten)
                for angebot in angebote:
                    self._vermerken(request, angebot, f'Stand: {text}')
                self.message_user(
                    request,
                    f'{einzeln or f"{len(angebote)} Angebote"}: {text}.',
                    messages.SUCCESS)
                return redirect(zurueck)

        kunde = einzeln and services.anschriftgeber(einzeln)
        return render(request, 'admin/faktura/angebotsstand.html', {
            **self.admin_site.each_context(request),
            'title': 'Stand eintragen',
            'opts': self.opts,
            'angebote': angebote,
            'angebot': einzeln,
            'tage': einzeln and (
                timezone.localdate() - einzeln.belegdatum).days,
            'kunde': kunde,
            'person': einzeln and (einzeln.ansprechpartner or (
                kunde and kunde.standardansprechpartner)),
            'zurueck': zurueck,
            'form': formular,
        })

    @staticmethod
    def _stand_text(daten) -> str:
        if daten['ergebnis']:
            return Angebotsergebnis(daten['ergebnis']).label
        if daten['wiedervorlage_am']:
            return f'offen bis {daten["wiedervorlage_am"]:%d.%m.%Y}'
        return 'offen'
