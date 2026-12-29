"""Fremdangebote: Upload, Übernahme der gelesenen Werte, Prüfung, Archiv
(``docs/fremdangebote.md``).

Gelesen wird außerhalb der Anwendung. ``angebot_melden`` löst dafür das
Ereignis ``fremdangebot.hochgeladen`` aus, das Ergebnis übernimmt
``angebot_einlesen``.
"""

import hashlib
from decimal import Decimal

from django.core.files.base import ContentFile
from django.db import transaction
from django.db.models.signals import post_delete
from django.dispatch import receiver
from django.utils import timezone

from core import erweiterungen, rechnen
from faktura import archiv
from faktura.formate import menge as menge_text
from faktura.models import Beleg, Belegposition, BelegTyp, Kontakt, Projekt
from faktura.models import einheit as einheit_tabelle
from faktura.models import steuersatz as steuersatz_tabelle
from faktura.services import position_hinzufuegen, positionssumme

from ..models import Fremdangebot, Fremdangebotsposition
from .ablage import Ablageart, datei_loeschen, dateiname_sauber
from .eingang import _lieferant_fuer_uebertrag, projekt_aus_referenz
from .fehler import (
    AngebotGeprueft,
    AngebotUnvollstaendig,
    KeinPdf,
    NichtsAbzurechnen,
    ZielUngeeignet,
)

#: Name der Ereignisquelle und Aktion (``docs/webhooks.md``).
QUELLE = 'fremdangebot'
HOCHGELADEN = 'hochgeladen'

#: Dokumenttyp im Archiv; ``paperless_einrichten`` legt ihn an.
DOKUMENTTYP = 'Fremdangebot'


# ── Anlegen ───────────────────────────────────────────────────────────────

def angebot_hochladen(*, daten: bytes, dateiname: str, projekt=None,
                      ) -> tuple[Fremdangebot, bool]:
    """Legt aus einem hochgeladenen PDF ein Fremdangebot an und meldet es zum
    Einlesen. Dieselbe Datei ein zweites Mal liefert das vorhandene:
    ``(angebot, neu)``."""
    _pdf_pruefen(daten)
    pruefsumme = hashlib.sha256(daten).hexdigest()
    vorhanden = Fremdangebot.objects.filter(pdf_sha256=pruefsumme).first()
    if vorhanden is not None:
        return vorhanden, False
    with transaction.atomic():
        angebot = _anlegen(daten, pruefsumme, dateiname, projekt)
        angebot_melden(angebot)
    return angebot, True


def angebot_aus_paperless(*, daten: bytes, dateiname: str, paperless_id: int,
                          projekt: str = '') -> tuple[Fremdangebot, bool]:
    """Übernimmt ein Dokument aus Paperless. Rückgabe ``(angebot, neu)``.

    Löst kein Ereignis aus, weil der aufrufende Workflow selbst einliest. Eine
    Projektnummer, zu der es kein laufendes Projekt gibt, bleibt
    unberücksichtigt; der Benutzer wählt das Projekt bei der Prüfung.
    """
    _pdf_pruefen(daten)
    pruefsumme = hashlib.sha256(daten).hexdigest()
    vorhanden = (
        Fremdangebot.objects.filter(paperless_id=paperless_id).first()
        or Fremdangebot.objects.filter(pdf_sha256=pruefsumme).first())
    if vorhanden is not None:
        return vorhanden, False

    if archiv.systemname() == 'paperless':
        # Das Dokument liegt schon im Archiv, eine Kopie wäre doppelt.
        return Fremdangebot.objects.create(
            pdf_sha256=pruefsumme, dateiname=dateiname[:200],
            projekt=projekt_aus_referenz(projekt),
            paperless_id=paperless_id, archiv_id=paperless_id), True
    return _anlegen(daten, pruefsumme, dateiname,
                    projekt_aus_referenz(projekt),
                    paperless_id=paperless_id), True


def _pdf_pruefen(daten: bytes) -> None:
    # Der Header darf laut Spezifikation in den ersten 1024 Bytes stehen.
    if b'%PDF-' not in daten[:1024]:
        raise KeinPdf('Die Datei ist kein PDF.')


def _anlegen(daten, pruefsumme, dateiname, projekt, **weitere
             ) -> Fremdangebot:
    angebot = Fremdangebot(
        projekt=projekt, pdf_sha256=pruefsumme, dateiname=dateiname[:200],
        **weitere)
    angebot.pdf.save(f'{dateiname_sauber(dateiname, "angebot")}.pdf',
                     ContentFile(daten), save=False)
    angebot.save()
    return angebot


@receiver(post_delete, sender=Fremdangebot)
def _datei_loeschen(sender, instance, **kwargs):
        datei_loeschen(instance.pdf)


# ── Einlesen ──────────────────────────────────────────────────────────────

def einleser_eingerichtet() -> bool:
    """Ob eine Ereignisregel neue Fremdangebote meldet."""
    from core.models import Ereignisregel

    return any(regel.trifft_zu(HOCHGELADEN, '') for regel in
               Ereignisregel.objects.filter(aktiv=True, quelle=QUELLE))


