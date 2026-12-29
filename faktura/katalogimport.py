"""Import und Export des Leistungskatalogs als Tabelle.

Der Import hat zwei Formen mit eigenem Schlüssel. Mit Lieferant
(``ArtikelResource``) ist es Lieferant, Artikelnummer und
Verpackungseinheit, ohne Lieferant (``KatalogpositionResource``) die eigene
Nummer, ersatzweise die Bezeichnung. Keine der beiden ändert Positionen der
anderen.

Übernommen wird die ganze Datei oder nichts, damit alle Preise eines
Lieferanten aus derselben Liste stammen. Der Aufrufer übergibt dafür
``rollback_on_validation_errors=True`` an ``import_data``.
"""

import io
import re
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation

import openpyxl
from django.core.exceptions import ValidationError
from django.utils import timezone
from django.utils.html import format_html
from import_export import fields, resources, widgets
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter

from core import rechnen

from . import formate, preislisten
from .models import STEUERFREI, Einheit, Firma, Katalogposition, Steuersatz
from .models import einheit as einheit_tabelle
from .models import steuersatz as steuersatz_tabelle
from .models.katalog import verkaufspreis
from .preislisten import EINKAUFSPREIS_STUFE, ImportAbgelehnt
from .ressourcen import wahrheit

#: Spaltennamen älterer Dateien.
ALTE_SPALTEN = {'fremdschluessel': 'artikelnummer', 'einzelpreis': 'vk_manuell'}

#: Über diesem Anteil auszublendender Artikel hebt die Vorschau die Zahl der
#: wiedererkannten hervor, weil dann eher die falsche Datei oder der falsche
#: Lieferant gewählt ist.
VIELE_AUSGEBLENDET_AB = Decimal('0.2')


# ── Zellen ───────────────────────────────────────────────────────────────

class TextWidget(widgets.CharWidget):
    """Text ohne Leerraum am Rand. Excel liefert eine als Zahl gespeicherte
    Nummer als ``float``; 4711.0 wird ``4711``."""

    def clean(self, value, row=None, **kwargs):
        if isinstance(value, float) and value.is_integer():
            value = int(value)
        return super().clean(value, row, **kwargs).strip()


class LangtextWidget(TextWidget):
    """Leere Zelle als ``None``, die mit ``saves_null_values=False`` den
    vorhandenen Text stehen lässt."""

    def clean(self, value, row=None, **kwargs):
        return super().clean(value, row, **kwargs) or None


class NummerWidget(TextWidget):
    """Leere Zelle als NULL, weil zwei Leerstrings im Unique-Index
    kollidieren, zwei NULL nicht."""

    def clean(self, value, row=None, **kwargs):
        return super().clean(value, row, **kwargs) or None


class ZahlWidget(widgets.DecimalWidget):
    """Zahl mit Dezimalkomma oder Dezimalpunkt, kaufmännisch auf ``stufe``
    gerundet, weil Excel berechnete Werte mit bis zu 17 Stellen liefert.

    Ein Text wie „1.250“ ist mit ``tausenderpunkt`` ein Fehler: 1250 und
    1,25 sind beide möglich.
    """

    MIT_KOMMA = re.compile(r'[+-]?(\d+|\d{1,3}(\.\d{3})+),\d+')
    OHNE_KOMMA = re.compile(r'[+-]?\d+(\.\d+)?')
    MEHRDEUTIG = re.compile(r'[+-]?[1-9]\d{0,2}\.\d{3}')

    def __init__(self, stufe: Decimal, *, tausenderpunkt: bool = True):
        super().__init__()
        self.stufe = stufe
        self.tausenderpunkt = tausenderpunkt

    def clean(self, value, row=None, **kwargs):
        if self.is_empty(value):
            return None
        # Zahlen über ``str``, weil ``Decimal(0.1)`` die binäre Näherung
        # ergibt.
        zahl = self._aus_text(value) if isinstance(value, str) else str(value)
        try:
            gerundet = rechnen.auf_stufe(zahl, self.stufe)
        except InvalidOperation:
            raise ValueError(f'„{value}“ ist keine Zahl.') from None
        if not gerundet.is_finite():
            raise ValueError(f'„{value}“ ist keine Zahl.')
        return gerundet

    def _aus_text(self, value: str) -> str:
        text = re.sub(r'\s|€|EUR|%', '', value)
        if self.tausenderpunkt and self.MEHRDEUTIG.fullmatch(text):
            raise ValueError(f'„{value}“ ist mehrdeutig. Mit Dezimalkomma '
                             f'angeben.')
        if self.MIT_KOMMA.fullmatch(text):
            return text.replace('.', '').replace(',', '.')
        if self.OHNE_KOMMA.fullmatch(text):
            return text
        raise ValueError(f'„{value}“ ist keine Zahl.')

    def render(self, value, obj=None, **kwargs):
        # Der Excel-Export schreibt ``None`` sonst als Text „None“.
        return '' if value is None else super().render(value, **kwargs)


class AufschlagWidget(ZahlWidget):
    """Aufschlag in Prozent. Eine in Excel als Prozent formatierte Zelle
    enthält 0,2 für 20 %; ohne Prüfung entstünde ein Aufschlag von 0,2 %."""

    def __init__(self):
        super().__init__(Decimal('0.000001'), tausenderpunkt=False)

    def clean(self, value, row=None, **kwargs):
        if isinstance(value, float) and 0 < value < 1:
            raise ValueError('Als Prozentzahl angeben, 20 für 20 %.')
        return super().clean(value, row, **kwargs)


# ── Ergebnis ─────────────────────────────────────────────────────────────

