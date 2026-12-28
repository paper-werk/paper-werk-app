"""Regieleistungen in die Rechnung: Übernahme, Freiwerden, Storno,
Teilabrechnung und „wird nicht berechnet“."""

import datetime
from decimal import Decimal

import pytest
from django.contrib.auth.models import Permission
from django.core.exceptions import ValidationError
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.urls import reverse

from faktura import services
from faktura.models import (
    Beleg,
    Belegposition,
    BelegStatus,
    BelegTyp,
    Katalogposition,
    Kontakt,
    Projekt,
    Rechnungsart,
    Regiebericht,
    proxy_fuer,
)
from faktura.tests.test_gleichzeitig import formulardaten

pytestmark = pytest.mark.django_db

TAG = datetime.date(2026, 9, 1)
SPAETER = datetime.date(2026, 9, 3)


@pytest.fixture
def projekt(kunde):
    return Projekt.objects.create(
        nummer='2026-077', bezeichnung='Anbau', kunde=kunde)


@pytest.fixture
def satz():
    return Katalogposition.objects.create(
        bezeichnung='Regiestunde Zimmerer', einheit='HUR',
        fester_preis=Decimal('62.50'))


def _bericht(projekt, *zeilen, fest=True):
    """Regiebericht mit Zeilen (Bezeichnung, Menge, Einheit, Tag)."""
    beleg = services.beleg_anlegen(projekt=projekt, typ=BelegTyp.REGIEBERICHT)
    for bezeichnung, menge, einheit, tag in zeilen:
        services.position_hinzufuegen(
            beleg=beleg, bezeichnung=bezeichnung, menge=Decimal(menge),
            einheit=einheit, leistung_von=tag, langtext='Leo, Max: je 3 h')
    if fest:
        beleg = services.beleg_festschreiben(
            beleg_id=beleg.pk, belegdatum=SPAETER)
    return beleg


@pytest.fixture
def bericht(projekt):
    return _bericht(projekt, ('Balkenlage', '6.5', 'HUR', TAG),
                    ('OSB 22 mm', '25', 'MTK', TAG),
                    ('Dachlatten', '3', 'HUR', SPAETER))


@pytest.fixture
def entwurf(projekt):
    return services.beleg_anlegen(projekt=projekt, typ=BelegTyp.RECHNUNG)


def _kennungen(projekt):
    return [p.pk for p in services.offene_regiepositionen(projekt)]


def _uebernehmen(entwurf, satz, projekt, preis='9.90'):
    offen = list(services.offene_regiepositionen(projekt))
    return services.regie_uebernehmen(
        beleg_id=entwurf.pk, position_ids=[p.pk for p in offen],
        stundensatz=satz,
        preise={p.pk: Decimal(preis) for p in offen
                if not services.ist_stunde(p)})