def angebot_melden(angebot: Fremdangebot) -> None:
    """Löst das Ereignis aus, auf das der Einleser hört."""
    erweiterungen.ereignis(QUELLE, HOCHGELADEN, angebot)


def angebot_einlesen(*, angebot_id: int, werte: dict) -> Fremdangebot:
    """Übernimmt die gelesenen Werte und ersetzt vorhandene Positionen.

    ``werte`` folgt ``api.GelesenesAngebotSerializer``. Ein Projekt, das schon
    gewählt ist, bleibt; ein gelesenes gilt nur, wenn es eindeutig ist. Nach der
    Prüfung wird nichts mehr überschrieben (``AngebotGeprueft``).
    """
    with transaction.atomic():
        angebot = Fremdangebot.objects.select_for_update().get(pk=angebot_id)
        if angebot.geprueft:
            raise AngebotGeprueft(
                f'{angebot} ist geprüft und wird nicht mehr überschrieben.')

        name = (werte.get('lieferant') or '').strip()[:200]
        angebot.lieferant_gelesen = name
        angebot.lieferant = _bekannter_lieferant(name)
        angebot.nummer = (werte.get('nummer') or '').strip()[:50]
        angebot.datum = werte.get('datum')
        angebot.gueltig_bis = werte.get('gueltig_bis')
        angebot.betrag_netto = _cent(werte.get('betrag_netto'))
        if angebot.projekt_id is None:
            angebot.projekt = projekt_aus_referenz(
                werte.get('projektreferenz') or '')
        angebot.notiz = (angebot.notiz
                         or (werte.get('notiz') or '').strip())
        angebot.einleser = (werte.get('einleser') or '')[:200]
        angebot.eingelesen_am = timezone.now()
        angebot.lesefehler = ''
        angebot.save()

        angebot.positionen.all().delete()
        for gelesen in werte.get('positionen') or []:
            _position_anlegen(angebot, gelesen)
    return angebot


def lesefehler_vermerken(*, angebot_id: int, meldung: str) -> Fremdangebot:
    """Vermerkt, warum das Dokument nicht gelesen wurde. Schon gelesene Werte
    bleiben."""
    angebot = Fremdangebot.objects.get(pk=angebot_id)
    if not angebot.geprueft:
        angebot.lesefehler = meldung.strip()[:1000] or 'Ohne Angabe.'
        angebot.save(update_fields=['lesefehler'])
    return angebot


def _cent(wert) -> Decimal | None:
    return None if wert is None else rechnen.auf_cent(wert)


def _bekannter_lieferant(name: str) -> Kontakt | None:
    if not name:
        return None
    return Kontakt.objects.filter(
        name__iexact=name, ist_lieferant=True).order_by('pk').first()


def _position_anlegen(angebot, gelesen: dict) -> None:
    """Legt eine gelesene Position an (R-225).

    Fehlt der Einzelpreis, folgt er aus Betrag und Menge; fehlt der Betrag, aus
    Menge und Preis. Eine unbekannte Einheit wird zur Vorgabe und steht im
    Langtext.
    """
    menge = gelesen.get('menge')
    menge = Decimal('1') if menge is None else menge
    preis, betrag = gelesen.get('einzelpreis'), _cent(gelesen.get('betrag'))
    if preis is None:
        preis = (betrag / menge if betrag is not None and menge
                 else Decimal('0'))
    langtext = (gelesen.get('langtext') or '').strip()
    einheit_text = (gelesen.get('einheit') or '').strip()
    einheit = einheit_tabelle.code_zum_text(einheit_text)
    if einheit_text and not einheit:
        langtext = f'{langtext}\nEinheit laut Angebot: {einheit_text}'.strip()

    Fremdangebotsposition.objects.create(
        angebot=angebot,
        position=(gelesen.get('position') or '').strip()[:20],
        bezeichnung=(gelesen.get('bezeichnung') or '').strip()[:300]
        or 'Ohne Bezeichnung',
        langtext=langtext,
        menge=menge,
        einheit=einheit or einheit_tabelle.VORGABE,
        einzelpreis=rechnen.auf_stufe(preis, Decimal('0.0001')),
        betrag_netto=betrag,
        optional=bool(gelesen.get('optional')),
    )


def rechenabweichungen(angebot: Fremdangebot) -> list[Fremdangebotsposition]:
    """Positionen, deren Betrag nicht Menge mal Preis ist: Lesefehler oder
    Rabatt auf der Zeile."""
    return [p for p in angebot.positionen.all()
            if p.betrag_netto != p.errechnet]


# ── Prüfung und Archiv ────────────────────────────────────────────────────

def pruefung_abschliessen(angebot_id: int) -> Fremdangebot:
    """Nach dem Setzen von ``geprueft``: legt einen unbekannten Lieferanten an
    und übergibt das PDF nach dem Commit dem Archiv."""
    angebot = Fremdangebot.objects.select_related('lieferant').get(
        pk=angebot_id)
    if angebot.lieferant_id is None:
        if not angebot.lieferant_gelesen:
            raise AngebotUnvollstaendig('Lieferant wählen.')
        angebot.lieferant = _lieferant_fuer_uebertrag(
            angebot.lieferant_gelesen, herkunft='aus einem Angebot')
        angebot.save(update_fields=['lieferant'])
    ABLAGE.anstossen(angebot.pk)
    return angebot


