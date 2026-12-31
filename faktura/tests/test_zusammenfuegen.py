"""Zwei Rechnungsentwürfe zusammenfügen: Beträge, Nummern, Bezüge, Grenzen
und Zwischenseite."""

import datetime
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse

from faktura import services
from faktura.models import (
    Beleg,
    BelegTyp,
    Katalogposition,
    Kontakt,
    Projekt,
    Rechnungsart,
    Zeilenart,
)

pytestmark = pytest.mark.django_db

LISTE = 'admin:faktura_rechnung_changelist'
SEITE = 'admin:faktura_rechnung_zusammenfuegen'


@pytest.fixture
def projekt(kunde):
    return Projekt.objects.create(
        nummer='2026-080', bezeichnung='Anbau', kunde=kunde)


def _rechnung(*positionen, typ=BelegTyp.RECHNUNG, **felder):
    """Beleg mit Positionen (Nummer, Bezeichnung, Menge, Preis)."""
    beleg = services.beleg_anlegen(typ=typ, **felder)
    for nummer, bezeichnung, menge, preis in positionen:
        services.position_hinzufuegen(
            beleg=beleg, position=nummer, bezeichnung=bezeichnung,
            menge=Decimal(menge), einzelpreis=Decimal(preis),
            steuersatz='19.00')
    return beleg


def _zuschlag(beleg, nummer, prozent='3', auf='', bezeichnung='Nebenkosten'):
    return services.position_hinzufuegen(
        beleg=beleg, position=nummer, bezeichnung=bezeichnung,
        menge=Decimal('1'), einzelpreis=Decimal('0'), steuersatz='19.00',
        zeilenart=Zeilenart.ZUSCHLAG, zuschlag_prozent=Decimal(prozent),
        zuschlag_auf=auf)


@pytest.fixture
def bleibt(projekt):
    return _rechnung(('10', 'Aushub', '2', '100.00'),
                     ('20', 'Verbau', '1', '50.00'),
                     projekt=projekt, betreff='Erdarbeiten')


@pytest.fixture
def entfaellt(projekt):
    return _rechnung(('10', 'Schalung', '4', '25.00'),
                     ('20', 'Beton', '3', '90.00'),
                     projekt=projekt, betreff='Fundament')


def _zusammen(bleibt, entfaellt):
    return services.rechnungen_zusammenfuegen(
        bleibt_id=bleibt.pk, entfaellt_id=entfaellt.pk)


def _nummern(beleg):
    return list(beleg.positionen.order_by('sortierung').values_list(
        'position', 'bezeichnung'))


