"""Browsertests der Leistungserfassung und ihrer Übernahme in Belege."""

from datetime import date, time
from decimal import Decimal

import pytest
from playwright.sync_api import expect

from erfassung import services as erfassung_services
from faktura.models import (
    BelegStatus,
    BelegTyp,
    Katalogposition,
    Kontakt,
    Projekt,
)
from tests.browserhilfen import _anmelden, _auftrag_mit_position


@pytest.mark.django_db(transaction=True)
class TestStundenInDieRechnung:
    """Erfasste Stunden über die Listenaktion und ihre Zwischenseite."""

    def test_die_ausgewaehlten_stunden_landen_auf_einem_rechnungsentwurf(
            self, live_server, page, chefin, kunde):
        projekt = Projekt.objects.create(nummer='2026-042', bezeichnung='Halle',
                                         kunde=kunde)
        leistung = Katalogposition.objects.create(
            bezeichnung='Gesellenstunde', einheit='HUR',
            fester_preis=Decimal('62.00'), kontierbar=True,
            )
        zeile = erfassung_services.zeile_erfassen(
            projekt=projekt, leistung=leistung, benutzer=chefin,
            von=time(7, 0), bis=time(9, 0), beschreibung='Verteiler setzen')

        _anmelden(page, live_server.url)
        page.goto(f'{live_server.url}/admin/erfassung/erfassungszeile/')
        page.check('#action-toggle')
        page.select_option('select[name="action"]', 'in_rechnung')
        page.locator('button[name="index"]').click()
        page.wait_for_load_state('networkidle')
        page.get_by_role('button', name='Übernehmen').click()
        page.wait_for_load_state('networkidle')

        zeile.refresh_from_db()
        assert zeile.abgerechnet_in is not None, 'die Zeile hängt an keiner Rechnung'
        rechnung = zeile.abgerechnet_in.beleg
        assert rechnung.typ == BelegTyp.RECHNUNG
        assert rechnung.status == BelegStatus.ENTWURF
        assert zeile.abgerechnet_in.menge == Decimal('2.000')


