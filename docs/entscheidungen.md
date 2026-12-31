# Entscheidungen

Entwurfsentscheidungen mit Begründung, nach Bereich geordnet. Kommentare im
Code verweisen hierher, wenn das Warum nicht in einen Satz passt. Die
Rechenregeln selbst stehen im [Rechenregister](rechenregister.md) (`R-xxx`).

## Grundsätze

- **Die Oberfläche ist der Django-Admin mit Unfold.** Die Anwender sind die
  Beschäftigten eines Betriebs, also der Personenkreis, für den der Admin
  gedacht ist. Rechte je Modell, Listen mit Filter und Suche, Formulare,
  Inlines und das Änderungsprotokoll kommen damit ohne eigenen Code; eigene
  Seiten (Akten, Controlling, Versand) hängen als Admin-Views darin. Der
  Preis: Wo der Admin an Grenzen stößt, überschreiben Templates Teile von
  Unfold (`templates/unfold/`), und ein Unfold-Update kann sie brechen. Die
  Browsertests in `tests/test_browser_*.py` decken die betroffenen Masken
  ab.
- **Stammdaten werden in den Beleg kopiert**, nicht verknüpft: Anschrift,
  Preis, Steuersatz, Texte. Fremdschlüssel dienen nur der Navigation, damit
  ein festgeschriebener Beleg sich nicht mit den Stammdaten ändert
  (`faktura/models/beleg.py`).
- **Einheiten sind UN/ECE-Codes** (Recommendation 20 und 21), gespeichert
  als Text an Katalog-, Beleg- und Fremdleistungsposition wie der
  Steuersatz (`faktura/models/einheit.py`). Die Tabelle `Einheit` enthält
  die vollständige Codeliste der KoSIT und liefert Anzeigetext,
  Erfassungsart und den Schalter „Zur Auswahl“. Der Code geht unverändert
  in BT-130 der E-Rechnung und kommt so aus eingelesenen E-Rechnungen; ein
  Vergleich von Einheiten ist ein Vergleich von Codes. Die Erfassungsart
  hängt an der Einheit, damit sie sichtbar ist und für jede Position mit
  derselben Einheit gleich gilt. Verworfen: Einheit als Freitext mit
  Erkennung über Schreibweisen, weil jede Auswertung eine eigene Tabelle
  von Schreibweisen brauchte und Unbekanntes still als Stück in die
  E-Rechnung ging; ein Feld `art` an der Position, weil es nur bei Auswahl
  aus dem Katalog gesetzt und in keiner Maske angezeigt wurde; ein
  Fremdschlüssel auf `Einheit`, weil Stammdaten in den Beleg kopiert
  werden. Schreibweisen werden nur noch beim Import aus Tabellen erkannt
  (`einheit.code_zum_text`). Gebräuchliche Einheiten haben ab Werk eine
  Anzeige, stehen aber nicht zur Auswahl. Verworfen: die Codeliste auf
  gebräuchliche Codes kürzen, weil eine eingehende E-Rechnung jeden Code
  tragen darf.
- **Die Anschrift eines neuen Belegs folgt der Belegart**: Angebot und Auftrag
  die Postanschrift, ebenso der Regiebericht, Lieferschein die Lieferanschrift, sonst die
  Rechnungsanschrift (`services.VERWENDUNG_JE_BELEGART`). Umwandeln kopiert
  den Empfänger unverändert; bei Abweichung vom Kontakt erscheint ein Hinweis,
  ersetzt wird nur auf Klick (`services.anschrift_uebernehmen`), weil ein
  automatischer Austausch am Beleg nicht erkennbar wäre. Verworfen: Auswahl
  der Anschrift in der Belegmaske, um die Maske nicht zu erweitern.
- **Der Lieferschein hat keine Preise**, auch nicht in der Datenbank:
  `einzelpreis` und `steuersatz` sind an seinen Positionen leer
  (`Belegposition.ohne_preis_nach_belegart`). Verworfen: 0,00 und 0 %
  speichern, weil 0,00 ein Preis ist und in Folgebelege kopiert würde. Er
  entsteht aus Angebot, Auftrag oder Rechnung; eine Rechnung entsteht nicht
  aus ihm, sondern aus dem Auftrag (`services.UMWANDLUNGEN`).
- **Der Regiebericht ist eine eigene Belegart ohne Preise**
  (`BelegTyp.REGIEBERICHT`). Er weist Leistungen auf Stundenlohn mit Stunden
  und Material nach; seine Positionen sind `Belegposition` mit dem Datum der
  Leistung in `leistung_von` und `leistung_bis`. Im Entwurf darf die Menge
  fehlen, weil Materialangaben von der Baustelle nicht immer eindeutig sind;
  gespeichert wird sie als 0 mit dem Kennzeichen `menge_fehlt`, das
  Festschreiben verlangt sie (`BelegTyp.mit_offener_menge`). Eine eingetragene
  0 ist eine Angabe, etwa bei mehreren Tätigkeiten mit einer gemeinsamen
  Stundenzahl; sie wird auch in die Rechnung übernommen. Verworfen: `menge`
  nullable, weil jede Berechnung über Positionen den leeren Wert behandeln
  müsste.
- **Regie wird je Position berechnet** (`services.regie`). Die Regieposition
  zeigt mit `regie_berechnet_in` auf die Rechnungsposition (`SET_NULL`, wie
  `Erfassungszeile.abgerechnet_in`); „teilweise berechnet“ ergibt sich daraus
  und wird nicht gespeichert. `nicht_berechnen` nimmt eine Position aus und ist
  nach dem Festschreiben änderbar, weil es nicht im PDF steht. Übernommen wird
  nur in die gewöhnliche Rechnung: Abschlags- und Schlussrechnung rechnen den
  Auftrag ab, und ein Nachlass auf alle Leistungen des Auftrags beträfe sonst
  auch die Regie. Verworfen: Übernahme nur ganzer Regieberichte, weil
  Kleinmaterial oder strittige Positionen den ganzen Bericht blockierten.
