"""Abrechnung von Regieberichten im Admin: Übernahme in den Rechnungsentwurf,
Abrechnungsstand am Regiebericht, Verweise zwischen beiden Belegen.

Gerechnet und geprüft wird in ``services.regie``.
"""

from decimal import Decimal

from django import forms
from django.contrib import admin, messages
from django.db.models import Count, Q
from django.shortcuts import render
from django.utils.functional import cached_property
from django.utils.html import format_html_join
from unfold.decorators import action as unfold_action
from unfold.enums import ActionVariant
from unfold.widgets import UnfoldAdminSelectWidget, UnfoldBooleanWidget

from .. import formate, services
from ..forms import BetragWidget
from ..models import Belegposition, BelegStatus
from .gemeinsam import adresse_im_admin


class SatzField(forms.ModelChoiceField):

    def label_from_instance(self, obj):
        return f'{obj.bezeichnung}, {formate.geld(obj.einzelpreis)} €/Std.'


class RegieuebernahmeForm(forms.Form):
    """Auswahl der offenen Regiepositionen eines Projekts, dazu der
    Stundensatz und je übriger Position der Preis.

    ``stand`` enthält die angebotenen Positionen. Weichen sie beim Absenden
    von den offenen ab, hat ein anderer Benutzer inzwischen berechnet oder
    ausgenommen, und die Auswahl ist zu wiederholen.
    """

    satz = SatzField(
        label='Stundensatz', queryset=None, required=False,
        empty_label='Auswählen', widget=UnfoldAdminSelectWidget)
    stand = forms.CharField(widget=forms.HiddenInput, required=False)

    def __init__(self, *args, positionen, **kwargs):
        super().__init__(*args, **kwargs)
        self.positionen = list(positionen)
        self.aktueller_stand = ','.join(str(p.pk) for p in self.positionen)
        self.artikel = services.katalogartikel(self.positionen)
        self.saetze = services.stundensaetze()
        self.fields['satz'].queryset = self.saetze
        if len(self.saetze) == 1:
            self.fields['satz'].initial = self.saetze[0]
        for p in self.positionen:
            self.fields[f'nehmen_{p.pk}'] = forms.BooleanField(
                required=False, initial=True, label=p.bezeichnung,
                widget=UnfoldBooleanWidget)
            if not services.ist_stunde(p):
                artikel = self.artikel.get(p.pk)
                self.fields[f'preis_{p.pk}'] = forms.DecimalField(
                    label=f'Preis {p.bezeichnung}', required=False,
                    max_digits=12, decimal_places=2, localize=True,
                    widget=BetragWidget,
                    initial=artikel.einzelpreis if artikel else None)

    @cached_property
    def mit_stunden(self) -> bool:
        return any(services.ist_stunde(p) for p in self.positionen)

    @property
    def zeilen(self) -> list[dict]:
        return [{
            'position': p,
            'nehmen': self[f'nehmen_{p.pk}'],
            'preis': (self[f'preis_{p.pk}']
                      if f'preis_{p.pk}' in self.fields else None),
        } for p in self.positionen]

    def clean(self):
        daten = super().clean()
        if daten.get('stand') != self.aktueller_stand:
            raise forms.ValidationError(
                'Die offenen Regieleistungen haben sich inzwischen geändert. '
                'Auswahl prüfen.')
        gewaehlt = [p for p in self.positionen if daten.get(f'nehmen_{p.pk}')]
        if not gewaehlt:
            raise forms.ValidationError('Es ist nichts ausgewählt.')
        if (any(services.ist_stunde(p) for p in gewaehlt)
                and not daten.get('satz')):
            self.add_error('satz', 'Stundensatz auswählen.')
        daten['positionen'] = [p.pk for p in gewaehlt]
        daten['preise'] = {
            p.pk: preis for p in gewaehlt
            if (preis := daten.get(f'preis_{p.pk}')) is not None}
        return daten


