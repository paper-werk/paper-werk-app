# Ablagepfad in Nextcloud

Mit `ARCHIV_SYSTEM=nextcloud` legt Paper-Werk jedes archivierte PDF im Konto
`NEXTCLOUD_BENUTZER` unter einem Pfad ab, den eine Vorlage mit Platzhaltern
bestimmt. Beschrieben sind Vorlagen, Platzhalter, Regeln und typische
Ordnerstrukturen.

## Vorlage

`NEXTCLOUD_PFAD` enthält Ordner und Dateinamen ohne Endung, getrennt durch
`/`. Die letzte Ebene ist der Dateiname, `.pdf` wird angehängt. Vorgabe:

```bash
NEXTCLOUD_PFAD=Paper-Werk/{jahr}/{dokumenttyp}/{titel}
```

ergibt etwa `Paper-Werk/2026/Rechnung/Rechnung RE-2026-0074 - Muster GmbH.pdf`.

Der Pfad ist relativ zum Konto des Dienstbenutzers; ein führender `/` wird
ignoriert. Fehlende Ordner legt Paper-Werk an.

Je Dokumenttyp gilt eine eigene Vorlage, wenn sie gesetzt ist, sonst
`NEXTCLOUD_PFAD`:

| Variable | Dokumenttyp | Belegarten |
| --- | --- | --- |
| `NEXTCLOUD_PFAD_ANGEBOT` | Angebot | Angebot |
| `NEXTCLOUD_PFAD_AUFTRAGSBESTAETIGUNG` | Auftragsbestätigung | Auftrag |
| `NEXTCLOUD_PFAD_LIEFERSCHEIN` | Lieferschein | Lieferschein |
| `NEXTCLOUD_PFAD_REGIEBERICHT` | Regiebericht | Regiebericht |
| `NEXTCLOUD_PFAD_RECHNUNG` | Rechnung | Rechnung, Stornorechnung, Rechnungskorrektur, Mahnung |
| `NEXTCLOUD_PFAD_ARBEITSZEITNACHWEIS` | Arbeitszeitnachweis | Monatsliste der Arbeitszeit |

Stornorechnung, Rechnungskorrektur und Mahnung teilen die Vorlage der
Rechnung, weil sie denselben Dokumenttyp haben. Getrennt werden sie mit
`{belegart}`.

## Platzhalter

| Platzhalter | Inhalt | Beispiel | Ersatz, wenn leer |
| --- | --- | --- | --- |
| `{jahr}` | Jahr des Belegdatums | `2026` | `ohne Datum` |
| `{monat}` | Monat des Belegdatums, zweistellig | `03` | `ohne Datum` |
| `{datum}` | Belegdatum, ISO 8601 | `2026-03-17` | `ohne Datum` |
| `{dokumenttyp}` | Dokumenttyp (Tabelle oben) | `Rechnung` | `ohne Dokumenttyp` |
| `{belegart}` | Belegart | `Stornorechnung` | `ohne Belegart` |
| `{nummer}` | Belegnummer | `RE-2026-0074` | `ohne Nummer` |
| `{titel}` | Titel im Archiv | `Rechnung RE-2026-0074 - Muster GmbH` | `ohne Titel` |
| `{kunde}` | Name des Kunden | `Muster GmbH` | `ohne Kunde` |
| `{kundennummer}` | Kundennummer | `K-1004` | `ohne Kundennummer` |
| `{projektnummer}` | Projektnummer | `2026-031` | `ohne Projektnummer` |
| `{projekt}` | Bezeichnung des Projekts | `Turnhalle` | `ohne Projekt` |
| `{person}` | Name der Person | `Hans Halle` | `ohne Person` |
| `{personalnummer}` | Personalnummer | `14` | `ohne Personalnummer` |

Gefüllt sind je Dokumenttyp:

- Belege: alle außer `{person}` und `{personalnummer}`. `{kunde}` und
  `{kundennummer}` stammen vom Kunden des Belegs, sonst vom Kunden des
  Projekts; ohne beide (Anschrift von Hand) sind sie leer. `{projektnummer}`
  und `{projekt}` sind nur bei Belegen mit Projekt gefüllt.
- Arbeitszeitnachweis: `{jahr}`, `{monat}`, `{datum}`, `{dokumenttyp}`,
  `{titel}`, `{person}`, `{personalnummer}`. Das Datum ist der letzte Tag
  des Monats, damit eine Dezemberliste im alten Jahr liegt.

## Regeln

- Leerer Wert: Der Platzhalter erhält den festen Ersatz aus der Tabelle.
  Eine Ebene entfällt nie, damit sich jeder Pfad allein aus der Vorlage
  ablesen lässt. `Projekte/{projektnummer} {projekt}/{nummer}` ergibt für
  einen Beleg ohne Projekt `Projekte/ohne Projektnummer ohne
  Projekt/RE-2026-0074.pdf`.
- Unzulässige Zeichen: `\ / : * ? " < > |` und Steuerzeichen werden in Werten
  und Ebenen durch `_` ersetzt, weil Nextcloud oder die Sync-Clients unter
  Windows sie nicht annehmen. Ein `/` im Kundennamen erzeugt also keinen
  Unterordner. Mehrfache Leerzeichen werden zu einem, Leerzeichen und Punkte
  am Rand entfallen, jede Ebene ist höchstens 180 Zeichen lang. Bleibt von
  einem Wert nichts übrig, gilt er als leer.
