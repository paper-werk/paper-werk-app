"""Formulare der Kalkulation und ihrer Vorlagen: Kopf mit Zuschlägen und
Zeilen mit Rechenansatz und Katalogsuche.

Dieselben Formulare rechnen beim Sichern und im Endpunkt für die Beträge
während der Eingabe (``admin.kalkulation``).
"""

from decimal import Decimal

from django import forms
from django.core.exceptions import ValidationError
from django.urls import reverse
from unfold.widgets import (
    UnfoldAdminSelectWidget,
    UnfoldAdminTextareaWidget,
    UnfoldAdminTextInputWidget,
)

from core.rechenansatz import AnsatzFehler, auswerten, ist_rechnung

from . import formate, services
from .forms import (
    KatalogsucheWidget,
    MengeWidget,
    ProzentWidget,
    einheit_aus_dem_katalog_zulassen,
    einheit_auswahl_eingrenzen,
    widget_am_eingabefeld,
)
from .models import (
    Abschnitt,
    Bezug,
    Kalkulationsvorlage,
    Katalogposition,
    Positionskalkulation,
)
from .models.einheit import STUNDE


class AnsatzField(forms.Field):
    """Zahl oder Rechenansatz; ``clean`` liefert das Ergebnis.

    Das Feld zeigt das Ergebnis. Der Text der Rechnung steht im Hidden Input
    ``<name>_ansatz``, den kalkulation.js beim Bearbeiten einsetzt.
    """

    def __init__(self, *, stellen: int, mindestens: int = 0, **kwargs):
        self.stellen = stellen
        self.mindestens = mindestens
        kwargs.setdefault('widget', UnfoldAdminTextInputWidget(attrs={
            'data-ansatz': '', 'autocomplete': 'off'}))
        super().__init__(**kwargs)

    def anzeige(self, wert) -> str:
        return ('' if wert is None
                else formate.ansatz(wert, mindestens=self.mindestens))

    def prepare_value(self, value):
        return self.anzeige(value) if isinstance(value, Decimal) else value

    def to_python(self, value):
        if value in self.empty_values or not str(value).strip():
            return None
        try:
            return auswerten(str(value), self.stellen)
        except AnsatzFehler as fehler:
            raise ValidationError(str(fehler)) from fehler

    def has_changed(self, initial, data):
        # Eine Rechnung mit unverändertem Ergebnis ist eine Änderung, weil
        # ihr Text gespeichert wird.
        return ist_rechnung(data or '') or super().has_changed(initial, data)