@pytest.mark.django_db(transaction=True)
class TestAuftragspositionDerFremdleistung:
    """Nur Auftragspositionen des gewählten Projekts, in der Einzelmaske wie
    in der Eingangsrechnung.

    Regression: Die Einzelmaske zeigte alle Aufträge, weil das Skript nur
    Feldnamen der Eingangsrechnung ("positionen-0-projekt") behandelte und
    nicht "projekt"; erst das Speichern meldete den Fehler.
    """

    @pytest.fixture
    def bestand(self, kunde):
        from erfassung.models import Eingangsrechnung, Fremdleistung

        nord = Projekt.objects.create(nummer='2026-071', bezeichnung='Nord',
                                      kunde=kunde)
        sued = Projekt.objects.create(nummer='2026-072', bezeichnung='Süd',
                                      kunde=kunde)
        labor_nord = _auftrag_mit_position(nord, 'AU-2026-0071', 'Labor Nord')
        labor_sued = _auftrag_mit_position(sued, 'AU-2026-0072', 'Labor Süd')
        lieferant = Kontakt.objects.create(name='ISARTAL', ist_kunde=False,
                                           ist_lieferant=True)
        rechnung = Eingangsrechnung.objects.create(
            lieferant=lieferant, nummer='AL-71', datum=date(2026, 9, 1),
            betrag_netto=Decimal('96.00'))
        fremd = Fremdleistung.objects.create(
            rechnung=rechnung, projekt=nord, bezeichnung='Paket 4711',
            menge=Decimal('1'), einkaufspreis=Decimal('96.00'))
        return {'nord': nord, 'sued': sued, 'labor_nord': labor_nord,
                'labor_sued': labor_sued, 'rechnung': rechnung,
                'fremd': fremd}

    @staticmethod
    def _option(page, feld, position):
        return page.locator(f'select[name="{feld}"] option[value="{position.pk}"]')

    def test_die_einzelmaske_zeigt_nur_das_eigene_projekt(
            self, live_server, page, chefin, bestand):
        _anmelden(page, live_server.url)
        page.goto(f'{live_server.url}/admin/erfassung/fremdleistung/'
                  f'{bestand["fremd"].pk}/change/')
        page.wait_for_load_state('networkidle')

        expect(self._option(page, 'auftragsposition',
                            bestand['labor_nord'])).to_be_enabled()
        expect(self._option(page, 'auftragsposition',
                            bestand['labor_sued'])).to_be_disabled()

    def test_nach_dem_projektwechsel_die_positionen_des_neuen(
            self, live_server, page, chefin, bestand):
        _anmelden(page, live_server.url)
        page.goto(f'{live_server.url}/admin/erfassung/fremdleistung/'
                  f'{bestand["fremd"].pk}/change/')
        page.wait_for_load_state('networkidle')

        # Das Projekt ist ein Select2-Autocomplete, gewählt über die
        # Oberfläche, weil es sonst kein Event auslöst.
        page.locator('#id_projekt + .select2 .select2-selection').click()
        page.locator('.select2-search__field').fill('Süd')
        page.locator('.select2-results__option', has_text='Süd').first.click()

        expect(self._option(page, 'auftragsposition',
                            bestand['labor_sued'])).to_be_enabled()
        expect(self._option(page, 'auftragsposition',
                            bestand['labor_nord'])).to_be_disabled()

    def test_in_der_eingangsrechnung_je_zeile(self, live_server, page,
                                               chefin, bestand):
        _anmelden(page, live_server.url)
        page.goto(f'{live_server.url}/admin/erfassung/eingangsrechnung/'
                  f'{bestand["rechnung"].pk}/change/')
        page.wait_for_load_state('networkidle')

        expect(self._option(page, 'positionen-0-auftragsposition',
                            bestand['labor_nord'])).to_be_enabled()
        expect(self._option(page, 'positionen-0-auftragsposition',
                            bestand['labor_sued'])).to_have_count(0)

    def test_projektwechsel_in_der_zeile(self, live_server, page, chefin,
                                         bestand):
        """Die Position des alten Projekts verschwindet aus dem Feld, gewählt
        und gesichert wird die des neuen."""
        fremd = bestand['fremd']
        fremd.auftragsposition = bestand['labor_nord']
        fremd.save()
        _anmelden(page, live_server.url)
        page.goto(f'{live_server.url}/admin/erfassung/eingangsrechnung/'
                  f'{bestand["rechnung"].pk}/change/')
        page.wait_for_load_state('networkidle')
        position = 'select[name="positionen-0-auftragsposition"]'
        expect(page.locator(position)).to_have_value(
            str(bestand['labor_nord'].pk))

        page.locator('#id_positionen-0-projekt + .select2 '
                     '.select2-selection').click()
        page.locator('.select2-search__field').fill('Süd')
        page.locator('.select2-results__option', has_text='Süd').first.click()

        expect(page.locator(position)).to_have_value('')
        expect(page.locator(f'{position} + .select2')
               ).not_to_contain_text('Labor Nord')

        page.locator(f'{position} + .select2 .select2-selection').click()
        page.locator('.select2-results__option', has_text='Labor Süd').click()
        page.get_by_role('button', name='Sichern', exact=True).click()
        page.wait_for_load_state('networkidle')

        fremd.refresh_from_db()
        assert fremd.auftragsposition == bestand['labor_sued']

    LANGER_TEXT = ('Erarbeiten eines Konzepts zur Reduktion der notwendigen '
                   'Unterfangungsmaßnahmen an den angrenzenden Bauwerken '
                   'einschließlich Untersuchung aller Lösungsmöglichkeiten')

    def test_lange_positionen_bleiben_im_fenster(self, live_server, page,
                                                 chefin, bestand):
        """Die Trefferliste läuft nicht aus dem Fenster, der Text bricht um,
        nur das Projekt der Zeile steht zur Wahl."""
        page.set_viewport_size({'width': 1280, 'height': 900})
        _auftrag_mit_position(bestand['nord'], 'AU-2026-0073', self.LANGER_TEXT)
        _anmelden(page, live_server.url)
        page.goto(f'{live_server.url}/admin/erfassung/eingangsrechnung/'
                  f'{bestand["rechnung"].pk}/change/')
        page.wait_for_load_state('networkidle')

        feld = page.locator('select[name="positionen-0-auftragsposition"]'
                            ' + .select2 .select2-selection')
        feld.click()

        liste = page.locator('.select2-dropdown.pw-suchauswahl')
        expect(liste).to_be_visible()
        kasten = liste.bounding_box()
        assert kasten['x'] + kasten['width'] <= 1280
        assert kasten['width'] > feld.bounding_box()['width']
        lang = liste.locator('.select2-results__option',
                             has_text='Unterfangungsmaßnahmen')
        expect(lang).to_contain_text('Lösungsmöglichkeiten')
        expect(lang).not_to_contain_text('2026-071')
        assert lang.bounding_box()['height'] > 40, 'der Text bricht nicht um'
        expect(liste.locator('.select2-results__option',
                             has_text='Labor Süd')).to_have_count(0)

    def test_die_tabelle_passt_auf_den_bildschirm(self, live_server, page,
                                                  chefin, bestand):
        """Regression: Betrag und Abrechnungsstand lagen rechts außerhalb,
        und das Projekt schrumpfte auf wenige Pixel."""
        page.set_viewport_size({'width': 1366, 'height': 900})
        fremd = bestand['fremd']
        fremd.bezeichnung = self.LANGER_TEXT
        fremd.save()
        _anmelden(page, live_server.url)
        page.goto(f'{live_server.url}/admin/erfassung/eingangsrechnung/'
                  f'{bestand["rechnung"].pk}/change/')
        page.wait_for_load_state('networkidle')

        breite, platz = page.evaluate(
            """() => {
                const tabelle = document.querySelector(
                    '[name="positionen-0-menge"]').closest('table');
                return [tabelle.scrollWidth, tabelle.parentElement.clientWidth];
            }""")
        assert breite <= platz
        assert page.locator('#id_positionen-0-projekt + .select2'
                            ).bounding_box()['width'] > 120
        assert page.locator('[name="positionen-0-bezeichnung"]'
                            ).bounding_box()['width'] > 500

    def test_entfernte_zeile_laesst_die_bezeichnungen_an_ihrer_zeile(
            self, live_server, page, chefin, bestand):
        """Die Bezeichnung steht in einer eigenen Tabellenzeile und rückt mit
        der übrigen auf (zeile_entfernen.js)."""
        _anmelden(page, live_server.url)
        page.goto(f'{live_server.url}/admin/erfassung/eingangsrechnung/'
                  f'{bestand["rechnung"].pk}/change/')
        page.wait_for_load_state('networkidle')
        page.get_by_text('Fremdleistung hinzufügen').click()
        for nummer in (1, 2):
            page.fill(f'[name="positionen-{nummer}-bezeichnung"]',
                      f'Paket {nummer}')
            page.fill(f'[name="positionen-{nummer}-menge"]', str(nummer))

        page.locator('tbody:has([name="positionen-1-menge"]) td.delete a, '
                     'tbody:has([name="positionen-1-menge"]) td.delete div'
                     ).first.click()

        expect(page.locator('[name="positionen-1-bezeichnung"]')
               ).to_have_value('Paket 2')
        expect(page.locator('[name="positionen-1-menge"]')
               ).to_have_value('2')

    def test_neue_zeile_hat_die_suchauswahl(self, live_server, page, chefin,
                                            bestand):
        _anmelden(page, live_server.url)
        page.goto(f'{live_server.url}/admin/erfassung/eingangsrechnung/'
                  f'{bestand["rechnung"].pk}/change/')
        page.wait_for_load_state('networkidle')
        vorhanden = page.locator('select[name$="-auftragsposition"]'
                                 '.select2-hidden-accessible').count()

        page.get_by_text('Fremdleistung hinzufügen').click()

        expect(page.locator('select[name$="-auftragsposition"]'
                            '.select2-hidden-accessible')).to_have_count(
            vorhanden + 1)
        expect(page.locator('select[name*="__prefix__"]'
                            '.select2-hidden-accessible')).to_have_count(0)


