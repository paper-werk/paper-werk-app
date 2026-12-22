"""Import und Export als Tabelle: Kunden und Projekte.

Für vorhandene Listen (Excel, Altsystem). Ob eine Zeile neu oder vorhanden
ist, bestimmt je Tabelle ``import_id_fields``. Der Leistungskatalog steht in
``katalogimport.py``.

Belege und Fremdleistungen sind ausgenommen, weil sie an Nummernkreisen und
Festschreibung hängen. Erfasste Stunden nur als neue Zeilen, siehe
``erfassung/ressourcen.py``.
"""

from decimal import Decimal, InvalidOperation

from django.core.exceptions import ObjectDoesNotExist
from import_export import fields, resources, widgets

from .models import (
    Kontakt,
    Projekt,
)


class KommaDezimalWidget(widgets.DecimalWidget):
    """Parst "85,00" wie "85.00", für Dateien aus einer deutschen
    Tabellenkalkulation.

    Tausenderpunkte werden nur mit Dezimalkomma erkannt: "1.250,00" ist
    1250, "1.250" ist 1,25.
    """

    def clean(self, value, row=None, **kwargs):
        if isinstance(value, str) and ',' in value:
            text = value.strip().replace('.', '').replace(',', '.')
            try:
                return Decimal(text)
            except InvalidOperation:
                pass
        return super().clean(value, row, **kwargs)


class LeerIstNichtsWidget(widgets.CharWidget):
    """Leere Zelle als NULL, weil zwei Leerstrings im Unique-Index
    kollidieren, zwei NULL nicht."""

    def clean(self, value, row=None, **kwargs):
        wert = super().clean(value, row, **kwargs)
        if isinstance(wert, str):
            wert = wert.strip()
        return wert or None


class KundenWidget(widgets.ForeignKeyWidget):
    """Sucht den Kunden über seine Nummer; die Fehlermeldung enthält die
    fehlende Nummer (Django: "Kunde matching query does not exist")."""

    def clean(self, value, row=None, **kwargs):
        try:
            return super().clean(value, row, **kwargs)
        except (Kontakt.DoesNotExist, ValueError, ObjectDoesNotExist):
            raise ValueError(
                f'Kundennummer "{value}" gibt es nicht. Erst die Kunden '
                f'einlesen, dann die Projekte.'
            ) from None


def wahrheit(wert) -> bool:
    """Parst Ja/Nein wie True/False, das Format von Excel."""
    if isinstance(wert, bool):
        return wert
    return str(wert or '').strip().lower() in {
        'ja', 'j', 'true', 'wahr', '1', 'x', 'y', 'yes'}


# ── Kunden und Projekte ──────────────────────────────────────────────────
#
# Exportiert wird der Datensatz ohne Relationen. Einzige Ausnahme ist der
# Kunde eines Projekts, als Kundennummer ("K-1000"), damit die Datei wieder
# importierbar ist.


#: Flache Anschrift- und Kontaktspalten des Kundenexports; am Modell
#: Properties auf Standardadresse und Standard-Kontaktwege.
FLACHE_KUNDENSPALTEN = ('strasse', 'plz', 'ort', 'land', 'email', 'telefon')


