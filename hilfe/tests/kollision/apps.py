"""Test-App, deren Hilfetexte mit Ankern des Kerns kollidieren, siehe
``hilfe/tests/test_zusatz.py``."""

from django.apps import AppConfig


class KollisionConfig(AppConfig):
    name = 'hilfe.tests.kollision'
    label = 'hilfe_kollision'
