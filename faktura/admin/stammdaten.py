"""Admin der Stammdaten: Firma, Kunden mit Anschriften, Kontaktwegen und
Ansprechpartnern, Projekte, Textbausteine, Leistungskatalog."""


from decimal import Decimal

from django.contrib import admin, messages
from django.contrib.admin.helpers import ACTION_CHECKBOX_NAME
from django.contrib.admin.models import CHANGE, LogEntry
from django.contrib.admin.options import IS_POPUP_VAR
from django.contrib.admin.views.main import SEARCH_VAR
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import PROTECT, Case, Count, Q, Value, When
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import path, reverse
from django.utils import timezone
from django.utils.html import format_html, format_html_join
from django.utils.safestring import mark_safe
from import_export.admin import ImportExportModelAdmin
from unfold import admin as unfold_admin
from unfold.contrib.filters.admin import AutocompleteSelectFilter
from unfold.contrib.import_export.forms import (
    ImportForm,
    SelectableFieldsExportForm,
)
from unfold.decorators import action as unfold_action
from unfold.decorators import display

from core import erweiterungen
from core.adminhilfen import WEITERE, Kopfleiste, weitere
from core.felder import ProzentFeld
from core.optimistic_locking import VersionAdminMixin

from .. import formate
from ..forms import (
    AdresseFormSet,
    AufschlagSetzenForm,
    KatalogImportBestaetigung,
    KatalogImportForm,
    KatalogpositionForm,
    KontaktForm,
    KontaktwegFormSet,
    MengeWidget,
    ProzentWidget,
    StandardZeileForm,
)
from ..katalogimport import (
    FEHLERZEILEN,
    VORLAGEN,
    VORSCHAUZEILEN,
    ArtikelResource,
    KatalogOhneEinkaufspreiseResource,
    KatalogpositionResource,
    vorlage,
    vorschau_zeilen,
)
from ..models import (
    Abzugsgrundlage,
    Adresse,
    Ansprechpartner,
    Einheit,
    Firma,
    Katalogposition,
    Kontakt,
    Kontaktweg,
    Leistungsart,
    Lieferantenrabatt,
    Projekt,
    Steuersatz,
    Textbaustein,
    kundennummer_vorschlag,
    projektnummer_vorschlag,
)
from ..models import einheit as einheit_tabelle
from ..models.katalog import RECHT_EINKAUFSPREISE
from ..ressourcen import (
    KontaktResource,
    ProjektResource,
)
from .gemeinsam import (
    AktionNachDemSichern,
    ArchiviertFilter,
    KontaktAktivFilter,
    ProjektAbgeschlossenFilter,
    RolleFilter,
    hilfelink,
)


class OhneEinkaufspreise:
    """Entfernt ohne ``RECHT_EINKAUFSPREISE`` die Felder in
    ``EINKAUFSFELDER`` aus Formular und URL-Filtern. Ein Filter wie
    ``?einkaufspreis__gt=10`` verriete die Preise auch ohne Spalte."""

    EINKAUFSFELDER: tuple[str, ...] = ()

    @staticmethod
    def darf_einkaufspreise(request) -> bool:
        return request.user.has_perm(RECHT_EINKAUFSPREISE)

    def get_fieldsets(self, request, obj=None):
        fieldsets = super().get_fieldsets(request, obj)
        if self.darf_einkaufspreise(request):
            return fieldsets
        gekuerzt = []
        for titel, angaben in fieldsets:
            zeilen = []
            for zeile in angaben['fields']:
                # Eine Zeile ist ein Feldname oder ein Tupel.
                felder = (zeile,) if isinstance(zeile, str) else zeile
                if bleibt := tuple(f for f in felder
                                   if f not in self.EINKAUFSFELDER):
                    zeilen.append(bleibt)
            if zeilen:
                gekuerzt.append((titel, {**angaben, 'fields': zeilen}))
        return gekuerzt

    def lookup_allowed(self, lookup, value, request):
        if (lookup.split('__')[0] in self.EINKAUFSFELDER
                and not self.darf_einkaufspreise(request)):
            return False
        return super().lookup_allowed(lookup, value, request)


@admin.register(Firma)
class FirmaAdmin(Kopfleiste, OhneEinkaufspreise, unfold_admin.ModelAdmin):
    """Eigene Firma, genau ein Datensatz; "Hinzufügen" entfällt danach."""

    EINKAUFSFELDER = ('aufschlag_vorgabe',)
    formfield_overrides = {ProzentFeld: {'widget': ProzentWidget}}

    list_display = ['name', 'ort', 'steuerangabe', 'kleinunternehmer']
    fieldsets = [
        (None, {'fields': ['name', 'zusatz', 'logo']}),
        ('Anschrift', {'fields': ['strasse', ('plz', 'ort'), 'land',
                                  'absenderzeile']}),
        ('Kontakt', {'fields': ['telefon', 'email', 'web']}),
        ('Steuerlich', {
            'fields': ['steuernummer', 'ust_id', 'kleinunternehmer'],
            'description': 'Eine Rechnung braucht Steuernummer <b>oder</b> '
                           'USt-IdNr. (§ 14 Abs. 4 Nr. 2 UStG). Fehlt '
                           'beides, ist sie beim Kunden nicht '
                           'vorsteuerabzugsfähig.',
        }),
        ('Bankverbindung', {'fields': ['bank', 'iban', 'bic']}),
        ('Pflichtangaben im Geschäftsbrief', {
            'fields': ['geschaeftsfuehrung', 'registergericht', 'handelsregister'],
            'classes': ['collapse'],
            'description': 'Bei Kapitalgesellschaften vorgeschrieben '
                           '(§ 35a GmbHG).',
        }),
        ('Mahngebühren', {
            'fields': [('mahngebuehr_erinnerung', 'mahngebuehr_mahnung',
                        'mahngebuehr_letzte')],
            'description': 'Je Mahnstufe, in EUR, ohne Umsatzsteuer.',
        }),
        ('Leistungskatalog', {'fields': ['aufschlag_vorgabe']}),
        ('Arbeitszeit', {'fields': ['pause_vorgabe_minuten']}),
        ('Übergabe an DATEV LODAS', {
            'fields': [('datev_beraternummer', 'datev_mandantennummer'),
                       'lohnart_arbeitszeit'],
            'description': 'Für die Importdatei der Arbeitszeit. Die Angaben '
                           'gibt die Kanzlei vor.',
        }),
        ('Texte', {'fields': ['standard_fusstext'], 'classes': ['collapse']}),
    ]

    @admin.display(description='Steuerliche Kennung')
    def steuerangabe(self, firma):
        return firma.steuerangabe or '- fehlt -'

    def has_add_permission(self, request):
        if Firma.objects.exists():
            return False
        return super().has_add_permission(request)


class AdresseInline(unfold_admin.TabularInline):
    """Anschriften eines Kunden. Mit Land, das als BT-55 in die E-Rechnung
    geht."""

    model = Adresse
    formset = AdresseFormSet
    form = StandardZeileForm
    extra = 0
    fields = ['verwendung', 'bezeichnung', 'zusatz', 'strasse', 'plz', 'ort',
              'land', 'ist_standard']
    verbose_name = 'Anschrift'
    verbose_name_plural = 'Anschriften'


class KundenkontaktInline(unfold_admin.TabularInline):
    """Kontaktwege des Betriebs (Telefon, E-Mail usw.), beschriftet als
    "Kontaktdaten". Die der Personen stehen an den Ansprechpartnern."""

    model = Kontaktweg
    formset = KontaktwegFormSet
    form = StandardZeileForm
    extra = 0
    fields = ['art', 'wert', 'bezeichnung', 'ist_standard']
    fk_name = 'kontakt'
    verbose_name = 'Kontaktdatensatz'
    verbose_name_plural = 'Kontaktdaten des Betriebs'


