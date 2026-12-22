"""Abrechnungsstand der Regiepositionen."""

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('faktura', '0078_katalogposition_ausgeblendet_am'),
    ]

    operations = [
        migrations.AddField(
            model_name='belegposition',
            name='regie_berechnet_in',
            field=models.ForeignKey(
                blank=True, editable=False, null=True,
                db_comment='Zeigt von der Position eines Regieberichts auf '
                           'die Rechnungsposition.',
                on_delete=django.db.models.deletion.SET_NULL,
                related_name='regiepositionen', to='faktura.belegposition',
                verbose_name='Berechnet in'),
        ),
        migrations.AddField(
            model_name='belegposition',
            name='nicht_berechnen',
            field=models.BooleanField(
                default=False, editable=False,
                db_comment='Nur an Positionen eines Regieberichts.',
                verbose_name='Wird nicht berechnet'),
        ),
    ]