- **Rechnungen zusammenfügen verschiebt Positionen** (`services.zusammenfuegen`),
  weil Stunden, Fremdleistungen und Regie auf die Rechnungsposition verweisen und
  so berechnet bleiben. Nur Entwürfe gewöhnlicher Rechnungen desselben Kunden.
  Ein Zuschlag auf alle Leistungen muss in beiden gleich sein, sonst änderte sich
  sein Betrag. Verworfen: einzelne Positionen aus einer anderen Rechnung wählen.
- **Die Belegnummer entsteht beim Festschreiben**, ein Entwurf hat keine. Sie
  kommt aus einem lückenlosen Nummernkreis (`django-sequences`, in der
  Transaktion des Festschreibens) (`services.naechste_belegnummer`).
- **Angebote und Aufträge mit Nummer lassen sich löschen**, wieder geöffnet und
  solange sie nicht versendet sind und nichts auf sie verweist. Lückenlos muss
  nur der Nummernkreis der Rechnungen sein; die Nummer wird nicht neu
  vergeben. Verworfen: ein Zustand „storniert“ für Aufträge, weil ein
  versehentlich angelegter weiter in jeder Liste stünde
  (`Beleg.loeschsperre`).
- **Kernfunktionen hängen an keiner Einstellung.** Versenden, Festschreiben
  und das Erzeugen des Belegdokuments lassen sich nicht abschalten, damit sich
  Test- und Betriebskonfiguration darin nicht unterscheiden. Tests ersetzen
  `_dokument_ablegen`, außer mit dem Marker `mit_pdf` (`conftest.py`,
  `services.festschreiben`).
- **Kaufmännische Rundung an einer Stelle** (`ROUND_HALF_UP`): je Position
  gerundet, Steuer je Satz (`core/rechnen.py`, `services.belegsummen`).
- **Keine gespeicherten Summen am Beleg.** Abfragen über viele Belege rechnen
  in der Datenbank mit derselben Regel (R-173) und werden in Tests gegen den
  Einzelweg geprüft. Parallele Abfragen in PostgreSQL sind abgeschaltet
  (`max_parallel_workers_per_gather=0`); Messungen im
  [Prüfprotokoll Lasttest](pruefprotokoll-lasttest-2026-10.md)
  (`services.bruttosummen`, `DATABASES` in `paperwerk/settings/base.py`).

## Belegarten und Nummernkreise

- Rechnung, Stornorechnung und Rechnungskorrektur teilen einen Nummernkreis
  (`services.NUMMERNKREIS`).
- Die Mahnung hat ein Zahlungsziel, obwohl sie kein Steuerbeleg ist
  (`mit_zahlungsziel`). Mengen von Belegarten werden in `BelegTyp` aufgezählt,
  nicht auseinander abgeleitet.
- Die Texte der Mahnstufen stehen nur in `MAHNTEXT`, nicht zusätzlich in der
  Vorlage.
- Die Belegart heißt „Auftrag“, nicht „Auftragsbestätigung“: benannt ist der
  Vorgang, nicht das Schreiben (`BelegTyp.AUFTRAG`).
- Abschlags- und Schlussrechnung sind eine Rechnungsart (Feld `Rechnungsart`),
  kein eigener Belegtyp. Eigene Menüeinträge entstehen über Proxy-Modelle.
- Abschläge werden je Projekt gezählt, nicht je Auftrag
  (`Beleg.abschlagsnummer`).
- Die Neufassung eines stornierten Abschlags (`rechnung_korrigieren`) trägt
  dessen Nummer und steht in der kumulierten Sicht an dessen Stelle
  (`Beleg.abschlagsreihe`), damit spätere Abschläge ihre Nummer behalten.
  Verworfen: stornierte Abschläge nicht mitzählen, weil dann festgeschriebene
  spätere Abschläge nachträglich eine andere Nummer bekämen. Verworfen: eine
  manuell änderbare Nummer, weil der Vorschlagswert dieselbe Regel braucht
  und Eingabefehler erst beim Kunden auffallen.
- Festschreiben behält ein im Entwurf gesetztes Belegdatum
  (`services.beleg_festschreiben`).
- **Wiedereröffnen** führt Angebot, Auftrag und Regiebericht zurück in den
  Entwurf; die Nummer bleibt, einen dritten Zustand gibt es nicht. Der
  Regiebericht auch, wenn er schon berechnet ist, weil die Rechnung Kopien
  seiner Positionen enthält. Eine berechnete Position lässt sich dann
  ändern, aber nicht löschen, weil sie neu angelegt noch einmal berechnet
  würde. Lieferscheine lassen sich nicht wiedereröffnen.
  Die Änderung steht in `geaendert_am` und
  `geaendert_von` (`BelegTyp.entsperrbar`, `services.beleg_wiedereroeffnen`).
  PDF und XML werden vom Beleg gelöst, damit „PDF anzeigen“ den Entwurf
  zeigt; das Festschreiben erzeugt sie neu.
- Der Auftrag bekommt beim Festschreiben kein Dokument und wird nicht
  archiviert (`BelegTyp.mit_dokument`).

## Versand und E-Rechnung

- **Eine Datei je Beleg:** XRechnung als XML, alles andere als PDF, bei
  Rechnungen mit ZUGFeRD. Es gibt keine Auswahl von Anhängen; Mail und
  Download liefern dieselbe Datei. Einzelheiten in
  [e-rechnung.md](e-rechnung.md) (`services.versandformat`).
- Der Zustellweg „XRechnung“ des Kunden bestimmt beim Festschreiben das
  XML-Profil (`Zustellweg`, `facturx.ist_xrechnung`).
