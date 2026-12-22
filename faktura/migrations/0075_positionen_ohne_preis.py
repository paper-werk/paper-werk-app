"""Positionen von Belegarten ohne Preise (Lieferschein) ohne Einzelpreis und
Steuersatz.

Leert beide Spalten auch an festgeschriebenen Lieferscheinen; deren PDF
enthält keine Preise. Rückwärts erhalten die Positionen 0,00 und 0 %, die
ursprünglichen Werte sind nicht wiederherstellbar.
"""

from django.db import migrations, models

import faktura.models.steuersatz


def leeren(apps, schema_editor):
    apps.get_model('faktura', 'Belegposition').objects.filter(
        beleg__typ='lieferschein').update(einzelpreis=None, steuersatz='')


def null_setzen(apps, schema_editor):
    apps.get_model('faktura', 'Belegposition').objects.filter(
        einzelpreis__isnull=True).update(einzelpreis=0, steuersatz='0.00')


class Migration(migrations.Migration):

    dependencies = [
        ('faktura', '0074_einheiten_gebraeuchlich'),
    ]

    operations = [
        migrations.AlterField(
            model_name='belegposition',
            name='einzelpreis',
            field=models.DecimalField(
                blank=True, decimal_places=2, max_digits=12, null=True,
                verbose_name='Einzelpreis netto'),
        ),
        migrations.AlterField(
            model_name='belegposition',
            name='steuersatz',
            field=models.CharField(
                blank=True, default=faktura.models.steuersatz.vorgabe,
                max_length=5, verbose_name='Steuersatz'),
        ),
        migrations.RunPython(leeren, null_setzen),
        migrations.AddConstraint(
            model_name='belegposition',
            constraint=models.CheckConstraint(
                condition=(models.Q(einzelpreis__isnull=True, steuersatz='')
                           | (models.Q(einzelpreis__isnull=False)
                              & ~models.Q(steuersatz=''))),
                name='position_preis_mit_steuersatz',
                violation_error_message='Einzelpreis und Steuersatz sind '
                                        'beide anzugeben.'),
        ),
    ]
