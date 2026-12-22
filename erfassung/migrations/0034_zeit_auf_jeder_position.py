"""Zeit auf jeder Position.

Bisher setzte das Modell eine Zeile mit Uhrzeiten auf einer Pauschale beim
Speichern auf nicht abrechenbar. Sie wird Aufwand
(``Erfassungszeile.ist_aufwand``); "nicht abrechenbar" bleibt der Entscheidung
der Leitung vorbehalten. Ob eine dieser Zeilen zusätzlich als Kulanz gedacht
war, ist nicht gespeichert. Auf die Rechnung kommt sie in beiden Fällen nicht.

Die Umstellung steht mit Grund in der Historie jeder Zeile.
"""

import sys

import core.felder
from django.db import migrations, models
from django.db.models import Q
from django.utils import timezone

GRUND = 'Umstellung: Zeit auf Pauschalen ist Aufwand'
SCHUB = 1000


def _zeiten_auf_pauschalen(apps, *, abrechenbar):
    # 'LS' fest, weil die Einheitentabelle erst nach ``migrate`` gefüllt wird
    # (``post_migrate``) und beim Update über mehrere Versionen leer ist.
    codes = {'LS', *apps.get_model('faktura', 'Einheit').objects.filter(
        erfassungsart='pauschale').values_list('code', flat=True)}
    return apps.get_model('erfassung', 'Erfassungszeile').objects.filter(
        Q(auftragsposition__einheit__in=codes)
        | Q(auftragsposition__isnull=True, leistung__einheit__in=codes),
        abrechenbar=abrechenbar, dauer_minuten__gt=0, menge__isnull=True,
        abgerechnet_in__isnull=True)


def _umsetzen(apps, *, abrechenbar):
    """Setzt ``abrechenbar`` und schreibt den neuen Stand in die Historie, die
    ``update()`` nicht erfasst."""
    Zeile = apps.get_model('erfassung', 'Erfassungszeile')
    Stand = apps.get_model('erfassung', 'HistoricalErfassungszeile')
    namen = [f.attname for f in Zeile._meta.concrete_fields]
    schluessel = list(_zeiten_auf_pauschalen(
        apps, abrechenbar=not abrechenbar).values_list('pk', flat=True))
    jetzt = timezone.now()

    for beginn in range(0, len(schluessel), SCHUB):
        teil = Zeile.objects.filter(pk__in=schluessel[beginn:beginn + SCHUB])
        teil.update(abrechenbar=abrechenbar)
        Stand.objects.bulk_create(
            Stand(**werte, history_date=jetzt, history_type='~',
                  history_change_reason=GRUND)
            for werte in teil.values(*namen))
    return len(schluessel)


def umstellen(apps, schema_editor):
    anzahl = _umsetzen(apps, abrechenbar=True)
    if anzahl:
        sys.stdout.write(f'\n  {anzahl} Zeiten auf Pauschalen sind jetzt '
                         f'„Aufwand“ statt „Nicht abrechenbar“.\n')


def zuruecknehmen(apps, schema_editor):
    _umsetzen(apps, abrechenbar=False)


class Migration(migrations.Migration):

    dependencies = [
        ('erfassung', '0033_archiv_felder_umbenennen'),
        ('faktura', '0066_einheit'),
    ]

    operations = [
        migrations.AlterField(
            model_name='erfassungszeile',
            name='dauer_minuten',
            field=models.PositiveIntegerField(db_comment='BERECHNET aus von/bis, nie eingegeben. Ganze Minuten, weil eine Drittelstunde als Dezimalzahl nur gerundet zu haben ist (0,333 h weichen je Zeile um 1,2 Sekunden ab). Auf einer Position in Stunden die abzurechnende Zeit, auf jeder anderen Aufwand; abgerechnet wird dort menge.', default=0, editable=False, verbose_name='Dauer in Minuten'),
        ),
        migrations.AlterField(
            model_name='erfassungszeile',
            name='menge',
            field=core.felder.MengenFeld(blank=True, db_comment='EINGEGEBEN, freiwillig. NULL heißt "keine Menge": bei Zeitleistungen gibt es keine, sonst enthält die Zeile nur Aufwand. Zusammen mit dauer_minuten die zweite Mengenspalte: die eine wird getippt, die andere gerechnet. In einer Spalte vereint wäre die Dauer wieder eingebbar, neben von/bis, und die beiden liefen auseinander.', decimal_places=6, max_digits=13, null=True, verbose_name='Menge'),
        ),
        migrations.AlterField(
            model_name='historicalerfassungszeile',
            name='dauer_minuten',
            field=models.PositiveIntegerField(db_comment='BERECHNET aus von/bis, nie eingegeben. Ganze Minuten, weil eine Drittelstunde als Dezimalzahl nur gerundet zu haben ist (0,333 h weichen je Zeile um 1,2 Sekunden ab). Auf einer Position in Stunden die abzurechnende Zeit, auf jeder anderen Aufwand; abgerechnet wird dort menge.', default=0, editable=False, verbose_name='Dauer in Minuten'),
        ),
        migrations.AlterField(
            model_name='historicalerfassungszeile',
            name='menge',
            field=core.felder.MengenFeld(blank=True, db_comment='EINGEGEBEN, freiwillig. NULL heißt "keine Menge": bei Zeitleistungen gibt es keine, sonst enthält die Zeile nur Aufwand. Zusammen mit dauer_minuten die zweite Mengenspalte: die eine wird getippt, die andere gerechnet. In einer Spalte vereint wäre die Dauer wieder eingebbar, neben von/bis, und die beiden liefen auseinander.', decimal_places=6, max_digits=13, null=True, verbose_name='Menge'),
        ),
        migrations.RunPython(umstellen, zuruecknehmen),
    ]