- Eine E-Rechnung lässt sich mit derselben Nummer neu ausstellen; die alte
  Fassung bleibt als `Belegfassung` erhalten
  (`services.erechnung_neu_ausstellen`).
- Der Dokumenttyp (BT-3) ist je Rechnungsart einstellbar, Vorgabe 380;
  Stornorechnung und Rechnungskorrektur haben 381, das Storno einer
  Rechnungskorrektur 384 (`ERECHNUNG_TYPCODE`, `facturx.typcode`).
- Storno und Rechnungskorrektur verweisen im XML auf ihren Vorgänger (BG-3:
  BT-25 Nummer, BT-26 Datum), weil die Berichtigung spezifisch und eindeutig
  auf den berichtigten Beleg verweisen muss (§ 31 Abs. 5 UStDV) und bei
  XRechnung das XML das Original ist. Die Neufassung nach einem Storno hat
  kein BG-3; sie ist eine neue Rechnung.
- Der erste Versand wird in `versendet_am` und `versendet_an` gespeichert und
  nie überschrieben. Weitere Versendungen stehen im Verlauf (`LogEntry`),
  ohne eigene Tabelle (`Beleg.versendet_am`).
- Spalte und Schritt heißen „E-Mail“: Datum der ersten Mail, sonst leer. Einen
  Zustand „nicht versendet“ gibt es nicht, weil per Post oder Portal
  verschickte Belege im System nicht erfasst werden; die E-Mail erscheint
  deshalb nie als nächster Schritt (`RechnungAdmin.versandstand`,
  `rechnungsakte.belegweg`).

## Steuer

- **Steuersätze** sind eine Tabelle (`faktura/models/steuersatz.py`), damit
  ein Betrieb einen geänderten Satz zum Stichtag selbst einträgt, statt auf ein
  Update zu warten. Das Risiko eines falsch eingetragenen Satzes liegt damit
  beim Betrieb.
  - Einen Gültigkeitszeitraum gibt es nicht; der Anwender wählt den Satz.
    Gesenkte Sätze wie 16 % und 5 % bleiben wählbar.
  - Positionen speichern den Wert (`'19.00'`), keinen Fremdschlüssel.
  - Ein Satz ist nach dem Anlegen unveränderlich und lässt sich nicht löschen;
    abgelöst wird er über „Wählbar“. 0 % ist die Konstante `STEUERFREI` und
    nicht abwählbar.
  - Die Grundausstattung legt ein `post_migrate`-Handler an, damit auch
    `flush` sie wiederherstellt.
  - Das Modellfeld hat keine `choices`, weil die Systemprüfung aufrufbare
    `choices` vor der Migration auswertet (`forms.steuersatz_auswahl_eingrenzen`).
- Der **Steuerfall** (§ 13b UStG, innergemeinschaftlich, Drittland) ersetzt
  das frühere Häkchen „§ 13b“, das keine Wirkung hatte (`faktura/steuerfall.py`).
- Das **steuerliche Leistungsdatum** (BT-72) ist ein eigenes Feld am Beleg,
  vorbelegt und nie ohne Rückfrage überschrieben. Abschlagsrechnungen haben
  keines (`Beleg.steuerliches_leistungsdatum`).

## Abschläge, Teilleistungen, Schlussrechnung

- Der Leistungsfall ist der Auftrag. Eine Teilleistung ist eine Teilabnahme
  aus ganzen Auftragspositionen (`faktura/models/abnahme.py`).
- Eine Teilschlussrechnung entsteht nur aus einer Teilabnahme, nie von Hand.
- Schluss- und Teilschlussrechnung setzen die gestellten Abschläge selbst ab,
  jede Abschlagsposition genau einmal, im XML als BT-113. Einen Schalter für
  „vereinnahmt“ gibt es nicht (`faktura/services/abschlaege.py`).
- Mehr abzurechnen als beauftragt ist erlaubt, beim Festschreiben aber erst
  nach Hinweis und Bestätigung (`services.mengenueberschreitungen`).
- Je Projekt gibt es höchstens einen Entwurf einer Abschlags-, Teilschluss-
  oder Schlussrechnung (`services.pruefe_nacheinander`), weil ein Abschlag, der
  erst nach dem Anlegen der Schlussrechnung gestellt wird, dort nicht abgesetzt
  wäre. Je Projekt und nicht je Auftrag, weil der Auftrag nur an den Positionen
  steht und dort fehlen kann. Beim Festschreiben prüft
  `services.abschlaege.pruefe_abschlaege_abgesetzt` erneut, für Entwürfe aus dem
  Bestand. Verworfen: beim Festschreiben selbst absetzen, weil sich der Betrag
  dann nach der Durchsicht noch änderte.
- Schluss- und Teilschlussrechnung durchlaufen vor dem Festschreiben eine
  Prüfung mit Sperren, Hinweisen und Bestätigung des Betrags
  (`faktura/services/schlusspruefung.py`), auch über die API. Widersprechen sich
  Beträge, gibt es kein „trotzdem“: Eine nicht gestellte Rechnung ist der
  kleinere Schaden. Die Gegenprobe rechnet von den Zahlungen aus und verwendet
  nichts aus `abschlaege.py`. Verworfen: eine Bestätigung je Hinweis, weil sie
  dann durchgeklickt werden; ein Hinweis auf jeden Entwurf im Projekt, weil er
  meist ohne Anlass käme. Der Fehlbetrag zum Auftrag hat eine eigene
  Bestätigung, weil die Gegenprobe eine zu niedrig angesetzte Leistung nicht
  erkennt.