class PersonenkontaktInline(unfold_admin.TabularInline):
    """Kontaktwege einer Person: Durchwahl, Mobil, persönliche E-Mail."""

    model = Kontaktweg
    formset = KontaktwegFormSet
    form = StandardZeileForm
    extra = 0
    fields = ['art', 'wert', 'bezeichnung', 'ist_standard']
    fk_name = 'ansprechpartner'
    verbose_name = 'Kontaktdatensatz'
    verbose_name_plural = 'Kontaktdaten dieser Person'


class LieferantenrabattInline(unfold_admin.TabularInline):
    """Rabatte auf Listenpreise je Rabattgruppe, nur an Lieferanten und nur
    für Benutzer mit Rechten an ``Lieferantenrabatt``."""

    model = Lieferantenrabatt
    extra = 0
    fields = ['rabattgruppe', 'rabatt']
    formfield_overrides = {ProzentFeld: {'widget': ProzentWidget}}
    verbose_name_plural = 'Preisliste'
    #: Ohne ``__str__`` als eigene Zeile, das leere Feld erklärt sich selbst.
    show_title = False

    def formfield_for_dbfield(self, db_field, request, **kwargs):
        feld = super().formfield_for_dbfield(db_field, request, **kwargs)
        if db_field.name == 'rabattgruppe':
            feld.widget.attrs['placeholder'] = 'leer = alle Gruppen'
        return feld


class RabattUnterFormatInline(LieferantenrabattInline):
    """Ohne eigene Überschrift direkt unter „Format der Preisliste“."""

    classes = ['pw-angeschlossen']


class AnsprechpartnerInline(unfold_admin.TabularInline):
    """Ansprechpartner des Kunden als Übersicht.

    Angelegt und bearbeitet auf der Seite der Person, weil dort ihre
    Kontaktwege stehen und Django keine verschachtelten Inlines kennt. Name
    und "Ansprechpartner hinzufügen" verlinken dorthin, "Zum Kontakt" zurück.
    """

    model = Ansprechpartner
    extra = 0
    fields = ['person', 'funktion', 'kontaktdaten', 'ist_standard', 'aktiv']
    readonly_fields = fields
    template_after = 'admin/faktura/ansprechpartner_hinzufuegen.html'
    verbose_name = 'Ansprechpartner'
    verbose_name_plural = 'Ansprechpartner'

    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    @admin.display(description='Name')
    def person(self, person):
        return format_html(
            '<a href="{}" class="text-primary-600 dark:text-primary-500 '
            'font-medium">{}</a>',
            reverse('admin:faktura_ansprechpartner_change', args=[person.pk]),
            person.name)

    @admin.display(description='Telefon, E-Mail, Mobil')
    def kontaktdaten(self, person):
        return format_html_join(
            '', '<div>{}: {}{}</div>',
            ((weg.get_art_display(), weg.wert,
              f' ({weg.bezeichnung})' if weg.bezeichnung else '')
             for weg in person.kontaktwege.all())) or '-'


@admin.register(Kontakt)
class KontaktAdmin(Kopfleiste, VersionAdminMixin, ImportExportModelAdmin,
                   unfold_admin.ModelAdmin):
    resource_classes = [KontaktResource]
    import_form_class = ImportForm
    export_form_class = SelectableFieldsExportForm
    form = KontaktForm
    formfield_overrides = {ProzentFeld: {'widget': ProzentWidget}}

    inlines = [AdresseInline, KundenkontaktInline, AnsprechpartnerInline]

    actions_detail = ['detail_akte', weitere()]

    #: Die Liste verlinkt auf die Akte, weil Kunden häufiger nachgeschlagen
    #: als geändert werden. ``list_display_links = None``, weil Nummer und
    #: Name eigene Links setzen.
    list_display = ['nummer_akte', 'name_akte', 'rollen', 'ort',
                    'zahlungsziel_tage', 'anzahl_belege', 'aktiv']
    list_display_links = None
    list_filter = [RolleFilter, KontaktAktivFilter]
    # Ort und E-Mail stehen in Anschriften und Kontaktwegen.
    search_fields = ['nummer', 'name', 'adressen__ort', 'adressen__plz',
                     'kontaktwege__wert', 'ansprechpartner__nachname']
    ordering = ['nummer']
    fieldsets = [
        (None, {'fields': ['nummer', 'name', 'aktiv']}),
        ('Rollen', {
            'fields': [('ist_kunde', 'ist_lieferant', 'ist_partner',
                        'ist_interessent')],
            'description': 'Mehrere zugleich sind möglich. Belege und '
                           'Projekte bieten nur Kunden an, Eingangsrechnungen '
                           'nur Lieferanten.',
        }),
        ('Kaufmännisch', {
            'fields': ['ust_id', 'eigene_kundennummer', 'zahlungsziel_tage',
                       ('skonto_prozent', 'skonto_tage'),
                       'steuerfall'],
            'description': 'Wird nicht automatisch angewendet. Zum Nachsehen '
                           'beim Zuordnen einer Zahlung.',
        }),
        ('E-Rechnung und Versand', {
            'fields': ['zustellweg', 'kaeuferreferenz'],
            'description': 'Käuferreferenz oder bei Behörden die Leitweg-ID.',
        }),
        ('Besonderheiten', {
            'fields': ['rechnungsempfaenger', 'notiz'],
            'classes': ['collapse'],
            'description': 'Der Rechnungsempfänger gilt nur, wenn ein '
                           '<b>anderer Kunde</b> die Rechnung bekommt '
                           '(Hausverwaltung, Konzernmutter, Versicherung). '
                           'Ansprechpartner stehen unten.',
        }),
    ]
    autocomplete_fields = ['rechnungsempfaenger']

    def get_inlines(self, request, obj):
        """An Lieferanten die Rabatte zuerst, damit sie mit dem Format, der
        letzten Gruppe der Felder, die Rubrik „Preisliste“ bilden."""
        inlines = super().get_inlines(request, obj)
        if obj is None or not obj.ist_lieferant:
            return inlines
        rabatte = (RabattUnterFormatInline if self._mit_format(obj)
                   else LieferantenrabattInline)
        return [rabatte, *inlines]

    @staticmethod
    def _mit_format(kontakt) -> bool:
        """Ob die Maske das Format der Preisliste zeigt: an Lieferanten,
        sofern eines installiert oder gewählt ist."""
        return kontakt is not None and kontakt.ist_lieferant and bool(
            kontakt.preislistenformat or erweiterungen.preislistenformate())

    def get_fieldsets(self, request, obj=None):
        fieldsets = super().get_fieldsets(request, obj)
        if not self._mit_format(obj):
            return fieldsets
        return [*fieldsets, ('Preisliste', {'fields': ['preislistenformat']})]

    @unfold_action(
        description='Akte',
        icon='badge',
        url_path='akte',
        permissions=['view'],
    )  # type: ignore
    def detail_akte(self, request, object_id):
        """Link vom Formular auf die Akte über den URL-Namen, ohne Import aus
        ``auswertung``."""
        return redirect('kundenakte', pk=object_id)

    # Eigene Methodennamen, weil Django bei gleichem Namen das Modellfeld
    # verwendet und der Link ohne Meldung fehlte.
    @admin.display(description='Kundennummer', ordering='nummer')
    def nummer_akte(self, kunde):
        """Nummer als Link auf die Akte über die Registry; ohne registrierte
        Akte nur Text."""
        url = erweiterungen.akte_url('kunde', kunde.pk)
        if url is None:
            return kunde.nummer
        return format_html(
            '<a href="{}" class="text-primary-600 dark:text-primary-500">'
            '{}</a>', url, kunde.nummer)

    @admin.display(description='Name', ordering='name')
    def name_akte(self, kunde):
        """Name mit demselben Link wie die Nummer."""
        url = erweiterungen.akte_url('kunde', kunde.pk)
        if url is None:
            return kunde.name
        return format_html(
            '<a href="{}" class="text-primary-600 dark:text-primary-500">'
            '{}</a>', url, kunde.name)

    @admin.display(description='Rolle')
    def rollen(self, kontakt):
        return ', '.join(kontakt.rollen)

    @admin.display(description='Ort')
    def ort(self, kunde):
        """Ort der Standardanschrift. Nicht sortierbar, weil der Join Kunden
        mit mehreren Anschriften mehrfach ergäbe."""
        return kunde.ort or '-'

    def get_changeform_initial_data(self, request):
        """Nächste freie Kundennummer als Vorbelegung, gelesen und nicht
        verbraucht (``kundennummer_vorschlag``)."""
        vorgabe = super().get_changeform_initial_data(request)
        vorgabe.setdefault('nummer', kundennummer_vorschlag())
        return vorgabe

    def get_queryset(self, request):
        # Belegzahl per annotate; Anschriften vorgeladen für die Spalte "Ort".
        return (super().get_queryset(request)
                # Beide Zuordnungen: Ein Beleg gehört zum Kunden oder zu einem
                # seiner Projekte.
                .annotate(belegzahl=Count('belege', distinct=True)
                          + Count('projekte__belege', distinct=True))
                .prefetch_related('adressen'))

    @admin.display(description='Belege', ordering='belegzahl')
    def anzahl_belege(self, kunde):
        return kunde.belegzahl


