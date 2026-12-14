"""Lädt Monatslisten ins Archiv, die beim Monatsabschluss nicht dorthin
gelangt sind, und setzt die Dokumentnummer zu einer vorhandenen Task-ID.

Der Monatsabschluss wartet nicht auf das Archiv; ohne diesen Befehl hat
keine Monatsliste eine Dokumentnummer. Wie ``belege_archivieren``:
idempotent, überspringt archivierte Dokumente, fragt offene Aufgaben ab,
ohne erneut hochzuladen, und lädt den Rest hoch. Vorgesehen für denselben
täglichen Lauf.

    manage.py arbeitszeit_archivieren [--trocken]
"""

from django.core.management.base import BaseCommand, CommandError

from arbeitszeit import archiv
from arbeitszeit.models import Monatslistendokument
from faktura import archiv as faktura_archiv


class Command(BaseCommand):
    help = 'Legt Monatslisten der Arbeitszeit im Archiv ab.'

    def add_arguments(self, parser):
        parser.add_argument('--trocken', action='store_true',
                            help='Nur anzeigen, was hochgeladen würde.')

    def handle(self, *args, **optionen):
        if not faktura_archiv.ist_eingerichtet():
            raise CommandError(
                'Die Archivierung ist nicht eingerichtet. Gebraucht werden '
                'ARCHIV_SYSTEM=nextcloud mit NEXTCLOUD_URL, '
                'NEXTCLOUD_BENUTZER und NEXTCLOUD_PASSWORT oder '
                'PAPERLESS_ARCHIVIERUNG=True mit PAPERLESS_URL und '
                'PAPERLESS_TOKEN.')

        offen = (Monatslistendokument.objects
                 .filter(archiv_id__isnull=True)
                 .select_related('benutzer')
                 .order_by('monat', 'pk'))
        if not offen:
            self.stdout.write(self.style.SUCCESS('Nichts offen; alles archiviert.'))
            return

        if optionen['trocken']:
            for dokument in offen:
                self.stdout.write(f'  {archiv.titel(dokument)}')
            self.stdout.write(f'{len(offen)} Monatsliste(n) offen.')
            return

        abgelegt = wartend = gescheitert = 0
        for dokument in offen:
            try:
                ergebnis = archiv.archivieren(dokument.pk, warten=False)
            except Exception as fehler:
                gescheitert += 1
                self.stderr.write(self.style.ERROR(
                    f'  {archiv.titel(dokument)}: {fehler}'))
                continue
            if ergebnis.archiv_id is not None:
                abgelegt += 1
            else:
                wartend += 1
        self.stdout.write(f'{len(offen)} geprüft: {abgelegt} abgelegt, '
                          f'{wartend} in Arbeit, {gescheitert} gescheitert.')
