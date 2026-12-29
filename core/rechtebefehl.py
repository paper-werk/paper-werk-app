"""Basis der Management-Commands, die Rechte an Gruppen setzen
(``faktura_rechte``, ``erfassung_rechte``, ``arbeitszeit_rechte``)."""

from collections.abc import Iterable

from django.contrib.auth.models import Group, Permission
from django.core.management.base import BaseCommand
from django.db import transaction


class RechteBefehl(BaseCommand):
    """Setzt die Rechte von Gruppen auf den Sollzustand, idempotent;
    ``--trocken`` zeigt nur an.

    Mehrere Apps teilen sich dieselben Gruppen (``core/gruppen.py``). Jeder
    Befehl setzt nur die Rechte in ``APP``; Rechte anderer Apps und
    ``NICHT_VERWALTET`` bleiben unverändert. Unterklassen liefern
    ``sollrechte``.
    """

    #: App-Label, dessen Rechte der Befehl setzt.
    APP = ''
    #: Codenames, die der Befehl weder vergibt noch entzieht.
    NICHT_VERWALTET: Iterable[str] = ()

    def add_arguments(self, parser):
        parser.add_argument(
            '--trocken', action='store_true',
            help='Nur anzeigen, was sich ändern würde.',
        )

    def verwaltete(self):
        """Rechte der App ohne ``NICHT_VERWALTET``."""
        return (Permission.objects.filter(content_type__app_label=self.APP)
                .exclude(codename__in=self.NICHT_VERWALTET))

    def sollrechte(self) -> list[tuple[str, set[Permission]]]:
        """Gruppenname und Rechte, die sie haben soll."""
        raise NotImplementedError

    def handle(self, *args, **optionen):
        for name, soll in self.sollrechte():
            self._gruppe_stellen(name, soll, optionen['trocken'])

    def _gruppe_stellen(self, name: str, soll: set, trocken: bool) -> None:
        # Erst suchen, dann anlegen, damit ``--trocken`` nichts ändert.
        gruppe = Group.objects.filter(name=name).first()
        alle = (set(gruppe.permissions.select_related('content_type'))
                if gruppe else set())
        ist = {r for r in alle if r.content_type.app_label == self.APP
               and r.codename not in self.NICHT_VERWALTET}
        dazu, weg = soll - ist, ist - soll

        if gruppe is None:
            self.stdout.write(f'Gruppe "{name}" gibt es noch nicht.')

        self._auflisten('kommt dazu', dazu, self.style.SUCCESS)
        # Entzogene Rechte werden ausgegeben, weil der Befehl den Sollzustand
        # auch durch Entziehen herstellt.
        self._auflisten('fällt weg', weg, self.style.WARNING)

        if not dazu and not weg:
            self.stdout.write(self.style.SUCCESS(
                f'Gruppe "{name}": {len(soll)} Rechte, nichts zu tun.'))
        elif trocken:
            self.stdout.write(f'Gruppe "{name}": Trockenlauf, nichts geändert.')
        else:
            with transaction.atomic():
                gruppe, _ = Group.objects.get_or_create(name=name)
                gruppe.permissions.set((alle - ist) | soll)
            self.stdout.write(self.style.SUCCESS(
                f'Gruppe "{name}": {len(soll)} Rechte gesetzt.'))

    def _auflisten(self, titel, rechte, stil) -> None:
        for recht in sorted(rechte, key=lambda r: r.codename):
            self.stdout.write(stil(f'  {titel}: {recht.codename}'))
