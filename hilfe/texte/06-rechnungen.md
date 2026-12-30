# Rechnungen

Alle Rechnungsarten werden gleich bedient: Entwurf anlegen, Positionen
eintragen, versenden. Was für alle Belege gilt, steht im Kapitel
[Belege](#belegstatus); hier steht, was Rechnungen darüber hinaus können.

## Rechnungen {#rechnung}

„Rechnungen“ in der Seitenleiste sind die gewöhnlichen Rechnungen, ohne
Abschläge und Schlussrechnungen.

### Die Liste

Ein Klick auf die Nummer öffnet die **Rechnungsakte**, nicht die Maske;
dort führt „Rechnung bearbeiten“ weiter. Die Spalten:

| Spalte | Inhalt |
|---|---|
| Beleg | Nummer, beim Entwurf „Entwurf 54“ |
| Empfänger | erste Zeile der Anschrift |
| Belegdatum | |
| Fällig | Datum „Zahlbar bis“; dahinter rot „+12 T“ für zwölf Tage über der Frist oder grau „in 7 T“ |
| Brutto | Rechnungsbetrag |
| Offen | was noch zu zahlen ist; ein Strich, wenn nichts offen ist |
| Zahlung | offen, über Frist, bezahlt oder abgerechnet |
| (Symbol) | „Zahlung vermerken“, nur wo etwas offen ist |
| E-Mail | Tag der ersten Mail an den Kunden |
| Dokument | PDF und Archiv |

„Abgerechnet“ in der Spalte Zahlung heißt: Die Rechnung ist in einer
Schlussrechnung aufgegangen, die den Betrag fordert. Die Spalte „E-Mail“
weiß nur von Mails; eine heruntergeladene und per Post verschickte
Rechnung hat dort kein Datum.

Die **Reiter** über der Liste: Alle, Entwürfe, Offen, Über Frist (älteste
Fälligkeit zuerst) und Bezahlt. Die **Filter**: Status, Belegdatum als
Zeitraum, Projekt, Kunde, E-Mail (versendet oder nicht) und Zahlungsstand.

Aktionen für mehrere Rechnungen: Ausgewählte Belege festschreiben,
Rechnung stornieren und neu schreiben, Nachlass gewähren, Mahnung erzeugen
(nächste Stufe), Zahlungseingang vermerken. Nachlass und Zahlung gehen nur
für genau eine Rechnung.

### Anlegen

Eine Rechnung entsteht meist aus einem Auftrag oder Angebot
(„Rechnung erzeugen“) oder aus erfassten Leistungen. Von Hand: in der
Liste „+“, Projekt wählen, Positionen eintragen. Pflicht beim
Festschreiben sind Leistungsdatum und Empfängeranschrift.

### Die Knöpfe

| Knopf | Wo | Wann | Wirkung |
|---|---|---|---|
| Rechnungsakte | vorn | immer | Woraus die Rechnung besteht |
| Versenden | vorn | am Entwurf | Versandseite, schreibt fest, siehe [Versenden](#versenden) |
| PDF anzeigen | vorn | immer | PDF mit E-Rechnung im neuen Reiter |
| Zahlung vermerken | Weitere … | festgeschrieben, etwas offen | Zahlungseingang erfassen |
| Erbrachte Leistungen hinzufügen | Weitere … | Entwurf mit Projekt | Erfasste Stunden und Zukauf übernehmen |
| Leistung aus dem Auftrag | Weitere … | Entwurf einer Schluss- oder Teilschlussrechnung | [Offene Positionen des Auftrags übernehmen](#leistung-aus-auftrag) |
| Regieleistungen hinzufügen | Weitere … | Entwurf mit Projekt, offene Regieleistungen vorhanden | Positionen aus Regieberichten übernehmen |
| Erneut versenden | Weitere … | nach dem Versand | Noch einmal schicken oder herunterladen |
| Mahnung erzeugen | Weitere … | festgeschrieben, etwas offen | Mahnung der nächsten Stufe als Entwurf |
| Nachlass gewähren | Weitere … | festgeschrieben, nicht am Abschlag | Rechnungskorrektur über einen Betrag |
| E-Rechnung neu ausstellen | Weitere … | festgeschrieben | Neue Dateien bei gleicher Nummer, etwa nach Ablehnung durch ein Portal |
| Stornieren und neu schreiben | Weitere … | festgeschrieben, Nachlass vorher storniert, keine Zahlung zugeordnet, als Abschlag in keiner Schlussrechnung abgesetzt | Stornorechnung und neuer Entwurf |
| Lieferschein erzeugen | Weitere … | festgeschrieben, nicht am Abschlag | Lieferschein mit den Positionen ohne Preise |
| Rechnung duplizieren | Weitere … | nicht storniert | Neuer Entwurf mit denselben Positionen |
| Verlauf | Weitere … | immer | Änderungen und Vorgänge |

### Erbrachte Leistungen hinzufügen

Am Rechnungsentwurf eines Projekts öffnet dieser Knopf eine Seite mit
allem, was auf dem Projekt geleistet und noch nicht berechnet ist:
erfasste Stunden und Mengen, nach Leistung gruppiert, und zugekaufte
Leistungen aus Eingangsrechnungen. Haken Sie an, was auf diese Rechnung
soll; die Positionen werden angefügt und die Zeilen gelten danach als
abgerechnet. Positionen eines Auftrags bringen ihren Titel und die
Zuschläge des Auftrags (Nebenkosten) mit, und eine
Auftragsposition steht nur einmal auf der Rechnung: Wer zweimal dazu
übernimmt, erhöht ihre Menge. Mehr dazu im Kapitel Leistung unter
[In Rechnung übernehmen](#in-rechnung-uebernehmen) und
[Zuschläge beim Übernehmen](#zuschlag-uebernehmen).

An Abschlags-, Teilschluss- und Schlussrechnung stehen Fremdleistungen nur
zur Auswahl, wenn sie einer Auftragsposition mit passender Einheit
zugeordnet sind. Die übrigen nennt ein Kasten über der Auswahl; wie Sie
sie zuordnen, steht unter
[Fremdleistungen in Abschlag und Schlussrechnung](#fremdleistung-zuordnen).

### Regieleistungen hinzufügen {#regie-berechnen}

Am Entwurf einer gewöhnlichen Rechnung zeigt dieser Knopf die Positionen aller
versendeten Regieberichte des Projekts, die auf keiner Rechnung stehen. Alle
sind ausgewählt. Liegt im Projekt noch ein Regiebericht mit offenen Positionen
im Entwurf, steht oben in der Rechnung ein Link dorthin.

- **Stundensatz**: gilt für alle Positionen in Stunden. Zur Auswahl stehen die
  eigenen Leistungen des Leistungskatalogs mit der Einheit Std. Gelten
  verschiedene Sätze, übernehmen Sie in mehreren Durchgängen.
- **Preis netto**: je Position in anderen Einheiten. Stammt die Position aus dem
  Artikel eines Lieferanten, steht dessen Verkaufspreis schon im Feld. Ohne
  Eingabe steht die Position mit 0,00 € auf der Rechnung, und die Rechnung
  nennt sie beim Öffnen als „Ohne Preis“, außer bei Menge 0.

Jede Position nennt im Langtext Nummer und Tag des Regieberichts. Ist der
Leistungszeitraum der Rechnung leer, wird er aus den Tagen der Positionen
gesetzt. Wird die Position oder der Entwurf gelöscht, ist die Regieleistung
wieder offen. Nach „Stornieren und neu schreiben“ gehört sie zur Neufassung.

Abschlags-, Teilschluss- und Schlussrechnung haben den Knopf nicht, weil sie den
Auftrag abrechnen.

### Rechnungen zusammenfügen {#rechnungen-zusammenfuegen}

In der Liste der Rechnungen zwei Entwürfe anhaken und die Aktion **Rechnungen
zusammenfügen** wählen. Auf der nächsten Seite wählen Sie, welche Rechnung
erhalten bleibt. Ihre Kopfdaten und Texte bleiben, die Positionen der anderen
kommen mit neuen Nummern dahinter, der Leistungszeitraum umfasst danach beide.
Die andere wird gelöscht. Stunden, Fremdleistungen und Regie bleiben berechnet.

Beide müssen Entwürfe gewöhnlicher Rechnungen an denselben Kunden sein und
denselben Steuerfall haben, ihre Projekte dieselbe Umlage. Ein Zuschlag ohne „Zuschlag auf“ muss in beiden
gleich sein; er steht danach einmal in der Rechnung.

### E-Rechnung neu ausstellen

Lehnt ein Rechnungsportal eine E-Rechnung ab, etwa wegen einer falschen
Leitweg-ID, stellt dieser Knopf sie neu aus: gleiche Nummer, neue Dateien.
Auf der Seite tragen Sie den **Grund** ein (Pflicht) und können
**Käuferreferenz / Leitweg-ID** und **Bestellnummer des Kunden**
berichtigen. Die vorige Fassung bleibt im Reiter „Status“ unter „Frühere
Fassung“ erhalten.

## Rechnungsakte {#rechnungsakte}

Die Rechnungsakte beantwortet: Woraus besteht diese Rechnung, und wo steht
sie? Oben rechts führt **Rechnung bearbeiten** in die Maske.

Im Kopf stehen Nummer, Betreff, der Zustand und der Zahlungsstand als
Marke, dazu Projekt und Kunde mit Verweis auf ihre Akten.

Darunter **der Weg des Belegs**: Angelegt, Festgeschrieben, E-Mail, Im
Archiv, Bezahlt, jeweils mit Datum. Der erste offene Schritt ist
hervorgehoben, dort liegt die Rechnung gerade. Eine stornierte Rechnung
endet bei „Storniert“, eine in der Schlussrechnung aufgegangene bei
„Abgerechnet“.

Die Kennzahlen teilen den Nettobetrag nach Herkunft:

- **Netto**: der Rechnungsbetrag ohne Umsatzsteuer.
- **Aus Erfassungen**: Positionen, an denen erfasste Leistung hängt.
- **Aus Fremdleistungen**: weiterberechneter Zukauf, mit dem Einkaufswert.
- **Ohne Nachweis**: von Hand geschrieben, aus dem Katalog oder Abzüge.

Die Tabelle darunter zeigt je Auftragsposition, was erfasst, was schon
abgerechnet, was auf dieser Rechnung und was noch offen ist.
**Fakturierte Erfassungen** zeigt, wessen Stunden auf der Rechnung stehen.

## Abschlagsrechnungen {#abschlagsrechnung}

Ein Abschlag ist eine Anzahlung auf eine noch nicht vollendete Leistung.

**Anlegen:** am Auftrag „Weitere …“, „Abschlag anlegen“, oder unter
Abschlagsrechnungen „+“, Projekt wählen. Ohne Projekt
geht es nicht, weil die Schlussrechnung die Abschläge darüber findet. Die
Position ist meist ein Betrag, etwa „Abschlagszahlung“, 1 psch, 3.000,00.
Abschläge auf bestimmte Leistungen entstehen mit „Erbrachte Leistungen
hinzufügen“. Statt Leistungsdatum und Zeitraum hat der Abschlag die Felder
**Leistungsstand ab** und **Stichtag**: den Zeitraum, auf den er sich
bezieht, etwa Projektbeginn bis heute. Beide sind Pflicht. Ein
Leistungsdatum hat ein Abschlag nicht.

**Ein Entwurf nach dem anderen.** Liegt im Projekt schon eine Abschlags-,
Teilschluss- oder Schlussrechnung im Entwurf, lässt sich keine weitere
anlegen, auch nicht mit „Stornieren und neu schreiben“ oder „Rechnung
duplizieren“. Die Meldung verweist auf den Entwurf; versenden oder löschen
Sie ihn zuerst. Beim Löschen werden übernommene Stunden und
Fremdleistungen wieder offen.

**Gewöhnliche Rechnungen setzen keine Abschläge ab.** Aus Auftrag oder
Angebot erzeugt, lassen sie sich neben dessen Abschlägen oder dessen
Schlussrechnung nicht festschreiben. Sonst nennt die Versandseite unter „Vor
dem Festschreiben prüfen“ die nicht abgesetzten Abschläge des Projekts und,
wenn an Rechnung, Auftrag oder Abschlag das Projekt fehlt, die des Kunden. An
einer Sammelrechnung ohne Projekt zählen die Projekte der enthaltenen Aufträge
und Leistungen; auch deren Umlage steht dort, wenn sie in der Rechnung fehlt.
Hat das Projekt mehrere laufende Aufträge und nennt der Abschlag keinen,
bleibt es ebenfalls bei diesem Hinweis.

An einer Rechnung aus Auftrag oder Angebot steht dort außerdem, was nicht zum
Auftrag passt: ein anderer Preis je Position, ein nach dem Entwurf geänderter
oder wieder geöffneter Auftrag, ein noch nicht berechneter Nachtrag, eine
zweite Berechnung in anderer Einheit oder einer optionalen Position. Frühere
Rechnungen ohne Bezug zum Auftrag nennt sie mit Betrag; dazu gehören alle, die
Paper-Werk bis Version 0.2.9 aus einem Auftrag erzeugt hat. Fehlt die Umlage
des Projekts oder hat sie einen anderen Satz, steht das ebenfalls dort.

Senken Sie für einen Teilbetrag die Menge, nicht den Preis: Mit der vollen
Menge gilt die Position als ganz berechnet.

Am Abschlag steht dort, wenn mit ihm mehr berechnet ist als beauftragt, wenn
der Auftrag schon schlussgerechnet ist oder wenn eine Leistung nach Zeit oder
Menge einen anderen Preis hat als im Auftrag; die Schlussrechnung rechnet mit
dem Auftragspreis. An jeder Rechnung stehen dort Positionen mit 0,00 € und
rot Positionen, deren Menge nach der Übernahme gesenkt wurde: Die erfassten
Zeilen gelten als berechnet, der Rest fehlt. Enthält eine Rechnung Leistung,
die auch erfasst und noch offen ist, oder ist ihr Auftrag schon
schlussgerechnet, steht das ebenfalls dort, damit sie nicht
ein zweites Mal übernommen wird. In der Liste lassen sich Rechnungen mit
solchen Hinweisen nicht festschreiben, nur über „Versenden“.

Im PDF steht „1. Abschlagsrechnung“, „2. Abschlagsrechnung“ und so
weiter, gezählt je Projekt nach Belegdatum; die Liste zeigt die Zählung in
der Spalte „Abschlag“. Die Neufassung aus „Stornieren und neu schreiben“
trägt die Nummer des stornierten Abschlags. Knöpfe und Versand wie bei jeder
Rechnung.

**Ab dem zweiten Abschlag kumuliert.** Sie tragen nur ein, was seit dem
letzten Abschlag hinzugekommen ist, meist mit „Erbrachte Leistungen
hinzufügen“. Das PDF zeigt dann den gesamten Leistungsstand, je
Auftragsposition eine Zeile, darunter „Bereits berechnete Abschläge“ mit
jedem früheren Abschlag und als Abschlagsbetrag die Differenz. Abgezogen
wird, was die früheren Abschläge gefordert haben, nicht was bezahlt ist; ein
offener Abschlag bleibt offen und wird für sich gemahnt. Unter den
Positionen der Maske steht dieselbe Aufstellung („Kumuliert, wie im PDF“).
Mitgezählt werden nur festgeschriebene, nicht stornierte Abschläge. In einem
Projekt mit Teilabnahme bleibt jeder Abschlag in der einfachen Form.
Mit einer festgeschriebenen Schlussrechnung endet die Reihe der Abschläge,
die sie absetzt. Ein späterer Abschlag im Projekt, etwa zu einem
[Folgeauftrag](#folgeauftrag), zählt sie nicht mit und steht wieder in der
einfachen Form; seine Nummer zählt im Projekt weiter.

**Korrektur eines früheren Abschlags.** Wird die 1. Abschlagsrechnung
storniert und neu geschrieben, nachdem die 2. bereits festgeschrieben ist,
bleibt das PDF der 2. Abschlagsrechnung unverändert: Es zeigt den
Leistungsstand und den Abzug der stornierten 1. Abschlagsrechnung. Ihr
Abschlagsbetrag bleibt gültig. Die Maske der 2. Abschlagsrechnung zeigt
dagegen den aktuellen Stand: ohne Vorgänger, solange die Neufassung Entwurf
ist, danach mit der Neufassung als Vorgänger. Weicht die Neufassung in
Mengen oder Beträgen ab, passt der Leistungsstand im PDF der 2.
Abschlagsrechnung nicht mehr zum aktuellen Stand. Wird auch die 2.
Abschlagsrechnung storniert und neu geschrieben, rechnet ihre Neufassung auf
dem Stand der neuen 1. Abschlagsrechnung und trägt wieder die Nummer 2.

**Gekürzte Zahlung.** Zahlt der Kunde weniger, weil er einen Teil (noch)
nicht anerkennt, tragen Sie beim Vermerken der Zahlung den Betrag unter
**Gekürzt** ein. Dieser Teil wird nicht gemahnt; die Schlussrechnung
fordert ihn.

**Was mit dem Abschlag geschieht:** Die Schlussrechnung setzt ihn ab.
Danach hat der Abschlag nichts mehr offen, und die Zahlung steht auf
„abgerechnet“; was vom Abschlag nicht bezahlt war, fordert die
Schlussrechnung. Die Zahlung lässt sich dann am Abschlag nicht mehr senken,
lösen oder löschen; dafür zuerst die Schlussrechnung stornieren.

### Kürzung zurücknehmen {#kuerzung-zuruecknehmen}

Erkennt der Kunde den gekürzten Teil später an und zahlt ihn, etwa
zusammen mit dem nächsten Abschlag, gehört die Zahlung auf den gekürzten
Abschlag:

1. Öffnen Sie die Zahlung mit der Kürzung. Setzen Sie in der Zeile des
   Abschlags **Gekürzt** auf 0 und tragen Sie in die **Notiz** daneben
   ein, was geschehen ist, etwa „Kürzung 3.033,61 € zurückgenommen,
   bezahlt mit Zahlung vom 28.09.2026“. Der Abschlag hat den Betrag
   danach wieder offen.
2. Ordnen Sie an der neuen Zahlung den Betrag diesem Abschlag zu, den
   Rest wie gewohnt dem neuen Abschlag.

Die Notiz ist der einzige Nachweis der früheren Kürzung; der Verlauf der
Zahlung zeigt nur, dass das Feld geändert wurde. Ist die Schlussrechnung
schon festgeschrieben, ordnen Sie die Zahlung ihr zu.

Hat eine Zahlung einen Rest und ist beim selben Kunden ein Abschlag
gekürzt, der noch in keiner Schlussrechnung steht, nennt die Maske der
Zahlung diesen Abschlag.

## Umlage und Sicherheitseinbehalt {#einbehalt}

Manche Auftraggeber ziehen von jeder Rechnung eine **Umlage** ab, etwa
einen Anteil an ihrer Versicherung, und behalten von jedem Abschlag einen
**Sicherheitseinbehalt** ein. Beides steht in der Maske des Projekts in
je einem Kasten und gilt für alle Rechnungen des Projekts.

**Umlage**: Bezeichnung, wie sie auf der Rechnung steht, Prozent und
Basis.

- **Netto**: Die Umlage ist eine Zeile der Rechnung, ein Zuschlag mit
  negativem Satz auf alle Leistungen, etwa „Anteil Versicherung -1,1 % auf
  5.589,90“. Sie steht vor der Umsatzsteuer und mindert sie. Die Zeile
  entsteht mit „Erbrachte Leistungen hinzufügen“ und in der
  Schlussrechnung, außer der Beleg hat schon einen anderen Zuschlag mit
  negativem Satz auf alle Leistungen. Als Umlage zählt nur eine Zeile mit
  der Bezeichnung aus dem Projekt. Fehlt sie in einem Entwurf mit
  Leistungen, steht oben in der Maske „Keine Zeile …“. Dann legen Sie
  einen Zuschlag mit dieser Bezeichnung, dem negativen Satz und leerem
  „Zuschlag auf“ an oder benennen die vorhandene Zeile um.

  **Leistungen mit verschiedenen Steuersätzen:** Dann entsteht keine Zeile
  von selbst, weil sie nur einen Satz haben kann. Legen Sie je Steuersatz
  eine an, alle mit der Bezeichnung aus dem Projekt. Beispiel, Umlage 2 %:

  | Zeile | Zuschlag auf | Steuersatz | Betrag |
  |---|---|---|---|
  | 10 Bau, 10.000,00 | | 19 % | |
  | 20 Pflanzen, 10.000,00 | | 7 % | |
  | 91 Umlage -2 % | 10 | 19 % | -200,00 |
  | 92 Umlage -2 % | 20 | 7 % | -200,00 |

  Mehrere Positionen stehen mit Komma: „10, 30“.
- **Brutto**: Der Satz wird vom Bruttobetrag gerechnet und nach der
  Umsatzsteuer abgezogen.

**Sicherheitseinbehalt**: auf Wunsch eine Obergrenze in Prozent der
Auftragssumme, Prozent je Abschlag und Basis netto oder brutto. Die
Auftragssumme ist die Summe der festgeschriebenen Aufträge des Projekts
einschließlich Nachträgen. Der Einbehalt gilt nur für Abschläge und wird
immer nach der Umsatzsteuer abgezogen. Grundlage netto ist der Betrag vor
einer Umlage vom Netto.

Gerechnet wird über alle festgeschriebenen Abschläge des Projekts:
Satz mal Summe aller Abschläge bis einschließlich diesem, höchstens die
Obergrenze, abzüglich dessen, was frühere Abschläge schon einbehalten
haben. Ist die Obergrenze erreicht, behält der Abschlag nur den Rest ein,
danach 0,00. Ein neuer Nachtrag hebt die Obergrenze. Schlussgerechnete
Aufträge zählen dafür nicht mehr.

Beispiel mit 10 % vom Netto bis 5 % von 10.000,00 Auftragssumme, drei
Abschläge über je 3.000,00: 300,00, dann 200,00, dann 0,00.

**PDF und Maske** zeigen unter dem Bruttobetrag je Abzug eine Zeile mit
Rechenweg, etwa „abzgl. Sicherheitseinbehalt 10 % aus 5.589,90 netto“,
und darunter den Zahlbetrag. Die Beträge werden im Entwurf bei jedem
Sichern neu gerechnet und mit dem Festschreiben fest. Offene Posten,
Mahnung und Versandtext rechnen mit dem Zahlbetrag. In der E-Rechnung
bleibt der Rechnungsbetrag das Brutto; Abzüge und Zahlbetrag stehen in
den Zahlungsbedingungen.

**In der Schlussrechnung** wird nichts einbehalten. Abgesetzt wird von
jedem Abschlag nur, was bezahlt ist (siehe
[Schlussrechnungen](#schlussrechnung)). Der Einbehalt und eine Umlage vom
Brutto sind nicht bezahlt und erscheinen deshalb in der Zeile des
Abschlags als „gestellt …, bezahlt …“; die Schlussrechnung fordert sie mit
Umsatzsteuer zurück. Eine Umlage vom Brutto zieht die Schlussrechnung auf
die volle Leistung ab.

**Einbehalt auf die Schlussrechnung.** Behält der Kunde von der
Schlussrechnung einen vereinbarten Betrag ein, etwa für Mängelansprüche bis
zum Ende der Gewährleistung, tragen Sie ihn beim Vermerken der Zahlung unter
**Einbehalten** ein, das Ende der Frist laut Vertrag unter **Einbehalten
bis**. Die Felder gibt es nur an Schluss- und Teilschlussrechnungen. Der
Betrag wird nicht gemahnt und bleibt Forderung. Behält der Kunde alles ein,
ist der Betrag der Zahlung 0. Projekt- und Kundenakte zeigen ihn unter „Einbehalten“, alle zusammen die Seite
[Einbehalte](#einbehalte). Ein späterer Nachlass mindert ihn.

## Einbehalte {#einbehalte}

Die Seite zeigt alle einbehaltenen Beträge, brutto. Oben stehen drei Summen:

- **Frei**: an Schlussrechnungen, Frist abgelaufen, noch nicht ausgezahlt.
- **Laufend**: an Schlussrechnungen, die Frist läuft noch oder ist nicht
  eingetragen.
- **Mit der Schlussrechnung**: Sicherheitseinbehalt der Abschläge. Ihn
  fordert die Schlussrechnung des Projekts.

Darunter stehen die Einbehalte an Schlussrechnungen, die früheste Frist
zuerst. Die Zahl neben „Einbehalte“ in der Seitenleiste zählt die, bei denen
etwas zu tun ist: Die Frist fehlt oder ist abgelaufen.

**Frist eintragen:**

1. „Datum eintragen“ öffnet den Zahlungseingang, mit dem der Kunde die
   Rechnung bezahlt hat.
2. Ganz unten, unter „Zuordnung Rechnungen“, steht die Zeile der Rechnung.
   Dort in der Spalte **Einbehalten bis** das Ende der Frist laut Vertrag
   eintragen. Alle anderen Felder bleiben, wie sie sind.
3. „Sichern“.

Ist die Frist
abgelaufen, steht der Einbehalt auch auf der [Startseite](#startseite).

**Kunden anschreiben** öffnet die Versandmaske der Rechnung mit einem Text,
der Betrag, Frist und Konto nennt. Der Text ist vor dem Versenden änderbar.

**Auszahlung vermerken** erfasst die Zahlung und mindert den Einbehalt um den
Betrag. Zahlt der Kunde weniger, bleibt der Rest einbehalten. Dasselbe gilt,
wenn eine Bürgschaft den Einbehalt ablöst. An der Rechnung steht der Punkt
unter „Weitere …“.

## Schlussrechnungen {#schlussrechnung}

Die Schlussrechnung führt die volle Leistung auf und setzt die gestellten
Abschläge ab.

**Entstehen** kann sie aus einer Gesamtabnahme („Rechnung erzeugen“ an
der Abnahme). Dann übernimmt sie Leistungsdatum und Zeitraum aus der
Abnahme, die Leistung aus den Abschlägen und setzt die Abschläge gleich
ab. Die Titel des Auftrags kommen mit, damit die Zwischensummen stehen,
ebenso seine Zuschläge (Nebenkosten), einmal auf die volle Leistung
(siehe [Zuschläge beim Übernehmen](#zuschlag-uebernehmen)).
Was in keinem Abschlag stand, holen Sie mit
[Leistung aus dem Auftrag](#leistung-aus-auftrag) oder „Erbrachte Leistungen
hinzufügen“ dazu. Nach einem pauschalen Abschlag („Abschlagszahlung“, 1 psch)
ist das die ganze Leistung. Von Hand angelegt (Liste, „+“) fehlen die Abzüge, bis
Sie **Abschläge absetzen** klicken.

**Die Abzüge** stehen unter den Positionen in einem eigenen Block, je
Abschlag eine Zeile, wie im PDF, und lassen sich dort nicht bearbeiten.
In der E-Rechnung stehen sie als Summe und einzeln mit ihrer Steuer in den
Anmerkungen.
Abgesetzt wird jeder festgeschriebene, nicht stornierte Abschlag des
Projekts, genau einmal. Abgesetzt wird aber nur, was bezahlt ist: Ein
Abschlag über 50.000 €, auf den 40.000 € gezahlt sind, mindert die
Schlussrechnung um 40.000 €; die fehlenden 10.000 € fordert die
Schlussrechnung.

**Abschläge absetzen** (vorn, nur am Entwurf) fügt hinzu, was noch fehlt,
und gleicht ab, was sich bei den Zahlungen geändert hat. Sie können den
Knopf beliebig oft klicken. Geht nach dem Absetzen noch eine Zahlung auf
einen Abschlag ein, verlangt das Festschreiben, den Knopf erneut zu
klicken. Fehlt ein gestellter Abschlag, lässt sich die Schlussrechnung nicht
festschreiben.

### Leistung aus dem Auftrag {#leistung-aus-auftrag}

Der Punkt steht unter „Weitere …“ am Entwurf der Schluss- und
Teilschlussrechnung. Enthält der Entwurf noch keine Leistung, führt auch der
Hinweis oben dorthin. Die Seite zeigt die Positionen des Auftrags und
seiner Nachträge, die noch nicht ganz berechnet sind, bei der
Teilschlussrechnung nur die der Teilabnahme.

1. Leistungen anhaken. „Alle auswählen“ lässt optionale Positionen aus.
2. Unter **Menge** eintragen, was noch dazukommt. Vorbelegt ist, was vom
   Auftrag noch offen ist.
3. „Übernehmen“.

Von Hand angelegte Schlussrechnungen brauchen vorher „Abschläge absetzen“, der
Auftrag muss festgeschrieben sein.

**Berechnet** zählt frühere Rechnungen und diesen Entwurf, Abschläge nicht.
Preis, Steuersatz, Titel und Zuschläge kommen aus dem Auftrag. Steht die
Position schon in der Rechnung, erhöht sich ihre Menge.

Unter der Bezeichnung steht, wenn eine Leistung

- **erfasst und nicht berechnet** ist: Übernehmen Sie sie mit „Erbrachte
  Leistungen hinzufügen“, sonst bleiben die Stunden offen. Das Mengenfeld ist
  dann leer,
- schon in dieser oder einer anderen Rechnung steht: unter derselben
  Bezeichnung ohne Bezug zum Auftrag, in einer anderen Einheit oder in einem
  Entwurf. „Berechnet“ zählt sie nicht.

Eine Position aus einem Abschlag, dessen Teilabnahme noch keine Rechnung hat,
fehlt in der Auswahl. Sie gehört in die Teilschlussrechnung.

Positionen, die Sie von Hand in die Rechnung eintragen, haben keinen Bezug
zum Auftrag. Die Prüfung vor dem Festschreiben zählt deren Leistung als
Fehlbetrag.

### Prüfung vor dem Festschreiben {#schlusspruefung}

Beim **Versenden** steht über der Nachricht der Rechenweg: die Leistung, je
Abschlag gestellt, bezahlt und hier abgesetzt, und der Rechnungsbetrag.

**Lässt sich so nicht festschreiben** erscheint, wenn sich die Beträge
widersprechen:

- Ein gestellter Abschlag ist nicht abgesetzt, oder auf einen abgesetzten
  ist inzwischen eine Zahlung eingegangen. **Abschläge absetzen** auf der
  Seite behebt beides.
- Im Projekt liegt noch ein Abschlag im Entwurf.
- Ein Auftrag des Projekts ist wieder geöffnet, oder ein Nachtrag ist noch
  Entwurf. Schreiben Sie ihn zuerst fest. Das gilt auch für
  Abschlagsrechnungen, weil sonst Auftragssumme und Obergrenze des
  Einbehalts fehlen.
- Eine Teilabnahme des Auftrags hat noch keine Rechnung, auch wenn sie nur
  eine optionale Position enthält. Rechnen Sie sie
  zuerst ab, oder löschen Sie sie, wenn sie nicht gebraucht wird.
- Die Teilschlussrechnung rechnet die letzte offene Leistung des Projekts ab,
  aber ein Abschlag ohne Auftragsposition bliebe übrig. Löschen Sie den
  Entwurf und stellen Sie die Teilabnahme auf „Gesamtabnahme“ um. Die
  Schlussrechnung daraus setzt alle Abschläge ab. Gehört die Leistung zu
  einem Nachtrag, der nach der Schlussrechnung dazukam, machen Sie ihn zum
  [Folgeauftrag](#folgeauftrag).
- Eine Teilschlussrechnung betrifft einen Auftrag, der schon schlussgerechnet
  ist. Löschen Sie den Entwurf. Fehlte in der Schlussrechnung eine Leistung,
  berechnen Sie sie mit einer gewöhnlichen Rechnung.
- Ein Abschlag ist doppelt abgesetzt.
- Die Rechnung enthält keine Leistung, etwa weil alle Abschläge pauschal
  waren. Übernehmen Sie sie mit „Leistung aus dem Auftrag“ oder „Erbrachte
  Leistungen hinzufügen“. Ist schon alles abgerechnet, gleichen Sie ein
  Guthaben des Kunden mit „Nachlass gewähren“ an der letzten Rechnung aus.
- Leistung minus bezahlte Abschläge ergibt einen anderen Betrag als die
  Rechnung. Paper-Werk rechnet dafür ein zweites Mal, ausgehend von den
  Zahlungen.

**Vor dem Festschreiben prüfen** nennt, was Absicht sein kann: Leistung und
Zuschläge über dem Auftrag, Stunden und Mengen, die von den erfassten
abweichen, erfasste Stunden, Fremdleistungen und Regie ohne Rechnung, nicht voll bezahlte Abschläge, Abschläge eines anderen
Auftrags und Aufträge, die nach dem ersten Abschlag wieder geöffnet wurden.

Was ohne Bezug zum Auftrag berechnet ist, kann Paper-Werk nicht zuordnen und
nennt es deshalb:

- frühere Rechnungen mit von Hand eingetragenen Positionen, etwa einer
  „Anzahlung laut Vertrag“ als gewöhnliche Rechnung, mit dem Betrag. Er geht
  nicht von selbst ab,
- Pauschalen aus Abschlägen, deren Bezeichnung nach einer Leistung klingt
  („Kamindurchbruch“) und die in dieser Rechnung fehlt. „Abschlagszahlung“
  gilt als Zahlung, „2. Rate“ oder „30 %“ nur in einem Abschlag ohne
  Positionen des Auftrags.

**Weniger als in Abschlägen berechnet**: Ein Abschlag hat eine Position zu
einem höheren Preis berechnet, als im Auftrag steht. Die Rechnung rechnet mit
dem Preis des Auftrags.

Rot steht dort zuerst:

- **zu wenig berechnet**: Es ist mehr erfasst als berechnet, etwa weil die
  Menge in einem Abschlag gesenkt wurde. Die erfassten Zeilen gelten dort als
  berechnet. Erhöhen Sie die Menge in der Schlussrechnung.
- **Guthaben des Kunden**: Die Abschläge waren höher als die Leistung, der
  Rechnungsbetrag ist negativ. PDF und Mailtext nennen dann ein Guthaben, das
  Sie erstatten, statt um Überweisung zu bitten.
- **wird abgezogen und steht nicht in dieser Rechnung**: Der Abschlag nennt eine
  Position des Auftrags, etwa eine optionale, ohne Bezug zu ihr.
- **rechnet auf Leistungen mit anderem Steuersatz**: Ein Zuschlag oder Nachlass
  mit 19 % gilt auch für Leistungen mit 7 %, die Steuer stimmt dann nicht.
  Legen Sie je Steuersatz eine Zeile an. Der Hinweis steht an jeder Rechnung.
- **Umsatzsteuer, im Auftrag**: Eine Position hat einen anderen Steuersatz als
  im Auftrag, etwa weil er dort nach dem Anlegen der Rechnung geändert wurde.
  Eine neue Zeile ist mit 19 % vorbelegt, auch wenn der Auftrag nur 7 % hat.
  Der Hinweis steht an jeder Rechnung.
- **hat den Steuerfall**: Ein abgesetzter Abschlag ging ohne Umsatzsteuer
  hinaus, etwa nach § 13b UStG, diese Rechnung weist sie aus.

Haben Sie einen Abschlag in einer gewöhnlichen Rechnung als Position mit Minus
und seiner Rechnungsnummer abgezogen („abzüglich RE-2026-0004“), setzt die
Schlussrechnung ihn nicht noch einmal ab.

Ist inzwischen Geld eingegangen, vermerken Sie erst die Zahlung, dann
„Abschläge absetzen“, dann versenden.

**Bestätigung.** Festgeschrieben wird erst, wenn Sie den Rechnungsbetrag
bestätigen (den Zahlbetrag nach Abzug einer Umlage vom Brutto), bei „Mehr als
beauftragt“ auch das. Fehlt etwas, das Auftrag und Abschläge erwarten lassen,
bestätigen Sie auch den **Fehlbetrag**, oder Sie holen das Fehlende mit
„Leistung aus dem Auftrag übernehmen“ in die Rechnung. Die Seite nennt, woraus
der Fehlbetrag besteht:

- je Auftragsposition, was zum Auftrag fehlt oder zu der Menge, die
  Abschläge schon berechnet haben, auch bei optionalen Positionen, samt den
  Zuschlägen darauf; steht die Position in einem anderen Entwurf, nennt die
  Seite ihn; in einer Teilschlussrechnung auch abgenommene optionale
  Positionen,
- Leistungen ohne Auftragsposition aus Abschlägen, etwa Stunden zum
  Katalogpreis, die hier fehlen oder kleiner sind; verglichen wird je
  Bezeichnung und Einheit,
- ebenso Pauschalen, etwa „Zusätzliche Anfahrt“, wenn ihr Abschlag auch
  Positionen des Auftrags enthält oder die Bezeichnung hier schon steht;
  tragen Sie sie mit derselben Bezeichnung ein. Bezeichnungen wie
  „Abschlagszahlung“ gelten als Zahlung,
- Zuschläge und Umlage, wenn sie niedriger sind als nach den Aufträgen oder
  den abgesetzten Abschlägen. Jeder Zuschlag rechnet auf die Leistungen seines Auftrags; prüfen Sie „Zuschlag
  auf“.

Verglichen wird netto, bei der Teilschlussrechnung mit der Teilleistung, bei
der Schlussrechnung ohne Abnahme mit allen Aufträgen des Projekts. Der
bestätigte Betrag und die angezeigten Hinweise stehen danach im Reiter
„Status“ unter „Prüfung vor dem Festschreiben“.

In der Liste lässt sich eine Schlussrechnung nicht festschreiben, nur über
„Versenden“. Für Teilschlussrechnungen gilt dasselbe.

Schlussrechnungen lassen sich nicht duplizieren.

### Zeithonorar mit Obergrenze {#obergrenze}

Eine vereinbarte Obergrenze für ein Zeithonorar, etwa „nach Aufwand,
höchstens 10.500,00 € netto“, hat kein eigenes Feld. Liegen die
erfassten Stunden darüber, legen Sie in der Schlussrechnung eine Position
an: Bezeichnung „Obergrenze Zeithonorar“, Menge 1, Einzelpreis die
Differenz mit Minus, etwa −642,00 €. Zuschläge ohne Angabe bei „Zuschlag
auf“, etwa Nebenkosten, rechnen dann auf den gekappten Betrag. Beim
Versenden bestätigen Sie die Überschreitung der beauftragten Stunden.

## Teilschlussrechnungen {#teilschlussrechnung}

Eine Teilschlussrechnung rechnet eine abgenommene Teilleistung ab. Sie
entsteht nur aus einer Teilabnahme („Rechnung erzeugen“ an der Abnahme);
die Liste hat deshalb kein „+“.

Sie übernimmt die Positionen der Teilabnahme mit ihrer offenen Menge und
dem Preis aus dem Auftrag, optionale Positionen und Mehrmengen, soweit
Abschläge sie berechnet haben, Zeitraum und Leistungsdatum aus der Abnahme,
und setzt die Abschläge ab, die zu diesen Positionen gehören, samt den
Zuschlägen darauf, etwa Nebenkosten. Abschläge ohne Bezug zu einer Position
bleiben für die Schlussrechnung. Sonst wird sie bedient wie eine
Schlussrechnung.

### Abschlag über mehrere Leistungen {#abschlag-mehrere-leistungen}

Enthält ein Abschlag neben der abgenommenen Teilleistung weitere
Leistungen, setzt die Teilschlussrechnung nur den Teil für die Teilleistung
ab. Der übrige Teil bleibt am Abschlag offen. Spätere Zahlungen auf den
Abschlag zählen für diesen Teil.

Ist der Abschlag nur teilweise bezahlt, wird die Zahlung im Verhältnis der
Beträge auf die Leistungen verteilt. Beispiel: Ein Abschlag über 9.000 €
enthält 5.000 € für das Dach und 4.000 € für die Fassade, bezahlt sind
3.000 €. Für das Dach zählen 1.666,67 €, für die Fassade 1.333,33 €.

**Der Kunde zahlt nur eine der Leistungen.** Dann den Abschlag trennen,
bevor die Teilschlussrechnung entsteht:

1. Ist die Zahlung schon zugeordnet, die Zuordnung in der Zahlung löschen
   (siehe [Storno einer bezahlten Rechnung](#storno-bezahlt)).
2. Am Abschlag „Weitere …“, **Stornieren und neu schreiben** klicken. In der
   Neufassung die Positionen der anderen Leistungen löschen, dann versenden.
3. Für die anderen Leistungen einen eigenen Abschlag anlegen und versenden.
4. Die Zahlung dem Abschlag zuordnen, für den sie bestimmt ist.

Ist die Teilschlussrechnung schon gestellt, verteilen Sie eine neue Zahlung
auf Teilschlussrechnung und Abschlag (siehe [Zahlungseingänge](#zahlung)).

## Zahlungseingänge {#zahlung}

### Zahlung an einer Rechnung vermerken

Der übliche Weg: an der Rechnung „Weitere …“, **Zahlung vermerken**, oder
in der Rechnungsliste das Symbol in der Zeile. Die Seite nennt Brutto,
bisher Gezahltes und den offenen Betrag. Die Felder:

- **Eingegangen am**: das Datum vom Kontoauszug, nicht das der Erfassung.
  Es entscheidet, ob die Rechnung als überfällig galt.
- **Betrag**: was tatsächlich geflossen ist; vorbelegt mit dem offenen
  Betrag.
- **Skonto**: nur, wenn der Kunde Skonto abgezogen hat; der Betrag in
  Euro, nicht der Prozentsatz.
- **Gekürzt**: nur an Abschlagsrechnungen, siehe dort.
- **Einbehalten** und **Einbehalten bis**: nur an Schluss- und
  Teilschlussrechnungen, siehe
  [Einbehalt auf die Schlussrechnung](#einbehalt).
- **Art**: Überweisung, Lastschrift, Bar, Karte oder Verrechnung.
- **Verwendungszweck**: wie auf dem Auszug; leer bedeutet die
  Rechnungsnummer.

Danach meldet Paper-Werk, ob die Rechnung ausgeglichen ist oder was offen
bleibt. Alle Zahlungen auf eine Rechnung stehen in ihrem Reiter
„Zahlungen“.

Eine zweite Zahlung mit gleichem Datum und Betrag nimmt die Seite nicht an.
Hat der Kunde wirklich zweimal gezahlt, erfassen Sie sie unter
„Zahlungseingänge“.

### Die Liste Zahlungseingänge

Hier stehen alle Geldeingänge, auch solche, die mehrere Rechnungen
bezahlen. Die Spalten: Datum, Zahler, Betrag, Verteilt, Erstattet, Rest
und Art. Der Filter „Verteilung“ zeigt Zahlungen, die noch nicht ganz oder gar nicht
zugeordnet sind, also Geld auf dem Konto, das zu keiner Rechnung gehört.

**Eine Sammelüberweisung** über mehrere Rechnungen erfassen Sie hier mit
„+“:

- oben **Zahlungsdatum** (Wertstellung laut Auszug), **Betrag**,
  **Zahlungsart** und **Erstattet**, siehe unten,
- unter „Zuordnung Kunde“ den **Kunden**, den **Namen laut Auszug**,
  **Verwendungszweck**, **Referenz** (eindeutige Kennung aus dem
  Kontoauszug) und eine **Notiz**,
- unter „Zuordnung Rechnungen“ je Rechnung eine Zeile mit **Beleg**,
  **Betrag**, **Skonto**, **Gekürzt**, **Einbehalten**, **Einbehalten
  bis** und **Notiz**. Zur Wahl stehen nur Rechnungen, auf denen etwas
  offen ist.

Was nach dem Verteilen übrig bleibt, zeigt die Spalte „Rest“.

### Erstattung {#erstattung}

Gehört ein Teil der Zahlung zu keiner Rechnung, etwa bei einer
Überzahlung, einer doppelten Überweisung oder einer Zahlung auf eine
stornierte Rechnung, und überweisen Sie ihn zurück: In der Zahlung den
Betrag unter **Erstattet** eintragen, Datum und Grund in die **Notiz**.
Der Rest sinkt um den erstatteten Betrag; ist er 0, erscheint die
Zahlung nicht mehr im Filter „Verteilung“. Rechnungen und offene Posten
ändern sich nicht.

Zugeordnet und erstattet zusammen dürfen den Betrag der Zahlung nicht
übersteigen.

## Mahnungen {#mahnung}

Eine Mahnung ist ein Brief zu einer überfälligen Rechnung, kein
Steuerbeleg.

**Entstehen** kann sie nur aus der Rechnung: „Weitere …“, **Mahnung
erzeugen**, oder in der Rechnungsliste die Aktion „Mahnung erzeugen
(nächste Stufe)“; die Liste der Mahnungen hat kein „+“. Gemahnt wird
erst nach der Fälligkeit und nur, solange etwas offen ist.

Die Stufe ergibt sich aus den bisherigen Mahnungen zur Rechnung:

| Stufe | Überschrift |
|---|---|
| 1 | Zahlungserinnerung |
| 2 | Mahnung |
| 3 | Letzte Mahnung |

Die Mahnung entsteht als Entwurf mit dem offenen Betrag als Forderung,
der Mahngebühr der Stufe (aus Stammdaten, Eigene Firma), dem Text der
Stufe und einer Frist von sieben Tagen.

**Die Maske:** oben die gemahnte Rechnung und die **Mahnstufe**. Ändern
Sie die Stufe, kommen beim Sichern Text und Gebühr der neuen Stufe mit,
solange Sie beide nicht von Hand geändert haben. Darunter Empfänger,
**Frist (Tage)** mit dem Datum „Zahlbar bis“ und dem offenen
Gesamtbetrag, die Texte über und unter der Aufstellung und die
Aufstellung selbst mit „Offene Forderung“ und „Betrag“.

Versendet wird wie jeder Beleg. Beim Festschreiben prüft Paper-Werk, ob
die Rechnung inzwischen bezahlt ist oder sich der offene Betrag geändert
hat; dann ist die Mahnung zu löschen und neu zu erzeugen. Geht die Zahlung
nach dem Festschreiben ein, lässt sich die Mahnung nicht mehr versenden und
auf der Versandseite nicht mehr herunterladen.
Die Zeile mit dem Rechnungsbetrag muss die Rechnungsnummer nennen, der
übrige Text ist frei.

Hat der Kunde Zahlungen, die nicht ganz zugeordnet sind, nennt die Meldung
sie beim Erzeugen der Mahnung und auf der Versandseite.

Der Filter „Mahnstufe“ in der Liste zeigt etwa alle letzten Mahnungen.

## Stornorechnungen {#stornorechnung}

Eine festgeschriebene Rechnung lässt sich nicht mehr ändern. Nicht jeder
Fehler braucht ein Storno: Ist nur der Betrag zu hoch, genügt ein
[Nachlass](#rechnungskorrektur); ist er zu niedrig, stellen Sie den Rest
mit einer weiteren Rechnung. Ein Storno ist nötig bei formalen Fehlern,
etwa falschem Empfänger, falschem Steuersatz oder falschem
Leistungsdatum.

Ist die Rechnung falsch, klicken Sie an ihr „Weitere …“, **Stornieren und neu schreiben**
(rot). Nach der Rückfrage geschieht dreierlei:

1. Eine **Stornorechnung** mit denselben Positionen und negativen
   Beträgen entsteht und wird sofort festgeschrieben, mit eigener
   RE-Nummer.
2. Die ursprüngliche Rechnung wird **storniert**; sie bleibt im Bestand.
3. Eine **Neufassung** derselben Art (auch Abschlag oder Schlussrechnung)
   liegt als Entwurf bereit.

Die Meldung verweist auf beide neuen Belege. Versenden Sie die
Stornorechnung an den Kunden, dann die berichtigte Neufassung.

Stornorechnungen entstehen nur so; ihre Liste hat kein „+“. Wird eine
Schlussrechnung storniert, sind ihre Abschläge wieder frei und werden von
der Neufassung abgesetzt.

Hat die Rechnung schon einen festgeschriebenen Nachlass, stornieren Sie
zuerst den Nachlass, dann die Rechnung, siehe
[Nachlass stornieren](#nachlass-stornieren).

### Storno einer bezahlten Rechnung {#storno-bezahlt}

Solange der Rechnung eine Zahlung zugeordnet ist, lässt sie sich nicht
stornieren. Dann:

1. Öffnen Sie unter Zahlungen die Zahlung und löschen Sie unter
   „Zuordnung Rechnungen“ die Zeile mit dieser Rechnung. Die Zahlung
   bleibt; ihr Betrag steht danach als Rest und erscheint im Filter
   „Noch nicht ganz verteilt“.
2. Stornieren und neu schreiben wie oben, Neufassung versenden.
3. Ordnen Sie den Rest der Zahlung der Neufassung zu oder erstatten Sie
   ihn. Skonto oder Kürzung der alten Zeile tragen Sie dabei neu ein.

Das PDF der Neufassung nennt den vollen Betrag ohne die angerechnete
Zahlung. Offen ist nach der Zuordnung der Rest. Zur Erstattung siehe
[Erstattung](#erstattung).

Zuordnungen auf eine schon stornierte Rechnung aus älteren Ständen zeigt
die Zahlung mit der stornierten Rechnung an. Sie lassen sich nur löschen.

## Rechnungskorrekturen {#rechnungskorrektur}

Für einen nachträglichen Nachlass, bei dem die Rechnung bestehen bleibt,
etwa wegen einer Mängelrüge: an der Rechnung „Weitere …“, **Nachlass
gewähren**. Die Seite nennt den Rechnungsbetrag und was davon noch offen
ist, und sie fragt:

- **Nachlass netto**: als positiver Betrag; das Vorzeichen setzt
  Paper-Werk.
- **Grund**: erscheint als Positionstext auf dem Beleg.
- **Steuersatz**: der Satz der ursprünglichen Leistung.

Es entsteht eine **Rechnungskorrektur** als Entwurf mit Bezug auf die
Rechnung und dem Text „Zu unserer Rechnung … schreiben wir Ihnen gut“.
Prüfen und versenden Sie sie wie eine Rechnung.

### Was der Nachlass bewirkt

Die ursprüngliche Rechnung bleibt, wie sie ist: Sie ist festgeschrieben
und beim Kunden. Was der Kunde noch schuldet, rechnet Paper-Werk aus
Rechnungsbetrag, Zahlungen und Nachlässen. Sobald die Korrektur
festgeschrieben ist, gilt:

- Der **offene Betrag** der Rechnung sinkt um den Nachlass (brutto). Das
  sehen Sie in der Liste, auf der Startseite, im Controlling und im
  Reiter „Zahlungen“ der Rechnung, der den Nachlass eigens nennt.
- Eine **Zahlung** lässt sich nur noch über den geminderten Betrag
  vermerken.
- **Gemahnt** wird nur der geminderte Rest. Die Mahnung führt den
  Nachlass in ihrer Forderungszeile auf, damit der Kunde den Betrag
  nachvollziehen kann. Ist nach dem Nachlass nichts mehr offen, gibt es
  keine Mahnung. Liegt schon ein Mahnentwurf über den alten Betrag vor,
  lässt er sich nicht mehr versenden; löschen Sie ihn und erzeugen Sie
  ihn neu.

Solange die Korrektur ein Entwurf ist, ändert sich nichts: Den Entwurf
hat der Kunde noch nicht.

### Grenzen

- **Nicht über den Rechnungsbetrag hinaus.** Alle Nachlässe zusammen
  dürfen den Bruttobetrag der Rechnung nicht übersteigen. Paper-Werk
  prüft das beim Anlegen und noch einmal beim Festschreiben, falls der
  Entwurf geändert wurde.
- **Mehr als offen ist.** Hat der Kunde schon (fast) alles bezahlt, ist
  der überschießende Teil ein Guthaben des Kunden. Paper-Werk weist
  darauf hin. Überweisen Sie ihn zurück, senken Sie an der Zahlung die
  Zuordnung zu dieser Rechnung um den Betrag und tragen Sie ihn unter
  „Erstattet“ ein, siehe [Erstattung](#erstattung).
- **Nur Steuersätze der Rechnung.** Zur Wahl stehen die Sätze, die in der
  Rechnung vorkommen.
- **Einer nach dem anderen.** Liegt zu der Rechnung schon ein Nachlass im
  Entwurf, schreiben Sie ihn zuerst fest oder löschen ihn.
- **Kein Nachlass auf einen Abschlag.** Den Abschlag rechnet die
  Schlussrechnung ab. Erkennt der Kunde einen Teil des Abschlags nicht
  an, tragen Sie beim Zahlungseingang den Betrag unter **Gekürzt** ein
  (siehe [Abschlagsrechnungen](#abschlagsrechnung)); die Schlussrechnung
  fordert ihn dann neu.
- **Erst den Nachlass stornieren, dann die Rechnung.** Ein Storno hebt
  die ganze Rechnung auf; bliebe der Nachlass stehen, bekäme der Kunde
  ihn doppelt gutgeschrieben. Deshalb lässt sich eine Rechnung mit
  festgeschriebenem Nachlass erst stornieren, wenn der Nachlass storniert
  ist, siehe unten. Ein Nachlass, der noch Entwurf ist, sperrt nicht;
  nach dem Storno der Rechnung lässt er sich aber nicht mehr
  festschreiben und ist zu löschen.

### Nachlass stornieren {#nachlass-stornieren}

Der seltene Fall: Eine Rechnung mit Nachlass ist falsch und muss
storniert werden. Dann:

1. Öffnen Sie die Rechnungskorrektur und klicken „Weitere …“, **Nachlass
   stornieren**. Es entsteht eine festgeschriebene Stornorechnung, die
   den Nachlass aufhebt; die Rechnungskorrektur steht danach auf
   „Storniert“, und die Rechnung fordert wieder den vollen Betrag.
2. Stornieren Sie dann die Rechnung wie gewohnt mit **Stornieren und
   neu schreiben**.
3. Schicken Sie dem Kunden **beide** Stornos, das des Nachlasses und das
   der Rechnung, dann die Neufassung.

Warum beide: Der Kunde hat den Nachlass bekommen und gebucht. Ein Storno,
das er nicht erhält, ändert nur Ihre Bücher, nicht seine; am Ende passten
Ihre Umsatzsteuer und seine Vorsteuer nicht mehr zusammen. Je Beleg ein
eigenes Storno sorgt außerdem dafür, dass der Steuerberater jeden Beleg
genau einem Gegenbeleg zuordnen kann. Nur wenn der Nachlass nie
hinausgegangen ist, bleibt sein Storno bei Ihnen.

Das Storno eines Nachlasses erhöht die Forderung wieder. Als E-Rechnung
geht es deshalb als korrigierte Rechnung hinaus, nicht als Gutschrift.

Rechnungskorrekturen entstehen nur so; ihre Liste hat kein „+“.
