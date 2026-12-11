"""Listet die Templates im Anpassungsordner und ihre Befunde
(``core/anpassung.py``). Endet mit Status 1, wenn es Befunde gibt."""

from django.core.management.base import BaseCommand

from core import anpassung


class Command(BaseCommand):
    help = ('Listet die Templates im Anpassungsordner (PAPERWERK_ANPASSUNG) '
            'und prüft, ob Original und überschriebene Blöcke existieren.')

    def handle(self, *args, **options):
        ordner = anpassung.ordner()
        if not ordner.is_dir():
            self.stdout.write(f'Kein Anpassungsordner: {ordner}')
            return

        overrides = anpassung.pruefen()
        self.stdout.write(f'Anpassungsordner {ordner}: '
                          f'{len(overrides)} Template(s)')
        for override in overrides:
            if override.erweitert:
                art = (f'erweitert {override.erweitert}, Blöcke: '
                       f'{", ".join(override.bloecke) or "keine"}')
            else:
                art = 'ersetzt das Original vollständig'
            self.stdout.write(f'  {override.name}: {art}')
            for befund in override.befunde:
                self.stdout.write(self.style.WARNING(f'    {befund}'))

        if any(o.befunde for o in overrides):
            raise SystemExit(1)