class KalkulationszeileForm(forms.ModelForm):
    """Zeile einer Kalkulation oder Vorlage. ``abschnitt`` kommt vom Formset."""

    katalog = forms.ModelChoiceField(
        queryset=Katalogposition.objects.all(), required=False,
        label='Aus dem Katalog', widget=KatalogsucheWidget)
    menge = AnsatzField(label='Menge', stellen=6)
    preis = AnsatzField(label='Preis netto', stellen=4, mindestens=2,
                        required=False)

    #: Felder aus dem Katalog (``services.zeile_aus_katalog``), solange der
    #: Benutzer sie nicht geändert hat.
    KATALOGFELDER = ('bezeichnung', 'einheit', 'preis', 'zuschlag')

    class Meta:
        fields = '__all__'  # noqa: DJ007  (die Auswahl trifft das Inline)
        widgets = {
            'menge_ansatz': forms.HiddenInput,
            'preis_ansatz': forms.HiddenInput,
            'verschnitt': ProzentWidget,
            'zuschlag': ProzentWidget,
            'bemerkung': UnfoldAdminTextInputWidget(attrs={
                'placeholder': 'Bemerkung'}),
        }

    def __init__(self, *args, abschnitt: str, je_einheit: str = '', **kwargs):
        super().__init__(*args, **kwargs)
        self.instance.abschnitt = abschnitt
        if 'bezeichnung' not in self.fields:
            # Leseansicht am festgeschriebenen Beleg.
            return
        suche = widget_am_eingabefeld(self.fields['katalog'])
        suche.attrs['data-katalog-suche'] = reverse(
            'admin:faktura_katalogposition_suche')
        suche.attrs['data-katalog-mit-preis'] = ''
        suche.attrs['data-katalog-einkauf'] = ''
        # Verlangt wird sie in clean(), nach der Übernahme aus dem Katalog.
        self.fields['bezeichnung'].required = False
        if 'verschnitt' in self.fields:
            self.fields['verschnitt'].required = False
        einheit_auswahl_eingrenzen(self)
        einheit_aus_dem_katalog_zulassen(self)
        if je_einheit:
            self.fields['bezug'].choices = [
                (Bezug.EINHEIT.value, je_einheit),
                (Bezug.GESAMT.value, Bezug.GESAMT.label)]
        if self.instance.pk is None:
            self.fields['bezug'].initial = Bezug.vorgabe(abschnitt)
            if abschnitt == Abschnitt.LOHN:
                self.fields['einheit'].initial = STUNDE

    def has_changed(self):
        """Das Verschieben nummeriert auch leere neue Zeilen; sie bleiben
        leer."""
        if self.instance.pk is None:
            return any(name != 'reihenfolge' for name in self.changed_data)
        return super().has_changed()

    def clean(self):
        daten = super().clean()
        katalog = daten.get('katalog')
        if katalog:
            self.instance.katalogposition = katalog
            werte = services.zeile_aus_katalog(katalog,
                                               self.instance.abschnitt)
            for name in self.KATALOGFELDER:
                if name not in self.changed_data:
                    daten[name] = werte[name]
        if 'verschnitt' in self.fields and daten.get('verschnitt') is None:
            daten['verschnitt'] = Decimal('0')
        for name in ('bezeichnung', 'preis'):
            if name not in self.errors and daten.get(name) in (None, ''):
                self.add_error(name, 'Angeben oder aus dem Katalog wählen.')
        for name in ('menge', 'preis'):
            daten[f'{name}_ansatz'] = self._ansatz(name, daten)
        return daten

    def _ansatz(self, name: str, daten: dict) -> str:
        """Zu speichernder Text der Rechnung. Er ergibt immer den
        gespeicherten Wert; ohne Rechnung ist er leer.

        Steht im Feld eine Zahl, gilt die Rechnung aus dem Hidden Input
        weiter, solange sie diese Zahl ergibt.
        """
        text = (self.data.get(self.add_prefix(name)) or '').strip()
        if ist_rechnung(text):
            return text
        text = (daten.get(f'{name}_ansatz') or '').strip()
        try:
            if text and auswerten(
                    text, self.fields[name].stellen) == daten.get(name):
                return text
        except AnsatzFehler:
            pass
        return ''


class KalkulationszeilenFormSet(forms.BaseInlineFormSet):
    """Zeilen eines Abschnitts. Neue Zeilen stehen hinter den vorhandenen.

    ``je_einheit`` beschriftet den Bezug mit der Einheit der Position, „je
    Stk“ statt „je Einheit“.
    """

    abschnitt = ''

    def __init__(self, *args, je_einheit: str = '', **kwargs):
        self.je_einheit = je_einheit
        super().__init__(*args, **kwargs)
        self._angefuegt = 0

    @classmethod
    def get_default_prefix(cls):
        return cls.abschnitt

    def get_form_kwargs(self, index):
        return {**super().get_form_kwargs(index),
                'abschnitt': self.abschnitt, 'je_einheit': self.je_einheit}

    def save_new(self, form, commit=True):
        self._angefuegt += 1
        form.instance.reihenfolge = self._angefuegt + max(
            (f.instance.reihenfolge for f in self.initial_forms), default=-1)
        return super().save_new(form, commit)


class KalkulationsvorlageForm(forms.ModelForm):

    class Meta:
        model = Kalkulationsvorlage
        fields = ('name', 'einheit', *services.ZUSCHLAGSFELDER, 'notiz')
        widgets = {
            **dict.fromkeys(services.ZUSCHLAGSFELDER, ProzentWidget),
            'notiz': UnfoldAdminTextareaWidget(attrs={'rows': 2}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        einheit_auswahl_eingrenzen(self)


class VorlageField(forms.ModelChoiceField):

    def label_from_instance(self, obj):
        einheit = obj.einheit_anzeige
        return f'{obj.name} (je {einheit})' if einheit else obj.name


class PositionskalkulationForm(forms.ModelForm):
    """Kalkulierte Menge und Zuschläge. ``vorlage`` nur an einer Kalkulation
    ohne Zeilen, wenn es Vorlagen gibt."""

    vorlage = VorlageField(
        label='Vorlage', queryset=Kalkulationsvorlage.objects.all(),
        required=False, empty_label='ohne Vorlage',
        widget=UnfoldAdminSelectWidget(attrs={'data-vorlage': ''}))

    class Meta:
        model = Positionskalkulation
        fields = ('menge', *services.ZUSCHLAGSFELDER)
        widgets = {
            'menge': MengeWidget,
            **dict.fromkeys(services.ZUSCHLAGSFELDER, ProzentWidget),
        }
