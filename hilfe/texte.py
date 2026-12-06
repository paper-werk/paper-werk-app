"""Die Bedienungsanleitung: Markdown aus ``hilfe/texte/`` und den Zusatz-Apps,
gerendert zu HTML.

Quellen sind ``hilfe/texte/*.md`` und danach ``<app>/hilfe/*.md`` jeder App
aus ``settings.PAPERWERK_ZUSATZAPPS``: Apps in der Reihenfolge von
``INSTALLED_APPS``, Dateien je Ordner nach Dateinamen. Andere installierte
Apps tragen nichts bei. Alle Quellen werden in einem Durchlauf gerendert,
damit ein Text einer Zusatz-App auf Anker des Kerns verweisen kann. Die
Seite ``/hilfe/`` und das PDF (``manage.py hilfe_pdf``) rendern dasselbe
Ergebnis.

Eine Überschrift mit ``{#<model_name>}`` (``attr_list``) ist das Sprungziel
für das „?“ in der Kopfleiste der Admin-Masken, siehe
``templatetags/hilfe.py``. Übrige Überschriften bekommen ihre ``id`` von
``toc``, das nur erzeugte ``id`` eindeutig macht; Kollisionen gesetzter
Anker meldet ``hilfe/checks.py``.

Das HTML wird ohne Escaping ausgegeben, weil die Quellen im Repository oder
in der Zusatz-App liegen und wie Code reviewt werden; Benutzereingaben
fließen nicht ein.
"""

import functools
import re
from dataclasses import dataclass
from pathlib import Path

import markdown
from django.apps import apps
from django.conf import settings
from markdown.extensions.toc import slugify_unicode

TEXTE = Path(__file__).resolve().parent / 'texte'

#: Trennt im Quelltext Kern und Zusatz-Apps; ein HTML-Kommentar geht
#: unverändert durch Python-Markdown und wird nach dem Rendern entfernt.
_MARKE = '<!-- hilfe:zusatz -->'

_ID = re.compile(r'\bid="([^"]+)"')


@dataclass(frozen=True)
class Anleitung:
    html: str
    #: ``toc_tokens`` von Python-Markdown: Kapitel (h1) mit ``children`` (h2).
    inhalt: list[dict]
    #: Alle ``id`` im HTML, also die gültigen Sprungziele.
    anker: frozenset[str]
    #: Die ``id`` aus den Texten der Zusatz-Apps.
    zusatz_anker: frozenset[str]


def zusatzdateien() -> list[Path]:
    """``hilfe/*.md`` der Zusatz-Apps in Renderreihenfolge."""
    zusatzapps = set(settings.PAPERWERK_ZUSATZAPPS)
    return [datei
            for app in apps.get_app_configs() if app.name in zusatzapps
            for datei in sorted((Path(app.path) / 'hilfe').glob('*.md'))]


def _lesen(dateien: list[Path]) -> str:
    return '\n\n'.join(datei.read_text(encoding='utf-8') for datei in dateien)


def _rendern() -> Anleitung:
    quelle = _lesen(sorted(TEXTE.glob('*.md')))
    zusatz = zusatzdateien()
    if zusatz:
        quelle += f'\n\n{_MARKE}\n\n' + _lesen(zusatz)
    md = markdown.Markdown(
        extensions=['attr_list', 'tables', 'toc'],
        extension_configs={'toc': {'slugify': slugify_unicode,
                                   'toc_depth': '1-2'}})
    kern, _, zusatzteil = md.convert(quelle).partition(_MARKE)
    html = kern + zusatzteil
    return Anleitung(html=html, inhalt=md.toc_tokens,
                     anker=frozenset(_ID.findall(html)),
                     zusatz_anker=frozenset(_ID.findall(zusatzteil)))


_gecacht = functools.cache(_rendern)


def anleitung() -> Anleitung:
    """Die gerenderte Anleitung. Im Betrieb einmal je Prozess gerendert
    (die Texte ändern sich nur mit einem Update des Kerns oder einer
    Zusatz-App), unter ``DEBUG`` bei jedem Aufruf, damit Textänderungen ohne
    Neustart sichtbar sind."""
    return _rendern() if settings.DEBUG else _gecacht()
