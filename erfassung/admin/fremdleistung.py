"""Admin für Eingangsrechnungen und Fremdleistungen. Lieferanten sind
Kontakte aus ``faktura``.

Eigene Stunden kommen aus der Erfassung, fremde Leistung aus
Eingangsrechnungen; beide werden in dieselbe Projektrechnung übernommen.
"""


from decimal import Decimal

from django import forms
from django.contrib import admin, messages
from django.contrib.admin.helpers import ACTION_CHECKBOX_NAME
from django.core.exceptions import PermissionDenied
from django.db.models import F, Q
from django.http import FileResponse, HttpResponseRedirect
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import path, reverse
from django.utils.html import format_html
from django.utils.safestring import mark_safe
from unfold import admin as unfold_admin
from unfold.contrib.filters.admin import (
    AutocompleteSelectFilter,
    RangeDateFilter,
    RelatedDropdownFilter,
)
from unfold.decorators import action as unfold_action
from unfold.enums import ActionVariant
from unfold.widgets import UnfoldAdminFileFieldWidget, UnfoldAdminSelectWidget

from core import erweiterungen
from core.adminhilfen import (
    AUSWAHL_KLASSEN,
    GeschichteZumLesen,
    Kopfleiste,
    mit_suche,
    suchauswahl_media,
)
from core.exceptions import FachlicherFehler
from core.optimistic_locking import VersionAdminMixin
from faktura.admin.menge import MengeOhneNullen
from faktura.formate import geld
from faktura.models import Belegposition, BelegStatus, BelegTyp, Einheit, Projekt
from faktura.models import einheit as einheit_tabelle

from ..formate import personenname
from ..models import (
    Eingangsrechnung,
    Fremdleistung,
    Kostensatz,
    Zustand,
)
from ..services import (
    ErfassungError,
    Zuordnungsbefund,
    abrechnungsvorschau,
    auftragsposition_setzen,
    eingangsrechnung_aus_xml,
    in_rechnung_uebernehmen,
    ueber_fremdschluessel_zuordnen,
    zuordenbare_positionen,
)
from .gemeinsam import (
    NEUE_ZIELE,
    AuftragspositionsAuswahl,
    AuftragspositionsWidget,
    FremdleistungsPositionsAuswahl,
    PersonenFilter,
    Positionsvorrat,
    ZeilenPositionsWidget,
    _rechnungsadresse,
    entwuerfe_fuer,
    entwurfsname_von,
    ziel_aus_auswahl,
)


class AuftragspositionFeld:
    """Auswahl der Auftragsposition an einer Fremdleistung, im Inline der
    Eingangsrechnung und in der Einzelmaske.

    Zur Wahl stehen Positionen festgeschriebener Aufträge laufender Projekte
    und die bereits gespeicherten Werte. ``fremdleistungsauswahl.js``
    schränkt im Browser auf das Projekt der Zeile ein (``data-projekt``),
    wie in der Erfassung. Die Regel selbst steht in ``Fremdleistung.clean()``.
    """

    def _positionswidget(self, request):
        return AuftragspositionsWidget()

    #: Lookup von ``object_id`` zu den Zeilen, deren gespeicherte Position
    #: wählbar bleiben muss.
    eigene_zeilen = 'fremdkontierungen__pk'

    # Select2 lädt das Autocomplete-Feld des Projekts mit.
    class Media:
        css = {'all': ['core/css/suchauswahl.css']}
        js = ['erfassung/js/fremdleistungsauswahl.js',
              'core/js/suchauswahl.js']

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        if db_field.name == 'auftragsposition':
            erlaubt = Q(beleg__typ=BelegTyp.AUFTRAG,
                        beleg__status=BelegStatus.FESTGESCHRIEBEN,
                        beleg__projekt__abgeschlossen=False,
                        zeilenart='leistung')
            kennung = (request.resolver_match.kwargs.get('object_id')
                       if request.resolver_match else None)
            if kennung:
                erlaubt |= Q(**{self.eigene_zeilen: kennung})
            kwargs['queryset'] = (
                Belegposition.objects.filter(erlaubt).distinct()
                .select_related('beleg__projekt')
                .order_by('beleg__projekt__nummer', 'beleg__nummer',
                          'sortierung'))
            kwargs['form_class'] = FremdleistungsPositionsAuswahl
            kwargs['widget'] = self._positionswidget(request)
        return super().formfield_for_foreignkey(db_field, request, **kwargs)

    def _weitere_einheiten(self, request) -> set[str]:
        """Codes, die noch keine Fremdleistung trägt."""
        return set()

    def formfield_for_dbfield(self, db_field, request, **kwargs):
        """Kein "anlegen" oder "ändern" neben der Auftragsposition, weil
        Auftragspositionen im Auftrag gepflegt werden.

        Die Einheit als Auswahl aus der Tabelle ``Einheit``: die Einheiten
        zur Auswahl und alle, die Fremdleistungen schon tragen, weil eine
        E-Rechnung jeden Code der Codeliste liefern kann."""
        if db_field.name == 'einheit':
            verwendet = Fremdleistung.objects.values('einheit')
            einheiten = Einheit.objects.filter(
                Q(zur_auswahl=True) | Q(code__in=verwendet)
                | Q(code__in=self._weitere_einheiten(request)))
            return forms.ChoiceField(
                label=db_field.verbose_name, initial=db_field.default,
                choices=einheit_tabelle.als_choices(einheiten),
                widget=UnfoldAdminSelectWidget)
        feld = super().formfield_for_dbfield(db_field, request, **kwargs)
        if db_field.name == 'auftragsposition' and feld is not None:
            for schalter in ('can_add_related', 'can_change_related',
                             'can_delete_related', 'can_view_related'):
                setattr(feld.widget, schalter, False)
            # Suchauswahl, weil die Liste des Browsers so breit wird wie der
            # längste Positionstext und aus dem Fenster läuft.
            mit_suche(feld)
        return feld


