"""Übernahme von Eingangsrechnungen aus dem Archiv (n8n), aus einer
E-Rechnung (Upload im Admin) oder aus einer E-Rechnung im Archiv (n8n).

Angelegt wird nur der Einkauf. Weiterberechnung und Preis legt der Benutzer
beim Übernehmen in die Rechnung fest.
"""

import hashlib
import re
from dataclasses import dataclass, field
from decimal import Decimal
from typing import TYPE_CHECKING

from django.core.files.base import ContentFile
from django.db import connection, transaction
from django.db.models import Q
from django.db.models.signals import post_delete
from django.dispatch import receiver
from django.utils import timezone

from faktura import archiv
from faktura.models import Kontakt, Projekt
from faktura.models import einheit as einheit_tabelle

from ..models import Eingangsrechnung, Fremdleistung
from .ablage import (
    Ablageart,
    datei_loeschen,
    dateiname_sauber,
    paperless_bezug,
)
from .fehler import (
    LieferantFehlt,
    ProjektUnbekannt,
    RechnungBereitsErfasst,
    UebertragGesperrt,
)

if TYPE_CHECKING:
    # Lokaler Import, weil erechnung drafthorse lädt.
    from ..erechnung import GeleseneRechnung


def eingangsrechnung_aus_archiv(
    *, paperless_id: int, lieferant: str, nummer: str, datum,
    betrag_netto, projekt: str = '', notiz: str = '',
) -> tuple[Eingangsrechnung, bool]:
    """Übernimmt eine Rechnung aus dem Archiv, anlegen oder aktualisieren.

    Ein Benutzer hat die Felder in Paperless geprüft, n8n sendet die Werte;
    das PDF bleibt in Paperless (``paperless_id``). Rückgabe ``(rechnung, neu)``
    für 201 oder 200. Regeln:

    * Eine wiederholte Übernahme ist ein Update; Korrekturen in Paperless
      werden übernommen, solange nichts weiterberechnet ist.
    * Ein unbekannter Lieferant wird angelegt und gekennzeichnet.
    * Ohne Projektnummer entsteht die Rechnung mit offenem Rest; eine
      unbekannte Nummer ist ein Fehler.
    * Mit Projekt entsteht eine Position über den vollen Betrag.

    Netto, weil die Projektauswertung netto rechnet.
    """
    vorhanden = Eingangsrechnung.objects.filter(
        paperless_id=paperless_id).first()
    if vorhanden is not None:
        _pruefe_uebertrag_erlaubt(vorhanden)

    ziel = _projekt_fuer_uebertrag(projekt)

    with transaction.atomic():
        rechnung = vorhanden or Eingangsrechnung(
            **paperless_bezug(paperless_id))
        bisher = rechnung.betrag_netto
        rechnung.lieferant = _lieferant_fuer_uebertrag(lieferant)
        rechnung.nummer = nummer
        rechnung.datum = datum
        rechnung.betrag_netto = betrag_netto
        if notiz:
            rechnung.notiz = notiz
        rechnung.save()

        if ziel is not None:
            _position_nachziehen(rechnung, ziel, bisher)

    return rechnung, vorhanden is None


def _pruefe_uebertrag_erlaubt(rechnung: Eingangsrechnung) -> None:
    """Lehnt eine erneute Übernahme ab, sobald eine Position auf einer
    Ausgangsrechnung steht."""
    abgerechnet = rechnung.positionen.filter(
        abgerechnet_in__isnull=False).select_related('abgerechnet_in__beleg')
    belege = sorted({str(p.abgerechnet_in.beleg) for p in abgerechnet})
    if belege:
        raise UebertragGesperrt(
            f'{rechnung} ist bereits weiterberechnet ({", ".join(belege)}) '
            f'und wird nicht mehr aus dem Archiv aktualisiert. Änderungen von '
            f'Hand nachtragen oder die Ausgangsrechnung korrigieren.'
        )