- Ob jeder Abschlag abgesetzt und jede Leistung enthalten ist, prüft
  `faktura/services/vollstaendigkeit.py` mit eigenen Abfragen, nicht mit der
  Auswahl aus `abschlaege.py`. Abschlags-, Teilschluss- und Schlussrechnung
  gibt es deshalb nur mit Projekt und nur gegen festgeschriebene Aufträge.
- Was eine Schlussrechnung abrechnet, bestimmt
  `services.abschlaege.schlussrechnung_zu` über Abnahme, Projekt und Zeitpunkt
  statt über die offene Menge, weil von Hand eingetragene Positionen keine
  Auftragsposition haben. Rechnung aus dem Auftrag und Teilschlussrechnung sind
  danach gesperrt; ein später angelegter Nachtrag oder Auftrag bleibt frei.
- Eine gewöhnliche Rechnung neben offenen Abschlägen ist gesperrt, wenn Auftrag
  und Abschlag sicher zusammengehören, sonst nennt ein Hinweis die Abschläge
  (`services.rechnungshinweise`): Bei mehreren laufenden Aufträgen steht nicht
  fest, wohin ein Abschlag ohne Auftragsposition gehört.
- Ein Zuschlag rechnet nur auf die Leistungen seines Auftrags. Enthält eine
  Rechnung andere (Nachtrag, Regie, ohne Auftragsposition), stehen die Nummern
  der eigenen in „Zuschlag auf“ (`services.zuschlaege.bezug_auf`). Leer bleibt
  das Feld, wenn der Zuschlag für alle Leistungen der Rechnung gilt.
  Verworfen: ein Verweis des Zuschlags auf den Auftrag, weil Maske, PDF und
  JavaScript über die Nummer rechnen.
- Abschlagsrechnungen ab der zweiten sind kumuliert: Leistungsstand abzüglich
  der gestellten Abschläge. Kumuliert wird nur bei der Ausgabe, gespeichert
  bleibt der Zuwachs, damit Schlussrechnung und offene Posten unverändert
  rechnen. PDF und XML enthalten dieselben Zeilen, weil der Bildteil keine
  abweichende Leistungsbeschreibung enthalten darf (Abschn. 14.4 Abs. 4a
  UStAE). Abgezogen wird das Gestellte, nicht das Bezahlte, weil sonst ein
  offener Abschlag in zwei Rechnungen gefordert würde. In Projekten mit
  Teilabnahme bleibt der Abschlag einfach (`faktura/services/kumuliert.py`).
  Verworfen: der kumulierte Stand als gespeicherte Positionen mit Abzügen der
  Vorgänger, weil eine Abzugszeile den Vorgänger abrechnen würde.
- Abschlags-, Teilschluss- und Schlussrechnung nehmen Fremdleistungen nur zum
  Preis einer Auftragsposition mit passender Einheit auf
  (`Rechnungsart.gegen_auftrag`, `services.grund_ohne_auftragspreis`), weil
  sie gegen den Auftrag abrechnen und der Einkaufspreis dort kein
  vereinbarter Preis ist. Die gewöhnliche Rechnung übernimmt weiter zum
  Einkaufspreis, für Abrechnungen ohne Auftrag. Geprüft wird in
  `in_rechnung_uebernehmen`, damit Auswahl an der Rechnung und Listenaktion
  dieselbe Regel haben. Die Auswahl nennt die übrigen; zugeordnet wird in
  der Liste der Fremdleistungen (Seitenleiste „Leistung“, Filter
  „Zuordnung“) mit den vorhandenen Sammelaktionen. Verworfen: die
  Fremdleistung beim Übernehmen automatisch einer Position zuzuordnen, weil
  die Wahl der Position den Verkaufspreis bestimmt; eine Zuordnung direkt in
  der Auswahl, weil sie die Sammelaktionen der Liste nachbauen würde.

## Rechnungskorrektur und Nachlass

Eine festgeschriebene Rechnungskorrektur (Nachlass, § 17 UStG) mindert den
offenen Betrag ihrer Rechnung (R-182). Die Rechnung selbst bleibt
unverändert, der offene Betrag ist abgeleitet. Der Bezug läuft über
`vorgaenger`, das nur die Aktion „Nachlass gewähren“ setzt. Ein Entwurf
mindert nichts.

- Alle Nachlässe einer Rechnung zusammen sind höchstens ihr Bruttobetrag,
  geprüft beim Anlegen und beim Festschreiben. Mehr als den offenen Betrag
  nachzulassen ist erlaubt, mit Hinweis auf das entstehende Guthaben; die
  Erstattung bildet die Anwendung nicht ab.
- Eine Rechnung lässt sich erst stornieren, wenn ihre festgeschriebenen
  Nachlässe storniert sind, weil sonst doppelt gutgeschrieben würde.
- „Nachlass stornieren“ an der Korrektur erzeugt ein eigenes Storno ohne
  Neufassung, mit positiven Beträgen, als E-Rechnung mit Typcode 384
  (korrigierte Rechnung), weil es die Korrektur berichtigt; BG-3 nennt die
  Korrektur, wie BR-DE-26 es bei 384 verlangt. Mit 381 kehrte das XML die
  Beträge um.
- Jeder Beleg bekommt seinen eigenen Gegenbeleg, kein Sammelstorno über
  Rechnung und Nachlass. Ob ein Storno zwei Belege aufheben darf, ist nicht
  belegt (UStAE 14.11 verlangt nur einen „spezifischen und eindeutigen“
  Bezug), und in der Buchhaltung gleicht ein Storno genau einen offenen
  Posten aus.
- Beide Stornos gehen an den Kunden, weil sonst Umsatzsteuer des Verkäufers
  und Vorsteuer des Kunden um die Steuer des Nachlasses auseinanderlaufen
  (§ 31 Abs. 5 UStDV: Die Berichtigung wirkt mit Zugang beim Empfänger).
