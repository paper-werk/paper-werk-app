# Stammdaten

Stammdaten sind die Angaben, aus denen Belege vorbelegt werden: Kunden und
Lieferanten, der Leistungskatalog, Textbausteine, Steuersätze und die
eigene Firma, dazu die Kostensätze für die Nachkalkulation. Was ein Beleg
daraus übernimmt, gehört danach dem Beleg: Eine spätere Änderung der
Stammdaten ändert keinen bestehenden Beleg.

## Kontakte {#kontakt}

Ein Kontakt ist ein Betrieb oder eine Person außerhalb der eigenen Firma:
Kunde, Lieferant, Partner oder Interessent.

**Die Liste** zeigt Kundennummer, Name, Rolle, Ort, Zahlungsziel, die Zahl
der Belege und ob der Kontakt aktiv ist. Ein Klick auf Nummer oder Name
öffnet die **Kundenakte**, nicht die Maske; dort führt „Stammdaten
bearbeiten“ weiter. Die Filter: **Rolle** und **Sichtbarkeit** (nur aktive
oder nur inaktive). Die Suche findet Nummer, Name, Ort, PLZ, Telefon und
E-Mail sowie Namen von Ansprechpartnern. Über die Knöpfe oben lassen sich
Kontakte aus einer Tabelle importieren und exportieren.

**Die Maske:**

- **Nummer**: vorgeschlagen ist die nächste freie (K-1000 aufwärts).
- **Name** und **Aktiv**: Inaktive Kontakte stehen in den Auswahllisten
  nicht mehr zur Wahl; ihre Belege und Projekte bleiben unberührt.
- **Rollen**: Kunde, Lieferant, Partner, Interessent, auch mehrere
  zugleich. Belege und Projekte bieten nur Kunden an, Eingangsrechnungen
  nur Lieferanten.
- **Kaufmännisch**: **USt-IdNr.**, **Eigene Kundennummer** (unter der uns
  der Kontakt führt, für Bestellungen), **Zahlungsziel (Tage)**,
  **Skonto** in Prozent und Tagen, **Steuerfall** als Vorbelegung für neue
  Belege. Skonto wirkt nirgends automatisch; es steht hier zum Nachsehen,
  wenn eine Zahlung mit Abzug eingeht.
- **E-Rechnung und Versand**: der **Zustellweg** (PDF per E-Mail,
  E-Rechnung als PDF mit ZUGFeRD, XRechnung als XML etwa für ein
  Rechnungsportal, Papier per Post) und die **Käuferreferenz**, bei
  Behörden die Leitweg-ID. Für XRechnung ist die Leitweg-ID nötig.
- **Besonderheiten** (eingeklappt): **Rechnungsempfänger**, nur wenn ein
  anderer Kunde die Rechnungen bekommt, etwa eine Hausverwaltung,
  Konzernmutter oder Versicherung; dazu eine **Notiz**.

