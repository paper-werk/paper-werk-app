"""Leistungskatalog und Textbausteine, aus denen Belege kopieren.
Spätere Änderungen wirken nicht auf bestehende Belege."""

from decimal import Decimal

from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import Case, F, Q, Value, When
from django.db.models.functions import Round
from django.utils import timezone

from core import rechnen
from core.felder import ProzentFeld
from core.optimistic_locking import ErhoehtElternversion

from . import einheit as einheit_tabelle
from . import steuersatz as steuersatz_tabelle
from .beleg import BelegStatus, BelegTyp


class TextbausteinVerwendung(models.TextChoices):
    #: Text auf dem Beleg über oder unter den Positionen; die Stelle ergibt
    #: sich beim Einfügen.
    BELEGTEXT = 'belegtext', 'Text auf dem Beleg'
    #: Anschreiben beim Versand per E-Mail, die einzige Verwendung mit
    #: Platzhaltern, weil es bei jedem Versand neu entsteht.
    MAIL = 'mail', 'Anschreiben beim Versand'


#: Zulässige Platzhalter in Mail-Bausteinen, bewusst wenige, um keine
#: eigene Template-Sprache zu bauen.
MAIL_PLATZHALTER = {
    'nummer': 'Die Belegnummer, z. B. RE-2026-0098',
    'beleg': 'Die Bezeichnung: "Rechnung" am Entwurf, danach mit Nummer',
    'empfaenger': 'Der Name des Empfängers',
    'betrag': 'Der Bruttobetrag mit Währung',
    'firma': 'Der Name der eigenen Firma',
}


class Textbaustein(models.Model):
    """Wiederkehrende Texte, vom Betrieb gepflegt.

    Wird in den Beleg kopiert; daher kein Fremdschlüssel vom Beleg hierher.
    """

    name = models.CharField(
        'Name', max_length=100, unique=True,
        help_text='Der Name in der Auswahlliste, kurz und wiedererkennbar.',
    )
    verwendung = models.CharField(
        'Verwendung', max_length=20, choices=TextbausteinVerwendung,
        help_text='Bestimmt, in welcher Auswahlliste der Baustein erscheint. '
                  'Beim Anschreiben sind Platzhalter erlaubt: '
                  '{nummer}, {beleg}, {empfaenger}, {betrag}, {firma}.',
    )
    #: Belegart, leer für alle, weil "Anbei unsere Rechnung" nur zur
    #: Rechnung passt, eine Grußformel zu jeder Belegart.
    belegart = models.CharField(
        'Belegart', max_length=20, choices=BelegTyp, blank=True, default='',
        help_text='Leer lassen, wenn der Baustein für jede Belegart taugt. '
                  'Sonst erscheint er nur dort.',
    )
    text = models.TextField('Text')

    class Meta:
        verbose_name = 'Textbaustein'
        verbose_name_plural = 'Textbausteine'
        ordering = ['name']

    def __str__(self) -> str:
        return self.name

    @classmethod
    def fuer(cls, verwendung: str, belegart: str = ''):
        """Bausteine dieser Verwendung, die zur Belegart passenden vor den
        allgemeinen. Ohne ``belegart`` alle."""
        gefunden = cls.objects.filter(verwendung=verwendung)
        if not belegart:
            return gefunden
        return (gefunden.filter(models.Q(belegart=belegart) |
                                models.Q(belegart=''))
                # Leere Belegart ist der kleinste Wert; absteigend stehen
                # die spezifischen zuerst.
                .order_by('-belegart', 'name'))

    def gefuellt(self, **werte) -> str:
        """Der Text mit eingesetzten Platzhaltern.

        Ein unbekannter Platzhalter (``{Betrag}``) bleibt unverändert stehen
        und löst keine Exception aus, damit er im Text sichtbar wird.
        """
        try:
            return self.text.format(**werte)
        except (KeyError, IndexError, ValueError):
            return self.text


def verkaufspreis(*, fester_preis: Decimal | None,
                  einkaufspreis: Decimal | None,
                  aufschlag: Decimal | None) -> Decimal | None:
    """Geltender Verkaufspreis (R-199): der feste Preis, sonst Einkaufspreis
    plus Aufschlag, kaufmännisch auf Cent; ohne beide ``None``.

    Dieselbe Regel steht als ``VERKAUFSPREIS`` in der Datenbank. Hier für
    Werte, die noch nicht gespeichert sind."""
    if fester_preis is not None:
        return fester_preis
    if einkaufspreis is None:
        return None
    return rechnen.auf_cent(
        einkaufspreis * (100 + (aufschlag or Decimal('0'))) / 100)


