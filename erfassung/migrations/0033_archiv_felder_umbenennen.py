"""Archivfelder neutral benannt, weil das Archiv neben Paperless auch eine
Nextcloud sein kann (faktura/archiv/). Umbenennung der Spalten, die Daten
bleiben erhalten."""

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('erfassung', '0032_einheit'),
    ]

    operations = [
        migrations.RenameField('eingangsrechnung', 'paperless_id', 'archiv_id'),
        migrations.AlterField(
            model_name='eingangsrechnung',
            name='archiv_id',
            field=models.PositiveIntegerField(
                blank=True, null=True, unique=True,
                help_text='Die Nummer des Dokuments im Archiv. Wird beim '
                          'Übertrag aus dem Archiv gesetzt und bleibt sonst '
                          'leer.',
                verbose_name='Dokument im Archiv'),
        ),
    ]
