"""Lieferant, Einkaufspreis, Aufschlag und Pflegefelder im Leistungskatalog;
der Verkaufspreis wird berechnet."""

import core.felder
import django.core.validators
import django.db.models.deletion
import django.db.models.expressions
import django.db.models.functions.math
from decimal import Decimal
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('faktura', '0074_einheiten_gebraeuchlich'),
    ]

    operations = [
        # Der bisherige Preis jeder Position wird ihr fester VK; die neue
        # Spalte ``einzelpreis`` ergibt daraus denselben Wert (R-199).
        migrations.RenameField('katalogposition', 'einzelpreis', 'fester_preis'),
        migrations.AlterModelOptions(
            name='katalogposition',
            options={'ordering': ['bezeichnung'], 'permissions': [('einkaufspreise_katalogposition', 'Kann Einkaufspreise und Aufschläge sehen und ändern')], 'verbose_name': 'Katalogposition', 'verbose_name_plural': 'Leistungskatalog'},
        ),
        migrations.AddField(
            model_name='belegposition',
            name='lieferant',
            field=models.ForeignKey(blank=True, db_comment='Intern; kopiert aus Katalogposition.lieferant.', null=True, on_delete=django.db.models.deletion.PROTECT, related_name='gelieferte_positionen', to='faktura.kontakt', verbose_name='Lieferant'),
        ),
        migrations.AddField(
            model_name='firma',
            name='aufschlag_vorgabe',
            field=core.felder.ProzentFeld(blank=True, decimal_places=6, help_text='Für importierte Artikel ohne eigenen Aufschlag. Leer: Verkaufspreis gleich Einkaufspreis.', max_digits=10, null=True, validators=[django.core.validators.MinValueValidator(Decimal('0'))], verbose_name='Standardaufschlag (%)'),
        ),
        migrations.AddField(
            model_name='katalogposition',
            name='aktualisiert_am',
            field=models.DateTimeField(blank=True, db_comment='Letztes Speichern oder letzter Import, der den Artikel enthielt, auch ohne Änderung.', editable=False, null=True, verbose_name='Aktualisiert am'),
        ),
        migrations.AddField(
            model_name='katalogposition',
            name='aufschlag',
            field=core.felder.ProzentFeld(blank=True, decimal_places=6, help_text='Auf den Einkaufspreis.', max_digits=10, null=True, validators=[django.core.validators.MinValueValidator(Decimal('0'))], verbose_name='Aufschlag (%)'),
        ),
        migrations.AddField(
            model_name='katalogposition',
            name='einkaufspreis',
            field=models.DecimalField(blank=True, decimal_places=4, help_text='Je Einheit, nach Abzug von Rabatten.', max_digits=14, null=True, validators=[django.core.validators.MinValueValidator(Decimal('0'))], verbose_name='Einkaufspreis netto'),
        ),
        migrations.AddField(
            model_name='katalogposition',
            name='lieferant',
            field=models.ForeignKey(blank=True, db_comment='Leer bei eigenen Leistungen.', help_text='Leer bei eigenen Leistungen.', limit_choices_to={'ist_lieferant': True}, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='katalogpositionen', to='faktura.kontakt', verbose_name='Lieferant'),
        ),
        migrations.AddField(
            model_name='katalogposition',
            name='entfallen_am',
            field=models.DateField(blank=True, help_text='Ab diesem Tag nicht mehr auswählbar. Erfasste Leistung bleibt abrechenbar.', null=True, verbose_name='Entfallen am'),
        ),
        migrations.AddField(
            model_name='katalogposition',
            name='notiz',
            field=models.TextField(blank=True, default='', help_text='Nur intern, durchsuchbar. Der Import ändert sie nicht.', verbose_name='Notizen'),
        ),
        migrations.AddField(
            model_name='katalogposition',
            name='verpackungseinheit',
            field=models.CharField(blank=True, default='', help_text='Nur, wenn dieselbe Artikelnummer je Packung einen eigenen Preis hat.', max_length=50, verbose_name='Verpackungseinheit'),
        ),
        migrations.AlterField(
            model_name='katalogposition',
            name='fester_preis',
            field=models.DecimalField(blank=True, db_comment='Vorrang vor einkaufspreis und aufschlag. NULL bedeutet berechnet.', decimal_places=2, help_text='Überschreibt die Berechnung. Leer: EK plus Aufschlag.', max_digits=12, null=True, verbose_name='Fester VK'),
        ),
        migrations.AlterField(
            model_name='katalogposition',
            name='fremdschluessel',
            field=models.CharField(blank=True, db_comment='Vorgabe für Belegposition.fremdschluessel. Mit lieferant und verpackungseinheit der Schlüssel eines Artikels.', db_index=True, default='', help_text='Nummer, unter der der Lieferant den Artikel oder die Leistung berechnet. Wird in die Belegposition übernommen.', max_length=50, verbose_name='Artikelnummer des Lieferanten'),
        ),
        migrations.AlterField(
            model_name='katalogposition',
            name='nummer',
            field=models.CharField(blank=True, db_comment='Freiwillig und eindeutig. NULL statt Leerstring, damit mehrere Positionen ohne Nummer nebeneinander bestehen.', help_text='Freiwillig. Wenn vergeben, dann eindeutig; sie dient dem Wiederfinden und dem Verweis im Angebot.', max_length=30, null=True, unique=True, verbose_name='Eigene Nummer'),
        ),
        migrations.AddConstraint(
            model_name='katalogposition',
            constraint=models.UniqueConstraint(condition=models.Q(('lieferant__isnull', False), models.Q(('fremdschluessel', ''), _negated=True)), fields=('lieferant', 'fremdschluessel', 'verpackungseinheit'), name='katalogposition_artikel_je_lieferant', violation_error_message='Diese Artikelnummer gibt es bei dem Lieferanten schon.'),
        ),
        migrations.AddField(
            model_name='katalogposition',
            name='einzelpreis',
            field=models.GeneratedField(db_comment='Geltender Verkaufspreis: fester_preis, sonst einkaufspreis plus aufschlag. NULL ohne Preis.', db_persist=True, expression=models.Case(models.When(fester_preis__isnull=False, then=models.F('fester_preis')), models.When(models.Q(('einkaufspreis__isnull', False), ('aufschlag__isnull', False)), then=django.db.models.functions.math.Round(django.db.models.expressions.CombinedExpression(django.db.models.expressions.CombinedExpression(models.F('einkaufspreis'), '*', django.db.models.expressions.CombinedExpression(models.Value(Decimal('100')), '+', models.F('aufschlag'))), '*', models.Value(Decimal('0.01'))), precision=2)), default=django.db.models.functions.math.Round(models.F('einkaufspreis'), precision=2), output_field=models.DecimalField(decimal_places=2, max_digits=12)), output_field=models.DecimalField(decimal_places=2, max_digits=12), verbose_name='Verkaufspreis netto'),
        ),
    ]