@admin.register(Ansprechpartner)
class AnsprechpartnerAdmin(Kopfleiste, VersionAdminMixin,
                           AktionNachDemSichern,
                           unfold_admin.ModelAdmin):
    """Seite je Ansprechpartner mit Kontaktwegen, auch Ausgangspunkt einer
    DSGVO-Auskunft. Meist vom Kunden aus geöffnet; "Zum Kontakt" und
    "Sichern" führen dorthin zurück."""

    list_display = ['name', 'kontakt', 'funktion', 'ist_standard', 'aktiv']
    list_filter = ['aktiv', ('kontakt', AutocompleteSelectFilter)]
    # Autocomplete-Filter senden nicht selbst ab.
    list_filter_submit = True
    search_fields = ['nachname', 'vorname', 'funktion', 'kontakt__name',
                     'kontakt__nummer']
    autocomplete_fields = ['kontakt']
    inlines = [PersonenkontaktInline]
    fieldsets = [
        (None, {'fields': ['kontakt', ('anrede', 'titel'),
                           ('vorname', 'nachname')]}),
        ('Zuordnung', {'fields': ['funktion', 'adresse',
                                  ('ist_standard', 'aktiv')]}),
        ('Weiteres', {'fields': ['notiz', 'erfasst_am']}),
    ]
    readonly_fields = ['erfasst_am']
    actions_detail = ['detail_zum_kontakt', weitere()]

    def get_queryset(self, request):
        return super().get_queryset(request).select_related('kontakt')

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        """Nur Anschriften des Kunden der Person; beim Anlegen des Kunden aus
        ``?kontakt=``."""
        if db_field.name == 'adresse':
            person = request.resolver_match.kwargs.get('object_id')
            kunde = (Ansprechpartner.objects.filter(pk=person)
                     .values_list('kontakt_id', flat=True).first()
                     if person else request.GET.get('kontakt'))
            kwargs['queryset'] = (Adresse.objects.filter(kontakt_id=kunde)
                                  if kunde else Adresse.objects.none())
        return super().formfield_for_foreignkey(db_field, request, **kwargs)

    @unfold_action(
        description='Zum Kontakt',
        icon='arrow_back',
        url_path='zum-kontakt',
        permissions=['view'],
    )  # type: ignore
    def detail_zum_kontakt(self, request, object_id):
        person = get_object_or_404(Ansprechpartner, pk=object_id)
        return redirect('admin:faktura_kontakt_change', person.kontakt_id)

    def _nur_gesichert(self, request) -> bool:
        """Nur "Sichern", ohne "Weiter bearbeiten" und "Sichern und neu
        hinzufügen"."""
        return not any(knopf in request.POST for knopf in
                       ('_continue', '_addanother', '_saveasnew', '_danach'))

    def response_add(self, request, obj, post_url_continue=None):
        antwort = super().response_add(request, obj, post_url_continue)
        if self._nur_gesichert(request) and not self.is_popup(request):
            return redirect('admin:faktura_kontakt_change', obj.kontakt_id)
        return antwort

    def response_change(self, request, obj):
        antwort = super().response_change(request, obj)
        if self._nur_gesichert(request) and not self.is_popup(request):
            return redirect('admin:faktura_kontakt_change', obj.kontakt_id)
        return antwort

    def is_popup(self, request) -> bool:
        """Im Popup schließt Django das Fenster; kein Redirect."""
        return IS_POPUP_VAR in request.POST or IS_POPUP_VAR in request.GET


#: Beschreibungen der Kästen in der Projektmaske, HTML.
UMLAGE_TEXT = (
    'Nur ausfüllen, wenn der Vertrag eine Umlage vorsieht. Wirkung auf die '
    'Rechnungen dieses Projekts:<br>'
    '<strong>Abschlagsrechnung:</strong> Netto: Zeile „Bezeichnung −x %“ auf '
    'die Leistungen, Umsatzsteuer auf den geminderten Betrag. Brutto: x % des '
    'Bruttobetrags, abgezogen nach der Umsatzsteuer.<br>'
    '<strong>Schlussrechnung:</strong> x % auf die volle Leistung, die Umlage '
    'aus den Abschlägen wird angerechnet.'
)
EINBEHALT_TEXT = (
    'Nur ausfüllen, wenn der Vertrag einen Sicherheitseinbehalt vorsieht. '
    'Wirkung auf die Rechnungen dieses Projekts:<br>'
    '<strong>Abschlagsrechnung:</strong> x % der Basis, abgezogen nach der '
    'Umsatzsteuer, kumuliert über alle Abschläge bis zur Obergrenze. Der '
    'Zahlbetrag sinkt um den Einbehalt.<br>'
    '<strong>Schlussrechnung:</strong> Die einbehaltenen Beträge sind Teil der '
    'Restforderung.'
)