- Ein Nachlassentwurf auf einer stornierten Rechnung lässt sich nicht
  festschreiben.
- Abschlagsrechnungen bekommen keinen Nachlass; dort gilt die Kürzung bei der
  Zahlung.

Die Begründung für Anwender steht in der Hilfe, Kapitel 06
„Rechnungskorrekturen“. Code: `services.nachlaesse`,
`festschreiben.pruefe_rechnungskorrektur`, `rechnung_korrigieren`,
`nachlass_stornieren`, `facturx.typcode`; Tests in `faktura/tests/test_nachlass.py`.

## Positionen

- Die Positionsnummer ist Text. Sortiert wird über einen Schlüssel mit
  aufgefüllten Ziffernfolgen, damit `9` vor `10` und `01.01.0010` vor
  `01.02.0010` steht, in Python wie in SQL (`faktura/positionsnummer.py`,
  `Belegposition.sortierung`).
- Optionale Positionen („optional“, im Bauwesen auch Eventualposition) gibt es
  nur an Angebot und Auftrag. Aus den Summen genommen werden sie an genau zwei
  Stellen, `_summen` und `POSITIONSNETTO` (R-178). Sie zählen nie als „mehr
  als beauftragt“ (`Belegposition.optional`, `services/summen.py`).
- Eine Rechnung mit Positionen aus einem Auftrag bekommt dessen Titel, deren
  Nummer Präfix einer ihrer Positionsnummern ist, soweit sie die Nummer noch
  nicht hat (`services.titel_ergaenzen`; Übernahme erbrachter Leistung,
  `abschlaege_absetzen`, damit auch `rechnung_aus_abnahme`). Die
  Zwischensumme ergibt sich daraus über `titelsummen`. Texte werden nicht
  übernommen, weil sie meist Vorbemerkungen des Auftrags sind und eine Regel,
  welcher Text zu welcher Rechnung gehört, Sonderfälle bräuchte.
- Die Übernahme erbrachter Leistung kumuliert je Auftragsposition: Hat der
  Entwurf schon eine Leistungsposition zu ihr mit gleicher Einheit, gleichem
  Preis und Satz, wird deren Menge erhöht und der Zeitraum erweitert
  (`faktura/services/anlegen.anfuegen_oder_kumulieren`), wie die
  Schlussrechnung je Auftragsposition zusammenfasst (R-179). Sonst stünde
  eine zweite Position mit fortlaufender Nummer auf der Rechnung, die nicht im
  Auftrag steht. Gerundet wird je Übernahme. Verworfen: das zweite Übernehmen
  zu sperren, weil Leistung laufend dazukommt; die Menge aus allen Zeilen
  neu zu berechnen, weil eine von Hand geänderte Menge dann überschrieben
  würde.
- Die Gestaltung der Belegmaske und des PDFs ist in
  [belegansicht.md](belegansicht.md) festgelegt.

## Stammdaten und Zahlungen

- Ein **Kontakt** hat Rollen: Kunde, Lieferant, Partner, Interessent, auch
  mehrere zugleich. Das frühere Modell `Lieferant` ist darin aufgegangen. Die
  Felder `kunde` an Beleg, Projekt und Zahlung bleiben, weil sie die Rolle
  benennen. Dazu das Feld „Eigene Kundennummer“: die Nummer, unter der der
  Kontakt den eigenen Betrieb führt (`faktura/models/stammdaten.py`).
- Adressen, Ansprechpartner und Kontaktwege sind eigene Tabellen.
  `kontakt.strasse` und die übrigen Adressfelder lesen aus der
  Standardadresse.
- Der Vorschlag für Kunden- und Projektnummer im Formular liest nur den
  Bestand und verbraucht keine Nummer (`stammdaten.*_vorschlag`).
- Kopf- und Fußtext sind eine gemeinsame Verwendung „Belegtext“ der
  Textbausteine (`TextbausteinVerwendung`).
- Zahlungseingänge sind `Zahlung` und `Zahlungszuordnung` (n:m). Skonto trägt
  der Anwender ein, automatisch ausgebucht wird nichts
  (`faktura/models/zahlung.py`).
- Der Einbehalt an einer Schlussrechnung trägt das Ende seiner Frist
  (`Zahlungszuordnung.einbehalten_bis`). Danach erscheint er unter „Zu
  erledigen“ und auf der Seite „Einbehalte“ (`auswertung/einbehalte.py`),
  bleibt aber getrennt von den offenen Forderungen, weil deren Fälligkeit aus
  dem Rechnungsdatum folgt und der Einbehalt sonst als seit Jahren überfällig
  gälte. Das Datum trägt der Anwender ein; die Zwischenseite nennt dazu das
  Datum der Abnahme. Verworfen: die Frist aus Abnahme und Vertragsart
  berechnen, weil Dauer und Beginn im Vertrag stehen. Der Brief an den Kunden
  ist die Versandmaske der Rechnung mit eigenem Text. Verworfen: eine eigene
  Belegart, weil das Schreiben keine neue Forderung begründet.

## Offene Angebote

- Ob ein Angebot angenommen ist, folgt aus dem Auftrag oder der Rechnung, die
  daraus entsteht. Eingetragen wird nur, was sich daraus nicht ergibt: Absage
  mit Grund, Wiedervorlage, Notiz (`Angebotsverfolgung`). Die eigene Tabelle
  hält den festgeschriebenen Beleg unverändert. Verworfen: ein Statusfeld am
  Angebot, weil es dem Folgebeleg widersprechen kann.
- Ohne Eintrag gilt ein Angebot nach 180 Tagen als nicht beauftragt
  (`services.angebote`). Sonst wüchse die Liste mit jedem Angebot, auf das
  niemand antwortet, und die Trefferquote stiege mit fehlender Pflege.
