"""Übernahme eines Fremdangebots in das eigene Angebot.

Zwei Einstiege, ein Dialog: „In Angebot übernehmen“ am geprüften Fremdangebot
und „Fremdangebot übernehmen“ am Angebotsentwurf (``core.erweiterungen
.belegaktion``, registriert in ``ZeitenConfig.ready``). Gerechnet wird in
``services.in_angebot_uebernehmen``.
"""

from decimal import Decimal

from django import forms
from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from unfold.decorators import action as unfold_action
from unfold.enums import ActionVariant
from unfold.widgets import (
    UnfoldAdminDecimalFieldWidget,
    UnfoldAdminSelectWidget,
    UnfoldBooleanWidget,
)

from core.adminhilfen import mit_stand
from core.exceptions import FachlicherFehler
from faktura.admin.gemeinsam import adresse_im_admin
from faktura.models import Beleg, BelegStatus, BelegTyp
from faktura.services import beleg_anlegen

from .. import services
from ..models import Fremdangebot, Fremdangebotsposition

#: Wert der Zielauswahl für ein neues Angebot.
NEU = 'neu'


def angebotsentwuerfe(projekt):
    return Beleg.objects.filter(
        projekt=projekt, typ=BelegTyp.ANGEBOT,
        status=BelegStatus.ENTWURF).order_by('-pk')


class UebernahmeForm(forms.Form):
    """Ziel, Aufschlag und je Position ein Haken.

    Vorausgewählt ist, was zur Angebotssumme zählt und noch in keinem Angebot
    steht. Ein Nachlass des Lieferanten nicht, weil er sonst als eigene Zeile
    im Angebot an den Kunden stünde.
    """

    ziel = forms.ChoiceField(label='Angebot', widget=UnfoldAdminSelectWidget)
    aufschlag = forms.DecimalField(
        label='Aufschlag in %', min_value=Decimal('-99'),
        max_value=Decimal('1000'), max_digits=6, decimal_places=2,
        initial=Decimal('0'), widget=UnfoldAdminDecimalFieldWidget)

    def __init__(self, *args, positionen, entwuerfe, darf_anlegen, **kwargs):
        super().__init__(*args, **kwargs)
        self.positionen = positionen
        ziele = [(str(b.pk), f'{b}{", " + b.betreff if b.betreff else ""}')
                 for b in entwuerfe]
        if darf_anlegen:
            ziele.append((NEU, 'Neues Angebot'))
        self.fields['ziel'].choices = ziele
        for p in positionen:
            self.fields[f'nehmen_{p.pk}'] = forms.BooleanField(
                required=False, widget=UnfoldBooleanWidget,
                initial=(not p.optional and p.betrag_netto >= 0
                         and p.uebernommen_in_id is None))

    @property
    def zeilen(self) -> list[dict]:
        return [{'position': p, 'nehmen': self[f'nehmen_{p.pk}']}
                for p in self.positionen]

    def clean(self):
        daten = super().clean()
        daten['positionen'] = [p.pk for p in self.positionen
                               if daten.get(f'nehmen_{p.pk}')]
        if not daten['positionen']:
            raise forms.ValidationError('Mindestens eine Position auswählen.')
        return daten


