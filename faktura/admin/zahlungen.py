"""Zahlungseingänge und ihre Zuordnung auf Rechnungen.

Eigenes Modul, weil eine Zahlung kein Beleg ist: kein Nummernkreis, keine
Festschreibung, kein PDF.
"""

from decimal import Decimal

from django import forms
from django.contrib import admin, messages
from django.core.exceptions import PermissionDenied
from django.db import connection
from django.db.models import F, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import path, reverse
from django.utils.html import format_html
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.timezone import localdate
from unfold import admin as unfold_admin
from unfold.contrib.filters.admin import AutocompleteSelectFilter

from core.adminhilfen import Kopfleiste, Suchauswahl
from core.optimistic_locking import VersionAdminMixin

from .. import formate, services
from ..forms import AuszahlungForm
from ..models import (
    Beleg,
    BelegStatus,
    BelegTyp,
    Rechnungsart,
    Zahlung,
    Zahlungszuordnung,
)
from .gemeinsam import adresse_im_admin


class ZahlungszuordnungFormSet(forms.BaseInlineFormSet):
    """Verteilt höchstens den gezahlten Betrag. Im Formset, weil
    ``Zahlungszuordnung.clean`` die übrigen Zeilen desselben Formulars nicht
    kennt und beim Anlegen noch keine Zahlung hat."""

    def full_clean(self):
        # Row Lock vor der Prüfung gegen den offenen Betrag, damit zwei
        # gleichzeitige Zahlungen eine Rechnung nicht doppelt ausgleichen;
        # in fester Reihenfolge gegen Deadlocks. Der Admin speichert in einer
        # Transaktion.
        if self.is_bound and connection.in_atomic_block:
            gewaehlt = {wert for i in range(self.total_form_count())
                        if (wert := self.data.get(
                            f'{self.add_prefix(i)}-beleg', '')).isdecimal()}
            # Auch die bisherigen Rechnungen, weil das Festschreiben einer
            # Schlussrechnung ihre Abschläge sperrt.
            gewaehlt |= set(self.get_queryset().values_list('beleg', flat=True))
            list(Beleg.objects.select_for_update().filter(pk__in=gewaehlt)
                 .order_by('pk').values_list('pk', flat=True))
        for formular in self.forms:
            formular.instance.verteilung_geprueft = True
        super().full_clean()

    def clean(self):
        super().clean()
        if self.instance.betrag is None:
            return
        fest = [f'{f.instance.beleg} ist mit dieser Zahlung in {rechnung} '
                f'abgesetzt. Zuerst diese stornieren.'
                for f in self.initial_forms if self._should_delete_form(f)
                and (rechnung := f.instance.absetzung())]
        if fest:
            raise forms.ValidationError(fest)
        zeilen = [f.cleaned_data for f in self.forms
                  if getattr(f, 'cleaned_data', None)
                  and not self._should_delete_form(f)]
        # Ohne Zeilen nur an einer vorhandenen Zahlung über 0, deren
        # Zuordnung für ein Storno gelöst wird.
        if (not self.instance.betrag and (zeilen or not self.instance.pk)
                and not any(z.get('einbehalten') or z.get('skonto')
                            or z.get('kuerzung') for z in zeilen)):
            raise forms.ValidationError('Betrag der Zahlung eintragen.')
        verteilt = sum((z.get('betrag') or Decimal('0.00') for z in zeilen),
                       Decimal('0.00'))
        frei = self.instance.betrag - (self.instance.erstattet
                                       or Decimal('0.00'))
        if verteilt > frei:
            raise forms.ValidationError(
                f'Verteilt sind {formate.geld_mit_waehrung(verteilt)}, frei '
                f'sind {formate.geld_mit_waehrung(frei)}.')


