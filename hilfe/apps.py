from django.apps import AppConfig
from django.urls import reverse_lazy


class HilfeConfig(AppConfig):
    """Bedienungsanleitung unter ``/hilfe/`` und als PDF.

    Quelle sind die Markdown-Dateien in ``hilfe/texte/``, versioniert mit dem
    Code: Jede Installation zeigt die Anleitung ihrer eigenen Version. Eine
    Zusatz-App ergänzt Kapitel in ``<app>/hilfe/*.md`` (``hilfe/texte.py``).
    Keine Modelle.
    """

    name = 'hilfe'
    verbose_name = 'Hilfe'

    def ready(self):
        """Registriert Seite, Eintrag der Seitenleiste und die Prüfung der
        Anker (``hilfe/checks.py``). ``admin_view()`` verlangt Anmeldung;
        ein weiteres Recht gibt es nicht, weil jeder Benutzer die Anleitung
        lesen darf."""
        from django.contrib import admin
        from django.core import checks as django_checks
        from django.urls import path

        from core import erweiterungen

        from . import checks, views

        django_checks.register(checks.anker_eindeutig)

        erweiterungen.menue('Hilfe', collapsible=True, rang=60, eintraege=[
            {
                'title': 'Bedienungsanleitung',
                'icon': 'help',
                'link': reverse_lazy('hilfe'),
            },
        ])

        erweiterungen.urls([
            path('hilfe/', admin.site.admin_view(views.seite), name='hilfe'),
        ])
