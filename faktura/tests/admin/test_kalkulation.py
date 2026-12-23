"""Seite der Kalkulation, Link an der Position, Rechnen während der Eingabe,
Vorlagen. Die Rechenregeln prüft ``faktura/tests/test_kalkulation.py``."""

from decimal import Decimal as D

import pytest
from django.urls import reverse

from faktura import ereignisse, services
from faktura.models import (
    Beleg,
    Belegposition,
    BelegTyp,
    Firma,
    Kalkulationsvorlage,
    Kalkulationszeile,
    Katalogposition,
    Positionskalkulation,
    Vorlagenzeile,
    Zeilenart,
)
from faktura.tests.test_gleichzeitig import formulardaten

pytestmark = pytest.mark.django_db

NEU = 'admin:faktura_positionskalkulation_add'
SEITE = 'admin:faktura_positionskalkulation_change'
RECHNEN = 'admin:faktura_positionskalkulation_rechnen'


def maskendaten(antwort) -> dict:
    """POST-Daten der angezeigten Maske, unverändert."""
    daten = formulardaten(antwort, antwort.context['opts'].model_name)
    del daten['_save']
    return {name: werte[0] if len(werte) == 1 else werte
            for name, werte in daten.items()}


@pytest.fixture
def angebot(kunde, firma):
    Firma.objects.update(aufschlag_vorgabe=D('20'))
    return services.beleg_anlegen(
        kunde=kunde, typ=BelegTyp.ANGEBOT, betreff='Innenausbau')


@pytest.fixture
def position(angebot):
    return services.position_hinzufuegen(
        beleg=angebot, bezeichnung='Einbaukästen', menge=D('20'),
        einzelpreis=D('15.00'), steuersatz='19.00', position='10')


def _neu(position) -> str:
    return f'{reverse(NEU)}?position={position.pk}'


#: Beispiel A in drei Zeilen: 2,7000 + 0,3000 + 36,7800 = 39,78.
EINGABEN = {
    'material-TOTAL_FORMS': '2',
    'material-0-bezeichnung': 'Dreischichtplatte',
    'material-0-menge': '0,15*0,15*5', 'material-0-preis': '20',
    'material-0-bezug': 'einheit', 'material-0-einheit': 'MTK',
    'material-0-verschnitt': '', 'material-0-zuschlag': '',
    'material-1-reihenfolge': '1', 'material-1-bezeichnung': 'Schrauben',
    'material-1-menge': '1', 'material-1-preis': '5,00',
    'material-1-bezug': 'gesamt', 'material-1-einheit': 'LS',
    'lohn-0-bezeichnung': 'Kästen bauen, Ausschnitte, Montage, Löcher',
    'lohn-0-menge': '6+2+3+1', 'lohn-0-preis': '61,30',
    'lohn-0-bezug': 'gesamt', 'lohn-0-einheit': 'HUR',
}


@pytest.fixture
def kalkulation(leitung, position):
    """Über die Maske angelegt."""
    daten = maskendaten(leitung.get(_neu(position))) | EINGABEN
    antwort = leitung.post(_neu(position), daten | {'_continue': '1'})
    assert antwort.status_code == 302, antwort.context['errors']
    return Positionskalkulation.objects.get()


def _seite(kalkulation) -> str:
    return reverse(SEITE, args=[kalkulation.pk])


def _preis(position) -> D:
    return Belegposition.objects.get(pk=position.pk).einzelpreis