class FremdleistungFormSet(forms.BaseInlineFormSet):
    """Eine weiterberechnete Position lässt sich nicht löschen: Neu
    eingelesen würde sie ein zweites Mal berechnet."""

    def clean(self):
        super().clean()
        fehler = [
            f'„{f.instance.bezeichnung}“ steht in '
            f'{f.instance.abgerechneter_beleg} und bleibt erhalten.'
            for f in self.initial_forms
            if self._should_delete_form(f) and f.instance.abgerechnet_in_id]
        if fehler:
            raise forms.ValidationError(fehler)


class FremdleistungInline(MengeOhneNullen, AuftragspositionFeld,
                          unfold_admin.TabularInline):
    """Positionen einer Eingangsrechnung, je Zeile ein Vorhaben.

    Im selben Formular wie der Rechnungsbetrag, damit der Beleg in einem
    Durchgang verteilt wird und der offene Rest sichtbar ist.
    """

    model = Fremdleistung
    formset = FremdleistungFormSet
    extra = 1
    # Nur der Einkaufspreis; der Verkaufspreis entsteht beim Übernehmen in
    # die Rechnung.
    fields = ['bezeichnung', 'projekt', 'auftragsposition', 'leistungsdatum',
              'menge', 'einheit', 'einkaufspreis', 'einkauf_netto',
              'weiterberechenbar', 'abgerechnet']
    readonly_fields = ['abgerechnet']

    #: Zwei Zeilen wie an den Positionen eines Belegs (tabular_group.html):
    #: oben die Bezeichnung mit dem Stand, weil lange Bezeichnungen in einer
    #: Spalte abgeschnitten sind und die Tabelle sonst breiter als der
    #: Bildschirm wird.
    show_title = False
    positionszeile = True
    ohne_nummernspalte = True
    erste_zeile_felder = ['bezeichnung', 'weiterberechenbar', 'abgerechnet']
    SPALTENKOEPFE = {'leistungsdatum': 'Datum', 'einkaufspreis': 'Preis netto'}
    autocomplete_fields = ['projekt']

    #: ``object_id`` in der URL ist die Eingangsrechnung.
    eigene_zeilen = 'fremdkontierungen__rechnung_id'

    class Media:
        css = {'all': [*AuftragspositionFeld.Media.css['all'],
                       'faktura/css/faktura_admin.css',
                       'erfassung/css/fremdleistungen.css']}
        js = AuftragspositionFeld.Media.js

    def _positionswidget(self, request):
        """Ohne Recht zum Anlegen fehlt die Vorlagenzeile, aus der das Skript
        die Optionen nimmt."""
        if not self.has_add_permission(request, None):
            return super()._positionswidget(request)
        return ZeilenPositionsWidget(vorrat=Positionsvorrat())

    def formfield_for_dbfield(self, db_field, request, **kwargs):
        feld = super().formfield_for_dbfield(db_field, request, **kwargs)
        if db_field.name == 'bezeichnung':
            # Die obere Zeile hat keinen Spaltenkopf.
            feld.widget.attrs['placeholder'] = (
                'Bezeichnung wie auf der Rechnung des Lieferanten')
        return feld

    def _weitere_einheiten(self, request) -> set[str]:
        """Die Codes der vorgemerkten Positionen, sonst bliebe das Feld leer
        und der gelesene Code ginge verloren."""
        kennung = (request.resolver_match.kwargs.get('object_id')
                   if request.resolver_match else None)
        if not (kennung and kennung.isdecimal()):
            return set()
        return {p['einheit'] for p in vorgemerkte_positionen(
            request, Eingangsrechnung(pk=int(kennung))) if p.get('einheit')}

    def get_formset(self, request, obj=None, **kwargs):
        kwargs.setdefault('labels', self.SPALTENKOEPFE)
        return super().get_formset(request, obj, **kwargs)

    def get_extra(self, request, obj=None, **kwargs):
        """Je vorgemerkter Position eine Zeile."""
        return (len(vorgemerkte_positionen(request, obj))
                or super().get_extra(request, obj, **kwargs))

    @admin.display(description='Abgerechnet')
    def abgerechnet(self, obj):
        """Rechnung, auf der die Zeile abgerechnet ist; deshalb ist sie nicht
        mehr änderbar."""
        if obj is None or obj.pk is None:
            return ''
        beleg = obj.abgerechneter_beleg
        if beleg is None:
            return obj.zustand_anzeige
        return format_html('<a href="{}">{}</a>',
                           _rechnungsadresse(beleg), beleg)

    def get_queryset(self, request):
        return super().get_queryset(request).select_related(
            'projekt', 'auftragsposition__beleg', 'abgerechnet_in__beleg')


# ── Vorgemerkte Positionen ───────────────────────────────────────────────
#
# Eine ``Fremdleistung`` braucht ein Projekt. Findet das Einlesen einer
# E-Rechnung keines, stehen ihre Positionen als ungesicherte Zeilen in der
# Maske, und der Benutzer wählt je Zeile das Projekt. Bis dahin liegen sie in
# der Session. Verworfen: das Projekt an ``Fremdleistung`` freigeben, weil
# Akten und Auswertungen jede Zeile einem Projekt zuordnen.