class InAngebotMixin:
    """„In Angebot übernehmen“ am geprüften Fremdangebot."""

    @unfold_action(description='In Angebot übernehmen', icon='input',
                   url_path='in-angebot', permissions=['in_angebot'],
                   variant=ActionVariant.PRIMARY)
    def detail_in_angebot(self, request, object_id):
        angebot = get_object_or_404(
            Fremdangebot.objects.select_related('projekt', 'lieferant'),
            pk=object_id)
        positionen = list(angebot.positionen.select_related(
            'uebernommen_in__beleg'))
        entwuerfe = list(angebotsentwuerfe(angebot.projekt))
        form = UebernahmeForm(
            request.POST or None, positionen=positionen, entwuerfe=entwuerfe,
            darf_anlegen=request.user.has_perm('faktura.add_angebot'),
            initial={'ziel': request.GET.get('beleg')
                     or (entwuerfe[0].pk if entwuerfe else NEU)})
        if request.method == 'POST' and form.is_valid():
            try:
                beleg, anzahl = _uebernehmen(angebot, form.cleaned_data)
            except FachlicherFehler as fehler:
                self.message_user(request, str(fehler), messages.ERROR)
            else:
                self.message_user(
                    request,
                    f'{anzahl} {"Position" if anzahl == 1 else "Positionen"} '
                    f'aus {angebot} übernommen.', messages.SUCCESS)
                return redirect(adresse_im_admin(beleg))
        return render(request, 'admin/erfassung/fremdangebot_uebernehmen.html', {
            **self.admin_site.each_context(request),
            'title': 'In Angebot übernehmen',
            'opts': self.opts,
            'angebot': angebot,
            'form': form,
            'skript': mit_stand('erfassung/js/fremdangebot_uebernehmen.js'),
            'zurueck': reverse('admin:erfassung_fremdangebot_change',
                               args=[angebot.pk]),
        })

    def has_in_angebot_permission(self, request, object_id=None):
        """Geprüft, mit Projekt, und ein Angebot ist änderbar."""
        return (self.has_view_permission(request)
                and request.user.has_perm('faktura.change_angebot')
                and Fremdangebot.objects.filter(
                    pk=object_id, geprueft=True, projekt__isnull=False,
                    positionen__isnull=False).exists())


def _uebernehmen(angebot, daten) -> tuple[Beleg, int]:
    from django.db import transaction

    with transaction.atomic():
        if daten['ziel'] == NEU:
            beleg = beleg_anlegen(projekt=angebot.projekt,
                                  typ=BelegTyp.ANGEBOT)
        else:
            beleg = Beleg.objects.get(pk=daten['ziel'])
        angelegt = services.in_angebot_uebernehmen(
            angebot_id=angebot.pk, beleg_id=beleg.pk,
            position_ids=daten['positionen'], aufschlag=daten['aufschlag'])
    return beleg, len(angelegt)


# ── Einstieg am eigenen Angebot ───────────────────────────────────────────

@unfold_action(description='Fremdangebot übernehmen', icon='input',
               url_path='fremdangebot', permissions=['fremdangebot'],
               variant=ActionVariant.PRIMARY)  # type: ignore
def detail_fremdangebot(self, request, object_id):
    """Bei einem Fremdangebot direkt in den Dialog, sonst zuerst die Auswahl."""
    beleg = self._beleg_oder_none(object_id)
    if beleg is None:
        return self._zurueck_zum_beleg(request, object_id)
    angebote = list(services.uebernehmbare_angebote(beleg.projekt)
                    .select_related('lieferant'))
    for angebot in angebote:
        angebot.dialog_url = (
            f'{reverse("admin:erfassung_fremdangebot_detail_in_angebot", args=[angebot.pk])}'
            f'?beleg={beleg.pk}')
    if len(angebote) == 1:
        return redirect(angebote[0].dialog_url)
    return render(request, 'admin/erfassung/fremdangebot_auswahl.html', {
        **self.admin_site.each_context(request),
        'title': 'Fremdangebot übernehmen',
        'opts': self.opts,
        'beleg': beleg,
        'angebote': angebote,
        'zurueck': adresse_im_admin(beleg),
    })


def has_fremdangebot_permission(self, request, object_id=None):
    if not (self.has_change_permission(request)
            and request.user.has_perm('erfassung.view_fremdangebot')):
        return False
    beleg = self._beleg_oder_none(object_id)
    return (beleg is not None and services.nimmt_fremdangebot_auf(beleg)
            and services.uebernehmbare_angebote(beleg.projekt).exists())


def fremdangebotsverweise(request, positionen) -> dict[int, list]:
    """Verweis von der Angebotsposition auf das Fremdangebot
    (``erweiterungen.positionsverweise``)."""
    if not request.user.has_perm('erfassung.view_fremdangebot'):
        return {}
    verweise: dict[int, list] = {}
    for fremd in Fremdangebotsposition.objects.filter(
            uebernommen_in__in=[p.pk for p in positionen]).select_related(
            'angebot__lieferant'):
        verweise.setdefault(fremd.uebernommen_in_id, []).append((
            f'aus {fremd.angebot}, Einkauf {_geld(fremd.einkaufspreis)} €',
            reverse('admin:erfassung_fremdangebot_change',
                    args=[fremd.angebot_id])))
    return verweise


def _geld(wert) -> str:
    from faktura.formate import geld
    return geld(wert)
