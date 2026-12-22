# Übersicht

Die Seiten unter „Übersicht“ zeigen die Lage des Betriebs. Sie fassen
zusammen, was in den Belegen und in der Erfassung steht. Die Beträge sieht
nur, wer das Recht für das Controlling hat; alle anderen sehen eine
Startseite ohne Zahlen. Die Nachkalkulation sieht, wer Kalkulationen sehen
darf.

## Startseite {#startseite}

Die Startseite ist der Blick am Morgen: Was steht an, wie steht es?

### Zu erledigen

Oben steht eine Liste dessen, was eine Handlung verlangt, das Dringendste
zuerst. Jeder Eintrag sagt, was los ist, nennt den Betrag oder die Zahl
und führt mit einem Knopf dorthin, wo es erledigt wird:

| Eintrag | Bedeutung | Knopf |
|---|---|---|
| Rechnungen über der Frist, je Rechnungsart | Fällig und nicht bezahlt; genannt wird die älteste | Mahnen oder Zahlung vermerken |
| Einbehalt frei | Die Frist eines Einbehalts an einer Schlussrechnung ist abgelaufen | Auszahlung anfordern |
| Leistung liegt länger als 90 Tage | Erfasste Stunden oder zugekaufte Leistung, die auf keiner Rechnung steht | Abrechnen |
| Regie ohne Rechnung | Die Leistung eines Regieberichts liegt 28 Tage oder länger zurück und ist weder berechnet noch ausgenommen | Abrechnen |
| Projekt über dem Auftrag | Geleistet wurde mehr als beauftragt | Zur Projektakte |
| Kostensatz fehlt | Stunden einer Person ohne Kostensatz; das Ergebnis ist dann unvollständig | Kostensätze pflegen |
| Angebot ohne Antwort | Ein Angebot ist seit 14 Tagen ohne Auftrag und ohne eingetragenes Ergebnis, oder seine Wiedervorlage ist erreicht | Nachfassen |
| Rechnungsentwurf liegt | Ein Rechnungsentwurf ist älter als drei Tage | Fertigstellen |

Liegt nichts an, steht dort: „Nichts liegt an“.

### Die Kennzahlen

Darunter fünf Karten. Unter dem Betrag steht eine kurze Erläuterung, der
ganze Satz erscheint, wenn Sie mit der Maus darauf zeigen. Was rot
markiert ist, verlangt Aufmerksamkeit.

- **Fakturiert im laufenden Jahr**: Rechnungsbeträge netto im
  Kalenderjahr, ohne Entwürfe, Stornos abgezogen.
- **Offener Auftragsbestand**: was beauftragt, aber noch nicht berechnet
  ist.
- **Nicht abgerechnete Leistung**: erbrachte Leistung ohne Rechnung; rot,
  wenn ein Teil älter als 90 Tage ist.
- **Ergebnis laufender Projekte**: Leistungswert minus Kosten; rot, wenn
  Kostensätze fehlen und die Zahl deshalb unvollständig ist.
- **Offene Forderungen**: was Kunden noch zahlen müssen, davon über der
  Frist.

### Verlauf und Projektstatus

**Fakturierte Beträge in den letzten 12 Monaten** zeigt je Monat, was
berechnet wurde. Die Balken decken die letzten zwölf Monate ab, die Karte
oben das Kalenderjahr; die beiden Zahlen sind deshalb verschieden.

**Projektstatus** listet die zehn Projekte mit dem größten offenen
Auftragsbestand: Beauftragt, Fakturiert, Offen, Nicht abgerechnet,
Ergebnis und den Fortschritt als Balken. Ein Klick auf das Projekt öffnet
seine Akte. Alle Projekte stehen unter Projekte.

## Controlling {#controlling}

Das Controlling ist der Blick am Monatsende. Es fragt nicht nach dem
Stand, sondern nach der Richtung. Die Seite beantwortet fünf Fragen, je in
einem Block:

- **Wohin geht es?** „Auftragseingang und Umsatz“ stellt je Monat gegenüber,
  was neu beauftragt und was berechnet wurde. Kommt dauerhaft weniger
  herein, als abgearbeitet wird, schrumpft der Bestand.
- **Welches Projekt kippt?** „Projekte und Ausschöpfung“ zeigt die
  laufenden Projekte als Blasen: waagerecht, wie viel des Auftrags
  ausgeschöpft ist, senkrecht die Marge, die Größe ist der Leistungswert.
  Was rechts unten liegt, ist viel gearbeitet und wenig verdient. Zeigen
  Sie mit der Maus auf eine Blase, erscheint das Projekt. „Projekte im
  Einzelnen“ zeigt dieselben Projekte als Tabelle.
- **Was bringt die Stunde?** „Deckungsbeiträge“ führt vom Leistungswert
  über eigene Arbeit und Zukauf zum Ergebnis, über alle laufenden
  Projekte. Gemeinkosten (Miete, Geräte, Verwaltung) sind nicht enthalten.
- **Wo bleibt Geld liegen?** „Verrechnungsdauer“ zeigt, wie lange
  erbrachte eigene Leistung ohne Rechnung liegt, und wie viel davon älter
  als 90 Tage ist. Zugekauftes zählt hier nicht mit.
- **Woran hängen wir?** „Top Auftraggeber“ zeigt den Umsatz je Kunde im
  laufenden Jahr. Trägt ein Kunde über 30 %, ist er markiert: Sein Ausfall
  wäre nicht durch Sparen aufzufangen.

Wer zusätzlich die Kostensätze sehen darf, findet unten die
**Zeitaufteilung**: je Person, wie sich die erfasste Zeit auf
„Abgerechnet“, „Erbracht, noch offen“, „Auf Pauschalen und Mengen“ und
„Nicht abrechenbar“ verteilt. „Abgerechnet“ und „Erbracht, noch offen“
zählen nur Zeit auf Positionen in Std. Der Prozentwert ist der verkaufbare
Anteil, also alles außer „Nicht abrechenbar“.

## Nachkalkulation {#nachkalkulation}

Die Nachkalkulation zeigt, wie viel Zeit eine Leistung je Einheit gebraucht
hat, etwa 0,4 Std je m² Dachdämmung. Grundlage sind Aufträge in
abgeschlossenen Projekten und die Zeiten, die auf ihre Positionen erfasst
sind. Positionen, die in Std abgerechnet werden, sind nicht enthalten.

Positionen mit gleicher Bezeichnung und gleicher Einheit stehen in einer
Zeile, die Leistung mit den meisten Stunden oben:

- **Menge**: die abgerechnete Menge, ohne Rechnung die beauftragte.
- **Zeit**: alle erfassten Stunden, auch die nicht abrechenbaren.
- **Gebraucht**: Zeit durch Menge, über alle Aufträge zusammen.
- **Kalkuliert**: die Stunden aus der
  [Kalkulation](#positionskalkulation) der Position, je Einheit. Ohne
  Kalkulation oder ohne Löhne in Std steht ein Strich.
- **Abweichung**: gebrauchte gegen kalkulierte Zeit in Prozent, nur aus den
  kalkulierten Aufträgen. Rot heißt: mehr gebraucht als kalkuliert.

Unter der Leistung stehen die letzten fünf Aufträge mit ihrem Zeitbedarf.
Ein Klick öffnet die Auftragsakte. „12 Monate“ und „3 Jahre“ grenzen nach
dem Datum des Auftrags ein. Auf dem Handy fehlen die Spalten Aufträge und
Zeit.