- 14 Tage bis zum Nachfassen und 180 Tage bis zum Ablauf sind festgelegt. Für
  das einzelne Angebot gibt es die Wiedervorlage.
- Die Trefferquote steht nach Anzahl und nach Betrag nebeneinander, weil viele
  kleine Aufträge die eine Zahl heben und die andere nicht.

## Leistungskatalog

- Eigene Leistungen und Artikel der Lieferanten stehen in einer Tabelle
  (`faktura/models/katalog.py`); ein Artikel hat einen `lieferant`. Verworfen:
  eine eigene Artikeltabelle, weil Katalogsuche, Erfassung und Belege dann
  zwei Quellen mit denselben Feldern hätten.
- Schlüssel eines Artikels sind Lieferant, Artikelnummer und
  Verpackungseinheit. Die Verpackungseinheit gehört dazu, weil Lieferanten
  dieselbe Nummer je Packungsgröße mit eigenem Preis führen. Ein Preis je
  Stück würde dort auf Cent gerundet und den Aufschlag verfälschen.
- `einzelpreis` ist ein `GeneratedField` (R-199): manueller VK, sonst
  Einkaufspreis plus Aufschlag. PostgreSQL berechnet ihn, damit er nach
  `bulk_create` und `update()` stimmt und sortierbar ist. Verworfen:
  Berechnung in `save()`, weil der Import ohne `save()` schreibt; Neuberechnung
  des manuellen VK beim Import, weil sie gepflegte Preise überschriebe.
- Der Import übernimmt die ganze Datei oder nichts (`faktura/katalogimport.py`),
  damit alle Preise eines Lieferanten aus derselben Liste stammen. Fehlende
  Artikel erhalten `ausgeblendet_am` statt gelöscht zu werden, weil erfasste
  Leistung auf sie verweist. Der Import mit Lieferant schreibt mit
  `bulk_create`; einzelne `save()` überschritten bei 5.000 Zeilen das
  Zeitlimit von gunicorn (30 s).
- Listenpreis und Rabattgruppe werden nur beim Import gelesen und nicht
  gespeichert. Der Rabatt steht je Rabattgruppe am Lieferanten
  (`Lieferantenrabatt`, R-210), damit die nächste Liste ihn wieder verwendet.
  Verworfen: Listenpreis am Artikel mit laufend berechnetem Einkaufspreis,
  weil Einkaufspreise ohne Listenpreis dann ein zweiter Fall in R-199 wären.
- Originaldateien einzelner Lieferanten lesen Zusätze über
  `core.erweiterungen.preislistenformat()`; gewählt wird das Format am
  Kontakt. Der Kern enthält kein Format, weil die Dateien nur Kunden des
  Lieferanten vorliegen. Verworfen: eine Spaltenzuordnung in der Oberfläche.
  Sie kann weder Bezeichnungen aus mehreren Spalten zusammensetzen noch eine
  fehlende Einheit ergänzen.
- Eine Liste mit künftigem „gültig ab“ löst einen Hinweis in der Vorschau aus
  und keinen Abbruch, weil Angebote für das nächste Jahr schon mit den neuen
  Preisen gerechnet werden.
- Einkaufspreis und Aufschlag haben das eigene Recht
  `einkaufspreise_katalogposition`, weil das Büro den Katalog pflegt, ohne die
  Spanne des Betriebs zu sehen.
- Belegpositionen tragen `lieferant` und `fremdschluessel` als Kopie. Beide
  stehen nur in der Maske. PDF und E-Rechnung enthalten sie nicht, weil sie
  dem Kunden den Einkauf offenlegen. Der heutige Stand im Katalog wird beim
  Anzeigen über Lieferant und Artikelnummer gesucht; fehlt der Artikel, bleibt
  der Beleg unverändert.

## Kalkulation

- Eine Kalkulation gehört zu genau einer Leistungsposition in Angebot oder
  Auftrag (`Positionskalkulation`) und liefert deren Einheitspreis. Verworfen:
  Kalkulationszeilen als Belegpositionen eigener Zeilenart, weil jede Summe
  über Positionen sie ausnehmen müsste.
- Der Bezug „je Einheit“ oder „gesamt“ steht an der Zeile, weil Material je
  Stück und Arbeitszeit für alle Stücke in derselben Kalkulation vorkommen.
- Vorlagen und Katalogwerte werden kopiert. Eine spätere Änderung an Vorlage,
  Katalog oder Preisliste ändert keine Kalkulation, damit ein versendetes
  Angebot zu seiner Kalkulation passt.
- Ändert sich die Menge der Position, bleibt der kalkulierte Preis. Stunden,
  die für 20 Stück geschätzt sind, gelten nicht für 60.
- Der Preis der Position bleibt von Hand änderbar, etwa für einen glatten
  Angebotspreis. Die Abweichung wird angezeigt; das nächste Sichern der
  Kalkulation überschreibt ihn.
- Angebot zu Auftrag und Duplizieren kopieren die Kalkulation, der Nachtrag
  beginnt leer. Rechnung, Lieferschein und Storno haben keine.
- Mengen und Preise nehmen einen Rechenansatz an (`core/rechenansatz.py`).
  Bezüge auf andere Zeilen sind nicht möglich. Verworfen: ein freies
  Tabellenblatt, weil Zuschläge und Stunden darin nicht auswertbar wären.
- Beträge während der Eingabe rechnet ein Endpunkt mit den Formularen der Maske
  (`KalkulationAdminBasis.ansicht_rechnen`). Eine Kalkulation entsteht erst beim
  ersten Sichern, damit ein Aufruf keine leeren Datensätze hinterlässt.
- Eine Vorlage hat keine kalkulierte Menge. Ihre Zeilen mit Bezug „gesamt“ sind
  Ansätze, die beim Übernehmen unverändert bleiben.