@admin.register(Projekt)
class ProjektAdmin(Kopfleiste, VersionAdminMixin, AktionNachDemSichern,
                   ImportExportModelAdmin,
                   unfold_admin.ModelAdmin):
    """Projekte mit Belegzahl, Link auf die Akte und Filter auf den
    Abschluss."""

    resource_classes = [ProjektResource]
    import_form_class = ImportForm
    export_form_class = SelectableFieldsExportForm

    actions_detail = ['detail_akte',
                      weitere('detail_abschliessen', 'detail_oeffnen')]
    actions = ['action_abschliessen', 'action_oeffnen']
    formfield_overrides = {ProzentFeld: {'widget': ProzentWidget}}
    list_display = ['akte', 'nummer', 'bezeichnung', 'kunde', 'anzahl_belege',
                    'archiv']
    list_display_links = ['nummer', 'bezeichnung']
    # Kunde als Autocomplete, weil eine Liste alle Kunden enthielte.
    list_filter = [ProjektAbgeschlossenFilter, ('kunde', AutocompleteSelectFilter)]
    # Autocomplete-Filter senden nicht selbst ab.
    list_filter_submit = True
    search_fields = ['nummer', 'bezeichnung', 'beschreibung', 'kunde__name']
    autocomplete_fields = ['kunde']
    ordering = ['-nummer']
    fieldsets = [
        (None, {'fields': ['nummer', 'bezeichnung', 'kunde']}),
        # Zwei Kästen mit gleicher Spaltenfolge: Text, Satz, Grundlage.
        # Spaltenbreiten in unfold-overrides.css (.pw-abzug).
        ('Umlage', {
            'fields': [('umlage_bezeichnung', 'umlage_prozent',
                        'umlage_grundlage')],
            'classes': ['pw-abzug'],
        }),
        ('Sicherheitseinbehalt', {
            'fields': [('einbehalt_grenze', 'einbehalt_prozent',
                        'einbehalt_grundlage')],
            'classes': ['pw-abzug'],
        }),
        ('Weiteres', {
            'fields': ['beschreibung', 'abgeschlossen', 'notiz'],
            'description': 'Beschreibung und Notiz für interne Zwecke.',
        }),
    ]

    def get_fieldsets(self, request, obj=None):
        """Beschreibung der Kästen Umlage und Sicherheitseinbehalt mit ihrer
        Wirkung auf Abschlags- und Schlussrechnung (R-189, R-190), hier statt
        im Klassenattribut, weil der Link auf die Hilfe erst zur Laufzeit
        aufgelöst wird."""
        beschreibung = {'Umlage': UMLAGE_TEXT,
                        'Sicherheitseinbehalt': EINBEHALT_TEXT}
        link = hilfelink('einbehalt')
        return [
            (titel, {**optionen, 'description': beschreibung[titel] + link})
            if titel in beschreibung else (titel, optionen)
            for titel, optionen in super().get_fieldsets(request, obj)
        ]

    def formfield_for_choice_field(self, db_field, request, **kwargs):
        """Bei der Umlage nennt die Auswahl die Lage zur Umsatzsteuer, weil
        die Basis darüber entscheidet (R-189). Der Einbehalt wird immer nach
        der Steuer abgezogen und braucht den Zusatz nicht."""
        if db_field.name == 'umlage_grundlage':
            kwargs['choices'] = [
                (Abzugsgrundlage.NETTO, 'Netto, vor Umsatzsteuer'),
                (Abzugsgrundlage.BRUTTO, 'Brutto, nach Umsatzsteuer'),
            ]
        return super().formfield_for_choice_field(db_field, request, **kwargs)

    def get_changeform_initial_data(self, request):
        """Nächste freie Projektnummer des Jahres als Vorbelegung, gelesen und
        nicht verbraucht, überschreibbar."""
        vorgabe = super().get_changeform_initial_data(request)
        vorgabe.setdefault('nummer', projektnummer_vorschlag())
        return vorgabe

    @unfold_action(
        description='Projektakte',
        icon='folder_open',
        url_path='akte',
    )
    def detail_akte(self, request, object_id):
        """Link vom Formular auf die Akte über den URL-Namen, ohne Import aus
        ``auswertung``."""
        return redirect('projektakte', pk=object_id)

    # --- Abschließen und wieder öffnen ---
    #
    # Zusätzlich zum Schalter im Formular, weil er im Kasten "Weiteres" nicht
    # gefunden wird. Ohne Rückfrage, weil beides umkehrbar ist und die Belege
    # unberührt bleiben. Gespeichert wird per save(), damit die Version
    # inkrementiert wird und ein offenes Formular den Konflikt meldet.

    def _projekt_oder_none(self, object_id):
        if object_id is None:
            return None
        return Projekt.objects.filter(pk=object_id).first()

    def has_abschliessen_permission(self, request, object_id=None):
        """Änderungsrecht; in der Maske nur an einem laufenden Projekt."""
        if not self.has_change_permission(request):
            return False
        projekt = self._projekt_oder_none(object_id)
        return projekt is None or not projekt.abgeschlossen

    def has_oeffnen_permission(self, request, object_id=None):
        """Änderungsrecht; in der Maske nur an einem abgeschlossenen
        Projekt."""
        if not self.has_change_permission(request):
            return False
        projekt = self._projekt_oder_none(object_id)
        return projekt is None or projekt.abgeschlossen

    @staticmethod
    def _projekte(anzahl):
        return '1 Projekt' if anzahl == 1 else f'{anzahl} Projekte'

    def _abschluss_setzen(self, request, projekte, abgeschlossen):
        """Setzt ``abgeschlossen`` an den Projekten, die ihn noch nicht
        haben, mit LogEntry. Liefert die Anzahl der geänderten."""
        geaendert = 0
        for projekt in projekte:
            if projekt.abgeschlossen == abgeschlossen:
                continue
            projekt.abgeschlossen = abgeschlossen
            projekt.save()
            self.log_change(request, projekt,
                            'Abgeschlossen.' if abgeschlossen
                            else 'Wieder geöffnet.')
            geaendert += 1
        return geaendert

    @unfold_action(
        description='Projekt abschließen',
        icon='inventory_2',
        permissions=['abschliessen'],
        url_path='abschliessen',
    )
    def detail_abschliessen(self, request, object_id):
        projekt = get_object_or_404(Projekt, pk=object_id)
        self._abschluss_setzen(request, [projekt], True)
        self.message_user(request, f'{projekt} abgeschlossen.',
                          messages.SUCCESS)
        return redirect('admin:faktura_projekt_change', object_id)

    @unfold_action(
        description='Wieder öffnen',
        icon='unarchive',
        permissions=['oeffnen'],
        url_path='oeffnen',
    )
    def detail_oeffnen(self, request, object_id):
        projekt = get_object_or_404(Projekt, pk=object_id)
        self._abschluss_setzen(request, [projekt], False)
        self.message_user(request, f'{projekt} wieder geöffnet.',
                          messages.SUCCESS)
        return redirect('admin:faktura_projekt_change', object_id)

    # Listenaktionen mit ``permissions``, weil Django sie sonst schon mit
    # View-Recht ausführt.

    @admin.action(description='Ausgewählte Projekte abschließen',
                  permissions=['abschliessen'])
    def action_abschliessen(self, request, queryset):
        anzahl = self._abschluss_setzen(request, queryset, True)
        self.message_user(request, f'{self._projekte(anzahl)} abgeschlossen.',
                          messages.SUCCESS)

    @admin.action(description='Ausgewählte Projekte wieder öffnen',
                  permissions=['oeffnen'])
    def action_oeffnen(self, request, queryset):
        anzahl = self._abschluss_setzen(request, queryset, False)
        self.message_user(request, f'{self._projekte(anzahl)} wieder geöffnet.',
                          messages.SUCCESS)

    @admin.display(description='Akte')
    def akte(self, projekt):
        """Link auf die Akte aus der Liste über die Registry; ohne registrierte
        Akte bleibt die Spalte leer."""
        url = erweiterungen.akte_url('projekt', projekt.pk)
        if url is None:
            return ''
        return format_html(
            '<a href="{}" class="text-primary-600 dark:text-primary-500">'
            'ansehen</a>', url)

    @admin.display(description='', ordering='abgeschlossen')
    def archiv(self, projekt):
        """Abschluss als Symbol in der letzten Spalte, dargestellt wie
        ``SpaltenMixin.schloss``; am laufenden Projekt leer. Ein Archivsymbol,
        weil das Schloss für festgeschriebene Belege steht und ein
        abgeschlossenes Projekt änderbar bleibt."""
        if not projekt.abgeschlossen:
            return ''
        return mark_safe(
            '<span class="material-symbols-outlined text-base-400" '
            'title="Abgeschlossen">inventory_2</span>')

    @admin.display(description='Belege', ordering='belege__count')
    def anzahl_belege(self, projekt):
        return projekt.belege__count

    def get_queryset(self, request):
        # Die Annotation ist auch für die Sortierung nötig
        # (ordering='belege__count').
        return (
            super().get_queryset(request)
            .select_related('kunde')
            .annotate(Count('belege'))
        )


