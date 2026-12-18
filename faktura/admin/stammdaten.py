"""Admin der Stammdaten: Firma, Kunden mit Anschriften, Kontaktwegen und
Ansprechpartnern, Projekte, Textbausteine, Leistungskatalog."""


from decimal import Decimal

from django.contrib import admin, messages
from django.contrib.admin.options import IS_POPUP_VAR
from django.contrib.admin.views.main import SEARCH_VAR
from django.core.exceptions import PermissionDenied
from django.db.models import Case, Count, Value, When
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect
from django.urls import path, reverse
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

from core import erweiterungen
from core.adminhilfen import Kopfleiste, weitere
from core.felder import ProzentFeld
from core.optimistic_locking import VersionAdminMixin

from .. import formate
from ..forms import (
    AdresseFormSet,
    KatalogpositionForm,
    KontaktwegFormSet,
    ProzentWidget,
    StandardZeileForm,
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
    Projekt,
    Steuersatz,
    Textbaustein,
    kundennummer_vorschlag,
    projektnummer_vorschlag,
)
from ..models import einheit as einheit_tabelle
from ..ressourcen import (
    KatalogpositionResource,
    KontaktResource,
    ProjektResource,
)
from .gemeinsam import (
    AktionNachDemSichern,
    KontaktAktivFilter,
    ProjektAbgeschlossenFilter,
    RolleFilter,
    hilfelink,
)


@admin.register(Firma)
class FirmaAdmin(Kopfleiste, unfold_admin.ModelAdmin):
    """Eigene Firma, genau ein Datensatz; "Hinzufügen" entfällt danach."""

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
    list_filter = [EinheitAuswahlFilter, 'erfassungsart']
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


@admin.register(Katalogposition)
class KatalogpositionAdmin(Kopfleiste, ImportExportModelAdmin,
                           unfold_admin.ModelAdmin):
    """Leistungskatalog mit Import und Export, weil Kataloge als Tabelle
    angeliefert werden. Belege haben keinen Import, weil sie in der
    Anwendung entstehen und festgeschrieben werden.

    ImportExportModelAdmin vor Unfolds ModelAdmin in der MRO
    (``changelist_view`` und URLs).
    """

    form = KatalogpositionForm
    resource_classes = [KatalogpositionResource]
    import_form_class = ImportForm
    # Wählbare Spalten, damit eine Preisliste ohne interne Felder exportiert
    # werden kann.
    export_form_class = SelectableFieldsExportForm

    list_display = ['nummer', 'bezeichnung', 'fremdschluessel', 'einheit_text',
                    'preis', 'satz']
    list_display_links = ['nummer', 'bezeichnung']
    list_filter = [SteuersatzFilter, ErfassungsartFilter, 'kontierbar']
    search_fields = ['nummer', 'bezeichnung', 'langtext', 'fremdschluessel']
    ordering = ['nummer', 'bezeichnung']

    @admin.display(description='Einheit', ordering='einheit')
    def einheit_text(self, position):
        return position.einheit_anzeige

    @admin.display(description='Verkaufspreis netto', ordering='einzelpreis')
    def preis(self, position):
        return formate.geld_mit_waehrung(position.einzelpreis)

    @admin.display(description='Steuersatz', ordering='steuersatz')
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

        Ohne Preis, weil der Lieferschein dieselbe Auswahl nutzt.
        """
        if not self.has_view_permission(request):
            raise PermissionDenied
        treffer, _ = self.get_search_results(
            request, self.get_queryset(request), request.GET.get('term', ''))
        try:
            seite = max(int(request.GET.get('page') or 1), 1)
        except ValueError:
            seite = 1
        je_seite = self.SUCHTREFFER_JE_SEITE
        # Ein Treffer mehr als angezeigt, damit ohne COUNT feststeht, ob es
        # weitere gibt.
        ausschnitt = list(treffer.order_by(*self.ordering)[
            (seite - 1) * je_seite:seite * je_seite + 1])
        return JsonResponse({
            'results': [{'id': p.pk, 'text': str(p)}
                        for p in ausschnitt[:je_seite]],
            'pagination': {'more': len(ausschnitt) > je_seite},
        })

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
