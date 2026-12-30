"""Services der Leistungserfassung, ohne HTTP und DRF.

``fehler``      die fachlichen Fehler
``erfassen``    Zeilen erfassen und ändern, Leistungsnachweis
``abrechnen``   Vorschau und Übernahme in Rechnungen
``ablage``      Dokumente von Lieferanten im Archiv
``eingang``     Eingangsrechnungen aus Archiv und E-Rechnung
``fremdangebot`` Angebote von Lieferanten: Upload, Einlesen, Archiv
``auswertung``  Kosten, Stunden, offene Leistung, Auslastung, Altersstaffel
``zuordnung``   Fremdleistungen zu Auftragspositionen, auch über den
                Fremdschlüssel

Importiert wird über ``erfassung.services``.
"""

from ..models import Erfassungszeile
from .abrechnen import (
    GRUND_AUFWAND,
    GRUND_EINHEIT_ABWEICHEND,
    GRUND_NICHT_ABRECHENBAR,
    GRUND_OHNE_AUFTRAGSPOSITION,
    GRUND_OHNE_UMFANG,
    GRUND_OHNE_WERT,
    GRUND_SCHON_ABGERECHNET,
    NOCH_NICHT_ABGERECHNET,
    VIERTELSTUNDE,
    Abrechnungsposition,
    Auftragsgruppe,
    Ausschluss,
    Fremdleistungsgruppe,
    Fremdposition,
    Grundlagengruppe,
    Personenzeilen,
    Uebernahmevorschau,
    abrechnungsvorschau,
    abweichende_mengen,
    aufgerundete_stunden,
    grund_ohne_auftragspreis,
    in_rechnung_uebernehmen,
    nicht_abgerechnet,
    nicht_uebernehmbare_fremdleistungen,
    nur_zum_auftragspreis,
    offene_fremdleistungen,
    offene_leistungen,
    unter_einkaufspreis,
)
from .auswertung import (
    Altersklasse,
    Aufwandszeile,
    Auslastung,
    Monatsstunden,
    Personalkosten,
    _fachnummer,
    _faecher,
    abgerechnete_fremdleistung_je_projekt,
    aeltester_offener_posten_je_projekt,
    aufwand_je_leistung,
    aufwand_je_monat,
    aufwand_je_person,
    auslastung_je_person,
    fremdkosten_je_projekt,
    offene_fremdleistung_gesamt,
    offene_fremdleistung_je_projekt,
    offene_leistung_gesamt,
    offene_leistung_je_projekt,
    offene_leistung_nach_alter,
    personalkosten_je_projekt,
    stunden_je_projekt,
    unvollstaendige_eingangsrechnungen,
)
from .eingang import (
    ERechnungBefund,
    eingangsrechnung_aus_archiv,
    eingangsrechnung_aus_archiv_erechnung,
    eingangsrechnung_aus_xml,
    erechnung_befund,
    projekt_aus_referenz,
)
from .erfassen import (
    Mengensumme,
    Zeitaufstellung,
    hat_nachweis,
    nachweis_zur_rechnung,
    zeile_aendern,
    zeile_erfassen,
    zeitaufstellung,
    zeitsumme,
)
from .fehler import (
    AngebotGeprueft,
    AngebotUnvollstaendig,
    ErfassungError,
    KeinPdf,
    LeistungNichtKontierbar,
    LieferantFehlt,
    MehrereProjekte,
    NichtsAbzurechnen,
    PersonFehlt,
    ProjektAbgeschlossen,
    ProjektUnbekannt,
    RechnungBereitsErfasst,
    UebertragGesperrt,
    ZeileAbgerechnet,
    ZielUngeeignet,
)
from .fremdangebot import (
    angebot_aus_paperless,
    angebot_einlesen,
    angebot_hochladen,
    angebot_melden,
    einleser_eingerichtet,
    in_angebot_uebernehmen,
    lesefehler_vermerken,
    nimmt_fremdangebot_auf,
    pruefung_abschliessen,
    rechenabweichungen,
    uebernehmbare_angebote,
    verkaufspreis,
)
from .zuordnung import (
    Zuordnungsbefund,
    auftragsposition_setzen,
    auftragsposition_zum_fremdschluessel,
    ueber_fremdschluessel_zuordnen,
    zuordenbare_positionen,
)

__all__ = [
    'AngebotGeprueft', 'AngebotUnvollstaendig', 'KeinPdf',
    'angebot_aus_paperless', 'angebot_einlesen',
    'angebot_hochladen', 'angebot_melden', 'einleser_eingerichtet',
    'lesefehler_vermerken',
    'pruefung_abschliessen', 'rechenabweichungen',
    'in_angebot_uebernehmen', 'nimmt_fremdangebot_auf',
    'uebernehmbare_angebote', 'verkaufspreis',
    'GRUND_AUFWAND', 'GRUND_EINHEIT_ABWEICHEND', 'GRUND_NICHT_ABRECHENBAR',
    'GRUND_OHNE_AUFTRAGSPOSITION', 'GRUND_OHNE_UMFANG', 'GRUND_OHNE_WERT',
    'GRUND_SCHON_ABGERECHNET', 'NOCH_NICHT_ABGERECHNET', 'VIERTELSTUNDE',
    'Abrechnungsposition', 'Altersklasse', 'Auftragsgruppe', 'Ausschluss',
    'Aufwandszeile',
    'Auslastung', 'ERechnungBefund', 'ErfassungError', 'Erfassungszeile', 'Fremdleistungsgruppe',
    'Fremdposition', 'Grundlagengruppe', 'LeistungNichtKontierbar',
    'LieferantFehlt', 'MehrereProjekte', 'Mengensumme', 'Monatsstunden',
    'NichtsAbzurechnen', 'Personalkosten', 'Personenzeilen', 'PersonFehlt',
    'ProjektAbgeschlossen', 'ProjektUnbekannt', 'RechnungBereitsErfasst',
    'UebertragGesperrt', 'Uebernahmevorschau', 'ZeileAbgerechnet',
    'Zeitaufstellung', 'ZielUngeeignet', '_fachnummer', '_faecher',
    'abrechnungsvorschau', 'aeltester_offener_posten_je_projekt',
    'abgerechnete_fremdleistung_je_projekt', 'aufgerundete_stunden',
    'aufwand_je_leistung', 'aufwand_je_monat',
    'aufwand_je_person', 'auslastung_je_person', 'eingangsrechnung_aus_archiv',
    'eingangsrechnung_aus_archiv_erechnung', 'eingangsrechnung_aus_xml',
    'erechnung_befund', 'fremdkosten_je_projekt', 'projekt_aus_referenz',
    'grund_ohne_auftragspreis', 'in_rechnung_uebernehmen',
    'nicht_uebernehmbare_fremdleistungen', 'nur_zum_auftragspreis',
    'offene_fremdleistung_gesamt',
    'offene_fremdleistung_je_projekt', 'offene_fremdleistungen',
    'offene_leistung_gesamt', 'offene_leistung_je_projekt',
    'abweichende_mengen', 'nicht_abgerechnet', 'unter_einkaufspreis',
    'offene_leistung_nach_alter', 'offene_leistungen',
    'personalkosten_je_projekt', 'stunden_je_projekt',
    'unvollstaendige_eingangsrechnungen', 'zeile_aendern', 'zeile_erfassen',
    'hat_nachweis', 'nachweis_zur_rechnung',
    'zeitaufstellung', 'zeitsumme',
    'Zuordnungsbefund', 'auftragsposition_setzen',
    'auftragsposition_zum_fremdschluessel', 'ueber_fremdschluessel_zuordnen',
    'zuordenbare_positionen',
]
