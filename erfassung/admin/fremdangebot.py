"""Admin für Fremdangebote: Upload, Prüfung der gelesenen Werte, PDF
(``docs/fremdangebote.md``)."""

from decimal import Decimal, InvalidOperation

from django import forms
from django.contrib import admin, messages
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import FileResponse, HttpResponseRedirect
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import path, reverse
from django.utils.html import format_html
from unfold import admin as unfold_admin
from unfold.contrib.filters.admin import AutocompleteSelectFilter, RelatedDropdownFilter
from unfold.decorators import action as unfold_action
from unfold.enums import ActionVariant
from unfold.widgets import (
    UnfoldAdminDecimalFieldWidget,
    UnfoldAdminFileFieldWidget,
    UnfoldAdminSelectWidget,
)

from core import rechnen
from core.adminhilfen import (
    AUSWAHL_KLASSEN,
    Kopfleiste,
    mit_suche,
    suchauswahl_media,
    weitere,
)
from core.exceptions import FachlicherFehler
from core.optimistic_locking import VersionAdminMixin
from faktura.admin.menge import MengeOhneNullen
from faktura.formate import geld
from faktura.models import Einheit, Projekt
from faktura.models import einheit as einheit_tabelle

from .. import services
from ..models import Fremdangebot, Fremdangebotsposition
from .fremdangebot_uebernehmen import InAngebotMixin

#: Größer als bei E-Rechnungen, weil Angebote oft gescannt sind.
MAX_DATEIGROESSE = 20 * 1024 * 1024


class FremdangebotUploadForm(forms.Form):
    """Datei und Projekt; alles andere steht im Dokument."""

    datei = forms.FileField(
        label='PDF des Angebots', widget=UnfoldAdminFileFieldWidget)
    projekt = forms.ModelChoiceField(
        label='Projekt', queryset=Projekt.objects.none(), required=False,
        empty_label='Später wählen')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['projekt'].queryset = Projekt.objects.filter(
            abgeschlossen=False).order_by('nummer')
        self.fields['datei'].widget.attrs['accept'] = '.pdf,application/pdf'
        self.fields['projekt'].widget.attrs['class'] = AUSWAHL_KLASSEN
        mit_suche(self.fields['projekt'])

    @property
    def media(self):
        return super().media + suchauswahl_media()

    def clean_datei(self):
        datei = self.cleaned_data['datei']
        if datei.size > MAX_DATEIGROESSE:
            raise forms.ValidationError(
                f'Höchstens {MAX_DATEIGROESSE // 1024 // 1024} MB.')
        return datei


class FremdangebotForm(forms.ModelForm):
    """``geprueft`` verlangt Projekt und Lieferant."""

    def clean(self):
        daten = super().clean()
        if daten.get('geprueft'):
            if not daten.get('projekt'):
                self.add_error('projekt', 'Projekt wählen.')
            if not (daten.get('lieferant')
                    or self.instance.lieferant_gelesen):
                self.add_error('lieferant', 'Lieferant wählen.')
        return daten


class PreisWidget(UnfoldAdminDecimalFieldWidget):
    """Preis mit zwei bis vier Nachkommastellen, ohne nachlaufende Nullen."""

    def format_value(self, value):
        try:
            wert = Decimal(value)
        except (InvalidOperation, TypeError):
            return super().format_value(value)
        gekuerzt = wert.normalize()
        return format(gekuerzt if -gekuerzt.as_tuple().exponent > 2
                      else rechnen.auf_cent(wert), 'f')


class FremdangebotspositionInline(MengeOhneNullen,
                                  unfold_admin.TabularInline):
    model = Fremdangebotsposition
    extra = 0
    show_title = False
    fields = ['position', 'bezeichnung', 'langtext', 'menge', 'einheit',
              'einzelpreis', 'betrag_netto', 'optional']
    #: Rückgrat, Langtextzeile und Spaltenbreiten der Belegpositionen.
    positionszeile = True
    zweite_zeile_felder = ['langtext']
    zweite_zeile_links = ['langtext']

    class Media:
        css = {'all': ['faktura/css/faktura_admin.css',
                       'erfassung/css/fremdangebote.css']}

    def formfield_for_dbfield(self, db_field, request, **kwargs):
        if db_field.name == 'einheit':
            return forms.ChoiceField(
                label='Einheit', initial=einheit_tabelle.VORGABE,
                choices=self._einheiten(request),
                widget=UnfoldAdminSelectWidget)
        if db_field.name == 'einzelpreis':
            kwargs['widget'] = PreisWidget()
        feld = super().formfield_for_dbfield(db_field, request, **kwargs)
        if db_field.name == 'langtext':
            feld.widget.attrs.update(rows=2, placeholder='Langtext')
        return feld

    def _einheiten(self, request):
        """Einheiten zur Auswahl und die an Positionen verwendeten, je
        Request einmal geladen."""
        if not hasattr(request, '_fremdangebot_einheiten'):
            verwendet = Fremdangebotsposition.objects.values('einheit')
            request._fremdangebot_einheiten = einheit_tabelle.als_choices(
                Einheit.objects.filter(zur_auswahl=True)
                | Einheit.objects.filter(pk__in=verwendet))
        return request._fremdangebot_einheiten