@pytest.mark.django_db(transaction=True)
class TestErfassungsmaske:
    """Erfassungsmaske: Von und Bis teilen die Breite eines Felds, "Bis"
    endet bündig mit den anderen."""

    def test_von_bis_auf_der_breite_eines_feldes(self, live_server, page,
                                                 chefin):
        page.set_viewport_size({'width': 1600, 'height': 1000})
        _anmelden(page, live_server.url)
        page.goto(f'{live_server.url}/admin/erfassung/erfassungszeile/add/')
        # Sonst erst nach Wahl einer Leistung sichtbar.
        page.evaluate("document.querySelectorAll('.field-line[x-show]')"
                      ".forEach(e => e.style.display = '')")

        def kasten(selektor):
            return page.locator(selektor).bounding_box()

        datum = kasten('#id_datum')
        von = kasten('#id_von')
        bis = kasten('#id_bis')
        rechts = datum['x'] + datum['width']
        assert abs(von['x'] - datum['x']) <= 1
        assert abs(von['y'] - bis['y']) <= 1
        assert abs(bis['x'] + bis['width'] - rechts) <= 1
        assert von['x'] + von['width'] < bis['x']

    def test_das_uhrzeitfeld_des_browsers(self, live_server, page, chefin):
        """Eingegebene Uhrzeit wird als HH:MM gesendet."""
        _anmelden(page, live_server.url)
        page.goto(f'{live_server.url}/admin/erfassung/erfassungszeile/add/')

        assert page.locator('#id_von').get_attribute('type') == 'time'
        assert page.locator('.field-von .clock-icon').count() == 0