@admin.register(Textbaustein)
class TextbausteinAdmin(Kopfleiste, unfold_admin.ModelAdmin):
    """Textbausteine, eingefügt über das Auswahlmenü am Textfeld
    (``forms.TextfeldMitVorlagen``)."""

    list_display = ['name', 'verwendung', 'textanfang']
    list_filter = ['verwendung']
    search_fields = ['name', 'text']

    @admin.display(description='Text')
    def textanfang(self, baustein):
        if len(baustein.text) <= 80:
            return baustein.text
        return baustein.text[:80] + '…'


class SteuersatzFilter(admin.SimpleListFilter):
    """Filter nach den Sätzen, die im Katalog vorkommen."""

    title = 'Steuersatz'
    parameter_name = 'steuersatz'

    def lookups(self, request, model_admin):
        # Numerisch sortiert, weil als Text "7.00" nach "19.00" käme.
        werte = set(Katalogposition.objects.values_list('steuersatz', flat=True))
        return [(wert, formate.prozent(wert))
                for wert in sorted(werte, key=Decimal, reverse=True)]

    def queryset(self, request, queryset):
        if self.value():
            return queryset.filter(steuersatz=self.value())
        return queryset


@admin.register(Steuersatz)
class SteuersatzAdmin(Kopfleiste, unfold_admin.ModelAdmin):
    """Wählbare Umsatzsteuersätze (``models/steuersatz.py``).

    Ohne Löschen und mit unveränderlichem Satz nach dem Anlegen, weil
    Positionen den Satz als Wert speichern. Abgelöst wird über "Wählbar".
    """

    list_display = ['__str__', 'aktiv', 'vorgabe', 'reihenfolge']
    list_editable = ['reihenfolge']
    fields = ['satz', 'bezeichnung', 'aktiv', 'vorgabe', 'reihenfolge']

    def get_readonly_fields(self, request, obj=None):
        return ['satz'] if obj else []

    def has_delete_permission(self, request, obj=None):
        return False


class ErfassungsartFilter(admin.SimpleListFilter):
    """Filter nach der Erfassungsart der Einheit (``models/einheit.py``)."""

    title = 'Erfassungsart'
    parameter_name = 'erfassungsart'

    def lookups(self, request, model_admin):
        return Leistungsart.choices

    def queryset(self, request, queryset):
        if self.value():
            return queryset.filter(
                einheit__in=einheit_tabelle.codes_der_art(self.value()))
        return queryset


class EinheitAuswahlFilter(admin.SimpleListFilter):
    """Ohne Filter nur die Einheiten zur Auswahl, mit Suchbegriff alle, damit
    die Suche auch ausgeschaltete Einheiten findet."""

    title = 'Auswahl'
    parameter_name = 'auswahl'

    def __init__(self, request, params, model, model_admin):
        super().__init__(request, params, model, model_admin)
        self.vorgabe = ('alle' if request.GET.get(SEARCH_VAR, '').strip()
                        else 'auswahl')

    def lookups(self, request, model_admin):
        return [
            ('auswahl', 'Zur Auswahl'),
            ('gebraeuchlich', 'Gebräuchliche'),
            ('alle', 'Alle'),
        ]

    def choices(self, changelist):
        """Ohne Djangos Eintrag „Alle“, der hier die Vorgabe wäre."""
        gewaehlt = self.value() or self.vorgabe
        for wert, text in self.lookup_choices:
            yield {
                'selected': wert == gewaehlt,
                'query_string': changelist.get_query_string(
                    {self.parameter_name: wert}),
                'display': text,
            }

    def queryset(self, request, queryset):
        wert = self.value() or self.vorgabe
        if wert == 'auswahl':
            return queryset.filter(zur_auswahl=True)
        if wert == 'gebraeuchlich':
            return queryset.exclude(anzeige='')
        return queryset


@admin.register(Einheit)
class EinheitAdmin(Kopfleiste, unfold_admin.ModelAdmin):
    """Einheiten nach UN/ECE (``models/einheit.py``).

    Ohne Anlegen und Löschen, weil die Tabelle der Codeliste folgt. Der
    Code ist fest, weil Positionen ihn als Wert speichern; die
    Erfassungsart ist fest, sobald Positionen die Einheit tragen
    (``Einheit.clean``).
    """

    list_display = ['code', 'anzeige', 'bezeichnung', 'erfassungsart',
                    'zur_auswahl']
    list_display_links = ['code', 'anzeige']
    list_filter = [EinheitAuswahlFilter]
    #: Einheiten ohne Anzeige ans Ende; ``Meta.ordering`` stellt sie vor die
    #: gebräuchlichen.
    ordering = ['-zur_auswahl',
                Case(When(anzeige='', then=Value(1)), default=Value(0)),
                'anzeige', 'code']
    search_fields = ['code', 'anzeige', 'bezeichnung']
    fields = ['code', 'bezeichnung', 'anzeige', 'erfassungsart', 'zur_auswahl']
    readonly_fields = ['code', 'bezeichnung']

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


class LieferantFilter(admin.SimpleListFilter):
    """Eigene Leistungen oder die Artikel eines Lieferanten. Zur Wahl stehen
    die Lieferanten mit Einträgen im Katalog."""

    title = 'Lieferant'
    parameter_name = 'lieferant'

    def lookups(self, request, model_admin):
        return [('eigene', 'Eigene Leistungen'),
                *((str(pk), name) for pk, name in Kontakt.objects.filter(
                    katalogpositionen__isnull=False).distinct()
                  .order_by('name').values_list('pk', 'name'))]

    def queryset(self, request, queryset):
        wert = self.value()
        if wert == 'eigene':
            return queryset.filter(lieferant__isnull=True)
        if wert:
            return (queryset.filter(lieferant=wert) if wert.isdecimal()
                    else queryset.none())
        return queryset


class AusgeblendetFilter(ArchiviertFilter):
    """Ohne Auswahl nur Einträge, die zur Wahl stehen."""

    title = 'Sichtbarkeit'
    parameter_name = 'sichtbarkeit'
    laufend_beschriftung = 'Nur sichtbare'
    erledigt_beschriftung = 'Nur ausgeblendete'

    def queryset(self, request, queryset):
        if self.value() == 'alle':
            return queryset
        if self.value() == 'erledigt':
            return queryset.filter(ausgeblendet_am__lte=timezone.localdate())
        return queryset.auswaehlbar()


class PreisFilter(admin.SimpleListFilter):
    """Herkunft des Verkaufspreises (R-199)."""

    title = 'Verkaufspreis'
    parameter_name = 'preis'

    def lookups(self, request, model_admin):
        return [('berechnet', 'Berechnet'),
                ('manuell', 'Manuell trotz Einkaufspreis'),
                ('ohne', 'Ohne Preis')]

    def queryset(self, request, queryset):
        if self.value() == 'berechnet':
            return queryset.filter(fester_preis__isnull=True,
                                   einkaufspreis__isnull=False)
        if self.value() == 'manuell':
            return queryset.filter(fester_preis__isnull=False,
                                   einkaufspreis__isnull=False)
        if self.value() == 'ohne':
            return queryset.filter(einzelpreis__isnull=True)
        return queryset


