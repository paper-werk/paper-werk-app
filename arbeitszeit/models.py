"""Arbeitszeit je Person und Tag.

Arbeitszeit ist Beginn, Ende und Pause eines Arbeitstags, Grundlage für den
Lohn. Sie ist getrennt von der Projektzeit (``erfassung.Erfassungszeile``),
die Stunden auf Projekte kontiert und Grundlage für Kalkulation und
Rechnung ist. Paper-Werk rechnet keinen Lohn ab; es übergibt Stunden.
"""

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import F, Q
from django.utils import timezone
from simple_history.models import HistoricalRecords

from core.optimistic_locking import FELD, MitVersion
from erfassung.formate import MINUTEN_JE_TAG, dauer_zeigen

#: Recht, die Arbeitstage aller Personen zu sehen, anzulegen und zu ändern.
RECHT_ALLE = 'arbeitszeit.alle_verwalten'

#: Recht, am Terminal Kommen und Gehen für alle zu erfassen.
RECHT_TERMINAL = 'arbeitszeit.terminal'


def _minuten(uhrzeit) -> int:
    return uhrzeit.hour * 60 + uhrzeit.minute


def dauer_in_minuten(beginn, ende, pause_minuten: int) -> int:
    """Arbeitszeit eines Tages in ganzen Minuten (R-193).

    Ende minus Beginn minus Pause. Ohne Ende 0, weil die Person noch
    anwesend ist. Sekunden zählen nicht, weil die Eingabe minutengenau ist.
    """
    if beginn is None or ende is None:
        return 0
    return _minuten(ende) - _minuten(beginn) - (pause_minuten or 0)


class Arbeitstag(MitVersion):
    """Arbeitszeit einer Person an einem Tag.

    Ein Datensatz je Person und Tag mit einer Pausensumme, weil Lohn und
    Aufzeichnungspflicht (§ 17 MiLoG: Beginn, Ende, Dauer) den Tag brauchen
    und am Stundenzettel heute auch nur eine Pause steht. Ein geteilter
    Arbeitstag wird als lange Pause eingetragen.

    Datum und Uhrzeiten getrennt in Ortszeit wie in der Erfassung: "7:00
    bis 16:00" sind neun Stunden, auch am Tag der Zeitumstellung. Das Ende
    liegt am selben Tag; Arbeit über Mitternacht ist nicht abbildbar.
    """

    benutzer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        # Die Aufzeichnung ist zwei Jahre aufzubewahren; Konten werden
        # deaktiviert und nicht gelöscht.
        on_delete=models.PROTECT,
        related_name='arbeitstage',
        verbose_name='Person',
    )
    datum = models.DateField('Datum', default=timezone.localdate)
    beginn = models.TimeField(
        'Beginn',
        db_comment='Wanduhrzeit in Ortszeit, kein Zeitpunkt.',
    )
    ende = models.TimeField(
        'Ende', null=True, blank=True,
        db_comment='Leer, solange die Person anwesend ist; dann ist die '
                   'Dauer 0. Liegt am selben Tag nach dem Beginn.',
    )
    pause_minuten = models.PositiveSmallIntegerField(
        'Pause (Minuten)', default=0,
        help_text='Summe aller Pausen des Tages.',
    )
    dauer_minuten = models.PositiveIntegerField(
        'Dauer in Minuten', default=0, editable=False,
        db_comment='BERECHNET in save(): Ende minus Beginn minus Pause, '
                   'ganze Minuten (R-193).',
    )
    angelegt_am = models.DateTimeField(
        'Angelegt am', auto_now_add=True,
        db_comment='Zeitpunkt der ersten Speicherung, für die Frist der '
                   'Aufzeichnung (§ 17 MiLoG: spätestens am siebten Tag).',
    )

    history = HistoricalRecords(
        verbose_name='Änderung des Arbeitstags', excluded_fields=[FELD])

    class Meta:
        verbose_name = 'Arbeitstag'
        verbose_name_plural = 'Arbeitstage'
        ordering = ['-datum', 'benutzer__last_name', 'benutzer__first_name']
        permissions = [
            # Eigenes Recht, weil "Arbeitstage ändern" sonst Einblick in die
            # Arbeitszeit aller gäbe.
            ('alle_verwalten', 'Kann die Arbeitszeit aller Personen verwalten'),
            # Für das Konto am Terminal: Kommen und Gehen für alle, nur
            # heute, ohne Liste und Formular (arbeitszeit/terminal.py).
            ('terminal', 'Kann am Terminal Kommen und Gehen für alle erfassen'),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=['benutzer', 'datum'],
                name='arbeitstag_einer_je_person_und_tag',
            ),
            models.CheckConstraint(
                condition=Q(ende__isnull=True) | Q(ende__gt=F('beginn')),
                name='arbeitstag_ende_nach_beginn',
            ),
            models.CheckConstraint(
                condition=Q(dauer_minuten__lte=MINUTEN_JE_TAG),
                name='arbeitstag_hoechstens_ein_tag',
            ),
        ]

    def __str__(self) -> str:
        return f'{self.datum:%d.%m.%Y} {self.dauer}'

    def berechnete_dauer(self) -> int:
        return dauer_in_minuten(self.beginn, self.ende, self.pause_minuten)

    def save(self, *args, **kwargs):
        """Setzt die Dauer. In ``save()``, weil auch Shell und spätere
        Services darüber schreiben."""
        self.dauer_minuten = max(self.berechnete_dauer(), 0)
        super().save(*args, **kwargs)

    def clean(self):
        """Ende nach Beginn, Pause kürzer als die Anwesenheit, ein Eintrag je
        Person und Tag.

        Die Eindeutigkeit wird hier geprüft und nicht nur über den
        Constraint, weil das Formular ohne Feld Person die Person nicht
        validiert und der Constraint sonst als IntegrityError endete.
        """
        if self.beginn is not None and self.ende is not None:
            if self.ende <= self.beginn:
                raise ValidationError(
                    {'ende': 'Ende muss nach dem Beginn liegen.'})
            anwesend = _minuten(self.ende) - _minuten(self.beginn)
            if (self.pause_minuten or 0) >= anwesend:
                raise ValidationError(
                    {'pause_minuten': 'Pause muss kürzer sein als die Zeit '
                                      'von Beginn bis Ende.'})

        if self.benutzer_id and self.datum:
            doppelt = (Arbeitstag.objects
                       .filter(benutzer_id=self.benutzer_id, datum=self.datum)
                       .exclude(pk=self.pk))
            if doppelt.exists():
                raise ValidationError(
                    {'datum': f'Für den {self.datum:%d.%m.%Y} gibt es schon '
                              f'einen Eintrag.'})

    @property
    def dauer(self) -> str:
        """Die Dauer als ``h:mm``."""
        return dauer_zeigen(self.dauer_minuten)

    @property
    def pause(self) -> str:
        """Die Pause als ``h:mm``."""
        return dauer_zeigen(self.pause_minuten)
