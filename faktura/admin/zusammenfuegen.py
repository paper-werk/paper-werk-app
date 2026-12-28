"""Aktion „Rechnungen zusammenfügen“ der Rechnungsliste mit Zwischenseite.

Die Regeln stehen in ``services.zusammenfuegen``.
"""

from django import forms
from django.contrib import admin, messages
from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import path, reverse
from django.utils.html import format_html
from unfold.widgets import UnfoldAdminRadioSelectWidget

from .. import services
from ..formate import geld_mit_waehrung
from .gemeinsam import adresse_im_admin, verweis_auf


class ZusammenfuegenForm(forms.Form):
    bleibt = forms.TypedChoiceField(
        label='Welche Rechnung bleibt erhalten?', coerce=int,
        widget=UnfoldAdminRadioSelectWidget)

    def __init__(self, *args, rechnungen, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['bleibt'].choices = [
            (r.pk, self._bezeichnung(r)) for r in rechnungen]

    @staticmethod
    def _bezeichnung(rechnung) -> str:
        anzahl = rechnung.positionen.count()
        teile = [
            f'Entwurf {rechnung.pk}',
            str(rechnung.projekt) if rechnung.projekt_id else '',
            rechnung.betreff,
            f'{anzahl} Position{"en" if anzahl != 1 else ""}',
            geld_mit_waehrung(services.belegsummen(rechnung).netto) + ' netto',
        ]
        return ' · '.join(t for t in teile if t)


class ZusammenfuegenMixin:

    def get_urls(self):
        return [
            path('zusammenfuegen/',
                 self.admin_site.admin_view(self.ansicht_zusammenfuegen),
                 name=f'faktura_{self.opts.model_name}_zusammenfuegen'),
            *super().get_urls(),
        ]

    def has_zusammenfuegen_permission(self, request, object_id=None):
        """Ändern und Löschen, weil eine der Rechnungen entfällt."""
        return (self.has_change_permission(request)
                and self.has_delete_permission(request))

    @admin.action(description='Rechnungen zusammenfügen',
                  permissions=['zusammenfuegen'])
    def action_zusammenfuegen(self, request, queryset):
        kennungen = list(queryset.values_list('pk', flat=True)[:3])
        if len(kennungen) != 2:
            self.message_user(request, 'Genau zwei Rechnungen auswählen.',
                              messages.WARNING)
            return None
        try:
            services.zusammenfuegen_pruefen(*queryset)
        except services.FakturaError as fehler:
            self.message_user(request, str(fehler), messages.ERROR)
            return None
        return redirect(
            reverse(f'admin:faktura_{self.opts.model_name}_zusammenfuegen')
            + '?rechnungen=' + ','.join(str(k) for k in kennungen))

    def ansicht_zusammenfuegen(self, request):
        """Zwischenseite für die Rechnungen aus ``?rechnungen=1,2``."""
        if not self.has_zusammenfuegen_permission(request):
            raise PermissionDenied
        kennungen = {int(k) for k in
                     request.GET.get('rechnungen', '').split(',')
                     if k.isdigit()}
        rechnungen = list(self.get_queryset(request).filter(
            pk__in=kennungen).select_related('projekt').order_by('pk'))
        if len(rechnungen) != 2:
            raise Http404('Zwei Rechnungen erwartet.')
        liste = reverse(f'admin:faktura_{self.opts.model_name}_changelist')

        form = ZusammenfuegenForm(request.POST or None, rechnungen=rechnungen)
        if request.method == 'POST' and form.is_valid():
            bleibt = form.cleaned_data['bleibt']
            (entfaellt,) = {r.pk for r in rechnungen} - {bleibt}
            objekt = next(r for r in rechnungen if r.pk == entfaellt)
            try:
                ergebnis = services.rechnungen_zusammenfuegen(
                    bleibt_id=bleibt, entfaellt_id=entfaellt)
            except services.FakturaError as fehler:
                form.add_error(None, str(fehler))
            else:
                self.log_deletions(request, [objekt])
                self._vermerken(
                    request, ergebnis.beleg,
                    f'{ergebnis.anzahl} Positionen aus {ergebnis.geloescht} '
                    f'übernommen, diese gelöscht.')
                self.message_user(
                    request, f'{ergebnis.anzahl} Positionen aus '
                             f'{ergebnis.geloescht} übernommen, diese '
                             f'gelöscht.', messages.SUCCESS)
                if ergebnis.angebot_ohne_folge:
                    self.message_user(
                        request, format_html(
                            '{} hat keine Rechnung mehr. Stand eintragen.',
                            verweis_auf(ergebnis.angebot_ohne_folge)),
                        messages.WARNING)
                return redirect(adresse_im_admin(ergebnis.beleg))

        return render(request, 'admin/faktura/zusammenfuegen.html', {
            **self.admin_site.each_context(request),
            'title': 'Rechnungen zusammenfügen',
            'opts': self.opts,
            'form': form,
            'zwei_projekte': (rechnungen[0].projekt_id
                              != rechnungen[1].projekt_id),
            'zurueck': liste,
        })