class TestPositionen:

    def test_summe_nummern_und_kopf(self, bleibt, entfaellt):
        """200 + 50 und 100 + 270 ergeben 620,00 netto."""
        ergebnis = _zusammen(bleibt, entfaellt)

        assert ergebnis.anzahl == 2
        assert _nummern(ergebnis.beleg) == [
            ('10', 'Aushub'), ('20', 'Verbau'),
            ('30', 'Schalung'), ('40', 'Beton')]
        assert services.belegsummen(ergebnis.beleg).netto == Decimal('620.00')
        assert ergebnis.beleg.betreff == 'Erdarbeiten'
        assert not Beleg.objects.filter(pk=entfaellt.pk).exists()

    def test_titel_bleiben_mit_ihren_positionen_und_zuschlaegen(
            self, projekt):
        bleibt = _rechnung(('01.0010', 'Aushub', '1', '100.00'),
                           projekt=projekt)
        entfaellt = _rechnung(('01.0010', 'Schalung', '1', '200.00'),
                              ('01.0020', 'Beton', '1', '300.00'),
                              projekt=projekt)
        _zuschlag(entfaellt, '02', prozent='10', auf='01.0020')

        beleg = _zusammen(bleibt, entfaellt).beleg

        assert [n for n, _ in _nummern(beleg)] == [
            '01.0010', '02.0010', '02.0020', '03']
        zuschlag = beleg.positionen.get(zeilenart=Zeilenart.ZUSCHLAG)
        assert (zuschlag.zuschlag_auf, zuschlag.einzelpreis) == (
            '02.0020', Decimal('30.00'))

    def test_zuschlag_auf_mehrere_positionen(self, bleibt, projekt):
        """10 % auf 10 und 30 der entfallenden Rechnung: 40,00."""
        entfaellt = _rechnung(('10', 'Schalung', '1', '100.00'),
                              ('20', 'Beton', '1', '200.00'),
                              ('30', 'Stahl', '1', '300.00'),
                              projekt=projekt)
        _zuschlag(entfaellt, '90', prozent='10', auf='10,30')

        beleg = _zusammen(bleibt, entfaellt).beleg

        zuschlag = beleg.positionen.get(zeilenart=Zeilenart.ZUSCHLAG)
        nummern = {b: n for n, b in _nummern(beleg)}
        assert zuschlag.zuschlag_auf == (
            f'{nummern["Schalung"]}, {nummern["Stahl"]}')
        assert zuschlag.einzelpreis == Decimal('40.00')

    def test_gleicher_zuschlag_auf_alles_bleibt_einmal(
            self, bleibt, entfaellt):
        """3 % auf 620,00 sind 18,60; vorher 7,50 und 11,10."""
        _zuschlag(bleibt, '30')
        _zuschlag(entfaellt, '30')

        beleg = _zusammen(bleibt, entfaellt).beleg

        assert beleg.positionen.get(
            zeilenart=Zeilenart.ZUSCHLAG).einzelpreis == Decimal('18.60')
        assert services.belegsummen(beleg).netto == Decimal('638.60')

    def test_regie_bleibt_berechnet(self, projekt, bleibt):
        satz = Katalogposition.objects.create(
            bezeichnung='Gesellenstunde', einheit='HUR',
            fester_preis=Decimal('60.00'))
        bericht = services.beleg_anlegen(
            projekt=projekt, typ=BelegTyp.REGIEBERICHT)
        services.position_hinzufuegen(
            beleg=bericht, bezeichnung='Decke', menge=Decimal('5'),
            einheit='HUR')
        services.beleg_festschreiben(beleg_id=bericht.pk)
        entfaellt = services.beleg_anlegen(
            projekt=projekt, typ=BelegTyp.RECHNUNG)
        services.regie_uebernehmen(
            beleg_id=entfaellt.pk, stundensatz=satz,
            position_ids=[p.pk for p in
                          services.offene_regiepositionen(projekt)])

        beleg = _zusammen(bleibt, entfaellt).beleg

        assert not services.offene_regiepositionen(projekt).exists()
        assert bericht.positionen.get().regie_berechnet_in.beleg == beleg


class TestKopf:

    def test_zeitraum_umfasst_beide(self, projekt):
        bleibt = _rechnung(
            ('10', 'Aushub', '1', '1.00'), projekt=projekt,
            leistungsdatum=datetime.date(2026, 9, 10))
        entfaellt = _rechnung(
            ('10', 'Beton', '1', '1.00'), projekt=projekt,
            leistungsdatum=datetime.date(2026, 9, 1))
        Beleg.objects.filter(pk=entfaellt.pk).update(
            leistungsdatum_bis=datetime.date(2026, 9, 20))

        beleg = _zusammen(bleibt, entfaellt).beleg

        assert (beleg.leistungsdatum, beleg.leistungsdatum_bis,
                beleg.steuerliches_leistungsdatum) == (
            datetime.date(2026, 9, 1), datetime.date(2026, 9, 20),
            datetime.date(2026, 9, 20))

    def test_vorgaenger_wird_uebernommen(self, kunde, angebot):
        services.beleg_festschreiben(beleg_id=angebot.pk)
        aus_angebot = services.beleg_umwandeln(
            beleg_id=angebot.pk, neuer_typ=BelegTyp.RECHNUNG)
        bleibt = _rechnung(('10', 'Aushub', '1', '1.00'), kunde=kunde)

        ergebnis = _zusammen(bleibt, aus_angebot)

        assert ergebnis.beleg.vorgaenger_id == angebot.pk
        assert ergebnis.angebot_ohne_folge is None


