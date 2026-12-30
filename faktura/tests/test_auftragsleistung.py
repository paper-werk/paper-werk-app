"""„Leistung aus dem Auftrag“ in der Schluss- und Teilschlussrechnung."""

from decimal import Decimal as D

import pytest
from django.urls import reverse

from faktura import services
from faktura.models import (
    Beleg,
    BelegTyp,
    Kontakt,
    Projekt,
    Rechnungsart,
    Zeilenart,
)

from .test_vollstaendigkeit import (
    TAG,
    abnahme,
    abschlag,
    auftrag,
    fest,
    leistung,
    netto,
    pos,
    rechnung,
    zahlen,
    zuschlag,
)

pytestmark = pytest.mark.django_db


@pytest.fixture
def projekt(db):
    kunde = Kontakt.anlegen(nummer='K-9100', name='Bauherr GmbH',
                            strasse='Am Platz 1', plz='84028', ort='Landshut')
    return Projekt.objects.create(nummer='2026-900', bezeichnung='Haus',
                                  kunde=kunde)


@pytest.fixture
def dachauftrag(projekt):
    return auftrag(projekt, leistung('10', 'Dachstuhl', '1', '6000'),
                   leistung('20', 'Eindeckung', '40', '100', einheit='MTK'))


def pauschal(projekt, betrag='3000'):
    return zahlen(abschlag(projekt, leistung('10', 'Abschlag', '1', betrag)))


def uebernehmen(beleg, mengen=None):
    """``mengen`` je Auftragsposition, sonst alles Offene."""
    offene = services.offene_auftragspositionen(beleg)
    if mengen is None:
        mengen = {o.position.pk: o.offen for o in offene}
    return services.auftragsleistung_uebernehmen(
        beleg_id=beleg.pk, mengen=mengen,
        stand=services.auftragsleistung_stand(offene))


def offen(beleg):
    return [(o.position.position, o.offen)
            for o in services.offene_auftragspositionen(beleg)]


