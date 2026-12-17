"""Anzeige und deutsche Bezeichnung gebräuchlicher Einheiten in bestehenden
Installationen. Neue Installationen füllt ``einheit.grundausstattung_anlegen``
nach dem ``migrate``; dann ist die Tabelle hier noch leer.
"""

import json
from pathlib import Path

from django.db import migrations, models
from django.db.models import F, Q

#: Eigene Kopie von ``einheit.GEBRAEUCHLICH``, damit spätere Änderungen dort
#: diese Migration nicht verändern.
GEBRAEUCHLICH = {
    'LM': ('lfm', 'Laufender Meter'),
    'MMT': ('mm', 'Millimeter'),
    'CMT': ('cm', 'Zentimeter'),
    'DMT': ('dm', 'Dezimeter'),
    'MMK': ('mm²', 'Quadratmillimeter'),
    'CMK': ('cm²', 'Quadratzentimeter'),
    'CMQ': ('cm³', 'Kubikzentimeter'),
    'DMQ': ('dm³', 'Kubikdezimeter'),
    'GRM': ('g', 'Gramm'),
    'DTN': ('dt', 'Dezitonne'),
    'MLT': ('ml', 'Milliliter'),
    'HLT': ('hl', 'Hektoliter'),
    'MIN': ('Min', 'Minute'),
    'E49': ('Arbeitstag', 'Arbeitstag'),
    'WEE': ('Woche', 'Woche'),
    'MON': ('Monat', 'Monat'),
    'ANN': ('Jahr', 'Jahr'),
    'H87': ('Stk', 'Stück'),
    'PR': ('Paar', 'Paar'),
    'DZN': ('Dutzend', 'Dutzend'),
    'CEN': ('100 Stk', 'Hundert Stück'),
    'MIL': ('1000 Stk', 'Tausend Stück'),
    'XRO': ('Rolle', 'Rolle'),
    'XPK': ('Paket', 'Paket'),
    'XPX': ('Palette', 'Palette'),
    'XCT': ('Karton', 'Karton'),
    'XCS': ('Kiste', 'Kiste'),
    'XBE': ('Bund', 'Bund'),
    'XSA': ('Sack', 'Sack'),
    'XBG': ('Beutel', 'Beutel'),
    'XBJ': ('Eimer', 'Eimer'),
    'XCX': ('Dose', 'Dose'),
    'XTD': ('Tube', 'Tube'),
    'KWT': ('kW', 'Kilowatt'),
    'KWH': ('kWh', 'Kilowattstunde'),
    'MWH': ('MWh', 'Megawattstunde'),
    'TKM': ('tkm', 'Tonnenkilometer'),
    'P1': ('%', 'Prozent'),
}

#: Eigene Kopie von ``einheit.BEZEICHNUNG``.
BEZEICHNUNG = {
    'C62': 'Stück',
    'HUR': 'Stunde',
    'DAY': 'Tag',
    'LS': 'Pauschale',
    'MTR': 'Meter',
    'MTK': 'Quadratmeter',
    'MTQ': 'Kubikmeter',
    'KGM': 'Kilogramm',
    'TNE': 'Tonne',
    'LTR': 'Liter',
    'KMT': 'Kilometer',
    'SET': 'Satz',
}

DATEI = (Path(__file__).resolve().parent.parent / 'daten'
         / 'einheiten_unece.json')


def vorwaerts(apps, schema_editor):
    """Setzt die Anzeige nur, wo sie leer ist oder nur den Code wiederholt
    (so beim ersten Füllen aus Positionen übernommen). ``zur_auswahl`` bleibt
    unverändert."""
    einheiten = apps.get_model('faktura', 'Einheit').objects
    with DATEI.open(encoding='utf-8') as datei:
        namen = dict(json.load(datei)['codes'])
    deutsch = BEZEICHNUNG | {
        code: name for code, (_, name) in GEBRAEUCHLICH.items()}
    for code, name in deutsch.items():
        einheiten.filter(pk=code).update(
            bezeichnung=f'{name} ({namen[code]})'[:100])
    for code, (text, _) in GEBRAEUCHLICH.items():
        einheiten.filter(Q(anzeige='') | Q(anzeige=F('code')),
                         pk=code).update(anzeige=text)


class Migration(migrations.Migration):

    dependencies = [
        ('faktura', '0073_archiv_felder_umbenennen'),
    ]

    operations = [
        migrations.AlterField(
            model_name='einheit',
            name='bezeichnung',
            field=models.CharField(
                help_text='Bezeichnung aus der Codeliste (englisch), bei '
                          'gebräuchlichen Einheiten mit deutscher Übersetzung.',
                max_length=100, verbose_name='Bezeichnung'),
        ),
        migrations.RunPython(vorwaerts, migrations.RunPython.noop),
    ]
