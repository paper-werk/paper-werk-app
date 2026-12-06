"""Test-App mit Hilfetexten, als Zusatz-App eingebunden in
``hilfe/tests/test_zusatz.py``."""

from django.apps import AppConfig


class ZusatzConfig(AppConfig):
    name = 'hilfe.tests.zusatz'
    label = 'hilfe_zusatz'