class TestAnlegenUndSichern:
    def test_der_aufruf_legt_nichts_an(self, leitung, position):
        antwort = leitung.get(_neu(position))

        assert antwort.status_code == 200
        assert antwort.context['adminform'].form.initial['menge'] == 20
        assert antwort.context['adminform'].form.initial[
            'zuschlag_material'] == 20
        assert not Positionskalkulation.objects.exists()

    def test_sichern_schreibt_zeilen_und_preis(self, kalkulation, position):
        material = kalkulation.zeilen.filter(abschnitt='material')
        assert [(z.bezeichnung, z.menge, z.menge_ansatz, z.preis)
                for z in material] == [
            ('Dreischichtplatte', D('0.1125'), '0,15*0,15*5', D('20')),
            ('Schrauben', D('1'), '', D('5'))]
        lohn = kalkulation.zeilen.get(abschnitt='lohn')
        assert (lohn.menge, lohn.menge_ansatz) == (D('12'), '6+2+3+1')
        assert _preis(position) == D('39.78')

    def test_verlauf_und_ereignis_am_beleg(
            self, leitung, position, monkeypatch):
        gemeldet = []
        monkeypatch.setattr(ereignisse, 'melden', lambda aktion, beleg:
                            gemeldet.append((aktion, beleg.pk)))
        daten = maskendaten(leitung.get(_neu(position))) | EINGABEN
        leitung.post(_neu(position), daten | {'_continue': '1'})
        beleg = position.beleg_id

        assert gemeldet == [(ereignisse.GEAENDERT, beleg)]
        verlauf = leitung.get(
            reverse('admin:faktura_angebot_history', args=[beleg]))
        assert '39,78' in verlauf.content.decode()

        # Unverändert gesichert, gleicher Preis.
        seite = _seite(Positionskalkulation.objects.get())
        leitung.post(seite, maskendaten(leitung.get(seite)))
        assert len(gemeldet) == 1

    def test_sichern_fuehrt_zum_beleg_mit_listenfilter(
            self, leitung, position):
        adresse = _neu(position) + '&_changelist_filters=status%3Dentwurf'
        daten = maskendaten(leitung.get(adresse)) | EINGABEN

        antwort = leitung.post(adresse, daten | {'_save': '1'})

        ziel = reverse('admin:faktura_angebot_change',
                       args=[position.beleg_id])
        assert antwort['Location'].startswith(ziel)
        assert '_changelist_filters=status%3Dentwurf' in antwort['Location']

    def test_zweites_anlegen_fuehrt_auf_die_vorhandene(
            self, leitung, position):
        daten = maskendaten(leitung.get(_neu(position))) | EINGABEN
        leitung.post(_neu(position), daten)
        vorhandene = Positionskalkulation.objects.get()

        assert leitung.get(_neu(position))['Location'] == _seite(vorhandene)
        antwort = leitung.post(_neu(position), daten | {
            'material-0-preis': '99'})

        assert antwort['Location'] == _seite(vorhandene)
        assert Positionskalkulation.objects.count() == 1
        assert _preis(position) == D('39.78')

    @pytest.mark.parametrize('abfrage', ['', '?position=', '?position=x',
                                         '?position=999999'])
    def test_ohne_position_keine_seite(self, leitung, abfrage):
        assert leitung.get(reverse(NEU) + abfrage).status_code == 404

    def test_titel_und_rechnung_werden_abgewiesen(
            self, leitung, kunde, angebot):
        titel = services.position_hinzufuegen(
            beleg=angebot, bezeichnung='Titel', menge=D('0'),
            einzelpreis=D('0'), steuersatz='19.00', zeilenart=Zeilenart.TITEL)
        rechnung = services.position_hinzufuegen(
            beleg=services.beleg_anlegen(
                kunde=kunde, typ=BelegTyp.RECHNUNG, betreff='X'),
            bezeichnung='Leistung', menge=D('1'), einzelpreis=D('1'),
            steuersatz='19.00')
        for position in (titel, rechnung):
            assert leitung.get(_neu(position)).status_code == 302

    def test_loeschen_fuehrt_zum_beleg_und_laesst_den_preis(
            self, leitung, kalkulation, position):
        antwort = leitung.post(
            reverse('admin:faktura_positionskalkulation_delete',
                    args=[kalkulation.pk]), {'post': 'yes'})

        assert antwort['Location'] == reverse(
            'admin:faktura_angebot_change', args=[position.beleg_id])
        assert not Positionskalkulation.objects.exists()
        assert _preis(position) == D('39.78')

    def test_zu_grosser_preis_sichert_nichts(
            self, leitung, kalkulation, position):
        seite = _seite(kalkulation)
        daten = maskendaten(leitung.get(seite)) | {
            'material-0-menge': '9999999', 'material-0-preis': '9999999999'}

        antwort = leitung.post(seite, daten, follow=True)

        assert antwort.status_code == 200
        assert _preis(position) == D('39.78')
        assert kalkulation.zeilen.get(
            bezeichnung='Dreischichtplatte').preis == D('20')


