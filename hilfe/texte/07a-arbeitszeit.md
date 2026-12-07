# Arbeitszeit

Unter „Zeiterfassung“ steht, wann jede Person gearbeitet hat: Beginn, Ende
und Pause je Tag. Die Arbeitszeit ist Grundlage für den Lohn. Sie ist
getrennt von der Projektzeit in der [Erfassung](#erfassungszeile), die
Stunden einem Projekt und einer Auftragsposition zuordnet und Grundlage für
Kalkulation und Rechnung ist.

Paper-Werk rechnet keinen Lohn ab und berechnet keine Zuschläge. Die
Stunden gehen an das Lohnprogramm, meist beim Steuerberater.

## Arbeitstage {#arbeitstag}

Je Person und Tag gibt es einen Eintrag.

### Was Sie sehen

Ohne besonderes Recht sehen Sie nur Ihre eigenen Tage. Wer die Arbeitszeit
aller verwalten darf, sieht alle, hat zusätzlich die Spalte und das Feld
**Person**, den Filter nach Person und die Suche nach Name oder
Personalnummer.

Über der Liste steht die **Arbeitszeit im angezeigten Zeitraum**, etwa für
„Dieser Monat“. Tage ohne Ende zählen mit 0.

| Spalte | Inhalt |
|---|---|
| Datum | mit Wochentag |
| Person | nur mit dem Recht für alle |
| Beginn, Ende | Uhrzeiten des Tages |
| Pause | Summe aller Pausen als Stunden und Minuten |
| Dauer | Ende minus Beginn minus Pause; leer, solange kein Ende eingetragen ist |

### Einen Tag erfassen

**Datum** ist mit heute vorbelegt, **Pause** mit der üblichen Pause aus
„Stammdaten › Firma“ (Abschnitt Arbeitszeit, Vorgabe 30 Minuten).

Das **Ende** darf leer bleiben, solange Sie noch da sind; tragen Sie es
beim Gehen nach. Das Ende liegt am selben Tag nach dem Beginn. Arbeit über
Mitternacht lässt sich nicht erfassen. Einen geteilten Tag (Vormittag,
Pause, Abend) tragen Sie mit Beginn am Morgen, Ende am Abend und der
Unterbrechung als Pause ein.

Gibt es für den Tag schon einen Eintrag, öffnen Sie ihn in der Liste und
ändern ihn dort.

Mit dem Recht für alle steht **Person** als erstes Feld. „Sichern und neu
hinzufügen“ belegt die nächste Maske mit derselben Person und dem
folgenden Tag vor.

### Änderungen

Jede Änderung wird festgehalten: „Weitere … › Verlauf“ zeigt, wer wann
welchen Wert geändert hat. Löschen darf nur, wer die Arbeitszeit aller
verwaltet.

## Monatsliste {#monatsliste}

„Zeiterfassung › Monatsliste“ zeigt die Arbeitszeit eines Monats. Mit ‹ und ›
blättern Sie zwischen den Monaten.

Ohne besonderes Recht sehen Sie Ihre eigene Liste. Wer die Arbeitszeit
aller verwaltet, sieht zuerst die Übersicht aller Personen mit Tagen,
Arbeitszeit, Stunden als Dezimalzahl und Zahl der Befunde; ein Klick auf
den Namen oder die Auswahl oben öffnet die Liste einer Person.

Die Liste einer Person enthält jeden Kalendertag des Monats mit Beginn,
Ende, Pause und Dauer, Wochenenden grau, darunter die Monatssumme. Ein Klick
auf das Datum öffnet den Arbeitstag.

### PDF {#monatsliste-pdf}

**PDF** über der Liste einer Person lädt die Monatsliste als PDF herunter,
in der Übersicht das Symbol am Ende jeder Zeile. Das PDF enthält Firma,
Person, Personalnummer und Monat, jeden Kalendertag mit Beginn, Ende, Pause,
Dauer und Befund und die Monatssumme in Stunden und Minuten und als
Dezimalzahl. Es zeigt den Stand beim Herunterladen; in der Fußzeile steht,
ob und wann der Monat abgeschlossen wurde.

Beim Abschließen eines Monats entsteht für jede Person mit Arbeitstagen im
Monat ein PDF, das im Archiv als „Arbeitszeitnachweis“ abgelegt wird.
Neben dem Knopf **PDF** steht dann „Beim Abschluss abgelegt“ mit Datum und
Uhrzeit; ein Klick öffnet das abgelegte PDF und, sobald es im Archiv
verzeichnet ist, das Dokument im Archiv. Wird der Monat geöffnet
und erneut abgeschlossen, kommt ein weiteres PDF hinzu; das frühere bleibt.

### Befunde

| Befund | Bedeutung |
|---|---|
| nach Frist erfasst | Der Tag wurde später als sieben Kalendertage nach dem Arbeitstag angelegt. Im Baugewerbe und für Minijobs ist die Arbeitszeit spätestens am siebten Kalendertag aufzuzeichnen (§ 17 MiLoG). |
| ohne Ende | Ein vergangener Tag hat kein Ende. Er zählt mit 0 Stunden. |

Befunde verhindern keine Eingabe, keinen Abschluss und keine Übergabe.

### Monat abschließen {#monatsabschluss}

Wer die Arbeitszeit aller verwaltet, schließt in der Übersicht unter
„Monatsabschluss“ einen Monat für den ganzen Betrieb ab. Das geht ab dem
Ersten des Folgemonats. Vor dem Abschluss nennt die Rückfrage die Zahl der
Tage mit Befund.

Beim Abschluss wird je Person die Monatsliste als PDF abgelegt (siehe
[PDF](#monatsliste-pdf)).

In einem abgeschlossenen Monat lassen sich keine Arbeitstage anlegen,
ändern oder löschen, weder unter „Arbeitstage“ noch am Terminal. Ein Tag
öffnet nur zum Lesen. Der Kopf der Monatsliste zeigt „Abgeschlossen.“, die
Karte „Monatsabschluss“ zeigt, wann und von wem.

**Offen** hebt den Abschluss wieder auf, mit demselben Recht. Danach sind
Änderungen wieder möglich; die Karte zeigt, wann und von wem der Monat
geöffnet wurde. Jeder Abschluss und jedes Öffnen bleibt in der
Änderungsgeschichte erhalten.

### Übergabe an DATEV LODAS {#lodas}

In der Übersicht steht unter „Übergabe an DATEV LODAS“ der Download der
Importdatei für den angezeigten Monat, sobald er abgeschlossen ist. Die Datei enthält je Person die
Stunden des Monats als Dezimalzahl unter der Lohnart für Arbeitsstunden.
Die Kanzlei liest sie in LODAS ein.

Voraussetzungen unter „Stammdaten › Firma“, Abschnitt „Übergabe an DATEV
LODAS“: Beraternummer, Mandantennummer und Lohnart, alle von der Kanzlei.
Fehlt eine Angabe, steht statt des Downloads ein Verweis dorthin.

In der Datei fehlen Personen ohne Personalnummer und Personen, deren
Personalnummer mehr als fünf Ziffern hat; die Seite nennt sie unter „Nicht
in der Datei“.

LODAS fügt die Stunden zu den vorhandenen Buchungen des Monats hinzu. Wird
derselbe Monat zweimal übergeben, stehen die Stunden doppelt in der
Abrechnung. Übergeben Sie jeden Monat einmal, nach dem Abschluss. Vor der ersten Übergabe mit der Kanzlei einen Testimport
vereinbaren.

## Terminal {#terminal}

Das Terminal ist ein Tablet oder PC in Halle oder Werkstatt, an dem jede
Person Kommen und Gehen in wenigen Sekunden erfasst. Es öffnet sich unter
„Zeiterfassung › Terminal“ oder direkt unter `/zeiterfassung/terminal/`.

### Einrichten

1. Unter „Verwaltung › Benutzer“ ein Konto für das Gerät anlegen, mit
   Mitarbeiter-Status und der Gruppe „paper-werk-terminal“. Das Konto sieht
   nur das Terminal.
2. Bei jeder Person, die am Terminal erscheinen soll, im Abschnitt
   Zeiterfassung die **Personalnummer** eintragen. Am Terminal stehen alle
   aktiven Benutzer mit Personalnummer.
3. Am Gerät mit dem Konto anmelden und die Seite als Lesezeichen auf den
   Startbildschirm legen. Die Anmeldung bleibt bestehen, solange das Gerät
   das Terminal mindestens alle 180 Tage öffnet.

### Kommen und Gehen

Auf der Startseite steht für jede Person eine Kachel mit dem Stand von
heute: „abwesend“, „anwesend seit 6:58“ (blau hinterlegt) oder, nach dem
Gehen, die Uhrzeiten des Tages mit einem Haken am Namenskreis. Ein
Tipp auf den Namen öffnet die Seite der Person mit **Kommen** oder
**Gehen**. Beim Gehen ist die übliche Pause vorbelegt und lässt sich in
Viertelstunden ändern; ist die Person nicht länger als die übliche Pause
anwesend, steht sie auf 0.

Erfasst wird die Uhrzeit des Servers auf die Minute, nicht die des Geräts.
Nach dem Buchen erscheint die Bestätigung über den Kacheln. Ohne Eingabe
kehrt die Seite einer Person nach 30 Sekunden zu den Kacheln zurück.

Am Terminal wird nur der heutige Tag erfasst. Frühere Tage ändert die
Person selbst unter „Arbeitstage“ oder das Büro. In der Änderungsgeschichte
steht bei Buchungen vom Terminal das Konto des Geräts.

### Korrektur

Hat jemand versehentlich für eine andere Person gebucht, nimmt diese Person
den letzten Schritt des Tages selbst zurück: Name antippen, **Korrektur**,
PIN eingeben, dann „Gehen 16:00 entfernen“ oder „Kommen 7:00 entfernen“.
Nach dem Entfernen des Gehens ist die Person wieder anwesend, nach dem
Entfernen des Kommens abwesend. Jeder Tipp nimmt nur einen Schritt zurück.

Die Korrektur verlangt immer die PIN der Person, auch wenn die PIN beim
Buchen nicht abgefragt wird. Ohne hinterlegte PIN korrigiert das Büro.

### PIN

Mit „PIN am Terminal abfragen“ unter „Stammdaten › Firma“ (Abschnitt
Arbeitszeit) gibt jede Person nach dem Namen ihre PIN ein. Die PIN (4 bis 6
Ziffern) legt das Büro beim Benutzer im Abschnitt Zeiterfassung fest;
gespeichert wird sie wie ein Passwort und ist danach nicht mehr lesbar. Wer
keine PIN hat, kann am Terminal nicht buchen. Nach fünf falschen Eingaben
ist die Person 15 Minuten gesperrt.

Ohne PIN-Abfrage kann jede Person am Terminal für jede andere buchen;
zurücknehmen kann eine Buchung nur die Person selbst mit ihrer PIN.

### Personalnummer

Die Personalnummer steht am Benutzer unter „Verwaltung › Benutzer“ im
Abschnitt Zeiterfassung. Tragen Sie sie so ein wie im Lohnprogramm. Jede
Nummer kommt nur einmal vor.
