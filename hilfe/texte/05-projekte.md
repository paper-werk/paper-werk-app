# Projekte

Die Gruppe „Projekte“ in der Seitenleiste folgt dem Weg eines Vorhabens:
erst das Projekt, dann das Angebot, daraus der Auftrag, die Abnahme und
gegebenenfalls Lieferscheine.

## Projekte {#projekt}

Ein Projekt fasst alles zusammen, was zu einem Vorhaben gehört: Belege,
erfasste Stunden, zugekaufte Leistungen. Stunden lassen sich nur auf ein
Projekt erfassen.

**Die Liste** zeigt je Projekt die Spalte „Akte“ mit dem Verweis
„ansehen“, Nummer, Bezeichnung, Kunde, die Zahl der Belege und ob es
abgeschlossen ist. Ein Klick auf Nummer oder Bezeichnung öffnet die Maske.
Der Filter „Bearbeitungsstand“ zeigt nur laufende oder nur abgeschlossene
Projekte, der Filter „Kunde“ die Projekte eines Kunden. Über die Knöpfe
oben lassen sich Projekte aus einer Tabelle importieren und als Tabelle
exportieren.

**Die Maske:**

- **Nummer**: vorgeschlagen ist die nächste freie des Jahres, etwa
  „2026-014“. Sie ist frei überschreibbar, auch mit eigenen Nummern wie
  „BV-Halle-Nord“.
