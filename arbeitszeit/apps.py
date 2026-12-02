from django.apps import AppConfig
from django.urls import reverse_lazy


class ArbeitszeitConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'arbeitszeit'
    #: Titel in der Brotkrumenleiste, wie der Abschnitt der Seitenleiste.
    verbose_name = 'Zeiterfassung'

    def ready(self):
        """Registriert den Abschnitt der Seitenleiste und die App als
        fachlich (``core/erweiterungen.py``)."""
        from core import erweiterungen

        erweiterungen.fachliche_app('arbeitszeit')

        # Eigener Abschnitt nach "Leistung" (rang 30): Arbeitszeit ist
        # Grundlage für den Lohn und keine Leistung am Projekt. Der Titel
        # "Zeiterfassung" ist das Wort, unter dem Betriebe die Funktion
        # suchen.
        erweiterungen.menue('Zeiterfassung', collapsible=True, rang=35, eintraege=[
            {
                'title': 'Arbeitstage',
                'icon': 'badge',
                'link': reverse_lazy(
                    'admin:arbeitszeit_arbeitstag_changelist'),
                'permission': lambda r: r.user.has_perm(
                    'arbeitszeit.view_arbeitstag'),
                'rang': 10,
            },
        ])