class ZahlungszuordnungInline(Suchauswahl, unfold_admin.TabularInline):
    """Verteilung der Zahlung auf Rechnungen. Rechnung mit Suche, weil
    alle offenen Rechnungen zur Wahl stehen."""

    model = Zahlungszuordnung
    formset = ZahlungszuordnungFormSet
    extra = 1
    fields = ['beleg', 'betrag', 'skonto', 'kuerzung', 'einbehalten',
              'einbehalten_bis', 'notiz']
    verbose_name = 'Zuordnung'
    verbose_name_plural = 'Zuordnung Rechnungen'
    SUCHFELDER = frozenset({'beleg'})

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        """Zur Wahl stehen Rechnungen mit offenem Betrag und die bereits
        zugeordneten, weil eine ausgeglichene Rechnung nicht mehr offen ist
        und die Zeile sonst beim Speichern ungültig wäre.

        Bereits zugeordnete auch storniert, damit eine Zuordnung aus der
        Zeit vor der Sperre in ``rechnung_korrigieren`` mit ihrer Rechnung
        erscheint und sich löschen lässt (``Zahlungszuordnung.clean``).

        Kein Autocomplete, weil ``Beleg`` im Admin nicht registriert ist.
        """
        if db_field.name == 'beleg':
            offene = [p.beleg.pk for p in services.offene_posten().posten]
            # Bezahlte Abschläge, deren Sicherheitseinbehalt noch aussteht.
            offene += [b.pk for b in Beleg.objects.filter(
                rechnungsart=Rechnungsart.ABSCHLAG, einbehalt__gt=0,
                status=BelegStatus.FESTGESCHRIEBEN)
                if services.einbehalten_am_abschlag(b)]
            zahlung = request.resolver_match.kwargs.get('object_id')
            eigene = (Zahlungszuordnung.objects.filter(zahlung_id=zahlung)
                      .values_list('beleg_id', flat=True) if zahlung else [])
            kwargs['queryset'] = Beleg.objects.filter(
                Q(pk__in=offene, status=BelegStatus.FESTGESCHRIEBEN)
                | Q(pk__in=list(eigene),
                    status__in=[BelegStatus.FESTGESCHRIEBEN,
                                BelegStatus.STORNIERT]),
                typ=BelegTyp.RECHNUNG,
            ).order_by('-nummer')
        return super().formfield_for_foreignkey(db_field, request, **kwargs)


class VerteiltFilter(admin.SimpleListFilter):
    """Zahlungen mit nicht zugeordnetem Rest. In Python berechnet, weil die
    Mengen gering sind."""

    title = 'Verteilung'
    parameter_name = 'verteilung'

    def lookups(self, request, model_admin):
        return [
            ('offen', 'Noch nicht ganz verteilt'),
            ('ohne', 'Gar nicht zugeordnet'),
        ]

    def queryset(self, request, queryset):
        if not self.value():
            return queryset
        if self.value() == 'ohne':
            # Ohne ganz erstattete Zahlungen, an denen nichts zu tun ist.
            return (queryset.filter(zuordnungen__isnull=True)
                    .exclude(erstattet=F('betrag')))
        offene = [z.pk for z in queryset.prefetch_related('zuordnungen')
                  if z.rest != 0]
        return queryset.filter(pk__in=offene)


