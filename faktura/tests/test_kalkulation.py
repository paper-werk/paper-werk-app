"""Kalkulation einer Position (R-200 bis R-206, R-208, R-209), Vorlagen und
Kopien.

Sollwerte unabhängig vom Code gerechnet; die Beispiele A bis D stammen aus
Kalkulationen der Praxis.
"""

from decimal import Decimal as D

import pytest
from django.db import IntegrityError, transaction

from core import gruppen
from core.rechenansatz import auswerten
from faktura import services
from faktura.models import (
    Abschnitt,
    BelegNichtAenderbar,
    Belegposition,
    BelegTyp,
    Bezug,
    Firma,
    Kalkulationsvorlage,
    Kalkulationszeile,
    Katalogposition,
    Positionskalkulation,
    Vorlagenzeile,
    Zeilenart,
)
from faktura.services import kalkulation as kalkulation_service
from faktura.services.fehler import FalscherStatus, UngueltigerBetrag
from faktura.services.zuschlaege import zuschlagsbasis

STD = 'HUR'
M, L, F = Abschnitt.MATERIAL, Abschnitt.LOHN, Abschnitt.FREMDLEISTUNG
E, G = Bezug.EINHEIT, Bezug.GESAMT


def _zeile(abschnitt, bezug, menge, preis, verschnitt='0', zuschlag=None):
    """``menge`` als Rechenansatz wie in der Maske."""
    return Kalkulationszeile(
        abschnitt=abschnitt, bezug=bezug, menge=auswerten(menge, 6),
        preis=auswerten(preis, 4), verschnitt=D(verschnitt),
        zuschlag=None if zuschlag is None else D(zuschlag),
        einheit=STD if abschnitt == L else 'C62', bezeichnung='Zeile')


def _kopf(material='20', lohn='0', fremdleistung='20'):
    return Positionskalkulation(
        zuschlag_material=D(material), zuschlag_lohn=D(lohn),
        zuschlag_fremdleistung=D(fremdleistung))


A = [
    (_zeile(M, E, '0,15*0,15*5', '20'), '2.7000'),
    (_zeile(M, G, '1', '5'), '0.3000'),
    (_zeile(M, G, '0,15*0,15*20', '15'), '0.4050'),
    (_zeile(L, G, '6', '61,30'), '18.3900'),
    (_zeile(L, G, '2', '61,30'), '6.1300'),
    (_zeile(L, G, '3', '61,30'), '9.1950'),
    (_zeile(L, G, '1', '61,30'), '3.0650'),
]
B = [
    (_zeile(M, E, '1', '630', verschnitt='5'), '793.8000'),
    (_zeile(L, G, '55*(1/60*15)', '53,92'), '31.5489'),
    (_zeile(L, G, '4*20', '53,92'), '183.5574'),
]
C = [
    (_zeile(M, E, '1', '6,62', verschnitt='5'), '8.3412'),
    (_zeile(M, E, '0,034272', '490'), '20.1519'),
    (_zeile(M, E, '1', '11,85', verschnitt='5'), '14.9310'),
    (_zeile(M, E, '1', '3'), '3.6000'),
    (_zeile(L, G, '20', '53,92'), '5.7978'),
    (_zeile(L, G, '160', '53,92'), '46.3828'),
    (_zeile(L, G, '50', '53,92'), '14.4946'),
    (_zeile(L, G, '10', '53,92'), '2.8989'),
]
FREMD = [(_zeile(F, E, '1', '51,78'), '62.1360')]
SPARREN = [
    (_zeile(M, E, '0,08*0,20', '412,50', verschnitt='10'), '8.3490'),
    (_zeile(M, E, '2', '0,0845', zuschlag='20'), '0.2028'),
    (_zeile(L, E, '0,15', '58'), '8.7000'),
]


