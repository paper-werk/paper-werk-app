"""Vorschau des Katalogimports im Browser."""
import io

import pytest
from import_export.formats import base_formats
from playwright.sync_api import expect
from tablib import Dataset

from faktura.models import Katalogposition, Kontakt
from tests.browserhilfen import _anmelden


@pytest.mark.django_db(transaction=True)
def test_importieren_erst_nach_bestaetigtem_ausblenden(live_server, page,
                                                     chefin):
    lieferant = Kontakt.anlegen(nummer='K-7', name='Baustoffe Beispiel GmbH',
                                ist_lieferant=True)
    for nummer in ('1', '2'):
        Katalogposition.objects.create(
            lieferant=lieferant, fremdschluessel=nummer, kontierbar=False,
            bezeichnung=f'Artikel {nummer}', einkaufspreis=10)
    tabelle = Dataset(
        ('1', 'Artikel 1', 'Stk', 11),
        headers=['artikelnummer', 'bezeichnung', 'einheit', 'einkaufspreis'])
    datei = io.BytesIO(base_formats.XLSX().export_data(tabelle))

    _anmelden(page, live_server.url)
    page.goto(f'{live_server.url}/admin/faktura/katalogposition/import/')
    page.select_option('#id_lieferant', str(lieferant.pk))
    page.check('#id_vollstaendig')
    page.set_input_files('input[type=file]', {
        'name': 'liste.xlsx', 'buffer': datei.getvalue(),
        'mimeType': 'application/vnd.openxmlformats-officedocument'
                    '.spreadsheetml.sheet'})
    page.get_by_role('button', name='Vorschau').click()

    importieren = page.get_by_role('button', name='Importieren')
    haken = page.locator('[name=ausblenden_bestaetigt]')
    expect(importieren).to_be_disabled()
    haken.check()
    expect(importieren).to_be_enabled()
    haken.uncheck()
    expect(importieren).to_be_disabled()
    haken.check()
    importieren.click()
    page.wait_for_url('**/katalogposition/')
    assert Katalogposition.objects.auswaehlbar().count() == 1
