"""Kalkulation im Admin: Seite einer Positionskalkulation, Rechnen während der
Eingabe, Link an der Position in Angebot und Auftrag.

Die Seite ist ein gewöhnlicher ``ModelAdmin`` mit drei Inlines. Damit gelten
Rechte, Optimistic Locking, Leseansicht und Verlauf wie an jeder Maske.
Gerechnet wird in ``services.kalkulation``, auch während der Eingabe.
"""

import re
from decimal import Decimal

from django import forms
from django.conf import settings
from django.contrib import admin, messages
from django.contrib.admin.templatetags.admin_urls import add_preserved_filters
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Count
from django.forms import Script
from django.http import Http404, HttpResponseNotAllowed, JsonResponse
from django.shortcuts import get_object_or_404, redirect
from django.urls import path, reverse
from django.utils.html import format_html
from unfold import admin as unfold_admin
from unfold.decorators import action as unfold_action

from core import erweiterungen
from core.adminhilfen import (
    Kopfleiste,
    jquery_entdoppeln,
    mit_stand,
    skript_mit_stand,
    suchauswahl_media,
    weitere,
)
from core.optimistic_locking import VersionAdminMixin

from .. import ereignisse, formate, services
from ..kalkulationsformulare import (
    KalkulationsvorlageForm,
    KalkulationszeileForm,
    KalkulationszeilenFormSet,
    PositionskalkulationForm,
)
from ..models import (
    Abschnitt,
    Belegposition,
    Kalkulationsvorlage,
    Kalkulationszeile,
    Katalogposition,
    Positionskalkulation,
    Vorlagenzeile,
    Zeilenart,
    proxy_fuer,
)
from ..models import einheit as einheit_tabelle
from .gemeinsam import adresse_im_admin, antwort_auf


def _gesperrt(kalkulation) -> bool:
    """Ob der Beleg der Kalkulation festgeschrieben ist. Vorlagen haben
    keinen Beleg."""
    return (isinstance(kalkulation, Positionskalkulation)
            and kalkulation.position_id is not None
            and not kalkulation.position.beleg.ist_aenderbar)


class ZeilenInline(unfold_admin.TabularInline):
    """Zeilen eines Abschnitts; Unterklassen setzen ``model``, ``abschnitt``
    und ``formset`` (``zeilen_inlines``)."""

    form = KalkulationszeileForm
    extra = 1
    show_title = False
    positionszeile = True
    ohne_nummernspalte = True
    ordering_field = 'reihenfolge'
    hide_ordering_field = True
    template_after = 'admin/faktura/kalkulation_summe.html'
    abschnitt = ''

    #: Die Bezeichnung zuerst, weil Unfold den Griff zum Verschieben in das
    #: erste Feld setzt.
    fields = ['bezeichnung', 'katalog', 'menge', 'einheit', 'bezug',
              'verschnitt', 'preis', 'zuschlag', 'betrag', 'bemerkung',
              'menge_ansatz', 'preis_ansatz', 'reihenfolge']
    readonly_fields = ['betrag']
    erste_zeile_felder = ['katalog']
    zweite_zeile_felder = ['bemerkung']
    zweite_zeile_links = ['bemerkung']
    pflichtspalten = ['bezeichnung', 'preis']

    SPALTENKOEPFE = {'bezug': 'Bezug', 'verschnitt': 'Verschnitt %',
                     'preis': 'Preis netto', 'zuschlag': 'Zuschlag %'}

    def get_formset(self, request, obj=None, **kwargs):
        self._kopf = obj
        kwargs.setdefault('labels', self.SPALTENKOEPFE)
        return super().get_formset(request, obj, **kwargs)

    def get_queryset(self, request):
        return super().get_queryset(request).filter(abschnitt=self.abschnitt)

    def _nur_lesen(self, request, obj) -> bool:
        return not (self.has_change_permission(request, obj)
                    or self.has_add_permission(request, obj))

    def get_fields(self, request, obj=None):
        felder = list(super().get_fields(request, obj))
        ohne = set()
        if self.abschnitt == Abschnitt.LOHN:
            ohne.add('verschnitt')
        if self._nur_lesen(request, obj):
            ohne |= {'katalog', 'menge_ansatz', 'preis_ansatz', 'reihenfolge'}
            self.ordering_field = None
        return [f for f in felder if f not in ohne]

    @admin.display(description='Betrag')
    def betrag(self, zeile):
        """Betrag je Einheit der Position (R-202). An neuen Zeilen trägt ihn
        kalkulation.js ein."""
        if zeile.pk is None or self._kopf is None:
            return '-'
        return formate.kalkulationsbetrag(services.kalkulation_berechnen(
            self._kopf, [zeile], kalkulierte_menge(self._kopf)).summe)

    def has_add_permission(self, request, obj=None):
        return not _gesperrt(obj) and super().has_add_permission(request, obj)

    def has_change_permission(self, request, obj=None):
        return (not _gesperrt(obj)
                and super().has_change_permission(request, obj))

    def has_delete_permission(self, request, obj=None):
        return (not _gesperrt(obj)
                and super().has_delete_permission(request, obj))