#: Angezeigte Zeilen in Vorschau und Fehlerliste; 5.000 Zeilen ergäben 9 MB
#: HTML.
VORSCHAUZEILEN = 1000
FEHLERZEILEN = 100


#: Überschriften der Vorschau; ``True`` für rechtsbündige Zahlen.
VORSCHAU = {
    'nummer': ('Nummer', False),
    'artikelnummer': ('Artikelnummer', False),
    'verpackungseinheit': ('Verpackung', False),
    'bezeichnung': ('Bezeichnung', False),
    'langtext': ('Langtext', False),
    'einheit': ('Einheit', False),
    'listenpreis': ('Listenpreis €', True),
    'rabatt': ('Rabatt', True),
    'einkaufspreis': ('EK €', True),
    'aufschlag': ('Aufschlag', True),
    'vk_manuell': ('VK manuell €', True),
    'vk_aktuell': ('VK €', True),
    'steuersatz': ('USt.', True),
    'kontierbar': ('In der Erfassung', False),
}


@dataclass(frozen=True)
class Vorschautabelle:
    """Tabelle der Vorschau ohne Spalten, die überall leer sind."""

    #: ``(Überschrift, rechtsbündig)``
    spalten: list[tuple[str, bool]]
    #: ``(Art der Änderung, [(Wert, rechtsbündig)])``
    zeilen: list[tuple[str, list[tuple[str, bool]]]]


def vorschautabelle(namen, zeilen) -> Vorschautabelle:
    """``zeilen`` sind ``(Art, Werte)`` in der Reihenfolge von ``namen``."""
    zeilen = list(zeilen)
    belegt = [i for i in range(len(namen))
              if any(werte[i] for _, werte in zeilen)]
    rechts = {i: VORSCHAU[namen[i]][1] for i in belegt}
    return Vorschautabelle(
        spalten=[VORSCHAU[namen[i]] for i in belegt],
        zeilen=[(art, [(werte[i], rechts[i]) for i in belegt])
                for art, werte in zeilen])


def vorschau_zeilen(result) -> Vorschautabelle:
    """Geänderte Zeilen vor neuen und unveränderten, sonst wie in der Datei,
    damit die Begrenzung zuletzt Änderungen trifft."""
    rang = {'update': 0, 'new': 1}
    zeilen = sorted(result.valid_rows(),
                    key=lambda z: rang.get(z.import_type, 2))[:VORSCHAUZEILEN]
    return vorschautabelle(result.diff_headers,
                           ((z.import_type, z.diff) for z in zeilen))


@dataclass
class Rabattgruppe:
    """Rabatt, mit dem aus Listenpreisen Einkaufspreise wurden."""

    name: str
    #: ``None`` ohne hinterlegten Rabatt; es gilt der Listenpreis.
    rabatt: Decimal | None
    artikel: int = 0


@dataclass
class Uebersicht:
    """Zahlen über der Vorschau und in der Meldung nach dem Import."""

    neu: int = 0
    geaendert: int = 0
    unveraendert: int = 0
    wieder_eingeblendet: int = 0
    #: Auswählbare Artikel des Lieferanten vor dem Import; ``None`` ohne
    #: Lieferant.
    bisher: int | None = None
    wiedererkannt: int = 0
    #: Zeilen, die in der Datei vollständig gleich noch einmal stehen.
    wiederholt: int = 0
    #: Zeilen mit Einkaufspreis 0, in Preislisten oft „auf Anfrage“.
    preis_null: int = 0
    ausgeblendet: list[Katalogposition] = field(default_factory=list)
    #: Auszublendende Artikel in den Spalten der Vorschau, die Notiz als Art;
    #: höchstens ``VORSCHAUZEILEN``.
    ausgeblendet_werte: Vorschautabelle | None = None
    #: Anzeigetexte der Einheiten, die der Import zur Auswahl stellt.
    einheiten: list[str] = field(default_factory=list)
    #: Name des Preislistenformats; leer bei den Spalten der Vorlage.
    format: str = ''
    gueltig_ab: date | None = None
    gueltig_bis: date | None = None
    #: Rabattgruppen der Zeilen mit Listenpreis, nach Name.
    rabattgruppen: dict[str, Rabattgruppe] = field(default_factory=dict)

    @property
    def noch_nicht_gueltig(self) -> bool:
        return bool(self.gueltig_ab) and self.gueltig_ab > timezone.localdate()

    @property
    def abgelaufen(self) -> bool:
        return (bool(self.gueltig_bis)
                and self.gueltig_bis < timezone.localdate())

    @property
    def mit_rabatt(self) -> list[Rabattgruppe]:
        return [g for _, g in sorted(self.rabattgruppen.items())
                if g.rabatt is not None]

    @property
    def ohne_rabatt(self) -> list[Rabattgruppe]:
        return [g for _, g in sorted(self.rabattgruppen.items())
                if g.rabatt is None]

    @property
    def gruppen_ohne_rabatt(self) -> str:
        return ', '.join(g.name for g in self.ohne_rabatt if g.name)

    @property
    def artikel_ohne_rabatt(self) -> int:
        return sum(g.artikel for g in self.ohne_rabatt)

    @property
    def viele_ausgeblendet(self) -> bool:
        """Hinweis auf eine falsche Datei oder den falschen Lieferanten."""
        return bool(self.ausgeblendet) and (
            len(self.ausgeblendet) > VIELE_AUSGEBLENDET_AB * self.bisher)


