"""Datei der E-Rechnung an der Eingangsrechnung; Paperless-Nummer getrennt
von der Nummer im Archiv."""

from django.conf import settings
from django.db import migrations, models


def paperless_id_fuellen(apps, schema_editor):
    """Bisher stand in ``archiv_id`` immer die Nummer aus Paperless, auch
    wenn das Archiv eine Nextcloud ist. Dort zeigte der Link auf eine fremde
    Datei; die Nummer bleibt nur in ``paperless_id``."""
    rechnungen = apps.get_model('erfassung', 'Eingangsrechnung').objects.filter(
        archiv_id__isnull=False)
    rechnungen.update(paperless_id=models.F('archiv_id'))
    if (settings.ARCHIV_SYSTEM or '').strip().lower() == 'nextcloud':
        rechnungen.update(archiv_id=None)


def archiv_id_zurueck(apps, schema_editor):
    apps.get_model('erfassung', 'Eingangsrechnung').objects.filter(
        paperless_id__isnull=False).update(archiv_id=models.F('paperless_id'))


class Migration(migrations.Migration):

    dependencies = [
        ('erfassung', '0036_fremdangebot_uebernommen_in'),
    ]

    operations = [
        migrations.AddField(
            model_name='eingangsrechnung',
            name='archiv_aufgabe',
            field=models.CharField(blank=True, default='', editable=False, max_length=64, verbose_name='Aufgabe im Archiv'),
        ),
        migrations.AddField(
            model_name='eingangsrechnung',
            name='datei',
            field=models.FileField(blank=True, editable=False, upload_to='eingangsrechnungen/%Y/%m/', verbose_name='Dokument'),
        ),
        migrations.AddField(
            model_name='eingangsrechnung',
            name='datei_sha256',
            field=models.CharField(blank=True, default='', editable=False, max_length=64, verbose_name='Prüfsumme'),
        ),
        migrations.AddField(
            model_name='eingangsrechnung',
            name='paperless_id',
            field=models.PositiveIntegerField(blank=True, editable=False, null=True, unique=True, verbose_name='Dokument in Paperless'),
        ),
        migrations.RunPython(paperless_id_fuellen, archiv_id_zurueck),
    ]