class TestRechenansatz:
    def _aendern(self, client, kalkulation, **felder):
        seite = _seite(kalkulation)
        daten = maskendaten(client.get(seite))
        daten |= {name.replace('__', '-'): wert
                  for name, wert in felder.items()}
        antwort = client.post(seite, daten | {'_continue': '1'})
        zeile = kalkulation.zeilen.get(bezeichnung='Dreischichtplatte')
        return antwort, zeile

    def test_unveraendert_bleibt_er_erhalten(self, leitung, kalkulation):
        """Im Feld steht das Ergebnis, die Rechnung im Hidden Input."""
        daten = maskendaten(leitung.get(_seite(kalkulation)))
        assert daten['material-0-menge'] == '0,1125'
        assert daten['material-0-menge_ansatz'] == '0,15*0,15*5'

        _, zeile = self._aendern(leitung, kalkulation,
                                 material__0__bemerkung='fünf Seiten')

        assert zeile.bemerkung == 'fünf Seiten'
        assert (zeile.menge, zeile.menge_ansatz) == (
            D('0.1125'), '0,15*0,15*5')

    def test_eine_andere_zahl_verwirft_ihn(self, leitung, kalkulation):
        _, zeile = self._aendern(leitung, kalkulation,
                                 material__0__menge='0,2')
        assert (zeile.menge, zeile.menge_ansatz) == (D('0.2'), '')

    def test_rechnung_mit_gleichem_ergebnis_wird_gespeichert(
            self, leitung, kalkulation):
        _, zeile = self._aendern(leitung, kalkulation,
                                 material__0__menge='0,45/4')
        assert (zeile.menge, zeile.menge_ansatz) == (D('0.1125'), '0,45/4')

    @pytest.mark.parametrize('eingabe', ['1.250', '4+', '5/0', '3-5'])
    def test_fehler_stehen_am_feld(self, leitung, kalkulation, eingabe):
        antwort, zeile = self._aendern(leitung, kalkulation,
                                       material__0__menge=eingabe)

        material = antwort.context['inline_admin_formsets'][0].formset
        assert list(material.forms[0].errors) == ['menge']
        assert zeile.menge == D('0.1125')


class TestZeilen:
    def test_neue_zeilen_stehen_hinten(self, leitung, kalkulation):
        """Eine leere Zeile mit laufender Nummer (nach dem Verschieben)
        bleibt leer."""
        seite = _seite(kalkulation)
        daten = maskendaten(leitung.get(seite)) | {
            'material-0-reihenfolge': '1', 'material-1-reihenfolge': '0',
            'material-2-reihenfolge': '2', 'material-2-bezeichnung': 'Leim',
            'material-2-menge': '1', 'material-2-preis': '3',
            'lohn-1-reihenfolge': '1'}
        assert leitung.post(seite, daten).status_code == 302

        assert [z.bezeichnung for z in kalkulation.zeilen.filter(
            abschnitt='material')] == ['Schrauben', 'Dreischichtplatte',
                                       'Leim']
        assert kalkulation.zeilen.filter(abschnitt='lohn').count() == 1

    def test_ohne_preis_ein_fehler(self, leitung, kalkulation):
        seite = _seite(kalkulation)
        daten = maskendaten(leitung.get(seite)) | {
            'material-2-bezeichnung': 'Leim', 'material-2-menge': '1'}

        antwort = leitung.post(seite, daten)

        material = antwort.context['inline_admin_formsets'][0].formset
        assert list(material.forms[2].errors) == ['preis']

    def test_versionskonflikt(self, leitung, kalkulation, position):
        seite = _seite(kalkulation)
        daten = maskendaten(leitung.get(seite))
        assert leitung.post(
            seite, daten | {'lohn-0-menge': '10'}).status_code == 302
        gesichert = _preis(position)

        antwort = leitung.post(seite, daten | {'lohn-0-menge': '20'})

        assert antwort.context['adminform'].form.has_error(
            '__all__', 'version_konflikt')
        assert _preis(position) == gesichert