@pytest.mark.parametrize('zeilen, material, menge, summe, preis, netto', [
    # Mit ROUND_HALF_EVEN ergäbe A 40,18.
    (A, '20', '20', '40.1850', '40.19', '803.80'),
    (B, '20', '23.5', '1008.9063', '1008.91', '23709.39'),
    (C, '20', '186', '116.5982', '116.60', '21687.60'),
    (FREMD, '20', '480', '62.1360', '62.14', '29827.20'),
    (SPARREN, '15', '240', '17.2518', '17.25', '4140.00'),
])
def test_beispiele(zeilen, material, menge, summe, preis, netto):
    werte = services.kalkulation_berechnen(
        _kopf(material=material), [z for z, _ in zeilen], D(menge))

    assert [w.betrag for w in werte.zeilen] == [D(b) for _, b in zeilen]
    assert werte.summe == D(summe)
    assert werte.einheitspreis == D(preis)
    assert services.positionssumme(
        menge=D(menge), einzelpreis=werte.einheitspreis) == D(netto)


def test_summen_je_abschnitt():
    werte = services.kalkulation_berechnen(_kopf(), [z for z, _ in A], D('20'))

    assert werte.je_abschnitt == {
        M: D('3.4050'), L: D('36.7800'), F: D('0')}


@pytest.mark.parametrize('zeile, menge, preis, betrag', [
    # R-200: 0,0000165 auf sechs Stellen.
    (_zeile(M, E, '0,000015', '0', verschnitt='10'), '0.000017', '0', '0'),
    # R-201: 0,01265 auf vier Stellen, die Hälfte aufwärts.
    (_zeile(M, E, '1', '0,0115', zuschlag='10'), '1', '0.0127', '0.0127'),
    # R-202: 0,00005.
    (_zeile(M, E, '0,5', '0,0001', zuschlag='0'), '0.5', '0.0001', '0.0001'),
])
def test_rundungsgrenzen(zeile, menge, preis, betrag):
    werte = services.kalkulation_berechnen(_kopf(material='0'), [zeile], D('1')).zeilen[0]

    assert (werte.menge, werte.preis, werte.betrag) == (
        D(menge), D(preis), D(betrag))


def test_betrag_wird_einmal_nach_der_division_gerundet():
    """10 × 0,3333 ÷ 7 = 0,47614…; mit gerundetem Zwischenwert je Stück
    (0,0476 × 10) käme 0,4760 heraus."""
    zeile = _zeile(M, G, '10', '0,3333', zuschlag='0')
    assert services.kalkulation_berechnen(
        _kopf(), [zeile], D('7')).zeilen[0].betrag == D('0.4761')


@pytest.mark.parametrize('zuschlag, betrag', [
    ('0', '25.0000'), (None, '30.0000'), ('10', '27.5000')])
def test_zuschlag_der_zeile_vor_dem_des_abschnitts(zuschlag, betrag):
    zeile = _zeile(M, E, '2', '12,50', zuschlag=zuschlag)
    assert services.kalkulation_berechnen(
        _kopf(), [zeile], D('1')).zeilen[0].betrag == D(betrag)


# ── In der Datenbank ───────────────────────────────────────────────────


@pytest.fixture
def aufschlag(firma):
    Firma.objects.update(aufschlag_vorgabe=D('20'))


@pytest.fixture
def position(kunde, aufschlag):
    """Position mit 20 Stk zu 15,00 in einem Angebot."""
    beleg = services.beleg_anlegen(
        kunde=kunde, typ=BelegTyp.ANGEBOT, betreff='Innenausbau')
    return services.position_hinzufuegen(
        beleg=beleg, bezeichnung='Einbaukästen', menge=D('20'),
        einzelpreis=D('15.00'), steuersatz='19.00', position='10')


def _speichern(kalkulation, zeilen):
    for nummer, (vorlage, _) in enumerate(zeilen):
        Kalkulationszeile.objects.create(
            kalkulation=kalkulation, reihenfolge=nummer,
            **{f: getattr(vorlage, f) for f in (
                'abschnitt', 'bezug', 'menge', 'preis', 'verschnitt',
                'zuschlag', 'einheit', 'bezeichnung')})