def _lieferant_fuer_uebertrag(name: str, herkunft: str = 'aus dem Archiv',
                              ) -> Kontakt:
    """Findet den Lieferanten unter den Kontakten oder legt ihn an.

    Ohne Rücksicht auf Groß- und Kleinschreibung. Ein Lieferant mit dem
    Namen hat Vorrang; sonst bekommt ein gleichnamiger Kontakt (etwa ein
    Kunde) die Rolle dazu. Ein neuer Kontakt trägt einen Vermerk, damit
    Dubletten wie "ISARTAL" und "Isartal GmbH" beim Aufräumen auffallen.
    ``herkunft`` steht nur im Vermerk: Archiv oder E-Rechnung.
    """
    sauber = (name or '').strip()
    if not sauber:
        raise LieferantFehlt(
            'Ohne Lieferant lässt sich eine Eingangsrechnung nicht '
            'zuordnen. Im Archiv ist das der Korrespondent des Dokuments, '
            'in einer E-Rechnung der Verkäufer (BT-27).')

    gleichnamig = Kontakt.objects.filter(name__iexact=sauber).order_by(
        '-ist_lieferant', 'pk')
    gefunden = gleichnamig.first()
    if gefunden is not None:
        if not gefunden.ist_lieferant:
            gefunden.ist_lieferant = True
            gefunden.save(update_fields=['ist_lieferant'])
        return gefunden

    return Kontakt.objects.create(
        name=sauber,
        ist_kunde=False,
        ist_lieferant=True,
        notiz=f'Automatisch {herkunft} angelegt am '
              f'{timezone.localdate():%d.%m.%Y}. Bitte prüfen, ob es '
              f'diesen Kontakt schon unter anderer Schreibweise gibt.',
    )


def _projekt_fuer_uebertrag(nummer: str):
    """Vorhaben zur Nummer; None bei leerer, Fehler bei unbekannter Nummer."""
    sauber = (nummer or '').strip()
    if not sauber:
        return None

    gefunden = Projekt.objects.filter(nummer=sauber).first()
    if gefunden is None:
        raise ProjektUnbekannt(
            f'Es gibt kein Projekt mit der Nummer "{sauber}". Entweder '
            f'ist die Nummer am Dokument falsch, oder das Projekt ist '
            f'hier noch nicht angelegt.')
    return gefunden


#: ``history_change_reason`` der Änderungen durch die Übernahme.
AUS_DEM_ARCHIV = 'Übernahme aus dem Archiv'


def _position_nachziehen(rechnung: Eingangsrechnung, projekt,
                         bisheriger_betrag: Decimal | None) -> None:
    """Legt die Position an oder passt Betrag und Projekt an.

    Angepasst wird, was seit der letzten Übernahme niemand von Hand geändert
    hat: der Betrag, wenn er dem bisherigen Kopfbetrag entspricht, das
    Projekt, wenn es das zuletzt übertragene ist. Aufgeteilte Rechnungen
    bleiben unverändert.
    """
    positionen = list(rechnung.positionen.all())

    if len(positionen) > 1:
        return
    if positionen:
        eine = positionen[0]
        uebertragen = eine.history.filter(
            Q(history_type='+') | Q(history_change_reason=AUS_DEM_ARCHIV)
        ).order_by('-history_date', '-history_id').first()
        if eine.menge != Decimal('1'):
            return
        if eine.projekt_id != projekt.pk:
            if uebertragen is None or uebertragen.projekt_id != eine.projekt_id:
                return
            eine.projekt = projekt
            # Gehört zum Auftrag des bisherigen Projekts.
            eine.auftragsposition = None
        if eine.einkaufspreis == bisheriger_betrag:
            eine.einkaufspreis = rechnung.betrag_netto
        eine._change_reason = AUS_DEM_ARCHIV
        eine.save()
        return

    Fremdleistung.objects.create(
        rechnung=rechnung,
        projekt=projekt,
        bezeichnung=f'Rechnung {rechnung.nummer}',
        menge=Decimal('1'),
        # Pauschal, weil die Zeile die ganze Rechnung enthält. Als Stück
        # würde sie an einer Auftragsposition in Stk als ein Stück berechnet.
        einheit=einheit_tabelle.PAUSCHAL,
        einkaufspreis=rechnung.betrag_netto,
    )


def _einlesen_sperren() -> None:
    """Lässt immer nur eine Übernahme zugleich laufen, bis zum Ende der
    Transaktion. Zwei gleichzeitige fänden beide weder Lieferant noch Rechnung
    und legten beides doppelt an; eine Zeile zum Sperren gibt es noch nicht."""
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT pg_advisory_xact_lock(hashtext('eingangsrechnung'))")