class TestKatalog:
    @pytest.fixture
    def artikel(self):
        return {
            'einkauf': Katalogposition.objects.create(
                bezeichnung='KVH 8/20', einheit='MTQ',
                einkaufspreis=D('412.5000'), aufschlag=D('30')),
            'verkauf': Katalogposition.objects.create(
                bezeichnung='Winkel', einheit='C62', fester_preis=D('4.50')),
            'stunde': Katalogposition.objects.create(
                bezeichnung='Geselle', einheit='HUR',
                fester_preis=D('58.00')),
        }

    @pytest.mark.parametrize('name, prefix, preis, zuschlag', [
        ('einkauf', 'material-2', '412.5', None),
        ('verkauf', 'material-2', '4.5', D('0')),
        ('stunde', 'lohn-1', '58', None)])
    def test_uebernahme_beim_sichern(self, leitung, kalkulation, artikel,
                                     name, prefix, preis, zuschlag):
        seite = _seite(kalkulation)
        daten = maskendaten(leitung.get(seite)) | {
            f'{prefix}-katalog': str(artikel[name].pk),
            f'{prefix}-menge': '1'}
        assert leitung.post(seite, daten).status_code == 302

        zeile = kalkulation.zeilen.get(katalogposition=artikel[name])
        assert zeile.bezeichnung == artikel[name].bezeichnung
        assert zeile.einheit == artikel[name].einheit
        assert (zeile.preis, zeile.zuschlag) == (D(preis), zuschlag)

    def test_eingaben_gehen_vor(self, leitung, kalkulation, artikel):
        seite = _seite(kalkulation)
        daten = maskendaten(leitung.get(seite)) | {
            'material-2-katalog': str(artikel['einkauf'].pk),
            'material-2-menge': '1', 'material-2-preis': '400',
            'material-2-bezeichnung': 'KVH Sparren'}
        leitung.post(seite, daten)

        zeile = kalkulation.zeilen.get(katalogposition=artikel['einkauf'])
        assert (zeile.bezeichnung, zeile.preis) == ('KVH Sparren', D('400'))

    def test_suche_zeigt_den_einkaufspreis_nur_mit_recht(
            self, client, konto, artikel):
        from core import gruppen
        url = reverse('admin:faktura_katalogposition_suche')
        preise = {}
        for gruppe in (gruppen.PROJEKTLEITUNG, gruppen.BUERO):
            client.force_login(konto(gruppe, str(len(preise))))
            treffer = client.get(url, {'term': 'KVH', 'einkauf': '1'}).json()
            preise[gruppe] = treffer['results'][0]['preis']

        assert '412,50' in preise[gruppen.PROJEKTLEITUNG]
        assert '412,50' not in preise[gruppen.BUERO]


class TestRechnen:
    def _rechnen(self, client, kalkulation, **felder):
        daten = maskendaten(client.get(_seite(kalkulation)))
        daten |= {n.replace('__', '-'): w for n, w in felder.items()}
        antwort = client.post(
            reverse(RECHNEN, args=[kalkulation.pk]), daten)
        assert antwort.status_code == 200
        return daten, antwort.json()

    def test_wie_nach_dem_sichern_ohne_schreiben(
            self, leitung, kalkulation, position):
        daten, antwort = self._rechnen(
            leitung, kalkulation, material__0__menge='0,25', menge='10',
            zuschlag_material='10')

        # 0,25 × 22 + 5,5 / 10 = 6,05; Lohn 735,60 / 10 = 73,56.
        assert antwort['werte']['einheitspreis'] == '79,61 EUR'
        # Für die Menge der Position, nicht die kalkulierte.
        assert antwort['werte']['gesamt'] == '1.592,20 EUR'
        assert antwort['werte']['abweichung'] == '-39,83 EUR'
        assert antwort['zeilen']['material-0']['betrag'] == '5,5000'
        assert _preis(position) == D('39.78')
        kalkulation.refresh_from_db()
        assert kalkulation.menge == 20

        leitung.post(_seite(kalkulation), daten)
        assert _preis(position) == D('79.61')

    def test_vor_dem_anlegen(self, leitung, position):
        daten = maskendaten(leitung.get(_neu(position))) | EINGABEN

        antwort = leitung.post(
            f'{reverse(RECHNEN)}?position={position.pk}', daten).json()

        assert antwort['werte']['einheitspreis'] == '39,78 EUR'
        assert antwort['zeilen']['lohn-0']['menge'] == '12'
        assert antwort['zeilen']['lohn-0']['menge_ansatz'] == '6+2+3+1'
        assert not Positionskalkulation.objects.exists()

    def test_unvollstaendige_zeilen_zaehlen_nicht(self, leitung, kalkulation):
        _, antwort = self._rechnen(
            leitung, kalkulation, material__0__menge='4*(',
            material__2__bezeichnung='Leim')

        assert antwort['unvollstaendig'] == 2
        assert list(antwort['zeilen']['material-0']['fehler']) == ['menge']
        # Fehlende Angaben sind während der Eingabe keine Fehler.
        assert antwort['zeilen']['material-2']['fehler'] == {}
        assert antwort['werte']['einheitspreis'] == '37,08 EUR'

    def test_geloeschte_zeilen_zaehlen_nicht(self, leitung, kalkulation):
        _, antwort = self._rechnen(leitung, kalkulation,
                                   **{'lohn-0-DELETE': 'on'})
        assert antwort['werte']['summe_lohn'] == '0,0000'
        assert antwort['unvollstaendig'] == 0

    def test_kalkulierte_menge_null(self, leitung, kalkulation):
        _, antwort = self._rechnen(leitung, kalkulation, menge='0')
        assert 'menge' in antwort['fehler']
        assert 'werte' not in antwort

    def test_auswahl_im_katalog_ueberschreibt_die_zeile(
            self, leitung, kalkulation):
        artikel = Katalogposition.objects.create(
            bezeichnung='KVH 8/20', einheit='MTQ', einkaufspreis=D('412.5'))
        _, antwort = self._rechnen(
            leitung, kalkulation, _uebernehmen='material-2',
            **{'material-2-katalog': str(artikel.pk),
               'material-2-bezeichnung': 'vorige Auswahl',
               'material-2-preis': '1,00', 'material-2-zuschlag': '0',
               'material-2-menge': '0,08*0,2'})

        zeile = antwort['zeilen']['material-2']
        assert zeile['katalog'] == {
            'bezeichnung': 'KVH 8/20', 'einheit': 'MTQ',
            'einheit_anzeige': 'm³', 'preis': '412,50', 'preis_ansatz': '',
            'zuschlag': ''}
        # 0,016 × 495
        assert zeile['betrag'] == '7,9200'

    def test_nur_per_post(self, leitung, kalkulation):
        assert leitung.get(
            reverse(RECHNEN, args=[kalkulation.pk])).status_code == 405


