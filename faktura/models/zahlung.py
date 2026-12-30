"""Zahlungseingänge und ihre Zuordnung auf Rechnungen.

Zahlungen sind eigene Datensätze, weil eine festgeschriebene Rechnung
unveränderlich ist; ihr Zahlungsstand wird berechnet
(``Beleg.offener_betrag``). Zahlung und Rechnung stehen in n:m-Beziehung:
Eine Sammelüberweisung begleicht mehrere Rechnungen, eine Rate einen Teil.
"""

from decimal import Decimal

from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models

from core.optimistic_locking import ErhoehtElternversion, MitVersion

from .beleg import Beleg, BelegStatus, BelegTyp, Rechnungsart
from .stammdaten import Kontakt


class Zahlungsart(models.TextChoices):
    """Zahlungsart, nur zur Information, ohne Einfluss auf Berechnungen."""

    UEBERWEISUNG = 'ueberweisung', 'Überweisung'
    LASTSCHRIFT = 'lastschrift', 'Lastschrift'
    BAR = 'bar', 'Bar'
    KARTE = 'karte', 'Karte'
    VERRECHNUNG = 'verrechnung', 'Verrechnung'


class Zahlung(MitVersion):
    """Zahlungseingang, brutto wie auf dem Kontoauszug.

    Die Zahlung enthält den Betrag laut Auszug, die Zuordnungen verteilen
    ihn. Nicht Zugeordnetes erscheint als Rest, damit eine übersehene
    Rechnung einer Sammelüberweisung nicht gemahnt wird.

    ``erstattet`` ist der an den Zahler zurücküberwiesene Teil, etwa eine
    Überzahlung. Er mindert den Rest und wirkt nicht auf Rechnungen. Die
    Rückzahlung ist kein eigener Datensatz, weil Paper-Werk keine Ausgänge
    führt und eine negative Zahlung keiner Rechnung zugeordnet werden kann.
    """

    datum = models.DateField(
        'Zahlungsdatum',
        help_text='Wertstellung laut Auszug',
    )
    betrag = models.DecimalField(
        'Betrag', max_digits=12, decimal_places=2,
        validators=[MinValueValidator(Decimal('0.00'))],
        help_text='Betrag laut Auszug. 0, wenn der Kunde alles einbehält',
        db_comment='Der Betrag laut Auszug, die Sollgröße. Die Summe der '
                   'Zuordnungen darf ihn nicht überschreiten; was fehlt, '
                   'steht als Rest am Kopf.',
    )
    zahlungsart = models.CharField(
        'Zahlungsart', max_length=20, choices=Zahlungsart,
        default=Zahlungsart.UEBERWEISUNG,
    )
    #: Zahler, nur für die Navigation. Die beglichene Rechnung ergibt sich
    #: aus der Zuordnung, weil etwa eine Hausverwaltung für Eigentümer zahlt.
    kunde = models.ForeignKey(
        Kontakt,
        on_delete=models.PROTECT,
        related_name='zahlungen',
        limit_choices_to={'ist_kunde': True},
        verbose_name='Kunde',
        null=True, blank=True,
        help_text='Zuordnung Kunde zu diesem Zahlungseingang (optional)',
    )
    zahlername = models.CharField(
        'Name laut Auszug', max_length=200, blank=True, default='',
        help_text='Name laut Kontoauszug. Kann abweichen',
    )
    verwendungszweck = models.TextField(
        'Verwendungszweck', blank=True, default='',
    )
    #: ID aus dem Kontoauszug, damit ein wiederholter Import keine Duplikate
    #: erzeugt. Leer als NULL, weil manuell erfasste Zahlungen keine ID haben
    #: und die Spalte unique ist.
    referenz = models.CharField(
        'Referenz', max_length=100, null=True, blank=True, unique=True,
        help_text='Eindeutige Kennung aus dem Kontoauszug. Wird beim Import '
                  'gesetzt und bleibt sonst leer.',
    )
    erstattet = models.DecimalField(
        'Erstattet', max_digits=12, decimal_places=2,
        default=Decimal('0.00'),
        validators=[MinValueValidator(Decimal('0.00'))],
        help_text='An den Zahler zurücküberwiesen, etwa eine Überzahlung. '
                  'Datum und Grund in die Notiz.',
        db_comment='Zurückgezahlter Teil von betrag, keiner Rechnung '
                   'zugeordnet. Zuordnungen plus erstattet höchstens betrag.',
    )
    notiz = models.TextField('Notiz', blank=True, default='')
    erfasst_am = models.DateTimeField('Erfasst am', auto_now_add=True)

    class Meta:
        verbose_name = 'Zahlung'
        verbose_name_plural = 'Zahlungen'
        ordering = ['-datum', '-pk']

    def __str__(self) -> str:
        wer = self.zahlername or (self.kunde.name if self.kunde_id else 'unbekannt')
        return f'{self.datum} {wer} {self.betrag}'

    @property
    def zugeordnet(self) -> Decimal:
        """Auf Rechnungen verteilter Betrag der Zahlung, ohne Skonto, das die
        Zahlung nicht verbraucht."""
        return sum((z.betrag for z in self.zuordnungen.all()), Decimal('0.00'))

    @property
    def rest(self) -> Decimal:
        """Weder zugeordneter noch erstatteter Betrag, nie negativ
        (``clean``, ``Zahlungszuordnung.clean``)."""
        return self.betrag - self.zugeordnet - self.erstattet

    def clean(self):
        """Höchstens der Betrag laut Auszug erstattet."""
        super().clean()
        if (self.betrag is not None and self.erstattet
                and self.erstattet > self.betrag):
            raise ValidationError({
                'erstattet': f'Erstattet werden höchstens die {self.betrag} '
                             f'EUR der Zahlung.',
            })

    @property
    def ist_verteilt(self) -> bool:
        return self.rest == 0


