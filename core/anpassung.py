"""Prüfung der Templates im Anpassungsordner (``PAPERWERK_ANPASSUNG``).

Ein Template im Anpassungsordner überschreibt das gleichnamige der
Anwendung, weil der Ordner in ``TEMPLATES['DIRS']`` vorn steht. Erweitert es
das Original per ``{% extends %}``, ersetzt es nur die Blöcke, die es selbst
definiert. Benennt die Anwendung einen dieser Blöcke um oder entfernt ihn,
greift der Override ohne Fehlermeldung ins Leere; das PDF sieht dann anders
aus. Diese Prüfung findet solche Fälle vor dem Kunden.

Befunde:

- zum Template gibt es in der Anwendung kein Original (meist ein Tippfehler
  im Pfad, der Override wirkt dann nie);
- ein Block, den der Override definiert, fehlt im Original und dessen
  Vorlagen;
- das Template lädt nicht (Syntaxfehler, ``extends`` auf ein fehlendes
  Template).

Aufrufe: als Systemprüfung ``paperwerk.W003`` bei jedem ``manage.py check``,
``migrate`` und Start, ausführlich mit ``manage.py anpassung``.
"""

from dataclasses import dataclass, field
from pathlib import Path

from django.conf import settings
from django.template import TemplateDoesNotExist, TemplateSyntaxError, engines
from django.template.loader_tags import BlockNode, ExtendsNode


@dataclass
class Override:
    """Ein Template im Anpassungsordner und sein Prüfergebnis."""

    name: str
    #: Name des erweiterten Templates; leer, wenn das Template das Original
    #: vollständig ersetzt.
    erweitert: str = ''
    bloecke: list[str] = field(default_factory=list)
    befunde: list[str] = field(default_factory=list)


def ordner() -> Path:
    return Path(settings.PAPERWERK_ANPASSUNG) / 'templates'


def pruefen() -> list[Override]:
    """Alle Templates des Anpassungsordners, nach Namen sortiert. Leer, wenn
    der Ordner fehlt."""
    wurzel = ordner()
    if not wurzel.is_dir():
        return []
    engine = engines['django'].engine
    return [
        _pruefe(engine, wurzel, datei.relative_to(wurzel).as_posix())
        for datei in sorted(wurzel.rglob('*')) if datei.is_file()
    ]


def _pruefe(engine, wurzel: Path, name: str) -> Override:
    ergebnis = Override(name)
    datei = (wurzel / name).resolve()

    # Über die Loader statt direkt aus der Datei, damit der Override mit
    # denselben Einstellungen lädt wie beim Rendern.
    try:
        template, herkunft = _laden(engine, name, datei)
    except (TemplateSyntaxError, TemplateDoesNotExist) as fehler:
        ergebnis.befunde.append(f'lädt nicht: {fehler}')
        return ergebnis

    try:
        engine.find_template(name, skip=[herkunft])
    except TemplateDoesNotExist:
        ergebnis.befunde.append(
            'kein Template dieses Namens in der Anwendung; der Override '
            'wirkt nie')

    erweiterung = _extends(template)
    if erweiterung is None:
        return ergebnis

    elternname = erweiterung.parent_name.var
    if not isinstance(elternname, str):
        ergebnis.befunde.append(
            '"extends" mit Variable; die Blöcke lassen sich nicht prüfen')
        return ergebnis
    ergebnis.erweitert = elternname
    ergebnis.bloecke = [
        n.name for n in erweiterung.nodelist if isinstance(n, BlockNode)]

    try:
        vorhanden = _bloecke(engine, elternname, [herkunft])
    except (TemplateSyntaxError, TemplateDoesNotExist) as fehler:
        ergebnis.befunde.append(f'"{elternname}" lädt nicht: {fehler}')
        return ergebnis
    for block in ergebnis.bloecke:
        if block not in vorhanden:
            ergebnis.befunde.append(
                f'Block "{block}" fehlt in "{elternname}"; der Inhalt '
                f'erscheint nicht')
    return ergebnis


def _laden(engine, name: str, datei: Path):
    """Das Template aus dem Anpassungsordner: das erste Template dieses
    Namens, dessen Datei ``datei`` ist."""
    uebersprungen = []
    while True:
        template, herkunft = engine.find_template(name, skip=uebersprungen)
        if Path(herkunft.name).resolve() == datei:
            return template, herkunft
        uebersprungen.append(herkunft)


def _extends(template) -> ExtendsNode | None:
    """``{% extends %}`` muss das erste Tag sein; Django prüft das beim
    Laden."""
    return next(
        (n for n in template.nodelist if isinstance(n, ExtendsNode)), None)


def _bloecke(engine, name: str, uebersprungen: list) -> set[str]:
    """Alle Blöcke von ``name`` und seinen Vorlagen. ``uebersprungen``
    enthält die Herkunft der Templates darunter, damit ein gleichnamiger
    ``extends`` wie bei Django das nächste Template dieses Namens findet."""
    template, herkunft = engine.find_template(name, skip=uebersprungen)
    namen = {n.name for n in template.nodelist.get_nodes_by_type(BlockNode)}
    erweiterung = _extends(template)
    if erweiterung is not None and isinstance(erweiterung.parent_name.var, str):
        namen |= _bloecke(engine, erweiterung.parent_name.var,
                          [*uebersprungen, herkunft])
    return namen