class TestLinkAnDerPosition:
    def _links(self, client, beleg, art='angebot') -> str:
        seite = client.get(reverse(f'admin:faktura_{art}_change',
                                   args=[beleg.pk]))
        inline = next(g for g in seite.context['inline_admin_formsets']
                      if g.formset.prefix == 'positionen')
        return ' '.join(
            str(inline.opts.kalkulationsverweis(f.instance))
            for f in inline.formset.initial_forms)

    def test_stand_an_der_position(self, leitung, kalkulation, position):
        beleg = position.beleg
        assert '>Kalkulation 39,78 EUR<' in self._links(leitung, beleg)

        zeile = Belegposition.objects.get(pk=position.pk)
        zeile.einzelpreis, zeile.menge = D('41.00'), D('25')
        zeile.save()

        text = self._links(leitung, beleg)
        assert '39,78 EUR' in text
        assert '1,22 EUR' in text
        assert '20 ' in text

    def test_ohne_kalkulation(self, leitung, position):
        url = reverse('admin:faktura_angebot_kalkulation',
                      args=[position.beleg_id, position.pk])
        assert f'href="{url}"' in self._links(leitung, position.beleg)
        assert leitung.get(url)['Location'] == _neu(position)

    def test_nicht_an_titel_und_zuschlag(self, leitung, angebot):
        for art in (Zeilenart.TITEL, Zeilenart.TEXT, Zeilenart.ZUSCHLAG):
            services.position_hinzufuegen(
                beleg=angebot, bezeichnung='Zeile', menge=D('1'),
                einzelpreis=D('0'), steuersatz='19.00', zeilenart=art,
                zuschlag_prozent=D('3') if art == Zeilenart.ZUSCHLAG
                else None)
        assert self._links(leitung, angebot).strip() == ''

    def test_der_link_sichert_den_beleg(self, leitung, position):
        """Über ``_danach`` wie die Detailaktionen."""
        url = reverse('admin:faktura_angebot_change',
                      args=[position.beleg_id])
        daten = maskendaten(leitung.get(url)) | {
            'positionen-0-menge': '25', '_continue': '1',
            '_danach': f'kalkulation-{position.pk}'}

        antwort = leitung.post(url, daten)

        assert antwort['Location'] == _neu(position)
        assert Belegposition.objects.get(pk=position.pk).menge == 25

    def test_keine_position_eines_anderen_belegs(
            self, leitung, kunde, position):
        anderes = services.beleg_anlegen(
            kunde=kunde, typ=BelegTyp.ANGEBOT, betreff='Anderes')
        assert leitung.get(reverse(
            'admin:faktura_angebot_kalkulation',
            args=[anderes.pk, position.pk])).status_code == 404

    def test_eine_abfrage_fuer_alle_positionen(
            self, leitung, angebot, position):
        """Mit zwei kalkulierten Positionen nicht mehr Abfragen für die
        Kalkulation als mit einer."""
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        def anzahl():
            with CaptureQueriesContext(connection) as abfragen:
                self._links(leitung, angebot)
            return sum('kalkulation' in a['sql']
                       for a in abfragen.captured_queries
                       if 'auth_permission' not in a['sql'])

        services.neue_kalkulation(position).save()
        mit_einer = anzahl()
        for nummer in ('20', '30'):
            services.neue_kalkulation(services.position_hinzufuegen(
                beleg=angebot, bezeichnung='Weitere', menge=D('1'),
                einzelpreis=D('1'), steuersatz='19.00',
                position=nummer)).save()
        assert anzahl() == mit_einer