#: Bezeichnung einer Zeile für den Knopf „… hinzufügen“.
_ZEILE = {Abschnitt.MATERIAL: 'Material', Abschnitt.LOHN: 'Lohn',
          Abschnitt.FREMDLEISTUNG: 'Fremdleistung'}


def zeilen_inlines(modell) -> list[type[ZeilenInline]]:
    """Je Abschnitt ein Inline auf dasselbe Modell."""
    return [
        type(f'{modell.__name__}{abschnitt.name.title()}Inline',
             (ZeilenInline,), {
                 'model': modell,
                 'abschnitt': abschnitt.value,
                 'verbose_name': _ZEILE[abschnitt],
                 'verbose_name_plural': abschnitt.label,
                 'formset': type(
                     f'{modell.__name__}{abschnitt.name.title()}FormSet',
                     (KalkulationszeilenFormSet,),
                     {'abschnitt': abschnitt.value}),
             })
        for abschnitt in Abschnitt
    ]


def kalkulierte_menge(kopf) -> Decimal:
    """Teiler der Zeilen mit Bezug „gesamt“. Eine Vorlage hat keine
    Position; ihre Beträge gelten für die Menge 1."""
    return (kopf.menge if isinstance(kopf, Positionskalkulation)
            else Decimal('1'))


def _nur_lesen(modell, name):
    """Kopffeld in der Leseansicht. Django zeigt dort alle Nachkommastellen
    des Datenbankfelds („20,000000“)."""
    @admin.display(description=modell._meta.get_field(name).verbose_name)
    def anzeige(self, kopf):
        return formate.menge(getattr(kopf, name))
    return anzeige


def anzeigewerte(kopf, werte) -> dict[str, str]:
    """Summen und Preise der Seite als Text; Schlüssel wie ``data-wert`` in
    den Templates."""
    anzeige = {f'summe_{abschnitt}': formate.kalkulationsbetrag(betrag)
               for abschnitt, betrag in werte.je_abschnitt.items()}
    if not isinstance(kopf, Positionskalkulation):
        return anzeige
    preis = werte.einheitspreis
    position = kopf.position
    differenz = werte.abweichung(position.einzelpreis)
    return {
        **anzeige,
        'einheitspreis': formate.geld_mit_waehrung(preis) or '-',
        'gesamt': '-' if preis is None else formate.geld_mit_waehrung(
            services.positionssumme(menge=position.menge, einzelpreis=preis)),
        'positionspreis': formate.geld_mit_waehrung(position.einzelpreis),
        # Leer ohne Abweichung, die Seite blendet die Angabe dann aus.
        'abweichung': (formate.geld_mit_waehrung(differenz)
                       if differenz else ''),
    }