class Preis(str):
    """Preis in voller Genauigkeit, angezeigt auf Cent. Ein Einkaufspreis hat
    bis zu vier Nachkommastellen; gemischt angezeigt stünden die Kommas nicht
    untereinander."""

    cent: str

    def __new__(cls, wert):
        text = super().__new__(cls, formate.einkaufspreis_zahl(wert))
        text.cent = formate.geld(wert) if wert is not None else ''
        return text


def _anzeige(wert: str) -> str:
    """Preis auf Cent, der genaue Wert als Tooltip."""
    if not isinstance(wert, Preis) or wert.cent == wert:
        return format_html('{}', wert)
    return format_html('<span title="{}">{}</span>', wert, wert.cent)


class Zeilenvergleich:
    """Vorschau einer Zeile: je Spalte der neue Wert, bei einer Änderung
    davor der alte durchgestrichen. Ersetzt ``Diff`` des Pakets, das
    zeichenweise vergleicht und aus zwei Preisen eine Zahl macht."""

    def __init__(self, resource, instance, new):
        self.neu = new
        self.vorher = resource.vorschau_werte(instance)
        self.nachher = self.vorher
        self.datei = {}

    def compare_with(self, resource, instance):
        self.nachher = resource.vorschau_werte(instance)
        self.datei = resource.nur_aus_der_datei()
        self.namen = resource.VORSCHAUSPALTEN

    def as_html(self) -> list[str]:
        zellen = []
        for alt, neu in zip(self.vorher, self.nachher, strict=True):
            if self.neu or alt == neu:
                zellen.append(_anzeige(neu))
                continue
            # Ändert sich nur die dritte oder vierte Stelle, genau anzeigen.
            genau = (isinstance(neu, Preis) and isinstance(alt, Preis)
                     and alt.cent == neu.cent)
            zellen.append(format_html(
                '<del class="text-red-700 dark:text-red-400">{}</del> '
                '<ins class="font-semibold no-underline text-green-700 '
                'dark:text-green-400">{}</ins>',
                str(alt) if genau else _anzeige(alt),
                str(neu) if genau else _anzeige(neu)))
        for name, wert in self.datei.items():
            zellen[self.namen.index(name)] = _anzeige(wert)
        return zellen


# ── Eigene Leistungen ────────────────────────────────────────────────────