class TestRechteUndSperre:
    def test_buero_sieht_nichts(self, leitung, kalkulation, position,
                                client, konto):
        from core import gruppen
        client.force_login(konto(gruppen.BUERO, 'bea'))
        beleg = reverse('admin:faktura_angebot_change',
                        args=[position.beleg_id])

        inhalt = client.get(beleg).content.decode()
        assert 'kalkulationsverweis' not in inhalt
        assert f'kalkulation-{position.pk}' not in inhalt
        for url in (_seite(kalkulation), _neu(position)):
            assert client.get(url).status_code == 403
        assert client.post(reverse(
            RECHNEN, args=[kalkulation.pk])).status_code == 403
        assert client.post(
            f'{reverse(RECHNEN)}?position={position.pk}').status_code == 403
        assert client.get(reverse(
            'admin:faktura_kalkulationsvorlage_changelist')
        ).status_code == 403
        assert client.get(reverse(
            'admin:faktura_angebot_kalkulation',
            args=[position.beleg_id, position.pk])).status_code == 404

    def test_festgeschrieben_nur_zum_lesen(self, leitung, kalkulation,
                                           position):
        seite = _seite(kalkulation)
        daten = maskendaten(leitung.get(seite))
        services.beleg_festschreiben(beleg_id=position.beleg_id)

        lesen = leitung.get(seite)
        inhalt = lesen.content.decode()
        assert not lesen.context['has_change_permission']
        assert 'Dreischichtplatte' in inhalt
        assert '39,78 EUR' in inhalt
        assert 'name="_save"' not in inhalt
        # Ohne Nachkommanullen, ohne den leeren Abschnitt Fremdleistung.
        assert '20,000000' not in inhalt
        assert [g.opts.abschnitt for g in
                lesen.context['inline_admin_formsets']] == ['material', 'lohn']
        platte = kalkulation.zeilen.get(bezeichnung='Dreischichtplatte')
        assert platte.bezug_anzeige == 'je Stk'
        assert platte.zuschlag is None
        assert platte.geltender_zuschlag == 20

        antwort = leitung.post(seite, daten | {'lohn-0-menge': '99'})
        assert antwort.status_code == 302
        assert _preis(position) == D('39.78')
        assert kalkulation.zeilen.get(abschnitt='lohn').menge == 12

    def test_anlegen_am_festgeschriebenen_beleg(self, leitung, position):
        services.beleg_festschreiben(beleg_id=position.beleg_id)
        assert leitung.get(_neu(position)).status_code == 302
        assert leitung.get(reverse(
            'admin:faktura_angebot_kalkulation',
            args=[position.beleg_id, position.pk])).status_code == 404

    def test_nicht_auf_beleg_und_schnittstelle(
            self, leitung, kalkulation, position):
        from faktura import pdf
        from faktura.api.serializers import BelegpositionSerializer

        beleg = Beleg.objects.get(pk=position.beleg_id)
        assert 'Dreischichtplatte' not in pdf.beleg_als_html(beleg)
        felder = BelegpositionSerializer().fields
        assert not [f for f in felder if 'kalkulation' in f]