@pytest.mark.django_db(transaction=True)
class TestAuswahlMitSuche:
    """Projekt und Auftragsposition der Erfassungsmaske mit Select2-Suche
    (suchauswahl.js): Filterung nach Projekt und Ein- und Ausblenden der
    Felder bleiben erhalten."""

    @pytest.fixture
    def bestand(self, kunde):
        nord = Projekt.objects.create(nummer='2026-071', bezeichnung='Nord',
                                      kunde=kunde)
        sued = Projekt.objects.create(nummer='2026-072', bezeichnung='Süd',
                                      kunde=kunde)
        return {
            'labor_nord': _auftrag_mit_position(nord, 'AU-2026-0071',
                                                'Labor Nord'),
            'labor_sued': _auftrag_mit_position(sued, 'AU-2026-0072',
                                                'Labor Süd'),
        }

    def test_projekt_per_tastatur_dann_position_des_projekts(
            self, live_server, page, chefin, bestand):
        _anmelden(page, live_server.url)
        page.goto(f'{live_server.url}/admin/erfassung/erfassungszeile/add/')
        page.wait_for_load_state('networkidle')

        # Tippen auf dem geschlossenen Feld öffnet die Suche.
        page.locator('#id_projekt + .select2 .select2-selection').focus()
        page.keyboard.type('Süd')
        expect(page.locator('.select2-search__field')).to_have_value('Süd')
        page.keyboard.press('Enter')
        expect(page.locator('#id_projekt')).to_have_value(
            str(bestand['labor_sued'].beleg.projekt_id))

        page.locator('#id_auftragsposition + .select2 .select2-selection'
                     ).click()
        treffer = page.locator('.select2-results__option')
        expect(treffer.filter(has_text='Labor Süd')).to_have_count(1)
        expect(treffer.filter(has_text='Labor Nord')).to_have_count(0)
        treffer.filter(has_text='Labor Süd').click()

        # Alpine hat das native change erhalten: Zeit und Menge erscheinen,
        # die Katalogleistung entfällt.
        expect(page.locator('#id_menge')).to_be_visible()
        expect(page.locator('#id_von')).to_be_visible()
        expect(page.locator('.field-leistung')).to_be_hidden()

    def test_schnell_getippte_zeichen_gehen_nicht_verloren(
            self, live_server, page, chefin, bestand):
        """Tastendrücke, die das geschlossene Feld erreichen, bevor der Fokus
        im Suchfeld liegt, hängen an, statt zu überschreiben. Ausgelöst in
        einem Aufruf, damit der Fokus nicht dazwischen wechseln kann."""
        _anmelden(page, live_server.url)
        page.goto(f'{live_server.url}/admin/erfassung/erfassungszeile/add/')
        page.wait_for_load_state('networkidle')

        page.evaluate('''() => {
            const feld = document.querySelector(
                '#id_projekt + .select2 .select2-selection');
            for (const taste of ['S', 'ü', 'd']) {
                feld.dispatchEvent(new KeyboardEvent(
                    'keydown', {key: taste, bubbles: true}));
            }
        }''')

        expect(page.locator('.select2-search__field')).to_have_value('Süd')

    def test_projektwechsel_leert_die_position(self, live_server, page,
                                                chefin, bestand):
        _anmelden(page, live_server.url)
        page.goto(f'{live_server.url}/admin/erfassung/erfassungszeile/add/')
        page.wait_for_load_state('networkidle')

        for feld, suchtext in (('projekt', 'Nord'),
                               ('auftragsposition', 'Labor Nord'),
                               ('projekt', 'Süd')):
            page.locator(f'#id_{feld} + .select2 .select2-selection').click()
            page.locator('.select2-search__field').fill(suchtext)
            page.locator('.select2-results__option',
                         has_text=suchtext).first.click()

        expect(page.locator('#id_auftragsposition')).to_have_value('')
        expect(page.locator('#id_auftragsposition + .select2')
               ).not_to_contain_text('Labor Nord')