class KalkulationAdminBasis(Kopfleiste, VersionAdminMixin,
                            unfold_admin.ModelAdmin):
    """Gemeinsam für Kalkulation und Vorlage: Skripte und der Endpunkt, der
    die Beträge während der Eingabe rechnet."""

    warn_unsaved_form = True

    zuschlag_material_lesen = _nur_lesen(Kalkulationsvorlage,
                                         'zuschlag_material')
    zuschlag_lohn_lesen = _nur_lesen(Kalkulationsvorlage, 'zuschlag_lohn')
    zuschlag_fremdleistung_lesen = _nur_lesen(Kalkulationsvorlage,
                                              'zuschlag_fremdleistung')

    def _kopffelder(self, request, obj, *felder) -> tuple[str, ...]:
        if obj is not None and not self.has_change_permission(request, obj):
            return tuple(f'{name}_lesen' for name in felder)
        return felder

    def get_inlines(self, request, obj):
        """In der Leseansicht ohne leere Abschnitte."""
        inlines = super().get_inlines(request, obj)
        if obj is None or self.has_change_permission(request, obj):
            return inlines
        belegt = set(obj.zeilen.values_list('abschnitt', flat=True))
        return [i for i in inlines if i.abschnitt in belegt]

    @property
    def media(self):
        extra = '' if settings.DEBUG else '.min'
        zusammen = super().media + suchauswahl_media() + forms.Media(
            css={'all': [mit_stand('faktura/css/faktura_admin.css')]},
            js=[  # type: ignore[list-item]
                # Erneut aufgeführt, damit die eigenen danach stehen (wie
                # ``BelegAdmin.media``).
                f'admin/js/vendor/jquery/jquery{extra}.js',
                f'admin/js/vendor/select2/select2.full{extra}.js',
                'admin/js/vendor/select2/i18n/de.js',
                'admin/js/jquery.init.js',
                skript_mit_stand('faktura/js/katalog_suche.js'),
                skript_mit_stand('faktura/js/zweite_zeile.js'),
                # Nach dem Formular, weil es dessen Felder liest.
                Script(mit_stand('faktura/js/kalkulation.js'), defer=True),
            ])
        return jquery_entdoppeln(zusammen, extra)

    def get_urls(self):
        name = f'{self.opts.app_label}_{self.opts.model_name}_rechnen'
        ansicht = self.admin_site.admin_view(self.ansicht_rechnen)
        return [
            path('rechnen/', ansicht, name=name),
            path('<int:pk>/rechnen/', ansicht, name=name),
            *super().get_urls(),
        ]

    def _rechnen_url(self, obj) -> str:
        return reverse(
            f'admin:{self.opts.app_label}_{self.opts.model_name}_rechnen',
            args=[obj.pk] if obj is not None else [])

    def _kopf_zum_rechnen(self, request, pk):
        """Gespeicherter oder neuer Kopf, dem die Eingaben zugewiesen werden.
        Gespeichert wird er nicht."""
        if pk is None:
            if not self.has_add_permission(request):
                raise PermissionDenied
            return self.model()
        kopf = get_object_or_404(self.get_queryset(request), pk=pk)
        if not self.has_view_permission(request, kopf):
            raise PermissionDenied
        return kopf

    def ansicht_rechnen(self, request, pk=None):
        """Rechnet die gesendeten Eingaben der Maske, ohne zu speichern.

        Dieselben Formulare und ``services.kalkulation_berechnen`` wie beim Sichern.
        Zeilen mit fehlenden oder ungültigen Angaben zählen nicht in die
        Summen; ``unvollstaendig`` nennt ihre Anzahl. ``_uebernehmen`` nennt
        die Zeile, in der eben eine Katalogposition gewählt wurde.
        """
        if request.method != 'POST':
            return HttpResponseNotAllowed(['POST'])
        kopf = self._kopf_zum_rechnen(request, pk)
        daten = request.POST.copy()
        antwort: dict = {'zeilen': {}, 'fehler': {}, 'unvollstaendig': 0}
        uebernommen = self._aus_katalog(daten)

        kopfformular = self.form(daten, instance=kopf)
        kopfformular.is_valid()
        antwort['fehler'] = {
            name: str(fehler[0])
            for name, fehler in kopfformular.errors.items()
            if name in ('menge', *services.ZUSCHLAGSFELDER)}

        gueltig = []
        for klasse, inline in self.get_formsets_with_inlines(request, kopf):
            formset = klasse(daten, instance=kopf,
                             queryset=inline.get_queryset(request))
            for formular in formset.forms:
                zeile = self._zeile(formular, formset)
                if zeile is None:
                    continue
                antwort['zeilen'][formular.prefix] = zeile
                if formular.errors:
                    antwort['unvollstaendig'] += 1
                else:
                    gueltig.append((formular.prefix, formular.instance))
        for prefix, werte in uebernommen.items():
            antwort['zeilen'].setdefault(prefix, {})['katalog'] = werte

        if not antwort['fehler']:
            ergebnis = services.kalkulation_berechnen(
                kopf, [zeile for _, zeile in gueltig],
                kalkulierte_menge(kopf))
            for (prefix, _), wert in zip(gueltig, ergebnis.zeilen,
                                         strict=True):
                antwort['zeilen'][prefix]['betrag'] = (
                    formate.kalkulationsbetrag(wert.betrag))
            antwort['werte'] = anzeigewerte(kopf, ergebnis)
        return JsonResponse(antwort)

    @staticmethod
    def _aus_katalog(daten) -> dict[str, dict]:
        """Ersetzt in ``daten`` die Werte der Zeile ``_uebernehmen`` durch die
        der gewählten Katalogposition und gibt sie für die Felder zurück."""
        prefix = daten.get('_uebernehmen', '')
        abschnitt = prefix.rpartition('-')[0]
        gewaehlt = daten.get(f'{prefix}-katalog', '')
        if abschnitt not in Abschnitt.values or not gewaehlt.isdigit():
            return {}
        artikel = Katalogposition.objects.filter(pk=gewaehlt).first()
        if artikel is None:
            return {}
        werte = services.zeile_aus_katalog(artikel, abschnitt)
        felder = {
            'bezeichnung': werte['bezeichnung'],
            'einheit': werte['einheit'],
            'preis': formate.ansatz(werte['preis'], mindestens=2),
            'preis_ansatz': '',
            'zuschlag': ('' if werte['zuschlag'] is None
                         else formate.menge_im_feld(werte['zuschlag'])),
        }
        for name, wert in felder.items():
            daten[f'{prefix}-{name}'] = wert
        return {prefix: {
            **felder,
            'einheit_anzeige': einheit_tabelle.anzeige(werte['einheit'])}}

    @staticmethod
    def _zeile(formular, formset) -> dict | None:
        """Antwort zu einer Zeile: Ergebnis und Text der Rechenansätze,
        Fehler ausgefüllter Felder. ``None`` für leere und gelöschte
        Zeilen."""
        formular.full_clean()
        if formset._should_delete_form(formular) or (
                formular.instance.pk is None and not formular.has_changed()):
            return None
        antwort: dict = {'fehler': {}}
        for name in ('menge', 'preis'):
            wert = formular.cleaned_data.get(name)
            if name in formular.errors:
                if formular.data.get(formular.add_prefix(name), '').strip():
                    antwort['fehler'][name] = str(formular.errors[name][0])
            elif wert is not None:
                antwort[name] = formular.fields[name].anzeige(wert)
                antwort[f'{name}_ansatz'] = formular.cleaned_data.get(
                    f'{name}_ansatz', '')
        return antwort


