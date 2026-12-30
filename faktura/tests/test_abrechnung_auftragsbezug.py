"""Auftragsbezug und Zuschläge bei Neufassung, Umwandlung, Schlussrechnung und
Rechnungen über mehrere Aufträge. Sollwerte von Hand gerechnet."""

from datetime import date, time
from decimal import Decimal as D

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse

from erfassung.models import Eingangsrechnung, Erfassungszeile, Fremdleistung
from erfassung.services import in_rechnung_uebernehmen, zeile_erfassen
from faktura import services
from faktura.models import (
    Abnahme,
    Abnahmeart,
    Beleg,
    Belegposition,
    BelegTyp,
    Firma,
    Kontakt,
    Projekt,
    Rechnungsart,
    Zeilenart,
)

pytestmark = pytest.mark.django_db

TAG = date(2026, 11, 2)


@pytest.fixture
def projekt(db):
    Firma.objects.create(
        name='Zimmerei Beispiel GmbH', strasse='Weg 1', plz='84028',
        ort='Landshut', steuernummer='132/218/40391')
    kunde = Kontakt.anlegen(nummer='K-9100', name='Bauherr GmbH',
                            strasse='Am Platz 1', plz='84028', ort='Landshut')
    return Projekt.objects.create(nummer='2026-900', bezeichnung='Halle',
                                  kunde=kunde)


@pytest.fixture
def person(db):
    return get_user_model().objects.create_user(username='monteur')


def _position(beleg, nummer, menge, preis, einheit='HUR', text=None, **felder):
    return services.position_hinzufuegen(
        beleg=beleg, position=nummer, bezeichnung=text or f'Leistung {nummer}',
        menge=D(menge), einzelpreis=D(preis), steuersatz='19.00',
        einheit=einheit, **felder)


def _zuschlag(beleg, nummer, text, prozent, auf=''):
    return _position(beleg, nummer, '1', '0', einheit='', text=text,
                     zeilenart=Zeilenart.ZUSCHLAG, zuschlag_prozent=D(prozent),
                     zuschlag_auf=auf)


def _fest(beleg):
    return services.beleg_festschreiben(beleg_id=beleg.pk)


def _netto(beleg):
    return services.belegsummen(Beleg.objects.get(pk=beleg.pk)).netto


def _zahlen(beleg):
    services.zahlung_verbuchen(beleg_id=beleg.pk, datum=TAG,
                               betrag=services.offener_betrag(beleg))


@pytest.fixture
def auftrag(projekt):
    """10 Std zu 100, Planung pauschal 18.000, dazu 3 % Nebenkosten."""
    beleg = services.beleg_anlegen(projekt=projekt, typ=BelegTyp.AUFTRAG)
    _position(beleg, '10', '10', '100')
    _position(beleg, '20', '1', '18000', einheit='LS')
    _zuschlag(beleg, '90', 'Nebenkosten', '3')
    return _fest(beleg)


def _abschlag(auftragsposition, menge, preis, einheit=None,
              nebenkosten=False):
    beleg = services.beleg_anlegen(
        projekt=auftragsposition.beleg.projekt, typ=BelegTyp.RECHNUNG,
        rechnungsart=Rechnungsart.ABSCHLAG, leistungsdatum=TAG,
        leistungsdatum_bis=TAG)
    _position(beleg, auftragsposition.position, menge, preis,
              einheit=einheit or auftragsposition.einheit,
              text=auftragsposition.bezeichnung,
              auftragsposition=auftragsposition)
    if nebenkosten:
        _zuschlag(beleg, '90', 'Nebenkosten', '3')
    return _fest(beleg)


def _schluss(projekt):
    beleg = services.beleg_anlegen(
        projekt=projekt, typ=BelegTyp.RECHNUNG,
        rechnungsart=Rechnungsart.SCHLUSS, leistungsdatum=TAG)
    services.abschlaege_absetzen(beleg_id=beleg.pk)
    return beleg


def _stunden(person, auftragsposition, tag, bis=10):
    return zeile_erfassen(
        projekt=auftragsposition.beleg.projekt, benutzer=person,
        auftragsposition=auftragsposition, datum=date(2026, 10, tag),
        von=time(8), bis=time(bis), beschreibung='Montage')


