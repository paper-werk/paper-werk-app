"""Kein Abschlag bleibt neben der Schlussrechnung stehen: ein Entwurf nach dem
anderen (``pruefe_nacheinander``) und keine Schlussrechnung ohne Absetzung
(``pruefe_abschlaege_abgesetzt``).

Regression: Auftrag 10.000, Abschlag 3.000, dazu 2.000 neben dem Entwurf der
Schlussrechnung: gefordert waren 12.000. Ohne Absetzung waren es 13.000.
"""

from datetime import time
from decimal import Decimal as D

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse

from erfassung.models import Erfassungszeile
from erfassung.services import in_rechnung_uebernehmen, zeile_erfassen
from erfassung.services.abrechnen import ZielUngeeignet
from faktura import services
from faktura.models import (
    Abnahme,
    Abnahmeart,
    Beleg,
    BelegStatus,
    BelegTyp,
    Projekt,
    Rechnungsart,
)
from faktura.tests.test_teilschluss_zahlung import (  # noqa: F401
    TAG,
    _abschlag,
    _auftrag,
    _netto,
    _position,
    _schluss,
    _zahlen,
    projekt,
)

pytestmark = pytest.mark.django_db


@pytest.fixture
def dach(projekt):  # noqa: F811
    return _auftrag(projekt, 'Dach')[0]


def _entwurf(projekt, art, **felder):  # noqa: F811
    return services.beleg_anlegen(
        projekt=projekt, typ=BelegTyp.RECHNUNG, rechnungsart=art,
        leistungsdatum=TAG, leistungsdatum_bis=TAG, **felder)


def _mit_leistung(projekt, position):  # noqa: F811
    schluss = _entwurf(projekt, Rechnungsart.SCHLUSS)
    _position(schluss, position.bezeichnung, '10000', position)
    return schluss


def _summe_der_rechnungen(projekt):  # noqa: F811
    """Netto ohne Restzeilen: was insgesamt gefordert ist."""
    return sum((services.umsatzsummen(b).netto for b in Beleg.objects.filter(
        projekt=projekt, typ=BelegTyp.RECHNUNG,
        status=BelegStatus.FESTGESCHRIEBEN)), D('0'))


class TestEinEntwurfNachDemAnderen:

    @pytest.mark.parametrize('art', [
        Rechnungsart.ABSCHLAG, Rechnungsart.SCHLUSS])
    @pytest.mark.parametrize('vorhanden', [
        Rechnungsart.ABSCHLAG, Rechnungsart.SCHLUSS])
    def test_kein_zweiter_entwurf(self, projekt, vorhanden, art):  # noqa: F811
        erster = _entwurf(projekt, vorhanden)

        with pytest.raises(services.EntwurfVorhanden) as fehler:
            _entwurf(projekt, art)

        assert fehler.value.entwurf == erster
        assert fehler.value.http_status == 409
        erster.delete()
        assert _entwurf(projekt, art).ist_entwurf

    def test_gewoehnliche_rechnung_bleibt_moeglich(self, projekt):  # noqa: F811
        _entwurf(projekt, Rechnungsart.ABSCHLAG)
        _entwurf(projekt, Rechnungsart.NORMAL)
        _entwurf(projekt, Rechnungsart.NORMAL)

    def test_anderes_projekt_bleibt_moeglich(self, projekt):  # noqa: F811
        _entwurf(projekt, Rechnungsart.ABSCHLAG)
        zweites = Projekt.objects.create(
            nummer='2026-901', bezeichnung='Garage', kunde=projekt.kunde)
        _entwurf(zweites, Rechnungsart.ABSCHLAG)

    def test_teilabnahme(self, projekt, dach):  # noqa: F811
        _entwurf(projekt, Rechnungsart.ABSCHLAG)
        abnahme = Abnahme.objects.create(
            auftrag=dach.beleg, art=Abnahmeart.TEIL, abgenommen_am=TAG)
        abnahme.positionen.add(dach)

        with pytest.raises(services.EntwurfVorhanden):
            services.rechnung_aus_abnahme(abnahme_id=abnahme.pk)

    def test_duplikat(self, projekt, dach):  # noqa: F811
        abschlag = _abschlag(projekt, (dach, '3000'))
        services.beleg_duplizieren(beleg_id=abschlag.pk)

        with pytest.raises(services.EntwurfVorhanden):
            services.beleg_duplizieren(beleg_id=abschlag.pk)

    def test_neufassung_vor_dem_storno_abgelehnt(self, projekt, dach):  # noqa: F811
        abschlag = _abschlag(projekt, (dach, '3000'))
        _entwurf(projekt, Rechnungsart.ABSCHLAG)

        with pytest.raises(services.EntwurfVorhanden):
            services.rechnung_korrigieren(beleg_id=abschlag.pk)

        abschlag.refresh_from_db()
        assert abschlag.status == BelegStatus.FESTGESCHRIEBEN
        assert not Beleg.objects.filter(typ=BelegTyp.STORNO).exists()

    def test_uebernahme_erfasster_leistung(self, projekt):  # noqa: F811
        auftrag = services.beleg_anlegen(projekt=projekt, typ=BelegTyp.AUFTRAG)
        services.position_hinzufuegen(
            beleg=auftrag, bezeichnung='Montage', menge=D('10'),
            einheit='HUR', einzelpreis=D('100'), steuersatz='19.00')
        auftrag = services.beleg_festschreiben(beleg_id=auftrag.pk)
        zeile = zeile_erfassen(
            projekt=projekt, auftragsposition=auftrag.positionen.get(),
            benutzer=get_user_model().objects.create_user(username='monteur'),
            datum=TAG, von=time(8), bis=time(10), beschreibung='Montage')
        _entwurf(projekt, Rechnungsart.SCHLUSS)

        with pytest.raises(ZielUngeeignet):
            in_rechnung_uebernehmen(
                zeilen=Erfassungszeile.objects.filter(pk=zeile.pk),
                rechnungsart=Rechnungsart.ABSCHLAG)

    def test_nach_der_schlussrechnung_wieder_ein_abschlag(self, projekt, dach):  # noqa: F811
        """Etwa zu einem Folgeauftrag."""
        services.beleg_festschreiben(beleg_id=_mit_leistung(projekt, dach).pk)
        garage, = _auftrag(projekt, 'Garage')

        assert _abschlag(projekt, (garage, '2000')).nummer


