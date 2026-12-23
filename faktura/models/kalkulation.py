"""Kalkulation: Nebenrechnung zu einer Position in Angebot und Auftrag.

Zeilen für Material, Löhne und Fremdleistung ergeben mit den Zuschlägen den
Einheitspreis der Position (R-200 bis R-205, ``services.kalkulation``).
Beträge und Summen werden nicht gespeichert.

``Positionskalkulation`` gehört zu genau einer Position,
``Kalkulationsvorlage`` ist ein Stammdatum. Eine Vorlage wird in die
Kalkulation kopiert; spätere Änderungen an Vorlage oder Katalog ändern keine
bestehende Kalkulation, damit ein versendetes Angebot zu seiner Kalkulation
passt.
"""

from decimal import Decimal

from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models

from core.felder import MengenFeld, ProzentFeld
from core.optimistic_locking import ErhoehtElternversion, MitVersion
from core.rechenansatz import MAX_LAENGE

from . import einheit as einheit_tabelle
from .beleg import Belegposition, BelegTyp, Zeilenart

NICHT_NEGATIV = [MinValueValidator(Decimal('0'))]


class Abschnitt(models.TextChoices):
    MATERIAL = 'material', 'Material'
    LOHN = 'lohn', 'Löhne'
    FREMDLEISTUNG = 'fremdleistung', 'Fremdleistung'


class Bezug(models.TextChoices):
    """Wofür die Menge einer Zeile gilt: für eine Einheit der Position oder
    für die kalkulierte Menge."""

    EINHEIT = 'einheit', 'je Einheit'
    GESAMT = 'gesamt', 'gesamt'

    @classmethod
    def vorgabe(cls, abschnitt: str) -> str:
        """Material wird meist je Stück gerechnet, Stunden für die ganze
        Position."""
        return cls.GESAMT if abschnitt == Abschnitt.LOHN else cls.EINHEIT


#: Belegarten mit Kalkulation. Alle übrigen übernehmen den Preis.
MIT_KALKULATION = (BelegTyp.ANGEBOT, BelegTyp.AUFTRAG)


class KalkulationBasis(MitVersion):
    """Zuschläge je Abschnitt; gemeinsam für Kalkulation und Vorlage."""

    zuschlag_material = ProzentFeld(
        'Zuschlag Material (%)', default=Decimal('0'),
        validators=NICHT_NEGATIV)
    zuschlag_lohn = ProzentFeld(
        'Zuschlag Löhne (%)', default=Decimal('0'), validators=NICHT_NEGATIV)
    zuschlag_fremdleistung = ProzentFeld(
        'Zuschlag Fremdleistung (%)', default=Decimal('0'),
        validators=NICHT_NEGATIV)

    class Meta:
        abstract = True

    def zuschlag(self, abschnitt: str) -> Decimal:
        return getattr(self, f'zuschlag_{abschnitt}')


class KalkulationszeileBasis(ErhoehtElternversion):
    """Zeile einer Kalkulation oder Vorlage."""

    abschnitt = models.CharField('Abschnitt', max_length=15, choices=Abschnitt)
    reihenfolge = models.PositiveIntegerField('Reihenfolge', default=0)
    #: Herkunft, um Preise auf Anforderung neu einzulesen. Die Werte der
    #: Zeile sind Kopien.
    katalogposition = models.ForeignKey(
        'faktura.Katalogposition', on_delete=models.SET_NULL,
        null=True, blank=True, related_name='+',
        verbose_name='Katalogposition')
    bezeichnung = models.CharField('Bezeichnung', max_length=300)
    bezug = models.CharField(
        'Menge gilt', max_length=10, choices=Bezug, default=Bezug.EINHEIT)
    menge = MengenFeld('Menge', default=Decimal('1'),
                       validators=NICHT_NEGATIV)
    #: Rechnung, aus der die Menge entstand (``core.rechenansatz``).
    menge_ansatz = models.CharField(
        'Rechnung zur Menge', max_length=MAX_LAENGE, blank=True, default='',
        db_comment='Leer, wenn eine Zahl eingegeben wurde.')
    einheit = models.CharField(
        'Einheit', max_length=3, default=einheit_tabelle.VORGABE,
        validators=[einheit_tabelle.pruefen],
        db_comment='UN/ECE-Code (Recommendation 20/21), Anzeigetext in '
                   'faktura_einheit.')
    verschnitt = ProzentFeld(
        'Verschnitt (%)', default=Decimal('0'), validators=NICHT_NEGATIV)
    preis = models.DecimalField(
        'Preis netto', max_digits=14, decimal_places=4, default=Decimal('0'),
        validators=NICHT_NEGATIV,
        db_comment='Je Einheit der Zeile, vor Zuschlag.')
    preis_ansatz = models.CharField(
        'Rechnung zum Preis', max_length=MAX_LAENGE, blank=True, default='',
        db_comment='Leer, wenn eine Zahl eingegeben wurde.')
    #: Leer: Zuschlag des Abschnitts. 0 ist eine Angabe und schließt ihn aus.
    zuschlag = ProzentFeld(
        'Zuschlag (%)', null=True, blank=True, validators=NICHT_NEGATIV,
        db_comment='NULL: Zuschlag des Abschnitts.')
    bemerkung = models.CharField(
        'Bemerkung', max_length=200, blank=True, default='')

    class Meta:
        abstract = True

    def __str__(self) -> str:
        return self.bezeichnung

    @property
    def bezug_anzeige(self) -> str:
        """„je Stk“ mit der Einheit der Position, sonst der Text der
        Auswahl."""
        einheit = self.kopf.einheit_anzeige
        if self.bezug == Bezug.EINHEIT and einheit:
            return f'je {einheit}'
        return self.get_bezug_display()

    @property
    def geltender_zuschlag(self) -> Decimal:
        """Eigener Zuschlag, sonst der des Abschnitts."""
        if self.zuschlag is None:
            return self.kopf.zuschlag(self.abschnitt)
        return self.zuschlag


