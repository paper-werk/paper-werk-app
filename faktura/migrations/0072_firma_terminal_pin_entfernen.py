"""Feld ``Firma.terminal_pin`` entfernen (Gegenstück zu 0070)."""

from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ('faktura', '0071_firma_datev'),
    ]

    operations = [
        migrations.RemoveField(
            model_name='firma',
            name='terminal_pin',
        ),
    ]