- **Bezeichnung** und **Kunde**.
- In den Kästen **Umlage** und **Sicherheitseinbehalt**: was der
  Auftraggeber von den Rechnungen abzieht. Leer, wenn er nichts abzieht
  (siehe [Umlage und Sicherheitseinbehalt](#einbehalt)).
- Unter „Weiteres“: **Beschreibung** und **Notiz** für interne Zwecke und
  der Schalter **Abgeschlossen** (siehe [Projekt abschließen](#abschliessen)).

Oben in der Maske führt **Projektakte** in die Akte.

### Projekt abschließen {#abschliessen}

Ein fertiges Projekt wird abgeschlossen (archiviert), damit es nicht mehr
zur Wahl steht. Dafür gibt es drei Wege:

- In der Maske unter „Weitere …“: **Projekt abschließen**.
- In der Liste die Projekte markieren und unter „Aktion wählen“
  **Ausgewählte Projekte abschließen** ausführen.
- In der Maske unter „Weiteres“ den Schalter **Abgeschlossen** setzen und
  sichern.

Ein abgeschlossenes Projekt

- steht in neuen Belegen und in der Erfassung nicht mehr zur Wahl,
- fehlt im Controlling, das nur laufende Projekte zählt,
- steht weiter in der Projektliste (Filter „Bearbeitungsstand“: „Nur
  abgeschlossene“ oder „Alle“) mit dem Symbol in der letzten Spalte, in
  der Kundenakte mit dem Zusatz „(abgeschlossen)“ und in seiner
  Projektakte.

Seine Belege bleiben unverändert und lassen sich weiter bearbeiten,
festschreiben und bezahlen.

**Wieder öffnen** steht in der Maske unter „Weitere …“, in der Liste als
**Ausgewählte Projekte wieder öffnen**. Die Liste zeigt abgeschlossene
Projekte nur mit dem Filter „Nur abgeschlossene“ oder „Alle“.

## Projektakte {#projektakte}

Die Projektakte zeigt alles zu einem Projekt auf einer Seite. Sie öffnen
sie über „ansehen“ in der Projektliste, über „Projektakte“ in der Maske,
über die Schnellsuche oder aus der Startseite. Oben rechts führt
**Projekt bearbeiten** in die Maske; ‹ › blättert zum nächsten Projekt der
Liste.

Im Kopf stehen Nummer, Bezeichnung und der Kunde mit Verweis auf seine
Akte. Darunter, für wer die Zahlen sehen darf, die Kennzahlen:

- **Beauftragt**: Summe der Aufträge und Nachträge, netto.
- **Fakturiert**: gestellte Rechnungen, Stornos abgezogen.
- **Noch abzurechnen**: erfasste Stunden und zugekaufte Leistung ohne
  Rechnung.
- **Kosten**: eigene Arbeit (Stunden mal Kostensatz) und Zukauf.
- **Ergebnis**: Leistungswert minus Kosten.
- **Einbehalten**: was der Kunde einbehält und erst später zahlt, brutto,
  nur wenn etwas einbehalten ist. Das ist der Sicherheitseinbehalt der
  Abschläge bis zur Schlussrechnung und der Einbehalt an Zahlungen auf
  Schlussrechnungen (siehe [Einbehalte](#einbehalte)), dazu der Teil, dessen
  Frist abgelaufen ist. Er zählt nicht zu den offenen Posten und wird nicht
  gemahnt.
- **Effektiver Stundensatz**: Erlös je geleisteter Stunde, mit dem Faktor
  auf den Kostensatz; nur, wenn Stunden erfasst sind.

Der effektive Stundensatz zählt nur die eigene Arbeit. Vom Leistungswert
geht die zugekaufte Leistung ab, der Rest wird durch die geleisteten Stunden
geteilt. Schon berechneter Zukauf geht mit seinem Rechnungsbetrag ab, noch
nicht berechneter mit dem Einkaufspreis. Ein Beispiel: 10 Stunden zu 80 €
und Material, eingekauft für 4.000 € und für 5.000 € weiterberechnet.

| | Leistungswert | ab Zukauf | je Stunde |
|---|---:|---:|---:|
| vor der Rechnung | 4.800 € | 4.000 € | 80 € |
| nach der Rechnung | 5.800 € | 5.000 € | 80 € |

Der Aufschlag von 1.000 € auf das Material steht im Ergebnis, nicht im
Stundensatz. Nicht herausgerechnet werden Nachlässe und prozentuale
Zuschläge auf eine Rechnung; sie verändern den Stundensatz. Steht Zukauf
mit Stunden in derselben Rechnungsposition, zählt die ganze Position als
Zukauf.

Liegt der Leistungswert über dem Auftrag, zeigt die Akte den Betrag als
Warnung.

Darunter die Abschnitte:

- **Auftrag und Nachträge**: erst ab dem ersten Nachtrag; woraus sich die
  Auftragssumme zusammensetzt, mit Verweis auf jede Auftragsakte.
- **Erfasste Stunden je Monat**.
- **Aufteilung Leistungswert** und **Ergebnis**: die Rechnung hinter dem
  Ergebnis. Fehlt einer Person für erfasste Stunden der Kostensatz, steht
  dort „8 Std ohne Kostensatz“; diese Stunden zählen mit 0 € als eigene
  Arbeit.
- **Leistungen**: wie in der [Auftragsakte](#auftragsakte), über alle
  Aufträge des Projekts, dazu die Leistung ohne Auftragsposition.
- **Belege**: alle Belege des Projekts mit Datum, Art, Nummer, Betreff,
  Status und Betrag; ein Klick öffnet den Beleg. Darüber steht „Regie ohne
  Rechnung“ mit Zahl und Stunden, wenn Regieleistungen offen sind.
- **Erfasste Leistung**: je Person und je Leistung, mit „Alle Zeilen
  ansehen“ in die Erfassungsliste.
- **Zugekaufte Leistung**: Positionen aus Eingangsrechnungen und ob sie
  schon weiterberechnet sind. Das Symbol öffnet das Dokument im Archiv.
- **Fremdangebote**: Angebote von Lieferanten mit Stand, Summe und Dokument,
  mit „Angebot einlesen“. Siehe [Fremdangebote](#fremdangebot).

## Angebote {#angebot}

Ein Angebot ist der erste Beleg an den Kunden.

**Anlegen:** In der Liste „+“, Projekt (oder Kunde) wählen, Betreff,
Positionen und Texte eintragen, mit „Sichern und weiter bearbeiten“
sichern. „Ausführung ab / bis“ ist der geplante Zeitraum, ohne
steuerliche Bedeutung. Wie die Positionen funktionieren, steht unter
[Positionen](#positionen).

**Die Knöpfe** der Angebotsmaske:

| Knopf | Wo | Wann | Wirkung |
|---|---|---|---|
| Versenden | vorn | am Entwurf | Versandseite, schreibt fest, siehe [Versenden](#versenden); Recht „Kann Angebote festschreiben“ |
| PDF anzeigen | vorn | immer | PDF im neuen Reiter |
| Erneut versenden | Weitere … | nach dem Versand | Noch einmal schicken oder herunterladen; Recht „Kann Angebote festschreiben“ |
| Auftrag erzeugen | Weitere … | festgeschrieben | Auftrag als Entwurf mit allen Positionen |
| Rechnung erzeugen | Weitere … | festgeschrieben | Rechnung direkt aus dem Angebot, ohne Auftrag |
| Stand eintragen | Weitere … | festgeschrieben | Ergebnis, Wiedervorlage und Notiz, siehe [Offene Angebote](#offene-angebote) |
| Wieder öffnen | Weitere … | festgeschrieben | Zurück in den Entwurf, Nummer bleibt; Recht „Kann Angebote festschreiben“ |
| Angebot duplizieren | Weitere … | immer | Neues Angebot mit denselben Positionen |
| Verlauf | Weitere … | immer | Wer hat wann was getan |

**Die Liste** zeigt Beleg, Projekt, Empfänger, Datum, Brutto, Stand,
Dokument und das Schloss. Als Aktionen für mehrere Angebote gibt es
„Ausgewählte Belege festschreiben“, „Auftrag daraus erzeugen“, „Rechnung
daraus erzeugen“ und „Stand eintragen“.

Angebote dürfen optionale Positionen enthalten, siehe [Optionale
Positionen](#optionale-positionen).

## Offene Angebote {#offene-angebote}

Die Seite zeigt ausgegebene Angebote, zu denen es noch keinen Auftrag und
kein Ergebnis gibt. Oben stehen die, bei denen nachzufassen ist: 14 Tage
nach dem Belegdatum oder am Tag der Wiedervorlage. Telefon und E-Mail
stammen vom Ansprechpartner des Angebots, sonst vom Kunden.

**Stand eintragen** öffnet eine kurze Seite:

- **Ergebnis:** angenommen, abgelehnt mit Grund, Vorhaben entfällt, keine
  Antwort oder durch ein anderes Angebot ersetzt. „Offen“ nimmt ein
  Ergebnis zurück.
- **Wieder vorlegen am:** Bis zu diesem Tag steht das Angebot nicht unter
  „Nachfassen“.
- **Notiz:** nur intern, erscheint nicht auf dem Angebot.

Der Stand in der Angebotsliste ergibt sich so:

| Stand | Wann |
|---|---|
| angenommen | Aus dem Angebot ist ein Auftrag oder eine Rechnung entstanden, oder das Ergebnis ist eingetragen |
| offen | Weder Auftrag noch Ergebnis |
| nicht beauftragt | Absage eingetragen, Projekt abgeschlossen oder 180 Tage ohne Ergebnis, gerechnet ab dem Belegdatum oder der letzten Wiedervorlage |
| ersetzt | Als ersetzt eingetragen |

Entsteht später doch ein Auftrag aus dem Angebot, gilt es als angenommen,
auch mit eingetragener Absage.

**Letzte zwölf Monate** zählt die Angebote mit Belegdatum in diesem
Zeitraum. Der Anteil „Angenommen“ bezieht sich auf die entschiedenen
Angebote; offene und ersetzte zählen nicht mit. Dieser Teil erscheint nur
mit dem Recht auf Auswertungen.

## Aufträge {#auftrag}

Der Auftrag ist die Vereinbarung mit dem Kunden und die Vorgabe im
Projekt: Gegen seine Positionen wird abgerechnet, auf sie werden Stunden
kontiert. Er geht nicht an den Kunden und wird deshalb nicht versendet,
sondern festgeschrieben.

**Entstehen** kann er aus dem Angebot („Auftrag erzeugen“) oder ohne Angebot in der Liste mit „+“.

**Die Knöpfe:**

| Knopf | Wo | Wann | Wirkung |
|---|---|---|---|
| Auftragsakte | vorn | immer | Abrechnungsstand des Auftrags |
| Festschreiben | vorn | am Entwurf | Nummer vergeben, Auftrag sperren |
| PDF anzeigen | vorn | immer | die Auftragsbestätigung, aus dem aktuellen Stand |
| Nachtrag anlegen | Weitere … | festgeschriebener Hauptauftrag | Leerer Auftrag, der auf diesen verweist |
| Lieferschein erzeugen | Weitere … | festgeschrieben | Lieferschein mit den Positionen ohne Preise |
| Rechnung erzeugen | Weitere … | festgeschrieben, keine Abschläge | Rechnung mit den Positionen des Auftrags; mit Abschlägen rechnet die [Schlussrechnung](#schlussrechnung) ab |
| Wieder öffnen | Weitere … | festgeschrieben | Zurück in den Entwurf; eigenes Recht |
| Verlauf | Weitere … | immer | Änderungen und Vorgänge |

„Festschreiben“ führt auf eine kurze Seite, die Beleg und Betrag nennt und
nachfragt. Anders als bei anderen Belegen wird beim Auftrag kein PDF
eingefroren: Die Auftragsbestätigung entsteht bei jedem „PDF anzeigen“ aus
dem gültigen Stand.

**Die Spalte „Abgerechnet“** in den Positionen zeigt je Position, wie viel
davon schon auf festgeschriebenen Rechnungen steht, etwa „12 von 40 Std
abgerechnet“, und ob mehr abgerechnet als beauftragt ist. So sehen Sie vor
der nächsten Rechnung, was noch offen ist.

**Nachträge.** Kommt Leistung hinzu, legen Sie am festgeschriebenen
Hauptauftrag über „Weitere …“ einen **Nachtrag** an. Es entsteht ein
leerer Auftrag mit Empfänger und Konditionen des Hauptauftrags; das Feld
„Nachtrag zu“ verweist auf ihn. Tragen Sie die Positionen ein und
schreiben Sie fest. Der Nachtrag zählt in der Projektakte unter „Auftrag
und Nachträge“ zur Auftragssumme, und seine Positionen stehen in den
Abnahmen des Hauptauftrags zur Wahl. Einen
Nachtrag zu einem Nachtrag gibt es nicht.

### Nachtrag oder Folgeauftrag {#folgeauftrag}

Eine Schlussrechnung gehört zu einem Auftrag. Sie entsteht aus dessen
Gesamtabnahme, und die umfasst den Hauptauftrag mit allen Nachträgen. Je
Hauptauftrag gibt es eine Gesamtabnahme und damit eine Schlussrechnung.

| | Nachtrag | Folgeauftrag |
|---|---|---|
| Wann | Leistung kommt hinzu, solange der Auftrag läuft | Leistung wird beauftragt, nachdem die Schlussrechnung gestellt ist |
| Anlegen | „Nachtrag anlegen“ am Hauptauftrag | neues Angebot und neuer Auftrag im selben Projekt |
| Abschläge | kumuliert mit denen des Hauptauftrags | neue Reihe, ohne die schlussgerechneten |
| Schlussrechnung | eine gemeinsame über Hauptauftrag und Nachträge | eine eigene; die erste bleibt unverändert |

Ist ein Nachtrag schon angelegt, der nach der Schlussrechnung kam, öffnen Sie
ihn wieder, leeren „Nachtrag zu“ und schreiben ihn fest; er ist dann ein
Folgeauftrag mit eigener Abnahme. Ohne Abschläge geht auch „Rechnung
erzeugen“ am Nachtrag.

Beim Folgeauftrag verweist der Kopftext auf den ersten Auftrag, etwa
„Folgeauftrag zu AB-2026-0003 vom 03.02.2026.“, und der Kopftext der
Schlussrechnung auf die erste Schlussrechnung. Die Projektakte zählt beide
Aufträge zur Auftragssumme.

Soll ein Auftrag für sich schlussgerechnet werden, während ein anderer im
Projekt noch läuft, legen Sie für ihn ein eigenes Projekt an. Die
Schlussrechnung setzt alle Abschläge ihres Projekts ab. Sind darunter
Abschläge zu einem anderen Auftrag, nennt die Versandseite sie unter
„Vor dem Festschreiben prüfen“.

Eine schon gestellte Schlussrechnung zu stornieren, um neue Leistung in
eine gemeinsame Schlussrechnung aufzunehmen, ist möglich
([Stornorechnungen](#stornorechnung)). Die neue
Schlussrechnung setzt dann die Zahlungen auf die stornierte nicht ab;
die Zahlungen werden ihr nach dem Festschreiben zugeordnet.

**Die Liste** zeigt vorn die Spalte „Akte“ mit „ansehen“. Der Filter
„Nachtrag zu“ zeigt die Nachträge eines Auftrags.

## Auftragsakte {#auftragsakte}

Die Auftragsakte beantwortet: Wie weit ist dieser Auftrag? Sie öffnen sie
mit „Auftragsakte“ am Auftrag oder „ansehen“ in der Auftragsliste. Oben
rechts führt **Auftrag bearbeiten** in die Maske.

Kennzahlen:

- **Beauftragt**: Auftragswert netto mit Zahl der Positionen.
- **Abgerechnet**: festgeschriebene Rechnungen auf diesen Auftrag.
- **Offen**: was vom Auftrag noch abzurechnen ist.
- **Erfasst, nicht berechnet**: geleistet und auf diesen Auftrag
  kontiert, aber auf keiner Rechnung.

Ist mehr abgerechnet als beauftragt, zeigt die Akte den Prozentsatz als
Warnung, mit dem Link **Nachtrag anlegen**. Beim Versenden warnt Paper-Werk
je überschrittener Position; Festschreiben verlangt dann eine Bestätigung.

Die Abschnitte:

- **Abrechnungsstand**: das Herzstück. Je Position beauftragte,
  abgerechnete und offene Menge, ein Balken für den Stand und der
  Nettobetrag. Optionale Positionen sind gekennzeichnet; sie zählen nicht
  zum Auftragswert.
- **Leistungen**: je Position die erfassten Zeiten und Mengen, die
  zugekaufte Leistung und die Rechnungen dazu. Hat die Position eine
  [Kalkulation](#positionskalkulation), stehen darunter die geplanten Stunden
  und der geplante Einkauf ohne Zuschlag, umgerechnet auf die Menge der
  Position. Was darüber liegt, ist rot. Geplante Stunden sind die Zeilen unter
  „Löhne“ mit der Einheit Std. In der Summe steht der Vergleich über alle
  Positionen mit geplanten Stunden, ohne optionale. Erfasste Zeiten zählen
  alle, auch Aufwand und nicht abrechenbare. Nur mit dem Recht „Kalkulation:
  ansehen“.
- **Abnahmen**: die Abnahmen zu diesem Auftrag mit Datum, Leistungsdatum,
  Stand und Rechnung. Hier steht der Knopf **Abnahme erfassen**.
- **Fortschritt**, **Auftrag und Nachträge** und **Rechnungen auf diesen
  Auftrag** mit ihrem Anteil, samt Zuschlägen wie Nebenkosten. Ein Abschlag über
  einen pauschalen Betrag steht hier, wenn das Projekt nur einen Hauptauftrag
  hat oder eine Schlussrechnung des Auftrags ihn absetzt.
- **Wer daran gearbeitet hat** und **Zuletzt erfasst**: die erfassten
  Stunden, mit „Alle Zeilen dieses Auftrags ansehen“.

## Abnahmen {#abnahme}

Die Abnahme hält fest, dass unsere Leistung ganz oder teilweise vollendet
und abgenommen ist. Aus ihr entsteht die Schlussrechnung oder eine
Teilschlussrechnung; einen anderen Weg zur Teilschlussrechnung gibt es
nicht.

**Anlegen:** am einfachsten in der Auftragsakte mit **Abnahme erfassen**.
Dann ist der Auftrag gewählt, und Leistungsbeginn und -ende sind mit dem
ersten und letzten Tag vorbelegt, an dem auf den Auftrag erfasst wurde.

Die Felder:

- **Auftrag**: nur festgeschriebene Hauptaufträge; Nachträge gehören dazu.
- **Art**: **Gesamtabnahme** für den ganzen Auftrag (je Auftrag nur eine)
  oder **Teilabnahme** für einen Teil.
- **Bezeichnung**: bei der Teilabnahme, welche Teilleistung, etwa
  „Bauabschnitt 1“.
- **Auftragspositionen**: nur bei der Teilabnahme; die Positionen der
  Teilleistung als Häkchen, aus dem Auftrag und seinen Nachträgen. Eine
  Position kann nur zu einer Teilabnahme gehören und darf noch nicht ganz
  abgerechnet sein.
- **Leistungsbeginn** und **Leistungsende**: der Zeitraum für die
  Rechnung.
- **Abgenommen am**: der Tag der Abnahme oder Vollendung unserer Leistung,
  nicht die Abnahme der Bauleistung eines anderen. Leer heißt: noch offen.
- **Leistungsdatum**: geht als Leistungsdatum in die Rechnung.
- **Notiz**.

Darunter stehen Stand (offen, abgenommen, abgerechnet), das vereinbarte
Entgelt und die Rechnung, die aus der Abnahme entstanden ist.

**Rechnung erzeugen** (vorn) legt aus einer Gesamtabnahme die
Schlussrechnung, aus einer Teilabnahme die Teilschlussrechnung an, jeweils
als Entwurf. Voraussetzung ist ein Datum unter „Abgenommen am“. Gibt es zu
der Abnahme schon einen Entwurf, öffnen Sie diesen statt eines neuen.

Ist die Rechnung festgeschrieben, lässt sich die Abnahme nicht mehr
ändern. Löschen lässt sie sich nur, solange keine Rechnung an ihr hängt.
Alle Änderungen an einer Abnahme stehen im Verlauf.

## Lieferscheine {#lieferschein}

Der Lieferschein weist nach, was geliefert wurde, ohne Preise. Wer ihn beim
Kunden vorlegt, sieht keine Kalkulation.

Er entsteht aus einem festgeschriebenen Auftrag oder einer
festgeschriebenen Rechnung („Weitere …“, „Lieferschein erzeugen“) oder in
der Liste mit „+“. Die Positionen haben nur Pos., Bezeichnung, Menge und
Einheit; Zuschläge und abgesetzte Abschläge entfallen. Aus der Rechnung
kommt deren Leistungsdatum als **Lieferdatum**, Kopf- und Fußtext bleiben
leer.

Versendet wird wie jeder Beleg mit **Versenden**; danach ist er gesperrt
und lässt sich nicht wieder öffnen. Die Rechnung entsteht aus dem Auftrag,
weil der Lieferschein keine Preise hat.

## Regieberichte {#regiebericht}

Der Regiebericht weist Arbeiten auf Stundenlohn mit Stunden und Material nach,
ohne Preise. Er entsteht in der Liste mit „+“ zu einem Projekt.

Je Tätigkeit und je Material steht eine Position. Unter der Position steht der
Langtext, etwa für Namen und Stunden je Person. **Datum** ist der Tag der
Leistung; dauert sie länger, steht der letzte Tag unter **bis**. Im PDF erscheint das Datum in einer eigenen Spalte,
unten steht ein Feld für die Unterschrift des Auftraggebers.

Ist eine Menge noch nicht bekannt, bleibt das Feld im Entwurf leer. Zum
Versenden müssen alle Mengen eingetragen sein; 0 gilt als eingetragen, etwa
wenn die Stunden mehrerer Tätigkeiten bei einer davon stehen.

Danach ist der Bericht gesperrt. „Weitere …“, **Wieder öffnen** macht ihn
wieder zum Entwurf, siehe [Wieder öffnen](#wieder-oeffnen). Positionen, die
schon auf einer Rechnung stehen, ändern sich dort nicht mit und lassen sich im
Bericht nicht löschen. Weicht die Menge oder Einheit danach ab, zeigt „Abrechnung“
auch die berechnete Menge.

### Abrechnung der Regieberichte

**In Rechnung übernehmen** steht am versendeten Regiebericht mit offenen
Positionen unter „Weitere …“ und in der Liste unter den Aktionen, dort für mehrere Berichte eines
Projekts. Unter **Rechnung** wählen Sie einen neuen Entwurf oder einen
vorhandenen des Projekts. Nach dem Übernehmen öffnet sich der Entwurf.
Stundensatz und Preise sind unter
[Regieleistungen hinzufügen](#regie-berechnen) beschrieben; dieser Knopf am
Rechnungsentwurf übernimmt aus allen Regieberichten des Projekts.

Die Spalte **Abrechnung** der Liste zeigt den Stand:

| Stand | Bedeutung |
|---|---|
| offen | keine Position steht auf einer Rechnung |
| teilweise berechnet | einzelne Positionen stehen auf einer Rechnung, andere sind offen |
| berechnet | alle zu berechnenden Positionen stehen auf einer Rechnung, auch auf einem Entwurf |
| wird nicht berechnet | alle Positionen sind von der Berechnung ausgenommen |

Die Zahl neben „Regieberichte“ in der Seitenleiste zählt Berichte mit offenen
Positionen. „Weitere …“, **Abrechnung** am versendeten Bericht zeigt den Stand je Position.
Mit **Nicht berechnen** nehmen Sie eine Position aus der Auswahl, etwa
Kleinmaterial; im Bericht und im PDF bleibt sie stehen.