def metadaten_fuer(angebot: Fremdangebot) -> archiv.Metadaten:
    projekt: Projekt | None = angebot.projekt
    titel = ' '.join(t for t in (
        'Fremdangebot', angebot.nummer, '-', angebot.lieferantenname) if t)
    return archiv.Metadaten(
        titel=titel, dokumenttyp=DOKUMENTTYP, belegart=DOKUMENTTYP,
        datum=angebot.datum or timezone.localdate(angebot.erfasst_am),
        korrespondent=angebot.lieferantenname,
        projektnummer=projekt.nummer if projekt else '',
        projekt=projekt.bezeichnung if projekt else '')


#: Archiviert wird nach der Prüfung.
ABLAGE = Ablageart(modell=Fremdangebot, datei='pdf',
                   metadaten=metadaten_fuer, bereit={'geprueft': True})


# ── Übernahme ins eigene Angebot ──────────────────────────────────────────

def uebernehmbare_angebote(projekt):
    """Geprüfte Fremdangebote eines Projekts."""
    return Fremdangebot.objects.filter(
        projekt=projekt, geprueft=True, positionen__isnull=False).distinct()


def nimmt_fremdangebot_auf(beleg: Beleg) -> bool:
    return (beleg.typ == BelegTyp.ANGEBOT and beleg.ist_aenderbar
            and beleg.projekt_id is not None)


def verkaufspreis(einkaufspreis: Decimal, aufschlag: Decimal) -> Decimal:
    """Einkaufspreis plus Aufschlag in Prozent, auf Cent (R-226)."""
    return rechnen.auf_cent(einkaufspreis * (1 + aufschlag / Decimal('100')))


def verkaufsposition(fremd: Fremdangebotsposition,
                     aufschlag: Decimal) -> dict[str, object]:
    """Bezeichnung, Menge, Einheit und Preis der eigenen Position (R-226).

    Der auf Cent gerundete Preis je Einheit trifft bei kleinen Preisen und
    großen Mengen den Betrag nicht: 10.000 Stk zu 0,0034 € ergäben 0,00 €.
    Weicht er um mehr als 1 % ab, wird die Position eine Pauschale mit der
    Menge in der Bezeichnung, wie bei weiterberechneten Fremdleistungen.
    """
    preis = verkaufspreis(fremd.einkaufspreis, aufschlag)
    soll = verkaufspreis(fremd.betrag_netto, aufschlag)
    ist = positionssumme(menge=fremd.menge, einzelpreis=preis)
    if abs(ist - soll) * 100 <= abs(soll):
        return {'bezeichnung': fremd.bezeichnung, 'menge': fremd.menge,
                'einheit': fremd.einheit, 'einzelpreis': preis}
    zusatz = f' ({menge_text(fremd.menge)} {fremd.einheit_anzeige})'
    laenge = Belegposition._meta.get_field('bezeichnung').max_length
    return {
        'bezeichnung': fremd.bezeichnung[:laenge - len(zusatz)] + zusatz,
        'menge': Decimal('1'), 'einheit': einheit_tabelle.PAUSCHAL,
        'einzelpreis': soll}


@transaction.atomic
def in_angebot_uebernehmen(*, angebot_id: int, beleg_id: int, position_ids,
                           aufschlag: Decimal) -> list[Belegposition]:
    """Hängt Positionen eines geprüften Fremdangebots an den Entwurf eines
    eigenen Angebots desselben Projekts, mit Aufschlag auf den Einkaufspreis.

    Lieferant und Bezug bleiben intern (``Belegposition.lieferant``,
    ``uebernommen_in``). Optionale Positionen bleiben optional.
    """
    beleg = Beleg.objects.select_for_update().get(pk=beleg_id)
    angebot = Fremdangebot.objects.get(pk=angebot_id)
    if not nimmt_fremdangebot_auf(beleg):
        raise ZielUngeeignet(
            f'{beleg} ist kein Angebotsentwurf mit Projekt.')
    if not angebot.geprueft or angebot.projekt_id != beleg.projekt_id:
        raise ZielUngeeignet(
            f'{angebot} ist nicht geprüft oder gehört zu einem anderen '
            f'Projekt.')
    kennungen = set(position_ids)
    auswahl = list(angebot.positionen.filter(pk__in=kennungen))
    if not auswahl or len(auswahl) != len(kennungen):
        raise NichtsAbzurechnen(
            'Die Auswahl ist leer oder veraltet. Seite neu laden.')

    angelegt = []
    for fremd in auswahl:
        position = position_hinzufuegen(
            beleg=beleg, langtext=fremd.langtext,
            **verkaufsposition(fremd, aufschlag),
            steuersatz=steuersatz_tabelle.vorgabe(),
            optional=fremd.optional, lieferant=angebot.lieferant)
        Fremdangebotsposition.objects.filter(pk=fremd.pk).update(
            uebernommen_in=position)
        angelegt.append(position)
    return angelegt
