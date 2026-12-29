"""Positionen eines Fremdangebots im eigenen Angebot."""

from decimal import Decimal

import pytest
from django.urls import reverse

from erfassung import services
from erfassung.models import Fremdangebot, Fremdangebotsposition
from faktura.models import Beleg, BelegTyp, Kontakt, Projekt
from faktura.services import beleg_anlegen

pytestmark = pytest.mark.django_db


@pytest.fixture
def angebot(projekt):
    lieferant = Kontakt.objects.create(
        name='Fenster Huber', ist_lieferant=True, ist_kunde=False)
    angebot = Fremdangebot.objects.create(
        projekt=projekt, lieferant=lieferant, nummer='A-17', geprueft=True)
    for nr, name, menge, preis, betrag, optional in (
            ('1', 'Fenster', '2', '500', None, False),
            ('2', 'Schrauben', '600', '0.685', None, False),
            ('3', 'Rabattiert', '4', '100', '360', False),
            ('4', 'Rollladen', '2', '80', None, True),
            ('5', 'Nachlass', '1', '-50', None, False)):
        Fremdangebotsposition.objects.create(
            angebot=angebot, position=nr, bezeichnung=name, langtext='LT',
            menge=Decimal(menge), einzelpreis=Decimal(preis),
            betrag_netto=betrag and Decimal(betrag), optional=optional)
    return angebot


@pytest.fixture
def entwurf(projekt):
    return beleg_anlegen(projekt=projekt, typ=BelegTyp.ANGEBOT)


@pytest.fixture
def leitung(client, django_user_model):
    client.force_login(django_user_model.objects.create_superuser('chefin'))
    return client


def _uebernehmen(angebot, beleg, *nummern, aufschlag='15'):
    return services.in_angebot_uebernehmen(
        angebot_id=angebot.pk, beleg_id=beleg.pk, aufschlag=Decimal(aufschlag),
        position_ids=[p.pk for p in angebot.positionen.filter(
            position__in=nummern)])


@pytest.mark.parametrize(('einkauf', 'aufschlag', 'verkauf'), [
    ('100', '15', '115.00'), ('0.685', '15', '0.79'), ('100', '0', '100.00'),
    ('1.005', '0', '1.01'), ('33.60', '12.5', '37.80'), ('100', '-10', '90.00')])
def test_verkaufspreis(einkauf, aufschlag, verkauf):
    assert services.verkaufspreis(
        Decimal(einkauf), Decimal(aufschlag)) == Decimal(verkauf)


def test_positionen_mit_aufschlag(angebot, entwurf):
    _uebernehmen(angebot, entwurf, '1', '2', '3', '4')

    assert list(entwurf.positionen.values_list(
        'bezeichnung', 'menge', 'einzelpreis', 'optional')) == [
        ('Fenster', 2, Decimal('575.00'), False),
        ('Schrauben', 600, Decimal('0.79'), False),
        # Einkauf 90 nach Rabatt auf der Zeile.
        ('Rabattiert', 4, Decimal('103.50'), False),
        ('Rollladen', 2, Decimal('92.00'), True)]
    position = entwurf.positionen.first()
    assert position.lieferant == angebot.lieferant
    assert position.langtext == 'LT' and position.steuersatz
    assert angebot.positionen.first().uebernommen_in == position


@pytest.mark.parametrize('menge, preis, betrag, aufschlag, soll', [
    # Preis je 100 Stk im Angebot: 34,00 + 20 %.
    ('10000', '0', '34.00', '20', '40.80'),
    ('5000', '0.0034', None, '20', '20.40'),
    ('1000', '0.0149', None, '10', '16.39'),
])
def test_kleine_preise_als_pauschale(angebot, entwurf, menge, preis, betrag,
                                     aufschlag, soll):
    """Der auf Cent gerundete Preis je Stück verfehlte den Betrag um bis zu
    100 %."""
    Fremdangebotsposition.objects.create(
        angebot=angebot, position='9', bezeichnung='Klammern',
        menge=Decimal(menge), einzelpreis=Decimal(preis),
        betrag_netto=betrag and Decimal(betrag), einheit='C62')

    position, = _uebernehmen(angebot, entwurf, '9', aufschlag=aufschlag)

    assert (position.menge, position.einheit) == (1, 'LS')
    assert position.einzelpreis == Decimal(soll)
    assert 'Stk' in position.bezeichnung