def _uebernehmen(*zeilen, **felder):
    return in_rechnung_uebernehmen(
        zeilen=Erfassungszeile.objects.filter(pk__in=[z.pk for z in zeilen]),
        **felder)[0]


class TestNeufassung:

    def test_teilbetrag_in_der_schlussrechnung(self, auftrag, projekt):
        """5.000 von 18.000 als Abschlag, neu gefasst und bezahlt:
        18.000 + 540 Nebenkosten - 5.000."""
        planung = auftrag.positionen.get(position='20')
        _, neu = services.rechnung_korrigieren(
            beleg_id=_abschlag(planung, '1', '5000').pk)
        _zahlen(_fest(neu))

        assert _netto(_schluss(projekt)) == D('13540.00')

    def test_teilschlussrechnung_setzt_sie_ab(self, auftrag):
        planung = auftrag.positionen.get(position='20')
        _, neu = services.rechnung_korrigieren(
            beleg_id=_abschlag(planung, '1', '5000').pk)
        _zahlen(_fest(neu))
        abnahme = Abnahme.objects.create(
            auftrag=auftrag, art=Abnahmeart.TEIL, abgenommen_am=TAG)
        abnahme.positionen.add(planung)

        rechnung = services.rechnung_aus_abnahme(abnahme_id=abnahme.pk)

        assert _netto(rechnung) == D('13540.00')

    def test_zaehlt_weiter_gegen_den_auftrag(self, auftrag, projekt):
        montage = auftrag.positionen.get(position='10')
        rechnung = services.beleg_anlegen(
            projekt=projekt, typ=BelegTyp.RECHNUNG, leistungsdatum=TAG)
        _position(rechnung, '10', '10', '100', auftragsposition=montage)
        storno, neu = services.rechnung_korrigieren(
            beleg_id=_fest(rechnung).pk)
        _fest(neu)

        assert montage.abgerechnete_menge == 10
        assert not storno.positionen.filter(
            auftragsposition__isnull=False).exists()


def test_auftrag_zweimal_in_rechnung_wird_gemeldet(auftrag):
    def rechnung():
        beleg = services.beleg_umwandeln(beleg_id=auftrag.pk,
                                         neuer_typ=BelegTyp.RECHNUNG)
        beleg.leistungsdatum = TAG
        beleg.save()
        return beleg

    _fest(rechnung())
    with pytest.raises(services.MengeUeberschritten):
        _fest(rechnung())


class TestAbgesetzterAbschlag:

    @pytest.mark.parametrize('festgeschrieben', [False, True])
    def test_storno_wird_abgelehnt(self, auftrag, projekt, festgeschrieben):
        abschlag = _abschlag(auftrag.positionen.get(position='10'),
                             '6', '100')
        schluss = _schluss(projekt)
        if festgeschrieben:
            _fest(schluss)

        with pytest.raises(services.FalscherStatus):
            services.rechnung_korrigieren(beleg_id=abschlag.pk)

    def test_storno_bei_absetzung_von_hand(self, auftrag, projekt):
        """Abzugszeile ohne Verweis, erkannt an der Nummer im Text."""
        montage = auftrag.positionen.get(position='10')
        abschlag = _abschlag(montage, '6', '100')
        schluss = services.beleg_anlegen(
            projekt=projekt, typ=BelegTyp.RECHNUNG,
            rechnungsart=Rechnungsart.SCHLUSS, leistungsdatum=TAG)
        _position(schluss, '10', '10', '100', auftragsposition=montage)
        _position(schluss, '99', '1', '-600', einheit='LS', ist_abzug=True,
                  text=f'abzgl. Abschlag {abschlag.nummer}')

        with pytest.raises(services.FalscherStatus):
            services.rechnung_korrigieren(beleg_id=abschlag.pk)

    def test_storno_nach_loeschen_des_entwurfs(self, auftrag, projekt):
        abschlag = _abschlag(auftrag.positionen.get(position='10'),
                             '6', '100')
        _schluss(projekt).delete()

        _, neu = services.rechnung_korrigieren(beleg_id=abschlag.pk)

        assert neu.ist_entwurf