class RegieInRechnungMixin:
    """Detailaktion „Regieleistungen hinzufügen“ am Rechnungsentwurf."""

    @unfold_action(
        description='Regieleistungen hinzufügen',
        icon='engineering',
        permissions=['regieuebernahme'],
        url_path='regieleistungen',
        variant=ActionVariant.PRIMARY,
    )  # type: ignore
    def detail_regieleistungen(self, request, object_id):
        beleg = self._beleg_oder_none(object_id)
        if beleg is None:
            return self._zurueck_zum_beleg(request, object_id)

        form = RegieuebernahmeForm(
            request.POST or None,
            positionen=services.offene_regiepositionen(beleg.projekt)
            .select_related('beleg', 'lieferant'))
        if request.method == 'POST' and form.is_valid():
            try:
                angelegt = services.regie_uebernehmen(
                    beleg_id=beleg.pk,
                    position_ids=form.cleaned_data['positionen'],
                    stundensatz=form.cleaned_data['satz'],
                    preise=form.cleaned_data['preise'])
            except services.FakturaError as fehler:
                self.message_user(request, str(fehler), messages.ERROR)
            else:
                stunden = sum((p.menge for p in angelegt
                               if services.ist_stunde(p)), Decimal('0'))
                self.message_user(
                    request,
                    f'{len(angelegt)} Regieleistungen übernommen'
                    + (f', davon {formate.menge(stunden)} Std.' if stunden
                       else '.'),
                    messages.SUCCESS)
            return self._zurueck_zum_beleg(request, beleg.pk)

        return render(request, 'admin/faktura/regie_uebernehmen.html', {
            **self.admin_site.each_context(request),
            'title': 'Regieleistungen hinzufügen',
            'opts': self.opts,
            'beleg': beleg,
            'form': form,
            'darf_katalog': request.user.has_perm(
                'faktura.add_katalogposition'),
            'zurueck': adresse_im_admin(beleg),
        })

    def has_regieuebernahme_permission(self, request, object_id=None):
        """Nur, wenn das Projekt der Rechnung offene Regieleistungen hat."""
        if not (self.has_change_permission(request)
                and request.user.has_perm('faktura.view_regiebericht')):
            return False
        beleg = self._beleg_oder_none(object_id)
        return (beleg is not None and services.nimmt_regie_auf(beleg)
                and services.offene_regiepositionen(beleg.projekt).exists())

    def _regie_im_entwurf(self, request, beleg) -> str:
        """Links zu den Regieberichten des Projekts im Entwurf, leer ohne
        solche oder ohne Leserecht."""
        if not (services.nimmt_regie_auf(beleg)
                and request.user.has_perm('faktura.view_regiebericht')):
            return ''
        return format_html_join(', ', '<a class="underline" href="{}">{}</a>', (
            (adresse_im_admin(b), f'Entwurf {b.pk}')
            for b in services.regieberichte_im_entwurf(beleg.projekt)))

    def _regie_ohne_preis(self, beleg) -> str:
        """Regiepositionen des Entwurfs mit Preis 0 für die Meldung an der
        Rechnung."""
        zeilen = (beleg.positionen
                  .filter(regiepositionen__isnull=False, einzelpreis=0)
                  .distinct())
        return ', '.join(f'{p.position} „{p.bezeichnung}“' for p in zeilen)


class RegieabrechnungFilter(admin.SimpleListFilter):
    """Regieberichte mit offenen Positionen oder vollständig erledigte. Ohne
    Entwürfe."""

    title = 'Abrechnung'
    parameter_name = 'abrechnung'

    def lookups(self, request, model_admin):
        return [('offen', 'offen oder teilweise berechnet'),
                ('erledigt', 'erledigt')]

    def queryset(self, request, queryset):
        offen = services.offene_regiepositionen().order_by().values('beleg')
        if self.value() == 'offen':
            return queryset.filter(pk__in=offen)
        if self.value() == 'erledigt':
            return queryset.filter(
                status=BelegStatus.FESTGESCHRIEBEN).exclude(pk__in=offen)
        return queryset


