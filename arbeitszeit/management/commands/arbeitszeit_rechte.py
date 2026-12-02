"""Setzt die Rechte der Gruppen an der Arbeitszeit.

Wie ``erfassung_rechte``: Die Rechte stehen neben dem Modell, der Befehl ist
idempotent, ``--trocken`` zeigt nur an. Er setzt nur Rechte der App
``arbeitszeit``.

Eigene Tage dürfen alle Gruppen anlegen, ansehen und ändern. Löschen und
die Tage aller verwalten darf nur die Projektleitung, weil die Aufzeichnung
zwei Jahre aufzubewahren ist (§ 17 MiLoG).
"""

from django.contrib.auth.models import Group, Permission
from django.core.management.base import BaseCommand

from core import gruppen

APPS = ['arbeitszeit']

#: Eigene Arbeitszeit erfassen.
EIGENE = ['add_arbeitstag', 'view_arbeitstag', 'change_arbeitstag']

#: Dazu für die Projektleitung.
LEITUNG = ['delete_arbeitstag', 'alle_verwalten']

#: Das Konto am Terminal: nur Kommen und Gehen, keine Liste.
TERMINAL = ['terminal']


class Command(BaseCommand):
    help = 'Setzt die Rechte der paper-werk-Gruppen an der Arbeitszeit.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--trocken', action='store_true',
            help='Nur anzeigen, was sich ändern würde.',
        )

    def handle(self, *args, **optionen):
        alle = Permission.objects.filter(content_type__app_label__in=APPS)
        eigene = set(alle.filter(codename__in=EIGENE))
        leitung = eigene | set(alle.filter(codename__in=LEITUNG))

        terminal = set(alle.filter(codename__in=TERMINAL))

        for name, soll in ((gruppen.BUERO, eigene),
                           (gruppen.ARBEITSZEIT, eigene),
                           (gruppen.PROJEKTLEITUNG, leitung),
                           (gruppen.TERMINAL, terminal)):
            self._gruppe_stellen(name, soll, optionen['trocken'])

    def _gruppe_stellen(self, name: str, soll: set, trocken: bool) -> None:
        # Erst prüfen, dann anlegen, damit ``--trocken`` nichts ändert.
        gruppe = Group.objects.filter(name=name).first()
        alle = set(gruppe.permissions.all()) if gruppe else set()
        ist = {r for r in alle if r.content_type.app_label in APPS}
        dazu, weg = soll - ist, ist - soll

        for beschriftung, menge, stil in (
            ('kommt dazu', dazu, self.style.SUCCESS),
            ('fällt weg', weg, self.style.WARNING),
        ):
            for recht in sorted(menge, key=lambda r: r.codename):
                self.stdout.write(stil(f'  {beschriftung}: {recht.codename}'))

        if not dazu and not weg:
            self.stdout.write(self.style.SUCCESS(
                f'Gruppe "{name}": {len(soll)} Rechte, nichts zu tun.'))
            return

        if trocken:
            self.stdout.write(f'Gruppe "{name}": Trockenlauf, nichts geändert.')
            return

        gruppe = gruppe or Group.objects.create(name=name)
        gruppe.permissions.set((alle - ist) | soll)
        self.stdout.write(self.style.SUCCESS(
            f'Gruppe "{name}": {len(soll)} Rechte gesetzt.'))
