"""Recht ``arbeitszeit.terminal`` entfernen.

``AlterModelOptions`` ändert nur den Modellzustand; die Zeile in
``auth_permission`` und ihre Zuordnungen zu Gruppen und Benutzern löscht
``entfernen``.
"""

from django.db import migrations


def entfernen(apps, schema_editor):
    apps.get_model('auth', 'Permission').objects.filter(
        content_type__app_label='arbeitszeit', codename='terminal').delete()


class Migration(migrations.Migration):

    dependencies = [
        ('arbeitszeit', '0005_monatslistendokument'),
    ]

    operations = [
        migrations.AlterModelOptions(
            name='arbeitstag',
            options={'ordering': ['-datum', 'benutzer__last_name', 'benutzer__first_name'], 'permissions': [('alle_verwalten', 'Kann die Arbeitszeit aller Personen verwalten')], 'verbose_name': 'Arbeitstag', 'verbose_name_plural': 'Arbeitstage'},
        ),
        migrations.RunPython(entfernen, migrations.RunPython.noop),
    ]