class KatalogOhneEinkaufspreiseResource(resources.ModelResource):
    """Eigene Leistungen einlesen, den Katalog ausgeben. Ohne Spalten für
    Einkaufspreis und Aufschlag, für Benutzer ohne
    ``RECHT_EINKAUFSPREISE``."""

    MIT_EINKAUFSPREISEN = False

    #: Spalten, ohne die der Import abbricht.
    PFLICHTSPALTEN: tuple[str, ...] = ('bezeichnung',)

    #: Gelesene Spalten, zugleich die Spalten der Vorschau.
    IMPORTSPALTEN: tuple[str, ...] = (
        'nummer', 'bezeichnung', 'langtext', 'einheit', 'artikelnummer',
        'verpackungseinheit', 'vk_manuell', 'vk_aktuell', 'steuersatz',
        'kontierbar')

    #: Spalten der Vorschau.
    VORSCHAUSPALTEN: tuple[str, ...] = IMPORTSPALTEN

    nummer = fields.Field('nummer', 'nummer', NummerWidget())
    bezeichnung = fields.Field('bezeichnung', 'bezeichnung', TextWidget())
    # Eine leere Zelle lässt den Langtext stehen; die meisten Preislisten
    # haben keinen, gepflegt wird er im Katalog.
    langtext = fields.Field('langtext', 'langtext', LangtextWidget(),
                            saves_null_values=False)
    lieferant = fields.Field('lieferant__name', 'lieferant', readonly=True)
    artikelnummer = fields.Field('fremdschluessel', 'artikelnummer',
                                 TextWidget())
    verpackungseinheit = fields.Field('verpackungseinheit',
                                      'verpackungseinheit', TextWidget())
    # Eine leere Zelle lässt den manuellen VK stehen.
    vk_manuell = fields.Field('fester_preis', 'vk_manuell',
                             ZahlWidget(rechnen.CENT), saves_null_values=False)
    #: Nur Ausgabe. Als ``vk_manuell`` eingelesen machte ein Export berechnete
    #: Preise zu manuellen.
    vk_aktuell = fields.Field(None, 'vk_aktuell', ZahlWidget(rechnen.CENT),
                                readonly=True)

    class Meta:
        model = Katalogposition
        # Nur für die Spaltenprüfung des Pakets; zugeordnet wird in
        # ``get_instance``.
        import_id_fields = ('bezeichnung',)
        fields = ('nummer', 'bezeichnung', 'langtext', 'einheit', 'lieferant',
                  'artikelnummer', 'verpackungseinheit', 'vk_manuell',
                  'vk_aktuell', 'steuersatz', 'kontierbar')
        export_order = fields
        skip_unchanged = True
        report_skipped = True
        clean_model_instances = True

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.uebersicht = Uebersicht()
        self._einheiten: dict[str, str] = {}
        #: Schlüssel oder Position je Zeile, für doppelte Zeilen.
        self._gelesen: dict[object, int] = {}
        #: Zeilen der Originaldatei, wenn ein Preislistenformat sie nennt.
        self._zeilennummern: list[int] = []
        self._unveraendert: list[int] = []
        self._fehler: dict[str, str] = {}

    # ── Ausgabe ───────────────────────────────────────────────────────────

    def dehydrate_einheit(self, position) -> str:
        """Der Anzeigetext, weil die Tabelle von Menschen gelesen wird; der
        Import erkennt ihn wieder (``einheit.code_zum_text``)."""
        return position.einheit_anzeige

    def dehydrate_vk_aktuell(self, position):
        """Nach R-199 gerechnet, weil die Vorschau den Wert vor dem Speichern
        braucht."""
        return self.fields['vk_aktuell'].widget.render(_preis(position))

    def get_diff_class(self):
        return Zeilenvergleich

    def vorschau_werte(self, position) -> list[str]:
        """Werte der Importspalten, Zahlen ohne nachlaufende Nullen."""
        darstellung = {
            'einheit': lambda: position.einheit_anzeige,
            'einkaufspreis': lambda: Preis(position.einkaufspreis),
            'aufschlag': lambda: formate.prozent(position.aufschlag),
            'vk_manuell': lambda: Preis(position.fester_preis),
            'vk_aktuell': lambda: Preis(_preis(position)),
            # Nicht am Artikel gespeichert, siehe ``nur_aus_der_datei``.
            'listenpreis': str,
            'rabatt': str,
            'steuersatz': lambda: formate.prozent(position.steuersatz),
            'kontierbar': lambda: 'ja' if position.kontierbar else 'nein',
        }
        return [
            darstellung[name]() if name in darstellung
            else str(self.fields[name].get_value(position) or '')
            for name in self.VORSCHAUSPALTEN]

    def nur_aus_der_datei(self) -> dict[str, str]:
        """Werte der aktuellen Zeile, die der Katalog nicht speichert."""
        return {}

    def get_diff_headers(self):
        return list(self.VORSCHAUSPALTEN)

    # ── Datei ─────────────────────────────────────────────────────────────

    def get_import_fields(self):
        return [self.fields[name] for name in self.IMPORTSPALTEN]

    def before_import(self, dataset, **kwargs):
        try:
            self._datei_vorbereiten(dataset)
        except ImportAbgelehnt:
            # Das Paket liest die Zeilen nach einem Fehler weiter.
            dataset.wipe()
            raise
        self._bestand_laden()

    def _datei_vorbereiten(self, dataset) -> None:
        """Vereinheitlicht die Spaltennamen, entfernt Leerzeilen und prüft
        die Spalten."""
        spalten = _spaltennamen(dataset)
        for name in sorted({*self.fields, 'einkaufspreis', 'aufschlag',
                            'listenpreis', 'rabattgruppe'}):
            if spalten.count(name) > 1:
                raise ImportAbgelehnt(f'Spalte „{name}“ ist mehrfach '
                                      f'vorhanden.')
        if fehlend := self._fehlende_spalten(spalten):
            raise ImportAbgelehnt('Spalte fehlt: ' + ', '.join(fehlend))

        # Zeile 1 enthält die Spaltennamen.
        nummern = self._zeilennummern or range(2, len(dataset) + 2)
        zeilen = {}
        for nummer, werte in zip(nummern, dataset, strict=True):
            if all(_leer(wert) for wert in werte):
                continue
            # Vollständig gleiche Zeilen kommen in Preislisten vor und
            # zählen einmal.
            if zeilen.setdefault(tuple(werte), nummer) != nummer:
                self.uebersicht.wiederholt += 1
        if not zeilen:
            raise ImportAbgelehnt('Die Datei enthält keine Zeilen.')
        dataset.wipe()
        dataset.headers = spalten
        for werte in zeilen:
            dataset.append(werte)
        self._zeilennummern = list(zeilen.values())

        if not self.MIT_EINKAUFSPREISEN and any(
                not _leer(wert) for name in ('einkaufspreis', 'aufschlag')
                if name in spalten for wert in dataset[name]):
            raise ImportAbgelehnt('Die Datei enthält Einkaufspreise oder '
                                  'Aufschläge. Dafür fehlt das Recht.')

    def _fehlende_spalten(self, spalten) -> list[str]:
        return [name for name in self.PFLICHTSPALTEN if name not in spalten]

    def _bestand_laden(self) -> None:
        """Gesperrt bis zum Ende der Transaktion, damit zwei Importe
        nacheinander laufen."""
        self._nach_nummer = {}
        self._nach_bezeichnung = defaultdict(list)
        for position in (Katalogposition.objects.filter(lieferant__isnull=True)
                         .select_for_update().order_by('pk')):
            if position.nummer:
                self._nach_nummer[position.nummer] = position
            self._nach_bezeichnung[position.bezeichnung].append(position)

    # ── Zeile ─────────────────────────────────────────────────────────────

    def before_import_row(self, row, **kwargs):
        """Liest Einheit, Steuersatz und „kontierbar“ als Text."""
        self._zeile = self._zeilennummern[kwargs['row_number'] - 1]
        self._fehler = {}
        self._doppelt = False
        self._lieferant_pruefen(str(row.get('lieferant') or '').strip())
        if 'einheit' in row:
            row['einheit'] = self._einheit(row['einheit'])
        if 'steuersatz' in row:
            row['steuersatz'] = self._steuersatz(row['steuersatz'])
        if 'kontierbar' in row:
            row['kontierbar'] = wahrheit(row['kontierbar'])

    def _lieferant_pruefen(self, text: str) -> None:
        if text:
            self._fehler['lieferant'] = (
                f'Artikel von „{text}“. Beim Import den Lieferanten wählen.')

    def _einheit(self, wert) -> str:
        text = str(wert or '').strip()
        if text not in self._einheiten:
            self._einheiten[text] = einheit_tabelle.code_zum_text(text)
        code = self._einheiten[text]
        if not code:
            self._fehler['einheit'] = (
                f'Unbekannte Einheit „{text}“. Anzeige oder Code aus '
                f'„Einheiten“ eintragen.' if text else 'Einheit fehlt.')
        return code

    @staticmethod
    def _steuersatz(wert) -> str:
        """Parst "19 %", "19", "19,00" und "voll" als denselben Satz. Zahlen
        mit Komma oder Punkt (Excel verwendet das Trennzeichen des Systems);
        Wörter werden mit der Bezeichnung in ``Steuersatz`` verglichen.
        "voll" ist die Vorgabe, "frei" 0 %, leer die Vorgabe. Nicht Erkanntes
        bleibt unverändert und schlägt bei der Validierung der Zeile fehl."""
        # Ohne ``or ''``, weil die Zahl 0 in Excel 0 % bedeutet.
        text = str('' if wert is None else wert).strip().lower()
        text = text.replace('%', '').strip()
        if not text or text == 'voll':
            return steuersatz_tabelle.vorgabe()
        if text == 'frei':
            return STEUERFREI
        try:
            return steuersatz_tabelle.als_wert(text.replace(',', '.'))
        except InvalidOperation:
            pass
        treffer = Steuersatz.objects.filter(bezeichnung__iexact=text).first()
        return treffer.wert if treffer else wert

    def _text(self, spalte: str, row) -> str:
        """Zellwert wie beim Speichern, Leerstring ohne Spalte."""
        if spalte not in row:
            return ''
        return self.fields[spalte].clean(row) or ''

    def get_instance(self, instance_loader, row):
        nummer = self._text('nummer', row)
        bezeichnung = self._text('bezeichnung', row)
        if nummer:
            position = self._nach_nummer.get(nummer)
            schluessel = ('nummer', nummer)
        else:
            position = self._zur_bezeichnung(bezeichnung)
            schluessel = ('bezeichnung', bezeichnung)
        self._doppelt_pruefen(position.pk if position else schluessel,
                              nummer or bezeichnung)
        return position

    def _zur_bezeichnung(self, bezeichnung: str):
        """Positionen ohne Nummer zuerst, weil die Zeile keine nennt."""
        alle = self._nach_bezeichnung.get(bezeichnung, [])
        treffer = [p for p in alle if not p.nummer] or alle
        if len(treffer) > 1:
            self._fehler['bezeichnung'] = (
                f'„{bezeichnung}“ ist mehrfach im Katalog. Eigene Nummer '
                f'angeben.')
        return treffer[0] if treffer else None

    def _doppelt_pruefen(self, schluessel, text: str) -> None:
        zuerst = self._gelesen.setdefault(schluessel, self._zeile)
        if zuerst != self._zeile:
            self._doppelt = True
            self._fehler.setdefault(
                'bezeichnung', f'„{text}“ steht schon in Zeile {zuerst}.')

    def import_field(self, field, instance, row, **kwargs):
        # Über die Bezeichnung zugeordnet, behält die Position ihre Nummer.
        if (field.attribute == 'nummer' and instance.nummer
                and not self._text('nummer', row)):
            return
        super().import_field(field, instance, row, **kwargs)

    def import_instance(self, instance, row, **kwargs):
        """Sammelt alle Fehler der Zeile, damit die Vorschau sie zusammen
        zeigt."""
        fehler = {}
        try:
            super().import_instance(instance, row, **kwargs)
        except ValidationError as e:
            fehler = e.update_error_dict(fehler)
        if not fehler:
            self._nach_den_feldern(instance, row)
        for name, text in self._fehler.items():
            fehler[name] = [ValidationError(text)]
        if fehler:
            raise ValidationError(fehler)

    def validate_instance(self, instance, import_validation_errors=None,
                          validate_unique=True):
        # Die doppelte Zeile verletzte zusätzlich den Unique-Constraint.
        if self._doppelt:
            raise ValidationError(import_validation_errors)
        super().validate_instance(instance, import_validation_errors,
                                  validate_unique)

    def _nach_den_feldern(self, position, row) -> None:
        """Vorgabe für den Aufschlag und Prüfung des Preises. Nur in Zeilen
        mit Einkaufspreis, damit eine Datei ohne diese Spalte keine
        berechneten Preise ändert."""
        if not self.MIT_EINKAUFSPREISEN or _leer(row.get('einkaufspreis')):
            return
        if position.aufschlag is None:
            position.aufschlag = self._aufschlag_vorgabe()
        if position.einkaufspreis > 0 and _preis(position) == 0:
            self._fehler['einkaufspreis'] = (
                'Verkaufspreis wäre 0,00 €. Artikel je Packung führen.')

    def _aufschlag_vorgabe(self) -> Decimal | None:
        if not hasattr(self, '_vorgabe'):
            firma = Firma.aktuelle()
            self._vorgabe = firma.aufschlag_vorgabe if firma else None
        return self._vorgabe

    def after_import_row(self, row, row_result, **kwargs):
        if row_result.is_skip():
            self._unveraendert.append(row_result.object_id)

    # ── Abschluss ─────────────────────────────────────────────────────────

    def after_import(self, dataset, result, **kwargs):
        # Auch ohne Änderung, damit „Aktualisiert am“ die letzte Liste zeigt,
        # die den Artikel enthielt.
        Katalogposition.objects.filter(pk__in=self._unveraendert).update(
            aktualisiert_am=timezone.now())
        self.uebersicht.neu = result.totals['new']
        self.uebersicht.geaendert = result.totals['update']
        self.uebersicht.unveraendert = result.totals['skip']
        self._einheiten_zur_auswahl()
        result.uebersicht = self.uebersicht
        self._fehlerzeilen_beschriften(result)

    def _einheiten_zur_auswahl(self) -> None:
        """Stellt die Einheiten der Datei zur Auswahl, damit sie auch in frei
        geschriebenen Positionen wählbar sind. Nicht, wenn der Anzeigetext
        für einen anderen Code steht: Mit ``LM`` in der Auswahl läse der
        nächste Import „lfm“ als ``LM`` statt ``MTR``."""
        neu = [e for e in Einheit.objects.filter(
                   pk__in=self._einheiten.values(), zur_auswahl=False)
               .exclude(anzeige='')
               if einheit_tabelle.code_zum_text(e.anzeige) == e.code]
        Einheit.objects.filter(pk__in=[e.code for e in neu]).update(
            zur_auswahl=True)
        self.uebersicht.einheiten = [e.anzeige for e in neu]

    def _fehlerzeilen_beschriften(self, result) -> None:
        """Zeilennummer und Spaltenname der Datei statt Datensatznummer und
        Feldname."""
        spalten = {f.attribute: f.column_name for f in self.fields.values()
                   if f.attribute}
        for zeile in result.invalid_rows:
            zeile.number = self._zeilennummern[zeile.number - 1]
            zeile.error_dict = {spalten.get(name, name): texte
                                for name, texte in zeile.error_dict.items()}