class Zahlungszuordnung(ErhoehtElternversion):
    """Teil einer Zahlung, der eine Rechnung begleicht.

    ``betrag`` ist der verbrauchte Teil der Zahlung, ``skonto`` mindert die
    Forderung zusätzlich ohne Überweisung; zusammen ergeben sie
    ``ausgleich``. Skonto wird manuell erfasst, weil eine Unterzahlung
    Skonto, Mängelabzug oder Fehler sein kann. Eine Ausbuchung ohne Zahlung
    gehört in eine Rechnungskorrektur.

    ``kuerzung`` gibt es nur beim Abschlag: Der Kunde erkennt einen Teil
    noch nicht an, der Betrieb fordert ihn mit dem nächsten Abschlag oder der
    Schlussrechnung. Anders als Skonto wird er nicht erlassen; er schließt
    nur den offenen Posten, damit nicht gemahnt wird, was anderweitig
    gefordert ist.

    ``einbehalten`` gibt es nur an Schluss- und Teilschlussrechnungen: ein
    vereinbarter Einbehalt des Kunden, etwa für Mängelansprüche. Er
    schließt den offenen Posten wie die Kürzung, weil er erst später fällig
    wird, und bleibt Forderung (``services.einbehalten``).
    ``einbehalten_bis`` ist das Ende der Frist, danach gilt er als frei.
    Die Auszahlung erfasst ``services.einbehalt_auszahlen``.
    """

    #: Inline-Änderungen inkrementieren die Version des Elternobjekts.
    version_eltern = ('zahlung',)

    zahlung = models.ForeignKey(
        Zahlung,
        on_delete=models.CASCADE,
        related_name='zuordnungen',
        verbose_name='Zahlung',
    )
    beleg = models.ForeignKey(
        Beleg,
        on_delete=models.PROTECT,
        related_name='zahlungszuordnungen',
        verbose_name='Rechnung',
    )
    betrag = models.DecimalField(
        'Betrag', max_digits=12, decimal_places=2,
        validators=[MinValueValidator(Decimal('0.00'))],
        help_text='Was von dieser Zahlung auf diese Rechnung entfällt.',
    )
    skonto = models.DecimalField(
        'Skonto', max_digits=12, decimal_places=2, default=Decimal('0.00'),
        validators=[MinValueValidator(Decimal('0.00'))],
        help_text='Zusätzlicher Abzug, nicht überwiesen. Mindert die '
                  'Forderung, nicht die Zahlung.',
        db_comment='Kein Geld: der vereinbarte Abzug. Zusammen mit betrag '
                   'ergibt er, was die Rechnung ausgleicht.',
    )
    kuerzung = models.DecimalField(
        'Gekürzt', max_digits=12, decimal_places=2, default=Decimal('0.00'),
        validators=[MinValueValidator(Decimal('0.00'))],
        help_text='Nur bei Abschlagsrechnungen: vom Kunden noch nicht '
                  'anerkannter Betrag. Schließt den offenen Posten; die '
                  'Schlussrechnung fordert ihn erneut.',
        db_comment='Kein Geld und nicht erlassen; verschoben in einen '
                   'späteren Abschlag oder die Schlussrechnung. Zählt zum '
                   'Ausgleich, nicht zum Vereinnahmten.',
    )
    einbehalten = models.DecimalField(
        'Einbehalten', max_digits=12, decimal_places=2,
        default=Decimal('0.00'),
        validators=[MinValueValidator(Decimal('0.00'))],
        help_text='Nur bei Schluss- und Teilschlussrechnungen: vereinbarter '
                  'Einbehalt des Kunden, etwa für Mängelansprüche. Schließt '
                  'den offenen Posten, wird nicht gemahnt.',
        db_comment='Kein Geld und nicht erlassen; später fällig. Zählt zum '
                   'Ausgleich, nicht zum Vereinnahmten.',
    )
    einbehalten_bis = models.DateField(
        'Einbehalten bis', null=True, blank=True,
        help_text='Ende der Frist laut Vertrag. Danach steht der Einbehalt '
                  'auf der Startseite.',
        db_comment='Letzter Tag, an dem der Kunde einbehalten darf. NULL: '
                   'kein Einbehalt oder Frist nicht erfasst.',
    )
    notiz = models.TextField('Notiz', blank=True, default='')

    class Meta:
        verbose_name = 'Zahlungszuordnung'
        verbose_name_plural = 'Zahlungszuordnungen'
        ordering = ['beleg__nummer', 'pk']
        constraints = [
            # Eine Zeile je Paar, damit ein doppelter Submit die Rechnung
            # nicht doppelt ausgleicht.
            models.UniqueConstraint(
                fields=['zahlung', 'beleg'],
                name='eine_zuordnung_je_zahlung_und_beleg',
                violation_error_message=(
                    'Diese Rechnung steht bei dieser Zahlung schon einmal. '
                    'Bitte den vorhandenen Betrag ändern statt eine zweite '
                    'Zeile anzulegen.'),
            ),
            models.CheckConstraint(
                condition=(models.Q(betrag__gt=0) | models.Q(skonto__gt=0)
                           | models.Q(kuerzung__gt=0)
                           | models.Q(einbehalten__gt=0)),
                name='zuordnung_traegt_einen_betrag',
                violation_error_message=(
                    'Eine Zuordnung über null Euro sagt nichts. Bitte einen '
                    'Betrag, einen Skontoabzug, eine Kürzung oder einen '
                    'Einbehalt eintragen.'),
            ),
        ]

    def __str__(self) -> str:
        return f'{self.beleg.nummer or "Entwurf"}: {self.ausgleich}'

    @property
    def ausgleich(self) -> Decimal:
        """Ausgleich der Rechnung durch diese Zeile: Zahlung, Skonto,
        Kürzung und Einbehalt (R-144)."""
        return self.betrag + self.skonto + self.kuerzung + self.einbehalten

    @property
    def vereinnahmt(self) -> Decimal:
        """Endgültig ausgeglichener Teil: Zahlung plus Skonto ohne Kürzung;
        diesen Betrag setzt die Schlussrechnung ab."""
        return self.betrag + self.skonto

    #: Vom Formset gesetzt, das alle Zeilen der Zahlung zusammen prüft. Hier
    #: zählten die übrigen Zeilen mit ihrem Stand in der Datenbank.
    verteilung_geprueft = False

    def save(self, *args, **kwargs):
        """Ohne Einbehalt keine Frist."""
        if not self.einbehalten:
            self.einbehalten_bis = None
        super().save(*args, **kwargs)

    def _gleicht_nicht_mehr_aus(self) -> bool:
        """Ob eine gespeicherte Zeile höchstens so viel ausgleicht wie bisher.
        Sie bleibt zulässig, auch wenn der offene Betrag danach gesunken ist,
        etwa durch die Schlussrechnung zum Abschlag oder einen Nachlass; sonst
        ließe sich an der ganzen Zahlung nichts mehr sichern."""
        bisher = (type(self).objects.filter(pk=self.pk, beleg_id=self.beleg_id)
                  .first() if self.pk else None)
        return (bisher is not None and self.ausgleich <= bisher.ausgleich
                # Eine Kürzung nicht in Gezahltes umbuchen; den gekürzten Teil
                # fordert die Schlussrechnung.
                and self.vereinnahmt <= bisher.vereinnahmt)

    def absetzung(self):
        """Festgeschriebene Rechnung, die den gespeicherten Abschlag dieser
        Zeile absetzt, sonst ``None``.

        Abgesetzt ist, was bei ihrem Festschreiben gezahlt war. Danach darf
        die Zahlung am Abschlag nicht sinken: Der frei gewordene Betrag ließe
        sich der Schlussrechnung zuordnen und zählte zweimal.
        """
        from .. import services

        bisher = (type(self).objects.select_related('beleg')
                  .filter(pk=self.pk).first() if self.pk else None)
        if (bisher is None
                or bisher.beleg.rechnungsart != Rechnungsart.ABSCHLAG):
            return None
        return services.absetzende_rechnung(bisher.beleg)

    def _pruefe_absetzung(self) -> None:
        bisher = (type(self).objects.filter(pk=self.pk).first()
                  if self.pk else None)
        if bisher is None or self.betrag is None or (
                self.beleg_id == bisher.beleg_id
                and self.vereinnahmt >= bisher.vereinnahmt):
            return
        if rechnung := self.absetzung():
            raise ValidationError({
                'betrag': f'{rechnung} setzt den Abschlag mit dieser Zahlung '
                          f'ab. Für eine Änderung zuerst diese stornieren.'})

    def _pruefe_kuerzung(self) -> None:
        """Eine Kürzung nicht nachträglich erhöhen, wenn seither eine
        Teilschlussrechnung einen Teil des Abschlags abgesetzt hat: Welcher
        Teil auf sie überging, ergibt sich aus dem Zeitpunkt der Zahlung
        (``services.uebergegangene_forderung``)."""
        bisher = (type(self).objects.filter(pk=self.pk, beleg=self.beleg_id)
                  .first() if self.pk else None)
        if (bisher is None or self.kuerzung is None
                or self.kuerzung <= bisher.kuerzung):
            return
        teilschluss = Beleg.objects.filter(
            positionen__abgesetzte_position__beleg=self.beleg_id,
            typ=BelegTyp.RECHNUNG, status=BelegStatus.FESTGESCHRIEBEN,
            festgeschrieben_am__gt=self.zahlung.erfasst_am,
        ).order_by('pk').first()
        if teilschluss is not None:
            raise ValidationError({
                'kuerzung': f'{teilschluss} setzt einen Teil des Abschlags '
                            f'ab. Die Kürzung als neue Zahlung über 0,00 EUR '
                            f'erfassen.'})

    def clean(self):
        """Nur auf festgeschriebene Rechnungen, höchstens der überwiesene
        Betrag verteilt, höchstens der offene ausgeglichen.

        Die Summen schließen die eigene Zeile aus, damit eine Änderung nicht
        doppelt zählt.
        """
        self._pruefe_absetzung()
        self._pruefe_kuerzung()
        if self.beleg_id:
            if self.beleg.typ != BelegTyp.RECHNUNG:
                raise ValidationError({
                    'beleg': 'Zahlungen lassen sich nur Rechnungen zuordnen.',
                })
            if self.beleg.status == BelegStatus.ENTWURF:
                raise ValidationError({
                    'beleg': 'Auf einen Entwurf wird nicht gezahlt; die '
                             'Rechnung muss festgeschrieben sein.',
                })
            # Zuordnungen aus der Zeit vor der Sperre in
            # ``rechnung_korrigieren`` lassen sich nur löschen.
            if self.beleg.status == BelegStatus.STORNIERT:
                raise ValidationError({
                    'beleg': f'{self.beleg} ist storniert. Zuordnung '
                             f'löschen und die Zahlung der Neufassung '
                             f'zuordnen.',
                })
            if (self.kuerzung and self.kuerzung > 0
                    and self.beleg.rechnungsart != Rechnungsart.ABSCHLAG):
                raise ValidationError({
                    'kuerzung': 'Gekürzt wird nur ein Abschlag: Nur dort '
                                'fordert die Schlussrechnung den Betrag '
                                'erneut. Bei einer anderen Rechnung ist ein '
                                'endgültiger Abzug Skonto oder eine '
                                'Rechnungskorrektur.',
                })
            if (self.einbehalten and self.einbehalten > 0
                    and self.beleg.rechnungsart not in (
                        Rechnungsart.SCHLUSS, Rechnungsart.TEILSCHLUSS)):
                raise ValidationError({
                    'einbehalten': 'Einbehalten wird nur an einer Schluss- '
                                   'oder Teilschlussrechnung. Am Abschlag '
                                   'gilt der Sicherheitseinbehalt des '
                                   'Projekts.',
                })

        # Gegen Tippfehler im Jahr; ein vergangenes Datum gälte sofort als
        # frei.
        if (self.einbehalten and self.einbehalten_bis and self.zahlung_id
                and self.zahlung.datum
                and self.einbehalten_bis < self.zahlung.datum):
            raise ValidationError({
                'einbehalten_bis': 'Das Datum liegt vor dem Zahlungseingang.',
            })

        if (self.zahlung_id and self.betrag is not None
                and not self.verteilung_geprueft):
            # Erstattet vom Elternobjekt, im Admin mit dem Wert aus dem
            # Formular.
            andere = self.zahlung.zuordnungen.exclude(pk=self.pk)
            verteilt = (sum((z.betrag for z in andere), Decimal('0.00'))
                        + (self.zahlung.erstattet or Decimal('0.00')))
            if verteilt + self.betrag > self.zahlung.betrag:
                frei = self.zahlung.betrag - verteilt
                raise ValidationError({
                    'betrag': f'Von dieser Zahlung sind nur noch {frei} EUR '
                              f'frei.',
                })

        if (self.beleg_id and self.betrag is not None
                and not self._gleicht_nicht_mehr_aus()):
            from .. import services
            from ..formate import geld

            offen = services.offener_betrag(self.beleg, ausser=self.pk)
            offen += services.einbehalten_am_abschlag(self.beleg,
                                                      ausser=self.pk)
            schluss = services.abgerechnet_in(self.beleg)
            if schluss is not None and self.ausgleich > offen:
                raise ValidationError({
                    'beleg': f'{self.beleg} ist mit {schluss} abgerechnet; '
                             f'was darauf noch fehlte, fordert diese. Die '
                             f'Zahlung bitte {schluss} zuordnen.',
                })
            if self.ausgleich > offen:
                raise ValidationError({
                    'betrag': f'Auf diese Rechnung sind nur noch '
                              f'{geld(offen)} EUR offen. Mehr Gezahltes unter '
                              f'„Zahlungseingänge“ mit dem vollen Betrag '
                              f'erfassen; der Rest wird erstattet oder einer '
                              f'anderen Rechnung zugeordnet.',
                })