@admin.register(Positionskalkulation)
class PositionskalkulationAdmin(KalkulationAdminBasis):
    """Seite der Kalkulation einer Position, erreichbar nur über den Link an
    der Position. Ohne Menüeintrag und ohne Liste."""

    form = PositionskalkulationForm
    inlines = zeilen_inlines(Kalkulationszeile)
    change_form_template = 'admin/faktura/kalkulation_form.html'
    change_form_outer_before_template = 'admin/faktura/kalkulation_kopf.html'

    actions_detail = [weitere('detail_als_vorlage')]

    menge_lesen = _nur_lesen(Positionskalkulation, 'menge')

    def has_module_permission(self, request):
        return False

    def changelist_view(self, request, extra_context=None):
        return redirect('admin:faktura_angebot_changelist')

    def get_queryset(self, request):
        return super().get_queryset(request).select_related('position__beleg')

    def has_change_permission(self, request, obj=None):
        return (not _gesperrt(self._laden(obj))
                and super().has_change_permission(request, obj))

    def has_delete_permission(self, request, obj=None):
        return (not _gesperrt(self._laden(obj))
                and super().has_delete_permission(request, obj))

    def _laden(self, obj):
        """Unfold übergibt bei Detailaktionen den Primärschlüssel."""
        if obj is None or isinstance(obj, Positionskalkulation):
            return obj
        return self.model.objects.filter(pk=obj).select_related(
            'position__beleg').first()

    def _kopf_zum_rechnen(self, request, pk):
        kopf = super()._kopf_zum_rechnen(request, pk)
        if pk is None:
            kopf.position = self._position(request)
        return kopf

    # -- Anlegen: ``add/?position=<pk>`` -----------------------------------

    def _position(self, request, sperren: bool = False) -> Belegposition:
        """Position aus der Adresse."""
        kennung = request.GET.get('position', '')
        if not kennung.isdigit():
            raise Http404
        abfrage = Belegposition.objects.select_related('beleg')
        if sperren:
            abfrage = abfrage.select_for_update(of=('self',))
        return get_object_or_404(abfrage, pk=kennung)

    def add_view(self, request, form_url='', extra_context=None):
        """Anlegen beim ersten Sichern, damit ein bloßer Aufruf keine leere
        Kalkulation hinterlässt.

        Beim Sichern ist die Position gesperrt. Hat ein anderer Benutzer
        inzwischen ihre Kalkulation angelegt, führt der Aufruf dorthin.
        """
        if not self.has_add_permission(request):
            raise PermissionDenied
        with transaction.atomic():
            position = self._position(request,
                                      sperren=request.method == 'POST')
            vorhanden = Positionskalkulation.objects.filter(
                position=position).first()
            if vorhanden is not None:
                if request.method == 'POST':
                    self.message_user(
                        request, 'Zu dieser Position gibt es inzwischen eine '
                        'Kalkulation. Die Eingaben sind nicht gesichert.',
                        messages.WARNING)
                return redirect(self._mit_filter(request, reverse(
                    'admin:faktura_positionskalkulation_change',
                    args=[vorhanden.pk])))
            try:
                if not position.beleg.ist_aenderbar:
                    raise services.FalscherStatus(
                        f'{position.beleg} ist festgeschrieben.')
                vorgabe = services.neue_kalkulation(position)
            except services.FakturaError as fehler:
                self.message_user(request, str(fehler), messages.WARNING)
                return redirect(self._belegadresse(request, position.beleg))
            request._kalkulation = vorgabe
            return super().add_view(request, form_url, extra_context)

    def get_changeform_initial_data(self, request):
        vorgabe = request._kalkulation
        return {name: getattr(vorgabe, name)
                for name in ('menge', *services.ZUSCHLAGSFELDER)}

    def save_form(self, request, form, change):
        kalkulation = super().save_form(request, form, change)
        if not change:
            kalkulation.position = request._kalkulation.position
        return kalkulation

    # -- Maske --------------------------------------------------------------

    def get_fieldsets(self, request, obj=None):
        felder = self._kopffelder(request, obj, 'menge',
                                  *services.ZUSCHLAGSFELDER)
        if self._mit_vorlage(request, obj):
            felder = ('vorlage', *felder)
        return [(None, {'fields': [felder], 'classes': ['pw-kopfzeile']})]

    def _mit_vorlage(self, request, obj) -> bool:
        """Eine Vorlage füllt nur eine leere Kalkulation."""
        return ((obj is None or not obj.zeilen.exists())
                and self.has_change_permission(request, obj)
                and Kalkulationsvorlage.objects.exists())

    def get_form(self, request, obj=None, change=False, **kwargs):
        if not self._mit_vorlage(request, obj):
            kwargs['form'] = type('OhneVorlage', (self.form,),
                                  {'vorlage': None})
        formular = super().get_form(request, obj, change=change, **kwargs)
        position = (obj or request._kalkulation).position
        einheit = position.einheit_anzeige
        if einheit and 'menge' in formular.base_fields:
            formular.base_fields['menge'].label = (
                f'Kalkulierte Menge ({einheit})')
        return formular

    def get_formset_kwargs(self, request, obj, inline, prefix):
        """Auswahl „je Stk“ statt „je Einheit“."""
        kalkulation = getattr(request, '_kalkulation', None) or obj
        angaben = super().get_formset_kwargs(request, obj, inline, prefix)
        einheit = kalkulation.position.einheit_anzeige
        if einheit:
            angaben['je_einheit'] = f'je {einheit}'
        return angaben

    def render_change_form(self, request, context, add=False, change=False,
                           form_url='', obj=None):
        kalkulation = obj or request._kalkulation
        position = kalkulation.position
        # Als Proxy der Belegart, für den Namen in der Kopfleiste.
        beleg = proxy_fuer(position.beleg.typ, position.beleg.rechnungsart
                           ).objects.get(pk=position.beleg_id)
        werte = (services.kalkulationswerte(obj) if obj is not None
                 else services.kalkulation_berechnen(kalkulation, [], kalkulation.menge))
        gewechselt = (obj is not None and position.menge > 0
                      and position.menge != obj.menge)
        context.update({
            'title': f'Kalkulation {position.position}',
            'show_save_and_add_another': False,
            'kalkulation': kalkulation,
            'position': position,
            'beleg': beleg,
            'beleg_opts': beleg._meta,
            'beleg_url': self._belegadresse(request, beleg),
            'rechnen_url': self._rechnen_url(obj) + (
                '' if obj is not None else f'?position={position.pk}'),
            'werte': anzeigewerte(kalkulation, werte),
            'neue_menge': position.menge if gewechselt else None,
            'aenderbar': beleg.ist_aenderbar,
            'verweise': erweiterungen.verweise_zur_kalkulation(
                request, position),
        })
        return super().render_change_form(request, context, add, change,
                                          form_url, obj)

    # -- Sichern ------------------------------------------------------------

    def changeform_view(self, request, object_id=None, form_url='',
                        extra_context=None):
        """POST auf eine inzwischen gesperrte Kalkulation: Warnung statt 403,
        wie am Beleg."""
        if request.method == 'POST' and object_id:
            kalkulation = self._laden(object_id)
            if (kalkulation is not None and _gesperrt(kalkulation)
                    and self.has_view_permission(request, kalkulation)):
                self.message_user(
                    request, f'{kalkulation.position.beleg} ist inzwischen '
                    'festgeschrieben. Die Änderungen sind nicht gesichert.',
                    messages.WARNING)
                return redirect(request.get_full_path())
        try:
            return super().changeform_view(request, object_id, form_url,
                                           extra_context)
        except services.UngueltigerBetrag as fehler:
            # Die Transaktion der Maske ist zurückgerollt.
            self.message_user(request, f'{fehler} Nicht gesichert.',
                              messages.ERROR)
            return redirect(request.get_full_path())

    def save_related(self, request, form, formsets, change):
        """Übernimmt nach den Zeilen die Vorlage und den Preis (R-204)."""
        super().save_related(request, form, formsets, change)
        kalkulation = form.instance
        position = kalkulation.position
        vorher = Belegposition.objects.values_list(
            'einzelpreis', flat=True).get(pk=position.pk)
        vorlage = form.cleaned_data.get('vorlage')
        if vorlage is not None:
            if kalkulation.zeilen.exists():
                self.message_user(
                    request, f'Vorlage „{vorlage}“ nicht übernommen, die '
                    'Kalkulation hat schon Zeilen.', messages.WARNING)
            else:
                services.vorlage_uebernehmen(kalkulation, vorlage)
        preis = services.kalkulationspreis_uebernehmen(kalkulation)
        if preis is not None and preis != vorher:
            self._am_beleg_vermerken(request, position, preis)

    def _am_beleg_vermerken(self, request, position, preis) -> None:
        """Verlaufseintrag und Ereignis am Beleg, dessen Summe sich mit dem
        Preis der Position ändert."""
        beleg = position.beleg
        beleg_admin = self.admin_site.get_model_admin(
            proxy_fuer(beleg.typ, beleg.rechnungsart))
        beleg_admin._vermerken(
            request, beleg,
            f'Pos. {position.position}: Preis '
            f'{formate.geld_mit_waehrung(preis)} aus der Kalkulation.')
        ereignisse.melden(ereignisse.GEAENDERT, beleg)

    # -- Vorlage ------------------------------------------------------------

    def has_als_vorlage_permission(self, request, object_id=None):
        """Auch am festgeschriebenen Beleg, weil dabei nur gelesen wird."""
        return (request.user.has_perm('faktura.add_kalkulationsvorlage')
                and Kalkulationszeile.objects.filter(
                    kalkulation=object_id).exists())

    @unfold_action(
        description='Als Vorlage sichern',
        icon='bookmark_add',
        permissions=['als_vorlage'],
        url_path='als-vorlage',
        dialog={
            'title': 'Als Vorlage sichern?',
            'description': 'Legt eine Kalkulationsvorlage mit den gesicherten '
                           'Zeilen und Zuschlägen an.',
            'form_submit_text': 'Als Vorlage sichern',
        },  # type: ignore
    )
    def detail_als_vorlage(self, request, form, object_id):
        kalkulation = self._laden(object_id)
        seite = reverse('admin:faktura_positionskalkulation_change',
                        args=[object_id])
        try:
            vorlage = services.vorlage_anlegen(kalkulation)
        except services.FakturaError as fehler:
            self.message_user(request, str(fehler), messages.ERROR)
            return antwort_auf(request, seite)
        self.admin_site.get_model_admin(Kalkulationsvorlage).log_addition(
            request, vorlage, f'Aus der Kalkulation zu {kalkulation}, '
            f'{kalkulation.position.beleg}.')
        self.message_user(
            request, format_html(
                'Vorlage „{}“ angelegt. <a href="{}" class="underline">Zurück '
                'zur Kalkulation</a>', vorlage, seite),
            messages.SUCCESS)
        return antwort_auf(request, reverse(
            'admin:faktura_kalkulationsvorlage_change', args=[vorlage.pk]))

    # -- Wege zurück --------------------------------------------------------

    def _mit_filter(self, request, adresse: str) -> str:
        """Hängt den Listenfilter des Belegs an, damit das Sichern dort in
        die gefilterte Liste führt."""
        filter_ = self.get_preserved_filters(request)
        if not filter_:
            return adresse
        return add_preserved_filters(
            {'preserved_filters': filter_, 'opts': self.opts}, adresse)

    def _belegadresse(self, request, beleg) -> str:
        return self._mit_filter(request, adresse_im_admin(beleg))

    def response_post_save_add(self, request, obj):
        return redirect(self._belegadresse(request, obj.position.beleg))

    def response_post_save_change(self, request, obj):
        return redirect(self._belegadresse(request, obj.position.beleg))

    def delete_model(self, request, obj):
        request._beleg = obj.position.beleg
        super().delete_model(request, obj)

    def response_delete(self, request, obj_display, obj_id):
        super().response_delete(request, obj_display, obj_id)
        return redirect(self._belegadresse(request, request._beleg))


