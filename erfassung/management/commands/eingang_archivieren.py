"""Archiviert Dokumente von Lieferanten, die noch keine Dokumentnummer haben:
geprüfte Fremdangebote und E-Rechnungen als PDF.

    manage.py eingang_archivieren [--trocken]

Wie ``belege_archivieren``: holt Uploads nach, bei denen das Archiv nicht
erreichbar war, und fragt offene Aufgaben ab (Paperless vergibt die
Dokumentnummer erst nach der Verarbeitung). Idempotent, für einen täglichen
Lauf.
"""

from django.core.management.base import BaseCommand, CommandError

from erfassung.services import eingang, fremdangebot
from faktura import archiv


class Command(BaseCommand):
    help = 'Legt Fremdangebote und E-Rechnungen von Lieferanten im Archiv ab.'

    def add_arguments(self, parser):
        parser.add_argument('--trocken', action='store_true',
                            help='Nur anzeigen, was offen ist.')

    def handle(self, *args, **options):
        if not archiv.ist_eingerichtet():
            raise CommandError('Die Archivierung ist nicht eingerichtet '
                               '(ARCHIV_SYSTEM, docs/konfiguration.md).')
        fehler = 0
        for art in (fremdangebot.ABLAGE, eingang.ABLAGE):
            for objekt in art.offen():
                if options['trocken']:
                    self.stdout.write(f'{objekt}: offen')
                    continue
                try:
                    objekt = art.archivieren(objekt.pk)
                except (archiv.ArchivFehler, OSError) as grund:
                    fehler += 1
                    self.stderr.write(self.style.ERROR(f'{objekt}: {grund}'))
                    continue
                self.stdout.write(
                    f'{objekt}: Dokument {objekt.archiv_id}'
                    if objekt.archiv_id else f'{objekt}: in Verarbeitung')
        if fehler:
            raise CommandError(f'{fehler} gescheitert.')
