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
from django.db.models.signals import pre_delete
from django.dispatch import receiver
from django.utils import timezone
from simple_history.models import HistoricalRecords

from core.optimistic_locking import FELD, MitVersion
from erfassung.formate import MINUTEN_JE_TAG, dauer_zeigen

#: Recht, die Arbeitstage aller Personen zu sehen, anzulegen und zu ändern.
RECHT_ALLE = 'arbeitszeit.alle_verwalten'


MONATE = ['Januar', 'Februar', 'März', 'April', 'Mai', 'Juni', 'Juli',
          'August', 'September', 'Oktober', 'November', 'Dezember']


def monatsname(datum) -> str:
    """``Dezember 2026``."""
    return f'{MONATE[datum.month - 1]} {datum.year}'


class MonatGesperrt(ValidationError):
    """Schreibzugriff auf einen Arbeitstag in einem abgeschlossenen Monat.

    Unterklasse von ``ValidationError``, damit Formulare sie wie jede andere
    Ablehnung anzeigen; eigene Klasse, damit weitere Schreibwege (Übernahme
    vom Handy) sie gezielt fangen.
    """

    def __init__(self, datum):
        super().__init__(f'{monatsname(datum)} ist abgeschlossen.',
                         code='monat_gesperrt')
        self.datum = datum


def ist_gesperrt(datum) -> bool:
    """Ob der Monat von ``datum`` abgeschlossen ist."""
    return Monatsabschluss.objects.filter(
        monat=datum.replace(day=1), abgeschlossen=True).exists()


def monat_pruefen(datum) -> None:
    """Wirft ``MonatGesperrt``, wenn der Monat von ``datum`` abgeschlossen
    ist."""
    if datum is not None and ist_gesperrt(datum):
        raise MonatGesperrt(datum)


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

    Ist ``erzeugt`` gesetzt, hat ein Zusatz den Tag über
    ``abschluss.speichern`` angelegt. Der Admin des Kerns zeigt ihn dann nur
    an; Ändern und Löschen bleiben dem Zusatz über ``abschluss.speichern``
    und ``abschluss.loeschen``, damit Tag und Quelle übereinstimmen.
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
    text = models.TextField('Text', blank=True, default='')
    erzeugt = models.BooleanField(
        'Erzeugt', default=False, editable=False,
        db_comment='Von einem Zusatz über abschluss.speichern angelegt; im '
                   'Admin nur zur Ansicht.',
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

    def sperre_pruefen(self) -> None:
        """Wirft ``MonatGesperrt``, wenn das Datum oder, bei einem
        gespeicherten Tag, das bisherige Datum in einem abgeschlossenen Monat
        liegt. Das bisherige Datum zählt, damit ein Tag nicht aus einem
        abgeschlossenen Monat herausverschoben wird."""
        daten = {self.datum}
        if self.pk:
            daten.add(Arbeitstag.objects.filter(pk=self.pk)
                      .values_list('datum', flat=True).first())
        for datum in daten:
            monat_pruefen(datum)

    def save(self, *args, **kwargs):
        """Prüft die Monatssperre und setzt die Dauer. In ``save()``, weil
        auch Shell und spätere Services darüber schreiben.
        Löschen prüft ``delete()``."""
        self.sperre_pruefen()
        self.dauer_minuten = max(self.berechnete_dauer(), 0)
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        """Prüft die Monatssperre vor dem atomaren Block des Collectors, damit
        die Ablehnung die Transaktion des Aufrufers nicht abbricht."""
        monat_pruefen(self.datum)
        return super().delete(*args, **kwargs)

    def clean(self):
        """Monat nicht abgeschlossen, Ende nach Beginn, Pause kürzer als die
        Anwesenheit, ein Eintrag je Person und Tag.

        Die Eindeutigkeit wird hier geprüft und nicht nur über den
        Constraint, weil das Formular ohne Feld Person die Person nicht
        validiert und der Constraint sonst als IntegrityError endete.
        """
        if self.datum:
            try:
                self.sperre_pruefen()
            except MonatGesperrt as gesperrt:
                raise ValidationError({'datum': gesperrt.messages}) from None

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


@receiver(pre_delete, sender=Arbeitstag)
def _loeschen_pruefen(sender, instance, **kwargs):
    """Sperrt ``QuerySet.delete()``, das ``Model.delete()`` nicht aufruft.

    Die Exception entsteht im atomaren Block des Collectors; eine äußere
    Transaktion ist danach unbrauchbar. Die Sammelaktion des Admin erreicht
    diesen Weg nicht, weil ``has_delete_permission`` vorher ablehnt.
    """
    monat_pruefen(instance.datum)


class Monatsabschluss(models.Model):
    """Abschluss eines Monats der Arbeitszeit für den ganzen Betrieb.

    Ein Datensatz je Monat. Solange ``abgeschlossen`` gesetzt ist, lehnt
    ``Arbeitstag`` jedes Anlegen, Ändern und Löschen in diesem Monat ab,
    und nur dann gibt es die LODAS-Datei. Öffnen setzt ``abgeschlossen``
    zurück; der Datensatz bleibt. Jeder Wechsel steht mit Benutzer und
    Zeitpunkt in ``history``.
    """

    monat = models.DateField(
        'Monat', unique=True,
        db_comment='Erster Tag des Monats.',
    )
    abgeschlossen = models.BooleanField('Abgeschlossen', default=False)
    abgeschlossen_am = models.DateTimeField(
        'Abgeschlossen am', null=True, blank=True)
    abgeschlossen_von = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True,
        blank=True, related_name='+', verbose_name='Abgeschlossen von')
    geoeffnet_am = models.DateTimeField(
        'Geöffnet am', null=True, blank=True,
        db_comment='Letztes Öffnen; leer, solange nie geöffnet wurde.')
    geoeffnet_von = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True,
        blank=True, related_name='+', verbose_name='Geöffnet von')

    history = HistoricalRecords(verbose_name='Änderung des Monatsabschlusses')

    class Meta:
        verbose_name = 'Monatsabschluss'
        verbose_name_plural = 'Monatsabschlüsse'
        ordering = ['-monat']

    def __str__(self) -> str:
        return monatsname(self.monat)