class TestSchlussrechnung:

    def test_zuschlag_einmal_bei_erfasster_leistung(
            self, auftrag, projekt, person):
        """Abschlag 2 Std + 3 % = 206, dann 2 Std in die Schlussrechnung:
        400 + 12 - 206."""
        montage = auftrag.positionen.get(position='10')
        abschlag = _uebernehmen(_stunden(person, montage, 6),
                                rechnungsart=Rechnungsart.ABSCHLAG)
        abschlag.leistungsdatum = abschlag.leistungsdatum_bis = TAG
        abschlag.save()
        _zahlen(_fest(abschlag))

        schluss = _uebernehmen(_stunden(person, montage, 7),
                               rechnungsart=Rechnungsart.SCHLUSS)

        assert _netto(schluss) == D('206.00')

    def test_nummern_des_auftrags_bleiben_frei(self, auftrag, projekt):
        """Pauschaler Abschlag ohne Bezug: Die Leistung wird von Hand mit den
        Nummern 10 und 20 eingetragen."""
        abschlag = services.beleg_anlegen(
            projekt=projekt, typ=BelegTyp.RECHNUNG,
            rechnungsart=Rechnungsart.ABSCHLAG, leistungsdatum=TAG,
            leistungsdatum_bis=TAG)
        _position(abschlag, '1', '1', '5000', einheit='LS')
        _fest(abschlag)

        schluss = _schluss(projekt)

        nummern = set(schluss.positionen.values_list('position', flat=True))
        assert nummern
        assert not nummern & {'10', '20', '90'}

    @pytest.mark.usefixtures('entwuerfe_nebeneinander')
    def test_erneut_absetzen_mit_weiterem_abschlag(self, auftrag, projekt):
        """600 + 400 Leistung mit 3 %, beide Abschläge bezahlt: Rest 0."""
        montage = auftrag.positionen.get(position='10')
        _zahlen(_abschlag(montage, '6', '100', nebenkosten=True))
        schluss = _schluss(projekt)
        _zahlen(_abschlag(montage, '4', '100', nebenkosten=True))

        services.abschlaege_absetzen(beleg_id=schluss.pk)

        assert _netto(schluss) == D('0.00')

    @pytest.mark.usefixtures('entwuerfe_nebeneinander')
    @pytest.mark.parametrize('menge_zuerst', [True, False])
    def test_erneut_absetzen_menge_und_teilbetrag(
            self, auftrag, projekt, menge_zuerst):
        """Von 10 Std zu 100 plus 3 % einmal 6 Std und einmal 400 pauschal,
        zusammen 1.030: Rest 0."""
        montage = auftrag.positionen.get(position='10')
        werte = [('6', '100', 'HUR'), ('1', '400', 'LS')]
        if not menge_zuerst:
            werte.reverse()
        _zahlen(_abschlag(montage, *werte[0], nebenkosten=True))
        schluss = _schluss(projekt)
        _zahlen(_abschlag(montage, *werte[1], nebenkosten=True))

        services.abschlaege_absetzen(beleg_id=schluss.pk)

        assert _netto(schluss) == D('0.00')
        assert services.mengenueberschreitungen(schluss) == []

    def test_zuschlag_des_nachtrags_aus_eigenem_abschlag(self, projekt):
        """Position 10 gibt es in Hauptauftrag und Nachtrag, 10 % nur auf die
        des Nachtrags. Beide Abschläge bezahlt: Rest 0."""
        haupt = services.beleg_anlegen(projekt=projekt, typ=BelegTyp.AUFTRAG)
        a = _position(haupt, '10', '1', '1000')
        nachtrag = services.nachtrag_anlegen(beleg_id=_fest(haupt).pk)
        b = _position(nachtrag, '10', '1', '500')
        _zuschlag(nachtrag, '20', 'Eilzuschlag', '10', '10')
        _fest(nachtrag)
        for position in (a, b):
            abschlag = services.beleg_anlegen(
                projekt=projekt, typ=BelegTyp.RECHNUNG,
                rechnungsart=Rechnungsart.ABSCHLAG, leistungsdatum=TAG,
                leistungsdatum_bis=TAG)
            _position(abschlag, '10', '1', position.einzelpreis,
                      auftragsposition=position)
            services.zuschlaege_ergaenzen(abschlag)
            _zahlen(_fest(abschlag))

        assert _netto(_schluss(projekt)) == D('0.00')

    @pytest.mark.usefixtures('entwuerfe_nebeneinander')
    def test_zuschlag_pauschaler_abschlaege_nur_einmal(self, projekt):
        def abschlag():
            beleg = services.beleg_anlegen(
                projekt=projekt, typ=BelegTyp.RECHNUNG,
                rechnungsart=Rechnungsart.ABSCHLAG, leistungsdatum=TAG,
                leistungsdatum_bis=TAG)
            _position(beleg, '10', '1', '1000', einheit='LS')
            _zuschlag(beleg, '20', 'Nebenkosten', '3')
            _zahlen(_fest(beleg))

        abschlag()
        schluss = _schluss(projekt)
        abschlag()
        services.abschlaege_absetzen(beleg_id=schluss.pk)

        assert schluss.positionen.filter(
            zeilenart=Zeilenart.ZUSCHLAG).count() == 1

    @pytest.mark.usefixtures('entwuerfe_nebeneinander')
    def test_erneut_absetzen_mit_weiterem_teilbetrag(self, auftrag, projekt):
        """Zweimal 5.000 von 18.000: 18.540 - 10.000."""
        planung = auftrag.positionen.get(position='20')
        _zahlen(_abschlag(planung, '1', '5000'))
        schluss = _schluss(projekt)
        _zahlen(_abschlag(planung, '1', '5000'))

        services.abschlaege_absetzen(beleg_id=schluss.pk)

        assert _netto(schluss) == D('8540.00')


