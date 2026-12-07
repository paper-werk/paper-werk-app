"""``User.pin`` und Gruppe ``paper-werk-terminal`` entfernen (Gegenstück zu
0006 und 0007).

Konten in der Gruppe bleiben bestehen und verlieren nur die Mitgliedschaft.
"""

from django.db import migrations

NAME = 'paper-werk-terminal'


def entfernen(apps, schema_editor):
    apps.get_model('auth', 'Group').objects.filter(name=NAME).delete()


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0007_user_pin'),
    ]

    operations = [
        migrations.RemoveField(
            model_name='user',
            name='pin',
        ),
        migrations.RunPython(entfernen, migrations.RunPython.noop),
    ]