class TestUebernahme:

    def test_preise_summe_und_nachweis(self, projekt, bericht, entwurf, satz):
        angelegt = _uebernehmen(entwurf, satz, projekt)

        assert [(p.position, p.bezeichnung, p.menge, p.einheit, p.einzelpreis,
                 p.steuersatz) for p in angelegt] == [
            ('10', 'Balkenlage', Decimal('6.5'), 'HUR', Decimal('62.50'), '19.00'),
            ('20', 'OSB 22 mm', Decimal('25'), 'MTK', Decimal('9.90'), '19.00'),
            ('30', 'Dachlatten', Decimal('3'), 'HUR', Decimal('62.50'), '19.00')]
        # 6,5 × 62,50 = 406,25; 25 × 9,90 = 247,50; 3 × 62,50 = 187,50
        summen = services.belegsummen(Beleg.objects.get(pk=entwurf.pk))
        assert summen.netto == Decimal('841.25')
        assert summen.brutto == Decimal('1001.09')
        assert bericht.nummer in angelegt[0].langtext
        assert '01.09.2026' in angelegt[0].langtext
        assert 'Leo' not in angelegt[0].langtext

    def test_zeitraum_der_rechnung(self, projekt, bericht, entwurf, satz):
        _uebernehmen(entwurf, satz, projekt)

        entwurf.refresh_from_db()
        assert (entwurf.leistungsdatum, entwurf.leistungsdatum_bis,
                entwurf.steuerliches_leistungsdatum) == (TAG, SPAETER, SPAETER)

    def test_eingetragener_zeitraum_bleibt(
            self, projekt, bericht, entwurf, satz):
        entwurf.leistungsdatum = datetime.date(2026, 8, 1)
        entwurf.save()

        _uebernehmen(entwurf, satz, projekt)

        entwurf.refresh_from_db()
        assert entwurf.leistungsdatum == datetime.date(2026, 8, 1)
        assert entwurf.leistungsdatum_bis is None

    def test_ohne_preis_null(self, projekt, bericht, entwurf, satz):
        services.regie_uebernehmen(
            beleg_id=entwurf.pk, position_ids=_kennungen(projekt),
            stundensatz=satz)

        assert entwurf.positionen.get(
            bezeichnung='OSB 22 mm').einzelpreis == Decimal('0.00')

    def test_mehrere_berichte_und_teilauswahl(
            self, projekt, bericht, entwurf, satz):
        zweiter = _bericht(projekt, ('Gerüst', '2', 'HUR', SPAETER))
        eine = bericht.positionen.get(bezeichnung='Balkenlage')

        services.regie_uebernehmen(
            beleg_id=entwurf.pk, stundensatz=satz,
            position_ids=[eine.pk, zweiter.positionen.get().pk])

        assert entwurf.positionen.count() == 2
        assert [p.bezeichnung for p in
                services.offene_regiepositionen(projekt)] == [
                    'OSB 22 mm', 'Dachlatten']

    def test_zweimal_wird_abgelehnt(self, projekt, bericht, entwurf, satz):
        kennungen = _kennungen(projekt)
        services.regie_uebernehmen(
            beleg_id=entwurf.pk, position_ids=kennungen[:1], stundensatz=satz)

        with pytest.raises(services.FalscherStatus):
            services.regie_uebernehmen(
                beleg_id=entwurf.pk, position_ids=kennungen, stundensatz=satz)
        assert entwurf.positionen.count() == 1

    def test_stunden_verlangen_einen_satz(self, projekt, bericht, entwurf):
        with pytest.raises(services.StundensatzFehlt):
            services.regie_uebernehmen(
                beleg_id=entwurf.pk, position_ids=_kennungen(projekt))

    def test_material_allein_ohne_satz(self, projekt, bericht, entwurf):
        osb = bericht.positionen.get(bezeichnung='OSB 22 mm')

        (position,) = services.regie_uebernehmen(
            beleg_id=entwurf.pk, position_ids=[osb.pk],
            preise={osb.pk: Decimal('12.00')})

        assert position.einzelpreis == Decimal('12.00')


class TestNullStunden:
    """Mehrere Tätigkeiten mit einer gemeinsamen Stundenzahl: Die übrigen
    haben 0 und werden in der Rechnung von Hand verteilt."""

    @pytest.fixture
    def rechnung_mit_null(self, projekt, entwurf, satz):
        _bericht(projekt, ('Holzdecke montiert', '15', 'HUR', TAG),
                 ('Stützbock gebaut', '0', 'HUR', TAG))
        _uebernehmen(entwurf, satz, projekt)
        return entwurf

    def test_uebernommen_und_speicherbar(self, rechnung_mit_null):
        null = rechnung_mit_null.positionen.get(
            bezeichnung='Stützbock gebaut')

        assert null.menge == 0
        null.full_clean()
        assert services.belegsummen(rechnung_mit_null).netto == Decimal(
            '937.50')

    def test_andere_position_bleibt_bei_der_mindestmenge(
            self, rechnung_mit_null):
        position = rechnung_mit_null.positionen.get(
            bezeichnung='Holzdecke montiert')
        position.menge = Decimal('0')

        with pytest.raises(ValidationError):
            position.full_clean()

    def test_geoeffneter_bericht_aendert_die_rechnung_nicht(
            self, projekt, bericht, entwurf, satz):
        _uebernehmen(entwurf, satz, projekt)
        vorher = list(entwurf.positionen.values_list('bezeichnung', 'menge'))

        services.beleg_wiedereroeffnen(beleg_id=bericht.pk)
        position = bericht.positionen.get(bezeichnung='Balkenlage')
        position.menge = Decimal('2')
        position.save()
        services.beleg_festschreiben(beleg_id=bericht.pk)

        assert list(entwurf.positionen.values_list(
            'bezeichnung', 'menge')) == vorher
        assert not services.offene_regiepositionen(projekt).exists()


