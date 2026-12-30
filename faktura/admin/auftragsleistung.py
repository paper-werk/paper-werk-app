"""Detailaktion „Leistung aus dem Auftrag“ am Entwurf der Schluss- und
Teilschlussrechnung.

Ausgewählt und übernommen wird in ``services.auftragsleistung``.
"""

from decimal import Decimal

from django import forms
from django.contrib import messages
from django.shortcuts import render
from django.urls import reverse
from django.utils.html import format_html
from unfold.decorators import action as unfold_action
from unfold.widgets import UnfoldBooleanWidget

from core import erweiterungen

from .. import services
from ..forms import MengeWidget
from ..models import Zeilenart
from .gemeinsam import adresse_im_admin


class AuftragsleistungForm(forms.Form):
    """Je offener Auftragsposition ein Häkchen und die Menge, vorbelegt mit
    der offenen. Angehakt ist nichts, weil die Mengen des Auftrags nicht die
    erbrachten sein müssen. Ohne Vorbelegung, wenn dazu Leistung erfasst und
    nicht berechnet ist, weil sie sonst doppelt in die Rechnung käme."""

    stand = forms.CharField(widget=forms.HiddenInput, required=False)

    def __init__(self, *args, offene, **kwargs):
        super().__init__(*args, **kwargs)
        self.offene = offene
        self.erfasst = erweiterungen.offene_erfassung(
            [o.position for o in offene])
        self.fields['stand'].initial = services.auftragsleistung_stand(offene)
        for o in offene:
            p = o.position
            self.fields[f'nehmen_{p.pk}'] = forms.BooleanField(
                required=False, label=p.bezeichnung,
                widget=UnfoldBooleanWidget)
            self.fields[f'menge_{p.pk}'] = forms.DecimalField(
                label=f'Menge {p.bezeichnung}', required=False,
                max_digits=13, decimal_places=6, localize=True,
                initial=(None if p.pk in self.erfasst
                         else o.offen or None), widget=MengeWidget(attrs={'step': 'any'}))

    @property
    def zeilen(self) -> list[dict]:
        return [{
            'offen': o,
            'position': o.position,
            'nehmen': self[f'nehmen_{o.position.pk}'],
            'menge': self[f'menge_{o.position.pk}'],
            #: „Alle auswählen“ ohne Optionen und Erfasstes.
            'mit_allen': not (o.position.optional
                              or o.position.pk in self.erfasst),
            'hinweise': [*o.hinweise,
                         *self.erfasst.get(o.position.pk, [])],
        } for o in self.offene]

    def clean(self):
        daten = super().clean()
        mengen: dict[int, Decimal] = {}
        for o in self.offene:
            pk = o.position.pk
            if not daten.get(f'nehmen_{pk}'):
                continue
            menge = daten.get(f'menge_{pk}')
            if f'menge_{pk}' in self.errors:
                continue
            if not menge or menge <= 0:
                self.add_error(f'menge_{pk}', 'Menge eintragen.')
                continue
            mengen[pk] = menge
        if not mengen and not self.errors:
            raise forms.ValidationError('Es ist nichts ausgewählt.')
        daten['mengen'] = mengen
        return daten


class AuftragsleistungMixin:

    @unfold_action(
        description='Leistung aus dem Auftrag',
        icon='playlist_add',
        permissions=['auftragsleistung'],
        url_path='auftragsleistung',
    )  # type: ignore
    def detail_auftragsleistung(self, request, object_id):
        beleg = self._beleg_oder_none(object_id)
        if beleg is None:
            return self._zurueck_zum_beleg(request, object_id)
        try:
            services.pruefe_abschlaege_uebernommen(beleg)
        except services.FakturaError as fehler:
            self.message_user(request, str(fehler), messages.WARNING)
            return self._zurueck_zum_beleg(request, beleg.pk)

        offene = services.offene_auftragspositionen(beleg)
        if not offene:
            # Auch nach doppelt gesendetem Formular.
            self.message_user(request, 'Kein festgeschriebener '
                              'Auftrag mit offener Leistung.',
                              messages.INFO)
            return self._zurueck_zum_beleg(request, beleg.pk)
        form = AuftragsleistungForm(request.POST or None, offene=offene)
        if request.method == 'POST' and form.is_valid():
            try:
                angelegt = services.auftragsleistung_uebernehmen(
                    beleg_id=beleg.pk, mengen=form.cleaned_data['mengen'],
                    stand=form.cleaned_data['stand'])
            except services.FakturaError as fehler:
                self.message_user(request, str(fehler), messages.ERROR)
            else:
                self.message_user(
                    request,
                    '1 Position übernommen.' if len(angelegt) == 1 else
                    f'{len(angelegt)} Positionen übernommen.',
                    messages.SUCCESS)
            return self._zurueck_zum_beleg(request, beleg.pk)

        return render(request, 'admin/faktura/auftragsleistung.html', {
            **self.admin_site.each_context(request),
            'title': 'Leistung aus dem Auftrag',
            'opts': self.opts,
            'beleg': beleg,
            'form': form,
            'zurueck': adresse_im_admin(beleg),
        })

    def _auftragsleistung_url(self, beleg) -> str:
        opts = self.model._meta
        return reverse(
            f'admin:{opts.app_label}_{opts.model_name}_detail_auftragsleistung',
            args=[beleg.pk])

    def _leistung_fehlt_melden(self, request, beleg) -> None:
        """Am Entwurf ohne Leistung, etwa nach pauschalen Abschlägen."""
        if (beleg is None or not beleg.ist_entwurf
                or beleg.positionen.filter(zeilenart=Zeilenart.LEISTUNG,
                                           ist_abzug=False).exists()
                or not self._auftragsleistung_moeglich(request, beleg)):
            return
        self.message_user(request, format_html(
            'Noch keine Leistung in der Rechnung. <a class="underline" '
            'href="{}">Leistung aus dem Auftrag übernehmen</a>',
            self._auftragsleistung_url(beleg)), messages.WARNING)

    def has_auftragsleistung_permission(self, request, object_id=None):
        """Unabhängig davon, ob noch Leistung offen ist, damit ein doppelt
        gesendetes Formular nicht mit 403 endet."""
        beleg = self._beleg_oder_none(object_id)
        return (beleg is not None and self.has_change_permission(request)
                and services.nimmt_auftragsleistung_auf(beleg))

    def _auftragsleistung_moeglich(self, request, beleg) -> bool:
        """Ob die Seite etwas anbietet, für Hinweis und Links."""
        return (self.has_auftragsleistung_permission(request, beleg.pk)
                and not services.anrechenbare_abschlagspositionen(beleg)
                and bool(services.offene_auftragspositionen(beleg)))
