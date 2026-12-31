"""Geschäftslogik von faktura, alle Operationen mit Beträgen.

Nicht in Views, Admin oder Templates. Kein HTTP, keine Abhängigkeit von
DRF, Parameter keyword-only. Hier erzwungen: kaufmännische Rundung,
lückenlose Nummern, Unveränderlichkeit festgeschriebener Belege.

``fehler``         die fachlichen Fehler
``summen``         Rechenkern: Positionsnetto, Steuer je Satz, Belegsummen
``anlegen``        Belege anlegen, Stammdaten übernehmen, kopieren, umwandeln
``festschreiben``  Nummer, Festschreiben, Wiedereröffnen, Dokument speichern
``archivierung``   Upload nach Paperless, Archivvermerk, Archivprüfung
``versand``        Versand per E-Mail
``korrektur``      Storno, Rechnungskorrektur, Mahnung
``zahlungen``      offene Posten, Zahlungseingang
``projekte``       Projekt aus Text auflösen, Projektakte, Projektstände
``auswertung``     Umsatzverlauf, Auftragseingang, Umsatz je Kunde
``angebote``       offene Angebote, Ergebnis und Trefferquote
``zuschlaege``     Titelsummen und Zuschläge aus der Positionsnummer
``kumuliert``      kumulierte Darstellung der Abschlagsrechnung
``auftragsleistung`` Leistung aus dem Auftrag in die Schlussrechnung
``abzuege``        Umlage und Sicherheitseinbehalt des Auftraggebers
``regie``          Abrechnung von Regieberichten
``kalkulation``    Kalkulation einer Position und ihr Einheitspreis
``zusammenfuegen`` zwei Rechnungsentwürfe zu einem

Importiert wird über ``faktura.services``.
"""