def test_stornierte_rechnung_wird_nicht_dupliziert(projekt, buero):
    rechnung = services.beleg_anlegen(
        projekt=projekt, typ=BelegTyp.RECHNUNG, leistungsdatum=TAG)
    _position(rechnung, '10', '1', '100')
    rechnung = _fest(rechnung)
    services.rechnung_korrigieren(beleg_id=rechnung.pk)

    with pytest.raises(services.FalscherStatus):
        services.beleg_duplizieren(beleg_id=rechnung.pk)
    url = reverse('admin:faktura_rechnung_detail_duplizieren',
                  args=[rechnung.pk])
    assert buero.get(url).status_code == 403


class TestZuschlaegeMehrererPositionen:
    """Übernahme erfasster Leistung mit den Zuschlägen des Auftrags."""

    def _mengen(self, person, *positionen):
        return [Erfassungszeile.objects.create(
            projekt=p.beleg.projekt, auftragsposition=p, benutzer=person,
            menge=p.menge, beschreibung='x') for p in positionen]

    @pytest.mark.parametrize('nacheinander', [False, True])
    def test_gleicher_name_je_titel(self, projekt, person, nacheinander):
        """1.000 - 10 % und 2.000 - 5 %: 900 + 1.900."""
        auftrag = services.beleg_anlegen(projekt=projekt, typ=BelegTyp.AUFTRAG)
        a = _position(auftrag, '01.10', '10', '100', einheit='MTK')
        _zuschlag(auftrag, '01.90', 'Nachlass', '-10', '01')
        b = _position(auftrag, '02.10', '10', '200', einheit='MTK')
        _zuschlag(auftrag, '02.90', 'Nachlass', '-5', '02')
        _fest(auftrag)
        erste, zweite = self._mengen(person, a, b)

        if nacheinander:
            rechnung = _uebernehmen(erste)
            _uebernehmen(zweite, beleg=rechnung)
        else:
            rechnung = _uebernehmen(erste, zweite)

        assert _netto(rechnung) == D('2800.00')

    def _auftrag_und_nachtrag(self, projekt, zuschlag_haupt, zuschlag_nach):
        haupt = services.beleg_anlegen(projekt=projekt, typ=BelegTyp.AUFTRAG)
        a = _position(haupt, '10', '10', '100', einheit='MTK')
        if zuschlag_haupt:
            _zuschlag(haupt, '20', *zuschlag_haupt)
        nachtrag = services.nachtrag_anlegen(beleg_id=_fest(haupt).pk)
        b = _position(nachtrag, '10', '1', '50', einheit='MTK')
        if zuschlag_nach:
            _zuschlag(nachtrag, '20', *zuschlag_nach)
        _fest(nachtrag)
        return a, b

    def test_zuschlag_folgt_der_neuen_nummer(self, projekt, person):
        """1.000 und 50 mit 50 % Eilzuschlag darauf: 1.075. Beide Positionen
        haben in ihrem Auftrag die 10."""
        a, b = self._auftrag_und_nachtrag(
            projekt, None, ('Eilzuschlag', '50', '10'))

        rechnung = _uebernehmen(*self._mengen(person, a, b))

        assert _netto(rechnung) == D('1075.00')
        assert services.zuschlaege_auf_fremdem_auftrag(rechnung) == []

    def test_nachlass_nur_im_hauptauftrag(self, projekt, person):
        """1.050 - 5 % auf 1.000. Der Hinweis erscheint, wenn der Bezug von
        Hand auf alles gestellt ist."""
        a, b = self._auftrag_und_nachtrag(projekt, ('Nachlass', '-5'), None)

        rechnung = _uebernehmen(*self._mengen(person, a, b))

        assert _netto(rechnung) == D('1000.00')
        assert services.zuschlaege_auf_fremdem_auftrag(rechnung) == []
        rechnung.positionen.filter(bezeichnung='Nachlass').update(
            zuschlag_auf='')
        nachlass, = services.zuschlaege_auf_fremdem_auftrag(rechnung)
        assert nachlass.bezeichnung == 'Nachlass'

    def test_kein_hinweis_bei_gleichem_zuschlag(self, projekt, person):
        """3 % auf 1.050."""
        a, b = self._auftrag_und_nachtrag(
            projekt, ('Nebenkosten', '3'), ('Nebenkosten', '3'))

        rechnung = _uebernehmen(*self._mengen(person, a, b))

        assert _netto(rechnung) == D('1081.50')
        assert services.zuschlaege_auf_fremdem_auftrag(rechnung) == []


