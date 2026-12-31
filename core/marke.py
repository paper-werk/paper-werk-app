"""Name, Logo und Favicon der Installation.

Im Kopf der Seitenleiste steht das Paper-Werk-Logo, ein Bild aus Zeichen und
Schriftzug. Konfiguriert ein Betrieb einen eigenen Namen, ein Icon oder
beides, ersetzt das die ganze Grafik; der nicht konfigurierte Teil entfällt.
Im Browsertab und auf den Anmeldeseiten steht ohne eigenen Namen
„Paper-Werk“.

Geändert wird nur, was der Anwender sieht. Gruppen (``paper-werk-buero``
usw.), Umgebungsvariablen, Container und Schnittstelle behalten ihre Namen,
weil Entra ID und Paperless dieselben Gruppennamen verwenden.

Konfiguriert wird die Marke über Settings, weil der Name schon vor der
Anmeldung erscheint und einmal bei der Installation festgelegt wird.

Alle Werte sind Funktionen: ``paperwerk/settings/unfold.py`` trägt sie als
Callables ein, Unfold ruft sie bei jedem Seitenaufbau auf. Ein später
abgelegtes Logo erscheint dadurch ohne Neustart.
"""

from pathlib import Path

from django.conf import settings
from django.http.request import split_domain_port
from django.templatetags.static import static

#: Dateiendung und Medientyp für das Favicon. Unfold schreibt den Typ in das
#: ``<link>``-Element; er muss deshalb zur Datei passen.
_FAVICON_TYPEN = {
    '.svg': 'image/svg+xml',
    '.png': 'image/png',
    '.ico': 'image/x-icon',
    '.gif': 'image/gif',
    '.jpg': 'image/jpeg',
    '.jpeg': 'image/jpeg',
}


#: Name ohne eigene Marke.
VORGABE_NAME = 'Paper-Werk'


def name(request=None) -> str:
    """Name im Browsertab und auf den Anmeldeseiten."""
    return settings.MARKE_NAME or VORGABE_NAME


def eigener_name(request=None) -> str:
    """Name im Kopf der Seitenleiste, leer ohne Konfiguration."""
    return settings.MARKE_NAME


def symbol(request=None) -> str:
    """Material-Symbol als Icon, angezeigt ohne Bilddatei; leer für keines."""
    return settings.MARKE_SYMBOL


def webseite(request=None) -> str:
    """Ziel von „Webseite anzeigen“ im Benutzermenü; leer blendet es aus.

    Unfolds Vorgabe ``/`` führt in dieser Anwendung auf keine Seite.
    """
    return settings.MARKE_WEBSEITE


def logo(request=None) -> dict | None:
    """Paper-Werk-Logo für hellen und dunklen Modus (``SITE_LOGO``).

    ``None``, sobald Name, Symbol oder Icon konfiguriert sind. Ein
    konfiguriertes Icon ohne Datei zählt nicht, damit der Kopf nicht leer
    bleibt.
    """
    if settings.MARKE_NAME or settings.MARKE_SYMBOL or icon():
        return None

    return {'light': static('core/images/logo.svg'),
            'dark': static('core/images/logo-dunkel.svg')}


def icon(request=None):
    """Bilddatei der eigenen Marke (``SITE_ICON``).

    Rückgabe nach Unfolds Format: ``None``, eine URL oder ein Dict mit
    ``light`` und ``dark``.
    """
    hell = medien_adresse(settings.MARKE_LOGO)
    if not hell:
        return None

    dunkel = medien_adresse(settings.MARKE_LOGO_DUNKEL)
    if not dunkel:
        # Keine eigene Fassung für den Dunkelmodus.
        return hell

    return {'light': hell, 'dark': dunkel}


def favicons(request=None) -> list[dict]:
    """Favicon im Format von Unfolds ``SITE_FAVICONS``.

    Ohne eigene Datei das Paper-Werk-Zeichen in der Fassung für kleine
    Größen; das SVG wechselt im dunklen Design des Browsers auf Weiß. Die
    Liste wird berechnet, weil ``type`` von der Endung der konfigurierten
    Datei abhängt.
    """
    eigenes = medien_adresse(settings.MARKE_FAVICON)
    adresse = eigenes or static('core/images/favicon.svg')
    endung = Path(settings.MARKE_FAVICON if eigenes else 'favicon.svg').suffix.lower()

    return [{
        'rel': 'icon',
        'type': _FAVICON_TYPEN.get(endung, 'image/svg+xml'),
        'href': adresse,
    }]


def medien_adresse(pfad: str) -> str:
    """URL einer Datei unter ``MEDIA_ROOT``, leer, wenn sie fehlt.

    Die Marke liegt im Medienordner, weil ``collectstatic`` die statischen
    Dateien beim Bauen des Images einsammelt und eine später abgelegte Datei
    dort nicht ankäme. Fehlt die Datei, ist die Rückgabe leer, damit kein
    defektes Bild erscheint; ``manage.py check`` meldet den Fall
    (``paperwerk.W002``).
    """
    if not pfad:
        return ''

    wurzel = Path(settings.MEDIA_ROOT).resolve()
    datei = (wurzel / pfad).resolve()

    # Verhindert Path Traversal über ``..``.
    if not datei.is_relative_to(wurzel) or not datei.is_file():
        return ''

    return f"{settings.MEDIA_URL}{pfad.lstrip('/')}"


def marke(request):
    """Kontextprozessor: Name und Einstiegsseite für jedes Template.

    Unfold setzt ``site_title`` nur im Admin; die Anmeldeseiten liegen zum
    Teil außerhalb.
    """
    return {'marke': name(),
            'einstiegsseite': einstiegsseite(request)}


def einstiegsseite(request) -> str:
    """Adresse der Einstiegsseite des Stacks (Caddy, Port 80 bzw. 443).

    Gleiches Schema und gleicher Host wie der Request, ohne Port; damit
    stimmt sie unter jedem Namen, unter dem der Stack erreicht wird.
    """
    host, _ = split_domain_port(request.get_host())
    if ':' in host:
        host = f'[{host}]'
    return f'{request.scheme}://{host}/'