from ..archiv import ArchivFehler
from ..models import BelegNichtAenderbar
from .abnahme import leistungszeitraum_vorschlag, rechnung_aus_abnahme
from .abschlaege import (
    OffenerAbschlag,
    abgerechnet_in,
    abschlaege_absetzen,
    abschlaege_anderer_auftraege,
    abschlagsrest,
    absetzende_rechnung,
    abzugsblock,
    anrechenbare_abschlagspositionen,
    hat_abschlaege,
    offene_abgesetzte_abschlaege,
    schlussrechnung_zu,
    ueber_schlussrechnung,
    veraltete_abschlagsreste,
)
from .abzuege import (
    abzuege_nach_steuer,
    abzuege_nachrechnen,
    auftragssumme,
    einbehaltsgrundlage,
    fehlende_umlage,
    mehrere_steuersaetze,
    umlage_ergaenzen,
    zahlbetrag,
)
from .angebote import (
    ABLAUF_NACH_TAGEN,
    NACHFASSEN_AB_TAGEN,
    Angebotserfolg,
    Angebotsstand,
    OffenesAngebot,
    angebotserfolg,
    angebotsstand_eintragen,
    mit_angebotsstand,
    offene_angebote,
)
from .anlagen import (
    anlage_dateiname,
    anlage_pdf,
    anlagenquellen,
)
from .anlegen import (
    ANSCHRIFTSFELDER,
    DUPLIZIERBAR,
    AndereAnschrift,
    Duplikat,
    andere_anschrift,
    anfuegen_oder_kumulieren,
    anschrift_uebernehmen,
    anschriftgeber,
    beleg_anlegen,
    beleg_duplizieren,
    beleg_umwandeln,
    empfaenger_abweichungen,
    folgebeleg,
    nachtrag_anlegen,
    offener_abrechnungsentwurf,
    position_hinzufuegen,
    projektbindung,
    pruefe_nacheinander,
    stammdaten_uebernehmen,
    stammdatenwerte,
    titel_ergaenzen,
    umwandelbar,
    zuschlaege_ergaenzen,
)
from .archivierung import (
    Archivbefund,
    Archivbericht,
    archivierung_vermerken,
    beleg_archivieren,
    belegarchiv_pruefen,
)
from .auftragsleistung import (
    OffeneAuftragsposition,
    auftragsleistung_stand,
    auftragsleistung_uebernehmen,
    nimmt_auftragsleistung_auf,
    offene_auftragspositionen,
    pruefe_abschlaege_uebernommen,
)
from .auswertung import (
    Kundenumsatz,
    Mahnstand,
    Monatssumme,
    auftragseingang_je_monat,
    fakturaverlauf,
    fakturiert_im_jahr,
    gemahnte_rechnungen,
    umsatz_je_kunde,
)
from .fehler import (
    AbschlagNichtAbgesetzt,
    AbsetzungVeraltet,
    BelegOhnePositionen,
    BereitsArchiviert,
    DokumentFehlt,
    EmpfaengeradresseFehlt,
    EmpfaengerFehlt,
    EntwurfVorhanden,
    FakturaError,
    FalscherStatus,
    KeineERechnung,
    LeistungFehlt,
    LeistungsdatumFehlt,
    MengeFehlt,
    MengeUeberschritten,
    NichtZusammenfuegbar,
    ProjektFehlt,
    PruefungNichtBestaetigt,
    RechnungWiderspruechlich,
    StandVeraltet,
    StundensatzFehlt,
    UngueltigerBetrag,
    UnzulaessigerSteuersatz,
    VersandFehlgeschlagen,
    WiedereroeffnenGesperrt,
)
from .festschreiben import (
    NUMMERNKREIS,
    PRAEFIX,
    Mengenueberschreitung,
    abgerechnete_mengen,
    beleg_festschreiben,
    beleg_wiedereroeffnen,
    berechneter_wert,
    erechnung_neu_ausstellen,
    mengenueberschreitungen,
    mit_umsatzsteuer,
    naechste_belegnummer,
    pruefe_mahnung_versand,
    steuersaetze,
)
from .gegenprobe import gegenprobe_rechnen
from .kalkulation import (
    ZUSCHLAGSFELDER,
    Kalkulationswerte,
    Sollwerte,
    Zeilenwerte,
    aufschlag_vorgabe,
    kalkulation_berechnen,
    kalkulationen_kopieren,
    kalkulationsabweichung,
    kalkulationsmenge,
    kalkulationspreis_uebernehmen,
    kalkulationswerte,
    neue_kalkulation,
    sollwerte,
    vorlage_anlegen,
    vorlage_uebernehmen,
    zeile_aus_katalog,
)
from .korrektur import (
    mahngebuehr,
    mahnstufe_angleichen,
    mahnung_erstellen,
    nachlass_stornieren,
    rechnung_korrigieren,
    rechnungskorrektur_erstellen,
)
from .kumuliert import (
    KumulierterAbschlag,
    ist_kumulierbar,
    kumulierter_abschlag,
    vorgaenger_abschlaege,
)
from .projekte import (
    Aufloesung,
    Projektauswertung,
    Projektstand,
    Projekttreffer,
    projekt_aufloesen,
    projektakte,
    projektstaende,
)
from .rechnungshinweise import rechnungshinweise
from .regie import (
    Regiestand,
    berechnung_ausnehmen,
    ist_stunde,
    katalogartikel,
    liegende_regie,
    nimmt_regie_auf,
    offene_regiepositionen,
    rechnungsentwuerfe_fuer_regie,
    regie_in_neue_rechnung,
    regie_uebernehmen,
    regieberichte_im_entwurf,
    regiepositionen,
    stundensaetze,
)
from .schlusspruefung import Schlusspruefung, schluss_pruefen, zu_pruefen
from .summen import (
    POSITIONSNETTO,
    Belegmengensumme,
    Belegsummen,
    Steueranteil,
    belegsummen,
    bruttosummen,
    leistungssummen,
    nettosummen,
    positionssumme,
    summe_ueber,
    umsatzsummen,
)
from .versand import (
    Versandanhang,
    absenderadresse,
    beleg_versenden,
    kopieadresse,
    postausgang,
    versand_geht_hinaus,
    versandformat,
)
from .zahlungen import (
    ZAHLUNGSSTAND_ABGERECHNET,
    ZAHLUNGSSTAND_BEZAHLT,
    ZAHLUNGSSTAND_OFFEN,
    ZAHLUNGSSTAND_TEXT,
    ZAHLUNGSSTAND_UEBER_FRIST,
    Einbehalt,
    Einbehalten,
    OffenerPosten,
    Postenstand,
    einbehalt_auszahlen,
    einbehalte,
    einbehalten,
    einbehalten_am_abschlag,
    gekuerzte_abschlaege,
    mahnungshinweise,
    nachlaesse,
    nachlaesse_vorladen,
    nachlass,
    nicht_zugeordnete_zahlungen,
    offene_posten,
    offener_betrag,
    sicherheitseinbehalte,
    tage_ueber_frist,
    zahlung_verbuchen,
    zahlungsstand,
)
from .zusammenfuegen import (
    Zusammenfuegung,
    rechnungen_zusammenfuegen,
    zusammenfuegen_pruefen,
)
from .zuschlaege import (
    Titelsumme,
    Zusammenstellung,
    bezugsfehler,
    gehoert_zu,
    ohne_bezug,
    optionale_zuschlaege,
    titelsummen,
    zusammenstellung,
    zuschlaege_auf_fremdem_auftrag,
    zuschlaege_mit_luecken,
    zuschlaege_nachrechnen,
    zuschlagsbasis,
    zuschlagsbeschreibung,
)