class TestVorlagen:
    @pytest.fixture
    def vorlage(self, firma):
        vorlage = Kalkulationsvorlage.objects.create(
            name='Kasten', einheit='C62', zuschlag_material=D('10'))
        Vorlagenzeile.objects.create(
            vorlage=vorlage, abschnitt='material', bezeichnung='Platte',
            menge=D('0.5'), menge_ansatz='1/2', preis=D('20'))
        return vorlage

    def test_anlegen_ueber_die_maske(self, leitung, firma):
        Firma.objects.update(aufschlag_vorgabe=D('20'))
        url = reverse('admin:faktura_kalkulationsvorlage_add')
        daten = maskendaten(leitung.get(url)) | EINGABEN | {
            'name': 'Einbaukasten', 'einheit': 'C62'}
        antwort = leitung.post(url, daten)
        assert antwort.status_code == 302, antwort.context['errors']

        vorlage = Kalkulationsvorlage.objects.get()
        assert vorlage.zuschlag_material == 20
        assert vorlage.zeilen.count() == 3
        assert vorlage.zeilen.get(
            abschnitt='lohn').menge_ansatz == '6+2+3+1'

    def test_rechnen_ohne_position(self, leitung, vorlage):
        seite = reverse('admin:faktura_kalkulationsvorlage_change',
                        args=[vorlage.pk])
        antwort = leitung.post(
            reverse('admin:faktura_kalkulationsvorlage_rechnen',
                    args=[vorlage.pk]), maskendaten(leitung.get(seite)))
        assert antwort.json()['zeilen']['material-0']['betrag'] == '11,0000'

    def test_uebernahme(self, leitung, vorlage, position):
        daten = maskendaten(leitung.get(_neu(position)))
        leitung.post(_neu(position), daten | {
            'vorlage': str(vorlage.pk), '_continue': '1'})

        kalkulation = Positionskalkulation.objects.get()
        assert kalkulation.vorlage_name == 'Kasten'
        assert kalkulation.zuschlag_material == 10
        assert kalkulation.zeilen.get().menge_ansatz == '1/2'
        assert _preis(position) == D('11.00')
        # Mit Zeilen steht sie nicht mehr zur Wahl.
        maske = leitung.get(_seite(kalkulation))
        assert 'vorlage' not in maske.context['adminform'].form.fields

    def test_eigene_zeilen_gehen_vor(self, leitung, vorlage, position):
        daten = maskendaten(leitung.get(_neu(position))) | EINGABEN
        leitung.post(_neu(position), daten | {'vorlage': str(vorlage.pk)})

        assert Kalkulationszeile.objects.count() == 3
        assert _preis(position) == D('39.78')

    def test_aus_einer_kalkulation(self, leitung, kalkulation, position):
        """Auch am festgeschriebenen Beleg, mit Rechenansätzen."""
        services.beleg_festschreiben(beleg_id=position.beleg_id)
        url = reverse('admin:faktura_positionskalkulation_detail_als_vorlage',
                      args=[kalkulation.pk])

        for _ in range(2):
            antwort = leitung.post(url, {'_form_submitted': 'on'},
                                   HTTP_HX_REQUEST='true')

        vorlagen = Kalkulationsvorlage.objects.order_by('pk')
        assert [v.name for v in vorlagen] == [
            'Einbaukästen', 'Einbaukästen (2)']
        vorlage = vorlagen[0]
        assert (vorlage.einheit, vorlage.zuschlag_material) == ('C62', 20)
        assert [(z.abschnitt, z.menge, z.menge_ansatz, z.bezug)
                for z in vorlage.zeilen.all()] == [
            (z.abschnitt, z.menge, z.menge_ansatz, z.bezug)
            for z in kalkulation.zeilen.all()]
        ziel = reverse('admin:faktura_kalkulationsvorlage_change',
                       args=[vorlagen[1].pk])
        assert antwort['HX-Redirect'] == ziel

    def test_ohne_recht_an_vorlagen(self, client, konto, kalkulation):
        from django.contrib.auth.models import Permission

        from core import gruppen
        person = konto(gruppen.BUERO, 'bea')
        person.user_permissions.add(Permission.objects.get(
            codename='view_positionskalkulation'))
        client.force_login(person)
        url = reverse('admin:faktura_positionskalkulation_detail_als_vorlage',
                      args=[kalkulation.pk])

        assert client.get(_seite(kalkulation)).status_code == 200
        assert client.post(url, {'_form_submitted': 'on'}).status_code == 403
        assert not Kalkulationsvorlage.objects.exists()