class TestZiel:

    @pytest.mark.parametrize('typ, art', [
        (BelegTyp.ANGEBOT, ''),
        (BelegTyp.RECHNUNG, Rechnungsart.ABSCHLAG),
        (BelegTyp.RECHNUNG, Rechnungsart.SCHLUSS),
    ])
    def test_nur_gewoehnliche_rechnung(self, projekt, bericht, satz, typ, art):
        beleg = services.beleg_anlegen(
            projekt=projekt, typ=typ, **({'rechnungsart': art} if art else {}))

        with pytest.raises(services.FalscherStatus):
            services.regie_uebernehmen(
                beleg_id=beleg.pk, position_ids=_kennungen(projekt),
                stundensatz=satz)

    def test_nicht_aus_einem_anderen_projekt(
            self, projekt, bericht, satz, kunde):
        anderes = Projekt.objects.create(
            nummer='2026-078', bezeichnung='Carport', kunde=kunde)
        beleg = services.beleg_anlegen(projekt=anderes, typ=BelegTyp.RECHNUNG)

        with pytest.raises(services.FalscherStatus):
            services.regie_uebernehmen(
                beleg_id=beleg.pk, position_ids=_kennungen(projekt),
                stundensatz=satz)


class TestOffen:

    def test_entwurf_des_berichts_zaehlt_nicht(self, projekt):
        _bericht(projekt, ('Balken', '2', 'HUR', TAG), fest=False)

        assert not services.offene_regiepositionen(projekt).exists()

    def test_geloeschte_rechnungsposition_gibt_frei(
            self, projekt, bericht, entwurf, satz):
        angelegt = _uebernehmen(entwurf, satz, projekt)
        assert not _kennungen(projekt)

        angelegt[1].delete()
        assert [p.bezeichnung for p in
                services.offene_regiepositionen(projekt)] == ['OSB 22 mm']

        Beleg.objects.get(pk=entwurf.pk).delete()
        assert len(_kennungen(projekt)) == 3

    def test_storno_haengt_auf_die_neufassung_um(
            self, projekt, bericht, entwurf, satz):
        _uebernehmen(entwurf, satz, projekt)
        rechnung = services.beleg_festschreiben(beleg_id=entwurf.pk)

        _storno, neu = services.rechnung_korrigieren(beleg_id=rechnung.pk)

        assert not _kennungen(projekt)
        assert {p.regie_berechnet_in.beleg_id
                for p in bericht.positionen.all()} == {neu.pk}
        neu.delete()
        assert len(_kennungen(projekt)) == 3

    def test_duplikat_ohne_regie(self, projekt, bericht, entwurf, satz):
        services.position_hinzufuegen(
            beleg=entwurf, bezeichnung='Anfahrt', menge=Decimal('1'),
            einzelpreis=Decimal('40.00'), steuersatz='19.00')
        _uebernehmen(entwurf, satz, projekt)

        duplikat = services.beleg_duplizieren(beleg_id=entwurf.pk)

        assert duplikat.ausgelassen == 3
        assert [p.bezeichnung for p in duplikat.beleg.positionen.all()] == [
            'Anfahrt']


class TestAusnehmen:

    def test_setzen_und_aufheben_am_gesperrten_bericht(self, projekt, bericht):
        balken, osb, _latten = bericht.positionen.all()

        assert services.berechnung_ausnehmen(
            beleg_id=bericht.pk, position_ids=[osb.pk]) == 1
        assert osb.pk not in _kennungen(projekt)

        assert services.berechnung_ausnehmen(
            beleg_id=bericht.pk, position_ids=[balken.pk]) == 2
        assert osb.pk in _kennungen(projekt)
        assert balken.pk not in _kennungen(projekt)

    def test_berechnete_position_bleibt(self, projekt, bericht, entwurf, satz):
        _uebernehmen(entwurf, satz, projekt)

        assert services.berechnung_ausnehmen(
            beleg_id=bericht.pk,
            position_ids=[p.pk for p in bericht.positionen.all()]) == 0
        assert not bericht.positionen.filter(nicht_berechnen=True).exists()