class Monatslistendokument(models.Model):
    """PDF der Monatsliste einer Person, erzeugt beim Monatsabschluss.

    Ein Datensatz je Person und Abschluss: Wird ein Monat geöffnet und
    erneut abgeschlossen, kommt ein weiteres Dokument hinzu, das frühere
    bleibt. Die Archivfelder entsprechen denen von ``faktura.Beleg``:
    ``archiv_aufgabe`` zwischen Upload und Verarbeitung, danach
    ``archiv_id``.
    """

    benutzer = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
        related_name='monatslisten', verbose_name='Person')
    monat = models.DateField('Monat', db_comment='Erster Tag des Monats.')
    pdf = models.FileField('PDF', upload_to='arbeitszeit/%Y/%m/')
    pdf_sha256 = models.CharField(
        'Prüfsumme PDF', max_length=64,
        db_comment='SHA-256 der Datei beim Erzeugen.')
    erzeugt_am = models.DateTimeField('Erzeugt am', auto_now_add=True)
    archiv_aufgabe = models.CharField(
        'Archivaufgabe', max_length=64, blank=True,
        db_comment='Task-ID des Archivs zwischen Upload und Ergebnis '
                   '(nur Paperless).')
    archiv_id = models.PositiveIntegerField(
        'Archivdokument', null=True, blank=True)
    archiviert_am = models.DateTimeField('Archiviert am', null=True,
                                         blank=True)

    class Meta:
        verbose_name = 'Monatsliste im Archiv'
        verbose_name_plural = 'Monatslisten im Archiv'
        ordering = ['-monat', '-erzeugt_am']

    def __str__(self) -> str:
        return f'Monatsliste {monatsname(self.monat)}'