class KontaktResource(resources.ModelResource):
    """Kundenstamm als flache Tabelle mit einer Zeile je Kunde, wie eine
    Adressliste aus Excel, obwohl das Modell vier Tabellen hat.

    Enthalten sind nur die Standardwerte (Standardadresse, Standard-E-Mail
    und -Telefon); weitere Anschriften und Personen werden im Admin
    gepflegt. Beim Import aktualisiert ``after_save_instance`` Anschrift und
    Kontaktwege: Vorhandenes wird geändert, Fehlendes angelegt, nichts
    gelöscht; eine leere Zelle bedeutet "unbekannt".

    Zuordnung über die Kundennummer; ohne Nummer vergibt ``save()`` eine.
    """

    nummer = fields.Field(
        column_name='nummer',
        attribute='nummer',
        widget=LeerIstNichtsWidget(),
    )

    # Gelesen über die Properties am Modell (``readonly``, weil sie keinen
    # Setter haben). Geschrieben in ``_stammdaten_nachziehen``.
    strasse = fields.Field(column_name='strasse', attribute='strasse', readonly=True)
    plz = fields.Field(column_name='plz', attribute='plz', readonly=True)
    ort = fields.Field(column_name='ort', attribute='ort', readonly=True)
    land = fields.Field(column_name='land', attribute='land', readonly=True)
    email = fields.Field(column_name='email', attribute='email', readonly=True)
    telefon = fields.Field(column_name='telefon', attribute='telefon', readonly=True)

    class Meta:
        model = Kontakt
        import_id_fields = ('nummer',)
        fields = ('nummer', 'name', 'strasse', 'plz', 'ort', 'land',
                  'email', 'telefon', 'ust_id', 'zahlungsziel_tage',
                  'kaeuferreferenz')
        export_order = fields
        # Ohne ``skip_unchanged``, weil eine geänderte Straße in einer
        # Kind-Tabelle steht, die django-import-export nicht vergleicht; die
        # Zeile gälte als unverändert.
        skip_unchanged = False
        report_skipped = True

    def before_import_row(self, row, **kwargs):
        """Leeres Land wird 'DE', weil BT-55 der E-Rechnung Pflicht ist."""
        if not (row.get('land') or '').strip():
            row['land'] = 'DE'

    def after_save_instance(self, instance, row, **kwargs):
        """Aktualisiert Anschrift und Kontaktwege nach dem Speichern, weil ein
        neuer Kunde vorher keinen Primärschlüssel hat. Nicht im Dry Run, den
        die Vorschau des Admins verwendet."""
        if kwargs.get('dry_run'):
            return
        _stammdaten_nachziehen(instance, row)


def _stammdaten_nachziehen(kunde, zeile) -> None:
    """Schreibt Anschrift, E-Mail und Telefon aus einer flachen Zeile:
    ändert Vorhandenes, legt Fehlendes an, löscht nichts."""
    from .models import Adresse, Adressverwendung, Kontaktart, Kontaktweg

    def wert(name: str) -> str:
        return str(zeile.get(name) or '').strip()

    strasse, plz, ort = wert('strasse'), wert('plz'), wert('ort')
    if strasse or plz or ort:
        adresse = kunde.adressen.filter(ist_standard=True).first()
        if adresse is None:
            adresse = Adresse(kontakt=kunde,
                              verwendung=Adressverwendung.RECHNUNG,
                              ist_standard=True)
        adresse.strasse = strasse or adresse.strasse
        adresse.plz = plz or adresse.plz
        adresse.ort = ort or adresse.ort
        adresse.land = wert('land') or adresse.land or 'DE'
        adresse.save()

    for spalte, art in (('email', Kontaktart.EMAIL),
                        ('telefon', Kontaktart.TELEFON)):
        neu = wert(spalte)
        if not neu:
            continue
        kontakt = kunde.kontaktwege.filter(art=art, ist_standard=True).first()
        if kontakt is None:
            kontakt = Kontaktweg(kontakt=kunde, art=art, ist_standard=True)
        kontakt.wert = neu
        kontakt.save()


class ProjektResource(resources.ModelResource):
    """Projekte als Tabelle, für die Übernahme laufender Vorhaben aus einem
    Altsystem."""

    kunde = fields.Field(
        column_name='kunde',
        attribute='kunde',
        widget=KundenWidget(Kontakt, 'nummer'),
    )

    class Meta:
        model = Projekt
        import_id_fields = ('nummer',)
        fields = ('nummer', 'bezeichnung', 'kunde', 'beschreibung',
                  'abgeschlossen', 'notiz')
        export_order = fields
        skip_unchanged = True
        report_skipped = True

    def before_import_row(self, row, **kwargs):
        """Parst Ja/Nein wie True/False, das Format von Excel."""
        if 'abgeschlossen' in row:
            row['abgeschlossen'] = wahrheit(row['abgeschlossen'])