def _anlegen(position):
    kalkulation = services.neue_kalkulation(position)
    kalkulation.save()
    return kalkulation


@pytest.fixture
def kalkulation(position):
    """Beispiel A, übernommen in die Position."""
    neu = _anlegen(position)
    _speichern(neu, A)
    services.kalkulationspreis_uebernehmen(neu)
    return neu


def _preis(position):
    return Belegposition.objects.get(pk=position.pk).einzelpreis


class TestSollwerte:
    """Geplante Stunden und geplanter Einkauf (R-206, R-208, R-209)."""

    @staticmethod
    def _soll(zeilen, menge, kalkuliert=None):
        kopf = _kopf()
        kopf.menge = D(kalkuliert or menge)
        return kalkulation_service.sollwerte_berechnen(
            kopf, [z for z, _ in zeilen] if isinstance(zeilen[0], tuple)
            else zeilen, D(menge))

    @pytest.mark.parametrize(('zeilen', 'menge', 'stunden', 'einkauf'), [
        # A: 6 + 2 + 3 + 1 Std. Einkauf 2,25 + 0,25 + 0,3375 = 2,8375 je Stück.
        (A, '20', '12', '56.75'),
        # B: 13,75 + 80 Std. Einkauf 1,05 × 630,00 = 661,50 je m³.
        (B, '23.5', '93.75', '15545.25'),
    ])
    def test_beispiele(self, zeilen, menge, stunden, einkauf):
        soll = self._soll(zeilen, menge)
        assert soll.minuten == D(stunden) * 60
        assert soll.einkauf == D(einkauf)

    def test_andere_menge_als_kalkuliert(self):
        """Stunden für 20 Stück ergeben für 30 Stück das Anderthalbfache,
        je Einheit angesetzte die volle Menge."""
        zeilen = [_zeile(L, G, '12', '60'), _zeile(L, E, '0,5', '60')]
        assert self._soll(zeilen, '30', '20').minuten == (18 + 15) * 60

    def test_gerundet_wird_die_summe(self):
        """Dreimal 1/3 Std auf 1 Stück sind 60 Minuten, zwei Zeilen zu je
        0,4 Minuten eine."""
        assert self._soll([_zeile(L, E, '1/3', '60')] * 3, '1').minuten == 60
        assert self._soll([_zeile(L, E, '0,4/60', '60')] * 2, '1').minuten == 1

    def test_zuschlaege_und_loehne_zaehlen_nicht_zum_einkauf(self):
        zeilen = [_zeile(M, E, '2', '10', verschnitt='10', zuschlag='50'),
                  _zeile(F, G, '1', '40'), _zeile(L, G, '1', '60')]
        # 2,2 × 10 + 40 / 4 = 32,00 je Stück.
        assert self._soll(zeilen, '4').einkauf == D('128.00')

    def test_ohne_angabe_ist_nicht_null(self):
        """Lohn als Pauschale ergibt keine geplanten Stunden, Lohn allein
        keinen geplanten Einkauf."""
        pauschal = _zeile(L, G, '1', '500')
        pauschal.einheit = 'LS'
        assert self._soll([pauschal], '1').minuten is None
        assert self._soll([_zeile(L, G, '3', '60')], '1').einkauf is None

    @pytest.mark.django_db
    def test_je_position_ohne_leere(self, position, kalkulation, django_assert_num_queries):
        andere = services.position_hinzufuegen(
            beleg=position.beleg, bezeichnung='Ohne Zeilen', menge=D('1'),
            einzelpreis=D('10'), steuersatz='19.00')
        _anlegen(andere)
        with django_assert_num_queries(2):
            soll = services.sollwerte([position, andere])
        assert set(soll) == {position.pk}
        assert soll[position.pk].minuten == 12 * 60
        assert soll[position.pk].kalkulation_id == kalkulation.pk