#: R-199 als Ausdruck der Spalte ``einzelpreis``. ``ROUND`` auf ``numeric``
#: rundet in PostgreSQL die Hälfte von der Null weg, wie ``rechnen.auf_cent``.
#: Mal 0,01 statt durch 100, weil die Division die Nachkommastellen begrenzt.
VERKAUFSPREIS = Case(
    When(fester_preis__isnull=False, then=F('fester_preis')),
    When(Q(einkaufspreis__isnull=False) & Q(aufschlag__isnull=False),
         then=Round(F('einkaufspreis')
                    * (Value(Decimal('100')) + F('aufschlag'))
                    * Value(Decimal('0.01')), precision=2)),
    default=Round(F('einkaufspreis'), precision=2),
    output_field=models.DecimalField(max_digits=12, decimal_places=2),
)


#: Einkaufspreis und Aufschlag sehen und ändern. Gilt auch für die Herkunft
#: des Verkaufspreises und die Vorgabe an der Firma.
RECHT_EINKAUFSPREISE = 'faktura.einkaufspreise_katalogposition'


class KatalogpositionQuerySet(models.QuerySet):

    def auswaehlbar(self):
        """Ohne ausgeblendete. Ein künftiges ``ausgeblendet_am`` sperrt noch
        nicht."""
        return self.filter(Q(ausgeblendet_am__isnull=True)
                           | Q(ausgeblendet_am__gt=timezone.localdate()))


