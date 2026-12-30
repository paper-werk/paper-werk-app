"""Prüfung vor dem Festschreiben der Schluss- und Teilschlussrechnung
(``services.schluss_pruefen``): Sperren, Hinweise, Bestätigung und Maske.
Sollwerte von Hand gerechnet, netto; Leistungen je 10.000."""

from decimal import Decimal as D

import pytest
from django.urls import reverse

from faktura import services
from faktura.models import (
    Abnahme,
    Abnahmeart,
    Beleg,
    Belegposition,
    BelegTyp,
    Rechnungsart,
)
from faktura.tests.test_teilschluss_zahlung import (  # noqa: F401
    TAG,
    _abschlag,
    _auftrag,
    _position,
    _schluss,
    _teilschluss,
    _zahlen,
    projekt,
)

pytestmark = pytest.mark.django_db


def _pruefen(beleg):
    return services.schluss_pruefen(beleg)


@pytest.fixture
def schluss(projekt):  # noqa: F811
    """10.000, Abschläge 3.000 (bezahlt) und 2.000 (offen): 7.000."""
    dach, = _auftrag(projekt, 'Dach')
    _zahlen(_abschlag(projekt, (dach, '3000')), '3000')
    _abschlag(projekt, (dach, '2000'))
    return _schluss(projekt)


class TestRechenweg:

    def test_werte(self, schluss):
        p = _pruefen(schluss)

        assert (p.leistung, p.abgesetzt, p.netto, p.brutto) == (
            D('10000'), D('-3000'), D('7000'), D('8330'))
        assert [(a.gestellt, a.bezahlt, a.abgesetzt) for a in p.abschlaege] \
            == [(D('3000'), D('3000'), D('3000')),
                (D('2000'), D('0'), D('0'))]
        assert p.sperren == []
        assert p.fehlbetrag == 0


class TestSperren:

    def test_nicht_abgesetzt_einmal_genannt(self, projekt):  # noqa: F811
        dach, = _auftrag(projekt, 'Dach')
        abschlag = _abschlag(projekt, (dach, '3000'))
        rechnung = services.beleg_anlegen(
            projekt=projekt, typ=BelegTyp.RECHNUNG,
            rechnungsart=Rechnungsart.SCHLUSS, leistungsdatum=TAG)
        _position(rechnung, 'Dach', '10000', dach)

        sperre, = _pruefen(rechnung).sperren
        assert abschlag.nummer in str(sperre)

    def test_keine_leistung(self, projekt):  # noqa: F811
        """Nur eine Anzahlung ohne Auftragsbezug, bezahlt."""
        abschlag = services.beleg_anlegen(
            projekt=projekt, typ=BelegTyp.RECHNUNG,
            rechnungsart=Rechnungsart.ABSCHLAG, leistungsdatum=TAG,
            leistungsdatum_bis=TAG)
        _position(abschlag, 'Anzahlung', '1000')
        _zahlen(services.beleg_festschreiben(beleg_id=abschlag.pk), '1000')
        rechnung = _schluss(projekt)

        assert _pruefen(rechnung).sperren
        with pytest.raises(services.RechnungWiderspruechlich):
            services.beleg_festschreiben(beleg_id=rechnung.pk)

    def test_doppelt_abgesetzt(self, schluss):
        """Bestand oder Import: zweite Abzugszeile auf denselben Abschlag."""
        abzug = schluss.positionen.filter(ist_abzug=True).first()
        services.position_hinzufuegen(
            beleg=schluss, bezeichnung='noch einmal', menge=D('1'),
            einheit='LS', einzelpreis=abzug.einzelpreis, steuersatz='19.00',
            ist_abzug=True, abgesetzte_position=abzug.abgesetzte_position)

        with pytest.raises(services.RechnungWiderspruechlich):
            services.beleg_festschreiben(beleg_id=schluss.pk)

    def test_falscher_abzugsbetrag(self, schluss):
        """Ein Abzug von 2.500 statt 3.000 fällt nur der Gegenprobe auf."""
        Belegposition.objects.filter(
            beleg=schluss, einzelpreis=D('-3000')).update(
            einzelpreis=D('-2500'))

        sperre, = _pruefen(schluss).sperren
        assert isinstance(sperre, services.RechnungWiderspruechlich)


