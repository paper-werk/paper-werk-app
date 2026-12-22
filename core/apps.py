from django.apps import AppConfig
from django.urls import path, reverse_lazy


class CoreConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "core"
    verbose_name = "Benutzerverwaltung"

    def ready(self):
        """Registriert die Systemprüfungen, den Versand von Ereignissen und die
        Einträge der Seitenleiste.

        Der Import von ``checks`` wirkt über seinen Seiteneffekt: Erst er
        führt die ``@register``-Dekoratoren aus. Ohne ihn findet ``manage.py
        check`` die Prüfungen nicht. ``core/tests/test_allgemein.py`` sichert das über
        ``run_checks()`` ab, ``tests/test_seitenleiste.py`` die Seitenleiste.
        """
        from django.contrib import admin

        from . import (
            checks,  # noqa: F401
            datenausgabeseite,
            erweiterungen,
            webhooks,
        )

        # Versand an die Ereignisregeln (docs/webhooks.md).
        erweiterungen.ereignisempfaenger(webhooks.versenden)

        # Benutzer in der Datenausgabe ohne Passwort und Rechte.
        erweiterungen.datenausgabe("core.user", erweiterungen.Ausgaberegel(
            nur=("id", "username", "first_name", "last_name", "email",
                 "personalnummer", "is_active")))
        erweiterungen.urls([
            path("admin/datenausgabe/",
                 admin.site.admin_view(datenausgabeseite.datenausgabe),
                 name="datenausgabe"),
        ])

        erweiterungen.menue(
            "Übersicht",
            separator=False,
            collapsible=True,
            eintraege=[
                {
                    "title": "Startseite",
                    "icon": "dashboard",
                    "link": reverse_lazy("admin:index"),
                },
            ],
        )
        # Benutzer und Rechte, unabhängig von den Fachapps. ``rang`` stellt
        # die Gruppe ans Ende; ohne ihn stünde sie direkt hinter
        # "Übersicht", die in derselben ready() registriert wird.
        erweiterungen.menue(
            "Verwaltung",
            collapsible=True,
            rang=50,
            eintraege=[
                {
                    "title": "Benutzer",
                    "icon": "person",
                    "link": reverse_lazy("admin:core_user_changelist"),
                    "permission": lambda r: r.user.has_perm("core.view_user"),
                },
                {
                    "title": "Gruppen",
                    "icon": "shield_person",
                    "link": reverse_lazy("admin:auth_group_changelist"),
                    "permission": lambda r: r.user.has_perm("auth.view_group"),
                },
                {
                    "title": "API-Schlüssel",
                    "icon": "key",
                    "link": reverse_lazy("admin:authtoken_tokenproxy_changelist"),
                    "permission": lambda r: r.user.has_perm(
                        "authtoken.view_tokenproxy"
                    ),
                },
                {
                    "title": "Anmeldesperren",
                    "icon": "lock_person",
                    "link": reverse_lazy("admin:axes_accessattempt_changelist"),
                    "permission": lambda r: r.user.has_perm("axes.view_accessattempt"),
                },
                {
                    "title": "Ereignisse",
                    "icon": "campaign",
                    "link": reverse_lazy("admin:core_ereignisregel_changelist"),
                    "permission": lambda r: r.user.has_perm("core.view_ereignisregel"),
                },
                {
                    "title": "Datenausgabe",
                    "icon": "archive",
                    "link": reverse_lazy("datenausgabe"),
                    "permission": lambda r: r.user.is_superuser,
                },
            ],
        )