class TestSperreBeimFestschreiben:

    def test_absetzen_vergessen(self, projekt, dach):  # noqa: F811
        """Schlussrechnung von Hand über 10.000 neben 3.000 Abschlag."""
        abschlag = _abschlag(projekt, (dach, '3000'))
        _zahlen(abschlag, '3000')
        schluss = _mit_leistung(projekt, dach)

        with pytest.raises(services.AbschlagNichtAbgesetzt) as fehler:
            services.beleg_festschreiben(beleg_id=schluss.pk)

        assert abschlag.nummer in str(fehler.value)
        schluss.refresh_from_db()
        assert schluss.ist_entwurf and not schluss.nummer

    def test_ausweg_absetzen(self, projekt, dach):  # noqa: F811
        """3.000 bezahlt, die Schlussrechnung fordert 7.000."""
        _zahlen(_abschlag(projekt, (dach, '3000')), '3000')
        schluss = _schluss(projekt)

        services.beleg_festschreiben(beleg_id=schluss.pk)

        assert _netto(schluss) == D('7000')
        assert _summe_der_rechnungen(projekt) == D('10000')

    @pytest.mark.usefixtures('entwuerfe_nebeneinander')
    def test_bestand_abschlag_nach_dem_entwurf(self, projekt, dach):  # noqa: F811
        """Der zweite Abschlag über 2.000 fehlt im älteren Entwurf der
        Schlussrechnung. Nach erneutem Absetzen 10.000 - 3.000 - 2.000."""
        _zahlen(_abschlag(projekt, (dach, '3000')), '3000')
        schluss = _schluss(projekt)
        _zahlen(_abschlag(projekt, (dach, '2000')), '2000')

        with pytest.raises(services.AbschlagNichtAbgesetzt):
            services.beleg_festschreiben(beleg_id=schluss.pk)

        services.abschlaege_absetzen(beleg_id=schluss.pk)
        services.beleg_festschreiben(beleg_id=schluss.pk)
        assert _netto(schluss) == D('5000')
        assert _summe_der_rechnungen(projekt) == D('10000')

    @pytest.mark.usefixtures('entwuerfe_nebeneinander')
    def test_bestand_abschlagsentwurf(self, projekt, dach):  # noqa: F811
        """Ein liegengebliebener Abschlagsentwurf hält die Schlussrechnung
        auf, bis er gelöscht oder festgeschrieben ist."""
        liegt = _entwurf(projekt, Rechnungsart.ABSCHLAG)
        schluss = _mit_leistung(projekt, dach)

        with pytest.raises(services.EntwurfVorhanden) as fehler:
            services.beleg_festschreiben(beleg_id=schluss.pk)

        assert fehler.value.entwurf == liegt
        liegt.delete()
        assert services.beleg_festschreiben(beleg_id=schluss.pk).nummer

    def test_teilschluss_nur_fuer_die_eigene_leistung(self, projekt):  # noqa: F811
        """Der Abschlag auf die Fassade hält die Teilschlussrechnung über
        das Dach nicht auf."""
        dach, fassade = _auftrag(projekt, 'Dach', 'Fassade')
        _abschlag(projekt, (fassade, '4000'))
        abnahme = Abnahme.objects.create(
            auftrag=dach.beleg, art=Abnahmeart.TEIL, abgenommen_am=TAG)
        abnahme.positionen.add(dach)
        teil = services.rechnung_aus_abnahme(abnahme_id=abnahme.pk)

        assert services.beleg_festschreiben(beleg_id=teil.pk).nummer