@pytest.mark.django_db
class TestPreisDerPosition:
    def test_vorgaben(self, position):
        neu = _anlegen(position)

        assert neu.menge == 20
        assert (neu.zuschlag_material, neu.zuschlag_lohn,
                neu.zuschlag_fremdleistung) == (20, 0, 20)

    def test_uebernommen_wird_der_einheitspreis(self, position, kalkulation):
        assert _preis(position) == D('40.19')
        assert services.kalkulationsabweichung(kalkulation) == 0

    def test_ohne_zeilen_bleibt_der_preis(self, position):
        neu = _anlegen(position)

        assert services.kalkulationspreis_uebernehmen(neu) is None
        assert _preis(position) == D('15.00')
        assert services.kalkulationsabweichung(neu) == 0

    def test_abweichung_nach_aenderung_von_hand(self, position, kalkulation):
        position.refresh_from_db()
        position.einzelpreis = D('41.00')
        position.save()
        kalkulation = Positionskalkulation.objects.get()

        assert services.kalkulationsabweichung(kalkulation) == D('0.81')
        services.kalkulationspreis_uebernehmen(kalkulation)
        assert _preis(position) == D('40.19')

    def test_geaenderte_menge_aendert_den_preis_nicht(
            self, position, kalkulation):
        position.refresh_from_db()
        position.menge = D('25')
        position.save()
        assert _preis(position) == D('40.19')

        kalkulation = Positionskalkulation.objects.get()
        kalkulation.menge = D('25')
        kalkulation.save()
        services.kalkulationspreis_uebernehmen(kalkulation)
        # 2,7000 + (6,00 + 8,10 + 735,60) ÷ 25, je Zeile gerundet.
        assert _preis(position) == D('32.69')

    def test_zuschlag_des_belegs_rechnet_mit(self, kunde, aufschlag):
        beleg = services.beleg_anlegen(
            kunde=kunde, typ=BelegTyp.ANGEBOT, betreff='Dachstuhl')
        sparren = services.position_hinzufuegen(
            beleg=beleg, bezeichnung='Sparren', menge=D('240'),
            einheit='MTR', einzelpreis=D('15.00'), steuersatz='19.00')
        nebenkosten = services.position_hinzufuegen(
            beleg=beleg, bezeichnung='Nebenkosten', menge=D('1'),
            steuersatz='19.00', zeilenart=Zeilenart.ZUSCHLAG,
            einzelpreis=D('0'), zuschlag_prozent=D('3'))
        assert _preis(nebenkosten) == D('108.00')

        kalkulation = _anlegen(sparren)
        kalkulation.zuschlag_material = D('15')
        kalkulation.save()
        _speichern(kalkulation, SPARREN)
        services.kalkulationspreis_uebernehmen(kalkulation)

        assert zuschlagsbasis(beleg.positionen.all(), '') == D('4140.00')
        assert _preis(nebenkosten) == D('124.20')

    def test_zu_grosser_preis(self, position):
        neu = _anlegen(position)
        Kalkulationszeile.objects.create(
            kalkulation=neu, abschnitt=M, bezeichnung='zu viel',
            menge=D('1000000'), preis=D('1000000'))

        with pytest.raises(UngueltigerBetrag):
            services.kalkulationspreis_uebernehmen(neu)
        assert _preis(position) == D('15.00')