def test_fremdleistung_in_anderer_einheit_verbraucht_nichts(projekt):
    """3 Stk zu einer Position über 40 m²: offen bleiben 40."""
    auftrag = services.beleg_anlegen(projekt=projekt, typ=BelegTyp.AUFTRAG)
    position = _position(auftrag, '10', '40', '50', einheit='MTK')
    _fest(auftrag)
    eingang = Eingangsrechnung.objects.create(
        lieferant=Kontakt.objects.create(
            name='Lieferant', ist_kunde=False, ist_lieferant=True),
        nummer='1', datum=TAG, betrag_netto=D('30'))
    fremd = Fremdleistung.objects.create(
        rechnung=eingang, projekt=projekt, auftragsposition=position,
        bezeichnung='Anfahrt', menge=D('3'), einheit='C62',
        einkaufspreis=D('10'))
    rechnung, _ = in_rechnung_uebernehmen(
        zeilen=Erfassungszeile.objects.none(), fremdleistungen=[fremd])
    rechnung.leistungsdatum = TAG
    rechnung.save()
    _fest(rechnung)

    assert position.offene_menge == 40


def test_mahnung_eines_teils_abgesetzten_abschlags(projekt):
    """2.380,00, davon 1.000,00 gezahlt. Die Teilschlussrechnung über die
    Hälfte fordert 690,00 davon, gemahnt werden 690,00."""
    auftrag = services.beleg_anlegen(projekt=projekt, typ=BelegTyp.AUFTRAG)
    positionen = [_position(auftrag, n, '1', '1000') for n in ('10', '20')]
    _fest(auftrag)
    abschlag = services.beleg_anlegen(
        projekt=projekt, typ=BelegTyp.RECHNUNG,
        rechnungsart=Rechnungsart.ABSCHLAG, leistungsdatum=TAG,
        leistungsdatum_bis=TAG)
    for p in positionen:
        _position(abschlag, p.position, '1', '1000', auftragsposition=p)
    abschlag = _fest(abschlag)
    services.zahlung_verbuchen(beleg_id=abschlag.pk, datum=TAG,
                               betrag=D('1000'))
    abnahme = Abnahme.objects.create(auftrag=auftrag, art=Abnahmeart.TEIL,
                                     abgenommen_am=TAG)
    abnahme.positionen.add(positionen[0])
    _fest(services.rechnung_aus_abnahme(abnahme_id=abnahme.pk))
    Beleg.objects.filter(pk=abschlag.pk).update(faellig_am=date(2026, 4, 1))

    mahnung = services.mahnung_erstellen(beleg_id=abschlag.pk, stufe=1)

    zeile = mahnung.positionen.get(bezeichnung__startswith='Rechnung')
    assert zeile.einzelpreis == D('690.00')
    assert 'gefordert 690,00' in zeile.bezeichnung
    assert 'bezahlt 1.000,00' in zeile.bezeichnung


