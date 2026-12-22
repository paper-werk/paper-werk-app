"""Verfolgung ausgegebener Angebote: Ergebnis und Wiedervorlage.

Eigene Tabelle, weil das Angebot nach dem Festschreiben unveränderlich ist
und diese Angaben nicht zum Dokument gehören. Ob ein Angebot offen ist,
berechnet ``services.angebote`` (R-219); gespeichert wird nur, was sich nicht
aus Folgebelegen ergibt.
"""

from django.core.exceptions import ValidationError
from django.db import models

from core.optimistic_locking import MitVersion

from .beleg import Beleg, BelegTyp


class Angebotsergebnis(models.TextChoices):
    """Eingetragenes Ergebnis eines Angebots.

    ``ANGENOMMEN`` nur für Aufträge, die nicht aus dem Angebot entstanden
    sind; sonst ergibt sich die Annahme aus dem Folgebeleg. ``ERSETZT`` zählt
    nicht in die Trefferquote (R-220).
    """

    ANGENOMMEN = 'angenommen', 'Angenommen'
    PREIS = 'preis', 'Abgelehnt: Preis'
    TERMIN = 'termin', 'Abgelehnt: Termin'
    ANDERER = 'anderer', 'Abgelehnt: anderer Anbieter'
    SONSTIGES = 'sonstiges', 'Abgelehnt: sonstiger Grund'
    ENTFALLEN = 'entfallen', 'Vorhaben entfällt'
    KEINE_ANTWORT = 'keine_antwort', 'Keine Antwort'
    ERSETZT = 'ersetzt', 'Durch anderes Angebot ersetzt'


class Angebotsverfolgung(MitVersion):
    """Ergebnis oder Wiedervorlage eines ausgegebenen Angebots."""

    angebot = models.OneToOneField(
        Beleg,
        on_delete=models.CASCADE,
        related_name='verfolgung',
        limit_choices_to={'typ': BelegTyp.ANGEBOT},
        verbose_name='Angebot',
    )
    ergebnis = models.CharField(
        'Ergebnis', max_length=20, choices=Angebotsergebnis, blank=True,
        default='',
        db_comment='Leer: offen, angenommen durch einen Folgebeleg oder ohne '
                   'Antwort abgelaufen (R-219).',
    )
    ergebnis_am = models.DateField(
        'Ergebnis vom', null=True, blank=True,
        db_comment='Tag, an dem das Ergebnis eingetragen wurde.')
    wiedervorlage_am = models.DateField(
        'Wieder vorlegen am', null=True, blank=True)
    notiz = models.TextField('Notiz', blank=True, default='')

    class Meta:
        verbose_name = 'Angebotsverfolgung'
        verbose_name_plural = 'Angebotsverfolgung'
        constraints = [
            models.CheckConstraint(
                condition=models.Q(ergebnis='')
                | models.Q(wiedervorlage_am__isnull=True),
                name='wiedervorlage_nur_ohne_ergebnis',
                violation_error_message=(
                    'Ein Angebot mit Ergebnis hat keine Wiedervorlage.'),
            ),
        ]

    def __str__(self) -> str:
        return f'{self.angebot}: {self.get_ergebnis_display() or "offen"}'

    def clean(self):
        super().clean()
        if self.angebot_id and self.angebot.typ != BelegTyp.ANGEBOT:
            raise ValidationError({'angebot': 'Nur Angebote werden verfolgt.'})