class RegieabrechnungMixin:
    """Abrechnungsstand am Regiebericht: Spalte der Liste und Detailaktion
    „Abrechnung“, die auch „wird nicht berechnet“ setzt."""

    def get_queryset(self, request):
        berechnet = Q(positionen__regie_berechnet_in__isnull=False)
        return super().get_queryset(request).annotate(
            anzahl_berechnet=Count('positionen', filter=berechnet),
            anzahl_ausgenommen=Count(
                'positionen',
                filter=~berechnet & Q(positionen__nicht_berechnen=True)),
            anzahl_offen=Count(
                'positionen',
                filter=~berechnet & Q(positionen__nicht_berechnen=False)))

    @admin.display(description='Abrechnung')
    def abrechnung(self, beleg):
        """Leer am Entwurf, weil nur ausgegebene Berichte berechnet werden."""
        if beleg.ist_entwurf:
            return ''
        return str(services.Regiestand(
            offen=beleg.anzahl_offen, berechnet=beleg.anzahl_berechnet,
            ausgenommen=beleg.anzahl_ausgenommen))

    @unfold_action(
        description='Abrechnung',
        icon='request_quote',
        permissions=['abrechnung'],
        url_path='abrechnung',
    )  # type: ignore
    def detail_abrechnung(self, request, object_id):
        beleg = self._beleg_oder_none(object_id)
        if beleg is None:
            return self._zurueck_zum_beleg(request, object_id)
        # Ohne Objekt, weil der festgeschriebene Bericht selbst gesperrt ist.
        darf_aendern = self.has_change_permission(request)
        if request.method == 'POST' and darf_aendern:
            kennungen = [int(k) for k in request.POST.getlist('ausnehmen')
                         if k.isdigit()]
            if services.berechnung_ausnehmen(
                    beleg_id=beleg.pk, position_ids=kennungen):
                self.message_user(request, 'Abrechnung gesichert.',
                                  messages.SUCCESS)
            return self._zurueck_zum_beleg(request, beleg.pk)

        positionen = list(
            services.regiepositionen().filter(beleg=beleg.pk)
            .select_related('regie_berechnet_in__beleg'))
        for p in positionen:
            p.rechnung = (p.regie_berechnet_in.beleg
                          if p.regie_berechnet_in_id else None)
            p.rechnung_url = (adresse_im_admin(p.rechnung)
                              if p.rechnung and request.user.has_perm(
                                  'faktura.view_rechnung') else '')
        return render(request, 'admin/faktura/regie_abrechnung.html', {
            **self.admin_site.each_context(request),
            'title': 'Abrechnung',
            'opts': self.opts,
            'beleg': beleg,
            'positionen': positionen,
            'darf_aendern': darf_aendern and any(
                p.rechnung is None for p in positionen),
            'zurueck': adresse_im_admin(beleg),
        })

    def has_abrechnung_permission(self, request, object_id=None):
        if not self.has_view_permission(request):
            return False
        beleg = self._beleg_oder_none(object_id)
        return beleg is not None and not beleg.ist_entwurf


def regieverweise(request, positionen) -> dict[int, list]:
    """Verweise zwischen Regieposition und Rechnungsposition in beide
    Richtungen (``erweiterungen.positionsverweise``)."""
    darf_rechnung = request.user.has_perm('faktura.view_rechnung')
    darf_bericht = request.user.has_perm('faktura.view_regiebericht')
    verweise: dict[int, list] = {}
    kennungen = [p.pk for p in positionen]
    zeilen = (Belegposition.objects
              .filter(Q(pk__in=kennungen) | Q(regie_berechnet_in__in=kennungen),
                      regie_berechnet_in__isnull=False)
              .select_related('beleg', 'regie_berechnet_in__beleg'))
    eigene = set(kennungen)
    for regie in zeilen:
        if regie.pk in eigene:
            ziel = regie.regie_berechnet_in.beleg
            verweise.setdefault(regie.pk, []).append(
                (f'berechnet in {ziel}',
                 adresse_im_admin(ziel) if darf_rechnung else ''))
        if regie.regie_berechnet_in_id in eigene:
            verweise.setdefault(regie.regie_berechnet_in_id, []).append(
                (f'aus {regie.beleg}',
                 adresse_im_admin(regie.beleg) if darf_bericht else ''))
    for p in positionen:
        if p.nicht_berechnen and not p.regie_berechnet_in_id:
            verweise.setdefault(p.pk, []).append(('wird nicht berechnet', ''))
    return verweise
