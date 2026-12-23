# Verwaltung

Die Gruppe „Verwaltung“ ist für Administratoren: Benutzer, Gruppen,
API-Schlüssel, Anmeldesperren und Ereignisse. Wer hier nichts sieht,
braucht hier nichts.

## Benutzer {#user}

Jede Person, die mit Paper-Werk arbeitet, hat ein Konto. Es gibt zwei Wege
der Anmeldung:

- **Mit Microsoft**, wenn die Installation an Microsoft Entra ID
  angebunden ist. Das Konto entsteht bei der ersten Anmeldung von selbst.
  Welche Gruppen es hat, bestimmt die Rolle, die der Person in Entra
  zugewiesen ist (siehe [Gruppen](#group)); ohne eine dieser Rollen kommt
  niemand herein.
- **Mit Benutzername und Passwort**: Diese Konten legt ein Administrator
  hier an. Der lokale Zugang bleibt auch bei Microsoft-Anbindung erhalten,
  als Notfallweg, falls das Verzeichnis nicht antwortet.

Selbst registrieren kann sich niemand.

**Die Liste** zeigt Benutzername, E-Mail, Vorname, Nachname, Mitarbeiter-
Status und Aktiv.

**Anlegen:** „+“, dann **Benutzername**, **Passwort** zweimal, E-Mail,
Vorname und Nachname. Nach dem Sichern öffnet sich die volle Maske:

- **Persönliche Informationen**: Name und E-Mail. Der Name steht in der
  Erfassung, im Leistungsnachweis und im Verlauf.
- **Berechtigungen**:
  - **Aktiv**: Ohne den Haken kann sich das Konto nicht anmelden.
  - **Mitarbeiter-Status**: nötig, um Paper-Werk überhaupt zu betreten.
  - **Administrator-Status**: hat alle Rechte, ohne dass sie einzeln
    vergeben sind.
  - **Gruppen**: Über sie bekommt das Konto seine Rechte. Vergeben Sie
    Rechte über Gruppen, nicht einzeln unter „Benutzerberechtigungen“.
- **Wichtige Daten**: letzte Anmeldung und Mitglied seit.

**Passwort:** Im Feld „Passwort“ der Maske führt der Knopf **Passwort
zurücksetzen** (bei Konten ohne Passwort **Passwort setzen**) zu einer
eigenen Seite. Jeder
Benutzer ändert sein eigenes Passwort über seinen Namen unten in der
Seitenleiste.

**Ausscheidende Mitarbeiter** deaktivieren Sie (Haken „Aktiv“ heraus),
statt sie zu löschen. Ihr Name hängt an Belegen, die sie festgeschrieben
haben, und an erfassten Stunden; ein solches Konto lässt sich auch gar
nicht löschen.

**Den letzten Administrator** schützt Paper-Werk: Ein Konto, das als
einziges aktiv ist und Mitarbeiter- und Administrator-Status hat, lässt
sich weder herabstufen noch deaktivieren noch löschen. Die Meldung sagt,
was zuerst zu tun ist: einem anderen Konto diese Rechte geben.

Bei Microsoft-Konten werden Gruppen, Mitarbeiter- und Administrator-Status
bei jeder Anmeldung aus den Rollen in Entra neu gesetzt. Eine Änderung
hier hält also nur bis zur nächsten Anmeldung; ändern Sie die Rolle in
Entra.

## Gruppen {#group}

Gruppen bündeln Rechte. Paper-Werk bringt diese Gruppen mit:

| Gruppe | Für wen | Darf |
|---|---|---|
| paper-werk-buero | Büro | Kontakte, Projekte, Katalog, Textbausteine, alle Belege und Zahlungen anlegen, ändern und löschen; Eigene Firma und Steuersätze ändern; die eigenen Stunden erfassen |
| paper-werk-projektleitung | Projektleitung | wie das Büro, dazu die Stunden aller sehen und für andere erfassen, Fremdangebote, Eingangsrechnungen, Kostensätze, Einkaufspreise und Aufschläge im Leistungskatalog |
| paper-werk-superuser | Verwaltung | Administrator, alle Rechte |
| Faktura Dienst | Automatisierung (n8n) | Belege, Kunden und Projekte lesen, den Archivvermerk setzen; kein Zugang zur Oberfläche |
| Belegübernahme | Automatisierung | Eingangsrechnungen aus dem Archiv anlegen, Fremdangebote einlesen |

Zu den Rechten der Büro-Gruppe gehören auch das Controlling und das
Wiederöffnen von Angebot und Aufträgen.

Die Namen der paper-werk-Gruppen sind zugleich die Namen der Rollen in
Microsoft Entra ID und der Gruppen in Paperless: Wer einer Person in Entra
die Rolle „paper-werk-buero“ gibt, findet sie in beiden Anwendungen in
dieser Gruppe wieder.

Die Maske einer Gruppe zeigt ihren Namen und zwei Listen: verfügbare und
gewählte Rechte. Ändern Sie die Rechte der mitgelieferten Gruppen nicht
von Hand: Ein Update setzt sie auf den mitgelieferten Stand zurück. Soll
eine Gruppe anders zugeschnitten sein, sprechen Sie mit dem Betreuer
Ihrer Installation.

## API-Schlüssel {#tokenproxy}

Über die Schnittstelle greifen andere Programme auf Paper-Werk zu, etwa
n8n, um Eingangsrechnungen aus dem Archiv zu übernehmen oder das XML einer
Rechnung an den Steuerberater zu schicken. Sie melden sich mit einem
API-Schlüssel an.

Jedes Konto hat höchstens einen Schlüssel. **Anlegen:** „+“, Benutzer
wählen, sichern; der Schlüssel entsteht beim Sichern und steht danach zum
Kopieren da. Der Schlüssel ist unbegrenzt gültig und darf, was sein Konto
darf. Löschen Sie ihn, wenn er nicht mehr gebraucht wird oder in falsche
Hände geraten sein könnte; danach legen Sie einen neuen an und tragen ihn
im anderen Programm ein.

Dienstzugänge für die Automatisierung richtet in der Regel der Betreuer
der Installation ein: als eigenes Konto ohne Passwort, ohne Zugang zur
Oberfläche und mit Rechten nur über die Gruppe „Faktura Dienst“.

**Grenzen:** Ein Konto darf in der Grundeinstellung 600 Anfragen je
Minute stellen. Darüber antwortet die Schnittstelle mit dem Fehler 429,
bis die Minute um ist. Nach zehn ungültigen Schlüsseln in einer Minute
sperrt sie die IP-Adresse des Absenders für eine Minute, auch für gültige
Schlüssel.

## Anmeldesperren {#accessattempt}

Nach fünf falschen Passwörtern für denselben Benutzernamen von derselben
IP-Adresse ist die Anmeldung für diesen Benutzernamen von dieser Adresse
aus 15 Minuten gesperrt, auch mit dem richtigen Passwort. Eine
erfolgreiche Anmeldung vor dem fünften Fehlversuch setzt den Zähler
zurück. Die Anmeldung mit Microsoft ist davon nicht betroffen.

**Die Liste** (Überschrift „Zugriffsversuche“) zeigt je Benutzername und
IP-Adresse den Zeitpunkt, den Browser und die Zahl der Fehlversuche.

**Sperre aufheben:** den Eintrag löschen. Die Person kann sich danach
sofort wieder anmelden. Ohne Eingriff endet die Sperre nach 15 Minuten.

## Ereignisse {#ereignisregel}

Eine Ereignisregel meldet Aktionen an Belegen an ein anderes Programm,
etwa an einen Workflow in n8n. Paper-Werk schickt dazu Typ, Nummer,
Betreff, Bruttobetrag, Kunde und Projekt des Belegs an die Ziel-URL der
Regel.

**Die Liste** zeigt Name, Aktiv, den Auslöser als Satz (etwa „Rechnung:
Festgeschrieben“) und die Ziel-URL.

**Die Maske:**

- **Name**: frei wählbar, erscheint in der Liste.
- **Aktiv**: Ohne den Haken meldet die Regel nichts.
- **Ereignis**: wovon die Regel ausgelöst wird, derzeit nur Belege.
- **Aktionen**: Angelegt, Geändert, Festgeschrieben, Versendet,
  Wiedereröffnet. Ohne Auswahl gilt die Regel für alle Aktionen.
- **Typen**: Angebot, Auftrag, Rechnung und die übrigen Belegarten. Ohne
  Auswahl gilt die Regel für alle Typen.
- **Ziel-URL**: die Adresse, an die gemeldet wird.
- **Token**: wird beim Anlegen erzeugt und mit jeder Meldung im Header
  `X-PaperWerk-Token` mitgeschickt. Das andere Programm prüft daran, dass
  die Meldung von Paper-Werk kommt.

**Test senden** in der Kopfleiste der Maske schickt eine Meldung mit
einem erfundenen Beleg (Nummer `TEST-0001`) an die Ziel-URL. Die Antwort
des Ziels erscheint als Meldung.

Paper-Werk meldet jede Aktion einmal und wiederholt nicht, wenn das Ziel
nicht antwortet.

Rechte an Ereignisregeln haben nur Administratoren. Eine Regel schickt
Belegdaten an eine beliebige Adresse, auch an Dienste, die von außen
nicht erreichbar sind; vergeben Sie die Rechte deshalb nicht an andere
Gruppen.

## Datenausgabe {#datenausgabe}

Gibt die Daten als ZIP-Datei aus, lesbar ohne Paper-Werk: die Tabellen als
CSV-Dateien für Excel, dazu alle Belege als PDF und XML. Die Seite steht nur
Administratoren offen, weil die Datei auch Einkaufspreise, Kostensätze und
Arbeitszeiten enthält.

- **Von, Bis:** Belege nach Belegdatum, Zahlungen, Stunden und
  Eingangsrechnungen nach ihrem Datum. Stammdaten sind immer vollständig.
  Ohne Zeitraum enthält die Datei alles, auch Entwürfe.
- **Bereiche:** Faktura mit Stammdaten, Erfassung mit Eingangsrechnungen,
  Zeiterfassung und die Zusätze Ihrer Installation.
- **Mit Dokumenten:** ohne Haken nur die Tabellen.

In der ZIP-Datei:

| Datei | Inhalt |
|---|---|
| belege.html | Verzeichnis der ausgegebenen Belege mit Suche und Links auf die PDFs; öffnet sich im Browser, wenn die ZIP-Datei entpackt ist |
| tabellen | je Tabelle eine CSV-Datei |
| spalten.csv | Bedeutung jeder Spalte |
| dokumente | PDF- und XML-Dateien |
| LIESMICH.txt | Umfang, Format und Auffälligkeiten, etwa eine fehlende Datei |
| pruefsummen.sha256 | Prüfsumme jeder Datei |

Dateien der Eingangsrechnungen liegen im Archiv und sind nicht enthalten.

Meldet die Seite „Zu groß für den Browser“, wählen Sie einen kürzeren
Zeitraum. Den ganzen Bestand gibt der Befehl `manage.py daten_ausgeben` auf
dem Server aus.

Jede Ausgabe steht mit Datum und Umfang unter „Verlauf“ am Benutzer. Eine
Datensicherung ersetzt sie nicht: Aus der Datei lässt sich Paper-Werk nicht
wiederherstellen.