class TestGrenzen:

    def _abgelehnt(self, bleibt, entfaellt):
        with pytest.raises(services.NichtZusammenfuegbar):
            _zusammen(bleibt, entfaellt)
        assert Beleg.objects.filter(
            pk__in=[bleibt.pk, entfaellt.pk]).exists()

    def test_festgeschrieben(self, projekt, bleibt):
        fest = _rechnung(('10', 'Beton', '1', '1.00'), projekt=projekt,
                         leistungsdatum=datetime.date(2026, 9, 1))
        services.beleg_festschreiben(beleg_id=fest.pk)

        self._abgelehnt(bleibt, fest)
        self._abgelehnt(fest, bleibt)

    def test_anderer_kunde(self, bleibt):
        fremd = Kontakt.anlegen(nummer='K-9001', name='Andere GmbH')
        self._abgelehnt(bleibt, _rechnung(
            ('10', 'Beton', '1', '1.00'), kunde=fremd))

    def test_abschlag(self, projekt, bleibt):
        self._abgelehnt(bleibt, _rechnung(
            projekt=projekt, rechnungsart=Rechnungsart.ABSCHLAG))

    def test_dieselbe(self, bleibt):
        self._abgelehnt(bleibt, bleibt)

    @pytest.mark.parametrize('prozent', [None, '5'])
    def test_zuschlag_auf_alles_nur_in_einer_oder_verschieden(
            self, bleibt, entfaellt, prozent):
        _zuschlag(bleibt, '30')
        if prozent:
            _zuschlag(entfaellt, '30', prozent=prozent)

        self._abgelehnt(bleibt, entfaellt)
        assert entfaellt.positionen.filter(bezeichnung='Beton').exists()


class TestSeite:

    @pytest.fixture
    def buero(self, client):
        client.force_login(get_user_model().objects.create_superuser(
            'chefin', 'c@example.invalid', 'geheim'))
        return client

    def _aktion(self, client, *belege):
        return client.post(reverse(LISTE), {
            'action': 'action_zusammenfuegen',
            '_selected_action': [b.pk for b in belege]})

    def test_ganzer_ablauf(self, buero, bleibt, entfaellt):
        antwort = self._aktion(buero, bleibt, entfaellt)
        assert antwort.url.startswith(reverse(SEITE))
        seite = buero.get(antwort.url)
        assert seite.status_code == 200
        assert 'Fundament' in seite.content.decode()

        # Ohne Auswahl geschieht nichts.
        assert buero.post(antwort.url, {}).status_code == 200
        assert Beleg.objects.filter(pk=entfaellt.pk).exists()

        ergebnis = buero.post(antwort.url, {'bleibt': bleibt.pk})
        assert ergebnis.url == reverse(
            'admin:faktura_rechnung_change', args=[bleibt.pk])
        assert bleibt.positionen.count() == 4
        assert not Beleg.objects.filter(pk=entfaellt.pk).exists()

    def test_nur_genau_zwei(self, buero, bleibt):
        assert self._aktion(buero, bleibt).url == reverse(LISTE)

    def test_nicht_bei_abschlaegen(self, buero):
        antwort = buero.get(
            reverse('admin:faktura_abschlagsrechnung_changelist'))
        assert 'action_zusammenfuegen' not in antwort.content.decode()

    def test_ohne_loeschrecht_keine_aktion(self, client, bleibt, entfaellt):
        from django.contrib.auth.models import Permission

        person = get_user_model().objects.create_user(
            'buero', password='geheim', is_staff=True)
        person.user_permissions.set(Permission.objects.filter(
            codename__in=['view_rechnung', 'change_rechnung']))
        client.force_login(person)

        assert client.get(
            reverse(SEITE) + f'?rechnungen={bleibt.pk},{entfaellt.pk}'
        ).status_code == 403
