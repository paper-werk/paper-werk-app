"""„Entfallen am“ heißt „Ausgeblendet ab“."""

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('faktura', '0077_preislisten'),
    ]

    operations = [
        migrations.RenameField('katalogposition', 'entfallen_am',
                               'ausgeblendet_am'),
        migrations.AlterField(
            model_name='katalogposition',
            name='ausgeblendet_am',
            field=models.DateField(
                blank=True, null=True, verbose_name='Ausgeblendet ab',
                help_text='Ab diesem Datum nicht mehr auswählbar.'),
        ),
    ]
