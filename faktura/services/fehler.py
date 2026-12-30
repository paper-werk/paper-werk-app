"""Fachliche Exceptions von faktura.

Alle erben von ``core.exceptions.FachlicherFehler``: In der API werden sie
zu einer Response mit dem Statuscode der Klasse (Default 400), im Admin zu
einer Meldung.
"""

from core.exceptions import FachlicherFehler


class FakturaError(FachlicherFehler):
    """Basisklasse, die Admin und Views fangen."""


class BelegOhnePositionen(FakturaError):
    pass


class MengeUeberschritten(FakturaError):
    """Abrechnung über die beauftragte Menge ohne Bestätigung. Mit
    Bestätigung zulässig (``beleg_festschreiben(mengen_bestaetigt=True)``)."""

    http_status = 409


class LeistungsdatumFehlt(FakturaError):
    pass


class MengeFehlt(FakturaError):
    """Position ohne Menge, beim Festschreiben oder an einer anderen Belegart
    (``BelegTyp.mit_offener_menge``)."""


class EmpfaengerFehlt(FakturaError):
    pass


class FalscherStatus(FakturaError):
    """Operation passt nicht zum Zustand des Belegs; 409, weil der Request
    gültig ist, der Zustand ihn aber nicht zulässt."""

    http_status = 409


class ProjektFehlt(FalscherStatus):
    """Abschlags-, Teilschluss- oder Schlussrechnung ohne Projekt."""

    def __init__(self):
        super().__init__(
            'Abschlags- und Schlussrechnungen brauchen ein Projekt, sonst '
            'werden Abschläge nicht abgesetzt. Projekt am Auftrag oder am '
            'Beleg eintragen.')


class EntwurfVorhanden(FalscherStatus):
    """Im Projekt ist noch eine Abschlags-, Teilschluss- oder
    Schlussrechnung im Entwurf (``pruefe_nacheinander``)."""

    #: Mit Platzhalter, damit der Admin den Entwurf verlinken kann.
    VORLAGE = 'Noch im Entwurf: {}. Zuerst versenden oder löschen.'

    def __init__(self, entwurf):
        self.entwurf = entwurf
        super().__init__(self.VORLAGE.format(
            f'{entwurf.rechnungsbezeichnung} (Entwurf {entwurf.pk})'))


class AbschlagNichtAbgesetzt(FalscherStatus):
    """Eine (Teil-)Schlussrechnung setzt einen gestellten Abschlag nicht
    ab."""


class UngueltigerBetrag(FakturaError):
    pass


class AbsetzungVeraltet(UngueltigerBetrag):
    """Zahlungen auf einen Abschlag haben sich seit dem Absetzen
    geändert."""


class RechnungWiderspruechlich(FakturaError):
    """Beträge einer (Teil-)Schlussrechnung passen nicht zu Abschlägen und
    Zahlungen (``services.schlusspruefung``)."""

    http_status = 409


class PruefungNichtBestaetigt(FakturaError):
    """Der Betrag einer (Teil-)Schlussrechnung ist nicht bestätigt."""

    http_status = 409


class WiedereroeffnenGesperrt(FakturaError):
    """Diese Belegart lässt sich nicht wieder öffnen. Rechnungen werden
    storniert oder korrigiert."""

    http_status = 409


class NichtZusammenfuegbar(FakturaError):
    """Zwei Rechnungen lassen sich nicht zusammenfügen
    (``services.zusammenfuegen``)."""

    http_status = 409


class LeistungFehlt(RechnungWiderspruechlich):
    """Eine (Teil-)Schlussrechnung ohne Leistung, nur mit Abzügen."""


class StandVeraltet(FakturaError):
    """Der Betrag, den die Maske angezeigt hat, gilt nicht mehr."""

    http_status = 409


class StundensatzFehlt(FakturaError):
    """Übernahme von Regiestunden ohne Stundensatz."""


class UnzulaessigerSteuersatz(FakturaError):
    """Umsatzsteuer, wo keine ausgewiesen werden darf: Kleinunternehmer
    (§ 19 UStG) oder ein Steuerfall wie § 13b."""


class BereitsArchiviert(FakturaError):
    """Der Beleg ist bereits unter einer anderen Dokumentnummer archiviert,
    also vermutlich doppelt."""

    http_status = 409


class EmpfaengeradresseFehlt(FakturaError):
    """Keine E-Mail-Adresse für den Versand.

    Als Exception, damit der Beleg nicht fälschlich als versendet gilt.
    """

    http_status = 422


class VersandFehlgeschlagen(FakturaError):
    """Der Beleg ist festgeschrieben, der Versand fehlgeschlagen. Die
    Meldung enthält beides, damit klar ist, dass die Nummer vergeben ist."""

    http_status = 502


class KeineERechnung(FakturaError):
    """XML verlangt, aber für diesen Beleg nicht vorhanden. Gemeldet vor dem
    Festschreiben, wo es prüfbar ist."""

    http_status = 422


class DokumentFehlt(FakturaError):
    """PDF des Belegs nicht erzeugt oder nicht gespeichert; 422, weil der
    Request gültig, aber nicht ausführbar ist."""

    http_status = 422
