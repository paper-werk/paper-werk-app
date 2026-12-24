"""Setzt die Rechte der paper-werk-Gruppen an den Modellen von faktura.

Die Rechteliste steht im Code neben den Modellen, weil manuell gepflegte
Gruppen bei neuen Modellen nicht mitwachsen und das als Superuser nicht
auffällt. Idempotent: Jeder Lauf stellt denselben Zustand her.

    python manage.py faktura_rechte
    python manage.py faktura_rechte --trocken   # nur zeigen, nichts ändern

Arbeitsgruppen (Personen) und die Lesegruppe für Dienstzugänge leiten ihre
Rechte aus derselben Modellliste ab. ``erfassung_rechte`` pflegt dieselben
Gruppen; jeder Befehl setzt nur die Rechte seiner App und lässt die übrigen
unverändert. Die Gruppennamen stehen in
``core/gruppen.py``.
"""

from django.contrib.auth.models import Permission

from core import gruppen
from core.rechtebefehl import RechteBefehl

#: Gruppen, die Belege erstellen. Die Verwaltung fehlt, weil sie Superuser
#: ist.
ARBEITSGRUPPEN = [gruppen.BUERO, gruppen.PROJEKTLEITUNG]

#: Lesegruppe für Dienstzugänge (n8n), nur ``view``, damit ein fehlerhafter
#: Workflow keine Buchungsdaten ändert. Schreibrechte werden einzeln
#: vergeben (``DIENST_ZUSAETZLICH``).
GRUPPE_DIENST = gruppen.DIENST

#: Volle Rechte (add, change, view, delete), auch an den Stammdaten.
#
# Die Custom Permissions am Beleg sind enthalten (``archivieren_beleg``,
# ``controlling_ansehen``, ``beleg_wiedereroeffnen``), weil über den
# Modelltyp gefiltert wird. Eine Einschränkung gehört hierher; im Admin
# entfernt, setzte der nächste Lauf das Recht wieder. Ausgenommen sind die
# Rechte in ``NICHT_VERWALTET``.
VOLL = [
    'kontakt',
    # Alle Tabellen eines Kunden einzeln, weil das Kundenformular sonst ein
    # leeres Inline ohne Hinweis zeigt.
    'adresse', 'ansprechpartner', 'kontaktweg',
    'projekt',
    'katalogposition',
    'textbaustein',
    'beleg', 'belegposition',
    'angebot', 'auftrag', 'lieferschein', 'regiebericht',
    'rechnung', 'abschlagsrechnung', 'schlussrechnung', 'teilschlussrechnung',
    # Abnahmen, aus denen die Schlussrechnung entsteht.
    'abnahme',
    'stornorechnung', 'rechnungskorrektur', 'mahnung',
    # Zahlungseingänge; erfasst von denselben Gruppen, die Rechnungen
    # schreiben. Verworfen: eine eigene Gruppe für Zahlungen.
    'zahlung', 'zahlungszuordnung',
]

#: Eingeschränkte Rechte je Tabelle.
#
# Die Firma enthält die Angaben des Absenders (Bankverbindung, Steuernummer,
# Handelsregister). Es gibt genau eine (FirmaAdmin verbietet das Anlegen);
# gelöscht fehlte allen Belegen der Briefkopf.
#
# Frühere Fassungen entstehen nur durch ``erechnung_neu_ausstellen`` und
# dienen als Nachweis: nur ``view``.
#
# Steuersätze: anlegen und ändern, nicht löschen. Positionen speichern den
# Satz als Wert; abgelöst wird über "wählbar", siehe models/steuersatz.py.
#
# Einheiten: nur ändern, weil die Tabelle der UN/ECE-Codeliste folgt, siehe
# models/einheit.py.
EINGESCHRAENKT = {'firma': ['view', 'change'], 'belegfassung': ['view'],
                  'steuersatz': ['view', 'add', 'change'],
                  'einheit': ['view', 'change']}