class KatalogpositionResource(KatalogOhneEinkaufspreiseResource):
    """Eigene Leistungen einlesen, den Katalog ausgeben, mit Einkaufspreis
    und Aufschlag."""

    MIT_EINKAUFSPREISEN = True
    IMPORTSPALTEN = (
        'nummer', 'bezeichnung', 'langtext', 'einheit', 'artikelnummer',
        'verpackungseinheit', 'einkaufspreis', 'aufschlag', 'vk_manuell',
        'vk_aktuell', 'steuersatz', 'kontierbar')
    VORSCHAUSPALTEN = IMPORTSPALTEN

    # Eine leere Zelle lässt den vorhandenen Wert stehen.
    einkaufspreis = fields.Field('einkaufspreis', 'einkaufspreis',
                                 ZahlWidget(EINKAUFSPREIS_STUFE),
                                 saves_null_values=False)
    aufschlag = fields.Field('aufschlag', 'aufschlag', AufschlagWidget(),
                             saves_null_values=False)

    class Meta(KatalogOhneEinkaufspreiseResource.Meta):
        fields = ('nummer', 'bezeichnung', 'langtext', 'einheit', 'lieferant',
                  'artikelnummer', 'verpackungseinheit', 'einkaufspreis',
                  'aufschlag', 'vk_manuell', 'vk_aktuell', 'steuersatz',
                  'kontierbar')
        export_order = fields