@pytest.mark.django_db
class TestGrenzen:
    @pytest.mark.parametrize('zeilenart', [
        Zeilenart.TITEL, Zeilenart.TEXT, Zeilenart.ZUSCHLAG])
    def test_nur_leistungen(self, position, zeilenart):
        andere = services.position_hinzufuegen(
            beleg=position.beleg, bezeichnung='Zeile', menge=D('1'),
            einzelpreis=D('0'), steuersatz='19.00', zeilenart=zeilenart,
            zuschlag_prozent=(D('3') if zeilenart == Zeilenart.ZUSCHLAG
                              else None))
        with pytest.raises(FalscherStatus):
            _anlegen(andere)

    @pytest.mark.parametrize('typ', [
        BelegTyp.RECHNUNG, BelegTyp.LIEFERSCHEIN, BelegTyp.REGIEBERICHT])
    def test_nur_angebot_und_auftrag(self, kunde, typ):
        beleg = services.beleg_anlegen(kunde=kunde, typ=typ, betreff='X')
        position = services.position_hinzufuegen(
            beleg=beleg, bezeichnung='Leistung', menge=D('1'),
            einzelpreis=D('10'), steuersatz='19.00')
        with pytest.raises(FalscherStatus):
            _anlegen(position)

    def test_festgeschrieben_gesperrt_wieder_offen_aenderbar(
            self, position, kalkulation):
        services.beleg_festschreiben(beleg_id=position.beleg_id)
        kalkulation = Positionskalkulation.objects.get()
        zeile = kalkulation.zeilen.first()

        for vorgang in (kalkulation.save, kalkulation.delete, zeile.save,
                        zeile.delete):
            with pytest.raises(BelegNichtAenderbar):
                vorgang()

        services.beleg_wiedereroeffnen(beleg_id=position.beleg_id)
        kalkulation.save()
        zeile.save()

    def test_optionale_position_ohne_menge(self, position):
        option = services.position_hinzufuegen(
            beleg=position.beleg, bezeichnung='Option', menge=D('0'),
            einzelpreis=D('10'), steuersatz='19.00', optional=True)
        assert _anlegen(option).menge == 1

    def test_kalkulierte_menge_nie_null(self, kalkulation):
        with pytest.raises(IntegrityError), transaction.atomic():
            Positionskalkulation.objects.update(menge=0)

    def test_geloeschte_position_loescht_die_kalkulation(
            self, position, kalkulation):
        position.delete()
        assert not Positionskalkulation.objects.exists()
        assert not Kalkulationszeile.objects.exists()


@pytest.fixture
def vorlage(db):
    vorlage = Kalkulationsvorlage.objects.create(
        name='Wand F90', zuschlag_material=D('25'))
    Vorlagenzeile.objects.create(
        vorlage=vorlage, abschnitt=M, bezeichnung='Platte',
        menge=D('2.4'), menge_ansatz='1,2*2', preis=D('10'), reihenfolge=1)
    Vorlagenzeile.objects.create(
        vorlage=vorlage, abschnitt=L, bezeichnung='Montage', bezug=G,
        menge=D('4'), einheit='HUR', preis=D('60'), reihenfolge=2)
    return vorlage


