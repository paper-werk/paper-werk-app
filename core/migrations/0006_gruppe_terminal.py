"""Gruppe ``paper-werk-terminal`` anlegen, wie 0004. Die Rechte setzt
``arbeitszeit_rechte``."""

from django.db import migrations

NAME = 'paper-werk-terminal'


def anlegen(apps, schema_editor):
    apps.get_model('auth', 'Group').objects.get_or_create(name=NAME)


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0005_user_personalnummer'),
    ]

    operations = [
        migrations.RunPython(anlegen, migrations.RunPython.noop),
    ]
