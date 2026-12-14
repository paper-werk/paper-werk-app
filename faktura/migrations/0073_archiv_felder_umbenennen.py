"""Archivfelder neutral benannt, weil das Archiv neben Paperless auch eine
Nextcloud sein kann (faktura/archiv/). Umbenennung der Spalten, die Daten
bleiben erhalten."""

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('faktura', '0072_firma_terminal_pin_entfernen'),
    ]

    operations = [
        migrations.RenameField('beleg', 'paperless_id', 'archiv_id'),
        migrations.RenameField('beleg', 'paperless_task_id', 'archiv_aufgabe'),
        migrations.RenameField('belegfassung', 'paperless_id', 'archiv_id'),
        migrations.AlterField(
            model_name='beleg',
            name='archiv_id',
            field=models.PositiveIntegerField(
                blank=True, null=True, unique=True,
                help_text='Nummer des Dokuments im Archiv. Wird vom '
                          'Archivierungslauf gesetzt, nicht von Hand.',
                verbose_name='Dokument-ID im Archiv'),
        ),
    ]
