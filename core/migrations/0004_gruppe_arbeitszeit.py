"""Gruppe ``paper-werk-arbeitszeit`` anlegen.

Wie in 0002 hier und nicht erst in ``arbeitszeit_rechte``, weil die Anmeldung
eine Rolle ohne Gruppe abweist. Die Rechte setzt ``arbeitszeit_rechte``.
"""

from django.db import migrations

NAME = 'paper-werk-arbeitszeit'


def anlegen(apps, schema_editor):
    apps.get_model('auth', 'Group').objects.get_or_create(name=NAME)


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0003_ereignisregel'),
    ]

    operations = [
        migrations.RunPython(anlegen, migrations.RunPython.noop),
    ]
