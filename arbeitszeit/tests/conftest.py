import pytest


@pytest.fixture(autouse=True)
def eigenes_medienverzeichnis(settings, tmp_path):
    """PDFs des Monatsabschlusses in einem temporären Verzeichnis, nicht in
    media/."""
    settings.MEDIA_ROOT = tmp_path


@pytest.fixture(autouse=True)
def ohne_archiv(settings):
    """Archivierung aus, auch wenn die lokale .env sie einschaltet; Tests mit
    Archiv setzen sie über die Fixture ``eingerichtet``."""
    settings.PAPERLESS_ARCHIVIERUNG = False