class StandFilter(admin.SimpleListFilter):
    title = 'Stand'
    parameter_name = 'stand'

    def lookups(self, request, model_admin):
        return [('offen', 'Zu prüfen'), ('geprueft', 'Geprüft')]

    def queryset(self, request, queryset):
        if self.value():
            return queryset.filter(geprueft=self.value() == 'geprueft')
        return queryset


@admin.register(Fremdangebot)
class FremdangebotAdmin(InAngebotMixin, Kopfleiste, VersionAdminMixin,
                        unfold_admin.ModelAdmin):
    form = FremdangebotForm
    inlines = [FremdangebotspositionInline]
    actions_list = ['liste_hochladen']
    actions_detail = ['detail_in_angebot', 'detail_pdf',
                      weitere('detail_einlesen')]

    list_display = ['bezeichnung', 'projekt', 'datum', 'gueltig_bis',
                    'betrag', 'stand_anzeige', 'dokument']
    list_filter = [
        StandFilter,
        ('projekt', AutocompleteSelectFilter),
        ('lieferant', RelatedDropdownFilter),
    ]
    list_filter_submit = True
    list_select_related = ['projekt', 'lieferant']
    search_fields = ['nummer', 'lieferant__name', 'lieferant_gelesen',
                     'projekt__nummer', 'projekt__bezeichnung',
                     'positionen__bezeichnung']
    autocomplete_fields = ['projekt', 'lieferant']
    fieldsets = [
        (None, {'fields': [
            'projekt', 'lieferant', ('nummer', 'betrag_netto'),
            ('datum', 'gueltig_bis'), 'geprueft']}),
        ('Weiteres', {'fields': ['notiz', 'herkunft'],
                      'classes': ['collapse']}),
    ]
    readonly_fields = ['herkunft']

    # ── Liste ─────────────────────────────────────────────────────────────

    @admin.display(description='Angebot', ordering='lieferant__name')
    def bezeichnung(self, angebot):
        return str(angebot)

    @admin.display(description='Summe netto', ordering='betrag_netto')
    def betrag(self, angebot):
        return ('' if angebot.betrag_netto is None
                else f'{geld(angebot.betrag_netto)} €')

    @admin.display(description='Stand', ordering='geprueft')
    def stand_anzeige(self, angebot):
        farbe = ('text-green-600 dark:text-green-500' if angebot.geprueft
                 else 'text-red-600 dark:text-red-500' if angebot.lesefehler
                 else 'text-orange-700 dark:text-orange-400')
        return format_html('<span class="whitespace-nowrap {}">{}</span>',
                           farbe, angebot.stand)

    @admin.display(description='Dokument')
    def dokument(self, angebot):
        adresse = dokument_adresse(angebot)
        if not adresse:
            return ''
        return format_html(
            '<a href="{}" target="_blank" title="Dokument ansehen" '
            'class="text-primary-600 dark:text-primary-500">'
            '<span class="material-symbols-outlined text-base!">description'
            '</span></a>', adresse)

    @admin.display(description='Dokument')
    def herkunft(self, angebot):
        """Dateiname, Archiv und Einleser."""
        if angebot.pk is None:
            return '-'
        teile = [angebot.dateiname or 'ohne Datei']
        if angebot.archiv_id:
            teile.append(f'im Archiv Nr. {angebot.archiv_id}')
        elif angebot.archiv_aufgabe:
            teile.append('ans Archiv übergeben')
        if angebot.eingelesen_am:
            teile.append(f'gelesen von {angebot.einleser or "unbekannt"}')
        return ', '.join(teile)

    # ── Upload ────────────────────────────────────────────────────────────

    @unfold_action(
        description='Angebot einlesen', icon='upload_file',
        url_path='einlesen', permissions=['add'],
        variant=ActionVariant.PRIMARY,
    )
    def liste_hochladen(self, request):
        formular = FremdangebotUploadForm(
            request.POST or None, request.FILES or None,
            initial={'projekt': request.GET.get('projekt')})
        if request.method == 'POST' and formular.is_valid():
            datei = formular.cleaned_data['datei']
            try:
                angebot, neu = services.angebot_hochladen(
                    daten=datei.read(), dateiname=datei.name,
                    projekt=formular.cleaned_data['projekt'])
            except FachlicherFehler as fehler:
                self.message_user(request, str(fehler), messages.ERROR)
            else:
                if not neu:
                    self.message_user(
                        request, 'Dieses PDF ist schon eingelesen.',
                        messages.WARNING)
                return HttpResponseRedirect(self._adresse(angebot.pk))
        return render(request, 'admin/erfassung/fremdangebot_hochladen.html', {
            **self.admin_site.each_context(request),
            'title': 'Angebot einlesen',
            'opts': self.opts,
            'formular': formular,
        })

    # ── Detail ────────────────────────────────────────────────────────────

    def _adresse(self, pk) -> str:
        return reverse('admin:erfassung_fremdangebot_change', args=[pk])

    @unfold_action(description='Dokument ansehen', icon='description',
                   url_path='dokument', permissions=['dokument'],
                   attrs={'target': '_blank'})
    def detail_pdf(self, request, object_id):
        angebot = get_object_or_404(Fremdangebot, pk=object_id)
        return redirect(dokument_adresse(angebot) or self._adresse(object_id))

    def has_dokument_permission(self, request, object_id=None):
        angebot = Fremdangebot.objects.filter(pk=object_id).first()
        return (self.has_view_permission(request)
                and angebot is not None and bool(dokument_adresse(angebot)))

    @unfold_action(description='Erneut einlesen', icon='refresh',
                   url_path='erneut-einlesen', permissions=['einlesen'])
    def detail_einlesen(self, request, object_id):
        angebot = get_object_or_404(Fremdangebot, pk=object_id)
        services.angebot_melden(angebot)
        self.message_user(
            request, 'Einlesen gestartet. Seite nach einer Minute neu laden.',
            messages.INFO)
        return redirect(self._adresse(object_id))

    def has_einlesen_permission(self, request, object_id=None):
        return (self.has_change_permission(request)
                and Fremdangebot.objects.filter(pk=object_id, geprueft=False)
                .exclude(pdf='').exists()
                and services.einleser_eingerichtet())

    def get_urls(self):
        return [
            path('<int:pk>/pdf/', self.admin_site.admin_view(self.ansicht_pdf),
                 name='erfassung_fremdangebot_pdf'),
            *super().get_urls(),
        ]

    def ansicht_pdf(self, request, pk):
        """Liefert das PDF; ``core.medien`` gibt den Ordner nicht frei."""
        if not self.has_view_permission(request):
            raise PermissionDenied
        angebot = get_object_or_404(Fremdangebot, pk=pk)
        try:
            datei = angebot.pdf.open('rb')
        except (ValueError, FileNotFoundError):
            self.message_user(request, 'Die Datei fehlt.', messages.ERROR)
            return redirect(self._adresse(pk))
        return FileResponse(datei, content_type='application/pdf',
                            filename=angebot.dateiname or 'angebot.pdf')

    def change_view(self, request, object_id, form_url='', extra_context=None):
        if request.method == 'GET':
            angebot = (Fremdangebot.objects.prefetch_related('positionen')
                       .filter(pk=object_id).first())
            if angebot is not None and not angebot.geprueft:
                for stufe, text in befunde(angebot):
                    self.message_user(request, text, stufe)
        return super().change_view(request, object_id, form_url, extra_context)

    def save_related(self, request, form, formsets, change):
        """Schließt die Prüfung ab, wenn ``geprueft`` neu gesetzt ist."""
        super().save_related(request, form, formsets, change)
        if form.instance.geprueft and 'geprueft' in form.changed_data:
            with transaction.atomic():
                services.pruefung_abschliessen(form.instance.pk)