class TestStand:

    @pytest.mark.parametrize('offen, berechnet, ausgenommen, text', [
        (3, 0, 0, 'offen'),
        (2, 0, 1, 'offen'),
        (1, 2, 0, 'teilweise berechnet'),
        (0, 2, 1, 'berechnet'),
        (0, 0, 2, 'wird nicht berechnet'),
    ])
    def test_text(self, offen, berechnet, ausgenommen, text):
        assert str(services.Regiestand(offen, berechnet, ausgenommen)) == text


class TestKatalogpreis:

    @pytest.fixture
    def artikel(self):
        lieferant = Kontakt.anlegen(name='Holzhandel', ist_lieferant=True)
        return Katalogposition.objects.create(
            bezeichnung='OSB', einheit='MTK', lieferant=lieferant,
            fremdschluessel='OSB-22', einkaufspreis=Decimal('8.0000'),
            fester_preis=Decimal('11.20'))

    @pytest.fixture
    def position(self, projekt, artikel):
        beleg = _bericht(projekt, fest=False)
        return services.position_hinzufuegen(
            beleg=beleg, bezeichnung='OSB', menge=Decimal('25'),
            einheit='MTK', lieferant=artikel.lieferant,
            fremdschluessel='OSB-22')

    def test_vorschlag(self, position, artikel):
        assert services.katalogartikel([position]) == {position.pk: artikel}

    def test_kein_vorschlag_bei_zwei_gebinden(self, position, artikel):
        Katalogposition.objects.create(
            bezeichnung='OSB Paket', einheit='MTK',
            lieferant=artikel.lieferant, fremdschluessel='OSB-22',
            verpackungseinheit='Paket', fester_preis=Decimal('10.00'))

        assert services.katalogartikel([position]) == {}


def _url(name, beleg):
    modell = proxy_fuer(beleg.typ, beleg.rechnungsart)._meta.model_name
    return reverse(f'admin:faktura_{modell}_{name}', args=[beleg.pk])


