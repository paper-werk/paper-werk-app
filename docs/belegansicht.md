# Belegansicht

Gestaltung der Belegmaske im Admin für alle Belegarten (Angebot, Auftrag,
Lieferschein, Regiebericht, Rechnung, Stornorechnung, Rechnungskorrektur, Mahnung) und die
zugehörigen Regeln im PDF. Änderungen am Layout bitte vorher in einem Issue
abstimmen; die unter [Tests](#tests) genannten Browsertests messen die hier
beschriebenen Eigenschaften.

## Gestaltungsprinzip

Die Aufteilung der Maske folgt dem Aufbau des erzeugten PDFs: links die
Positionsnummer in eigener Spalte, daneben die Bezeichnung, darunter
linksbündig der Langtext, Beträge rechts. Gegliedert wird über Abstände und
Ausrichtung, um mit wenigen Farben auszukommen.

## Tabellen mit Eingabefeldern

Gilt für alle `TabularInline` der Anwendung und der Zusatz-Apps, also für
Belegpositionen ebenso wie für Anschriften, Ansprechpartner oder die
Zuordnung einer Zahlung.

- Felder gespeicherter Zeilen haben weder Rahmen noch Schatten noch
  Hintergrund. Der Rahmen erscheint bei `:hover`, beim Bearbeiten Unfolds
  Fokusring. Neue Zeilen und Felder mit Validierungsfehler behalten den
  Rahmen, damit leere Felder als solche erkennbar sind.
- Text im Feld, Readonly-Wert und Spaltenkopf stehen auf einer Kante. Dazu
  ragt das Feld links und rechts um seinen Innenabstand (4 px) aus der Zelle.
- Alle Felder einer Zeile sind 32 px hoch, auch Select2. Mehrzeilige Felder
  wachsen mit dem Inhalt (`field-sizing: content`). Zeilen trennt nur die
  Linie der Tabelle.
- Platzhalter gespeicherter Zeilen sind gedämpft, bis die Zeile `:hover` oder
  den Fokus hat. Ohne Rahmen wären sie sonst mit Werten zu verwechseln.
- Hervorgehoben wird nur die Zeile, in der ein Feld den Fokus hat
  (`:focus-within`): leichte Hintergrundfarbe in der Primärfarbe und ein
  schmaler Balken am linken Rand.
- Das Löschsymbol ist grau und wird bei `:hover` rot.
- Beim Entfernen einer ungesicherten Zeile behalten die folgenden ihre
  Eingaben.

Felder außerhalb von Tabellen, etwa im Belegkopf, haben immer einen Rahmen.

Die Fremdleistungen einer Eingangsrechnung stehen zweizeilig wie die Positionen:
oben Bezeichnung, „Weiterberechenbar“ und Abrechnungsstand, darunter Projekt,
Auftragsposition und Einkauf. Als eine Zeile wäre die Tabelle 1.600 px breit, und
die Bezeichnung bliebe auf 130 px abgeschnitten.

## Positionen

- Die Positionsnummer steht halbfett in einer eigenen Spalte. Sie ist ein
  Textfeld, damit Ordnungszahlen aus Leistungsverzeichnissen wie
  `01.01.0010` möglich sind. Sortiert wird nach einem Schlüssel mit
  aufgefüllten Ziffernfolgen (`9` vor `10`), weitergezählt in der letzten
  Stufe (auf `01.01.0010` folgt `01.01.0020`), siehe
  `faktura/positionsnummer.py`. Spaltenbreite in der Maske 6,5 rem.
- Unter der Nummer haben Katalogsuche und Langtext eine eigene leere Zelle
  (CSS-Klasse `pw-rueckgrat`). Ihr Inhalt beginnt dadurch in Bearbeitungs-
  und Leseansicht exakt unter der Bezeichnung.
- Suche, Bezeichnung, Langtext, Trennlinie und nächste Position haben
  denselben vertikalen Abstand (`--pw-abstand`, 4 px). Zwischen zwei
  Positionen liegt genau eine helle Linie. Eine Position ohne Langtext ist
  dadurch 77 px hoch.
- Die Katalogsuche erscheint nur über neuen Zeilen, auch beim Lieferschein.
  Sie endet an der Kante der Bezeichnung.
  Um eine gespeicherte Position zu ersetzen, wird sie gelöscht und neu
  gewählt. Ein Treffer hat zwei Zeilen: Nummer und Bezeichnung, darunter klein
  Lieferant, Artikelnummer, Einheit und Preis, am Lieferschein ohne Preis.
  Eigene Leistungen stehen vor den Artikeln der Lieferanten.
- Der Fremdschlüssel (Angebot, Auftrag) füllt die Spalten Preis und USt.
- Positionen mit Artikel zeigen unter dem Langtext klein und grau Lieferant,
  Artikelnummer und den heutigen Stand im Katalog, in Bearbeitungs- und
  Leseansicht. Die Zeile ist nicht editierbar und fehlt im PDF. Ohne Artikel
  entfällt sie.
- Der Langtext hat keine Beschriftung, einen Platzhalter und wächst mit dem
  Inhalt (`field-sizing: content`). Daneben „Leistung von“ und „Leistung
  bis“, Beschriftung links vom Feld. In der Leseansicht werden leerer
  Langtext und leere Datumsfelder ausgeblendet.
- Spaltenköpfe: „Pos.“, „Bezeichnung“, „Menge“, „Einheit“, „Preis (Netto)“,
  „USt.“, „Betrag“, darunter klein die BT-Nummer der EN 16931,
  Pflichtsternchen direkt hinter der Beschriftung. Pos. und Bezeichnung
  linksbündig, alle übrigen Spalten rechtsbündig mit Ziffern fester Breite
  (`font-variant-numeric: tabular-nums`), der Betrag halbfett.
- Zahlen erscheinen im Format des PDFs: Menge im Eingabefeld ohne
  überflüssige Nachkommanullen (`6`, `1.5`), in der Leseansicht `40`,
  `1.450,00`, `19 %`. Menge und Preis haben keine Spin-Buttons.
- Zeilenarten: Ein Titel steht fett über die ganze Breite, nach seiner
  letzten Unterposition folgt „Summe Titel 01 …“ fett mit Linie darüber. Ein
  Text steht ohne Nummer über die ganze Breite. Ein Zuschlag hat keine
  Menge, Einheit und Einzelpreis; darunter steht klein der Rechenweg („3 %
  auf 9.500,00“). Zeilenart, Prozentsatz und Bezugsbereich („auf“) stehen in
  der zweiten Zeile der Position, die beiden letzten nur beim Zuschlag
  (`zeilenart.js`).
- Leistungen in Angebot und Auftrag haben in der zweiten Zeile den Link zur
  Kalkulation. Er nennt den kalkulierten Preis, eine Abweichung vom Preis der
  Position und eine abweichende kalkulierte Menge. Er bricht im Rest der
  Zeile um und vergrößert die Position nicht. Ohne Leserecht an
  `Positionskalkulation` entfällt er.
- Eine Position hat keine eigene Titelzeile. Leere Zusatzzeilen: eine, wenn
  der Beleg bereits Positionen hat, sonst drei.
- Bei 1366 und 1280 px Breite passt die Tabelle ohne horizontales Scrollen,
  auch beim Auftrag mit der zusätzlichen Spalte „Abgerechnet“.

## Kalkulation

Eigene Seite je Position (`PositionskalkulationAdmin`), erreichbar über den
Link an der Position.

- Kopf: Position, kalkulierte Menge, ein Zuschlag je Abschnitt, bei leerer
  Kalkulation die Auswahl der Vorlage. Die Kopfleiste nennt den Beleg.
- Je Abschnitt (Material, Löhne, Fremdleistung) eine Tabelle nach den Regeln
  unter [Tabellen mit Eingabefeldern](#tabellen-mit-eingabefeldern). Spalten:
  Bezeichnung, Menge, Einheit, Bezug, Verschnitt, Preis, Zuschlag, Betrag.
  Menge, Einheit und Bezug stehen nebeneinander, damit sie sich als
  „0,1125 m² je Stk“ lesen.
- Menge und Preis zeigen das Ergebnis eines Rechenansatzes, bei Fokus den
  Ansatz selbst. Felder mit Ansatz sind gepunktet unterstrichen. Enter
  rechnet und setzt den Fokus in das nächste Feld.
- Summen je Abschnitt, Einheitspreis, Gesamtpreis und Abweichung stehen in der
  fixierten Leiste neben „Sichern“, damit sie bei langen Kalkulationen
  sichtbar bleiben.
- Beträge rechnet der Server mit denselben Formularen und Regeln wie beim
  Sichern. Schlägt die Anfrage fehl, sind sie ausgegraut.
  Unvollständige Zeilen zählen nicht zur Summe; die Leiste nennt ihre Zahl.

## Belegkopf

- Zusammengehörige Felder stehen paarweise in einer Zeile: Projekt und
  Kunde, Betreff und „Bestellnr. des Kunden“, Empfänger und E-Mail,
  Belegdatum und Leistungsdatum (BT-72). Das gilt auch beim Anlegen, beim
  Lieferschein und bei der Mahnung. Die Felder einer Zeile sind oben
  ausgerichtet.
- Alle Datumsfelder haben dieselbe Breite. Zwei Datumsfelder in einer Zeile
  teilen sich den Platz ohne Überlappung.
- Der Reiter „E-Rechnung“ ist zweispaltig. Ein einzelnes Feld in einer Zeile
  belegt die linke Hälfte; alle Felder enden an derselben Kante.

## Versand

Versendet wird genau eine Datei je Beleg, ohne Auswahl von Anhängen. Die
Versandmaske nennt die Datei und den Zustellweg des Kunden. Begründung in
[e-rechnung.md](e-rechnung.md).

## PDF

Der Langtext steht in einer eigenen Zeile, die von der Bezeichnung bis zum
Gesamtpreis reicht, ohne Trennlinie zur Position. Die Spalte „Pos.“ ist bei
bis zu vier Zeichen 8 mm breit und wächst mit längeren Nummern. Zeilenarten
wie in der Maske; die Schlussrechnung zeigt je Abschlag eine Zeile.

## Verworfene Alternativen

- **Tausendertrennzeichen im Preisfeld.** Ein `<input type="number">`
  unterstützt keine, und ein Punkt als Trennzeichen macht `1.500`
  mehrdeutig (1,5 oder 1500). `USE_THOUSAND_SEPARATOR` bleibt `False`;
  formatiert wird nur die Anzeige.
- **Katalogsuche abhängig vom Inhalt der Zeile.** Sie würde beim ersten
  eingegebenen Zeichen verschwinden und das aktive Eingabefeld nach oben
  verschieben. Maßgeblich ist deshalb, ob die Zeile gespeichert ist.
- **Schaltfläche „Aus dem Katalog ersetzen“** an gespeicherten Positionen.
  Wurde gebaut und nach dem Ausprobieren am selben Tag wieder entfernt.
- **Innenabstand statt eigener Zelle unter der Nummer.** In der Leseansicht
  ist die Nummernspalte ohne Eingabefelder schmaler, der Langtext stand
  dann 18 px versetzt zur Bezeichnung. Nur eine eigene Zelle hält beide
  Ansichten bündig.
- **Rahmen um jedes Feld** (Standard von Unfold). Bei zehn Positionen stehen
  rund 80 Kästen auf der Seite, und jede Position braucht 115 px Höhe.
- **Raster wie in einer Tabellenkalkulation** und **Unterstrich je Feld.**
  Beide ziehen Linien, die für das Lesen gespeicherter Werte keine Bedeutung
  haben.
- **Karten, Schatten, Zebrastreifen, Farbe je Steuersatz.** Bei 20
  Positionen entstehen 20 Kästen; Zebrastreifen flackern bei Langtexten
  unterschiedlicher Länge.
- **Fixierter Spaltenkopf.** Der Container von Unfold hat
  `overflow-x: auto`, darin greift `position: sticky` nicht. Wieder prüfen,
  wenn Leistungsverzeichnisse mit 50 und mehr Positionen üblich werden.
- **Layout unter 1024 px.** Unfold blendet dort den Tabellenkopf aus; die
  Zelle unter der Nummer ist unterhalb des Breakpoints `lg` ausgeblendet.
- **Polyfill für `field-sizing: content`.** Browser ohne Unterstützung
  zeigen den Langtext mit der Mindesthöhe von 2 rem.
- **Schaltfläche zum Einblenden des Leistungszeitraums.** Die Datumsfelder
  sind immer sichtbar.
- **Kalkulation als Dialog über dem Beleg.** Drei Tabellen mit acht Spalten
  brauchen die volle Breite, und der Beleg dahinter kann ungesicherte
  Änderungen haben. Der Link sichert ihn deshalb zuerst.
- **Rechnen im Browser.** Parser, Rundung und Reihenfolge der Zuschläge lägen
  doppelt vor und könnten vom gespeicherten Ergebnis abweichen.

## Implementierung

| Bereich | Datei |
| --- | --- |
| Tabellen mit Eingabefeldern, Fokuszeile, Select2 in Tabellen | `core/static/core/css/unfold-overrides.css` |
| Entfernen ungesicherter Zeilen | `core/static/core/js/zeile_entfernen.js` |
| Fremdleistungen der Eingangsrechnung | `erfassung/admin/fremdleistung.py`, `erfassung/static/erfassung/css/fremdleistungen.css` |
| Positionen: Layout, Abstände, Breiten | `faktura/static/faktura/css/faktura_admin.css` |
| Zusatzzeilen mit Zelle unter der Nummer | `templates/unfold/helpers/edit_inline/paperwerk_zusatzzeile.html` |
| Spaltenköpfe mit BT-Nummer | `templates/unfold/helpers/edit_inline/tabular_heading.html` |
| Leseansicht (Filter `lesewert`, `hat_lesewert`) | `templates/unfold/helpers/edit_inline/tabular_group.html` |
| Inline: `show_title`, `SPALTENKOEPFE`, `get_extra` | `faktura/admin/gemeinsam.py` |
| Mengenfeld (`MengeWidget`), Langtextfeld | `faktura/forms.py` |
| Artikelzeile (`artikel`) | `faktura/admin/gemeinsam.py` |
| Treffer der Katalogsuche | `faktura/static/faktura/js/katalog_suche.js` |
| Feldpaare im Belegkopf | `faktura/admin/belegarten.py`, `faktura/admin/formular.py` |
| Zeilenarten in der Maske | `faktura/static/faktura/js/zeilenart.js` |
| Kalkulation: Seite, Rechen-Endpunkt, Link an der Position | `faktura/admin/kalkulation.py`, `faktura/kalkulationsformulare.py` |
| Kalkulation: Rechenansatz im Feld, laufende Beträge | `faktura/static/faktura/js/kalkulation.js` |
| Positionsnummern | `faktura/positionsnummer.py`, `faktura/static/faktura/js/positionsnummer.js` |

## Tests

Die Browsertests (Playwright) messen Positionen und Abstände im
gerenderten DOM:

- `tests/test_browser_positionen.py`
  - `TestPositionenDarstellung`: Langtext unter der Bezeichnung (±1 px),
    gleiche Abstände, Platz der Datumsfelder, E-Rechnung zweispaltig,
    Leseansicht, 1280 px, Zahl der leeren Zeilen, Hervorhebung,
    Spaltenköpfe, Pflichtsternchen, keine Spin-Buttons.
  - `TestTabellenoptik`: Rahmen nur bei `:hover`, an neuen Zeilen und bei
    Fehlern, Feldhöhe mit Select2.
  - `TestBelegkopfUndMenue`: langer Projektname im Belegkopf, Breite des
    Menüs „Weitere …“.
  - `TestKatalogsucheNurAnNeuenZeilen`, auch beim Lieferschein.
  - `TestWerteInDerMaske`: Menge, Preis, Steuersatz und Summe ändern sich
    beim Speichern ohne Eingabe nicht.
- `tests/test_browser_kalkulation.py`: Rechenansatz im Feld, Fehler während der
  Eingabe, Verschieben, Katalogübernahme, Weg vom Beleg und zurück.
- `faktura/tests/admin/test_kalkulation.py`: Seite, Rechen-Endpunkt, Link,
  Rechte, Sperre am festgeschriebenen Beleg, Vorlagen.
- `tests/test_stilklassen.py`: Jede `pw-`-Klasse ist im eigenen CSS
  definiert.
- `faktura/tests/admin/test_artikel_im_beleg.py`: Artikelzeile je Belegart,
  nicht in PDF und E-Rechnung, Inhalt der Treffer.
- `faktura/tests/test_lokalisierung.py`: Eingabe `1.500`.
- `faktura/tests/test_langtext.py`, `TestDerLangtextUeberDieGanzeBreite`: Langtext
  im PDF.
- `faktura/tests/test_zeilenarten.py`, `faktura/tests/test_schluss_leistung.py`:
  Zeilenarten und Schlussrechnung.
