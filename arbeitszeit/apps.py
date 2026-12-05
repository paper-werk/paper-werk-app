from django.apps import AppConfig
from django.urls import path, reverse_lazy


class ArbeitszeitConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'arbeitszeit'
    #: Titel in der Brotkrumenleiste, wie der Abschnitt der Seitenleiste.
    verbose_name = 'Zeiterfassung'

    def ready(self):
        """Registriert Abschnitt der Seitenleiste, die Seiten des Terminals
        und die App als fachlich (``core/erweiterungen.py``)."""
        from django.contrib import admin

        from core import erweiterungen

        from . import views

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
            {
                'title': 'Monatsliste',
                'icon': 'calendar_month',
                'link': reverse_lazy('arbeitszeit_monatsliste'),
                'permission': lambda r: r.user.has_perm(
                    'arbeitszeit.view_arbeitstag'),
                'rang': 15,
            },
            {
                'title': 'Terminal',
                'icon': 'tablet',
                'link': reverse_lazy('arbeitszeit_terminal'),
                'permission': lambda r: r.user.has_perm(
                    'arbeitszeit.terminal'),
                'rang': 20,
            },
        ])

        # admin_view: Anmeldung über die Seite des Admin, die Rechte prüft
        # die View.
        erweiterungen.urls([
            path('zeiterfassung/terminal/',
                 admin.site.admin_view(views.uebersicht),
                 name='arbeitszeit_terminal'),
            path('zeiterfassung/terminal/<int:pk>/',
                 admin.site.admin_view(views.person),
                 name='arbeitszeit_terminal_person'),
            path('admin/zeiterfassung/monatsliste/',
                 admin.site.admin_view(views.monatsliste),
                 name='arbeitszeit_monatsliste'),
            path('admin/zeiterfassung/monatsliste/pdf/',
                 admin.site.admin_view(views.monatsliste_pdf),
                 name='arbeitszeit_pdf'),
            path('admin/zeiterfassung/monatsliste/pdf/<int:pk>/',
                 admin.site.admin_view(views.abgelegtes_pdf),
                 name='arbeitszeit_abgelegtes_pdf'),
            path('admin/zeiterfassung/monatsliste/abschluss/',
                 admin.site.admin_view(views.monat_abschliessen),
                 name='arbeitszeit_abschluss'),
            path('admin/zeiterfassung/monatsliste/lodas/',
                 admin.site.admin_view(views.lodas_datei),
                 name='arbeitszeit_lodas'),
        ])