class TestBetraege:

    def test_nach_pauschalem_abschlag_ohne_fehlbetrag(self, projekt,
                                                      dachauftrag):
        """10.000 Auftrag, 3.000 Abschlag: 7.000."""
        pauschal(projekt)
        s = rechnung(abnahme(dachauftrag))
        assert services.schluss_pruefen(s).fehlbetrag == D('10000')

        uebernehmen(s)

        assert netto(s) == D('7000')
        assert services.schluss_pruefen(s).fehlbetrag == 0
        assert netto(fest(s)) == D('7000')
        assert pos(dachauftrag, '20').offene_menge == 0

    def test_weniger_geleistet_bleibt_fehlbetrag(self, projekt, dachauftrag):
        """30 statt 40 m² zu 100."""
        pauschal(projekt)
        s = rechnung(abnahme(dachauftrag))

        uebernehmen(s, {pos(dachauftrag, '10').pk: D('1'),
                        pos(dachauftrag, '20').pk: D('30')})

        assert netto(s) == D('6000')
        assert services.schluss_pruefen(s).fehlbetrag == D('1000')
        assert offen(s) == [('20', D('10'))]

    def test_leistung_aus_abschlag_nur_mit_dem_rest(self, projekt,
                                                    dachauftrag):
        """Der Abschlag berechnet 15 von 40 m²; sie stehen schon da."""
        eindeckung = pos(dachauftrag, '20')
        zahlen(abschlag(projekt, leistung(
            '20', 'Eindeckung', '15', '100', eindeckung, einheit='MTK')))
        s = rechnung(abnahme(dachauftrag))
        assert offen(s) == [('10', D('1')), ('20', D('25'))]

        uebernehmen(s)

        zeile = s.positionen.get(auftragsposition=eindeckung, ist_abzug=False)
        assert zeile.menge == D('40')
        assert netto(fest(s)) == D('8500')

    def test_fruehere_teilschlussrechnung_zaehlt(self, projekt, dachauftrag):
        fest(rechnung(abnahme(dachauftrag, pos(dachauftrag, '10'))))
        s = rechnung(abnahme(dachauftrag))
        assert offen(s) == [('20', D('40'))]

        uebernehmen(s)
        assert netto(fest(s)) == D('4000')

    def test_zuschlaege_und_nachtrag(self, projekt):
        """Nebenkosten 5 % des Hauptauftrags nicht auf den Nachtrag."""
        a = auftrag(projekt, leistung('10', 'Dach', '1', '10000'),
                    zuschlag('90', 'Nebenkosten', '5'))
        n = services.nachtrag_anlegen(beleg_id=a.pk)
        services.position_hinzufuegen(beleg=n, **leistung(
            '10', 'Gaube', '1', '2000'))
        fest(n)
        pauschal(projekt)
        s = rechnung(abnahme(a))

        uebernehmen(s)

        assert netto(s) == D('10000') + D('500') + D('2000') - D('3000')
        assert services.schluss_pruefen(s).fehlbetrag == 0
        fest(s)

    def test_umlage(self, projekt, dachauftrag):
        projekt.umlage_prozent = D('1')
        projekt.umlage_bezeichnung = 'Bauwesenversicherung'
        projekt.umlage_grundlage = 'netto'
        projekt.save()
        s = rechnung(abnahme(dachauftrag))

        uebernehmen(s)

        assert netto(fest(s)) == D('9900')

    def test_option_nur_auf_auswahl(self, projekt):
        a = auftrag(projekt, leistung('10', 'Dach', '1', '10000'),
                    leistung('20', 'Gaube', '1', '2000', optional=True))
        s = rechnung(abnahme(a))
        assert offen(s) == [('10', D('1')), ('20', D('1'))]

        uebernehmen(s, {pos(a, '10').pk: D('1')})
        assert netto(fest(s)) == D('10000')

    def test_abgenommene_option_in_der_teilschlussrechnung(self, projekt):
        a = auftrag(projekt, leistung('10', 'Dach', '1', '10000'),
                    leistung('20', 'Gaube', '1', '2000', optional=True))
        teil = rechnung(abnahme(a, pos(a, '20')))
        assert offen(teil) == [('20', D('1'))]

        uebernehmen(teil)
        assert netto(fest(teil)) == D('2000')

    def test_mit_titel(self, projekt):
        a = auftrag(projekt, {**leistung('01', 'Zimmerer', '0', '0'),
                              'zeilenart': Zeilenart.TITEL},
                    leistung('01.10', 'Dach', '1', '10000'))
        s = rechnung(abnahme(a))
        uebernehmen(s)
        assert list(s.positionen.values_list('position', flat=True)) == [
            '01', '01.10']

    def test_nicht_aus_anderem_auftrag(self, projekt, dachauftrag):
        """Mit Abnahme nur deren Auftrag, ohne alle des Projekts, soweit
        nicht schlussgerechnet."""
        zaun = auftrag(projekt, leistung('10', 'Zaun', '1', '500'))
        s = rechnung(abnahme(zaun))
        assert offen(s) == [('10', D('1'))]
        uebernehmen(s)
        fest(s)

        ohne = services.beleg_anlegen(
            projekt=projekt, typ=BelegTyp.RECHNUNG,
            rechnungsart=Rechnungsart.SCHLUSS, leistungsdatum=TAG)
        assert {o.position.beleg for o in
                services.offene_auftragspositionen(ohne)} == {dachauftrag}


class TestAbgelehnt:

    def test_zweimal_gesendet(self, projekt, dachauftrag):
        """Auch bei Teilmengen, die der Rest noch zuließe."""
        s = rechnung(abnahme(dachauftrag))
        stand = services.auftragsleistung_stand(
            services.offene_auftragspositionen(s))
        mengen = {pos(dachauftrag, '20').pk: D('10')}
        services.auftragsleistung_uebernehmen(
            beleg_id=s.pk, mengen=mengen, stand=stand)

        with pytest.raises(services.StandVeraltet):
            services.auftragsleistung_uebernehmen(
                beleg_id=s.pk, mengen=mengen, stand=stand)
        assert netto(s) == D('1000')

    def test_vor_dem_absetzen(self, projekt, dachauftrag):
        """„Abschläge absetzen“ danach trüge die 6.000 noch einmal ein."""
        zahlen(abschlag(projekt, leistung(
            '10', 'Dachstuhl', '1', '6000', pos(dachauftrag, '10'))))
        s = services.beleg_anlegen(
            projekt=projekt, typ=BelegTyp.RECHNUNG,
            rechnungsart=Rechnungsart.SCHLUSS, leistungsdatum=TAG)
        with pytest.raises(services.AbschlagNichtAbgesetzt):
            uebernehmen(s)

        services.abschlaege_absetzen(beleg_id=s.pk)
        uebernehmen(s)
        assert netto(fest(s)) == D('4000')

    @pytest.mark.parametrize('menge', ['0', '-1'])
    def test_menge(self, projekt, dachauftrag, menge):
        s = rechnung(abnahme(dachauftrag))
        with pytest.raises(services.UngueltigerBetrag):
            uebernehmen(s, {pos(dachauftrag, '10').pk: D(menge)})

    def test_festgeschrieben_oder_andere_rechnungsart(self, projekt,
                                                      dachauftrag):
        ab = abschlag(projekt, leistung('10', 'Abschlag', '1', '3000'))
        zahlen(ab)
        s = rechnung(abnahme(dachauftrag))
        uebernehmen(s)
        for beleg in (ab, fest(s)):
            assert services.offene_auftragspositionen(beleg) == []
            with pytest.raises(services.FalscherStatus):
                services.auftragsleistung_uebernehmen(
                    beleg_id=beleg.pk, mengen={}, stand='')