def _schon_erfasst(gelesen, lieferant: Kontakt, daten: bytes
                   ) -> Eingangsrechnung | None:
    """Dieselbe Rechnung nach Lieferant und Nummer oder dieselbe Datei. Die
    Datei zählt, weil der Lieferant nach dem Einlesen geändert sein kann."""
    return (Eingangsrechnung.objects
            .filter(Q(lieferant=lieferant, nummer=gelesen.nummer)
                    | Q(datei_sha256=hashlib.sha256(daten).hexdigest()))
            .order_by('pk').first())


@transaction.atomic
def eingangsrechnung_aus_xml(*, daten: bytes, dateiname: str = '',
                             projekt: Projekt | None = None
                             ) -> tuple[Eingangsrechnung, 'GeleseneRechnung']:
    """Legt aus einer E-Rechnung (ZUGFeRD-PDF oder XML) eine
    Eingangsrechnung samt Positionen an.

    Unterschiede zur Übernahme aus dem Archiv: nur Anlegen, ein zweiter
    Upload wird als Fehler gemeldet; die Datei bleibt an der Rechnung und
    geht als PDF ins Archiv; alle Positionen der Rechnung an Stelle einer
    Summenzeile. ``projekt`` wählt der Benutzer;
    ohne Auswahl gilt die Projektreferenz der Rechnung (BT-11), wenn sie
    eindeutig ist (``projekt_aus_referenz``). Rückgabe ``(rechnung,
    gelesen)``, damit der Aufrufer den Inhalt der Datei melden kann.
    """
    # Lokaler Import, weil erechnung drafthorse lädt.
    from .. import erechnung

    gelesen = erechnung.lesen(daten)
    _einlesen_sperren()
    lieferant = _lieferant_fuer_uebertrag(
        gelesen.lieferant, herkunft='aus einer E-Rechnung')

    vorhanden = _schon_erfasst(gelesen, lieferant, daten)
    if vorhanden is not None:
        raise RechnungBereitsErfasst(
            f'Die Rechnung {gelesen.nummer} von {gelesen.lieferant} ist bereits '
            f'erfasst (vom {vorhanden.datum:%d.%m.%Y}). Dieselbe Rechnung '
            f'ein zweites Mal anzulegen würde die Fremdkosten des Projekts '
            f'verdoppeln.')

    rechnung = _anlegen_aus_xml(gelesen, lieferant, projekt,
                                notiz=erechnung.notiz_bauen(gelesen, dateiname),
                                daten=daten)
    return rechnung, gelesen


def _anlegen_aus_xml(gelesen, lieferant: Kontakt, projekt, *, notiz: str,
                     daten: bytes, bezug: dict | None = None
                     ) -> Eingangsrechnung:
    """Legt Kopf und Positionen aus einer gelesenen E-Rechnung an, für
    Upload und Paperless (``bezug``). Ohne Projekt gilt die
    Projektreferenz."""
    with transaction.atomic():
        rechnung = Eingangsrechnung.objects.create(
            lieferant=lieferant,
            nummer=gelesen.nummer,
            datum=gelesen.datum,
            betrag_netto=gelesen.betrag_netto,
            notiz=notiz,
            **(bezug or {}),
        )
        _datei_ablegen(rechnung, daten)
        if projekt is None:
            projekt = projekt_aus_referenz(gelesen.projektreferenz)
        if projekt is not None:
            _positionen_aus_xml(rechnung, gelesen, projekt)
    return rechnung


def _datei_ablegen(rechnung: Eingangsrechnung, daten: bytes) -> None:
    """Speichert die Datei an der Rechnung und übergibt ein PDF dem Archiv.

    Nichts zu tun, wenn sie schon eine Datei hat oder das Dokument schon im
    Archiv liegt. Ein XML bleibt nur in Paper-Werk, weil Archive es nicht
    anzeigen.
    """
    if rechnung.datei or rechnung.archiv_id:
        return
    ist_pdf = b'%PDF-' in daten[:1024]
    stamm = dateiname_sauber(
        f'{rechnung.nummer} {rechnung.lieferant.name}.', 'rechnung')
    rechnung.datei_sha256 = hashlib.sha256(daten).hexdigest()
    rechnung.datei.save(f'{stamm}.{"pdf" if ist_pdf else "xml"}',
                        ContentFile(daten), save=False)
    rechnung.save(update_fields=['datei', 'datei_sha256'])
    ABLAGE.anstossen(rechnung.pk)