@admin.register(Kalkulationsvorlage)
class KalkulationsvorlageAdmin(KalkulationAdminBasis):
    """Vorlagen unter Stammdaten. Die Beträge gelten für die Menge 1, ohne
    Summen, weil „gesamt“ erst mit der Menge einer Position teilbar ist."""

    form = KalkulationsvorlageForm
    inlines = zeilen_inlines(Vorlagenzeile)
    change_form_outer_before_template = (
        'admin/faktura/kalkulation_endpunkt.html')
    list_display = ['name', 'einheit_text', 'anzahl_zeilen']
    search_fields = ['name', 'notiz']

    def get_fieldsets(self, request, obj=None):
        zuschlaege = self._kopffelder(request, obj,
                                      *services.ZUSCHLAGSFELDER)
        einheit = ('einheit' if zuschlaege == services.ZUSCHLAGSFELDER
                   else 'einheit_text')
        return [
            (None, {'fields': [('name', einheit)]}),
            (None, {'fields': [zuschlaege], 'classes': ['pw-kopfzeile']}),
            (None, {'fields': ['notiz']}),
        ]

    def get_queryset(self, request):
        return super().get_queryset(request).annotate(
            _zeilen=Count('zeilen'))

    @admin.display(description='Einheit', ordering='einheit')
    def einheit_text(self, vorlage):
        return vorlage.einheit_anzeige

    @admin.display(description='Zeilen', ordering='_zeilen')
    def anzahl_zeilen(self, vorlage):
        return vorlage._zeilen

    def get_changeform_initial_data(self, request):
        """Zuschläge wie an einer neuen Kalkulation."""
        aufschlag = services.aufschlag_vorgabe()
        return {'zuschlag_material': aufschlag,
                'zuschlag_fremdleistung': aufschlag,
                **super().get_changeform_initial_data(request)}

    def get_formset_kwargs(self, request, obj, inline, prefix):
        angaben = super().get_formset_kwargs(request, obj, inline, prefix)
        if obj is not None and obj.pk and obj.einheit_anzeige:
            angaben['je_einheit'] = f'je {obj.einheit_anzeige}'
        return angaben

    def render_change_form(self, request, context, add=False, change=False,
                           form_url='', obj=None):
        context['rechnen_url'] = self._rechnen_url(obj)
        return super().render_change_form(request, context, add, change,
                                          form_url, obj)