@pytest.mark.django_db
class TestVorlageUndKopie:
    def test_vorlage_wird_kopiert(self, position, vorlage):
        neu = _anlegen(position)
        services.vorlage_uebernehmen(neu, vorlage)

        # 2,4 × 12,50 + 4 × 60 ÷ 20 = 30,00 + 12,00.
        assert _preis(position) == D('42.00')
        assert neu.vorlage_name == 'Wand F90'
        assert neu.zeilen.first().menge_ansatz == '1,2*2'

        Vorlagenzeile.objects.update(preis=D('99'))
        vorlage.delete()
        assert services.kalkulationswerte(
            Positionskalkulation.objects.get()).einheitspreis == D('42.00')

    def test_nur_in_eine_leere_kalkulation(self, kalkulation, vorlage):
        with pytest.raises(FalscherStatus):
            services.vorlage_uebernehmen(kalkulation, vorlage)
        assert kalkulation.zeilen.count() == len(A)

    def test_angebot_zu_auftrag(self, position, kalkulation):
        """Mit Rechenansatz und dem Preis von Hand; danach unabhängig."""
        Kalkulationszeile.objects.filter(
            pk=kalkulation.zeilen.first().pk).update(
                menge_ansatz='0,15*0,15*5')
        Belegposition.objects.filter(pk=position.pk).update(
            einzelpreis=D('41.00'))
        services.beleg_festschreiben(beleg_id=position.beleg_id)
        auftrag = services.beleg_umwandeln(
            beleg_id=position.beleg_id, neuer_typ=BelegTyp.AUFTRAG)

        kopie = Positionskalkulation.objects.get(position__beleg=auftrag)
        assert kopie.menge == 20
        assert kopie.position.einzelpreis == D('41.00')
        assert services.kalkulationswerte(kopie).einheitspreis == D('40.19')
        assert services.kalkulationsabweichung(kopie) == D('0.81')
        assert kopie.zeilen.first().menge_ansatz == '0,15*0,15*5'

        kopie.zeilen.all().delete()
        assert kalkulation.zeilen.count() == len(A)

    def test_duplizieren(self, position, kalkulation):
        duplikat = services.beleg_duplizieren(beleg_id=position.beleg_id)
        assert Positionskalkulation.objects.filter(
            position__beleg=duplikat.beleg).count() == 1

    def test_rechnung_ohne_kalkulation(self, position, kalkulation):
        services.beleg_festschreiben(beleg_id=position.beleg_id)
        rechnung = services.beleg_umwandeln(
            beleg_id=position.beleg_id, neuer_typ=BelegTyp.RECHNUNG)

        assert not Positionskalkulation.objects.filter(
            position__beleg=rechnung).exists()
        assert rechnung.positionen.get().einzelpreis == D('40.19')


@pytest.mark.django_db
class TestZeileAusDemKatalog:
    @pytest.mark.parametrize('abschnitt, felder, preis, zuschlag, bezug', [
        # Einkaufspreis: Der Zuschlag des Abschnitts gilt, nicht der VK.
        (M, {'einkaufspreis': D('10'), 'aufschlag': D('30')}, '10', None, E),
        (F, {'einkaufspreis': D('10'), 'fester_preis': D('99')},
         '10', None, E),
        # Nur Verkaufspreis: kein zweiter Aufschlag.
        (M, {'fester_preis': D('65')}, '65', D('0'), E),
        # Stundensatz.
        (L, {'fester_preis': D('61.30')}, '61.30', None, G),
        (M, {}, '0', D('0'), E),
    ])
    def test_preis_und_zuschlag(self, abschnitt, felder, preis, zuschlag,
                                bezug):
        artikel = Katalogposition.objects.create(
            bezeichnung='Artikel', kontierbar=False, **felder)
        artikel.refresh_from_db()

        werte = services.zeile_aus_katalog(artikel, abschnitt)

        assert (werte['preis'], werte['zuschlag'], werte['bezug']) == (
            D(preis), zuschlag, bezug)

    def test_geloeschter_artikel_laesst_die_zeile(self, kalkulation):
        artikel = Katalogposition.objects.create(
            bezeichnung='Platte', kontierbar=False, einkaufspreis=D('20'))
        kalkulation.zeilen.update(katalogposition=artikel)
        artikel.delete()

        assert kalkulation.zeilen.count() == len(A)
        assert services.kalkulationswerte(
            kalkulation).einheitspreis == D('40.19')


@pytest.mark.django_db
@pytest.mark.parametrize('gruppe, darf', [
    (gruppen.BUERO, False), (gruppen.PROJEKTLEITUNG, True)])
def test_nur_die_projektleitung_sieht_kalkulationen(konto, gruppe, darf):
    person = konto(gruppe, 'person')
    for modell in ('positionskalkulation', 'kalkulationszeile',
                   'kalkulationsvorlage', 'vorlagenzeile'):
        for art in ('view', 'add', 'change', 'delete'):
            assert person.has_perm(f'faktura.{art}_{modell}') is darf
