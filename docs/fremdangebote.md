# Fremdangebote

Angebote von Lieferanten kommen als PDF ohne maschinenlesbaren Teil. Ein externer
Einleser liest sie und übergibt Kopf und Positionen über die API. Beschrieben sind
Ablauf, Schnittstelle und Ablage.

## Gestaltungsprinzip

- Paper-Werk enthält keine Anbindung an ein Sprachmodell. Welcher Dienst liest und
  welche Daten das Haus verlassen, legt die Installation fest. Ein Workflow für n8n
  mit Mistral liegt im Repository `paper-werk` (`n8n/fremdangebot-einlesen.json`).
- Gelesene Werte gelten als ungeprüft, bis ein Benutzer „Geprüft“ setzt. Bis dahin
  ersetzt erneutes Einlesen alles außer dem Projekt, danach antwortet die API mit 409.
- Unbekannte Lieferanten werden erst mit der Prüfung zu Kontakten, damit Lesefehler
  keine anlegen.
- Fremdangebote gehen in keine Auswertung ein, weil aus ihnen keine Kosten entstehen.

## Ablauf

| Eingang | Schritte |
| --- | --- |
| Upload in Paper-Werk | `Fremdangebot` mit PDF anlegen, Ereignis `fremdangebot.hochgeladen` ([webhooks.md](webhooks.md)). Der Einleser holt `GET /api/v1/fremdangebote/{id}/datei/` und sendet das Ergebnis an `POST …/{id}/einlesen/`. |
| Paperless | Ein Workflow sendet das Dokument an `POST /api/v1/fremdangebote/` und das Ergebnis an `POST …/{id}/einlesen/`. Kein Ereignis, weil der Workflow selbst liest. |

Ein Dokument ist über `paperless_id` und die Prüfsumme des PDFs eindeutig; ein
zweiter Aufruf liefert den vorhandenen Datensatz mit 200.

## Schnittstelle

`POST /api/v1/fremdangebote/{id}/einlesen/` nimmt JSON nach
`GelesenesAngebotSerializer` (`erfassung/api.py`). Alle Felder sind optional, `null`
ist zulässig. Beträge sind netto mit Dezimalpunkt.

```json
{
  "einleser": "mistral-ocr-latest + mistral-medium-latest",
  "lieferant": "Fenster Huber GmbH",
  "nummer": "A-17",
  "datum": "2026-12-01",
  "gueltig_bis": "2027-01-15",
  "projektreferenz": "2026-042",
  "notiz": "",
  "betrag_netto": "1300.00",
  "positionen": [
    {"position": "1", "bezeichnung": "Fenster", "langtext": "", "menge": "2",
     "einheit": "Stk", "einzelpreis": "500.00", "betrag": "1000.00",
     "optional": false}
  ]
}
```

- `einheit` ist der Text des Dokuments; `einheit.code_zum_text` ermittelt den Code.
  Unbekannte Einheiten stehen im Langtext.
- Eine Projektreferenz gilt nur, wenn noch kein Projekt gewählt ist und sie eindeutig
  auf ein laufendes Projekt zeigt.
- `notiz` nimmt Angaben ohne eigenes Feld auf, etwa eine Bindefrist ohne Datum, und
  überschreibt keine vorhandene Notiz.
- `{"fehler": "…"}` vermerkt, warum das Dokument nicht gelesen wurde. Schon gelesene
  Werte bleiben.

Der Dienstbenutzer braucht `erfassung.add_fremdangebot` und
`erfassung.view_fremdangebot` (Gruppe „Belegübernahme“).

## Ablage

Das PDF liegt unter `MEDIA_ROOT/fremdangebote/` und wird nur mit Leserecht
ausgeliefert. Nach der Prüfung geht eine Kopie ins Archiv, weil erst dann Lieferant,
Datum und Nummer feststehen. `manage.py fremdangebote_archivieren` holt gescheiterte
Uploads nach und trägt die Dokumentnummer von Paperless ein.

Kommt das Dokument aus Paperless und ist Paperless das Archiv, speichert Paper-Werk
nur den Verweis.

## Übernahme ins eigene Angebot

„In Angebot übernehmen“ am geprüften Fremdangebot und „Fremdangebot übernehmen“ am
Angebotsentwurf führen in denselben Dialog. Je ausgewählter Position entsteht eine
Position mit Einkaufspreis plus Aufschlag (R-226). Ziel ist ein Entwurf desselben
Projekts oder ein neues Angebot.

- Die Positionen sind Kopien. Spätere Änderungen am Fremdangebot wirken nicht nach.
- `Fremdangebotsposition.uebernommen_in` hält die zuletzt entstandene Position fest,
  sperrt aber nichts, damit Varianten eines Angebots möglich sind.
- Lieferant und Einkaufspreis stehen nur in der Maske, nicht im PDF.
- Ein Nachlass des Lieferanten ist nicht vorausgewählt, weil er sonst als eigene Zeile
  beim Kunden stünde.

## Verworfene Alternativen

- **Einlesen allein über Paperless.** Installationen mit Nextcloud als Archiv könnten
  nichts einlesen.
- **Prüfung in Paperless vor der Übernahme** wie bei Eingangsrechnungen. Positionen
  passen in kein Zusatzfeld.
- **Archivieren beim Upload.** Titel, Datum und Lieferant stünden noch nicht fest.
