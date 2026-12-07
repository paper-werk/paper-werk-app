"""Seite „Arbeitstage“: Tabelle, ein Klick öffnet das Formular.

Ohne ``RECHT_ALLE`` sieht und erfasst jede Person nur ihre eigenen Tage;
das Feld Person fehlt dann im Formular und lässt sich auch per POST nicht
setzen. Tage in einem abgeschlossenen Monat und erzeugte Tage öffnen
schreibgeschützt; ein neuer Tag in einem abgeschlossenen Monat scheitert an
``Arbeitstag.clean``.
"""

from datetime import timedelta
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from django.contrib import admin
from django.db.models import Sum
from django.utils.html import format_html
from django.utils.text import Truncator
from unfold import admin as unfold_admin

from core.adminhilfen import GeschichteZumLesen, Kopfleiste, Suchauswahl
from core.optimistic_locking import VersionAdminMixin
from erfassung.admin.formular import UhrzeitWidget
from erfassung.admin.gemeinsam import (
    PersonenAuswahl,
    PersonenFilter,
    ZeitraumFilter,
)
from erfassung.formate import dauer_zeigen, personenname
from faktura.models import Firma

from .models import RECHT_ALLE, Arbeitstag, ist_gesperrt

WOCHENTAGE = ['Mo', 'Di', 'Mi', 'Do', 'Fr', 'Sa', 'So']

#: Vorbelegung der Pause ohne angelegte Firma, wie der Feldwert dort.
PAUSE_OHNE_FIRMA = 30


def pause_vorgabe() -> int:
    """Übliche Pause des Betriebs aus der eigenen Firma."""
    firma = Firma.aktuelle()
    return firma.pause_vorgabe_minuten if firma else PAUSE_OHNE_FIRMA