- Gleichnamige Dateien: Liegt unter dem Namen schon eine Datei mit gleichem
  Inhalt, übernimmt Paper-Werk deren Datei-ID (wiederholter Upload). Bei
  anderem Inhalt erhält die neue Datei den Zusatz ` (2)`, ` (3)` usw., bis
  ` (50)`. Danach scheitert die Ablage. Eine Vorlage, deren Dateiname nur aus
  `{kunde}` besteht, stößt deshalb bald an diese Grenze; `{nummer}` oder
  `{titel}` gehören in den Dateinamen.
- Format: Platzhalter stehen ohne Formatangabe, `{datum:%Y}` ist ungültig.
  Geschweifte Klammern als Text werden verdoppelt: `{{` und `}}`.
- Prüfung: `manage.py check` meldet eine ungültige Vorlage als
  `paperwerk.E001`, wenn Nextcloud das Archiv ist. Ungültig sind unbekannte
  Platzhalter, Formatangaben, unvollständige Klammern, leere Ebenen (`//` oder
  `/` am Ende) und ein Dateiname ohne Platzhalter. Beim Ablegen führt dieselbe
  Vorlage zu einem Fehler, und das PDF bleibt unarchiviert, bis
  `belege_archivieren` oder `arbeitszeit_archivieren` nach der Korrektur
  laufen.
- Änderung der Vorlage: Sie gilt für Dokumente, die danach abgelegt werden.
  Abgelegte Dateien bleiben, wo sie sind; ihre `archiv_id` ist die Datei-ID
  in Nextcloud und bleibt auch beim Verschieben von Hand gültig.

## Beispiele

Nach Jahr und Belegart:

```bash
NEXTCLOUD_PFAD=Paper-Werk/{jahr}/{belegart}/{nummer} {kunde}
```

Buchhaltung getrennt von Vertrieb, Arbeitszeit in der Personalakte:

```bash
NEXTCLOUD_PFAD=Vertrieb/{jahr}/{dokumenttyp}/{titel}
NEXTCLOUD_PFAD_RECHNUNG=Buchhaltung/Ausgangsrechnungen/{jahr}/{monat}/{nummer} {kunde}
NEXTCLOUD_PFAD_ARBEITSZEITNACHWEIS=Personal/{personalnummer} {person}/Arbeitszeit/{jahr}-{monat}
```

Im Projektordner:

```bash
NEXTCLOUD_PFAD=Projekte/{projektnummer} {projekt}/{dokumenttyp}/{titel}
```

## Vorhandene Ordner

Paper-Werk legt in einen bestehenden Ordner ab, wenn die Vorlage dessen Namen
zeichengenau erzeugt, sonst entsteht ein zweiter Ordner daneben. Heißt der
Projektordner `Projekte/2026-031 Turnhalle`, passt
`Projekte/{projektnummer} {projekt}` nur, wenn Projektnummer und Bezeichnung
in Paper-Werk genau so lauten. Ordnernamen werden nicht gesucht oder
abgeglichen.

## Freigabe

Paper-Werk schreibt in das Konto des Dienstbenutzers. Damit Mitarbeitende die
Dateien sehen, gibt der Dienstbenutzer die oberste Ebene der Vorlage frei
(Freigabe an Gruppe oder Personen), oder die oberste Ebene ist ein
Team-Ordner (App „Team folders“, früher „Group folders“), auf den der
Dienstbenutzer Schreibrecht hat. Ein Team-Ordner erscheint im Konto des
Dienstbenutzers unter seinem Namen, die Vorlage beginnt dann mit diesem
Namen.

## Verworfene Alternativen

- Leere Ebene entfällt: Der Pfad wäre nicht mehr allein aus der Vorlage
  ablesbar, und Dokumente desselben Typs lägen in unterschiedlicher Tiefe.
- Bedingungen und Filter in der Vorlage (Jinja wie bei Paperless-ngx): Sie
  decken Sonderfälle einzelner Betriebe ab und gehören in eine Anpassung je
  Installation, nicht in den Kern.
- Formatangaben (`{datum:%d.%m.%Y}`): `{jahr}`, `{monat}` und `{datum}`
  decken die Ordnung nach Zeit ab; weitere Formate vergrößern die Fläche, die
  geprüft und dokumentiert werden muss.
- Verschieben abgelegter Dateien nach einer Änderung der Vorlage: Benutzer
  verschieben und benennen Dateien in Nextcloud selbst um; ein Abgleich
  würde ihre Ordnung überschreiben.

## Implementierung

`faktura/archiv/nextcloud.py`: `ERSATZ` (Platzhalter und Ersatz),
`vorlage_fuer`, `werte`, `pfad`, `vorlage_pruefen` und die Systemprüfung
`vorlagen_pruefen`, registriert in `faktura/apps.py`. Die Werte kommen aus
`Metadaten` (`faktura/archiv/gemeinsam.py`), gefüllt von
`faktura.archiv.metadaten_fuer` und `arbeitszeit.archiv.metadaten_fuer`.
Einstellungen in `paperwerk/settings/base.py`. Tests in
`faktura/tests/test_archiv_nextcloud.py`, Klasse `TestPfadvorlage`.