class Katalogposition(models.Model):
    """Leistungskatalog: eigene Leistungen und Artikel der Lieferanten, für
    Belege und für die Leistungserfassung.

    Ein Artikel hat einen ``lieferant``, eine eigene Leistung keinen. Die
    Belegposition übernimmt die Werte als Kopie; deshalb kein
    Fremdschlüssel von dort hierher.
    """

    # Optional und unique. Leer als NULL, weil zwei NULL in einem
    # Unique-Index nicht kollidieren.
    nummer = models.CharField(
        'Eigene Nummer', max_length=30, unique=True, null=True, blank=True,
        help_text='Optional, muss eindeutig sein.',
        db_comment='Freiwillig und eindeutig. NULL statt Leerstring, damit '
                   'mehrere Positionen ohne Nummer nebeneinander bestehen.',
    )
    bezeichnung = models.CharField('Bezeichnung', max_length=300)
    #: PROTECT, weil der Schlüssel eines Artikels den Lieferanten enthält.
    lieferant = models.ForeignKey(
        'faktura.Kontakt', on_delete=models.PROTECT, null=True, blank=True,
        limit_choices_to={'ist_lieferant': True},
        related_name='katalogpositionen', verbose_name='Lieferant',
        help_text='Leer bei eigenen Leistungen.',
        db_comment='Leer bei eigenen Leistungen.',
    )
    fremdschluessel = models.CharField(
        'Artikelnummer', max_length=50, blank=True, default='',
        db_index=True,
        db_comment='Vorgabe für Belegposition.fremdschluessel. Mit lieferant '
                   'und verpackungseinheit der Schlüssel eines Artikels.',
    )
    # Leerstring statt NULL, weil zwei NULL im Unique-Index nicht
    # kollidieren und derselbe Artikel sonst doppelt entstünde.
    verpackungseinheit = models.CharField(
        'Verpackungseinheit', max_length=50, blank=True, default='',
        help_text='Optional, unterscheidet Artikel mit gleicher Nummer.',
    )
    #: Ausführliche Leistungsbeschreibung unter der Bezeichnung.
    langtext = models.TextField('Langtext', blank=True, default='')
    #: UN/ECE-Code (``einheit.py``); bestimmt auch die Erfassungsart.
    einheit = models.CharField(
        'Einheit', max_length=3, default=einheit_tabelle.VORGABE,
        validators=[einheit_tabelle.pruefen],
        db_comment='UN/ECE-Code (Recommendation 20/21), Anzeigetext und '
                   'Erfassungsart in faktura_einheit.',
    )

    # ── Preise (R-199) ────────────────────────────────────────────────────

    einkaufspreis = models.DecimalField(
        'Einkaufspreis netto', max_digits=14, decimal_places=4,
        null=True, blank=True, validators=[MinValueValidator(Decimal('0'))],
        help_text='Je Einheit, abzüglich Rabatt.',
    )
    aufschlag = ProzentFeld(
        'Aufschlag (%)', null=True, blank=True,
        validators=[MinValueValidator(Decimal('0'))],
    )
    fester_preis = models.DecimalField(
        'VK manuell', max_digits=12, decimal_places=2, null=True, blank=True,
        help_text='Ersetzt den berechneten VK (EK + Aufschlag).',
        db_comment='Vorrang vor einkaufspreis und aufschlag. NULL bedeutet '
                   'berechnet.',
    )
    #: Geltender Verkaufspreis. Von der Datenbank berechnet, damit er ohne
    #: Nachrechnen auch nach ``update()`` und ``bulk_create`` stimmt und
    #: sortierbar ist. Vor dem ersten Speichern nicht lesbar.
    einzelpreis = models.GeneratedField(
        verbose_name='Verkaufspreis netto', expression=VERKAUFSPREIS,
        output_field=models.DecimalField(max_digits=12, decimal_places=2),
        db_persist=True,
        db_comment='Geltender Verkaufspreis: fester_preis, sonst '
                   'einkaufspreis plus aufschlag. NULL ohne Preis.',
    )
    steuersatz = models.CharField(
        'Steuersatz', max_length=5, default=steuersatz_tabelle.vorgabe,
    )

    # ── Für die Leistungserfassung ────────────────────────────────────────

    # Default an, weil die meisten Leistungen erfasst werden; reine
    # Angebotszeilen werden abgewählt.
    kontierbar = models.BooleanField(
        'In der Erfassung', default=True,
        help_text='Auswählbar in der Leistungserfassung.',
        db_comment='Erscheint diese Leistung in der Leistungserfassung? '
                   'Vorgabe an; abgewählt wird bei reinen Angebotszeilen.',
    )

    # ── Pflege ────────────────────────────────────────────────────────────

    ausgeblendet_am = models.DateField(
        'Ausgeblendet ab', null=True, blank=True,
        help_text='Ab diesem Datum nicht mehr auswählbar.',
    )
    aktualisiert_am = models.DateTimeField(
        'Aktualisiert am', null=True, blank=True, editable=False,
        db_comment='Letztes Speichern oder letzter Import, der den Artikel '
                   'enthielt, auch ohne Änderung.',
    )
    notiz = models.TextField('Notizen', blank=True, default='')

    objects = KatalogpositionQuerySet.as_manager()

    class Meta:
        verbose_name = 'Katalogposition'
        verbose_name_plural = 'Leistungskatalog'
        ordering = ['bezeichnung']
        permissions = [
            # Eigenes Recht, weil das Büro den Katalog pflegt, ohne die
            # Spanne des Betriebs zu sehen.
            ('einkaufspreise_katalogposition',
             'Kann Einkaufspreise und Aufschläge sehen und ändern'),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=['lieferant', 'fremdschluessel', 'verpackungseinheit'],
                condition=Q(lieferant__isnull=False) & ~Q(fremdschluessel=''),
                name='katalogposition_artikel_je_lieferant',
                violation_error_message='Diese Artikelnummer gibt es bei dem '
                                        'Lieferanten schon.',
            ),
        ]

    def __init__(self, *args, **kwargs):
        # Django nimmt den Wert eines GeneratedField an und verwirft ihn beim
        # Speichern; die Position stünde ohne Meldung ohne Preis da.
        if 'einzelpreis' in kwargs:
            raise TypeError('einzelpreis wird berechnet; fester_preis oder '
                            'einkaufspreis setzen.')
        super().__init__(*args, **kwargs)

    def __str__(self) -> str:
        return f'{self.nummer} {self.bezeichnung}' if self.nummer \
            else self.bezeichnung

    def save(self, *args, **kwargs):
        self.aktualisiert_am = timezone.now()
        if kwargs.get('update_fields') is not None:
            kwargs['update_fields'] = {*kwargs['update_fields'],
                                       'aktualisiert_am'}
        super().save(*args, **kwargs)

    def _pruefe_einheit(self) -> None:
        """Fest, solange nicht berechnete Leistung darauf erfasst ist, weil
        deren Zeit oder Menge in der neuen Einheit wegfiele."""
        if self.pk is None:
            return
        bisher = type(self).objects.filter(pk=self.pk).values_list(
            'einheit', flat=True).first()
        if bisher not in (None, self.einheit) and self.erfassung.filter(
                abgerechnet_in=None).exists():
            raise ValidationError({
                'einheit': 'Darauf ist Leistung erfasst und nicht berechnet. '
                           'Für eine andere Einheit eine neue Leistung '
                           'anlegen.'})

    def clean(self):
        """Die Abrechnung erfasster Leistung liest den Preis aus dem Katalog.
        Er ist deshalb Pflicht, solange die Position in der Erfassung steht
        oder abrechenbare Leistung auf sie erfasst ist."""
        super().clean()
        preis = verkaufspreis(fester_preis=self.fester_preis,
                              einkaufspreis=self.einkaufspreis,
                              aufschlag=self.aufschlag)
        if preis is not None and abs(preis) >= Decimal('1e10'):
            raise ValidationError('Der Verkaufspreis ist zu groß.')
        self._pruefe_einheit()
        if self.kontierbar:
            if preis is None:
                raise ValidationError({
                    'fester_preis': 'Preis eintragen oder „In der Erfassung“ '
                                    'abwählen.'})
            return
        if self.pk is None:
            return
        erfasst = self.erfassung.abzurechnen()
        # Auch bereits abgerechnete, weil ein Storno sie wieder öffnen kann.
        if preis is None and erfasst.exists():
            raise ValidationError({
                'fester_preis': 'Preis eintragen. Auf diese Leistung ist '
                                'Arbeit erfasst.'})
        # Wie ``erfassung.services.NOCH_NICHT_ABGERECHNET``; ``faktura``
        # importiert ``erfassung`` nicht.
        offen = erfasst.filter(
            Q(abgerechnet_in__isnull=True)
            | Q(abgerechnet_in__beleg__status=BelegStatus.ENTWURF))
        if (offen.exists() and type(self).objects.filter(
                pk=self.pk, kontierbar=True).exists()):
            raise ValidationError({
                'kontierbar': 'Noch nicht abgerechnete Leistung vorhanden. '
                              'Erst abrechnen oder die Position ausblenden.'})

    @property
    def artikel(self) -> str:
        """Lieferant, Artikelnummer und Packung; leer bei eigenen
        Leistungen."""
        if not self.lieferant_id:
            return ''
        return ' '.join(filter(None, [
            self.lieferant.name, self.fremdschluessel,
            self.verpackungseinheit]))

    @property
    def auswahltext(self) -> str:
        """Text in der Katalogsuche, mit dem Artikel, weil sich Packungen
        nur darin unterscheiden."""
        return ' · '.join(filter(None, [str(self), self.artikel]))

    @property
    def ist_ausgeblendet(self) -> bool:
        return (self.ausgeblendet_am is not None
                and self.ausgeblendet_am <= timezone.localdate())

    @property
    def berechneter_preis(self) -> Decimal | None:
        """Verkaufspreis ohne den manuellen VK (R-199)."""
        return verkaufspreis(fester_preis=None,
                             einkaufspreis=self.einkaufspreis,
                             aufschlag=self.aufschlag)

    @property
    def einheit_anzeige(self) -> str:
        return einheit_tabelle.anzeige(self.einheit)

    @property
    def erfassungsart(self) -> str:
        """Erfassungsart der Einheit (``Einheit.erfassungsart``)."""
        return einheit_tabelle.erfassungsart(self.einheit)