class TestMasken:

    def _daten(self, projekt, satz, **weitere):
        offen = list(services.offene_regiepositionen(projekt))
        return {'stand': ','.join(str(p.pk) for p in offen),
                'satz': satz.pk,
                **{f'nehmen_{p.pk}': 'on' for p in offen}, **weitere}

    def test_uebernehmen(self, buero, projekt, bericht, entwurf, satz):
        url = _url('detail_regieleistungen', entwurf)
        osb = bericht.positionen.get(bezeichnung='OSB 22 mm')
        assert url in buero.get(_url('change', entwurf)).content.decode()
        assert buero.get(url).status_code == 200

        antwort = buero.post(url, self._daten(
            projekt, satz, **{f'preis_{osb.pk}': '9,90'}))

        assert antwort.status_code == 302
        assert entwurf.positionen.get(
            bezeichnung='OSB 22 mm').einzelpreis == Decimal('9.90')
        # Nichts mehr offen, also kein Button.
        assert url not in buero.get(_url('change', entwurf)).content.decode()

    def test_link_zum_bericht_im_entwurf(self, buero, projekt, entwurf):
        bericht = _bericht(projekt, ('Balkenlage', '6.5', 'HUR', TAG),
                           fest=False)
        seite = _url('change', entwurf)
        link = _url('change', bericht)
        assert link in buero.get(seite).content.decode()

        services.beleg_festschreiben(beleg_id=bericht.pk, belegdatum=SPAETER)
        assert link not in buero.get(seite).content.decode()

    def test_kein_link_zum_geoeffneten_berechneten_bericht(
            self, projekt, bericht, entwurf, satz):
        _uebernehmen(entwurf, satz, projekt)
        services.beleg_wiedereroeffnen(beleg_id=bericht.pk)
        # Der Bericht ist an den Positionen verlinkt, deshalb der Service.
        assert not services.regieberichte_im_entwurf(projekt)

    def test_link_nennt_die_nummer_des_geoeffneten_berichts(
            self, buero, bericht, entwurf):
        services.beleg_wiedereroeffnen(beleg_id=bericht.pk)

        antwort = buero.get(_url('change', entwurf))

        (hinweis,) = [str(m) for m in antwort.context['messages']]
        assert _url('change', bericht) in hinweis
        assert bericht.nummer in hinweis

    @pytest.mark.parametrize(
        'art', [Rechnungsart.ABSCHLAG, Rechnungsart.SCHLUSS])
    def test_kein_link_an_anderen_rechnungsarten(self, buero, projekt, art):
        bericht = _bericht(projekt, ('Balkenlage', '6.5', 'HUR', TAG),
                           fest=False)
        rechnung = services.beleg_anlegen(
            projekt=projekt, typ=BelegTyp.RECHNUNG, rechnungsart=art)

        seite = buero.get(_url('change', rechnung)).content.decode()

        assert _url('change', bericht) not in seite

    def test_kein_link_ohne_leserecht(self, client, django_user_model,
                                      projekt, entwurf):
        bericht = _bericht(projekt, ('Balkenlage', '6.5', 'HUR', TAG),
                           fest=False)
        person = django_user_model.objects.create_user(
            username='ohne', password='x', is_staff=True)
        person.user_permissions.set(Permission.objects.filter(
            codename__in=['view_rechnung', 'change_rechnung']))
        client.force_login(person)

        antwort = client.get(_url('change', entwurf))

        assert antwort.status_code == 200
        assert _url('change', bericht) not in antwort.content.decode()

    def test_ohne_offene_position_zaehlt_ein_bericht_nicht(
            self, projekt, bericht):
        services.berechnung_ausnehmen(
            beleg_id=bericht.pk,
            position_ids=list(bericht.positionen.values_list('pk', flat=True)))
        services.beleg_wiedereroeffnen(beleg_id=bericht.pk)
        _bericht(projekt, fest=False)

        assert not services.regieberichte_im_entwurf(projekt)

    def test_veralteter_stand_uebernimmt_nichts(
            self, buero, projekt, bericht, entwurf, satz):
        daten = self._daten(projekt, satz)
        services.berechnung_ausnehmen(
            beleg_id=bericht.pk,
            position_ids=[bericht.positionen.first().pk])

        antwort = buero.post(_url('detail_regieleistungen', entwurf), daten)

        assert antwort.status_code == 200
        assert antwort.context['form'].non_field_errors()
        assert not entwurf.positionen.exists()

    def test_stunden_ohne_satz(self, buero, projekt, bericht, entwurf, satz):
        antwort = buero.post(_url('detail_regieleistungen', entwurf), {
            **self._daten(projekt, satz), 'satz': ''})

        assert 'satz' in antwort.context['form'].errors
        assert not entwurf.positionen.exists()

    def test_verweise_in_beide_richtungen(
            self, buero, projekt, bericht, entwurf, satz):
        _uebernehmen(entwurf, satz, projekt)

        rechnung = buero.get(_url('change', entwurf)).content.decode()
        nachweis = buero.get(_url('change', bericht)).content.decode()

        assert rechnung.count(f'href="{_url("change", bericht)}"') == 3
        assert nachweis.count(f'href="{_url("change", entwurf)}"') == 3

    def test_abrechnung_am_gesperrten_bericht(self, buero, bericht):
        osb = bericht.positionen.get(bezeichnung='OSB 22 mm')
        url = _url('detail_abrechnung', bericht)
        assert buero.get(url).status_code == 200

        assert buero.post(url, {'ausnehmen': [osb.pk]}).status_code == 302

        osb.refresh_from_db()
        assert osb.nicht_berechnen
        bericht.refresh_from_db()
        assert bericht.status == BelegStatus.FESTGESCHRIEBEN

    def test_liste_und_filter(self, buero, projekt, bericht, entwurf, satz):
        zweiter = _bericht(projekt, ('Gerüst', '2', 'HUR', SPAETER))
        services.berechnung_ausnehmen(
            beleg_id=zweiter.pk,
            position_ids=[zweiter.positionen.get().pk])
        liste = reverse('admin:faktura_regiebericht_changelist')

        def gefunden(wert):
            antwort = buero.get(liste, {'abrechnung': wert})
            return {b.pk for b in antwort.context['cl'].queryset}

        assert gefunden('offen') == {bericht.pk}
        assert gefunden('erledigt') == {zweiter.pk}
        _uebernehmen(entwurf, satz, projekt)
        assert gefunden('offen') == set()
        assert gefunden('erledigt') == {bericht.pk, zweiter.pk}

    def test_verweise_mit_einer_abfrage(
            self, rf, konto, projekt, bericht, entwurf, satz,
            django_assert_num_queries):
        from core import gruppen
        from faktura.admin.regie import regieverweise
        _uebernehmen(entwurf, satz, projekt)
        positionen = list(entwurf.positionen.all())
        anfrage = rf.get('/')
        anfrage.user = konto(gruppen.BUERO, 'verweise')
        # Rechte vorab laden, gezählt werden nur die Verweise.
        anfrage.user.has_perm('faktura.view_rechnung')

        with django_assert_num_queries(1):
            verweise = regieverweise(anfrage, positionen)

        assert set(verweise) == {p.pk for p in positionen}