@admin.register(Zahlung)
class ZahlungAdmin(Kopfleiste, VersionAdminMixin,
                   unfold_admin.ModelAdmin):
    """Zahlungseingänge und ihre Zuordnung; wichtigste Spalte ist der
    nicht zugeordnete Rest."""

    list_display = ['datum', 'wer', 'betrag_anzeige', 'verteilt_anzeige',
                    'erstattet_anzeige', 'rest_anzeige', 'zahlungsart']
    list_display_links = ['datum', 'wer']
    # Kunde als Filter, den der Link "Alle Zahlungen dieses Kunden" aus der
    # Kundenakte verwendet.
    list_filter = [VerteiltFilter, 'zahlungsart', 'datum',
                   ('kunde', AutocompleteSelectFilter)]
    # Autocomplete-Filter senden nicht selbst ab.
    list_filter_submit = True
    search_fields = ['zahlername', 'verwendungszweck', 'referenz',
                     'kunde__name', 'kunde__nummer']
    date_hierarchy = 'datum'
    ordering = ['-datum', '-pk']
    autocomplete_fields = ['kunde']
    inlines = [ZahlungszuordnungInline]
    readonly_fields = ['erfasst_am']
    # Zwei offene Abschnitte: Betrag und Zuordnung.
    fieldsets = [
        (None, {'fields': ['datum', 'betrag', 'zahlungsart', 'erstattet']}),
        ('Zuordnung Kunde', {
            'fields': ['kunde', 'zahlername', 'verwendungszweck',
                       'referenz', 'notiz', 'erfasst_am'],
        }),
    ]

    def has_delete_permission(self, request, obj=None):
        """Nicht, solange eine Schlussrechnung einen Abschlag mit dieser
        Zahlung absetzt (``Zahlungszuordnung.absetzung``)."""
        return (super().has_delete_permission(request, obj)
                and (obj is None or not any(
                    z.absetzung() for z in obj.zuordnungen.all())))

    def delete_model(self, request, obj):
        """Row Lock und erneute Prüfung, weil eine Schlussrechnung den
        Abschlag inzwischen abgesetzt haben kann."""
        list(Beleg.objects.select_for_update()
             .filter(zahlungszuordnungen__zahlung=obj).order_by('pk')
             .values_list('pk', flat=True))
        if any(z.absetzung() for z in obj.zuordnungen.all()):
            raise PermissionDenied
        betroffen = [z.beleg for z in obj.zuordnungen.select_related('beleg')
                     if z.beleg.rechnungsart in (Rechnungsart.SCHLUSS,
                                                 Rechnungsart.TEILSCHLUSS)]
        super().delete_model(request, obj)
        for beleg in betroffen:
            if offen := services.offener_betrag(beleg):
                self.message_user(
                    request,
                    f'Auf {beleg} sind {formate.geld_mit_waehrung(offen)} '
                    f'offen. War die Zahlung die Auszahlung eines Einbehalts, '
                    f'ihn an der ersten Zahlung wieder eintragen, sonst wird '
                    f'er gemahnt.', messages.WARNING)

    def get_fieldsets(self, request, obj=None):  # type: ignore[override]
        """Beim Anlegen ohne "Erfasst am", das dann noch leer ist."""
        felder = super().get_fieldsets(request, obj)
        if obj is not None:
            return felder
        return [
            (titel, {**optionen,
                     'fields': [f for f in optionen['fields']
                                if f != 'erfasst_am']})
            for titel, optionen in felder
        ]

    def change_view(self, request, object_id, form_url='', extra_context=None):
        """Bei einem Rest der Hinweis auf gekürzte Abschläge desselben
        Kunden (``services.gekuerzte_abschlaege``): Der Rest kann der
        nachgezahlte gekürzte Teil sein."""
        zahlung = (Zahlung.objects.filter(pk=object_id).first()
                   if request.method == 'GET' else None)
        if zahlung is not None:
            for zuordnung in services.gekuerzte_abschlaege(zahlung):
                abschlag = zuordnung.beleg
                self.message_user(request, format_html(
                    '{} {} ist um {} gekürzt (<a href="{}">Zahlung vom {}</a>). '
                    'Gilt der Rest dafür: Kürzung dort auf 0 setzen, mit '
                    'Notiz, dann hier zuordnen. <a href="{}#{}" '
                    'target="_blank" rel="noopener">Mehr in der Hilfe</a>',
                    abschlag.rechnungsbezeichnung, abschlag.nummer,
                    formate.geld_mit_waehrung(zuordnung.kuerzung),
                    reverse('admin:faktura_zahlung_change',
                            args=[zuordnung.zahlung_id]),
                    f'{zuordnung.zahlung.datum:%d.%m.%Y}',
                    reverse('hilfe'), 'kuerzung-zuruecknehmen'),
                    messages.WARNING)
        return super().change_view(request, object_id, form_url,
                                   extra_context)

    def get_queryset(self, request):
        # Prefetch der Zuordnungen für die Spalten "Verteilt" und "Rest".
        return (super().get_queryset(request)
                .select_related('kunde')
                .prefetch_related('zuordnungen'))

    @admin.display(description='Zahler', ordering='zahlername')
    def wer(self, zahlung):
        return zahlung.zahlername or (zahlung.kunde.name if zahlung.kunde_id
                                      else '- unbekannt -')

    @admin.display(description='Betrag', ordering='betrag')
    def betrag_anzeige(self, zahlung):
        return formate.geld_mit_waehrung(zahlung.betrag)

    @admin.display(description='Verteilt')
    def verteilt_anzeige(self, zahlung):
        return formate.geld_mit_waehrung(zahlung.zugeordnet)

    @admin.display(description='Erstattet', ordering='erstattet')
    def erstattet_anzeige(self, zahlung):
        if zahlung.erstattet == 0:
            return '-'
        return formate.geld_mit_waehrung(zahlung.erstattet)

    @admin.display(description='Rest')
    def rest_anzeige(self, zahlung):
        """Nicht verteilter Rest, ein Strich, wenn alles verteilt ist."""
        if zahlung.rest == 0:
            return '-'
        return formate.geld_mit_waehrung(zahlung.rest)