def test_hinweis_auf_vorhandenes(projekt, dachauftrag):
    """Von Hand eingetragen und in einem anderen Entwurf."""
    s = rechnung(abnahme(dachauftrag))
    services.position_hinzufuegen(beleg=s, **leistung(
        '10', 'Dachstuhl', '1', '6000'))
    anderer = services.beleg_anlegen(projekt=projekt, typ=BelegTyp.RECHNUNG)
    services.position_hinzufuegen(beleg=anderer, **leistung(
        '10', 'Eindeckung', '40', '100', pos(dachauftrag, '20'), 'MTK'))

    dachstuhl, eindeckung = services.offene_auftragspositionen(s)

    assert len(dachstuhl.hinweise) == len(eindeckung.hinweise) == 1
    assert str(anderer) in eindeckung.hinweise[0]


class TestMaske:

    @pytest.fixture
    def schluss(self, projekt, dachauftrag):
        pauschal(projekt)
        return rechnung(abnahme(dachauftrag))

    @staticmethod
    def url(beleg, name='auftragsleistung'):
        return reverse(f'admin:faktura_schlussrechnung_detail_{name}',
                       args=[beleg.pk])

    def test_uebernehmen(self, admin_client, schluss, dachauftrag):
        a, b = pos(dachauftrag, '10'), pos(dachauftrag, '20')
        form = admin_client.get(self.url(schluss)).context['form']
        assert not any(form[f'nehmen_{p.pk}'].value() for p in (a, b))

        admin_client.post(self.url(schluss), {
            'stand': form['stand'].value(),
            f'nehmen_{a.pk}': 'on', f'menge_{a.pk}': '1',
            f'nehmen_{b.pk}': 'on', f'menge_{b.pk}': '37.5'})

        assert netto(schluss) == D('6000') + D('3750') - D('3000')

    def test_nichts_gewaehlt_oder_ohne_menge(self, admin_client, schluss,
                                             dachauftrag):
        a = pos(dachauftrag, '10')
        stand = services.auftragsleistung_stand(
            services.offene_auftragspositionen(schluss))
        for daten in ({}, {f'nehmen_{a.pk}': 'on', f'menge_{a.pk}': ''}):
            antwort = admin_client.post(
                self.url(schluss), {'stand': stand, **daten})
            assert antwort.context['form'].errors
        assert netto(schluss) == D('-3000')

    def test_knopf_nur_mit_offener_leistung(self, admin_client, schluss):
        aendern = reverse('admin:faktura_schlussrechnung_change',
                          args=[schluss.pk])
        versand = reverse('admin:faktura_schlussrechnung_detail_versenden',
                          args=[schluss.pk])
        ziel = self.url(schluss)
        # Unter „Weitere …“ und im Hinweis auf die fehlende Leistung.
        assert admin_client.get(aendern).content.decode().count(ziel) == 2
        assert ziel in admin_client.get(versand).content.decode()

        services.position_hinzufuegen(beleg=schluss, **leistung(
            '50', 'Gerüst', '1', '700'))
        assert admin_client.get(aendern).content.decode().count(ziel) == 1

        uebernehmen(schluss)
        assert ziel not in admin_client.get(aendern).content.decode()
        assert ziel not in admin_client.get(versand).content.decode()

    def test_ohne_abgesetzte_abschlaege_zurueck(self, admin_client, projekt,
                                                dachauftrag):
        pauschal(projekt)
        s = services.beleg_anlegen(
            projekt=projekt, typ=BelegTyp.RECHNUNG,
            rechnungsart=Rechnungsart.SCHLUSS, leistungsdatum=TAG)
        assert admin_client.get(self.url(s)).status_code == 302

    def test_ohne_schreibrecht(self, client, schluss, django_user_model):
        from django.contrib.auth.models import Permission
        leser = django_user_model.objects.create_user('leser', is_staff=True)
        leser.user_permissions.add(Permission.objects.get(
            codename='view_schlussrechnung'))
        client.force_login(leser)
        client.post(self.url(schluss), {'stand': ''})
        assert not Beleg.objects.get(pk=schluss.pk).positionen.filter(
            auftragsposition__isnull=False).exists()
