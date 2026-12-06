"""Systemprüfungen der Anleitung: Anker-Kollisionen zwischen Kern und
Zusatz-Apps.

Python-Markdown macht nur erzeugte ``id`` eindeutig, mit ``{#…}`` gesetzte
nicht. Das „?“ (``templatetags/hilfe.py``) springt zur ersten Stelle und
prüft ``opts.model_name`` ohne App-Label. Beides sind Warnungen, damit eine
Kollision in den Texten einer Zusatz-App den Start nicht verhindert.
"""

import re
from collections import Counter

from django.conf import settings
from django.contrib import admin
from django.core.checks import Warning

from .texte import _rendern


def anker_eindeutig(app_configs, **kwargs):
    """``hilfe.W001``: eine ``id`` steht mehrfach im HTML.
    ``hilfe.W002``: ein Anker einer Zusatz-App ist der ``model_name`` eines
    Admin-Modells außerhalb der Zusatz-Apps; dessen Maske bekäme ein „?“ in
    das Kapitel der Zusatz-App."""
    anleitung = _rendern()
    meldungen = [
        Warning(f'Der Anker „{anker}“ steht {zahl}-mal in der Anleitung; '
                'das „?“ springt zur ersten Stelle.',
                hint='Den Anker in hilfe/*.md der Zusatz-App umbenennen.',
                id='hilfe.W001')
        for anker, zahl in Counter(
            re.findall(r'\bid="([^"]+)"', anleitung.html)).items()
        if zahl > 1
    ]

    zusatzapps = set(settings.PAPERWERK_ZUSATZAPPS)
    kernmodelle = {modell._meta.model_name for modell in admin.site._registry
                   if modell._meta.app_config.name not in zusatzapps}
    meldungen += [
        Warning(f'Der Anker „{anker}“ einer Zusatz-App ist der model_name '
                'eines Admin-Modells des Kerns; dessen Maske verweist mit '
                'dem „?“ auf diesen Abschnitt.',
                hint='Den Anker in hilfe/*.md der Zusatz-App umbenennen.',
                id='hilfe.W002')
        for anker in sorted(anleitung.zusatz_anker & kernmodelle)
    ]
    return meldungen