def dokument_adresse(angebot: Fremdangebot) -> str:
    """URL des PDFs: die eigene Datei, sonst das Dokument im Archiv."""
    if angebot.pdf:
        return reverse('admin:erfassung_fremdangebot_pdf', args=[angebot.pk])
    return angebot.archiv_adresse


def befunde(angebot: Fremdangebot) -> list[tuple[int, str]]:
    """Meldungen an einem ungeprüften Angebot: ``(Stufe, Text)``."""
    if angebot.lesefehler:
        return [(messages.ERROR,
                 f'Nicht gelesen: {angebot.lesefehler} Angaben von Hand '
                 f'eintragen oder erneut einlesen.')]
    if not angebot.eingelesen_am:
        return [(messages.INFO,
                 'Wird eingelesen. Seite nach einer Minute neu laden.'
                 if angebot.pdf and services.einleser_eingerichtet() else
                 'Kein Einleser eingerichtet. Angaben von Hand eintragen.')]
    gefunden = [(messages.INFO,
                 'Angaben mit dem Dokument vergleichen, dann „Geprüft“ '
                 'setzen.')]
    if angebot.lieferant_gelesen and not angebot.lieferant_id:
        gefunden.append((messages.WARNING, (
            f'„{angebot.lieferant_gelesen}“ ist kein Lieferant in den '
            f'Kontakten. Lieferant wählen, sonst wird er mit „Geprüft“ '
            f'angelegt.')))
    if angebot.abweichung:
        gefunden.append((messages.WARNING, (
            f'Die Positionen ergeben {geld(angebot.positionssumme)} €, das '
            f'Angebot {geld(angebot.betrag_netto)} €. Positionen und Nachlass '
            f'prüfen.')))
    if abweichend := services.rechenabweichungen(angebot):
        namen = ', '.join(p.position or f'„{p.bezeichnung}“'
                          for p in abweichend)
        gefunden.append((messages.WARNING, (
            f'Menge mal Preis ergibt nicht den Betrag: Position {namen}.')))
    return gefunden