__all__ = [
    'absetzende_rechnung',
    'abzuege_nach_steuer', 'abzuege_nachrechnen', 'auftragssumme',
    'einbehaltsgrundlage', 'fehlende_umlage', 'mehrere_steuersaetze',
    'umlage_ergaenzen', 'zahlbetrag',
    'Titelsumme', 'bezugsfehler', 'gehoert_zu', 'ohne_bezug',
    'optionale_zuschlaege', 'titelsummen',
    'zuschlaege_auf_fremdem_auftrag', 'zuschlaege_mit_luecken',
    'zuschlaege_nachrechnen',
    'zuschlagsbasis', 'zuschlagsbeschreibung', 'Zusammenstellung',
    'zusammenstellung',
    'ZAHLUNGSSTAND_ABGERECHNET', 'ZAHLUNGSSTAND_BEZAHLT', 'ZAHLUNGSSTAND_OFFEN',
    'ZAHLUNGSSTAND_TEXT', 'ZAHLUNGSSTAND_UEBER_FRIST', 'tage_ueber_frist', 'zahlungsstand',
    'leistungszeitraum_vorschlag', 'rechnung_aus_abnahme',
    'leistungssummen', 'umsatzsummen', 'OffenerAbschlag', 'abschlaege_absetzen',
    'abschlaege_anderer_auftraege', 'anrechenbare_abschlagspositionen',
    'offene_abgesetzte_abschlaege', 'hat_abschlaege',
    'schlussrechnung_zu', 'offener_abrechnungsentwurf',
    'ueber_schlussrechnung',
    'AbschlagNichtAbgesetzt', 'AbsetzungVeraltet', 'EntwurfVorhanden',
    'ProjektFehlt', 'PruefungNichtBestaetigt', 'RechnungWiderspruechlich', 'LeistungFehlt',
    'Schlusspruefung', 'gegenprobe_rechnen', 'pruefe_nacheinander',
    'schluss_pruefen', 'zu_pruefen',
    'abgerechnet_in', 'abschlagsrest', 'abzugsblock', 'veraltete_abschlagsreste',
    'KumulierterAbschlag', 'ist_kumulierbar', 'kumulierter_abschlag',
    'vorgaenger_abschlaege',
    'ANSCHRIFTSFELDER', 'DUPLIZIERBAR', 'NUMMERNKREIS', 'POSITIONSNETTO', 'PRAEFIX',
    'ArchivFehler', 'Archivbefund', 'Archivbericht', 'Aufloesung',
    'BelegNichtAenderbar', 'BelegOhnePositionen', 'Belegmengensumme',
    'Belegsummen', 'BereitsArchiviert', 'DokumentFehlt', 'Duplikat',
    'EmpfaengerFehlt',
    'EmpfaengeradresseFehlt', 'FakturaError', 'FalscherStatus',
    'KeineERechnung', 'Kundenumsatz', 'LeistungsdatumFehlt', 'Mahnstand',
    'MengeFehlt', 'MengeUeberschritten', 'Mengenueberschreitung', 'Monatssumme',
    'OffenerPosten', 'Postenstand',
    'Projektauswertung', 'Projektstand', 'Projekttreffer', 'Steueranteil',
    'UngueltigerBetrag', 'UnzulaessigerSteuersatz', 'VersandFehlgeschlagen',
    'Versandanhang', 'WiedereroeffnenGesperrt', 'abgerechnete_mengen',
    'absenderadresse', 'anschriftgeber', 'beleg_duplizieren',
    'kopieadresse', 'postausgang',
    'anlage_dateiname',
    'anlage_pdf',
    'anlagenquellen',
    'archivierung_vermerken',
    'auftragseingang_je_monat', 'beleg_anlegen', 'beleg_archivieren',
    'beleg_festschreiben', 'beleg_umwandeln', 'beleg_versenden',
    'umwandelbar',
    'beleg_wiedereroeffnen', 'belegarchiv_pruefen', 'belegsummen', 'bruttosummen',
    'AndereAnschrift', 'andere_anschrift', 'anschrift_uebernehmen',
    'berechneter_wert', 'empfaenger_abweichungen', 'erechnung_neu_ausstellen',
    'fakturaverlauf', 'fakturiert_im_jahr', 'gemahnte_rechnungen',
    'mahngebuehr', 'mahnstufe_angleichen', 'mahnung_erstellen',
    'mengenueberschreitungen', 'nachlaesse', 'nachlaesse_vorladen', 'nachlass',
    'naechste_belegnummer', 'nachtrag_anlegen',
    'Einbehalt', 'Einbehalten', 'einbehalt_auszahlen', 'einbehalte',
    'einbehalten', 'einbehalten_am_abschlag', 'gekuerzte_abschlaege',
    'mahnungshinweise',
    'nicht_zugeordnete_zahlungen', 'steuersaetze', 'mit_umsatzsteuer',
    'pruefe_mahnung_versand',
    'folgebeleg',
    'projektbindung', 'rechnungshinweise', 'offene_posten', 'offener_betrag',
    'position_hinzufuegen',
    'titel_ergaenzen',
    'zuschlaege_ergaenzen',
    'positionssumme', 'projekt_aufloesen', 'projektakte', 'projektstaende',
    'nachlass_stornieren', 'rechnung_korrigieren',
    'rechnungskorrektur_erstellen',
    'stammdaten_uebernehmen', 'stammdatenwerte', 'summe_ueber',
    'umsatz_je_kunde', 'versand_geht_hinaus', 'versandformat',
    'sicherheitseinbehalte', 'zahlung_verbuchen',
    'Regiestand', 'StandVeraltet', 'StundensatzFehlt', 'berechnung_ausnehmen', 'ist_stunde',
    'NichtZusammenfuegbar', 'Zusammenfuegung', 'rechnungen_zusammenfuegen',
    'zusammenfuegen_pruefen',
    'katalogartikel', 'liegende_regie', 'nimmt_regie_auf', 'offene_regiepositionen',
    'rechnungsentwuerfe_fuer_regie', 'regie_in_neue_rechnung',
    'OffeneAuftragsposition', 'auftragsleistung_stand',
    'auftragsleistung_uebernehmen', 'nimmt_auftragsleistung_auf',
    'offene_auftragspositionen',
    'pruefe_abschlaege_uebernommen', 'anfuegen_oder_kumulieren',
    'regie_uebernehmen', 'regieberichte_im_entwurf', 'regiepositionen', 'stundensaetze',
    'ZUSCHLAGSFELDER', 'Kalkulationswerte', 'Zeilenwerte',
    'aufschlag_vorgabe', 'kalkulation_berechnen', 'kalkulationen_kopieren',
    'kalkulationsabweichung', 'kalkulationsmenge',
    'kalkulationspreis_uebernehmen', 'kalkulationswerte', 'neue_kalkulation',
    'Sollwerte', 'sollwerte',
    'ABLAUF_NACH_TAGEN', 'NACHFASSEN_AB_TAGEN', 'Angebotserfolg',
    'Angebotsstand', 'OffenesAngebot', 'angebotserfolg',
    'angebotsstand_eintragen', 'mit_angebotsstand', 'nettosummen', 'offene_angebote',
    'vorlage_anlegen', 'vorlage_uebernehmen', 'zeile_aus_katalog',
]