def metadaten_fuer(rechnung: Eingangsrechnung) -> archiv.Metadaten:
    projekte = rechnung.projekte
    projekt = projekte[0] if len(projekte) == 1 else None
    return archiv.Metadaten(
        titel=f'{DOKUMENTTYP} {rechnung.nummer} - {rechnung.lieferant.name}',
        dokumenttyp=DOKUMENTTYP, belegart=DOKUMENTTYP, datum=rechnung.datum,
        korrespondent=rechnung.lieferant.name, belegnummer=rechnung.nummer,
        projektnummer=projekt.nummer if projekt else '',
        projekt=projekt.bezeichnung if projekt else '')


#: Dokumenttyp im Archiv; ``paperless_einrichten`` legt ihn an.
DOKUMENTTYP = 'Eingangsrechnung'

ABLAGE = Ablageart(modell=Eingangsrechnung, datei='datei',
                   metadaten=metadaten_fuer,
                   bereit={'datei__endswith': '.pdf'})


@receiver(post_delete, sender=Eingangsrechnung)
def _datei_mitloeschen(sender, instance, **kwargs):
    datei_loeschen(instance.datei)


@dataclass(frozen=True)
class ERechnungBefund:
    """Ergebnis der Vorprüfung eines Archivdokuments.

    ``erechnung``: ob das PDF XML enthält; ``lesbar``: ob daraus eine
    Eingangsrechnung entsteht. Ein PDF mit UBL oder eine Gutschrift ist eine
    E-Rechnung, aber nicht lesbar; ``meldung`` nennt dann den Grund.

    ``felder`` verwendet die Namen der Custom Fields in Paperless, die sonst
    die Texterkennung füllt, damit der Workflow sie direkt zurückschreibt.
    """

    erechnung: bool
    lesbar: bool = False
    meldung: str = ''
    lieferant: str = ''
    projektreferenz: str = ''
    felder: dict[str, str] = field(default_factory=dict)


def erechnung_befund(daten: bytes) -> ERechnungBefund:
    """Prüft ein Archivdokument auf eine E-Rechnung und liest ihre Felder.

    Legt nichts an. Ein PDF ohne XML ist der Regelfall; dann füllt die
    Texterkennung die Felder.

    Die Projektnummer steht nur in ``felder``, wenn die Projektreferenz
    (BT-11) eindeutig auf ein laufendes Projekt zeigt, weil eine unsichere
    Nummer bei der Übernahme als unbekannt abgelehnt würde.
    """
    from .. import erechnung

    if not erechnung.enthaelt_erechnung(daten):
        return ERechnungBefund(
            erechnung=False,
            meldung='Keine E-Rechnung: Im Dokument steckt kein XML.')

    try:
        gelesen = erechnung.lesen(daten)
    except erechnung.ERechnungFehler as fehler:
        return ERechnungBefund(erechnung=True, meldung=str(fehler))

    felder = {
        archiv.FELD_RECHNUNGSNUMMER: gelesen.nummer,
        archiv.FELD_RECHNUNGSDATUM: gelesen.datum.isoformat(),
        archiv.FELD_NETTOBETRAG: f'{gelesen.betrag_netto:.2f}',
    }
    if gelesen.betrag_brutto is not None:
        felder[archiv.FELD_GESAMTBETRAG] = f'{gelesen.betrag_brutto:.2f}'
    if gelesen.faellig_am is not None:
        felder[archiv.FELD_FAELLIG_AM] = gelesen.faellig_am.isoformat()
    projekt = projekt_aus_referenz(gelesen.projektreferenz)
    if projekt is not None:
        felder[archiv.FELD_PROJEKTNUMMER] = projekt.nummer

    return ERechnungBefund(
        erechnung=True,
        lesbar=True,
        lieferant=gelesen.lieferant,
        projektreferenz=gelesen.projektreferenz,
        felder=felder,
    )


