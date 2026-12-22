"""Schreibt die Datenausgabe (``core.datenausgabe``) in eine Datei.

Für Bestände, die für die Seite „Datenausgabe“ zu groß sind, und für den
unbeaufsichtigten Lauf::

    manage.py daten_ausgeben daten.zip
    manage.py daten_ausgeben daten.zip --von 2026-01-01 --bis 2026-12-31
    manage.py daten_ausgeben daten.zip --nur faktura --ohne-dokumente
    manage.py daten_ausgeben - > daten.zip

Exit-Code 1, wenn Dokumente fehlen oder von ihrer Prüfsumme abweichen; die
Datei wird trotzdem vollständig geschrieben.
"""

from datetime import date
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from core import datenausgabe


class Command(BaseCommand):
    help = 'Gibt alle Daten als ZIP aus: Tabellen (CSV), Dokumente, Prüfsummen.'

    def add_arguments(self, parser):
        parser.add_argument('ziel', help='Pfad der ZIP-Datei, "-" für die '
                                         'Standardausgabe.')
        parser.add_argument('--von', type=date.fromisoformat, metavar='JJJJ-MM-TT')
        parser.add_argument('--bis', type=date.fromisoformat, metavar='JJJJ-MM-TT')
        parser.add_argument(
            '--nur', nargs='+', metavar='BEREICH',
            choices=[b.schluessel for b in datenausgabe.bereiche()],
            help='Nur diese Bereiche: %(choices)s.')
        parser.add_argument('--ohne-dokumente', action='store_true')

    def handle(self, *args, **optionen):
        auswahl = datenausgabe.Auswahl(
            von=optionen['von'], bis=optionen['bis'],
            labels=tuple(optionen['nur']) if optionen['nur'] else None,
            dokumente=not optionen['ohne_dokumente'])
        if optionen['ziel'] == '-':
            bericht = datenausgabe.ausgeben(self.stdout.buffer, auswahl)
        else:
            ziel = Path(optionen['ziel'])
            if ziel.exists():
                raise CommandError(f'{ziel} gibt es schon.')
            with ziel.open('wb') as datei:
                bericht = datenausgabe.ausgeben(datei, auswahl)

        # stderr, weil stdout das ZIP enthalten kann.
        self.stderr.write(
            f'{len(bericht.tabellen)} Tabellen, {bericht.zeilen} Zeilen, '
            f'{bericht.dokumente} Dokumente.', self.style.SUCCESS)
        if bericht.fehlend or bericht.abweichend:
            raise CommandError('\n'.join([
                *(f'{pfad}: fehlt' for pfad in bericht.fehlend),
                *(f'{pfad}: Prüfsumme weicht ab' for pfad
                  in bericht.abweichend)]))
