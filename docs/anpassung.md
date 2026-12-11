# Anpassung je Installation

Eine Installation kann die Gestaltung der PDF-Vorlagen anpassen, ohne
paper-werk-app zu ändern. Die angepassten Templates liegen im Config-Repo der
Installation und werden beim Start eingehängt.

## Geltungsbereich

Vorgesehen für die Gestaltung von PDFs: Briefkopf, Fußzeile, CSS und die
Anordnung von Blöcken. Masken der Oberfläche werden nicht überschrieben, weil
an ihren Templates Formularlogik hängt; technisch verhindert ist das nicht.
Was neue Daten, Berechnungen oder Abläufe braucht, gehört in den Kern oder in
eine Zusatz-App (`PAPERWERK_ZUSATZAPPS`). Kundenspezifische Templates werden
nicht in dieses Repo eingecheckt.

## Ordner

`PAPERWERK_ANPASSUNG` nennt den Ordner, Vorgabe `/opt/paperwerk-anpassung`.
Dessen Unterordner `templates/` steht in `TEMPLATES['DIRS']` vor allen anderen
Pfaden; ein gleichnamiges Template dort gewinnt gegen das der Anwendung. Fehlt
der Ordner, verhält sich die Anwendung wie ohne Anpassung.

Einhängen im `compose.override.yml` der Installation, read-only:

```yaml
services:
  paper-werk-app:
    volumes:
      - ./anpassung:/opt/paperwerk-anpassung:ro
```

Templates werden im Betrieb gecacht. Nach einer Änderung im Ordner den
Container neu starten.

## Overrides

Ein Override erweitert das gleichnamige Original und ersetzt nur einzelne
Blöcke. Django lädt bei einem `extends` auf den eigenen Namen das nächste
Template dieses Namens, also das der Anwendung:

```django
{# anpassung/templates/faktura/pdf/angebot.html #}
{% extends "faktura/pdf/angebot.html" %}

{% block stil %}
  <style>
    h1 { color: #1f4e79; }
  </style>
{% endblock %}

{% block zahlungshinweis %}
  <p class="hinweis">Dieses Angebot ist 14 Tage gültig.</p>
{% endblock %}
```

Alles außerhalb der ersetzten Blöcke kommt aus der Anwendung, auch nach einem
Update. `{{ block.super }}` setzt den Inhalt des Originals ein.

Ein Template ohne `extends` ersetzt das Original vollständig. Das ist für die
Teile ohne Blöcke vorgesehen (`_briefkopf.html`, `_fusszeile.html`,
`_anschriftfeld.html`). Ein vollständiger Ersatz übernimmt keine späteren
Änderungen am Original und muss nach Updates verglichen werden.

## Überschreibbare Blöcke

Die Blöcke von `faktura/pdf/basis.html` gelten als Schnittstelle zu den
Installationen. Wer einen umbenennt oder entfernt, nennt das in den
Release-Notes.

| Block | Inhalt |
| --- | --- |
| `stil` | leer; zusätzliches CSS als `<style>`, nach `beleg.css` |
| `belegklasse` | CSS-Klasse von `<body>` |
| `infozeilen` | Tabelle rechts neben dem Anschriftfeld |
| `nummernbezeichnung` | „Angebotsnummer“, „Rechnungsnummer“ usw. |
| `leistungsbezeichnung` | Bezeichnung des Leistungsdatums |
| `ueberschrift` | Überschrift `<h1>` |
| `einleitung` | Kopftext des Belegs |
| `positionen` | Positionstabelle |
| `summen` | Summenblock und Steuervermerk |
| `gesamtbezeichnung` | „Angebotssumme“, „Rechnungsbetrag“ usw. |
| `zahlungshinweis` | Pflichthinweise und Zahlungsbedingungen der Belegart |
| `schlusstext` | Fußtext des Belegs |

Statische Dateien werden nicht überschrieben. Der Manifest-Storage entsteht
beim Bau des Images; eine später eingehängte CSS-Datei steht nicht darin, und
`{% static %}` lieferte die Datei der Anwendung. CSS steht deshalb im Block
`stil`, Bilder über das Logo der Firma.

## Prüfung

`core/anpassung.py` prüft jedes Template im Ordner:

- Es gibt ein gleichnamiges Template in der Anwendung. Sonst wirkt der
  Override nie, meist wegen eines Tippfehlers im Pfad.
- Jeder Block, den der Override definiert, existiert im erweiterten Template
  oder dessen Vorlagen. Sonst erscheint sein Inhalt nicht.
- Das Template lädt ohne Fehler.

Jeder Befund ist eine Warnung `paperwerk.W003` bei `manage.py check`,
`migrate` und beim Start. `manage.py anpassung` listet alle Overrides mit
erweitertem Template und Blöcken und endet bei Befunden mit Status 1.

Die Prüfung erkennt nicht, ob ein Override optisch noch passt. Nach einem
Update ein PDF jeder angepassten Belegart ansehen.

## Verworfene Alternativen

- **Einstellungsfelder für Gestaltung** (etwa „Logoposition“ an der Firma):
  Jeder Wunsch würde ein Feld im Kern, und die Kombinationen müssten alle
  getestet werden.
- **Kopierskript beim Start**, das Dateien in das Image kopiert: Die Kopie
  geht bei jedem Neubau des Containers verloren, und das Skript muss
  zuverlässig mitlaufen. Ein Volume braucht keinen zusätzlichen Schritt.
- **Zusatz-App mit eigenen Templates**: `PAPERWERK_ZUSATZAPPS` steht in
  `INSTALLED_APPS` hinter `faktura`, ein Template dort gewinnt nie gegen das
  der Anwendung.
- **Eigene CSS-Datei in `STATICFILES_DIRS`**: siehe Manifest-Storage oben.

## Implementierung

- `paperwerk/settings/base.py`: `PAPERWERK_ANPASSUNG`, `TEMPLATES['DIRS']`
- `faktura/templates/faktura/pdf/basis.html`: Block `stil`
- `core/anpassung.py`: Prüfung
- `core/checks.py`: `anpassung_passt` (`paperwerk.W003`)
- `core/management/commands/anpassung.py`: Kommando

## Tests

`core/tests/test_anpassung.py`: Override ersetzt einen Block im PDF-HTML eines
Angebots, Befunde für fehlenden Block, fehlendes Original und Syntaxfehler,
kein Befund ohne Ordner, bei gültigem Override und bei vollständigem Ersatz,
Status 1 des Kommandos.
