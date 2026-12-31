"""Offene Posten und Zahlungseingänge.

Eine Zahlung ändert den Beleg nicht; "bezahlt" wird aus den Zuordnungen
berechnet. Offene Beträge sind brutto, weil der Kunde die Umsatzsteuer
mitüberweist.
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import F, Prefetch, Q, Sum
from django.utils import timezone

from core import rechnen

from ..models import (
    Beleg,
    BelegStatus,
    BelegTyp,
    Projekt,
    Rechnungsart,
    Zahlung,
    Zahlungsart,
    Zahlungszuordnung,
)
from .abschlaege import (
    abgesetztes_brutto,
    ganz_abgerechnete,
    uebergegangene_forderung,
)
from .abzuege import zahlbetrag
from .anlegen import anschriftgeber
from .fehler import FalscherStatus, StandVeraltet, UngueltigerBetrag
from .summen import belegsummen, bruttosummen


def nachlaesse(rechnungen) -> dict[int, Decimal]:
    """Brutto der festgeschriebenen Rechnungskorrekturen je Rechnung, als
    positiver Betrag (R-182). ``rechnungen``: Queryset oder Primärschlüssel.

    Die Korrektur verweist über ``vorgaenger`` auf ihre Rechnung und
    entsteht nur über ``rechnungskorrektur_erstellen``. Entwürfe zählen
    nicht, weil der Kunde sie nicht erhalten hat.
    """
    korrekturen = Beleg.objects.filter(
        typ=BelegTyp.GUTSCHRIFT, status=BelegStatus.FESTGESCHRIEBEN,
        vorgaenger__in=rechnungen)
    rechnung_zu = dict(korrekturen.values_list('pk', 'vorgaenger_id'))
    ergebnis: dict[int, Decimal] = {}
    for pk, brutto in bruttosummen(korrekturen).items():
        rechnung = rechnung_zu[pk]
        ergebnis[rechnung] = ergebnis.get(rechnung, Decimal('0.00')) - brutto
    return ergebnis


#: ``to_attr`` des Prefetch der festgeschriebenen Korrekturen je Rechnung
#: (``nachlaesse_vorladen``).
NACHLAESSE_VORGELADEN = '_pw_nachlaesse'


def nachlaesse_vorladen():
    """``Prefetch`` für Listen: festgeschriebene Korrekturen mit Positionen
    je Rechnung. Ohne ihn stellte ``nachlass`` eine Abfrage je Zeile
    (``test_grosse_bestaende``)."""
    return Prefetch(
        'nachfolger',
        queryset=Beleg.objects.filter(
            typ=BelegTyp.GUTSCHRIFT, status=BelegStatus.FESTGESCHRIEBEN,
        ).prefetch_related('positionen'),
        to_attr=NACHLAESSE_VORGELADEN)


def nachlass(rechnung: Beleg) -> Decimal:
    """``nachlaesse`` für eine Rechnung; verwendet ``nachlaesse_vorladen``,
    wenn gesetzt."""
    vorgeladen = getattr(rechnung, NACHLAESSE_VORGELADEN, None)
    if vorgeladen is not None:
        return -sum((belegsummen(k).brutto for k in vorgeladen),
                    Decimal('0.00'))
    return nachlaesse([rechnung.pk]).get(rechnung.pk, Decimal('0.00'))


def offener_betrag(beleg: Beleg, ausser: int | None = None) -> Decimal:
    """Offener Betrag der Rechnung, brutto, nie negativ.

    0 für alles außer festgeschriebenen Rechnungen, weil gemischte Listen
    danach fragen. ``ausser`` schließt eine Zuordnung aus
    (``Zahlungszuordnung.clean``, damit eine Zeile sich nicht selbst
    zählt).

    Ein Abschlag, den eine festgeschriebene Schlussrechnung vollständig
    absetzt, hat nichts mehr offen, weil sie den Rest fordert (R-174).
    Setzt bisher nur eine Teilschlussrechnung einen Teil ab, bleibt der
    Anteil der übrigen Leistungen offen (``uebergegangene_forderung``).

    Festgeschriebene Rechnungskorrekturen mindern die Forderung (R-182).
    Gefordert ist der Zahlbetrag, ohne Umlage nach Steuer und Einbehalt
    (R-191).
    """
    return max(_rest(beleg, ausser), Decimal('0.00'))


def _rest(beleg: Beleg, ausser: int | None = None) -> Decimal:
    """``offener_betrag``, negativ bei mehr Ausgleich als Forderung, etwa nach
    einer Rechnungskorrektur."""
    if beleg.typ != BelegTyp.RECHNUNG:
        return Decimal('0.00')
    if beleg.status != BelegStatus.FESTGESCHRIEBEN:
        return Decimal('0.00')
    ist_abschlag = beleg.rechnungsart == Rechnungsart.ABSCHLAG
    if ist_abschlag and beleg.pk in ganz_abgerechnete([beleg.pk]):
        return Decimal('0.00')

    zuordnungen = [z for z in beleg.zahlungszuordnungen.all()
                   if ausser is None or z.pk != ausser]
    ausgeglichen = sum((z.ausgleich for z in zuordnungen), Decimal('0.00'))

    rest = zahlbetrag(beleg) - ausgeglichen - nachlass(beleg)
    if ist_abschlag:
        uebergang = uebergegangene_forderung(beleg, zuordnungen)
        rest -= uebergang
        # Je Restzeile der Teilschlussrechnung und beim Übergang auf den Cent
        # gerundet; ein ausgeglichener Abschlag bliebe sonst offen.
        if uebergang and abs(rest) <= rechnen.CENT * (
                beleg.positionen.count() + 1):
            return Decimal('0.00')
    return rest


def tage_ueber_frist(beleg: Beleg, stichtag: date | None = None) -> int | None:
    """Tage nach Fälligkeit, **negativ vor Fälligkeit**. ``None`` ohne
    ``faellig_am``. Dieselbe Regel wie ``OffenerPosten.tage_ueberfaellig``
    (R-150) für einen Beleg."""
    if beleg.faellig_am is None:
        return None
    return ((stichtag or timezone.localdate()) - beleg.faellig_am).days


#: Zahlungsstände einer Rechnung in den Listen (R-176). Leer bei Entwurf,
#: Storno und anderen Belegarten, für die der Zustand (Schloss-Symbol)
#: angezeigt wird.
ZAHLUNGSSTAND_OFFEN = 'offen'
ZAHLUNGSSTAND_UEBER_FRIST = 'ueber_frist'
ZAHLUNGSSTAND_BEZAHLT = 'bezahlt'
ZAHLUNGSSTAND_ABGERECHNET = 'abgerechnet'

#: Labels der Stände in Liste und Akte.
ZAHLUNGSSTAND_TEXT = {
    ZAHLUNGSSTAND_OFFEN: 'offen',
    ZAHLUNGSSTAND_UEBER_FRIST: 'über Frist',
    ZAHLUNGSSTAND_BEZAHLT: 'bezahlt',
    ZAHLUNGSSTAND_ABGERECHNET: 'abgerechnet',
}


def zahlungsstand(beleg: Beleg, stichtag: date | None = None,
                  offen: Decimal | None = None) -> str:
    """Offen, über der Frist, bezahlt oder abgerechnet (R-176).

    **Abgerechnet** ist ein Abschlag, den eine festgeschriebene
    Schlussrechnung vollständig absetzt: Offen ist nichts mehr (R-147), weil
    die Schlussrechnung den Rest fordert; bezahlt ist er damit nicht.
    Regression: Die Liste zeigte solche Abschläge als "bezahlt".

    ``offen`` übernimmt einen bereits berechneten ``offener_betrag``, damit
    eine Liste ihn je Zeile nur einmal berechnet.
    """
    if beleg.typ != BelegTyp.RECHNUNG or beleg.status != BelegStatus.FESTGESCHRIEBEN:
        return ''
    if offen is None:
        offen = offener_betrag(beleg)
    if offen <= 0:
        if (beleg.rechnungsart == Rechnungsart.ABSCHLAG
                and beleg.pk in ganz_abgerechnete([beleg.pk])):
            return ZAHLUNGSSTAND_ABGERECHNET
        return ZAHLUNGSSTAND_BEZAHLT
    if (tage_ueber_frist(beleg, stichtag) or 0) > 0:
        return ZAHLUNGSSTAND_UEBER_FRIST
    return ZAHLUNGSSTAND_OFFEN


@dataclass(frozen=True)
class OffenerPosten:
    """Nicht ausgeglichene Rechnung."""

    beleg: Beleg
    brutto: Decimal
    bezahlt: Decimal
    offen: Decimal
    #: Tage nach Fälligkeit, **negativ vor Fälligkeit**. None ohne
    #: ``faellig_am`` (Altdaten).
    tage_ueberfaellig: int | None

    @property
    def ist_ueberfaellig(self) -> bool:
        return (self.tage_ueberfaellig or 0) > 0


@dataclass(frozen=True)
class Postenstand:
    """Summenzeile der offenen Posten."""

    posten: list[OffenerPosten]

    @property
    def anzahl(self) -> int:
        return len(self.posten)

    @property
    def offen(self) -> Decimal:
        return sum((p.offen for p in self.posten), Decimal('0.00'))

    @property
    def ueberfaellig(self) -> list[OffenerPosten]:
        return [p for p in self.posten if p.ist_ueberfaellig]

    @property
    def offen_ueberfaellig(self) -> Decimal:
        return sum((p.offen for p in self.ueberfaellig), Decimal('0.00'))


def offene_posten(stichtag=None, *, belege=None) -> Postenstand:
    """Festgeschriebene Rechnungen mit offenem Betrag, älteste Fälligkeit
    zuerst. ``belege`` schränkt die Menge ein, etwa auf einen Kunden.

    Ohne stornierte; eine festgeschriebene Rechnungskorrektur mindert die
    Forderung ihrer Rechnung (R-182).

    Zweistufig, damit die Laufzeit nicht mit dem Datenbestand wächst: Zwei
    Summenabfragen bestimmen die offenen Rechnungen (``bruttosummen``
    gegen die Summe der Zuordnungen), dann werden nur diese geladen und mit
    ``belegsummen`` berechnet. Verworfen: alle Rechnungen als Objekte laden,
    was bei zehn Jahren Daten 1,4 s auf der Startseite kostete (Lasttest).
    """
    stichtag = stichtag or timezone.localdate()

    alle = Beleg.objects.filter(typ=BelegTyp.RECHNUNG,
                                status=BelegStatus.FESTGESCHRIEBEN)
    if belege is not None:
        alle = alle.filter(pk__in=belege)

    brutto = bruttosummen(alle)
    # Zahlbetrag (R-191): ohne Umlage nach Steuer und Einbehalt.
    for pk, umlage, einbehalt in (alle.exclude(umlage_nach_steuer=0,
                                               einbehalt=0)
                                  .values_list('pk', 'umlage_nach_steuer',
                                               'einbehalt')):
        if pk in brutto:
            brutto[pk] -= umlage + einbehalt
    ausgeglichen = dict(
        Zahlungszuordnung.objects
        .filter(beleg__in=alle)
        .values('beleg_id')
        .annotate(summe=Sum(F('betrag') + F('skonto') + F('kuerzung')
                           + F('einbehalten')))
        .values_list('beleg_id', 'summe')
    )
    gemindert = nachlaesse(alle)
    # Der Übergang auf eine Teilschlussrechnung kann die Forderung auch
    # erhöhen, wenn sie eine Minderung abrechnet; deshalb nicht hier.
    teilweise = set(alle.filter(
        rechnungsart=Rechnungsart.ABSCHLAG,
        positionen__absetzungen__beleg__status=BelegStatus.FESTGESCHRIEBEN)
        .values_list('pk', flat=True))
    offen = [pk for pk, wert in brutto.items()
             if pk in teilweise or wert - ausgeglichen.get(pk, Decimal('0.00'))
             - gemindert.get(pk, Decimal('0.00')) > 0]
    # Ohne Abschläge, deren Forderung mit der Schlussrechnung erloschen
    # ist, weil der Betrag sonst doppelt offen wäre (R-174).
    erloschen = ganz_abgerechnete(offen)
    offen = [pk for pk in offen if pk not in erloschen]

    rechnungen = list(
        Beleg.objects
        .filter(pk__in=offen)
        .select_related('kunde', 'projekt')
        .prefetch_related('positionen', 'zahlungszuordnungen')
    )
    if not rechnungen:
        return Postenstand(posten=[])

    posten = []
    for rechnung in rechnungen:
        brutto = belegsummen(rechnung).brutto
        zuordnungen = list(rechnung.zahlungszuordnungen.all())
        bezahlt = sum((z.betrag for z in zuordnungen), Decimal('0.00'))
        if rechnung.pk in teilweise:
            offen = offener_betrag(rechnung)
        else:
            offen = (zahlbetrag(rechnung, brutto)
                     - sum((z.ausgleich for z in zuordnungen), Decimal('0.00'))
                     - gemindert.get(rechnung.pk, Decimal('0.00')))
        if offen <= 0:
            continue
        posten.append(OffenerPosten(
            beleg=rechnung,
            brutto=brutto,
            bezahlt=bezahlt,
            offen=offen,
            tage_ueberfaellig=((stichtag - rechnung.faellig_am).days
                               if rechnung.faellig_am else None),
        ))

    posten.sort(key=lambda p: (-(p.tage_ueberfaellig or 0), p.beleg.nummer or ''))
    return Postenstand(posten=posten)


@transaction.atomic
def zahlung_verbuchen(*, beleg_id: int, datum: date, betrag: Decimal,
                      skonto: Decimal = Decimal('0.00'),
                      kuerzung: Decimal = Decimal('0.00'),
                      einbehalten: Decimal = Decimal('0.00'),
                      einbehalten_bis: date | None = None,
                      zahlungsart: str = Zahlungsart.UEBERWEISUNG,
                      verwendungszweck: str = '',
                      notiz: str = '',
                      stand: Decimal | None = None) -> Zahlung:
    """Erfasst einen Zahlungseingang auf genau einer Rechnung, den
    häufigsten Fall. Sammelüberweisungen verteilt die Zahlungsmaske.

    ``betrag`` ist gezahlt, ``skonto`` erlassen; zusammen gleichen sie die
    Forderung aus. Skonto wird nicht berechnet, weil der Kontoauszug zeigt,
    ob die Frist eingehalten ist. ``kuerzung`` nur beim Abschlag: der nicht
    anerkannte, später geforderte Teil; ``einbehalten`` nur an Schluss- und
    Teilschlussrechnung: der vereinbarte, später fällige Einbehalt mit dem
    Ende seiner Frist. Behält der Kunde alles ein, ist ``betrag`` 0. Zahlung
    und Zuordnung entstehen in einer Transaktion.

    ``stand`` ist der offene Betrag, den die Maske angezeigt hat. Weicht der
    heutige ab, folgt ``StandVeraltet``, damit ein zweimal gesendetes Formular
    eine Teilzahlung nicht doppelt verbucht.
    """
    # Row Lock, damit zwei gleichzeitige Aufrufe nicht denselben offenen
    # Betrag lesen und die Zahlung zweimal verbuchen.
    beleg = (Beleg.objects.select_for_update(of=('self',))
             .select_related('kunde', 'projekt__kunde').get(pk=beleg_id))

    if beleg.typ != BelegTyp.RECHNUNG:
        raise FalscherStatus(
            f'{beleg}: Zahlungseingänge lassen sich nur Rechnungen zuordnen, '
            f'nicht Belegen der Art „{beleg.get_typ_display()}“.')
    if beleg.status != BelegStatus.FESTGESCHRIEBEN:
        raise FalscherStatus(
            f'{beleg}: Ein Zahlungseingang setzt eine festgeschriebene '
            f'Rechnung voraus. Diese steht auf '
            f'"{beleg.get_status_display()}".')
    if stand is not None and stand != offener_betrag(beleg):
        raise StandVeraltet(
            'Der offene Betrag hat sich inzwischen geändert. Zahlungen '
            'prüfen.')
    if stand is not None and betrag and beleg.zahlungszuordnungen.filter(
            betrag=betrag, zahlung__datum=datum).exists():
        from ..formate import geld

        # Nach „Zurück“ stellt der Browser die Eingaben wieder her, ``stand``
        # ist aber neu.
        raise StandVeraltet(
            f'{geld(betrag)} EUR vom {datum:%d.%m.%Y} sind auf {beleg} schon '
            f'vermerkt. Eine zweite gleiche Zahlung unter '
            f'„Zahlungseingänge“ erfassen.')
    if betrag + skonto + einbehalten + kuerzung <= 0:
        raise UngueltigerBetrag(
            'Betrag, Skonto, Kürzung oder Einbehalt eintragen.')

    kunde = anschriftgeber(beleg)
    zahlung = Zahlung(
        datum=datum,
        betrag=betrag,
        zahlungsart=zahlungsart,
        kunde=kunde,
        # Name als Text, damit er mit dem Kontoauszug vergleichbar bleibt,
        # auch nach einer Umbenennung des Kunden.
        zahlername=kunde.name if kunde else beleg.empfaenger_kurz,
        verwendungszweck=verwendungszweck or (beleg.nummer or ''),
        notiz=notiz,
    )
    zahlung.full_clean()
    zahlung.save()

    zuordnung = Zahlungszuordnung(
        zahlung=zahlung, beleg=beleg, betrag=betrag, skonto=skonto,
        kuerzung=kuerzung, einbehalten=einbehalten,
        einbehalten_bis=einbehalten_bis)
    try:
        # Validiert wird im Modell; hier wird nur der Exception-Typ
        # übersetzt.
        zuordnung.full_clean()
    except ValidationError as fehler:
        raise UngueltigerBetrag(' '.join(fehler.messages)) from fehler
    zuordnung.save()

    return zahlung


def nicht_zugeordnete_zahlungen(rechnung: Beleg) -> list[Zahlung]:
    """Zahlungen mit Rest, die zu dieser Rechnung gehören können: vom Kunden
    der Rechnung, mit ihrer Nummer im Verwendungszweck oder zum Teil einer
    Rechnung desselben Projekts zugeordnet. Für den Hinweis
    vor einer Mahnung und einer Schlussrechnung, die sonst Bezahltes
    forderten.

    Zahlungen ohne Kunden nur mit genau dem offenen Betrag, weil sonst jede
    an jeder Rechnung stünde."""
    kunden = {rechnung.kunde_id, rechnung.projekt_id
              and rechnung.projekt.kunde_id} - {None}
    bezug = Q(kunde__in=kunden)
    if rechnung.nummer:
        bezug |= Q(verwendungszweck__contains=rechnung.nummer)
    offen = offener_betrag(rechnung)
    if offen:
        bezug |= Q(kunde=None, betrag__gte=offen)
    im_projekt = set(Zahlungszuordnung.objects.filter(
        beleg__projekt=rechnung.projekt_id, zahlung__kunde=None)
        .values_list('zahlung', flat=True)) if rechnung.projekt_id else set()
    return [z for z in Zahlung.objects.filter(bezug | Q(pk__in=im_projekt))
            .prefetch_related('zuordnungen').order_by('datum', 'pk')
            if z.rest > 0 and (z.kunde_id or z.rest == offen
                               or z.pk in im_projekt
                               or rechnung.nummer
                               and rechnung.nummer in z.verwendungszweck)]


def _zahlungen_auf_vorgaenger(rechnung: Beleg) -> list[Zahlungszuordnung]:
    """Zuordnungen auf stornierte Fassungen der Rechnung, Bestand aus der Zeit
    vor der Sperre in ``rechnung_korrigieren``."""
    kette, vorige = [], rechnung.vorgaenger
    while (vorige is not None and vorige.typ == BelegTyp.RECHNUNG
            and vorige.status == BelegStatus.STORNIERT):
        kette.append(vorige.pk)
        vorige = vorige.vorgaenger
    return list(Zahlungszuordnung.objects.filter(
        beleg__in=kette, betrag__gt=0)
        .select_related('beleg', 'zahlung').order_by('pk'))


def mahnungshinweise(mahnung: Beleg) -> list[str]:
    """Nicht zugeordnete Zahlungen des Kunden, Zahlungen auf stornierte
    Fassungen der Rechnung und Nachlässe im Entwurf, vor dem Festschreiben
    oder Versenden der Mahnung."""
    from ..formate import euro

    if mahnung.typ != BelegTyp.MAHNUNG or mahnung.vorgaenger is None:
        return []
    rechnung = mahnung.vorgaenger
    return [
        *(f'Zahlung vom {z.datum:%d.%m.%Y}: {euro(z.rest)} nicht '
          f'zugeordnet. Gehört sie zu {rechnung}, vorher zuordnen'
          for z in nicht_zugeordnete_zahlungen(rechnung)),
        *(f'Zahlung vom {z.zahlung.datum:%d.%m.%Y}: {euro(z.betrag)} noch der '
          f'stornierten {z.beleg} zugeordnet. Zuordnung löschen und '
          f'{rechnung} zuordnen'
          for z in _zahlungen_auf_vorgaenger(rechnung)),
        *(f'Nachlass im Entwurf: {korrektur}. Vorher festschreiben oder '
          f'löschen'
          for korrektur in rechnung.nachfolger.filter(
              typ=BelegTyp.GUTSCHRIFT, status=BelegStatus.ENTWURF)
          .order_by('pk'))]


def gekuerzte_abschlaege(zahlung: Zahlung) -> list[Zahlungszuordnung]:
    """Zuordnungen mit Kürzung auf Abschläge des Zahlers, für den Hinweis an
    einer Zahlung mit Rest: Der Rest kann der nachgezahlte gekürzte Teil
    sein, der erst nach Rücknahme der Kürzung dem Abschlag zugeordnet werden
    kann.

    Ohne Abschläge, die eine festgeschriebene Schlussrechnung abgerechnet
    hat, weil die Zahlung dann zu dieser gehört. Ohne Kunden an der Zahlung
    kein Hinweis, weil der Zahler nicht feststeht.
    """
    if not zahlung.kunde_id or zahlung.rest <= 0:
        return []
    kunde = zahlung.kunde_id
    zuordnungen = list(
        Zahlungszuordnung.objects
        .filter(kuerzung__gt=0,
                beleg__rechnungsart=Rechnungsart.ABSCHLAG,
                beleg__status=BelegStatus.FESTGESCHRIEBEN)
        .filter(Q(beleg__kunde_id=kunde) | Q(beleg__projekt__kunde_id=kunde))
        .select_related('beleg', 'zahlung')
        .order_by('beleg__belegdatum', 'beleg__pk', 'pk'))
    erledigt = ganz_abgerechnete([z.beleg_id for z in zuordnungen])
    return [z for z in zuordnungen if z.beleg_id not in erledigt]


@dataclass(frozen=True)
class Einbehalten:
    """Einbehaltene Forderungen, brutto (R-192)."""

    #: Sicherheitseinbehalt der Abschläge (R-190), die noch in keiner
    #: festgeschriebenen Schlussrechnung abgerechnet sind.
    abschlaege: Decimal
    #: Einbehalten an Zahlungen auf Schluss- und Teilschlussrechnungen.
    schlussrechnungen: Decimal
    #: Teil von ``schlussrechnungen``, dessen Frist abgelaufen ist (R-217).
    frei: Decimal = Decimal('0.00')

    @property
    def gesamt(self) -> Decimal:
        return self.abschlaege + self.schlussrechnungen


def einbehalten(belege) -> Einbehalten:
    """Einbehalte über ``belege`` (Queryset), etwa die eines Projekts oder
    Kunden, für die Kennzahl in den Akten (R-192).

    Getrennt vom offenen Betrag (R-147), weil Mahnung und Zahlungsstand nur
    mit dem Fälligen rechnen. Der Sicherheitseinbehalt eines Abschlags
    endet mit der Schlussrechnung, die ihn über die Restzeile zurückfordert
    (R-174); danach steht er in deren offenem Betrag.
    """
    sicherheit = sum((einbehalten_am_abschlag(a)
                      for a in _abschlaege_mit_einbehalt(belege)),
                     Decimal('0.00'))
    schluss = einbehalte(belege=belege)
    return Einbehalten(
        abschlaege=sicherheit,
        schlussrechnungen=sum((e.betrag for e in schluss), Decimal('0.00')),
        frei=sum((e.betrag for e in schluss if e.ist_frei), Decimal('0.00')))


def _abschlaege_mit_einbehalt(belege) -> list[Beleg]:
    """Festgeschriebene Abschläge mit Sicherheitseinbehalt, die noch nicht
    ganz in einer festgeschriebenen (Teil-)Schlussrechnung abgesetzt sind."""
    abschlaege = list(belege.filter(
        typ=BelegTyp.RECHNUNG, rechnungsart=Rechnungsart.ABSCHLAG,
        status=BelegStatus.FESTGESCHRIEBEN, einbehalt__gt=0))
    erledigt = ganz_abgerechnete([a.pk for a in abschlaege])
    return [a for a in abschlaege if a.pk not in erledigt]


def _einbehaltene_zuordnungen(belege):
    return Zahlungszuordnung.objects.filter(
        beleg__in=belege, beleg__status=BelegStatus.FESTGESCHRIEBEN,
        einbehalten__gt=0)


@dataclass(frozen=True)
class Einbehalt:
    """Einbehalt des Kunden an einer Schluss- oder Teilschlussrechnung."""

    zuordnung: Zahlungszuordnung
    stichtag: date
    #: Noch gefordert (``_geforderte_einbehalte``), nach einer
    #: Rechnungskorrektur weniger als ``zuordnung.einbehalten``.
    betrag: Decimal

    @property
    def beleg(self) -> Beleg:
        return self.zuordnung.beleg

    @property
    def bis(self) -> date | None:
        return self.zuordnung.einbehalten_bis

    @property
    def tage(self) -> int | None:
        """Tage seit dem Ende der Frist, vorher negativ, ohne Frist
        ``None``."""
        return None if self.bis is None else (self.stichtag - self.bis).days

    @property
    def ist_frei(self) -> bool:
        """Frei ab dem Tag nach dem Ende der Frist (R-217)."""
        return self.tage is not None and self.tage > 0


def _geforderte_einbehalte(beleg: Beleg, zuordnungen) -> dict[int, Decimal]:
    """Je Zuordnung der noch geforderte Teil ihres Einbehalts (R-227).

    Ein Nachlass nach der Zahlung mindert die Forderung, nicht den
    gespeicherten Einbehalt. Was dadurch zu viel ausgeglichen ist, geht von
    den Einbehalten in der Reihenfolge von ``zuordnungen`` ab.
    """
    zuviel = max(-_rest(beleg), Decimal('0.00'))
    gefordert = {}
    for z in zuordnungen:
        abzug = min(z.einbehalten, zuviel)
        gefordert[z.pk] = z.einbehalten - abzug
        zuviel -= abzug
    return gefordert


def einbehalte(stichtag: date | None = None, belege=None) -> list[Einbehalt]:
    """Geforderte Einbehalte an Schluss- und Teilschlussrechnungen nach dem
    Ende ihrer Frist, das früheste zuerst, die ohne Frist am Ende. ``belege``
    (Queryset) schränkt die Rechnungen ein."""
    stichtag = stichtag or timezone.localdate()
    if belege is None:
        belege = Beleg.objects.all()
    zuordnungen = list(_einbehaltene_zuordnungen(belege)
                       .select_related('zahlung', 'beleg__kunde',
                                       'beleg__projekt__kunde')
                       .order_by(F('einbehalten_bis').asc(nulls_last=True),
                                 'beleg__belegdatum', 'pk'))
    je_beleg: dict[int, list[Zahlungszuordnung]] = {}
    for z in zuordnungen:
        je_beleg.setdefault(z.beleg_id, []).append(z)
    gefordert: dict[int, Decimal] = {}
    for eigene in je_beleg.values():
        gefordert |= _geforderte_einbehalte(eigene[0].beleg, eigene)
    return [Einbehalt(zuordnung=z, stichtag=stichtag, betrag=gefordert[z.pk])
            for z in zuordnungen if gefordert[z.pk] > 0]


@dataclass
class Sicherheitseinbehalt:
    """Sicherheitseinbehalte der Abschläge eines Projekts, frei mit der
    Schlussrechnung (R-190)."""

    projekt: Projekt
    betrag: Decimal = Decimal('0.00')
    anzahl: int = 0


def sicherheitseinbehalte() -> list[Sicherheitseinbehalt]:
    """Je Projekt der Teil von R-192 aus Abschlägen, der größte zuerst."""
    je_projekt: dict[int, Sicherheitseinbehalt] = {}
    for abschlag in _abschlaege_mit_einbehalt(
            Beleg.objects.select_related('projekt__kunde')):
        stand = je_projekt.setdefault(
            abschlag.projekt_id, Sicherheitseinbehalt(abschlag.projekt))
        if betrag := einbehalten_am_abschlag(abschlag):
            stand.betrag += betrag
            stand.anzahl += 1
    return sorted((s for s in je_projekt.values() if s.betrag),
                  key=lambda s: (-s.betrag, s.projekt.nummer))


def einbehalten_am_abschlag(abschlag: Beleg, ausser: int | None = None
                            ) -> Decimal:
    """Noch einbehaltener Teil des Sicherheitseinbehalts eines Abschlags.

    Zahlt der Kunde ihn vor der Schlussrechnung aus, etwa gegen Bürgschaft,
    wird die Zahlung dem Abschlag zugeordnet und mindert den Einbehalt; die
    Schlussrechnung setzt sie dann ab.
    """
    if not abschlag.einbehalt or abschlag.pk in ganz_abgerechnete(
            [abschlag.pk]):
        return Decimal('0.00')
    # Der Anteil der Leistungen, die eine Teilschlussrechnung absetzt, ist
    # mit ihr gefordert.
    gestellt = belegsummen(abschlag).brutto
    noch = rechnen.auf_cent(
        abschlag.einbehalt * (gestellt - abgesetztes_brutto(abschlag))
        / gestellt) if gestellt else Decimal('0.00')
    ueber = min(_rest(abschlag, ausser), Decimal('0.00'))
    return max(noch + ueber, Decimal('0.00'))


def _einbehalt_setzen(zuordnung: Zahlungszuordnung, betrag: Decimal) -> None:
    """Eine Zuordnung ohne Betrag ist unzulässig
    (``zuordnung_traegt_einen_betrag``) und wird gelöscht, dazu eine Zahlung
    über 0, die nur den Einbehalt trug."""
    zuordnung.einbehalten = betrag
    if zuordnung.ausgleich:
        zuordnung.save()
        return
    zahlung = zuordnung.zahlung
    zuordnung.delete()
    if not zahlung.betrag and not zahlung.zuordnungen.exists():
        zahlung.delete()


@transaction.atomic
def einbehalt_auszahlen(*, zuordnung_id: int, datum: date, betrag: Decimal,
                        zahlungsart: str = Zahlungsart.UEBERWEISUNG,
                        verwendungszweck: str = '',
                        stand: Decimal | None = None) -> Zahlung:
    """Erfasst die Auszahlung eines Einbehalts, auch in Teilen (R-218).

    Mindert den Einbehalt um ``betrag`` und verbucht die Zahlung auf die
    Rechnung. Der Rest bleibt einbehalten. Alle Einbehalte der Rechnung sinken
    dabei auf das noch Geforderte (R-227). ``stand`` ist der Einbehalt, den
    die Maske angezeigt hat, siehe ``zahlung_verbuchen``.
    """
    beleg_id = (Zahlungszuordnung.objects.filter(pk=zuordnung_id)
                .values_list('beleg_id', flat=True).first())
    beleg = Beleg.objects.select_for_update().filter(pk=beleg_id).first()
    offen = {e.zuordnung.pk: e for e in einbehalte(
        belege=Beleg.objects.filter(pk=beleg_id))}
    if beleg is None or zuordnung_id not in offen or (
            stand is not None and stand != offen[zuordnung_id].betrag):
        raise StandVeraltet(
            'Der Einbehalt hat sich inzwischen geändert. Zahlungen prüfen.')
    if stand is not None and beleg.zahlungszuordnungen.filter(
            betrag=betrag, zahlung__datum=datum).exists():
        raise StandVeraltet(
            'Eine Zahlung mit diesem Datum und Betrag ist schon vermerkt. '
            'Eine zweite gleiche unter „Zahlungseingänge“ erfassen.')
    hoechstens = offen[zuordnung_id].betrag
    if betrag > hoechstens:
        raise UngueltigerBetrag(
            f'Einbehalten sind nur {hoechstens} EUR.')

    for zuordnung in _einbehaltene_zuordnungen(
            Beleg.objects.filter(pk=beleg_id)).select_related('zahlung'):
        neu = offen[zuordnung.pk].betrag if zuordnung.pk in offen else (
            Decimal('0.00'))
        if zuordnung.pk == zuordnung_id:
            neu -= betrag
        if neu != zuordnung.einbehalten:
            _einbehalt_setzen(zuordnung, neu)
    return zahlung_verbuchen(
        beleg_id=beleg_id, datum=datum, betrag=betrag,
        zahlungsart=zahlungsart, verwendungszweck=verwendungszweck)