- Auftrags- und Projektakte stellen geplante Stunden und geplanten Einkauf den
  erfassten gegenüber (`auswertung/zuordnung.py`), umgerechnet auf die Menge
  der Position. Sichtbar nur mit dem Recht auf Kalkulationen. Verglichen wird
  je Position; eine Prognose entfällt, weil der Baufortschritt nicht erfasst
  ist. Die Rechnungsakte zeigt den Vergleich nicht, weil eine Rechnung einen
  Teil der Position abrechnen kann.
- Die Seite „Nachkalkulation“ (`auswertung/nachkalkulation.py`) fasst
  Positionen gleicher Bezeichnung und Einheit zusammen, weil eine Position
  keinen Verweis auf den Katalog hat und frei geschriebene Positionen sonst
  fehlten. Der Preis: Umbenannte Leistungen stehen getrennt. Ausgewertet
  werden abgeschlossene Projekte, weil bei laufenden Zeit und Menge nicht
  zusammenpassen. Den Wert zur Leistung zeigt auch die Kalkulation, über
  `core.erweiterungen.kalkulationsverweise()`. Verworfen: ihn als Zeile in
  „Löhne“ zu übernehmen, weil die erfasste Zeit nicht nach Lohngruppen
  getrennt ist und eine Kalkulation mehrere Lohnzeilen haben kann.
- Kalkulationen enthalten Einkaufspreise und Zuschläge. Die Rechte daran hat
  nur die Projektleitung (`faktura_rechte.MODELLE_NUR_LEITUNG`). Sie stehen
  weder im PDF noch in E-Rechnung oder Schnittstelle.

## Erfassung

- Zeit und Menge einer Erfassungszeile haben je eine Bedeutung: geleistete
  Arbeitszeit und Leistung in der Einheit der Position. Abgerechnet wird in
  der Einheit der Position. Zeit auf einer Position, die nach Menge oder
  pauschal abgerechnet wird, ist Aufwand (`Erfassungszeile.zeit_ist_aufwand`)
  und zählt in Personalkosten, Nachkalkulation und produktiver Quote.
  Verworfen: solche Zeilen beim Speichern auf „nicht abrechenbar“ zu setzen,
  weil das Feld eine Entscheidung der Leitung (Kulanz, Gewährleistung)
  festhält und bezahlte Arbeit sonst als unproduktiv gilt; ein eigenes Feld
  für die Art der Zeile, weil sie sich aus Position, Zeit und Menge ergibt.
- Eine Fremdleistung ist ein Einkauf: centgenauer Zeilenbetrag
  `einkauf_netto` (BT-131), kein Verkaufspreis. Zugeordnet wird in der
  Eingangsrechnung oder per Sammelaktion in der Liste (`erfassung/models.py`).
- Die Auftragsposition einer Fremdleistung ergibt sich automatisch nur aus
  dem Feld `fremdschluessel` (Artikelnummer des Lieferanten): Gesetzt wird
  die Leistungsposition der festgeschriebenen Aufträge des Projekts mit
  demselben `Belegposition.fremdschluessel`, und nur bei genau einem Treffer
  (`erfassung/services/zuordnung.py`). Gleichartige Positionen je Geschoss
  oder Bauteil tragen denselben Schlüssel, und die Auftragsposition bestimmt
  beim Übernehmen den Verkaufspreis. Der Schlüssel an der Position ist eine
  Kopie aus dem Katalog, damit auch frei geschriebene und aus einem LV
  übernommene Positionen einen tragen können. Verworfen: ein Verweis der
  Position auf die Katalogposition, weil er sich an gespeicherten Positionen
  nicht pflegen lässt; Auffüllen der Positionen bis zur beauftragten Menge,
  weil die Reihenfolge der Proben nicht der der Positionen folgt; Vergleich
  der Bezeichnungen, weil Freitext. Der Schlüssel gilt ohne Bezug auf den
  Lieferanten.
- Erfasste Zeiten und Fremdleistungen haben eine Änderungsgeschichte
  (`simple_history`), nur lesend; einen früheren Stand zurückzuholen ist
  gesperrt (`core/adminhilfen.py`).
- Gespeicherte Filter der Erfassungsliste gibt es nicht. Zeitraum,
  Sortierung und Art sind Filter der Liste und stehen in der URL.

## Rechte

- Die Auswertungen haben ein eigenes Recht `controlling_ansehen`, getrennt von
  `view_rechnung` (`Beleg.Meta.permissions`).
- Tests melden sich mit Rollen-Fixtures an, nicht als Superuser, damit sie die
  Rechte prüfen, die im Betrieb gelten (`conftest.py`, `core/tests/test_rechte.py`).
- Erfassen ohne Auftragsposition darf jeder, der erfassen darf; ein eigenes
  Recht dafür gibt es nicht.

## Architektur

- **Richtung der Abhängigkeiten:** `core` ← `faktura` ← `erfassung` ←
  `auswertung`. Eine App importiert nur Apps unter sich; obere Apps melden
  sich über Andockstellen in `core/erweiterungen.py` an (Menü, URLs,
  Startseite, Belegaktionen, Schnittstelle, Suche, Reiter). `erfassung` ist
  immer installiert, die Stammdaten liegen in `faktura`
  (`tests/test_richtung.py`).
- **Kern** heißen die Apps, die sich nicht abschalten lassen: `core`,
  `faktura`, `erfassung` und `hilfe`. `auswertung` lässt sich mit
  `PAPERWERK_OHNE_APPS` weglassen; der CI-Lauf „nur Kern“ prüft das
  (`paperwerk/settings/base.py`, `paperwerk/settings/kern.py`).