@admin.register(Zahlungszuordnung)
class ZahlungszuordnungAdmin(Kopfleiste, unfold_admin.ModelAdmin):
    """Zuordnungen aus Sicht der Rechnung (welche Zahlung sie ausgleicht);
    gepflegt an der Zahlung."""

    list_display = ['beleg', 'zahlung', 'betrag_anzeige', 'skonto_anzeige',
                    'kuerzung_anzeige', 'einbehalten_anzeige']
    list_filter = ['zahlung__zahlungsart']
    search_fields = ['beleg__nummer', 'zahlung__zahlername',
                     'zahlung__verwendungszweck']
    # Kein Autocomplete auf den Beleg, weil ``Beleg`` nicht registriert ist
    # und der System-Check sonst fehlschlüge.

    def get_queryset(self, request):
        return (super().get_queryset(request)
                .select_related('beleg', 'zahlung'))

    def has_delete_permission(self, request, obj=None):
        """Wie an der Zahlung."""
        return (super().has_delete_permission(request, obj)
                and (obj is None or not obj.absetzung()))

    @admin.display(description='Betrag', ordering='betrag')
    def betrag_anzeige(self, zuordnung):
        return formate.geld_mit_waehrung(zuordnung.betrag)

    @admin.display(description='Skonto', ordering='skonto')
    def skonto_anzeige(self, zuordnung):
        if zuordnung.skonto == 0:
            return '-'
        return formate.geld_mit_waehrung(zuordnung.skonto)

    @admin.display(description='Gekürzt', ordering='kuerzung')
    def kuerzung_anzeige(self, zuordnung):
        if zuordnung.kuerzung == 0:
            return '-'
        return formate.geld_mit_waehrung(zuordnung.kuerzung)

    @admin.display(description='Einbehalten', ordering='einbehalten')
    def einbehalten_anzeige(self, zuordnung):
        if zuordnung.einbehalten == 0:
            return '-'
        return formate.geld_mit_waehrung(zuordnung.einbehalten)

    # -- Auszahlung eines Einbehalts ---------------------------------------

    def get_urls(self):
        return [
            path('<int:pk>/auszahlen/',
                 self.admin_site.admin_view(self.ansicht_auszahlen),
                 name='faktura_zahlungszuordnung_auszahlen'),
            *super().get_urls(),
        ]

    def ansicht_auszahlen(self, request, pk):
        """Zwischenseite „Auszahlung vermerken", vorbelegt mit dem ganzen
        Einbehalt und heute."""
        if not request.user.has_perms(['faktura.add_zahlung',
                                       'faktura.change_zahlungszuordnung']):
            raise PermissionDenied
        zuordnung = get_object_or_404(self.get_queryset(request), pk=pk)
        rechnung = zuordnung.beleg
        einbehalten = next(
            (e.betrag for e in services.einbehalte(
                belege=Beleg.objects.filter(pk=rechnung.pk))
             if e.zuordnung.pk == pk), None)
        zurueck = (request.POST.get('zurueck') or request.GET.get('zurueck')
                   or '')
        if not url_has_allowed_host_and_scheme(
                zurueck, allowed_hosts={request.get_host()},
                require_https=request.is_secure()):
            zurueck = adresse_im_admin(rechnung)
        if einbehalten is None:
            self.message_user(request, f'{rechnung}: Nichts mehr einbehalten.',
                              messages.WARNING)
            return redirect(zurueck)

        formular = AuszahlungForm(request.POST or None, initial={
            'datum': localdate(),
            'betrag': einbehalten,
            'stand': einbehalten,
            'verwendungszweck': rechnung.nummer or '',
        })
        if request.method == 'POST' and formular.is_valid():
            try:
                services.einbehalt_auszahlen(
                    zuordnung_id=zuordnung.pk,
                    datum=formular.cleaned_data['datum'],
                    betrag=formular.cleaned_data['betrag'],
                    zahlungsart=formular.cleaned_data['zahlungsart'],
                    verwendungszweck=formular.cleaned_data[
                        'verwendungszweck'],
                    stand=formular.cleaned_data['stand'])
            except services.StandVeraltet as fehler:
                self.message_user(request, str(fehler), messages.ERROR)
                return redirect(zurueck)
            except services.FakturaError as fehler:
                formular.add_error('betrag', str(fehler))
            else:
                self.message_user(
                    request, f'{rechnung}: Auszahlung vermerkt.',
                    messages.SUCCESS)
                return redirect(zurueck)

        return render(request, 'admin/faktura/einbehalt_auszahlen.html', {
            **self.admin_site.each_context(request),
            'title': 'Auszahlung vermerken',
            'zuordnung': zuordnung,
            'einbehalten': einbehalten,
            'rechnung': rechnung,
            'zurueck': zurueck,
            'form': formular,
        })