@pytest.mark.parametrize('aenderung, einkauf, betrag', [
    ({'menge': Decimal('10')}, '500', '5000.00'),
    ({'einzelpreis': Decimal('50')}, '50', '100.00'),
    # Betrag laut Dokument mitgeändert: bleibt, Preis daraus.
    ({'menge': Decimal('4'), 'betrag_netto': Decimal('1800')}, '450',
     '1800.00'),
])
def test_berichtigte_position_rechnet_den_betrag_neu(
        angebot, aenderung, einkauf, betrag):
    """2 × 500,00."""
    position = angebot.positionen.get(position='1')
    for name, wert in aenderung.items():
        setattr(position, name, wert)
    position.save()

    position.refresh_from_db()
    assert position.einkaufspreis == Decimal(einkauf)
    assert position.betrag_netto == Decimal(betrag)


def test_berichtigte_menge_einer_rabattzeile(angebot):
    """20 × 5,00 abzüglich 10 %, gelesen mit Menge 2: Der Betrag laut
    Dokument bleibt."""
    position = Fremdangebotsposition.objects.create(
        angebot=angebot, bezeichnung='Bretter', menge=Decimal('2'),
        einzelpreis=Decimal('5'), betrag_netto=Decimal('90'))
    position.menge = Decimal('20')
    position.save()

    position.refresh_from_db()
    assert position.einkaufspreis == Decimal('4.5')


def test_geloeschte_position_gibt_frei(angebot, entwurf):
    _uebernehmen(angebot, entwurf, '1')
    entwurf.positionen.all().delete()
    assert angebot.positionen.first().uebernommen_in is None


@pytest.mark.parametrize('fall', ['ungeprueft', 'projekt', 'rechnung'])
def test_abgelehnt(angebot, entwurf, kunde, projekt, fall):
    if fall == 'ungeprueft':
        Fremdangebot.objects.update(geprueft=False)
    elif fall == 'projekt':
        Fremdangebot.objects.update(projekt=Projekt.objects.create(
            nummer='2026-099', bezeichnung='Anderes', kunde=kunde))
    else:
        entwurf = beleg_anlegen(projekt=projekt, typ=BelegTyp.RECHNUNG)
    with pytest.raises(services.ZielUngeeignet):
        _uebernehmen(angebot, entwurf, '1')
    assert not entwurf.positionen.exists()


class TestDialog:

    def _url(self, angebot):
        return reverse('admin:erfassung_fremdangebot_detail_in_angebot',
                       args=[angebot.pk])

    def test_vorauswahl(self, leitung, angebot, entwurf):
        _uebernehmen(angebot, entwurf, '2')
        form = leitung.get(self._url(angebot)).context['form']
        assert [z['position'].position for z in form.zeilen
                if z['nehmen'].value()] == ['1', '3']
        assert form['ziel'].value() == entwurf.pk

    def test_neues_angebot(self, leitung, angebot, projekt):
        erste = angebot.positionen.first()
        antwort = leitung.post(self._url(angebot), {
            'ziel': 'neu', 'aufschlag': '10', f'nehmen_{erste.pk}': 'on'})

        beleg = Beleg.objects.get(typ=BelegTyp.ANGEBOT)
        assert beleg.projekt == projekt
        assert beleg.positionen.get().einzelpreis == Decimal('550.00')
        seite = leitung.get(antwort.url).content.decode()
        assert reverse('admin:erfassung_fremdangebot_change',
                       args=[angebot.pk]) in seite

    def test_ohne_auswahl_entsteht_kein_angebot(self, leitung, angebot):
        antwort = leitung.post(self._url(angebot),
                               {'ziel': 'neu', 'aufschlag': '10'})
        assert antwort.status_code == 200
        assert not Beleg.objects.filter(typ=BelegTyp.ANGEBOT).exists()

    def test_einstieg_am_angebot(self, leitung, angebot, entwurf, projekt):
        maske = reverse('admin:faktura_angebot_change', args=[entwurf.pk])
        einstieg = reverse('admin:faktura_angebot_detail_fremdangebot',
                           args=[entwurf.pk])
        assert einstieg in leitung.get(maske).content.decode()
        # Ein Fremdangebot: direkt in den Dialog.
        ziel = f'{self._url(angebot)}?beleg={entwurf.pk}'
        assert leitung.get(einstieg).url == ziel

        zweites = Fremdangebot.objects.create(projekt=projekt, geprueft=True)
        Fremdangebotsposition.objects.create(angebot=zweites, bezeichnung='X')
        assert ziel in leitung.get(einstieg).content.decode()

        Fremdangebot.objects.update(geprueft=False)
        assert einstieg not in leitung.get(maske).content.decode()