class TestWiederGeoeffnet:
    """Der geöffnete Bericht mit Positionen, die schon auf einer Rechnung
    stehen."""

    @pytest.fixture
    def offener_bericht(self, projekt, bericht, entwurf, satz):
        offen = services.offene_regiepositionen(projekt)
        balken = offen.get(bezeichnung='Balkenlage')
        services.regie_uebernehmen(
            beleg_id=entwurf.pk, position_ids=[balken.pk], stundensatz=satz,
            preise={})
        return services.beleg_wiedereroeffnen(beleg_id=bericht.pk)

    def _loeschen(self, client, bericht, bezeichnung):
        daten = formulardaten(client.get(_url('change', bericht)),
                              'regiebericht')
        position = bericht.positionen.get(bezeichnung=bezeichnung)
        (zeile,) = [k.removesuffix('-id') for k, v in daten.items()
                    if k.endswith('-id') and v == [str(position.pk)]]
        daten[f'{zeile}-DELETE'] = 'on'
        return client.post(_url('change', bericht), daten)

    def test_berechnete_position_bleibt(self, buero, offener_bericht):
        antwort = self._loeschen(buero, offener_bericht, 'Balkenlage')

        assert antwort.status_code == 200
        formset = antwort.context['inline_admin_formsets'][0].formset
        assert formset.non_form_errors()
        assert offener_bericht.positionen.count() == 3

    def test_offene_position_laesst_sich_loeschen(
            self, buero, offener_bericht):
        antwort = self._loeschen(buero, offener_bericht, 'Dachlatten')

        assert antwort.status_code == 302
        assert not offener_bericht.positionen.filter(
            bezeichnung='Dachlatten').exists()

    def test_abrechnung_nennt_abweichende_menge(self, buero, offener_bericht):
        """6,5 Std. berechnet, danach auf 9 geändert."""
        offener_bericht.positionen.filter(bezeichnung='Balkenlage').update(
            menge=Decimal('9'))
        services.beleg_festschreiben(beleg_id=offener_bericht.pk)

        antwort = buero.get(_url('detail_abrechnung', offener_bericht))

        abweichend = {p.bezeichnung: p.berechnet_anders.menge
                      for p in antwort.context['positionen']
                      if p.berechnet_anders}
        assert abweichend == {'Balkenlage': Decimal('6.5')}

    def test_vermerk_im_status(self, buero, offener_bericht):
        antwort = buero.get(_url('change', offener_bericht))

        felder = [f for _, optionen in antwort.context['adminform'].fieldsets
                  for f in optionen['fields']]
        assert 'aenderungsvermerk' in felder

    def test_oeffnen_verlangt_das_recht(self, client, django_user_model,
                                        bericht):
        person = django_user_model.objects.create_user(
            username='ohne', password='x', is_staff=True)
        person.user_permissions.set(Permission.objects.filter(
            codename__in=['view_regiebericht', 'change_regiebericht']))
        client.force_login(person)
        url = _url('detail_wiedereroeffnen', bericht)
        bestaetigt = {'_form_submitted': 'on'}

        assert client.post(url, bestaetigt).status_code == 403
        bericht.refresh_from_db()
        assert bericht.status == BelegStatus.FESTGESCHRIEBEN

        person.user_permissions.add(
            Permission.objects.get(codename='beleg_wiedereroeffnen'))
        client.post(url, bestaetigt)
        bericht.refresh_from_db()
        assert bericht.status == BelegStatus.ENTWURF


