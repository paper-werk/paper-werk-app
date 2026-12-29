"""Setzt die Rechte der Gruppen an der Leistungserfassung.

Die Rechte stehen im Code neben den Modellen, damit ein neues Modell nicht
in einer Liste der Installation fehlt. Ablauf in ``core/rechtebefehl.py``.
"""

from core import gruppen
from core.rechtebefehl import RechteBefehl

#: Erfassen eigener Zeiten.
GRUPPE = gruppen.BUERO

#: Erfassen für andere; schließt das Sehen der Stunden aller ein.
GRUPPE_LEITUNG = gruppen.PROJEKTLEITUNG

#: Alle Rechte: anlegen, ansehen, ändern, löschen. Nicht abgerechnete
#: Zeilen sind frei änderbar, abgerechnete sperrt der Service.
VOLL = ['erfassungszeile']

#: Zusätzliche Rechte der Leitung.
ZUSAETZLICH = ['fuer_andere_erfassen']

#: Modelle, die nur die Leitung sieht.
#
# Eingangsrechnungen und Fremdangebote enthalten Einkaufspreise und damit die
# Spanne des Betriebs. Ein Recht später zu vergeben ist einfacher, als es
# wieder zu entziehen.
NUR_LEITUNG = ['eingangsrechnung', 'fremdleistung', 'fremdangebot',
               'fremdangebotsposition', 'kostensatz']


class Command(RechteBefehl):
    help = 'Setzt die Rechte der paper-werk-Gruppen an der Leistungserfassung.'
    APP = 'erfassung'

    def sollrechte(self):
        alle = self.verwaltete()
        grund = set(alle.filter(content_type__model__in=VOLL).exclude(
            codename__in=ZUSAETZLICH))
        leitung = (grund
                   | set(alle.filter(codename__in=ZUSAETZLICH))
                   | set(alle.filter(content_type__model__in=NUR_LEITUNG)))
        uebernahme = set(alle.filter(
            codename__in=['add_eingangsrechnung', 'view_eingangsrechnung',
                          'add_fremdangebot', 'view_fremdangebot']))
        return [(GRUPPE, grund), (GRUPPE_LEITUNG, leitung),
                (gruppen.BELEGUEBERNAHME, uebernahme)]