class KalkulationAmBelegMixin:
    """Link zur Kalkulation an den Positionen von Angebot und Auftrag.

    Der Link liegt unter der Adresse des Belegs; aktion_erst_speichern.js
    speichert deshalb vor dem Wechsel, und die Weiterleitung nimmt nur
    Positionen dieses Belegs an.
    """

    def get_urls(self):
        opts = self.model._meta  # type: ignore[attr-defined]
        return [
            path('<int:pk>/kalkulation-<int:position_pk>/',
                 self.admin_site.admin_view(self.ansicht_kalkulation),  # type: ignore[attr-defined]
                 name=f'{opts.app_label}_{opts.model_name}_kalkulation'),
            *super().get_urls(),  # type: ignore[misc]
        ]

    def ansicht_kalkulation(self, request, pk, position_pk):
        """Weiterleitung ohne Speichern, für die Leseansicht."""
        beleg = get_object_or_404(self.get_queryset(request), pk=pk)  # type: ignore[attr-defined]
        if not self.has_view_permission(request, beleg):  # type: ignore[attr-defined]
            raise PermissionDenied
        adresse = self._kalkulationsadresse(request, beleg, position_pk)
        if adresse is None:
            raise Http404
        return redirect(adresse)

    def _adresse_der_aktion(self, request, obj, pfad: str):
        treffer = re.fullmatch(r'kalkulation-(\d+)', pfad)
        if treffer:
            return self._kalkulationsadresse(request, obj, int(treffer[1]))
        return super()._adresse_der_aktion(request, obj, pfad)  # type: ignore[misc]

    def _kalkulationsadresse(self, request, beleg, position_pk: int):
        """Adresse der vorhandenen Kalkulation oder zum Anlegen; None ohne
        Recht und für Positionen anderer Belege."""
        position = beleg.positionen.filter(pk=position_pk).first()
        if position is None:
            return None
        kalkulation = Positionskalkulation.objects.filter(
            position=position).first()
        if kalkulation is not None:
            recht = 'faktura.view_positionskalkulation'
            adresse = reverse('admin:faktura_positionskalkulation_change',
                              args=[kalkulation.pk])
        else:
            recht = 'faktura.add_positionskalkulation'
            adresse = (reverse('admin:faktura_positionskalkulation_add')
                       + f'?position={position.pk}')
            if not beleg.ist_aenderbar:
                return None
        if not request.user.has_perm(recht):
            return None
        return add_preserved_filters(
            {'preserved_filters': self.get_preserved_filters(request),  # type: ignore[attr-defined]
             'opts': beleg._meta}, adresse)