def test_keine_preiswarnung_bei_menge_null(buero, projekt, entwurf, satz):
    _bericht(projekt, ('Schrauben', '0', 'C62', TAG),
             ('Winkel', '4', 'C62', TAG))
    _uebernehmen(entwurf, satz, projekt, preis='0')

    antwort = buero.get(_url('change', entwurf))

    (meldung,) = [str(m) for m in antwort.context['messages']]
    assert 'Winkel' in meldung
    assert 'Schrauben' not in meldung


class TestVomRegieberichtAus:
    """„In Rechnung übernehmen“ am Regiebericht und in der Liste."""

    @staticmethod
    def _adresse(*berichte):
        return (reverse('admin:faktura_regiebericht_in_rechnung')
                + '?berichte=' + ','.join(str(b.pk) for b in berichte))

    @staticmethod
    def _daten(berichte, satz, **weitere):
        offen = [p for p in services.offene_regiepositionen()
                 if p.beleg_id in {b.pk for b in berichte}]
        return {'stand': ','.join(str(p.pk) for p in offen), 'satz': satz.pk,
                **{f'nehmen_{p.pk}': 'on' for p in offen},
                **{f'preis_{p.pk}': '9,90' for p in offen
                   if not services.ist_stunde(p)}, **weitere}

    def test_neue_rechnung(self, buero, projekt, bericht, satz):
        assert buero.get(_url('detail_in_rechnung', bericht)).url == (
            self._adresse(bericht))
        assert buero.get(self._adresse(bericht)).status_code == 200

        antwort = buero.post(self._adresse(bericht),
                             self._daten([bericht], satz))

        rechnung = Beleg.objects.get(typ=BelegTyp.RECHNUNG)
        assert antwort.url == _url('change', rechnung)
        assert (rechnung.projekt, rechnung.rechnungsart, rechnung.status) == (
            projekt, Rechnungsart.NORMAL, BelegStatus.ENTWURF)
        # 6,5 × 62,50 + 25 × 9,90 + 3 × 62,50
        assert services.belegsummen(rechnung).netto == Decimal('841.25')
        assert not services.offene_regiepositionen(projekt).exists()

    def test_vorhandener_entwurf_nur_gewaehlter_bericht(
            self, buero, projekt, bericht, entwurf, satz):
        zweiter = _bericht(projekt, ('Gerüst', '2', 'HUR', SPAETER))

        buero.post(self._adresse(zweiter),
                   self._daten([zweiter], satz, ziel=entwurf.pk))

        assert [p.bezeichnung for p in entwurf.positionen.all()] == ['Gerüst']
        assert Beleg.objects.filter(typ=BelegTyp.RECHNUNG).count() == 1
        assert services.offene_regiepositionen(projekt).count() == 3

    def test_fremder_entwurf_wird_abgelehnt(
            self, buero, kunde, bericht, satz):
        fremd = services.beleg_anlegen(
            typ=BelegTyp.RECHNUNG, projekt=Projekt.objects.create(
                nummer='2026-078', bezeichnung='Carport', kunde=kunde))

        antwort = buero.post(self._adresse(bericht),
                             self._daten([bericht], satz, ziel=fremd.pk))

        assert antwort.status_code == 200
        assert not fremd.positionen.exists()

    def test_liste_mit_mehreren_berichten(self, buero, projekt, bericht, satz):
        zweiter = _bericht(projekt, ('Gerüst', '2', 'HUR', SPAETER))

        antwort = buero.post(
            reverse('admin:faktura_regiebericht_changelist'),
            {'action': 'action_in_rechnung',
             '_selected_action': [bericht.pk, zweiter.pk]})

        assert antwort.url == self._adresse(bericht, zweiter)
        formular = buero.get(antwort.url).context['form']
        assert len(formular.positionen) == 4

    def test_kein_formular_bei_hindernis(
            self, buero, kunde, projekt, bericht):
        im_entwurf = _bericht(projekt, ('Gerüst', '2', 'HUR', TAG), fest=False)
        anderes = _bericht(
            Projekt.objects.create(nummer='2026-079', bezeichnung='Gaube',
                                   kunde=kunde), ('Gaube', '2', 'HUR', TAG))
        for auswahl in ([im_entwurf], [bericht, anderes], []):
            assert buero.get(self._adresse(*auswahl)).status_code == 302

    def test_knopf_nur_bei_offenen_positionen(
            self, buero, projekt, bericht, entwurf, satz):
        ziel = _url('detail_in_rechnung', bericht)
        assert ziel in buero.get(_url('change', bericht)).content.decode()
        _uebernehmen(entwurf, satz, projekt)
        assert ziel not in buero.get(_url('change', bericht)).content.decode()

    def test_ohne_recht_an_rechnungen(self, client, django_user_model,
                                      bericht):
        person = django_user_model.objects.create_user(
            'leser', password='x', is_staff=True)
        person.user_permissions.add(
            Permission.objects.get(codename='view_regiebericht'))
        client.force_login(person)
        assert client.get(self._adresse(bericht)).status_code == 403