class Kalkulationsvorlage(KalkulationBasis):
    name = models.CharField('Name', max_length=100, unique=True)
    einheit = models.CharField(
        'Einheit der Position', max_length=3,
        default=einheit_tabelle.VORGABE,
        validators=[einheit_tabelle.pruefen],
        db_comment='UN/ECE-Code der Position, für die die Vorlage gedacht '
                   'ist.')
    notiz = models.TextField('Notizen', blank=True, default='')

    class Meta:
        verbose_name = 'Kalkulationsvorlage'
        verbose_name_plural = 'Kalkulationsvorlagen'
        ordering = ['name']

    def __str__(self) -> str:
        return self.name

    @property
    def einheit_anzeige(self) -> str:
        return einheit_tabelle.anzeige(self.einheit)


class Vorlagenzeile(KalkulationszeileBasis):
    version_eltern = ('vorlage',)

    vorlage = models.ForeignKey(
        Kalkulationsvorlage, on_delete=models.CASCADE, related_name='zeilen',
        verbose_name='Vorlage')

    class Meta:
        verbose_name = 'Zeile der Kalkulationsvorlage'
        verbose_name_plural = 'Zeilen der Kalkulationsvorlage'
        ordering = ['reihenfolge', 'pk']

    @property
    def kopf(self) -> Kalkulationsvorlage:
        return self.vorlage


class Positionskalkulation(KalkulationBasis):
    """Kalkulation genau einer Leistungsposition.

    Änderbar wie die Position: ``save()`` und ``delete()`` scheitern am
    festgeschriebenen Beleg mit ``BelegNichtAenderbar``.
    """

    position = models.OneToOneField(
        Belegposition, on_delete=models.CASCADE, related_name='kalkulation',
        verbose_name='Position')
    #: Menge, für die gerechnet wurde; teilt die Zeilen mit Bezug "gesamt".
    #: Folgt der Menge der Position nicht von selbst, weil Stunden für 20
    #: Stück nicht für 60 gelten.
    menge = MengenFeld(
        'Kalkulierte Menge',
        validators=[MinValueValidator(Decimal('0.000001'))])
    vorlage_name = models.CharField(
        'Aus Vorlage', max_length=100, blank=True, default='', editable=False,
        db_comment='Name der Vorlage beim Übernehmen, als Text.')

    class Meta:
        verbose_name = 'Kalkulation'
        verbose_name_plural = 'Kalkulationen'
        constraints = [
            models.CheckConstraint(
                condition=models.Q(menge__gt=0),
                name='kalkulation_menge_groesser_null',
                violation_error_message='Die kalkulierte Menge muss größer '
                                        'als 0 sein.'),
        ]

    def __str__(self) -> str:
        return str(self.position)

    @property
    def einheit_anzeige(self) -> str:
        return self.position.einheit_anzeige

    def clean(self):
        super().clean()
        if self.position_id is None:
            return
        if (self.position.zeilenart != Zeilenart.LEISTUNG
                or self.position.beleg.typ not in MIT_KALKULATION):
            raise ValidationError('Kalkulieren lassen sich nur Leistungen in '
                                  'Angebot und Auftrag.')

    def save(self, *args, **kwargs):
        self.position._pruefe_aenderbarkeit()
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        self.position._pruefe_aenderbarkeit()
        return super().delete(*args, **kwargs)


class Kalkulationszeile(KalkulationszeileBasis):
    version_eltern = ('kalkulation',)

    kalkulation = models.ForeignKey(
        Positionskalkulation, on_delete=models.CASCADE, related_name='zeilen',
        verbose_name='Kalkulation')

    class Meta:
        verbose_name = 'Kalkulationszeile'
        verbose_name_plural = 'Kalkulationszeilen'
        ordering = ['reihenfolge', 'pk']

    @property
    def kopf(self) -> Positionskalkulation:
        return self.kalkulation

    def save(self, *args, **kwargs):
        self.kalkulation.position._pruefe_aenderbarkeit()
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        self.kalkulation.position._pruefe_aenderbarkeit()
        return super().delete(*args, **kwargs)
