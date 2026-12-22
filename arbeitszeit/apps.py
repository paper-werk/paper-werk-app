from django.apps import AppConfig
from django.urls import path, reverse_lazy


class ArbeitszeitConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'arbeitszeit'
    #: Titel in der Brotkrumenleiste, wie der Abschnitt der Seitenleiste.
    verbose_name = 'Zeiterfassung'

    def ready(self):
        """Registriert Abschnitt der Seitenleiste, die Seiten der
        Zeiterfassung und die App als fachlich (``core/erweiterungen.py``)."""
        from django.contrib import admin

        from core import erweiterungen

        from . import views

        erweiterungen.fachliche_app('arbeitszeit')

        # Zeiträume der Datenausgabe (core/datenausgabe).
        for modell, datum in (('arbeitstag', 'datum'),
                              ('monatsabschluss', 'monat'),
                              ('monatslistendokument', 'monat')):
            erweiterungen.datenausgabe(
                f'arbeitszeit.{modell}',
                erweiterungen.Ausgaberegel(datum=datum))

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
        ])

        # admin_view: Anmeldung über die Seite des Admin, die Rechte prüft
        # die View.
        erweiterungen.urls([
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