- **Preisliste**, nur bei Lieferanten: das **Format der Preisliste** für die
  Originaldatei des Lieferanten (siehe
  [Preislisten der Lieferanten](#preisliste)) und je Rabattgruppe der Rabatt
  auf Listenpreise. Das Format fehlt, wenn keine Formate installiert sind; die
  Rabatte sieht nur die Projektleitung.

Darunter die Tabellen:

- **Anschriften**: je Zeile Verwendung (Rechnungs-, Post-, Lieferanschrift
  oder sonstige), Bezeichnung (etwa „Zentrale“), Zusatz, Straße, PLZ, Ort,
  Land und der Haken **Standard**: die Anschrift, die gilt, wenn keine
  andere genannt ist. Genau eine je Kontakt ist Standard.
- **Kontaktdaten des Betriebs**: Art (E-Mail, Telefon, Mobil, Fax, Web,
  Weitere), Wert, Bezeichnung und Standard; höchstens einer je Art ist
  Standard.
- **Ansprechpartner**: nur zur Übersicht. Ein Klick auf den Namen öffnet
  die Seite der Person, **Ansprechpartner hinzufügen** legt eine neue an.

Oben führt **Akte** in die Kundenakte.

### Ansprechpartner {#ansprechpartner}

Jede Person beim Kunden hat eine eigene Seite: **Kontakt**, **Anrede**
(Frau, Herr oder neutral), **Titel**, **Vorname**, **Nachname**, unter
„Zuordnung“ die **Funktion** (etwa „Bauleitung“), die **Anschrift** bei
mehreren Standorten, **Standard** (wer gemeint ist, wenn kein anderer
genannt wird; höchstens einer je Kunde) und **Aktiv**, dazu eine Notiz.
Darunter die Kontaktdaten dieser Person: Durchwahl, Mobil, persönliche
E-Mail.

Der Standard-Ansprechpartner kommt beim Anlegen eines Belegs als
„z. Hd.“-Zeile ins Anschriftfeld, und seine E-Mail-Adresse hat Vorrang
als Versandadresse. Welche Anschrift ein neuer Beleg bekommt, richtet sich
nach der Belegart: Angebot, Auftrag und Regiebericht die Postanschrift, der Lieferschein
die Lieferanschrift, Rechnungen und Mahnungen die Rechnungsanschrift. Fehlt
die passende, gilt die Standardanschrift. „Sichern“
und **Zum Kontakt** führen zurück zum Kontakt.

## Kundenakte {#kundenakte}

Die Kundenakte zeigt alles zu einem Kontakt auf einer Seite. Im Kopf
Nummer, Name, Ort und, falls gesetzt, der abweichende Rechnungsempfänger;
oben rechts **Stammdaten bearbeiten**.

Die Abschnitte: **Anschriften**, **Kontaktdaten**, **Konditionen**,
**Ansprechpartner**, **Projekte** (mit „Alle Projekte dieses Kunden“),
**Letzte Belege** mit Brutto und Offen (mit „Alle Rechnungen dieses
Kunden“) und **Zahlungseingänge** (mit „Alle Zahlungen dieses Kunden“).
Bei Lieferanten kommen die **Eingangsrechnungen** dazu. Beträge sieht nur,
wer das Recht für das Controlling hat. Behält der Kunde etwas ein, steht
neben den offenen Forderungen die Karte **Einbehalten**, wie in der
[Projektakte](#projektakte).

## Leistungskatalog {#katalogposition}

Der Leistungskatalog enthält die eigenen Leistungen und die Artikel der
Lieferanten. Aus ihm füllt die Katalogsuche die Positionen der Belege, und
die Erfassung bietet seine Leistungen für Arbeit ohne Auftrag an. Ein Artikel
hat einen Lieferanten, eine eigene Leistung keinen.

**Die Liste** zeigt eigene Nummer (Nr.), Bezeichnung, Lieferant,
Artikelnummer (Art.-Nr.), Einheit, Einkaufspreis (EK) und Verkaufspreis (VK)
netto in Euro, Aufschlag, Umsatzsteuersatz und das Datum der letzten
Änderung. EK und Aufschlag sieht nur, wer das Recht an
Einkaufspreisen hat, ab Werk die Projektleitung. Der Filter **Sichtbarkeit**
zeigt auch ausgeblendete Positionen, der Filter **Verkaufspreis** findet manuelle
Preise und Positionen ohne Preis.

**Aktionen** gelten für die markierten Zeilen: **Aufschlag setzen**,
**Ausblenden**, **Einblenden** und **Überprüfen und löschen**. Ausgeblendete
Einträge bleiben gespeichert, fehlen aber in Liste, Katalogsuche und
Erfassung, bis sie wieder eingeblendet werden. Löschen ist endgültig. Das Kästchen im
Tabellenkopf markiert die angezeigte Seite, danach nimmt **Alle …
gefilterten Einträge auswählen** die übrigen Seiten dazu. Vor dem Ausführen
zeigt eine Seite die gesetzten Filter und die betroffenen Einträge, höchstens
1.000. Einträge mit erfasster Leistung werden nicht gelöscht. Belege bleiben
beim Löschen unverändert.

**Die Maske:**

- **Eigene Nummer**: optional, muss eindeutig sein.
- **Bezeichnung** und **Langtext**: der Langtext erscheint im Beleg unter
  der Bezeichnung und lässt sich dort noch ändern.
- **Einheit**: Auswahl aus den Einheiten (siehe [Einheiten](#einheit)). Ihre
  Erfassungsart bestimmt, wie auf die Leistung erfasst wird.
- **Lieferant** und **Artikelnummer** (die des Lieferanten): Beide werden in den
  Beleg übernommen und stehen dort nur in der Maske, nicht im PDF und nicht
  in der E-Rechnung. Die Artikelnummer ordnet Fremdleistungen der
  Auftragsposition zu (siehe Fremdleistungen).
- **Verpackungseinheit**: optional, unterscheidet Artikel mit gleicher
  Artikelnummer, etwa Packungen zu 200 und 800 Stück mit eigenem Preis.
- **In der Erfassung**: Die Leistung erscheint in der Leistungserfassung.
  Abwählen bei Positionen, die nur auf Angebote gehören, etwa
  „Baustelleneinrichtung pauschal“. Importierte Artikel sind abgewählt.
  Solange nicht abgerechnete Leistung erfasst ist, lässt sich die Position
  nicht abwählen.
- **Ausgeblendet ab**: Ab diesem Tag fehlt die Position in Katalogsuche und
  Erfassung. Bereits erfasste Leistung bleibt abrechenbar.
- **Notizen**: nur intern, werden von der Suche gefunden.

**Der Verkaufspreis** ist **VK manuell**, wenn dort ein Preis steht. Sonst
wird er aus **Einkaufspreis netto** und **Aufschlag (%)** berechnet, ohne
Aufschlag ist er gleich dem Einkaufspreis. Ein neuer Einkaufspreis ändert
einen manuellen VK nicht.

Eine Preisänderung im Katalog wirkt nur auf neue Positionen. Bestehende
Belege und Aufträge behalten ihren Preis.

### Artikel importieren {#artikel-import}

**Artikel importieren** über der Liste liest eine Excel- oder CSV-Datei ein.
Leere Dateien mit den Spalten und einer Erklärung stehen unter „Weitere …“.

1. **Lieferant** wählen. „Ohne, eigene Leistungen“ liest eigene Leistungen
   ein. Den Lieferanten sieht nur, wer das Recht an Einkaufspreisen hat.
2. Datei wählen.
3. **Bestehende Artikel, die in dieser Datei nicht vorhanden sind, ausblenden**:
   nur ankreuzen, wenn die Datei das ganze Sortiment des Lieferanten enthält.
   Die Artikel fehlen danach in der Auswahl. Über den Filter
   **Sichtbarkeit** bleiben sie auffindbar. Stehen sie in einer späteren
   Liste, blendet der Import sie wieder ein.
4. **Vorschau** zeigt je Zeile neu, geändert oder unverändert, bei Änderungen
   den alten und den neuen Wert. Angezeigt werden höchstens 1.000 Zeilen,
   geänderte zuerst. Artikel, die ausgeblendet werden, stehen darüber mit allen Werten.
5. **Importieren** übernimmt alle Zeilen. Werden Artikel ausgeblendet, ist der
   Knopf gesperrt, bis „… bestehende Artikel ausblenden“ angehakt ist. Sollen sie
   bleiben, über **Andere Datei** zurück und den Haken aus Schritt 3 weglassen.

Ein vorhandener Artikel wird an Lieferant, Artikelnummer und
Verpackungseinheit erkannt, eine eigene Leistung an der eigenen Nummer, ohne
Nummer an der Bezeichnung. Enthält eine Zeile einen Fehler, wird nichts
übernommen; die Vorschau nennt Zeile und Spalte.

Spalten für Artikel eines Lieferanten:

| Spalte | Inhalt |
|---|---|
| artikelnummer | Pflicht |
| verpackungseinheit | unterscheidet Artikel mit gleicher Nummer |
| bezeichnung | Pflicht |
| langtext | Leer: vorhandener Langtext bleibt |
| einheit | Pflicht, Anzeige oder Code aus [Einheiten](#einheit), etwa „Stk“ oder „m“ |
| einkaufspreis | Pflicht, netto je Einheit abzüglich Rabatt. Entfällt mit listenpreis |
| listenpreis | netto je Einheit vor Rabatt, siehe [Preislisten der Lieferanten](#preisliste) |
| rabattgruppe | wie am Lieferanten eingetragen |
| aufschlag | in Prozent, 20 für 20 %. Leer: vorhandener Aufschlag, bei neuen Artikeln der Standardaufschlag aus [Eigene Firma](#firma) |
| vk_manuell | ersetzt EK + Aufschlag. Leer: vorhandener manueller VK bleibt |

Eigene Nummer, Steuersatz, „In der Erfassung“ und Notizen vorhandener Artikel
ändert der Import nicht. Einheiten, die in der Datei vorkommen, stellt er zur
Auswahl; die Vorschau nennt sie.

Einen Import macht man so rückgängig:

- **Ganzen Katalog eines Lieferanten löschen**: in der Liste nach dem
  Lieferanten filtern, alle gefilterten Einträge auswählen und **Überprüfen und löschen** ausführen.
- **Vorherige Einkaufspreise herstellen**: die vorherige Liste erneut
  importieren. Artikel, die nur in der falschen Liste standen, werden mit
  dem Haken aus Schritt 3 ausgeblendet.

**Exportieren** gibt die gefilterte Liste mit wählbaren Spalten aus, etwa als
Preisliste. Die Spalte „vk_aktuell“ enthält den Verkaufspreis, „vk_manuell“
nur einen manuell eingetragenen.

### Preislisten der Lieferanten {#preisliste}

**Rabatte.** Nennt eine Liste statt des Einkaufspreises einen
Listenpreis, zieht der Import den Rabatt ab, der am Lieferanten unter
**Preisliste** steht: je Rabattgruppe eine Zeile, eine Zeile ohne
Rabattgruppe gilt für alle übrigen Artikel. Ohne passenden Rabatt wird der
Listenpreis zum Einkaufspreis. Die Vorschau zeigt je Artikel Listenpreis,
Rabatt und den Einkaufspreis danach (EK), auf den der Aufschlag kommt. Preise
stehen dort auf Cent; der genaue EK erscheint, wenn die Maus darauf steht. Ein geänderter Rabatt gilt für den Katalog erst, wenn die Liste
erneut importiert ist.

**Format der Preisliste.** Für manche Lieferanten ist ein Format installiert,
das die Originaldatei liest. Es wird am Lieferanten gewählt. Danach nimmt
**Artikel importieren** die Datei so, wie der Lieferant sie verschickt; eine
Datei mit den Spalten der Vorlage geht weiterhin.

**Gültigkeit.** Nennt die Liste ein Datum, steht es in der Vorschau. Die Preise
gelten mit dem Import sofort, auch wenn die Liste erst später gilt.

## Kalkulationsvorlagen {#kalkulationsvorlage}

Eine Vorlage enthält die Zeilen einer wiederkehrenden Kalkulation, etwa
„Dachsparren 8/20“ mit Holz, Schrauben und Montagezeit. Sie gilt für eine
Einheit; ihre Beträge beziehen sich auf die Menge 1. Zeilen und Zuschläge
funktionieren wie in der
[Kalkulation einer Position](#positionskalkulation).

Aus einer vorhandenen Kalkulation entsteht eine Vorlage über **Weitere …**,
**Als Vorlage sichern**, auch an festgeschriebenen Belegen. Name ist zunächst die
Bezeichnung der Position. Zeilen mit Bezug „gesamt“ behalten ihre Menge, etwa
die Stunden für alle 20 Kästen, und sind in der Vorlage anzupassen.

Beim Übernehmen werden die Zeilen kopiert. Eine spätere Änderung an der
Vorlage oder an Preisen im Katalog ändert keine vorhandene Kalkulation.
Vorlagen sieht nur, wer das Recht dafür hat, ab Werk die Projektleitung.

## Textbausteine {#textbaustein}

Textbausteine sind wiederkehrende Texte, die Sie über den Knopf
„Textvorlagen“ in ein Textfeld einfügen.

- **Name**: so steht er in der Auswahl, kurz und wiedererkennbar.
- **Verwendung**: **Text auf dem Beleg** (für die Texte über und unter den
  Positionen) oder **Anschreiben beim Versand** (für die Nachricht in der
  Versandseite).
- **Belegart**: leer, wenn der Baustein für jede Belegart taugt, etwa eine
  Grußformel; sonst erscheint er nur dort. „Anbei unsere Rechnung“ gehört
  zur Rechnung.
- **Text**.

Im Anschreiben dürfen Platzhalter stehen, die beim Versand ersetzt werden:

| Platzhalter | wird zu |
|---|---|
| {nummer} | Belegnummer, etwa RE-2026-0098 |
| {beleg} | Bezeichnung mit Nummer, etwa „Rechnung RE-2026-0098“ |
| {empfaenger} | Name des Empfängers |
| {betrag} | Bruttobetrag mit Währung |
| {firma} | Name der eigenen Firma |

Gibt es für eine Belegart einen Baustein „Anschreiben beim Versand“, steht
er beim Versenden schon in der Nachricht.

## Kostensätze {#kostensatz}

Der Kostensatz sagt, was eine Stunde einer Person den Betrieb kostet:
Lohn samt Nebenkosten und Umlage, netto, nicht was der Kunde zahlt. Aus
ihm rechnen Projektakte, Startseite und Controlling das Ergebnis. Fehlt
er für jemanden, der Stunden erfasst hat, meldet die Startseite
„Kostensatz fehlt“, und das Ergebnis ist unvollständig.

Je Eintrag: **Person**, **Gültig ab** und **Kostensatz je Stunde**, dazu
eine Notiz. Ein neuer Satz gilt ab seinem Datum bis zum nächsten dieser
Person; frühere Stunden bleiben mit dem alten Satz gerechnet. Ein geänderter Eintrag wirkt auf alle Stunden seines Zeitraums; ein neuer Satz wird deshalb als neuer Eintrag angelegt.

Die Liste zeigt je Person den neuesten Satz oben. Kostensätze sieht nur,
wer das Recht dafür hat; sie sind eine Leistungsbewertung.

## Einheiten {#einheit}

Die Einheiten, die in Katalog, Belegen und Fremdleistungen zur Wahl stehen.
Die Liste zeigt zunächst nur die Einheiten mit **Zur Auswahl**. Der Filter
„Gebräuchliche“ zeigt zusätzlich ausgeschaltete wie lfm, Rolle oder kWh,
„Alle“ die rund 2.000 Einheitencodes der E-Rechnung (UN/ECE). Die Suche geht
immer über alle.

**Weitere Einheit einschalten:** Einheit suchen, etwa „laufender Meter“,
öffnen und **Zur Auswahl** anhaken. Fehlt die Anzeige, dort eintragen.

- **Code**: der Code in der E-Rechnung, etwa HUR für die Stunde. Nicht
  änderbar.
- **Bezeichnung**: die englische Bezeichnung aus der Codeliste, bei
  gebräuchlichen Einheiten mit deutscher Übersetzung davor.
- **Anzeige**: so steht die Einheit in Maske und PDF, etwa „Std“ oder „h“.
  Eine Änderung gilt für alle Positionen mit dieser Einheit. Bereits
  festgeschriebene PDFs bleiben unverändert.
- **Erfassungsart**: bestimmt, was auf Positionen mit dieser Einheit
  abgerechnet wird. **Zeit**: Von und Bis, nur bei der Stunde. **Menge** und
  **Pauschale**: die Menge; Von und Bis lassen sich zusätzlich erfassen.
  Pauschalen werden im Leistungsnachweis nicht zusammengezählt. Sobald
  Positionen die Einheit verwenden, ist die Erfassungsart fest.
- **Zur Auswahl**: Ohne Haken fehlt die Einheit in der Auswahl neuer
  Positionen. Bestehende Positionen behalten sie.

Einheiten lassen sich weder anlegen noch löschen.

## Steuersätze {#steuersatz}

Die Steuersätze, die in Positionen und im Katalog zur Wahl stehen. Je
Satz: **Satz in %**, **Bezeichnung** (steht in der Auswahl hinter dem
Satz, etwa „19 % (Regelsteuersatz)“), **Wählbar**, **Vorgabe** und
**Reihenfolge**. Die Reihenfolge ändern Sie direkt in der Liste.

- Der Satz selbst lässt sich nach dem Anlegen nicht mehr ändern, und ein
  Steuersatz lässt sich nicht löschen: Positionen speichern den Satz als
  Wert.
- Ändert der Gesetzgeber die Sätze, legen Sie den neuen Satz an und nehmen
  bei dem alten den Haken **Wählbar** heraus. Bestehende Positionen
  behalten ihn.
- **Vorgabe**: der Satz, mit dem neue Positionen und Katalogeinträge
  vorbelegt sind. Genau einer ist Vorgabe.

## Eigene Firma {#firma}

Die Angaben der eigenen Firma stehen auf jedem Beleg. Es gibt genau einen
Eintrag; „Hinzufügen“ verschwindet, sobald er angelegt ist.

- **Firmenname**, **Namenszusatz** und **Logo** für den Briefkopf.
- **Anschrift** mit Land (zwei Buchstaben, etwa DE, für die E-Rechnung).
- **Absenderzeile**: die kleine Zeile über der Empfängeranschrift, so wie
  sie gedruckt wird, also mit Name, Straße, PLZ und Ort. Kürzen Sie hier,
  wenn der volle Firmenname zu lang ist; Briefkopf und Fußzeile behalten
  ihn.
- **Kontakt**: Telefon, E-Mail, Web.
- **Steuerlich**: **Steuernummer** oder **USt-IdNr.**; eine Rechnung
  braucht eines von beiden. **Kleinunternehmer**: Dann weist kein Beleg
  Umsatzsteuer aus, und der vorgeschriebene Hinweis steht darauf.
- **Bankverbindung**: Kreditinstitut, IBAN, BIC.
- **Pflichtangaben im Geschäftsbrief** (eingeklappt): Geschäftsführung,
  Registergericht und Handelsregister, bei Kapitalgesellschaften
  vorgeschrieben.
- **Standardaufschlag (%)**: für importierte Artikel ohne eigenen Aufschlag.
  Sichtbar mit dem Recht an Einkaufspreisen.
- **Mahngebühren**: je Stufe ein Betrag in Euro ohne Umsatzsteuer. Er kommt
  in jede neue Mahnung dieser Stufe.
- **Texte** (eingeklappt): der **Standard-Fußtext**, der gilt, wenn am
  Beleg selbst kein Fußtext steht.

Änderungen hier, etwa nach einem Umzug, wirken auf neue PDFs. Ein
festgeschriebener Beleg behält sein eingefrorenes PDF mit den alten
Angaben.