def test_migration_kennzeichnet_fehlende_mengen(projekt):
    """Bis 0084 hieß Menge 0 im Entwurf „fehlt“, im festgeschriebenen Bericht
    und an anderen Belegarten nicht."""
    entwurf = _bericht(projekt, ('Dübel', '0', 'C62', TAG),
                       ('Latten', '3', 'C62', TAG), fest=False)
    fest = _bericht(projekt, ('Kran', '0', 'HUR', TAG))
    try:
        # Offene Constraint-Trigger verhindern ALTER TABLE.
        with connection.cursor() as cursor:
            cursor.execute('SET CONSTRAINTS ALL IMMEDIATE')
        MigrationExecutor(connection).migrate(
            [('faktura', '0084_angebotsverfolgung')])
        MigrationExecutor(connection).migrate(
            [('faktura', '0085_regie_menge_fehlt')])

        assert dict(entwurf.positionen.values_list(
            'bezeichnung', 'menge_fehlt')) == {'Dübel': True, 'Latten': False}
        assert not fest.positionen.get().menge_fehlt
    finally:
        ausfuehrer = MigrationExecutor(connection)
        ausfuehrer.migrate(ausfuehrer.loader.graph.leaf_nodes())


def test_zaehler_der_seitenleiste(projekt, bericht, entwurf, satz):
    from faktura import zaehler

    assert zaehler.offene_regieberichte(None) == '1'
    _uebernehmen(entwurf, satz, projekt)
    assert zaehler.offene_regieberichte(None) == ''


def test_regiepositionen_nur_aus_regieberichten(projekt, bericht, rechnung):
    assert {p.beleg_id for p in services.regiepositionen()} == {bericht.pk}
    assert Regiebericht.objects.count() == 1
    assert Belegposition.objects.filter(beleg=rechnung).exists()


class TestLiegendeRegie:
    """Aufgabe auf der Startseite (R-221): Balkenlage und OSB vom 01.09.,
    Dachlatten vom 03.09.2026."""

    def test_ab_dem_28_tag(self, bericht):
        tag = datetime.timedelta(days=1)
        assert services.liegende_regie(TAG + 27 * tag) is None

        regie = services.liegende_regie(TAG + 28 * tag)
        assert (regie.berichte, regie.stunden, regie.aelteste) == (
            1, Decimal('6.5'), TAG)
        assert services.liegende_regie(
            SPAETER + 28 * tag).stunden == Decimal('9.5')

    def test_ohne_tag_zaehlt_das_belegdatum(self, projekt):
        _bericht(projekt, ('Balkenlage', '2', 'HUR', None))
        assert services.liegende_regie(
            SPAETER + datetime.timedelta(days=28)).aelteste == SPAETER

    def test_berechnete_und_entwuerfe_nicht(self, projekt, bericht, entwurf,
                                            satz):
        _uebernehmen(entwurf, satz, projekt)
        _bericht(projekt, ('Balkenlage', '2', 'HUR', TAG), fest=False)
        assert services.liegende_regie(datetime.date(2027, 1, 1)) is None