#: Rechte aus ``VOLL``, die nur die Projektleitung erhält. Wie bei
#: ``erfassung_rechte.NUR_LEITUNG`` geht es um Einkaufspreise und damit um
#: die Spanne des Betriebs.
NUR_LEITUNG = ['einkaufspreise_katalogposition']

#: Modelle, die nur die Projektleitung sieht: Kalkulationen enthalten
#: Einkaufspreise und Zuschläge, Rabatte führen vom Listenpreis zum
#: Einkaufspreis.
MODELLE_NUR_LEITUNG = ['positionskalkulation', 'kalkulationszeile',
                       'kalkulationsvorlage', 'vorlagenzeile',
                       'lieferantenrabatt']

#: Ausgenommen von den Rechten der Lesegruppe.
#
# Die Firma mit Bankverbindung, Steuernummer und Handelsregister. Ein
# Dienstzugang, der Belege abruft, erhält diese Angaben über das PDF und
# braucht die Tabelle nicht.
OHNE_DIENST = ['firma']

#: Rechte der Lesegruppe über ``view`` hinaus, einzeln aufgezählt.
#
# Der Archivierungslauf speichert die Dokumentnummer, weil er sonst dieselbe
# Rechnung erneut ablegt.
#
# Dafür ein eigenes Recht, weil ``change_beleg`` das Ändern von Belegen
# erlaubte. Weitere Einträge aus demselben Grund einzeln ergänzen.
DIENST_ZUSAETZLICH = ['archivieren_beleg', 'kopf_aendern_beleg']

#: Rechte, die der Befehl weder vergibt noch entzieht, obwohl ihr Modell in
#: ``VOLL`` steht. Sie werden einzeln am Benutzer oder über eine eigene
#: Gruppe vergeben.
#
# ``angebot_festschreiben``: Festschreiben, Versenden und Wiedereröffnen von
# Angeboten, nur für benannte Personen.
NICHT_VERWALTET = ['angebot_festschreiben']


class Command(RechteBefehl):
    help = 'Setzt die Faktura-Rechte der paper-werk-Gruppen und von "Faktura Dienst".'
    APP = 'faktura'
    NICHT_VERWALTET = NICHT_VERWALTET

    def sollrechte(self):
        return [
            *((name, self._gewuenschte_rechte(name))
              for name in ARBEITSGRUPPEN),
            (GRUPPE_DIENST, self._dienstrechte()),
            (gruppen.BELEGUEBERNAHME,
             set(self.verwaltete().filter(codename='view_projekt'))),
        ]

    def _gewuenschte_rechte(self, gruppe: str) -> set:
        """Die Rechte einer Arbeitsgruppe als Set von Permission-Objekten.

        Über ``content_type__model``, weil ein Codename auch zu einem Modell
        einer anderen App passen kann.
        """
        gesucht = self.verwaltete()
        if gruppe != gruppen.PROJEKTLEITUNG:
            gesucht = gesucht.exclude(codename__in=NUR_LEITUNG)

        modelle = VOLL if gruppe != gruppen.PROJEKTLEITUNG \
            else VOLL + MODELLE_NUR_LEITUNG
        rechte = set(gesucht.filter(content_type__model__in=modelle))

        for modell, arten in EINGESCHRAENKT.items():
            rechte |= set(gesucht.filter(
                content_type__model=modell,
                codename__in=[f'{art}_{modell}' for art in arten],
            ))

        return rechte

    @staticmethod
    def _dienstrechte() -> set:
        """Nur ``view``, und nur auf den fachlichen Modellen.

        Abgeleitet aus derselben Liste wie die Arbeitsgruppe, damit ein neues
        Modell ohne zweiten Eintrag das Leserecht für Dienstzugänge erhält.
        """
        modelle = [m for m in VOLL if m not in OHNE_DIENST]

        faktura = Permission.objects.filter(content_type__app_label='faktura')

        return set(faktura.filter(
            content_type__model__in=modelle,
            codename__startswith='view_',
        )) | set(faktura.filter(codename__in=DIENST_ZUSAETZLICH))
