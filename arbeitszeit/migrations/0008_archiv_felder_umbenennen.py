"""Archivfelder neutral benannt, weil das Archiv neben Paperless auch eine
Nextcloud sein kann (faktura/archiv/). Umbenennung der Spalten, die Daten
bleiben erhalten."""

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('arbeitszeit', '0007_arbeitstag_text_erzeugt'),
    ]

    operations = [
        migrations.RenameField('monatslistendokument', 'paperless_task_id',
                               'archiv_aufgabe'),
        migrations.RenameField('monatslistendokument', 'paperless_id', 'archiv_id'),
        migrations.AlterField(
            model_name='monatslistendokument',
            name='archiv_aufgabe',
            field=models.CharField(
                blank=True, max_length=64, verbose_name='Archivaufgabe',
                db_comment='Task-ID des Archivs zwischen Upload und Ergebnis '
                           '(nur Paperless).'),
        ),
    ]