#: In der Session als Text, weil sie JSON ist.
_ZAHLEN = ('menge', 'einkaufspreis', 'einkauf_netto')


def _vormerkung(rechnung) -> str:
    return f'erechnung_positionen_{rechnung.pk}'


def vorgemerkte_positionen(request, rechnung) -> list[dict]:
    """Gelesene Positionen ohne Projekt, als Initialwerte neuer Zeilen.

    Zahlen als ``Decimal``; mit Text gälte eine unberührte Zeile beim
    Vergleich mit der Eingabe als geändert.
    """
    if rechnung is None or rechnung.pk is None:
        return []
    return [{name: Decimal(wert) if name in _ZAHLEN else wert
             for name, wert in werte.items()}
            for werte in request.session.get(_vormerkung(rechnung), [])]


def positionen_vormerken(request, rechnung, positionen: list[dict]) -> None:
    """Ersetzt die Vormerkung; eine leere Liste entfernt sie."""
    if positionen:
        request.session[_vormerkung(rechnung)] = [
            {name: str(wert) for name, wert in werte.items()}
            for werte in positionen]
    else:
        request.session.pop(_vormerkung(rechnung), None)


#: Höchstgröße einer Rechnungsdatei. Ein PDF mit Logo und Schriften hat
#: einige hundert Kilobyte; die Grenze fängt versehentlich hochgeladene
#: Archive ab.
MAX_DATEIGROESSE = 10 * 1024 * 1024


def rechnungsdokument_adresse(rechnung: Eingangsrechnung) -> str:
    """URL der E-Rechnung: die eigene Datei, sonst das Dokument im Archiv."""
    if rechnung.datei:
        return reverse('admin:erfassung_eingangsrechnung_datei',
                       args=[rechnung.pk])
    return rechnung.archiv_adresse