class KalkulationAnPositionMixin:
    """Inline der Positionen von Angebot und Auftrag: Link „Kalkulation
    40,19 EUR“ in der zweiten Zeile, dazu eine Abweichung (R-205) und eine
    seither geänderte Menge."""

    def get_formset(self, request, obj=None, **kwargs):
        self._beleg = obj
        return super().get_formset(request, obj, **kwargs)  # type: ignore[misc]

    def get_queryset(self, request):
        return (super().get_queryset(request)  # type: ignore[misc]
                .select_related('kalkulation')
                .prefetch_related('kalkulation__zeilen'))

    @admin.display(description='Kalkulation')
    def kalkulationsverweis(self, position):
        """Leer ohne Recht, an Titel, Text und Zuschlag, an neuen Zeilen und
        ohne Kalkulation am festgeschriebenen Beleg."""
        if (position is None or position.pk is None
                or position.zeilenart != Zeilenart.LEISTUNG):
            return ''
        darf = self._request.user.has_perm  # type: ignore[attr-defined]
        kalkulation = getattr(position, 'kalkulation', None)
        if kalkulation is None:
            if not (self._beleg.ist_aenderbar
                    and darf('faktura.add_positionskalkulation')):
                return ''
            text = 'Kalkulation'
        elif darf('faktura.view_positionskalkulation'):
            text = ', '.join(self._linktext(position, kalkulation))
        else:
            return ''
        opts = self.parent_model._meta  # type: ignore[attr-defined]
        return format_html(
            '<a href="{}" class="text-primary-600 dark:text-primary-500">'
            '{}</a>',
            reverse(f'admin:{opts.app_label}_{opts.model_name}_kalkulation',
                    args=[position.beleg_id, position.pk]), text)

    @staticmethod
    def _linktext(position, kalkulation) -> list[str]:
        werte = services.kalkulationswerte(kalkulation)
        if werte.einheitspreis is None:
            return ['Kalkulation']
        teile = [f'Kalkulation '
                 f'{formate.geld_mit_waehrung(werte.einheitspreis)}']
        if differenz := werte.abweichung(position.einzelpreis):
            teile.append(f'Abweichung {formate.geld_mit_waehrung(differenz)}')
        if position.menge > 0 and position.menge != kalkulation.menge:
            menge = formate.menge(kalkulation.menge)
            teile.append(
                f'kalkuliert für {menge} {position.einheit_anzeige}'.strip())
        return teile