@admin.register(Arbeitstag)
class ArbeitstagAdmin(Kopfleiste, Suchauswahl, VersionAdminMixin,
                      GeschichteZumLesen, unfold_admin.ModelAdmin):
    list_display = ['tag', 'person', 'beginn', 'ende', 'pause', 'dauer',
                    'text_kurz']
    list_display_links = ['tag']
    list_filter = [ZeitraumFilter, ('benutzer', PersonenFilter)]
    date_hierarchy = 'datum'
    list_select_related = ['benutzer']
    search_fields = ['benutzer__first_name', 'benutzer__last_name',
                     'benutzer__username', 'benutzer__personalnummer']
    change_list_template = 'admin/arbeitszeit/arbeitstag/change_list.html'

    SUCHFELDER = frozenset({'benutzer'})

    # ── Sichtbarkeit ─────────────────────────────────────────────────────

    def _darf_alle(self, request) -> bool:
        return request.user.has_perm(RECHT_ALLE)

    def get_queryset(self, request):
        """Ohne ``RECHT_ALLE`` nur die eigenen Tage. Schützt auch die
        Änderungsseite bei erratener URL."""
        bestand = super().get_queryset(request)
        if self._darf_alle(request):
            return bestand
        return bestand.filter(benutzer=request.user)

    @staticmethod
    def _nur_lesen(obj) -> bool:
        """Erzeugte Tage und Tage in einem abgeschlossenen Monat."""
        return obj is not None and (obj.erzeugt or ist_gesperrt(obj.datum))

    def has_change_permission(self, request, obj=None):
        if self._nur_lesen(obj):
            return False
        return super().has_change_permission(request, obj)

    def has_delete_permission(self, request, obj=None):
        """Auch die Sammelaktion „Löschen“ fragt je Tag hier an und lehnt
        ab, sobald ein ausgewählter Tag nur zum Lesen ist."""
        if self._nur_lesen(obj):
            return False
        return super().has_delete_permission(request, obj)

    def get_list_display(self, request):
        if self._darf_alle(request):
            return self.list_display
        return [s for s in self.list_display if s != 'person']

    def get_list_filter(self, request):
        if self._darf_alle(request):
            return self.list_filter
        return [f for f in self.list_filter
                if not (isinstance(f, tuple) and f[0] == 'benutzer')]

    def get_search_fields(self, request):
        """Suche nach Personen nur, wo es mehrere gibt."""
        return self.search_fields if self._darf_alle(request) else []

    # ── Spalten ──────────────────────────────────────────────────────────

    @admin.display(description='Datum', ordering='datum')
    def tag(self, obj):
        """Mit der Marke „erzeugt“ statt einer eigenen Spalte, die ohne
        Zusatz immer leer bliebe."""
        datum = f'{WOCHENTAGE[obj.datum.weekday()]} {obj.datum:%d.%m.%Y}'
        if not obj.erzeugt:
            return datum
        return format_html(
            '{}<span class="ml-2 text-xs text-font-subtle-light '
            'dark:text-font-subtle-dark">erzeugt</span>', datum)

    @admin.display(description='Person', ordering='benutzer__last_name')
    def person(self, obj):
        return personenname(obj.benutzer)

    @admin.display(description='Pause', ordering='pause_minuten')
    def pause(self, obj):
        return dauer_zeigen(obj.pause_minuten)

    @admin.display(description='Dauer', ordering='dauer_minuten')
    def dauer(self, obj):
        """Ohne Ende leer, weil die Person noch anwesend ist."""
        return obj.dauer if obj.ende else None

    @admin.display(description='Text')
    def text_kurz(self, obj):
        return Truncator(obj.text).chars(60)

    def changelist_view(self, request, extra_context=None):
        """Summe des gefilterten Bestands über alle Seiten (R-194)."""
        antwort = super().changelist_view(request, extra_context)
        liste = getattr(antwort, 'context_data', {}).get('cl')
        if liste is not None:
            summe = liste.queryset.aggregate(s=Sum('dauer_minuten'))['s']
            antwort.context_data['zeitsumme'] = dauer_zeigen(summe or 0)
        return antwort

    # ── Formular ─────────────────────────────────────────────────────────

    def get_fields(self, request, obj=None):
        felder = ['datum', ('beginn', 'ende'), 'pause_minuten', 'text']
        if obj is not None and obj.erzeugt:
            felder.append('erzeugt')
        if self._darf_alle(request):
            # Als erstes Feld, weil beim Nachtragen eines Stundenzettels die
            # Person für alle Tage gilt.
            felder.insert(0, 'benutzer')
        return felder

    def get_form(self, request, obj=None, **kwargs):
        """Ohne Feld Person gehört ein neuer Tag dem angemeldeten Benutzer.

        Gesetzt vor der Validierung, damit ``Arbeitstag.clean`` einen
        zweiten Eintrag am selben Tag als Fehler am Feld meldet.
        """
        formular = super().get_form(request, obj, **kwargs)
        if self._darf_alle(request):
            return formular
        benutzer = request.user

        class EigenerTag(formular):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                if self.instance.benutzer_id is None:
                    self.instance.benutzer = benutzer

        return EigenerTag

    def get_readonly_fields(self, request, obj=None):
        """``erzeugt`` ist nicht editierbar und erscheint nur bei erzeugten
        Tagen, die ohnehin nur zum Lesen öffnen."""
        felder = super().get_readonly_fields(request, obj)
        if obj is not None and obj.erzeugt:
            return [*felder, 'erzeugt']
        return felder

    def get_changeform_initial_data(self, request):
        """Pause mit der üblichen Pause der Firma; Werte aus der URL
        (``response_add``) haben Vorrang."""
        return {'pause_minuten': pause_vorgabe(),
                **super().get_changeform_initial_data(request)}

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        if db_field.name == 'benutzer':
            kwargs['form_class'] = PersonenAuswahl
        return super().formfield_for_foreignkey(db_field, request, **kwargs)

    def formfield_for_dbfield(self, db_field, request, **kwargs):
        if db_field.name in ('beginn', 'ende'):
            kwargs['widget'] = UhrzeitWidget()
        feld = super().formfield_for_dbfield(db_field, request, **kwargs)
        if feld is not None and db_field.name == 'pause_minuten':
            feld.widget.attrs['step'] = '5'
        if feld is not None and db_field.name == 'text':
            feld.widget.attrs['rows'] = 2
        if feld is not None and hasattr(feld.widget, 'can_add_related'):
            for schalter in ('can_add_related', 'can_change_related',
                             'can_delete_related', 'can_view_related'):
                setattr(feld.widget, schalter, False)
        return feld

    def save_model(self, request, obj, form, change):
        if not obj.benutzer_id:
            obj.benutzer = request.user
        super().save_model(request, obj, form, change)

    def response_add(self, request, obj, post_url_continue=None):
        """„Sichern und neu hinzufügen“ belegt die nächste Maske mit derselben
        Person und dem Folgetag vor, weil beim Nachtragen eines
        Stundenzettels die Tage einer Person nacheinander folgen. Über die
        URL wie in der Erfassung."""
        antwort = super().response_add(request, obj, post_url_continue)
        if ('_addanother' not in request.POST or antwort.status_code != 302
                or not self._darf_alle(request)):
            return antwort
        adresse = urlsplit(antwort['Location'])
        parameter = dict(parse_qsl(adresse.query))
        parameter['benutzer'] = str(obj.benutzer_id)
        parameter['datum'] = f'{obj.datum + timedelta(days=1):%d.%m.%Y}'
        antwort['Location'] = urlunsplit(
            adresse._replace(query=urlencode(parameter)))
        return antwort