- **Zusätze** sind Django-Apps außerhalb dieses Repos. Eine Installation
  mountet sie in den Container und trägt sie in `PAPERWERK_ZUSATZAPPS` ein;
  sie registrieren sich über `core/erweiterungen.py`. Kapitel der
  Bedienungsanleitung legt ein Zusatz in `<app>/hilfe/*.md` ab, Abschnitte zu
  seinen Masken mit dem Anker `{#<model_name>}`; Kollisionen mit Ankern des
  Kerns meldet `hilfe/checks.py` (`hilfe/texte.py`).
- **Die Schnittstelle `/api/v1/`** gehört dem Kern: Eingangsrechnungen,
  Belege (Auskunft, Kopffelder, Festschreiben, Archivvermerk), Projekte,
  Kunden und Kontakte. Ein Zusatz kann Endpunkte ergänzen oder einen
  vorhandenen mit `ersetzt=True` ersetzen (`core/schnittstelle/`,
  `faktura/api/`).
- **Datenausgabe** (`core/datenausgabe/`): Alle Modelle der fachlichen Apps
  und der Zusätze gehen mit allen Feldern als CSV in ein ZIP, dazu die
  Dokumente und Prüfsummen. Die Tabellen entstehen aus den Modellen, damit ein
  neues Feld nicht vergessen wird; Zeitraum und berechnete Beträge
  registriert die App als `Ausgaberegel`. Felder mit Zugangsdaten entfallen
  nach ihrem Namen (`GEHEIM`), weil Zusätze ohne eigene Regel mitgehen; ein
  Feld mit Token oder Passwort muss deshalb so heißen. Verworfen: von Hand gepflegte
  Spaltenlisten (veralten unbemerkt), Excel statt CSV (an Zeilenzahl und
  Programm gebunden) und eine Beschreibungsdatei `index.xml` für
  Prüfprogramme, solange kein Betrieb sie braucht. Eine Seite im Admin
  gibt es nicht: Die Datei enthält Preise, Personal- und Kundendaten, wird
  selten gebraucht und entsteht auf dem Server (`manage.py daten_ausgeben`).
- Auswertungen liegen in der App `auswertung`, nicht im Projektpaket. Tests
  liegen in Paketen, keine Testdatei im Wurzelverzeichnis.
- Die Version steht nur in `pyproject.toml`, Schema `0.x.y`
  (`core/version.py`).
- Für Tailwind-Klassen, die im vorkompilierten CSS von Unfold fehlen, gibt es
  einen eigenen Build. Das Ergebnis ist eingecheckt, Node braucht nur, wer eine
  neue Klasse einführt. Die Datei nennt alle fünf Layer in der Reihenfolge von
  Unfold (`stile/eingang.css`, `core/static/core/css/paperwerk.css`,
  `tests/test_stilklassen.py`).
- PDF-Seiten als Bild rendert `pypdfium2` (PDFium). Zusatz-Apps können keine
  eigenen Pakete mitbringen, das Image entsteht aus der `uv.lock` des Kerns;
  deshalb steht die Bibliothek im Kern. Verworfen: PyMuPDF (AGPL oder
  kommerziell, bindet Zusatz-Apps unter anderer Lizenz), pdf2image und
  Ghostscript (Systempakete im Image), ein Paketmechanismus für Zusatz-Apps
  (viel Aufwand in Image und Installation für eine allgemein nützliche
  Bibliothek) (#215).

## Oberfläche

- Die Rechnungsliste zeigt den Zahlungsstand als Marke (offen, über Frist,
  bezahlt, abgerechnet). Eine Statusspalte gibt es nicht; festgeschriebene
  Belege zeigt das Schloss (`services.zahlungsstand`, R-176,
  `faktura/admin/spalten.py`).
- Datumsangaben in Listen sind kurz (28.07.2026), über ein Formatmodul, das
  nur `DATE_FORMAT` und `DATETIME_FORMAT` setzt (`paperwerk/datumsformate/`).
- Monatsverläufe auf Startseite und Projektakte sind HTML-Säulen. Die
  Controlling-Seite verwendet Chart.js; ein Skript formatiert dort die Zahlen
  deutsch (`darstellung.saeulen`, `core/static/core/js/diagramme.js`).
- Alle Kennzahlen verwenden eine eigene Kartenkomponente statt Unfolds Karte
  mit `icon` (`templates/admin/_kennzahl.html`).
- Die Zähler in der Seitenleiste beschränken sich auf billige Abfragen
  (Entwürfe, `COUNT`). Ein Zähler „über Frist“ kostete bei zehn Jahren
  Bestand 0,1 s je Seite (`faktura/zaehler.py`).
- Die Startseite beginnt mit „Zu erledigen“. Der Abschnitt wählt aus
  vorhandenen Ergebnissen aus und rechnet nichts selbst
  (`auswertung/aufgaben.py`).
- Unfolds Zeilenaktionen (`actions_row`) werden nicht verwendet, weil ihre
  Rechte für die ganze Liste gelten. Stattdessen entscheidet eine Spalte je
  Zeile (`RechnungAdmin.zahlung_vermerken`).
- Die Schnellsuche nutzt `search_callback` statt `search_models`: höchstens
  acht Treffer je Art, Ziel ist die Akte, angezeigt wird nur, was der Benutzer
  sehen darf. Reiter und Suche melden sich wie das Menü über Andockstellen an
  (`faktura/suche.py`, `core.erweiterungen.suche`, `core.erweiterungen.reiter`).
- Die Kopfleiste der Änderungsseite zeigt vorn nur Akte, den Schritt, den der
  Status verlangt (Festschreiben, Versenden), und PDF. Alles andere steht im
  Dropdown „Weitere …“, der Verlauf als letzter Eintrag, an jedem Admin. An der
  Rechnung ist die Zahlung der erste Eintrag. `SHOW_HISTORY` ist aus
  (`core.adminhilfen.VerlaufInWeitere`, `weitere()`).