class Lieferantenrabatt(ErhoehtElternversion):
    """Rabatt auf den Listenpreis eines Lieferanten, je Rabattgruppe.

    Gelesen beim Einlesen einer Preisliste mit Listenpreisen (R-210). Der
    Katalog speichert weder Listenpreis noch Rabattgruppe; ein geänderter
    Rabatt wirkt deshalb erst mit dem nächsten Import.
    """

    version_eltern = ('lieferant',)

    lieferant = models.ForeignKey(
        'faktura.Kontakt', on_delete=models.CASCADE, related_name='rabatte',
        verbose_name='Lieferant')
    rabattgruppe = models.CharField(
        'Rabattgruppe', max_length=50, blank=True, default='',
        help_text='Wie in der Preisliste, etwa „1“ aus der Spalte '
                  '„Rabattgruppe“. Leer: gilt für alle Gruppen ohne eigene '
                  'Zeile.')
    rabatt = ProzentFeld(
        'Rabatt (%)', validators=[MinValueValidator(Decimal('0')),
                                  MaxValueValidator(Decimal('100'))])

    class Meta:
        verbose_name = 'Rabatt'
        verbose_name_plural = 'Rabatte auf Listenpreise'
        ordering = ['rabattgruppe']
        constraints = [
            models.UniqueConstraint(
                fields=['lieferant', 'rabattgruppe'],
                name='ein_rabatt_je_rabattgruppe',
                violation_error_message='Rabattgruppe ist schon '
                                        'eingetragen.'),
        ]

    def __str__(self) -> str:
        return (f'Rabattgruppe {self.rabattgruppe}' if self.rabattgruppe
                else 'Alle Gruppen')
