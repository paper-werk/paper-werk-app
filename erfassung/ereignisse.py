"""Fremdangebote als Ereignisquelle (``docs/webhooks.md``)."""

from django.urls import reverse

from core import erweiterungen

from .services.fremdangebot import HOCHGELADEN, QUELLE


def nutzlast(angebot) -> dict:
    """Das PDF liefert ``<api_url>datei/``."""
    from core.webhooks import absolute_url

    return {
        'id': angebot.pk,
        'dateiname': angebot.dateiname,
        'projekt': ({'id': angebot.projekt.pk,
                     'nummer': angebot.projekt.nummer,
                     'bezeichnung': angebot.projekt.bezeichnung}
                    if angebot.projekt else None),
        'admin_url': absolute_url(reverse(
            'admin:erfassung_fremdangebot_change', args=[angebot.pk])),
        'api_url': absolute_url(reverse(
            'api:fremdangebot-detail', args=[angebot.pk])),
    }


def testnutzlast(typ: str | None) -> dict:
    return {
        'id': 0,
        'dateiname': 'testaufruf-kein-echtes-angebot.pdf',
        'projekt': None,
        'admin_url': None,
        'api_url': None,
    }


def registrieren() -> None:
    """Aufgerufen in ``ZeitenConfig.ready``."""
    erweiterungen.ereignisquelle(erweiterungen.Ereignisquelle(
        name=QUELLE, titel='Fremdangebot',
        aktionen=[(HOCHGELADEN, 'Hochgeladen')],
        typen=[], typ=lambda angebot: '', nutzlast=nutzlast,
        testnutzlast=testnutzlast,
    ))