# ── Artikel eines Lieferanten ────────────────────────────────────────────

class ArtikelResource(KatalogpositionResource):
    """Artikel eines Lieferanten einlesen.

    Eigene Nummer, Steuersatz, „In der Erfassung“ und Notizen bleiben an
    vorhandenen Artikeln unverändert. Mit ``vollstaendig`` erhalten Artikel,
    deren Schlüssel in der Datei fehlt, „Ausgeblendet ab“. Positionen des
    Lieferanten ohne Artikelnummer haben keinen Schlüssel und bleiben
    unberührt.

    Geschrieben wird gesammelt (``use_bulk``), damit 10.000 Zeilen unter dem
    Zeitlimit des Webservers bleiben. ``Katalogposition.save`` läuft dabei
    nicht.
    """

    PFLICHTSPALTEN = ('artikelnummer', 'bezeichnung', 'einheit',
                      'einkaufspreis')
    IMPORTSPALTEN = ('artikelnummer', 'verpackungseinheit', 'bezeichnung',
                     'langtext', 'einheit', 'einkaufspreis', 'aufschlag',
                     'vk_manuell', 'vk_aktuell')
    VORSCHAUSPALTEN = ('artikelnummer', 'verpackungseinheit', 'bezeichnung',
                       'langtext', 'einheit', 'listenpreis', 'rabatt',
                       'einkaufspreis', 'aufschlag', 'vk_manuell',
                       'vk_aktuell')

    class Meta(KatalogpositionResource.Meta):
        use_bulk = True
        store_instance = True

    def __init__(self, *, lieferant, vollstaendig=False,
                 ausblenden_bestaetigt=False, **kwargs):
        super().__init__(**kwargs)
        self.lieferant = lieferant
        self.vollstaendig = vollstaendig
        self.ausblenden_bestaetigt = ausblenden_bestaetigt
        self._steuersatz_vorgabe = steuersatz_tabelle.vorgabe()
        self._neu: list[tuple] = []
        self._rabatte = {r.rabattgruppe: r.rabatt
                         for r in lieferant.rabatte.all()}

    def _datei_vorbereiten(self, dataset) -> None:
        """Übersetzt die Originaldatei nach dem Format am Lieferanten. Eine
        Datei mit den Spalten der Vorlage gilt unabhängig davon."""
        if (self.lieferant.preislistenformat
                and self._fehlende_spalten(_spaltennamen(dataset))):
            name, liste = preislisten.lesen(self.lieferant.preislistenformat,
                                            dataset)
            dataset.wipe()
            dataset.headers = preislisten.SPALTEN
            for zeile in liste.zeilen:
                dataset.append([getattr(zeile, spalte)
                                for spalte in preislisten.SPALTEN])
            self._zeilennummern = [zeile.nummer for zeile in liste.zeilen]
            self.uebersicht.format = name
            self.uebersicht.gueltig_ab = liste.gueltig_ab
            self.uebersicht.gueltig_bis = liste.gueltig_bis
        super()._datei_vorbereiten(dataset)

    def _fehlende_spalten(self, spalten) -> list[str]:
        """„listenpreis“ ersetzt „einkaufspreis“."""
        fehlend = super()._fehlende_spalten(spalten)
        if 'listenpreis' in spalten and 'einkaufspreis' in fehlend:
            fehlend.remove('einkaufspreis')
        return fehlend

    def _bestand_laden(self) -> None:
        self._artikel = {
            (p.fremdschluessel, p.verpackungseinheit): p
            for p in Katalogposition.objects.filter(lieferant=self.lieferant)
            .exclude(fremdschluessel='').select_for_update().order_by('pk')}
        self._auswaehlbar = {schluessel for schluessel, p
                             in self._artikel.items() if not p.ist_ausgeblendet}

    def _lieferant_pruefen(self, text: str) -> None:
        """Maßgeblich ist die Auswahl in der Maske."""
        if text and text not in (self.lieferant.name, self.lieferant.nummer):
            self._fehler['lieferant'] = (
                f'„{text}“ ist nicht der gewählte Lieferant.')

    def before_import_row(self, row, **kwargs):
        super().before_import_row(row, **kwargs)
        self._listenangaben = {}
        if (_leer(row.get('einkaufspreis'))
                and not _leer(row.get('listenpreis'))):
            self._rabatt_abziehen(row)

    def _rabatt_abziehen(self, row) -> None:
        """Setzt den Einkaufspreis aus Listenpreis und Rabatt (R-210)."""
        try:
            listenpreis = ZahlWidget(EINKAUFSPREIS_STUFE).clean(
                row['listenpreis'])
        except ValueError as e:
            self._fehler['listenpreis'] = str(e)
            return
        gruppe = TextWidget().clean(row.get('rabattgruppe')) or ''
        rabatt = self._rabatte.get(gruppe, self._rabatte.get(''))
        self.uebersicht.rabattgruppen.setdefault(
            gruppe, Rabattgruppe(gruppe, rabatt)).artikel += 1
        row['einkaufspreis'] = preislisten.einkaufspreis(
            listenpreis, rabatt or Decimal(0))
        self._listenangaben = {
            'listenpreis': Preis(listenpreis),
            'rabatt': 'fehlt' if rabatt is None else formate.prozent(rabatt)}

    def nur_aus_der_datei(self) -> dict[str, str]:
        return self._listenangaben

    def get_instance(self, instance_loader, row):
        artikelnummer = self._text('artikelnummer', row)
        if not artikelnummer:
            self._fehler['fremdschluessel'] = 'Artikelnummer fehlt.'
            return None
        schluessel = (artikelnummer, self._text('verpackungseinheit', row))
        self._doppelt_pruefen(schluessel, ' '.join(schluessel).strip())
        return self._artikel.get(schluessel)

    def init_instance(self, row=None):
        # Nicht in der Erfassung, damit Material deren Auswahl nicht füllt.
        return Katalogposition(lieferant=self.lieferant, kontierbar=False,
                               steuersatz=self._steuersatz_vorgabe)

    def before_save_instance(self, instance, row, **kwargs):
        instance.aktualisiert_am = timezone.now()

    def bulk_update(self, using_transactions, dry_run, raise_errors,
                    batch_size=None, result=None):
        """``INSERT … ON CONFLICT`` statt ``QuerySet.bulk_update``, dessen
        ``CASE`` je Zeile und Feld bei 5.000 Zeilen 7 s statt 0,4 s
        braucht."""
        try:
            Katalogposition.objects.bulk_create(
                self.update_instances, batch_size=batch_size,
                update_conflicts=True, unique_fields=['id'],
                update_fields=self.get_bulk_update_fields())
        except Exception as e:
            self.handle_import_error(result, e, raise_errors)
        finally:
            self.update_instances.clear()

    def get_bulk_update_fields(self):
        return ['bezeichnung', 'langtext', 'einheit', 'einkaufspreis',
                'aufschlag', 'fester_preis', 'ausgeblendet_am', 'aktualisiert_am']

    def validate_instance(self, instance, import_validation_errors=None,
                          validate_unique=True):
        """Nur die Feldprüfungen ohne Datenbankabfrage, wegen der Laufzeit.
        Lieferant, Schlüssel und Einheit sind an dieser Stelle geprüft, und
        ``Katalogposition.clean`` betrifft Felder, die der Import mit
        Lieferant nicht ändert."""
        fehler = dict(import_validation_errors or {})
        try:
            instance.clean_fields(exclude={*fehler, 'lieferant', 'einheit'})
        except ValidationError as e:
            fehler = e.update_error_dict(fehler)
        if fehler:
            raise ValidationError(fehler)

    def _nach_den_feldern(self, position, row) -> None:
        if _leer(row.get('einkaufspreis')):
            if 'listenpreis' not in self._fehler:
                self._fehler['einkaufspreis'] = 'Einkaufspreis fehlt.'
            return
        super()._nach_den_feldern(position, row)
        if not position.einkaufspreis:
            self.uebersicht.preis_null += 1
        if position.ist_ausgeblendet:
            position.ausgeblendet_am = None

    def skip_row(self, instance, original, row, import_validation_errors=None):
        if original.ausgeblendet_am != instance.ausgeblendet_am:
            return False
        return super().skip_row(instance, original, row,
                                import_validation_errors)

    def after_import_row(self, row, row_result, **kwargs):
        super().after_import_row(row, row_result, **kwargs)
        if row_result.is_new():
            self._neu.append((row_result, row_result.instance))
        if row_result.is_update() and row_result.original.ist_ausgeblendet:
            self.uebersicht.wieder_eingeblendet += 1

    def after_import(self, dataset, result, **kwargs):
        super().after_import(dataset, result, **kwargs)
        if result.base_errors:
            return
        # Den Primärschlüssel vergibt erst ``bulk_create``; das Protokoll des
        # Admins braucht ihn.
        for zeile, position in self._neu:
            zeile.add_instance_info(position)
        uebersicht = self.uebersicht
        uebersicht.bisher = len(self._auswaehlbar)
        fehlend = self._auswaehlbar - set(self._gelesen)
        uebersicht.wiedererkannt = len(self._auswaehlbar) - len(fehlend)
        if not self.vollstaendig:
            return
        uebersicht.ausgeblendet = [self._artikel[s] for s in sorted(fehlend)]
        uebersicht.ausgeblendet_werte = vorschautabelle(
            self.VORSCHAUSPALTEN,
            ((p.notiz, [_anzeige(w) for w in self.vorschau_werte(p)])
             for p in uebersicht.ausgeblendet[:VORSCHAUZEILEN]))
        if (uebersicht.ausgeblendet and not self.ausblenden_bestaetigt
                and not kwargs.get('dry_run')):
            raise ImportAbgelehnt(
                f'{len(fehlend)} von {uebersicht.bisher} Artikeln würden '
                f'ausgeblendet. Ausblenden bestätigen.')
        Katalogposition.objects.filter(
            pk__in=[p.pk for p in uebersicht.ausgeblendet]).update(
            ausgeblendet_am=timezone.localdate())