@admin.register(Katalogposition)
class KatalogpositionAdmin(Kopfleiste, OhneEinkaufspreise,
                           ImportExportModelAdmin, unfold_admin.ModelAdmin):
    """Leistungskatalog mit Import und Export, weil Kataloge als Tabelle
    angeliefert werden. Belege haben keinen Import, weil sie in der
    Anwendung entstehen und festgeschrieben werden.

    ImportExportModelAdmin vor Unfolds ModelAdmin in der MRO
    (``changelist_view`` und URLs).
    """

    form = KatalogpositionForm
    import_form_class = KatalogImportForm
    confirm_form_class = KatalogImportBestaetigung
    import_template_name = 'admin/faktura/katalog_import.html'
    import_export_change_list_template = 'admin/faktura/katalog_liste.html'
    # Wählbare Spalten, damit eine Preisliste ohne interne Felder exportiert
    # werden kann.
    export_form_class = SelectableFieldsExportForm

    EINKAUFSFELDER = ('einkaufspreis', 'aufschlag')

    empty_value_display = ''
    list_display = ['nr', 'bezeichnung', 'lieferant_name', 'artikelnummer',
                    'einheit_text', 'ek', 'aufschlag_text', 'preis', 'satz',
                    'aktualisiert']
    list_display_links = ['nr', 'bezeichnung']
    list_select_related = ['lieferant']
    list_filter = [AusgeblendetFilter, LieferantFilter, PreisFilter,
                   SteuersatzFilter, ErfassungsartFilter, 'kontierbar']
    search_fields = ['nummer', 'bezeichnung', 'langtext', 'fremdschluessel',
                     'lieferant__name', 'notiz']
    ordering = ['nummer', 'bezeichnung']
    actions = ['aufschlag_setzen', 'ausblenden', 'einblenden',
               'delete_selected']
    autocomplete_fields = ['lieferant']
    formfield_overrides = {ProzentFeld: {'widget': ProzentWidget}}
    readonly_fields = ['geltender_preis', 'aktualisiert_am']
    fieldsets = [
        (None, {'fields': ['nummer', 'bezeichnung', 'langtext',
                           ('einheit', 'steuersatz')]}),
        ('Lieferant', {'fields': ['lieferant', 'fremdschluessel',
                                  'verpackungseinheit']}),
        ('Preis', {'fields': ['einkaufspreis', 'aufschlag', 'fester_preis',
                              'geltender_preis']}),
        ('Verwendung', {'fields': [('kontierbar', 'ausgeblendet_am')]}),
        ('Intern', {'fields': ['notiz', 'aktualisiert_am']}),
    ]

    def get_list_display(self, request):
        """Ohne das Recht keine Einkaufsspalten; „Ausgeblendet ab“ nur, wenn
        die Liste ausgeblendete zeigt."""
        spalten = list(super().get_list_display(request))
        if not self.darf_einkaufspreise(request):
            spalten = [s for s in spalten if s not in ('ek', 'aufschlag_text')]
            spalten[spalten.index('preis')] = 'preis_ohne_herkunft'
        if request.GET.get(AusgeblendetFilter.parameter_name) in ('alle',
                                                              'erledigt'):
            spalten.append('ausgeblendet_am')
        return spalten

    def get_list_filter(self, request):
        filter_ = list(super().get_list_filter(request))
        if not self.darf_einkaufspreise(request):
            filter_.remove(PreisFilter)
        return filter_

    def formfield_for_dbfield(self, db_field, request, **kwargs):
        if db_field.name == 'einkaufspreis':
            kwargs['widget'] = MengeWidget
        return super().formfield_for_dbfield(db_field, request, **kwargs)

    # Kurze Überschriften und die Währung nur dort, weil die Liste sonst
    # breiter als der Bildschirm wird.
    @admin.display(description='Nr.', ordering='nummer')
    def nr(self, position):
        return position.nummer or ''

    @admin.display(description='Lieferant', ordering='lieferant__name')
    def lieferant_name(self, position):
        return position.lieferant.name if position.lieferant_id else ''

    @admin.display(description='Art.-Nr.', ordering='fremdschluessel')
    def artikelnummer(self, position):
        return ' '.join(filter(None, [position.fremdschluessel,
                                      position.verpackungseinheit]))

    @display(description='EK €', ordering='einkaufspreis',
             formatting='price')
    def ek(self, position):
        return formate.einkaufspreis_zahl(position.einkaufspreis)

    @display(description='Aufschlag', ordering='aufschlag',
             formatting='price')
    def aufschlag_text(self, position):
        return formate.prozent(position.aufschlag)

    @admin.display(description='Einheit', ordering='einheit')
    def einheit_text(self, position):
        """Mit geschütztem Leerzeichen, damit „100 Stk“ nicht umbricht."""
        return position.einheit_anzeige.replace(' ', '\xa0')

    @display(description='VK €', ordering='einzelpreis',
             formatting='price')
    def preis(self, position):
        """Geltender Preis; „manuell“, wo er eine Berechnung überschreibt,
        vor dem Betrag, damit die Beträge bündig stehen."""
        text = formate.geld(position.einzelpreis)
        if (position.fester_preis is not None
                and position.einkaufspreis is not None):
            return f'manuell {text}'
        return text

    @display(description='VK €', ordering='einzelpreis',
             formatting='price')
    def preis_ohne_herkunft(self, position):
        return formate.geld(position.einzelpreis)

    @admin.display(description='Aktualisiert', ordering='aktualisiert_am')
    def aktualisiert(self, position):
        """Nur das Datum; die Uhrzeit steht in der Maske."""
        if position.aktualisiert_am is None:
            return ''
        return f'{timezone.localtime(position.aktualisiert_am):%d.%m.%Y}'

    def get_form(self, request, obj=None, change=False, **kwargs):
        # ``geltender_preis`` erhält als Readonly-Feld keinen Request.
        if obj is not None:
            obj.mit_herkunft = self.darf_einkaufspreise(request)
        return super().get_form(request, obj, change, **kwargs)

    @admin.display(description='Verkaufspreis netto')
    def geltender_preis(self, position):
        """Preis nach R-199, mit dem Recht an Einkaufspreisen auch seine
        Herkunft."""
        if position.pk is None:
            return ''
        if position.einzelpreis is None:
            return 'Kein Preis'
        betrag = formate.euro(position.einzelpreis)
        if not getattr(position, 'mit_herkunft', False):
            return betrag
        if position.fester_preis is not None:
            berechnet = position.berechneter_preis
            return (f'{betrag} (manuell)' if berechnet is None else
                    f'{betrag} (manuell, berechnet '
                    f'{formate.euro(berechnet)})')
        if position.aufschlag is None:
            return f'{betrag} (EK)'
        return f'{betrag} (EK + {formate.prozent(position.aufschlag)})'

    # ── Import und Export (``katalogimport.py``) ──────────────────────────

    def get_resource_classes(self, request):
        return [KatalogpositionResource if self.darf_einkaufspreise(request)
                else KatalogOhneEinkaufspreiseResource]

    def choose_import_resource_class(self, form, request):
        if form.cleaned_data.get('lieferant'):
            return ArtikelResource
        return super().choose_import_resource_class(form, request)

    def get_import_resource_kwargs(self, request, **kwargs):
        angaben = getattr(kwargs.get('form'), 'cleaned_data', {})
        if not angaben.get('lieferant'):
            return {}
        return {name: angaben.get(name) for name in (
            'lieferant', 'vollstaendig', 'ausblenden_bestaetigt')}

    def get_import_form_kwargs(self, request):
        return {**super().get_import_form_kwargs(request),
                'mit_lieferant': self.darf_einkaufspreise(request)}

    def get_confirm_form_kwargs(self, request, import_form=None):
        return {**super().get_confirm_form_kwargs(request, import_form),
                'mit_lieferant': self.darf_einkaufspreise(request)}

    def get_confirm_form_initial(self, request, import_form):
        initial = super().get_confirm_form_initial(request, import_form)
        if import_form is not None:
            for name in ('lieferant', 'vollstaendig'):
                initial[name] = import_form.cleaned_data.get(name)
        return initial

    def import_action(self, request, **kwargs):
        antwort = super().import_action(request, **kwargs)
        firma = Firma.aktuelle()
        antwort.context_data.update({
            'title': 'Artikel importieren',
            'mit_lieferant': self.darf_einkaufspreise(request),
            'firma_ohne_aufschlag': (
                firma if firma and firma.aufschlag_vorgabe is None else None),
        })
        if 'confirm_form' not in antwort.context_data:
            antwort.context_data['actions_detail'] = [
                self._menue_vorlagen(request)]
        if result := antwort.context_data.get('result'):
            antwort.context_data.update({
                'vorschau': vorschau_zeilen(result),
                'zeilen_gesamt': len(result.rows),
                'fehlerzeilen_gesamt': len(result.invalid_rows),
            })
            del result.invalid_rows[FEHLERZEILEN:]
        return antwort

    def _menue_vorlagen(self, request) -> dict:
        """„Weitere …“ in der Kopfleiste mit den leeren Dateien."""
        arten = [('eigene', 'Vorlage Leistungen')]
        if self.darf_einkaufspreise(request):
            arten.insert(0, ('artikel', 'Vorlage Artikel'))
        return {
            'title': WEITERE, 'icon': 'more_horiz', 'method_name': 'vorlagen',
            'items': [{
                'title': titel, 'icon': 'download',
                'path': reverse('admin:faktura_katalogposition_vorlage',
                                args=[art]),
            } for art, titel in arten]}

    def process_dataset(self, dataset, form, request, **kwargs):
        return super().process_dataset(
            dataset, form, request, rollback_on_validation_errors=True,
            **kwargs)

    def process_result(self, result, request):
        """Fehler trotz geprüfter Vorschau, etwa weil der Katalog inzwischen
        geändert wurde. Übernommen ist dann nichts."""
        if result.has_errors() or result.has_validation_errors():
            texte = [str(f.error) for f in result.base_errors]
            texte += [f'Zeile {z.number}: {" ".join(z.error.messages)}'
                      for z in result.invalid_rows[:3]]
            self.message_user(
                request, 'Nicht importiert. ' + ' '.join(texte)
                         + ' Datei erneut hochladen.', messages.ERROR)
            return redirect('admin:faktura_katalogposition_import')
        return super().process_result(result, request)

    def generate_log_entries(self, result, request):
        super().generate_log_entries(result, request)
        if ausgeblendet := result.uebersicht.ausgeblendet:
            LogEntry.objects.log_actions(
                request.user.pk, ausgeblendet, CHANGE,
                'Im Import nicht enthalten, ausgeblendet.')

    def add_success_message(self, result, request):
        zahlen = result.uebersicht
        teile = [f'{zahlen.neu} neu', f'{zahlen.geaendert} geändert',
                 f'{zahlen.unveraendert} unverändert']
        if zahlen.ausgeblendet:
            teile.append(f'{len(zahlen.ausgeblendet)} ausgeblendet')
        self.message_user(request, 'Importiert: ' + ', '.join(teile) + '.',
                          messages.SUCCESS)

    def vorlage(self, request, art):
        if not self.has_import_permission(request):
            raise PermissionDenied
        if art not in VORLAGEN:
            raise Http404
        return HttpResponse(
            vorlage(art), headers={
                'Content-Type': 'application/vnd.openxmlformats-officedocument'
                                '.spreadsheetml.sheet',
                'Content-Disposition':
                    f'attachment; filename="vorlage-{art}.xlsx"'})

    # ── Aktionen ──────────────────────────────────────────────────────────

    def has_einkaufspreise_permission(self, request):
        """Für ``permissions=['einkaufspreise']`` an der Aktion."""
        return (self.has_change_permission(request)
                and self.darf_einkaufspreise(request))

    def _gesetzte_filter(self, request) -> list[str]:
        """Suchbegriff und gesetzte Filter der Liste als Text."""
        liste = self.get_changelist_instance(request)
        texte = [f'Suche: {liste.query}'] if liste.query else []
        for filter_ in liste.filter_specs:
            if not any(request.GET.get(name)
                       for name in filter_.expected_parameters()):
                continue
            texte += [f'{filter_.title}: {wahl["display"]}'
                      for wahl in filter_.choices(liste) if wahl['selected']]
        return texte

    def _tabelle(self, request, positionen) -> tuple[list, list]:
        """Spalten der Liste und höchstens ``VORSCHAUZEILEN`` Zeilen für die
        Bestätigung einer Aktion, je Zelle Text und „rechtsbündig“."""
        spalten = []
        for name in self.get_list_display(request):
            if name == 'bezeichnung':
                spalten.append(('Bezeichnung', False,
                                lambda p: p.bezeichnung))
            elif name not in ('aktualisiert', 'ausgeblendet_am'):
                spalte = getattr(self, name)
                spalten.append((
                    spalte.short_description,
                    getattr(spalte, 'formatting', None) == 'price', spalte))
        return ([(titel, rechts) for titel, rechts, _ in spalten],
                [[(wert(p), rechts) for _, rechts, wert in spalten]
                 for p in positionen.select_related('lieferant')
                 [:VORSCHAUZEILEN]])

    def _zwischenseite(self, request, positionen, *, titel, aktion, knopf,
                       hinweise, form=None, loeschen=False):
        """Bestätigung einer Aktion mit den Filtern der Liste und den
        betroffenen Positionen. ``select_across`` geht mit, damit „Alle
        auswählen“ über mehrere Seiten der gefilterten Liste gilt."""
        spalten, zeilen = self._tabelle(request, positionen)
        return render(request, 'admin/faktura/katalog_aktion.html', {
            **self.admin_site.each_context(request),
            'title': titel, 'opts': self.opts, 'aktion': aktion,
            'knopf': knopf, 'hinweise': hinweise, 'form': form,
            'loeschen': loeschen, 'filter': self._gesetzte_filter(request),
            'spalten': spalten, 'zeilen': zeilen,
            'anzahl': positionen.count(),
            'auswahl': request.POST.getlist(ACTION_CHECKBOX_NAME),
            'select_across': request.POST.get('select_across', '0'),
            'liste_url': request.get_full_path(),
        })

    def _aendern(self, request, positionen, meldung, **werte) -> int:
        """Ändert die Positionen in einer Transaktion und schreibt je
        Position einen Eintrag in den Verlauf."""
        with transaction.atomic():
            betroffen = list(positionen.select_for_update(of=('self',)))
            Katalogposition.objects.filter(
                pk__in=[p.pk for p in betroffen]).update(
                **werte, aktualisiert_am=timezone.now())
            if betroffen:
                LogEntry.objects.log_actions(
                    request.user.pk, betroffen, CHANGE, meldung)
        return len(betroffen)

    @admin.action(description='Aufschlag setzen',
                  permissions=['einkaufspreise'])
    def aufschlag_setzen(self, request, queryset):
        """Setzt den Aufschlag an Positionen mit Einkaufspreis. Manuelle
        VK bleiben."""
        mit_ek = queryset.filter(einkaufspreis__isnull=False)
        form = AufschlagSetzenForm(
            request.POST if request.POST.get('bestaetigt') else None)
        if form.is_valid():
            aufschlag = form.cleaned_data['aufschlag']
            anzahl = self._aendern(
                request, mit_ek,
                f'Aufschlag {formate.prozent(aufschlag)} gesetzt.',
                aufschlag=aufschlag)
            self.message_user(
                request, f'Aufschlag {formate.prozent(aufschlag)} an '
                         f'{_eintraege(anzahl)} gesetzt.', messages.SUCCESS)
            return None
        anzahl = mit_ek.count()
        hinweise = [f'{_eintraege(anzahl)} mit Einkaufspreis']
        if ohne := queryset.count() - anzahl:
            hinweise.append(f'{_eintraege(ohne)} ohne Einkaufspreis, '
                            f'unverändert')
        if fest := mit_ek.filter(fester_preis__isnull=False).count():
            hinweise.append(f'{_eintraege(fest)} mit manuellem VK, '
                            f'unverändert')
        return self._zwischenseite(
            request, mit_ek, titel='Aufschlag setzen', aktion='aufschlag_setzen',
            knopf='Setzen', hinweise=hinweise, form=form)

    @admin.action(description='Ausblenden',
                  permissions=['change'])
    def ausblenden(self, request, queryset):
        """Setzt „Ausgeblendet ab“ auf heute, etwa für alle Artikel eines
        weggefallenen Lieferanten. Ein bereits erreichtes Datum bleibt."""
        heute = timezone.localdate()
        offen = queryset.filter(Q(ausgeblendet_am__isnull=True)
                                | Q(ausgeblendet_am__gt=heute))
        if request.POST.get('bestaetigt'):
            anzahl = self._aendern(request, offen, 'Ausgeblendet.',
                                   ausgeblendet_am=heute)
            self.message_user(
                request, f'{_eintraege(anzahl)} ausgeblendet.',
                messages.SUCCESS)
            return None
        return self._zwischenseite(
            request, offen, titel='Ausblenden',
            aktion='ausblenden', knopf='Ausblenden',
            hinweise=[f'{_eintraege(offen.count())} ab heute nicht mehr '
                      f'auswählbar'])

    @admin.action(description='Einblenden', permissions=['change'])
    def einblenden(self, request, queryset):
        """Leert „Ausgeblendet ab“."""
        betroffen = queryset.filter(ausgeblendet_am__isnull=False)
        if request.POST.get('bestaetigt'):
            anzahl = self._aendern(request, betroffen, 'Eingeblendet.',
                                   ausgeblendet_am=None)
            self.message_user(request, f'{_eintraege(anzahl)} eingeblendet.',
                              messages.SUCCESS)
            return None
        return self._zwischenseite(
            request, betroffen, titel='Einblenden', aktion='einblenden',
            knopf='Einblenden',
            hinweise=[f'{_eintraege(betroffen.count())} wieder auswählbar'])

    @admin.action(description='Überprüfen und löschen',
                  permissions=['delete'])
    def delete_selected(self, request, queryset):
        """Ersetzt Djangos Aktion. Positionen, auf die etwas mit ``PROTECT``
        verweist, bleiben; Djangos Aktion lehnt dann die ganze Auswahl ab."""
        verwendet = set()
        for verweis in Katalogposition._meta.related_objects:
            if verweis.on_delete is PROTECT:
                verwendet |= set(
                    verweis.related_model._base_manager.filter(
                        **{f'{verweis.field.name}__in': queryset})
                    .values_list(verweis.field.attname, flat=True))
        frei = queryset.exclude(pk__in=verwendet)
        anzahl = frei.count()
        if request.POST.get('bestaetigt'):
            with transaction.atomic():
                self.log_deletions(request, frei)
                self.delete_queryset(request, frei)
            self.message_user(request, f'{_eintraege(anzahl)} gelöscht.',
                              messages.SUCCESS)
            return None
        hinweise = []
        if verwendet:
            hinweise.append(f'{_eintraege(len(verwendet))} mit erfasster '
                            f'Leistung, nur ausblendbar')
        return self._zwischenseite(
            request, frei, titel=f'{_eintraege(anzahl)} löschen',
            aktion='delete_selected', knopf='Löschen', hinweise=hinweise,
            loeschen=True)

    @display(description='USt.', ordering='steuersatz', formatting='price')
    def satz(self, position):
        return formate.prozent(position.steuersatz)

    def get_urls(self):
        eigene = [
            path(
                'daten/',
                self.admin_site.admin_view(self.daten),
                name='faktura_katalogposition_daten',
            ),
            path(
                'suche/',
                self.admin_site.admin_view(self.suche),
                name='faktura_katalogposition_suche',
            ),
            path(
                'import/vorlage/<str:art>/',
                self.admin_site.admin_view(self.vorlage),
                name='faktura_katalogposition_vorlage',
            ),
        ]
        return eigene + super().get_urls()

    #: Treffer je Seite; die Auswahl lädt beim Scrollen nach.
    SUCHTREFFER_JE_SEITE = 30

    def suche(self, request):
        """Katalogpositionen zum Suchbegriff für die Auswahl über der
        Positionszeile (``KatalogsucheWidget``, katalog_suche.js).

        Dieselbe Suche wie in der Katalogliste (``search_fields``) im Format
        von Select2. Djangos Autocomplete-Endpunkt setzt einen ForeignKey am
        Beleg voraus, den es nicht gibt, weil Katalogwerte kopiert werden.

        Eigene Leistungen stehen vor den Artikeln der Lieferanten. Den Preis
        blendet katalog_suche.js am Lieferschein aus. Mit ``einkauf`` (in der
        Kalkulation) steht dort der Einkaufspreis, soweit vorhanden.
        """
        if not self.has_view_permission(request):
            raise PermissionDenied
        treffer, _ = self.get_search_results(
            request, self.get_queryset(request).auswaehlbar().select_related(
                'lieferant'),
            request.GET.get('term', ''))
        try:
            seite = max(int(request.GET.get('page') or 1), 1)
        except ValueError:
            seite = 1
        je_seite = self.SUCHTREFFER_JE_SEITE
        mit_einkauf = (request.GET.get('einkauf') == '1'
                       and self.darf_einkaufspreise(request))
        # Ein Treffer mehr als angezeigt, damit ohne COUNT feststeht, ob es
        # weitere gibt.
        ausschnitt = list(treffer.order_by(
            Case(When(lieferant__isnull=True, then=Value(0)),
                 default=Value(1)), *self.ordering, 'pk')[
            (seite - 1) * je_seite:seite * je_seite + 1])
        return JsonResponse({
            'results': [{
                'id': p.pk, 'text': p.auswahltext, 'titel': str(p),
                'artikel': p.artikel, 'einheit': p.einheit_anzeige,
                'preis': self._trefferpreis(p, mit_einkauf),
            } for p in ausschnitt[:je_seite]],
            'pagination': {'more': len(ausschnitt) > je_seite},
        })

    @staticmethod
    def _trefferpreis(position, mit_einkauf: bool) -> str:
        if mit_einkauf and position.einkaufspreis is not None:
            return f'EK {formate.einkaufspreis(position.einkaufspreis)}'
        return formate.geld_mit_waehrung(position.einzelpreis) or 'ohne Preis'

    def daten(self, request):
        """Werte einer Katalogposition als JSON zum Vorbefüllen einer
        Positionszeile; verbindlich ist ``BelegpositionForm.clean()``.

        Preis als String ('10.00'), damit er kein float wird. Mit Prüfung
        des Leserechts, weil die Antwort Preise enthält.
        """
        if not self.has_view_permission(request):
            raise PermissionDenied
        position = get_object_or_404(
            Katalogposition, pk=request.GET.get('katalog')
        )
        return JsonResponse({
            'bezeichnung': position.bezeichnung,
            'langtext': position.langtext,
            'einheit': position.einheit,
            'einheit_anzeige': position.einheit_anzeige,
            'einzelpreis': ('' if position.einzelpreis is None
                            else str(position.einzelpreis)),
            'steuersatz': position.steuersatz,
            'fremdschluessel': position.fremdschluessel,
        })


def _eintraege(anzahl: int) -> str:
    return '1 Eintrag' if anzahl == 1 else f'{anzahl} Einträge'
