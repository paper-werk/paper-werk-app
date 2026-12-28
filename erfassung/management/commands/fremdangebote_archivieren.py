"""Archiviert geprüfte Fremdangebote, die noch keine Dokumentnummer haben.

    manage.py fremdangebote_archivieren [--trocken]

Wie ``belege_archivieren``: holt Uploads nach, bei denen das Archiv nicht
erreichbar war, und fragt offene Aufgaben ab (Paperless vergibt die
Dokumentnummer erst nach der Verarbeitung). Idempotent, für einen täglichen
Lauf.
"""

from django.core.management.base import BaseCommand, CommandError

from erfassung.services import angebot_archivieren, offene_archivierung
from faktura import archiv


class Command(BaseCommand):
    help = 'Legt geprüfte Fremdangebote im Archiv ab.'

    def add_arguments(self, parser):
        parser.add_argument('--trocken', action='store_true',
                            help='Nur anzeigen, was offen ist.')

    def handle(self, *args, **options):
        if not archiv.ist_eingerichtet():
            raise CommandError('Die Archivierung ist nicht eingerichtet '
                               '(ARCHIV_SYSTEM, docs/konfiguration.md).')
        fehler = 0
        for angebot in offene_archivierung():
            if options['trocken']:
                self.stdout.write(f'{angebot}: offen')
                continue
            try:
                angebot = angebot_archivieren(angebot.pk)
            except (archiv.ArchivFehler, OSError) as grund:
                fehler += 1
                self.stderr.write(self.style.ERROR(f'{angebot}: {grund}'))
                continue
            self.stdout.write(
                f'{angebot}: Dokument {angebot.archiv_id}'
                if angebot.archiv_id else f'{angebot}: in Verarbeitung')
        if fehler:
            raise CommandError(f'{fehler} gescheitert.')
