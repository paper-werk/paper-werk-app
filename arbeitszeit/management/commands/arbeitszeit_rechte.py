"""Setzt die Rechte der Gruppen an der Arbeitszeit.

Die Rechte stehen im Code neben dem Modell, Ablauf in
``core/rechtebefehl.py``.

Eigene Tage dürfen alle Gruppen anlegen, ansehen und ändern. Löschen und
die Tage aller verwalten darf nur die Projektleitung, weil die Aufzeichnung
zwei Jahre aufzubewahren ist (§ 17 MiLoG).
"""

from core import gruppen
from core.rechtebefehl import RechteBefehl

#: Eigene Arbeitszeit erfassen.
EIGENE = ['add_arbeitstag', 'view_arbeitstag', 'change_arbeitstag']

#: Dazu für die Projektleitung.
LEITUNG = ['delete_arbeitstag', 'alle_verwalten']


class Command(RechteBefehl):
    help = 'Setzt die Rechte der paper-werk-Gruppen an der Arbeitszeit.'
    APP = 'arbeitszeit'

    def sollrechte(self):
        alle = self.verwaltete()
        eigene = set(alle.filter(codename__in=EIGENE))
        leitung = eigene | set(alle.filter(codename__in=LEITUNG))
        return [(gruppen.BUERO, eigene), (gruppen.ARBEITSZEIT, eigene),
                (gruppen.PROJEKTLEITUNG, leitung)]