@transaction.atomic
def eingangsrechnung_aus_archiv_erechnung(
    *, daten: bytes, paperless_id: int, projekt: str = '',
) -> tuple[Eingangsrechnung, bool]:
    """Übernimmt eine E-Rechnung aus dem Archiv mit ihren Positionen.

    Die Werte kommen aus dem XML wie beim Upload. Das PDF bleibt in Paperless,
    wenn es das Archiv ist, sonst wird es wie beim Upload gespeichert.
    Rückgabe ``(rechnung, neu)`` für 201 oder 200.

    * ``projekt`` ist die in Paperless geprüfte Projektnummer und hat
      Vorrang vor der Projektreferenz; eine unbekannte Nummer ist ein
      Fehler, eine leere lässt die Referenz entscheiden.
    * Eine wiederholte Übernahme ändert nichts, weil das XML gleich ist.
      Positionen werden nur angelegt, wenn die Rechnung noch keine hat und
      jetzt ein Projekt übergeben wird.
    * Ist dieselbe Rechnung schon per Upload erfasst, erhält sie den Verweis
      ins Archiv. Verweist sie bereits auf ein anderes Dokument, liegt sie
      doppelt im Archiv, und die Übernahme schlägt fehl.
    """
    from .. import erechnung

    gelesen = erechnung.lesen(daten)
    ziel = _projekt_fuer_uebertrag(projekt)
    _einlesen_sperren()

    vorhanden = Eingangsrechnung.objects.filter(
        paperless_id=paperless_id).first()
    if vorhanden is None:
        lieferant = _lieferant_fuer_uebertrag(
            gelesen.lieferant, herkunft='aus einer E-Rechnung')
        vorhanden = _schon_erfasst(gelesen, lieferant, daten)
        if vorhanden is None:
            rechnung = _anlegen_aus_xml(
                gelesen, lieferant, ziel,
                notiz=erechnung.notiz_bauen(
                    gelesen, f'Archivdokument {paperless_id}'),
                daten=daten, bezug=paperless_bezug(paperless_id))
            return rechnung, True
        if vorhanden.paperless_id is not None:
            raise RechnungBereitsErfasst(
                f'Die Rechnung {gelesen.nummer} von {lieferant.name} ist '
                f'bereits aus dem Archivdokument {vorhanden.paperless_id} '
                f'übernommen. Dasselbe Papier liegt offenbar zweimal im '
                f'Archiv; eines davon gehört gelöscht.')

    with transaction.atomic():
        if vorhanden.paperless_id is None:
            bezug = paperless_bezug(paperless_id)
            for name, wert in bezug.items():
                setattr(vorhanden, name, wert)
            vorhanden.save(update_fields=list(bezug))
        _datei_ablegen(vorhanden, daten)
        if ziel is None:
            ziel = projekt_aus_referenz(gelesen.projektreferenz)
        if ziel is not None and not vorhanden.positionen.exists():
            _positionen_aus_xml(vorhanden, gelesen, ziel)
    return vorhanden, False


def projekt_aus_referenz(referenz: str):
    """Laufendes Projekt zur Projektreferenz der Rechnung (BT-11) oder None.

    Zwei Regeln, in dieser Reihenfolge:

    1. Die Referenz **ist** eine Projektnummer ("2026-042").
    2. In der Referenz steht **genau eine** Projektnummer als eigenes Wort
       ("BV Turnhalle, Projekt 2026-042"). Bei mehreren entscheidet der
       Benutzer.

    Abgeschlossene Projekte sind ausgeschlossen, weil auf sie nicht mehr
    kontiert wird.
    """
    sauber = (referenz or '').strip()
    if not sauber:
        return None

    laufend = Projekt.objects.filter(abgeschlossen=False)
    genau = laufend.filter(nummer__iexact=sauber).first()
    if genau is not None:
        return genau

    treffer = [
        projekt for projekt in laufend.only('pk', 'nummer')
        if re.search(rf'(?<![\w-]){re.escape(projekt.nummer)}(?![\w-])',
                     sauber, re.IGNORECASE)
    ]
    return treffer[0] if len(treffer) == 1 else None


def _positionen_aus_xml(rechnung: Eingangsrechnung, gelesen, projekt) -> None:
    """Zeilen des Dokuments als Fremdleistungen mit Zeilenbetrag (BT-131);
    ohne Zeilen eine Summenzeile über den Kopfbetrag."""
    if not gelesen.positionen:
        Fremdleistung.objects.create(
            rechnung=rechnung,
            projekt=projekt,
            bezeichnung=f'Rechnung {rechnung.nummer}',
            menge=Decimal('1'),
            einheit=einheit_tabelle.PAUSCHAL,
            einkaufspreis=rechnung.betrag_netto,
        )
        return

    for position in gelesen.positionen:
        Fremdleistung.objects.create(
            rechnung=rechnung,
            projekt=projekt,
            bezeichnung=position.bezeichnung[:300],
            menge=position.menge,
            einheit=position.einheit,
            einkaufspreis=position.einzelpreis,
            einkauf_netto=position.betrag,
        )