class TestVergleichMitDemAuftrag:

    def test_vergessene_leistung(self, projekt):  # noqa: F811
        """Fassade fehlt; 500 Mehrleistung am Dach gleichen das nicht
        aus."""
        dach, fassade = _auftrag(projekt, 'Dach', 'Fassade')
        _zahlen(_abschlag(projekt, (dach, '3000')), '3000')
        rechnung = _schluss(projekt)
        _position(rechnung, 'Mehraufwand', '500', dach)

        p = _pruefen(rechnung)

        assert p.fehlbetrag == D('10000')
        assert [(f.betrag, fassade.bezeichnung in f.text)
                for f in p.vergleich.fehlend] == [(D('10000'), True)]
        assert [z.betrag for z in p.vergleich.zuviel] == [D('500')]

    def test_minderung_ohne_auftragsposition(self, projekt):  # noqa: F811
        """Eine Obergrenze verrechnet sich nicht mit Mehrleistung."""
        dach, = _auftrag(projekt, 'Dach')
        rechnung = _schluss(projekt)
        for text, preis, position in (('Dach', '10000', dach),
                                      ('Mehraufwand', '700', None),
                                      ('Obergrenze', '-642', None)):
            _position(rechnung, text, preis, position)

        vergleich = _pruefen(rechnung).vergleich

        assert [z.betrag for z in vergleich.zuviel] == [D('700')]
        assert [a.betrag for a in vergleich.abgezogen] == [D('642')]

    def test_fruehere_rechnungen_zaehlen(self, projekt):  # noqa: F811
        dach, fassade = _auftrag(projekt, 'Dach', 'Fassade')
        _teilschluss(dach)
        rechnung = _schluss(projekt)
        _position(rechnung, 'Fassade', '9000', fassade)

        assert _pruefen(rechnung).fehlbetrag == D('1000')

    def test_teilschluss_nur_gegen_die_teilleistung(self, projekt):  # noqa: F811
        dach, _ = _auftrag(projekt, 'Dach', 'Fassade')
        abnahme = Abnahme.objects.create(
            auftrag=dach.beleg, art=Abnahmeart.TEIL, abgenommen_am=TAG)
        abnahme.positionen.add(dach)

        teil = services.rechnung_aus_abnahme(abnahme_id=abnahme.pk)

        assert _pruefen(teil).fehlbetrag == 0


@pytest.mark.usefixtures('mit_bestaetigung')
class TestBestaetigung:

    def _fest(self, beleg, **felder):
        return services.beleg_festschreiben(beleg_id=beleg.pk, **felder)

    @pytest.mark.parametrize('betrag', [None, D('8329.99')])
    def test_ohne_oder_mit_altem_betrag(self, schluss, betrag):
        with pytest.raises(services.PruefungNichtBestaetigt):
            self._fest(schluss, betrag_bestaetigt=betrag)
        schluss.refresh_from_db()
        assert schluss.ist_entwurf

    def test_mit_betrag(self, schluss):
        beleg = self._fest(schluss, betrag_bestaetigt=D('8330'))

        assert '8.330,00' in Beleg.objects.get(pk=beleg.pk).pruefvermerk

    def test_zahlbetrag_nach_umlage(self, projekt, buero):  # noqa: F811
        """10.000 netto, 11.900 brutto, 2 % Umlage vom Brutto: 11.662."""
        projekt.umlage_prozent, projekt.umlage_bezeichnung = D('2'), 'Umlage'
        projekt.umlage_grundlage = 'brutto'
        projekt.save()
        dach, = _auftrag(projekt, 'Dach')
        rechnung = _schluss(projekt)
        _position(rechnung, 'Dach', '10000', dach)
        services.zuschlaege_nachrechnen(rechnung)

        seite = buero.get(reverse(
            'admin:faktura_schlussrechnung_detail_versenden',
            args=[rechnung.pk])).content.decode()

        assert 'name="betrag_bestaetigt" value="11662.00"' in seite
        assert '-238,00' in seite
        with pytest.raises(services.PruefungNichtBestaetigt):
            self._fest(rechnung, betrag_bestaetigt=D('11900'))
        assert self._fest(rechnung, betrag_bestaetigt=D('11662')).nummer

    def test_fehlbetrag_eigens(self, projekt):  # noqa: F811
        """Fassade fehlt: 10.000 unter dem Auftrag."""
        dach, _ = _auftrag(projekt, 'Dach', 'Fassade')
        rechnung = services.beleg_anlegen(
            projekt=projekt, typ=BelegTyp.RECHNUNG,
            rechnungsart=Rechnungsart.SCHLUSS, leistungsdatum=TAG)
        _position(rechnung, 'Dach', '10000', dach)

        for fehlbetrag in (None, D('9999')):
            with pytest.raises(services.PruefungNichtBestaetigt):
                self._fest(rechnung, betrag_bestaetigt=D('11900'),
                           fehlbetrag_bestaetigt=fehlbetrag)
        assert self._fest(rechnung, betrag_bestaetigt=D('11900'),
                          fehlbetrag_bestaetigt=D('10000')).nummer

    def test_mehrmenge_weiter_eigens(self, projekt):  # noqa: F811
        """Dach schon mit einer gewöhnlichen Rechnung abgerechnet: Der
        bestätigte Betrag genügt nicht."""
        dach, = _auftrag(projekt, 'Dach')
        erste = services.beleg_anlegen(
            projekt=projekt, typ=BelegTyp.RECHNUNG, leistungsdatum=TAG)
        _position(erste, 'Dach', '10000', dach)
        self._fest(erste)
        rechnung = services.beleg_anlegen(
            projekt=projekt, typ=BelegTyp.RECHNUNG,
            rechnungsart=Rechnungsart.SCHLUSS, leistungsdatum=TAG)
        _position(rechnung, 'Dach', '10000', dach)

        with pytest.raises(services.MengeUeberschritten):
            self._fest(rechnung, betrag_bestaetigt=D('11900'))
        assert self._fest(rechnung, betrag_bestaetigt=D('11900'),
                          mengen_bestaetigt=True).nummer

    def test_andere_rechnungen_ohne(self, projekt):  # noqa: F811
        rechnung = services.beleg_anlegen(
            projekt=projekt, typ=BelegTyp.RECHNUNG, leistungsdatum=TAG)
        _position(rechnung, 'Reparatur', '100')

        assert self._fest(rechnung).pruefvermerk == ''