class ERechnungForm(forms.Form):
    """Formular zum Einlesen einer E-Rechnung: Datei und Vorhaben.

    Das Vorhaben steht nicht in der Rechnung des Lieferanten, alles andere
    wird gelesen. Es ist optional; eine Sammelrechnung über mehrere Vorhaben
    wird danach von Hand verteilt, bis dahin bleibt der Rest offen.
    """

    #: Unfolds Dateifeld (``FileFieldMixin``), das das native
    #: ``<input type="file">`` im Stil der übrigen Masken darstellt.
    datei = forms.FileField(
        label='Datei der E-Rechnung',
        widget=UnfoldAdminFileFieldWidget,
        help_text='Das PDF (ZUGFeRD/Factur-X) oder das nackte XML, so wie '
                  'es der Lieferant geschickt hat. Aus einem PDF wird das '
                  'eingebettete XML geholt.',
    )
    projekt = forms.ModelChoiceField(
        label='Projekt',
        queryset=Projekt.objects.none(),
        required=False,
        empty_label='Noch nicht zuordnen',
        help_text='Alle Positionen der Rechnung werden darauf kontiert. Leer: '
                  'das Projekt aus der Projektreferenz des Lieferanten, wenn '
                  'sie eindeutig passt; sonst bleibt ein Rest zum Verteilen.',
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Im Konstruktor, weil ein Queryset auf Klassenebene beim Import
        # ausgewertet würde. Abgeschlossene Vorhaben sind ausgeschlossen.
        self.fields['projekt'].queryset = Projekt.objects.filter(
            abgeschlossen=False).order_by('nummer')

        # ``forms.Select`` mit Unfolds CSS-Klassen, aus Unfold importiert,
        # damit sie bei Updates aktuell bleiben.
        self.fields['datei'].widget.attrs['accept'] = (
            '.pdf,.xml,application/pdf,text/xml')
        self.fields['projekt'].widget.attrs['class'] = AUSWAHL_KLASSEN
        mit_suche(self.fields['projekt'])

    @property
    def media(self):
        """Select2 für das Projekt; das Template bindet ``formular.media``
        ein, weil die Seite kein ModelAdmin-Media hat."""
        return super().media + suchauswahl_media()

    def clean_datei(self):
        """Lehnt zu große Dateien vor dem Parsen ab, damit pypdf und lxml
        keine 200 MB verarbeiten. Den Inhalt prüft ``erechnung.lesen``; die
        Dateiendung wird nicht ausgewertet.
        """
        datei = self.cleaned_data['datei']
        if datei.size > MAX_DATEIGROESSE:
            raise forms.ValidationError(
                f'Die Datei ist {datei.size / 1024 / 1024:.1f} MB groß. '
                f'Eine E-Rechnung hat wenige hundert Kilobyte; das hier ist '
                f'vermutlich etwas anderes.')
        return datei


@admin.register(Eingangsrechnung)
class EingangsrechnungAdmin(Kopfleiste, VersionAdminMixin,
                            unfold_admin.ModelAdmin):
    """Eingangsrechnungen erfassen und auf Vorhaben verteilen.

    Wichtigste Spalte der Liste ist der Rest: Betrag, der noch keinem
    Vorhaben zugeordnet ist.
    """

    inlines = [FremdleistungInline]
    #: Der Button steht über der Liste, weil er im Formular "Hinzufügen" über
    #: einem leeren Formular stünde, das der Upload ersetzt.
    actions_list = ['liste_erechnung']
    #: Volle Breite ohne die 1760-px-Grenze (core/css/unfold-overrides.css),
    #: weil die Tabelle breit ist. Unfolds Schalter wirkt auf Kopfzeile,
    #: Inhalt und Pagination zugleich.
    list_fullwidth = True

    list_display = ['datum', 'lieferant', 'nummer', 'betrag_anzeige',
                    'zugeordnet_anzeige', 'rest_anzeige', 'projekte_anzeige',
                    'archiv_anzeige']
    list_display_links = ['datum', 'nummer']
    # Datum als Bereichsfilter, weil Rechnungen in einem Zeitraum gesucht
    # werden.
    list_filter = [
        ('lieferant', RelatedDropdownFilter),
        ('datum', RangeDateFilter),
    ]
    list_filter_submit = True
    search_fields = ['nummer', 'lieferant__name', 'positionen__bezeichnung',
                     'positionen__projekt__nummer']
    date_hierarchy = 'datum'
    autocomplete_fields = ['lieferant']
    fieldsets = [
        (None, {'fields': ['lieferant', 'nummer', 'datum', 'betrag_netto']}),
        ('Weiteres', {'fields': ['notiz', 'archivverweis'],
                      'classes': ['collapse']}),
    ]
    #: Die Archivkennung kommt aus der Übernahme und ist schreibgeschützt;
    #: von Hand geändert verwiese die Rechnung auf ein fremdes Dokument.
    readonly_fields = ['archivverweis']

    def has_delete_permission(self, request, obj=None):
        """Nicht mit weiterberechneten Positionen (``FremdleistungFormSet``)."""
        return (super().has_delete_permission(request, obj)
                and (obj is None or not obj.positionen.filter(
                    abgerechnet_in__isnull=False).exists()))

    @admin.display(description='Dokument')
    def archivverweis(self, rechnung):
        """Link auf die eigene Datei oder das Dokument im Archiv."""
        adresse = rechnungsdokument_adresse(rechnung)
        if not adresse:
            # format_html verlangt Argumente.
            return mark_safe(
                '<span class="text-font-subtle-light '
                'dark:text-font-subtle-dark">Von Hand erfasst, kein '
                'Dokument.</span>')
        zusatz = (f', im Archiv Nr. {rechnung.archiv_id}'
                  if rechnung.archiv_id else
                  ', ans Archiv übergeben' if rechnung.archiv_aufgabe else '')
        return format_html(
            '<a href="{}" target="_blank" class="text-primary-600 '
            'dark:text-primary-500">Dokument ansehen</a>{}', adresse, zusatz)

    @admin.display(description='Dokument', ordering='datum')
    def archiv_anzeige(self, rechnung):
        """Symbol in der Liste, nur mit Dokument."""
        adresse = rechnungsdokument_adresse(rechnung)
        if not adresse:
            return ''
        return format_html(
            '<a href="{}" target="_blank" title="Dokument ansehen" '
            'class="text-primary-600 dark:text-primary-500">'
            '<span class="material-symbols-outlined text-base!">'
            'description</span></a>', adresse)

    def get_urls(self):
        return [
            path('<int:pk>/datei/',
                 self.admin_site.admin_view(self.ansicht_datei),
                 name='erfassung_eingangsrechnung_datei'),
            *super().get_urls(),
        ]

    def ansicht_datei(self, request, pk):
        """Liefert die gespeicherte E-Rechnung; ``core.medien`` gibt den
        Ordner nicht frei. Ein XML als Download, weil der Browser es ohne
        Stylesheet unleserlich anzeigt."""
        if not self.has_view_permission(request):
            raise PermissionDenied
        rechnung = get_object_or_404(Eingangsrechnung, pk=pk)
        try:
            datei = rechnung.datei.open('rb')
        except (ValueError, FileNotFoundError):
            self.message_user(request, 'Die Datei fehlt.', messages.ERROR)
            return redirect(reverse('admin:erfassung_eingangsrechnung_change',
                                    args=[pk]))
        ist_xml = rechnung.datei.name.endswith('.xml')
        return FileResponse(
            datei, as_attachment=ist_xml,
            content_type='application/xml' if ist_xml else 'application/pdf',
            filename=rechnung.datei.name.rsplit('/', 1)[-1])

    def get_queryset(self, request):
        return (super().get_queryset(request)
                .select_related('lieferant')
                .prefetch_related('positionen__projekt'))

    @admin.display(description='Betrag netto', ordering='betrag_netto')
    def betrag_anzeige(self, obj) -> str:
        return f'{geld(obj.betrag_netto)} €'

    @admin.display(description='Zugeordnet')
    def zugeordnet_anzeige(self, obj) -> str:
        return f'{geld(obj.zugeordnet)} €'

    @admin.display(description='Rest')
    def rest_anzeige(self, obj):
        """Offener Betrag, rot nur bei negativem Wert.

        Ein positiver Rest ist noch zu verteilen. Ein negativer bedeutet,
        dass mehr verteilt ist, als die Rechnung fordert, meist durch einen
        Zahlendreher.
        """
        if obj.ist_vollstaendig:
            # format_html ohne Platzhalter wirft beim Rendern der Liste einen
            # TypeError.
            return format_html(
                '<span class="text-green-600 dark:text-green-500">{}</span>',
                'vollständig')
        if obj.rest < 0:
            return format_html(
                '<span class="font-semibold text-red-600 dark:text-red-500">'
                '{} €</span>', geld(obj.rest))
        return format_html(
            '<span class="text-green-600 dark:text-green-500">{} €</span>',
            geld(obj.rest))

    @admin.display(description='Projekt')
    def projekte_anzeige(self, obj) -> str:
        nummern = [projekt.nummer for projekt in obj.projekte]
        if not nummern:
            return '—'
        if len(nummern) <= 3:
            return ', '.join(nummern)
        return f'{", ".join(nummern[:3])} … (+{len(nummern) - 3})'

    # ── E-Rechnung einlesen ──────────────────────────────────────────────

    def get_formset_kwargs(self, request, obj, inline, prefix):
        """Vorgemerkte Positionen als Initialwerte. Auch beim POST, damit eine
        Zeile ohne gewähltes Projekt als unverändert gilt und kein Fehler
        ist."""
        angaben = super().get_formset_kwargs(request, obj, inline, prefix)
        if vorgemerkt := vorgemerkte_positionen(request, obj):
            angaben['initial'] = vorgemerkt
        return angaben

    def save_formset(self, request, form, formset, change):
        """Behält die Positionen, für die noch kein Projekt gewählt ist."""
        super().save_formset(request, form, formset, change)
        if vorgemerkt := vorgemerkte_positionen(request, form.instance):
            positionen_vormerken(request, form.instance, [
                werte for werte, zeile in zip(
                    vorgemerkt, formset.extra_forms, strict=False)
                if not zeile.has_changed()])

    @unfold_action(
        description='E-Rechnung einlesen',
        icon='upload_file',
        url_path='erechnung-einlesen',
        permissions=['add'],
        variant=ActionVariant.PRIMARY,
    )
    def liste_erechnung(self, request):
        """Datei hochladen und einlesen in einem Schritt, ohne Vorschau.

        Eine Eingangsrechnung ist frei änderbar und löschbar; das Ergebnis
        zeigt die Änderungsansicht, in der danach verteilt wird. Eine
        Vorschau müsste die Datei über einen zweiten POST weitergeben.
        """
        if request.method != 'POST':
            return self._erechnung_maske(request, ERechnungForm())

        formular = ERechnungForm(request.POST, request.FILES)
        if not formular.is_valid():
            return self._erechnung_maske(request, formular)

        datei = formular.cleaned_data['datei']
        gewaehlt = formular.cleaned_data['projekt']
        try:
            rechnung, gelesen = eingangsrechnung_aus_xml(
                daten=datei.read(),
                dateiname=datei.name,
                projekt=gewaehlt,
            )
        except FachlicherFehler as fehler:
            # Auch ERechnungFehler aus erfassung/erechnung.py, der nicht von
            # ErfassungError erbt.
            self.message_user(request, str(fehler), level=messages.ERROR)
            return self._erechnung_maske(request, formular)

        self._erechnung_melden(request, rechnung, gelesen)
        if gelesen.positionen and not rechnung.positionen.exists():
            positionen_vormerken(request, rechnung, [{
                'bezeichnung': p.bezeichnung[:300],
                'menge': p.menge,
                'einheit': p.einheit,
                'einkaufspreis': p.einzelpreis,
                'einkauf_netto': p.betrag,
            } for p in gelesen.positionen])
        if gewaehlt is None:
            self._projektreferenz_melden(request, rechnung, gelesen)
        return HttpResponseRedirect(reverse(
            f'admin:{self.opts.app_label}_{self.opts.model_name}_change',
            args=[rechnung.pk]))

    def _erechnung_maske(self, request, formular):
        return render(request, 'admin/erfassung/erechnung_einlesen.html', {
            **self.admin_site.each_context(request),
            'title': 'E-Rechnung einlesen',
            'opts': self.opts,
            'formular': formular,
        })

    def _projektreferenz_melden(self, request, rechnung, gelesen) -> None:
        """Meldet die Herkunft des Projekts oder warum keines zugeordnet ist.

        Nur ohne Auswahl im Formular, weil eine Auswahl Vorrang vor der
        Projektreferenz der Rechnung hat.
        """
        referenz = gelesen.projektreferenz
        if not referenz:
            if gelesen.positionen:
                self.message_user(
                    request, 'Projekt je Position wählen und sichern.',
                    level=messages.WARNING)
            return
        erste = rechnung.positionen.select_related('projekt').first()
        if erste is not None:
            self.message_user(request, format_html(
                'Projekt {} aus der Projektreferenz der Rechnung ({}) '
                'übernommen. Stimmt es nicht, hier in den Positionen '
                'ändern.', erste.projekt, referenz,
            ), level=messages.INFO)
        else:
            self.message_user(request, format_html(
                'Die Projektreferenz der Rechnung ({}) passt zu keinem '
                'laufenden Projekt eindeutig. Projekt je Position wählen und '
                'sichern.', referenz,
            ), level=messages.WARNING)

    def _erechnung_melden(self, request, rechnung, gelesen) -> None:
        """Meldet das Ergebnis des Einlesens und warnt bei Abweichungen.

        Weicht die Positionssumme vom Kopfbetrag ab, enthält das Dokument
        einen Zu- oder Abschlag (Versand, Skonto), den das Modell nicht
        abbildet. Der Rest bleibt offen; die Warnung nennt den Grund.
        """
        zahl = len(gelesen.positionen)
        self.message_user(request, format_html(
            '{} eingelesen{}: {} {}, {} € netto.',
            rechnung.nummer,
            ' (XML aus dem PDF geholt)' if gelesen.aus_pdf else '',
            zahl, 'Position' if zahl == 1 else 'Positionen',
            geld(rechnung.betrag_netto),
        ), level=messages.SUCCESS)

        if gelesen.abgesetzt:
            self.message_user(request, format_html(
                'Die Rechnung setzt {} € brutto für Abschläge oder '
                'Anzahlungen ab. Sind sie schon als Eingangsrechnung erfasst, '
                'den Rechnungsbetrag und die Positionen darum kürzen.',
                geld(gelesen.abgesetzt),
            ), level=messages.WARNING)

        abweichung = gelesen.betrag_netto - gelesen.positionssumme
        if gelesen.positionen and abweichung:
            self.message_user(request, format_html(
                'Die Positionen ergeben {} €, der Rechnungsbetrag lautet '
                'auf {} €, eine Abweichung von {} €. Im Dokument steht '
                'vermutlich ein Zu- oder Abschlag auf Belegebene (Versand, '
                'Skonto, Rabatt). Der Rest steht so lange offen.',
                geld(gelesen.positionssumme), geld(gelesen.betrag_netto),
                geld(abweichung),
            ), level=messages.WARNING)


class FremdZustandFilter(admin.SimpleListFilter):
    """Filter nicht abrechenbar, offen, abgerechnet, mit denselben Werten wie
    der Zustandsfilter der Erfassung, damit Links aus den Akten in beiden
    Listen gleich wirken."""

    title = 'Zustand'
    parameter_name = 'zustand'

    def lookups(self, request, model_admin):
        # Aufwand gibt es nur an eigener Zeit.
        return [(z.value, z.label) for z in Zustand if z != Zustand.AUFWAND]

    def queryset(self, request, queryset):
        wert = self.value()
        if wert == Zustand.NICHT_ABRECHENBAR:
            return queryset.filter(weiterberechenbar=False)
        if wert == Zustand.OFFEN:
            return queryset.filter(weiterberechenbar=True,
                                   abgerechnet_in__isnull=True)
        if wert == Zustand.ABGERECHNET:
            return queryset.filter(weiterberechenbar=True,
                                   abgerechnet_in__isnull=False)
        return queryset


class ZuordnungFilter(admin.SimpleListFilter):
    """Zuordnung zur Auftragsposition, mit den Gründen, aus denen eine
    Abschlags- oder Schlussrechnung eine Fremdleistung übergeht
    (``services.grund_ohne_auftragspreis``). Einheiten werden wie in
    ``_einheit_passt`` über den UN/ECE-Code verglichen."""

    title = 'Zuordnung'
    parameter_name = 'zuordnung'

    OHNE, EINHEIT, ZUGEORDNET = 'ohne', 'einheit', 'zugeordnet'

    def lookups(self, request, model_admin):
        return [(self.OHNE, 'Ohne Auftragsposition'),
                (self.EINHEIT, 'Einheit passt nicht'),
                (self.ZUGEORDNET, 'Zugeordnet')]

    def queryset(self, request, queryset):
        wert = self.value()
        if wert == self.OHNE:
            return queryset.filter(auftragsposition__isnull=True)
        if wert not in (self.EINHEIT, self.ZUGEORDNET):
            return queryset
        mit_position = queryset.filter(auftragsposition__isnull=False)
        gleich = Q(einheit=F('auftragsposition__einheit'))
        if wert == self.EINHEIT:
            return mit_position.exclude(gleich)
        return mit_position.filter(gleich)


@admin.register(Fremdleistung)
class FremdleistungAdmin(MengeOhneNullen, Kopfleiste, AuftragspositionFeld,
                         GeschichteZumLesen,
                         unfold_admin.ModelAdmin):
    """Alle Fremdleistungen über alle Eingangsrechnungen, mit Angabe, was
    bereits weiterberechnet ist.
    """

    #: Volle Breite, siehe ``EingangsrechnungAdmin``.
    list_fullwidth = True

    list_display = ['datum_anzeige', 'projekt', 'eingangsrechnung_spalte',
                    'fremdschluessel', 'auftragsposition', 'bezeichnung',
                    'menge_anzeige', 'einkauf_anzeige', 'zustand_anzeige_spalte',
                    'rechnung_spalte']
    # Auch das Datum ist verlinkt, weil im Admin die erste Spalte auf den
    # Datensatz führt.
    list_display_links = ['datum_anzeige', 'bezeichnung']
    list_filter = [FremdZustandFilter, ZuordnungFilter, 'weiterberechenbar',
                   'rechnung__lieferant', ('projekt', AutocompleteSelectFilter),
                   'rechnung__datum']
    # Autocomplete-Filter senden nicht selbst ab.
    list_filter_submit = True
    search_fields = ['bezeichnung', 'fremdschluessel', 'projekt__nummer',
                     'projekt__bezeichnung', 'rechnung__nummer']
    autocomplete_fields = ['projekt', 'rechnung']
    fields = ['rechnung', 'projekt', 'auftragsposition', 'bezeichnung',
              'fremdschluessel', 'leistungsdatum', 'einheit', 'menge',
              'einkaufspreis', 'einkauf_netto', 'weiterberechenbar']
    actions = ['in_rechnung', 'position_setzen', 'ueber_fremdschluessel']

    #: Lookups der Links aus den Akten (``auswertung/zuordnung.py``), wie in
    #: der Erfassungsliste. Ohne Eintrag lehnt Django sie ab, weil kein
    #: Filter sie führt.
    VERWEISE_VON_AUSSEN = ('auftragsposition__beleg__id',
                           'auftragsposition__id', 'auftragsposition__isnull',
                           'abgerechnet_in__beleg__id', 'projekt__id')

    def lookup_allowed(self, lookup, value, request=None):
        if lookup.startswith(self.VERWEISE_VON_AUSSEN):
            return True
        return super().lookup_allowed(lookup, value, request)

    change_list_template = 'admin/erfassung/fremdleistung/change_list.html'

    def has_delete_permission(self, request, obj=None):
        """Nicht, wenn sie weiterberechnet ist (``FremdleistungFormSet``)."""
        return (super().has_delete_permission(request, obj)
                and (obj is None or obj.abgerechnet_in_id is None))

    def changelist_view(self, request, extra_context=None):
        """Summe des gefilterten Bestands zum Einkaufspreis, wie die
        Zeitsumme über der Erfassungsliste; über ``cl.queryset`` und damit
        über alle Seiten."""
        from django.db.models import Sum

        antwort = super().changelist_view(request, extra_context)
        liste = getattr(antwort, 'context_data', {}).get('cl')
        if liste is not None:
            summe = liste.queryset.aggregate(s=Sum('einkauf_netto'))['s']
            antwort.context_data['einkaufssumme'] = geld(summe or 0)
            antwort.context_data['anzahl'] = liste.result_count
        return antwort

    def formfield_for_dbfield(self, db_field, request, **kwargs):
        feld = super().formfield_for_dbfield(db_field, request, **kwargs)
        if feld is not None and db_field.name == 'menge':
            feld.widget.attrs['step'] = '1'
        return feld

    def get_queryset(self, request):
        return super().get_queryset(request).select_related(
            'projekt', 'auftragsposition__beleg', 'rechnung__lieferant',
            'abgerechnet_in__beleg')

    @admin.display(description='Datum', ordering='rechnung__datum')
    def datum_anzeige(self, obj):
        return obj.rechnung.datum

    @admin.display(description='Eingangsrechnung', ordering='rechnung__nummer')
    def eingangsrechnung_spalte(self, obj):
        """Nummer der Eingangsrechnung als Link auf sie, weil dort die
        Positionen bearbeitet werden."""
        url = reverse('admin:erfassung_eingangsrechnung_change',
                      args=[obj.rechnung_id])
        return format_html(
            '<a href="{}" class="text-primary-600 dark:text-primary-500">'
            '{}</a>', url, obj.rechnung.nummer)

    # Ohne Verkaufspreis und Spanne, weil der Verkaufspreis erst an der
    # Rechnungsposition entsteht, die oft mehrere Zeilen bündelt.
    @admin.display(description='Einkauf', ordering='einkauf_netto')
    def einkauf_anzeige(self, obj) -> str:
        return f'{geld(obj.einkauf_netto)} €'

    @admin.display(description='Zustand')
    def zustand_anzeige_spalte(self, obj):
        return obj.zustand_anzeige

    @admin.display(description='Rechnungsnummer',
                   ordering='abgerechnet_in__beleg__nummer')
    def rechnung_spalte(self, obj):
        """Ausgangsrechnung, auf der die Fremdleistung steht, als Link auf
        deren Akte, auch bei Entwürfen.

        Eigene Spalte, damit sie sortierbar ist. Verlinkt wird die Rechnung,
        weil die Position allein ("10. Montage") nicht auffindbar ist.
        """
        beleg = obj.abgerechneter_beleg
        if beleg is None:
            return ''
        text = beleg.nummer or f'Entwurf {beleg.pk}'
        url = erweiterungen.akte_url('rechnung', beleg.pk)
        if url is None:
            return text
        return format_html(
            '<a href="{}" class="text-primary-600 dark:text-primary-500">'
            '{}</a>', url, text)

    def has_abrechnen_permission(self, request):
        """``faktura.add_beleg``, weil das Übernehmen Belege in faktura
        ändert; dieselbe Bedingung wie in der Erfassungsliste."""
        return request.user.has_perm('faktura.add_beleg')

    @admin.action(description='In Rechnung übernehmen',
                  permissions=['abrechnen'])
    def in_rechnung(self, request, queryset):
        """Dieselbe Vorschau wie bei den Stunden.

        Template und Service sind gemeinsam, nur die Quelle unterscheidet
        sich. Verworfen: ein gemeinsames Mixin mit ``ErfassungszeileAdmin``,
        weil es für diesen einen Unterschied mehr Indirektion als Nutzen
        brächte.
        """
        try:
            vorschau = abrechnungsvorschau([], queryset)
        except ErfassungError as fehler:
            self.message_user(request, str(fehler), level=messages.ERROR)
            return None

        if not vorschau.fremdpositionen:
            self.message_user(
                request,
                'In der Auswahl steht nichts, was weiterberechnet werden '
                'könnte.',
                level=messages.WARNING)
            return None

        if request.POST.get('bestaetigt'):
            return self._uebernehmen(request, queryset, vorschau)

        return render(request, 'admin/erfassung/uebernehmen.html', {
            **self.admin_site.each_context(request),
            'title': 'In Rechnung übernehmen',
            'opts': self.opts,
            'vorschau': vorschau,
            'neue_ziele': NEUE_ZIELE,
            'entwuerfe': [(e, entwurfsname_von(e))
                          for e in entwuerfe_fuer(vorschau.projekt)],
            'auswahl': request.POST.getlist(ACTION_CHECKBOX_NAME),
            'aktion': 'in_rechnung',
            'select_klassen': AUSWAHL_KLASSEN,
        })

    def _uebernehmen(self, request, queryset, vorschau):
        try:
            ziel, art = ziel_aus_auswahl(request.POST.get('ziel', ''),
                                         vorschau.projekt)
        except LookupError:
            self.message_user(request, 'Die gewählte Rechnung gibt es '
                                       'nicht mehr.', messages.ERROR)
            return None

        try:
            beleg, ergebnis = in_rechnung_uebernehmen(
                zeilen=[], fremdleistungen=queryset, beleg=ziel,
                rechnungsart=art)
        except ErfassungError as fehler:
            self.message_user(request, str(fehler), level=messages.ERROR)
            return None

        self.message_user(request, format_html(
            '{} Positionen weiterberechnet: <a href="{}">{}</a>',
            len(ergebnis.fremdpositionen), _rechnungsadresse(beleg), beleg,
        ), level=messages.SUCCESS)

        if ergebnis.uebergangen:
            self.message_user(request, format_html(
                '{} Positionen wurden übergangen: {}',
                len(ergebnis.uebergangen),
                ', '.join(sorted({grund for _, grund in ergebnis.uebergangen})),
            ), level=messages.WARNING)
        return None

    @admin.action(description='Auftragsposition setzen',
                  permissions=['change'])
    def position_setzen(self, request, queryset):
        """Zwischenseite mit den Positionen der festgeschriebenen Aufträge
        des Projekts; ``services.auftragsposition_setzen`` prüft und
        schreibt. Nur für eine Auswahl aus einem Projekt, weil die
        Positionen zu einem Projekt gehören."""
        projekte = list(Projekt.objects.filter(
            pk__in=queryset.values('projekt')))
        if len(projekte) != 1:
            self.message_user(
                request, 'Bitte Fremdleistungen genau eines Projekts '
                         'auswählen (Filter Projekt).',
                level=messages.WARNING)
            return None
        (projekt,) = projekte

        if request.POST.get('bestaetigt'):
            formular = AuftragspositionSetzenForm(request.POST,
                                                  projekt=projekt)
            if formular.is_valid():
                try:
                    befund = auftragsposition_setzen(
                        queryset, formular.cleaned_data['auftragsposition'])
                except ErfassungError as fehler:
                    self.message_user(request, str(fehler),
                                      level=messages.ERROR)
                    return None
                self._zuordnung_melden(request, befund)
                return None
        else:
            formular = AuftragspositionSetzenForm(projekt=projekt)

        return render(request, 'admin/erfassung/auftragsposition_setzen.html', {
            **self.admin_site.each_context(request),
            'title': 'Auftragsposition setzen',
            'opts': self.opts,
            'projekt': projekt,
            'anzahl': queryset.count(),
            'gesperrt': queryset.filter(abgerechnet_in__isnull=False).count(),
            'form': formular,
            'auswahl': request.POST.getlist(ACTION_CHECKBOX_NAME),
            'aktion': 'position_setzen',
        })

    @admin.action(description='Über Fremdschlüssel zuordnen',
                  permissions=['change'])
    def ueber_fremdschluessel(self, request, queryset):
        """Setzt an Fremdleistungen ohne Position die eindeutige Position
        zum Fremdschlüssel (``services.ueber_fremdschluessel_zuordnen``).
        Vorhandene Positionen bleiben."""
        self._zuordnung_melden(request,
                               ueber_fremdschluessel_zuordnen(queryset))

    def _zuordnung_melden(self, request, befund: Zuordnungsbefund) -> None:
        self.message_user(
            request, f'{_fremdleistungen(befund.geaendert)} zugeordnet.',
            level=messages.SUCCESS if befund.geaendert else messages.INFO)
        if befund.gesperrt:
            self.message_user(
                request, f'{_fremdleistungen(befund.gesperrt)} stehen auf '
                         f'einer Rechnung oder einem Entwurf und wurden nicht '
                         f'geändert.', level=messages.WARNING)
        if befund.ohne_treffer:
            self.message_user(
                request, f'{_fremdleistungen(befund.ohne_treffer)} ohne '
                         f'eindeutige Auftragsposition zum Fremdschlüssel. '
                         f'Bitte über „Auftragsposition setzen“ zuordnen.',
                level=messages.WARNING)


def _fremdleistungen(anzahl: int) -> str:
    return '1 Fremdleistung' if anzahl == 1 else f'{anzahl} Fremdleistungen'


class AuftragspositionSetzenForm(forms.Form):
    """Auswahl einer Auftragsposition des Projekts; leer entfernt die
    Zuordnung."""

    auftragsposition = AuftragspositionsAuswahl(
        queryset=Belegposition.objects.none(), required=False,
        label='Auftragsposition', empty_label='Keine (Zuordnung entfernen)',
        widget=UnfoldAdminSelectWidget)

    def __init__(self, *args, projekt, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['auftragsposition'].queryset = (
            zuordenbare_positionen(projekt)
            .select_related('beleg__projekt')
            .order_by('beleg__nummer', 'sortierung'))


@admin.register(Kostensatz)
class KostensatzAdmin(Kopfleiste, unfold_admin.ModelAdmin):
    """Kostensätze je Person mit Gültigkeitsbeginn; neuester Satz oben."""

    list_display = ['person', 'gueltig_ab', 'satz_anzeige', 'notiz']
    list_display_links = ['person', 'gueltig_ab']
    list_filter = [('benutzer', PersonenFilter)]
    ordering = ['benutzer', '-gueltig_ab']
    date_hierarchy = 'gueltig_ab'

    def get_queryset(self, request):
        return super().get_queryset(request).select_related('benutzer')

    @admin.display(description='Person', ordering='benutzer__last_name')
    def person(self, obj) -> str:
        return personenname(obj.benutzer)

    @admin.display(description='Kostensatz', ordering='satz')
    def satz_anzeige(self, obj) -> str:
        return f'{geld(obj.satz)} €/Std'