def _spaltennamen(dataset) -> list[str]:
    """Kopfzeile in der Schreibweise der Vorlage."""
    namen = [re.sub(r'\s+', '_', str(kopf or '').strip().lower())
             for kopf in dataset.headers or []]
    return [ALTE_SPALTEN.get(name, name) for name in namen]


def _leer(wert) -> bool:
    return wert is None or not str(wert).strip()


def _preis(position) -> Decimal | None:
    return verkaufspreis(fester_preis=position.fester_preis,
                         einkaufspreis=position.einkaufspreis,
                         aufschlag=position.aufschlag)


# ── Vorlagen ─────────────────────────────────────────────────────────────

#: Spalte, Pflicht, Inhalt.
VORLAGE_ARTIKEL = (
    ('artikelnummer', True, 'Nummer des Lieferanten'),
    ('verpackungseinheit', False, 'Unterscheidet Artikel mit gleicher '
                                  'Nummer'),
    ('bezeichnung', True, 'Erscheint im Beleg'),
    ('langtext', False, 'Erscheint im Beleg unter der Bezeichnung'),
    ('einheit', True, 'Anzeige oder Code aus „Einheiten“, etwa „Stk“ oder „m“'),
    ('einkaufspreis', True, 'Netto je Einheit, abzüglich Rabatt. Leer, wenn '
                            '„listenpreis“ gefüllt ist'),
    ('listenpreis', False, 'Netto je Einheit, vor Rabatt. Der Rabatt steht am '
                           'Lieferanten'),
    ('rabattgruppe', False, 'Wie am Lieferanten eingetragen'),
    ('aufschlag', False, 'Prozent, 20 für 20 %. Leer: vorhandener Aufschlag, '
                         'sonst Standardaufschlag'),
    ('vk_manuell', False, 'Netto, ersetzt EK + Aufschlag. Leer: vorhandener '
                         'manueller VK bleibt'),
)
VORLAGE_EIGENE = (
    ('nummer', False, 'Eigene Nummer. Ohne Nummer wird über die Bezeichnung '
                      'zugeordnet'),
    ('bezeichnung', True, 'Erscheint im Beleg'),
    ('langtext', False, 'Erscheint im Beleg unter der Bezeichnung'),
    ('einheit', False, 'Anzeige oder Code aus „Einheiten“, etwa „Std“ oder „m²“'),
    ('vk_manuell', False, 'Verkaufspreis netto'),
    ('steuersatz', False, 'Prozent. Leer: Vorgabe'),
    ('kontierbar', False, 'ja oder nein: in der Erfassung wählbar'),
)
VORLAGEN = {'artikel': VORLAGE_ARTIKEL, 'eigene': VORLAGE_EIGENE}