class TestMengeDerSchlussrechnung:
    """R-179: Die Menge kommt aus den Abschlägen, der Preis aus dem Auftrag.

    Regression: Ein vom Auftrag abweichender Preis galt als Teilbetrag, und
    die Schlussrechnung berechnete alle beauftragten statt der erbrachten
    Stunden.
    """

    @staticmethod
    def _auftrag(projekt, menge, einheit, preis):
        beleg = services.beleg_anlegen(projekt=projekt, typ=BelegTyp.AUFTRAG)
        _position(beleg, '10', menge, preis, einheit=einheit)
        return _fest(beleg).positionen.get()

    @staticmethod
    def _neuer_preis(position, preis):
        services.beleg_wiedereroeffnen(beleg_id=position.beleg_id)
        position = Belegposition.objects.get(pk=position.pk)
        position.einzelpreis = D(preis)
        position.save()
        _fest(position.beleg)

    @pytest.mark.parametrize('beauftragt, abschlaege, preis, menge, rest', [
        # 6 x 110 - 600
        (('10', 'HUR', '100'), [('6', '100')], '110', '6', '60'),
        # 8 x 110 - 800
        (('10', 'HUR', '100'), [('4', '100'), ('4', '100')], '110', '8', '80'),
        # 6 x 90 - 600
        (('10', 'HUR', '100'), [('6', '100')], '90', '6', '-60'),
        # Preis nur im Abschlag geändert: 6 x 100 - 540
        (('10', 'HUR', '100'), [('6', '90')], None, '6', '60'),
        # 4 x 110 - 400
        (('10', 'C62', '100'), [('4', '100')], '110', '4', '40'),
        # 1 x 1.100 - 1.000
        (('3', 'LS', '1000'), [('1', '1000')], '1100', '1', '100'),
        # 0,3 x 20.000 - 5.400
        (('1', 'LS', '18000'), [('0.3', '18000')], '20000', '0.3', '600'),
        # Teilbeträge einer Pauschale: 18.000 - 5.000 - 4.000
        (('1', 'LS', '18000'), [('1', '5000'), ('1', '4000')], None, '1',
         '9000'),
        # 20.000 - 5.000
        (('1', 'LS', '18000'), [('1', '5000')], '20000', '1', '15000'),
        # Zweimal alles zum Teilpreis: 40 x 50 - 800 - 800
        (('40', 'MTK', '50'), [('40', '20'), ('40', '20')], None, '40', '400'),
        # Teilbetrag in anderer Einheit: 40 x 50 - 500
        (('40', 'MTK', '50'), [('1', '500', 'LS')], None, '40', '1500'),
        # Mehr als beauftragt, zum Vertragspreis: 12 x 100 - 1.200
        (('10', 'HUR', '100'), [('12', '100')], None, '12', '0'),
    ])
    def test_menge_und_betrag(self, projekt, beauftragt, abschlaege, preis,
                              menge, rest):
        position = self._auftrag(projekt, *beauftragt)
        for zeile in abschlaege:
            _zahlen(_abschlag(position, *zeile))
        if preis:
            self._neuer_preis(position, preis)

        schluss = _schluss(projekt)

        leistung = schluss.positionen.get(ist_abzug=False)
        assert leistung.menge == D(menge)
        assert leistung.einzelpreis == D(preis or beauftragt[2])
        assert _netto(schluss) == D(rest)