@pytest.mark.usefixtures('mit_bestaetigung')
class TestMaske:

    @staticmethod
    def _url(beleg, aktion='versenden'):
        return reverse(f'admin:faktura_schlussrechnung_detail_{aktion}',
                       args=[beleg.pk])

    def test_betrag_zum_bestaetigen(self, buero, schluss):
        inhalt = buero.get(self._url(schluss)).content.decode()

        assert 'name="betrag_bestaetigt" value="8330.00"' in inhalt
        assert 'name="fehlbetrag_bestaetigt"' not in inhalt
        assert 'name="nur_festschreiben"' in inhalt

    def test_festschreiben(self, buero, schluss):
        ohne = buero.post(self._url(schluss), {'nur_festschreiben': '1'})
        assert ohne.status_code == 200
        assert Beleg.objects.get(pk=schluss.pk).ist_entwurf

        buero.post(self._url(schluss), {'nur_festschreiben': '1',
                                        'betrag_bestaetigt': '8330.00'})

        beleg = Beleg.objects.get(pk=schluss.pk)
        assert not beleg.ist_entwurf
        seite = buero.get(reverse('admin:faktura_schlussrechnung_change',
                                  args=[beleg.pk])).content.decode()
        assert '8.330,00 € brutto bestätigt' in seite

    def test_fehlbetrag(self, buero, projekt):  # noqa: F811
        dach, _ = _auftrag(projekt, 'Dach', 'Fassade')
        rechnung = services.beleg_anlegen(
            projekt=projekt, typ=BelegTyp.RECHNUNG,
            rechnungsart=Rechnungsart.SCHLUSS, leistungsdatum=TAG)
        _position(rechnung, 'Dach', '10000', dach)

        inhalt = buero.get(self._url(rechnung)).content.decode()

        assert 'name="fehlbetrag_bestaetigt" value="10000.00"' in inhalt

    def test_sperre_ohne_knoepfe(self, buero, projekt):  # noqa: F811
        """Abschlag nicht abgesetzt: nur der Weg zum Absetzen."""
        dach, = _auftrag(projekt, 'Dach')
        _abschlag(projekt, (dach, '3000'))
        rechnung = services.beleg_anlegen(
            projekt=projekt, typ=BelegTyp.RECHNUNG,
            rechnungsart=Rechnungsart.SCHLUSS, leistungsdatum=TAG)
        _position(rechnung, 'Dach', '10000', dach)

        inhalt = buero.get(self._url(rechnung)).content.decode()

        assert self._url(rechnung, 'abschlaege') in inhalt
        for knopf in ('nur_festschreiben', 'herunterladen', 'senden'):
            assert f'name="{knopf}"' not in inhalt

    def test_abschlaege_absetzen_nennt_den_neuen_betrag(self, buero,
                                                        projekt):  # noqa: F811
        """Zahlung nach dem Absetzen: 11.900, danach 8.330."""
        dach, = _auftrag(projekt, 'Dach')
        abschlag = _abschlag(projekt, (dach, '3000'))
        rechnung = _schluss(projekt)
        _zahlen(abschlag, '3000')

        antwort = buero.get(self._url(rechnung, 'abschlaege'), follow=True)

        text, = [str(m) for m in antwort.context['messages']]
        assert '8.330,00' in text and '11.900,00' in text

    def test_listenaktion_schreibt_nicht_fest(self, buero, schluss):
        buero.post(reverse('admin:faktura_schlussrechnung_changelist'),
                   {'action': 'action_festschreiben',
                    '_selected_action': [schluss.pk]})

        assert Beleg.objects.get(pk=schluss.pk).ist_entwurf