@pytest.mark.django_db(transaction=True)
def test_verkaufspreis_im_dialog_wie_gespeichert(live_server, page, chefin,
                                                 kunde):
    """Der Dialog „In Angebot übernehmen“ zeigt dieselben Beträge, die der
    Server speichert (R-226), auch bei Aufschlägen mit Kommastellen."""
    from erfassung.models import Fremdangebot, Fremdangebotsposition
    from faktura.formate import geld
    from faktura.models import Beleg
    from faktura.services import belegsummen

    projekt = Projekt.objects.create(nummer='2026-073', bezeichnung='Dach',
                                     kunde=kunde)
    angebot = Fremdangebot.objects.create(
        projekt=projekt, lieferant_gelesen='Huber', geprueft=True)
    for menge, preis in (('600', '0.6850'), ('3', '1.0050'),
                         ('14.5', '64.8000'), ('7', '33.3333'),
                         # Wird eine Pauschale über 38,20.
                         ('10000', '0.0034')):
        Fremdangebotsposition.objects.create(
            angebot=angebot, bezeichnung=preis, menge=Decimal(menge),
            einzelpreis=Decimal(preis))

    _anmelden(page, live_server.url)
    page.goto(f'{live_server.url}/admin/erfassung/fremdangebot/{angebot.pk}/'
              f'in-angebot/')
    page.fill('#id_aufschlag', '12.35')
    angezeigt = page.locator('[data-verkauf]').all_inner_texts()
    summe = page.locator('[data-summe]').inner_text()
    page.locator('button[type="submit"]:has-text("Übernehmen")').click()
    page.wait_for_url('**/faktura/angebot/**')

    beleg = Beleg.objects.get(typ=BelegTyp.ANGEBOT)
    assert angezeigt == [
        'pauschal' if p.einheit == 'LS' else geld(p.einzelpreis)
        for p in beleg.positionen.all()]
    assert angezeigt[-1] == 'pauschal'
    assert summe == f'{geld(belegsummen(beleg).netto)} €'
