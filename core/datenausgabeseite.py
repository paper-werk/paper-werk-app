"""Seite „Datenausgabe“ unter Verwaltung, nur für Administratoren.

Eine Ausgabe enthält alle Daten der gewählten Bereiche, auch Einkaufspreise
und Arbeitszeiten; ein eigenes Recht müsste dieselbe Tragweite haben.
"""

import tempfile

from django import forms
from django.contrib.admin.models import CHANGE, LogEntry
from django.contrib.humanize.templatetags.humanize import intcomma
from django.core.exceptions import PermissionDenied
from django.http import FileResponse
from django.shortcuts import render
from django.template.defaultfilters import filesizeformat
from unfold.widgets import (
    UnfoldAdminCheckboxSelectMultipleWidget,
    UnfoldAdminSingleDateWidget,
    UnfoldBooleanWidget,
)

from . import datenausgabe as ausgabe

#: Grenzen im Browser. Der Arbeitsprozess von gunicorn bricht eine Antwort
#: nach 30 s ab, einschließlich der Übertragung; gemessen sind rund 5.000
#: Zeilen je Sekunde.
HOECHSTGROESSE = 100 * 1024 * 1024
HOECHSTZEILEN = 50_000

#: Bis zu dieser Größe liegt die Ausgabe im Arbeitsspeicher.
IM_SPEICHER = 10 * 1024 * 1024


class DatenausgabeForm(forms.Form):
    von = forms.DateField(label='Von', required=False,
                          widget=UnfoldAdminSingleDateWidget)
    bis = forms.DateField(label='Bis', required=False,
                          widget=UnfoldAdminSingleDateWidget)
    bereiche = forms.MultipleChoiceField(
        label='Bereiche', widget=UnfoldAdminCheckboxSelectMultipleWidget)
    dokumente = forms.BooleanField(
        label='Mit Dokumenten (PDF und XML)', required=False, initial=True,
        widget=UnfoldBooleanWidget)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        wahl = [(b.schluessel, b.titel) for b in ausgabe.bereiche()]
        self.fields['bereiche'].choices = wahl
        self.fields['bereiche'].initial = [s for s, _ in wahl]

    def clean(self):
        daten = super().clean()
        von, bis = daten.get('von'), daten.get('bis')
        if von and bis and von > bis:
            self.add_error('bis', 'Liegt vor „Von“.')
        if self.errors:
            return daten
        self.auswahl = ausgabe.Auswahl(
            von=von, bis=bis, labels=tuple(daten['bereiche']),
            dokumente=daten['dokumente'])
        umfang = ausgabe.umfang(self.auswahl)
        if (umfang.groesse > HOECHSTGROESSE
                or umfang.zeilen > HOECHSTZEILEN):
            raise forms.ValidationError(
                f'Zu groß für den Browser: {intcomma(umfang.zeilen)} Zeilen, '
                f'{filesizeformat(umfang.groesse)} Dokumente. Zeitraum '
                f'verkürzen oder „manage.py daten_ausgeben“ verwenden.')
        return daten


def datenausgabe(request):
    """Formular; ein gültiger POST lädt das ZIP herunter."""
    if not request.user.is_superuser:
        raise PermissionDenied

    formular = DatenausgabeForm(request.POST or None)
    if request.method == 'POST' and formular.is_valid():
        ziel = tempfile.SpooledTemporaryFile(max_size=IM_SPEICHER)
        bericht = ausgabe.ausgeben(ziel, formular.auswahl)
        ziel.seek(0)
        name = ausgabe.dateiname(formular.auswahl)
        LogEntry.objects.log_actions(
            request.user.pk, [request.user], CHANGE,
            change_message=f'Daten ausgegeben: {name}, {bericht.zeilen} '
                           f'Zeilen, {bericht.dokumente} Dokumente')
        return FileResponse(ziel, as_attachment=True, filename=name,
                            content_type='application/zip')

    from django.contrib import admin

    return render(request, 'core/datenausgabe/seite.html', {
        **admin.site.each_context(request),
        'title': 'Datenausgabe',
        'hilfe_anker': 'datenausgabe',
        'form': formular,

    })
