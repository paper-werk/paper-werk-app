"""Schreibt die Bedienungsanleitung als PDF, siehe ``hilfe/pdf.py``.

Das PDF enthält die Kapitel aller installierten Zusatz-Apps. Die Vorgabe
``hilfe/bedienungsanleitung.pdf`` wird committet und enthält nur die
Kerntexte; trägt eine Zusatz-App Hilfetexte bei, verlangt der Befehl
deshalb ``--ziel``::

    uv run manage.py hilfe_pdf
    uv run manage.py hilfe_pdf --ziel C:/tmp/anleitung.pdf
"""

from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from hilfe.pdf import bedienungsanleitung
from hilfe.texte import zusatzdateien

ZIEL = Path(__file__).resolve().parents[2] / 'bedienungsanleitung.pdf'


class Command(BaseCommand):
    help = 'Schreibt die Bedienungsanleitung als PDF (Vorgabe: hilfe/bedienungsanleitung.pdf).'

    def add_arguments(self, parser):
        parser.add_argument('--ziel', type=Path)

    def handle(self, *args, ziel: Path | None, **optionen):
        if ziel is None:
            if zusatzdateien():
                raise CommandError(
                    'Zusatz-Apps tragen Hilfetexte bei; '
                    f'{ZIEL.name} enthält nur die Kerntexte. --ziel angeben.')
            ziel = ZIEL
        ziel.write_bytes(bedienungsanleitung())
        self.stdout.write(f'Geschrieben: {ziel}')