def vorlage(art: str) -> bytes:
    """Leere Excel-Datei mit den Spalten des Imports. Das zweite Blatt
    beschreibt sie, gelesen wird nur das erste."""
    spalten = VORLAGEN[art]
    mappe = openpyxl.Workbook()
    blatt = mappe.active
    blatt.title = 'Import'
    blatt.freeze_panes = 'A2'
    for stelle, (name, _pflicht, _inhalt) in enumerate(spalten, 1):
        blatt.cell(1, stelle, name).font = Font(bold=True)
        spalte = blatt.column_dimensions[get_column_letter(stelle)]
        spalte.width = 40 if name in ('bezeichnung', 'langtext') else 20
        if name in ('artikelnummer', 'verpackungseinheit', 'nummer'):
            # Als Text, sonst verliert Excel führende Nullen.
            spalte.number_format = '@'

    erklaerung = mappe.create_sheet('Spalten')
    erklaerung.append(['Spalte', 'Pflicht', 'Inhalt'])
    for name, pflicht, inhalt in spalten:
        erklaerung.append([name, 'ja' if pflicht else 'nein', inhalt])
    for zelle in erklaerung[1]:
        zelle.font = Font(bold=True)
    for buchstabe, breite in (('A', 20), ('B', 10), ('C', 80)):
        erklaerung.column_dimensions[buchstabe].width = breite
    puffer = io.BytesIO()
    mappe.save(puffer)
    return puffer.getvalue()