class TestRechnungAusDemAuftrag:

    @staticmethod
    def _erzeugen(dach):
        return services.beleg_umwandeln(beleg_id=dach.beleg_id,
                                        neuer_typ=BelegTyp.RECHNUNG)

    def test_ohne_abschlag(self, dach):
        assert not services.hat_abschlaege(dach.beleg)
        assert self._erzeugen(dach).positionen.count() == 1

    def test_mit_abschlag_gesperrt(self, buero, projekt, dach):  # noqa: F811
        """10.000 aus dem Auftrag neben 3.000 Abschlag."""
        seite = reverse('admin:faktura_auftrag_change', args=[dach.beleg_id])
        knopf = reverse('admin:faktura_auftrag_detail_in_rechnung',
                        args=[dach.beleg_id])
        assert knopf in buero.get(seite).content.decode()

        _abschlag(projekt, (dach, '3000'))

        assert knopf not in buero.get(seite).content.decode()
        with pytest.raises(services.FalscherStatus):
            self._erzeugen(dach)

    def test_abschlag_ohne_auftragsbezug(self, projekt, dach):  # noqa: F811
        """Zählt, bis eine Schlussrechnung ihn absetzt."""
        abschlag = _entwurf(projekt, Rechnungsart.ABSCHLAG)
        _position(abschlag, 'Anzahlung', '3000')
        services.beleg_festschreiben(beleg_id=abschlag.pk)
        assert services.hat_abschlaege(dach.beleg)

        schluss = _schluss(projekt)
        _position(schluss, 'Dach', '10000', dach)
        services.beleg_festschreiben(beleg_id=schluss.pk)

        assert not services.hat_abschlaege(dach.beleg)

    def test_abschlag_zu_einem_anderen_auftrag(self, projekt, dach):  # noqa: F811
        garage, = _auftrag(projekt, 'Garage')
        _abschlag(projekt, (garage, '2000'))

        assert self._erzeugen(dach).ist_entwurf


class TestMaske:

    def test_verweis_auf_den_entwurf(self, buero, projekt):  # noqa: F811
        entwurf = _entwurf(projekt, Rechnungsart.ABSCHLAG)

        antwort = buero.post(
            reverse('admin:faktura_schlussrechnung_add'),
            {'projekt': projekt.pk, 'positionen-TOTAL_FORMS': '0',
             'positionen-INITIAL_FORMS': '0'})

        ziel = reverse('admin:faktura_abschlagsrechnung_change',
                       args=[entwurf.pk])
        assert antwort.status_code == 200
        assert f'<a href="{ziel}"' in antwort.content.decode()
        assert Beleg.objects.filter(typ=BelegTyp.RECHNUNG).count() == 1

    @pytest.mark.usefixtures('entwuerfe_nebeneinander')
    def test_vorhandener_entwurf_bleibt_speicherbar(self, projekt):  # noqa: F811
        """Zwei Entwürfe im Bestand: Geprüft wird nur beim Anlegen und beim
        Wechsel des Projekts."""
        from faktura.forms import BelegForm

        _entwurf(projekt, Rechnungsart.ABSCHLAG)
        zweiter = _entwurf(projekt, Rechnungsart.SCHLUSS)

        class Form(BelegForm):
            rechnungsart = Rechnungsart.SCHLUSS

            class Meta(BelegForm.Meta):
                fields = ('projekt',)

        form = Form({'projekt': projekt.pk}, instance=zweiter)
        assert form.is_valid(), form.errors
