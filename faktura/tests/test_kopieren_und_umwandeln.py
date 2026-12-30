"""Duplizieren, Umwandeln, Projektwechsel und Zusammenfügen dürfen nichts
doppelt berechnen. Sollwerte von Hand gerechnet, netto."""

from datetime import date, time
from decimal import Decimal as D
from types import SimpleNamespace

import pytest
from django.contrib import admin
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.forms import modelform_factory
from django.urls import reverse
from django.utils import timezone

from erfassung.models import Erfassungszeile
from erfassung.services import in_rechnung_uebernehmen, zeile_erfassen
from faktura import services
from faktura.forms import BelegForm
from faktura.models import (
    Abnahme,
    Abnahmeart,
    Abzugsgrundlage,
    Beleg,
    Belegposition,
    BelegStatus,
    BelegTyp,
    Firma,
    Kontakt,
    Projekt,
    Rechnung,
    Rechnungsart,
)

pytestmark = pytest.mark.django_db

TAG = date(2026, 11, 2)


@pytest.fixture
def kunde(db):
    Firma.objects.create(
        name='Zimmerei Beispiel GmbH', strasse='Weg 1', plz='84028',
        ort='Landshut', steuernummer='132/218/40391')
    return Kontakt.anlegen(nummer='K-9300', name='Bauherr GmbH',
                           strasse='Am Platz 1', plz='84028', ort='Landshut')


@pytest.fixture
def projekt(kunde):
    return Projekt.objects.create(nummer='2026-930', bezeichnung='Halle',
                                  kunde=kunde)


@pytest.fixture
def anderes(kunde):
    return Projekt.objects.create(nummer='2026-931', bezeichnung='Carport',
                                  kunde=kunde)


def _beleg(projekt, typ, *positionen, art='', fest=True):
    """``positionen``: (Menge, Einheit, Preis, Auftragsposition)."""
    felder = {'rechnungsart': art, 'leistungsdatum': TAG,
              'leistungsdatum_bis': TAG} if typ == BelegTyp.RECHNUNG else {}
    beleg = services.beleg_anlegen(projekt=projekt, typ=typ, **felder)
    for menge, einheit, preis, bezug in positionen:
        services.position_hinzufuegen(
            beleg=beleg, bezeichnung='Montage', menge=D(menge),
            einheit=einheit, einzelpreis=D(preis), steuersatz='19.00',
            auftragsposition=bezug)
    return services.beleg_festschreiben(beleg_id=beleg.pk) if fest else beleg


def _abschlag(projekt, betrag, bezug=None, fest=True):
    return _beleg(projekt, BelegTyp.RECHNUNG, ('1', 'LS', betrag, bezug),
                  art=Rechnungsart.ABSCHLAG, fest=fest)


def _wechsel(beleg, projekt):
    """Fehler des Belegformulars am Feld Projekt beim Wechsel."""
    formular = modelform_factory(Beleg, form=BelegForm,
                                 fields=['projekt'])(
        {'projekt': projekt.pk}, instance=Beleg.objects.get(pk=beleg.pk))
    return formular.errors.get('projekt')


class TestAusDemAngebot:

    @pytest.mark.parametrize('erst, dann', [
        (BelegTyp.RECHNUNG, BelegTyp.AUFTRAG),
        (BelegTyp.AUFTRAG, BelegTyp.RECHNUNG),
        (BelegTyp.RECHNUNG, BelegTyp.RECHNUNG),
    ])
    def test_nur_ein_folgebeleg(self, projekt, erst, dann):
        """Regression: Ein Angebot über 10.000 ließ sich dreimal berechnen."""
        angebot = _beleg(projekt, BelegTyp.ANGEBOT,
                         ('100', 'HUR', '100', None))
        services.beleg_umwandeln(beleg_id=angebot.pk, neuer_typ=erst)

        with pytest.raises(services.FalscherStatus):
            services.beleg_umwandeln(beleg_id=angebot.pk, neuer_typ=dann)

    def test_nach_geloeschtem_entwurf_wieder(self, projekt):
        angebot = _beleg(projekt, BelegTyp.ANGEBOT,
                         ('100', 'HUR', '100', None))
        services.beleg_umwandeln(
            beleg_id=angebot.pk, neuer_typ=BelegTyp.RECHNUNG).delete()

        assert services.beleg_umwandeln(
            beleg_id=angebot.pk, neuer_typ=BelegTyp.AUFTRAG).ist_entwurf

    @pytest.mark.parametrize('neufassung_bleibt', [True, False])
    def test_nach_storno(self, projekt, neufassung_bleibt):
        """Die Neufassung zählt als Folgebeleg, die stornierte nicht."""
        angebot = _beleg(projekt, BelegTyp.ANGEBOT,
                         ('100', 'HUR', '100', None))
        rechnung = services.beleg_umwandeln(
            beleg_id=angebot.pk, neuer_typ=BelegTyp.RECHNUNG)
        rechnung.leistungsdatum = TAG
        rechnung.save()
        services.beleg_festschreiben(beleg_id=rechnung.pk)
        _, neu = services.rechnung_korrigieren(beleg_id=rechnung.pk)
        if not neufassung_bleibt:
            neu.delete()

        assert services.folgebeleg(angebot) == (
            neu if neufassung_bleibt else None)


class TestAusDemAuftrag:

    @pytest.fixture
    def auftrag(self, projekt):
        return _beleg(projekt, BelegTyp.AUFTRAG, ('1', 'LS', '10000', None))

    def _schluss(self, projekt):
        """Schlussrechnung ohne Abnahme, Leistung von Hand ohne Bezug."""
        entwurf = _beleg(projekt, BelegTyp.RECHNUNG,
                         ('1', 'LS', '10000', None),
                         art=Rechnungsart.SCHLUSS, fest=False)
        Beleg.objects.filter(pk=entwurf.pk).update(
            status=BelegStatus.FESTGESCHRIEBEN, nummer='RE-2026-9001',
            festgeschrieben_am=timezone.now())
        return entwurf

    def test_nach_der_schlussrechnung_gesperrt(self, projekt, auftrag):
        """Regression: 10.000 ein zweites Mal, ohne Warnung."""
        self._schluss(projekt)

        with pytest.raises(services.FalscherStatus):
            services.beleg_umwandeln(beleg_id=auftrag.pk,
                                     neuer_typ=BelegTyp.RECHNUNG)

    def test_auch_nach_wieder_geoeffnetem_auftrag(self, projekt, auftrag):
        self._schluss(projekt)
        services.beleg_wiedereroeffnen(beleg_id=auftrag.pk)
        auftrag = services.beleg_festschreiben(beleg_id=auftrag.pk)

        assert services.ueber_schlussrechnung(auftrag)

    def test_folgeauftrag_bleibt_frei(self, projekt, auftrag):
        self._schluss(projekt)
        folge = _beleg(projekt, BelegTyp.AUFTRAG,
                       ('1', 'LS', '2000', None))

        assert services.beleg_umwandeln(
            beleg_id=folge.pk, neuer_typ=BelegTyp.RECHNUNG).ist_entwurf

    def test_nach_storno_der_schlussrechnung_wieder_frei(self, projekt,
                                                         auftrag):
        schluss = self._schluss(projekt)
        Beleg.objects.filter(pk=schluss.pk).update(
            status=BelegStatus.STORNIERT)

        assert not services.ueber_schlussrechnung(auftrag)


class TestDuplizieren:

    @pytest.fixture
    def rechnung(self, projekt):
        person = get_user_model().objects.create_user(username='monteur')
        auftrag = _beleg(projekt, BelegTyp.AUFTRAG,
                         ('100', 'HUR', '100', None))
        zeile_erfassen(
            projekt=projekt, benutzer=person, datum=TAG,
            auftragsposition=auftrag.positionen.get(), von=time(8),
            bis=time(18), beschreibung='Montage')
        return in_rechnung_uebernehmen(zeilen=Erfassungszeile.objects.all())[0]

    def test_entwurf_ohne_erfasste_leistung(self, rechnung):
        """Regression: Duplikat und die nach dem Löschen wieder offenen
        Stunden wurden beide berechnet, 2.000 statt 1.000."""
        duplikat = services.beleg_duplizieren(beleg_id=rechnung.pk)

        assert duplikat.ausgelassen == 1
        assert not duplikat.beleg.positionen.exists()

    def test_festgeschrieben_mit_erfasster_leistung(self, rechnung, buero):
        rechnung.leistungsdatum = TAG
        rechnung.save()
        services.beleg_festschreiben(beleg_id=rechnung.pk)

        duplikat = services.beleg_duplizieren(beleg_id=rechnung.pk)

        assert duplikat.ausgelassen == 0
        assert duplikat.erfasst == (duplikat.beleg.positionen.get().position,)
        antwort = buero.post(
            reverse('admin:faktura_rechnung_detail_duplizieren',
                    args=[rechnung.pk]), {'_form_submitted': 'on'},
            follow=True)
        assert any('erfasst und mit' in str(m)
                   for m in antwort.context['messages'])


class TestProjektwechsel:

    def test_auftrag_mit_abschlag_ohne_bezug(self, projekt, anderes):
        """Regression: Der Abschlag blieb im alten Projekt und wurde neben
        der Rechnung im neuen gefordert, 13.000 statt 10.000."""
        auftrag = _beleg(projekt, BelegTyp.AUFTRAG,
                         ('1', 'LS', '10000', None))
        _abschlag(projekt, '3000')
        services.beleg_wiedereroeffnen(beleg_id=auftrag.pk)

        assert _wechsel(auftrag, anderes)

    def test_auftrag_mit_abnahme(self, projekt, anderes):
        auftrag = _beleg(projekt, BelegTyp.AUFTRAG,
                         ('1', 'LS', '10000', None))
        Abnahme.objects.create(auftrag=auftrag, art=Abnahmeart.GESAMT,
                               abgenommen_am=TAG)
        services.beleg_wiedereroeffnen(beleg_id=auftrag.pk)

        assert _wechsel(auftrag, anderes)

    def test_rechnung_mit_auftragsbezug(self, projekt, anderes):
        auftrag = _beleg(projekt, BelegTyp.AUFTRAG,
                         ('1', 'LS', '10000', None))
        entwurf = _abschlag(projekt, '3000', auftrag.positionen.get(),
                            fest=False)

        assert _wechsel(entwurf, anderes)

    @pytest.mark.parametrize('typ', [BelegTyp.AUFTRAG, BelegTyp.RECHNUNG])
    def test_ohne_bezuege_frei(self, projekt, anderes, typ):
        beleg = _beleg(projekt, typ, ('1', 'LS', '100', None), fest=False)

        assert not _wechsel(beleg, anderes)


class TestEinheit:

    @pytest.mark.parametrize('storniert', [True, False])
    def test_fest_sobald_berechnet(self, projekt, storniert):
        """Regression: Nach dem Wechsel der Einheit galt der Auftrag als
        nicht abgerechnet, 10.000 statt 5.000."""
        auftrag = _beleg(projekt, BelegTyp.AUFTRAG,
                         ('100', 'C62', '50', None))
        rechnung = _beleg(projekt, BelegTyp.RECHNUNG,
                          ('100', 'C62', '50', auftrag.positionen.get()),
                          art=Rechnungsart.NORMAL)
        if storniert:
            services.rechnung_korrigieren(beleg_id=rechnung.pk)[1].delete()
        services.beleg_wiedereroeffnen(beleg_id=auftrag.pk)
        position = Belegposition.objects.get(beleg=auftrag)
        position.einheit = 'MTK'

        if storniert:
            position.full_clean()
        else:
            with pytest.raises(ValidationError):
                position.full_clean()


class TestZusammenfuegen:

    def test_verschiedene_umlagen(self, projekt, anderes):
        """1.190 und 5.831 ergaben 6.997,20 oder 7.140 statt 7.021."""
        anderes.umlage_prozent = D('2')
        anderes.umlage_grundlage = Abzugsgrundlage.BRUTTO
        anderes.save()
        a = _beleg(projekt, BelegTyp.RECHNUNG, ('1', 'LS', '1000', None),
                   art=Rechnungsart.NORMAL, fest=False)
        b = _beleg(anderes, BelegTyp.RECHNUNG, ('1', 'LS', '5000', None),
                   art=Rechnungsart.NORMAL, fest=False)

        with pytest.raises(services.NichtZusammenfuegbar):
            services.zusammenfuegen_pruefen(a, b)


def test_neufassung_rechnet_den_einbehalt_ohne_das_original(projekt):
    """Auftrag 10.000, Einbehalt 10 % bis 5 %, Abschlag 8.000: 500."""
    projekt.einbehalt_prozent = D('10')
    projekt.einbehalt_grenze = D('5')
    projekt.save()
    _beleg(projekt, BelegTyp.AUFTRAG, ('1', 'LS', '10000', None))
    abschlag = _abschlag(projekt, '8000')

    _, neu = services.rechnung_korrigieren(beleg_id=abschlag.pk)

    assert Beleg.objects.get(pk=neu.pk).einbehalt == D('500.00')


class TestRechnungshinweise:

    def test_offener_abschlag(self, projekt):
        """Abschlag 3.000 pauschal, dann eine gewöhnliche Rechnung gegen den
        Auftrag."""
        auftrag = _beleg(projekt, BelegTyp.AUFTRAG,
                         ('1', 'LS', '10000', None))
        abschlag = _abschlag(projekt, '3000')
        rechnung = _beleg(projekt, BelegTyp.RECHNUNG,
                          ('1', 'LS', '10000', auftrag.positionen.get()),
                          art=Rechnungsart.NORMAL, fest=False)

        hinweise = services.rechnungshinweise(rechnung)

        assert len(hinweise) == 1
        assert abschlag.nummer in hinweise[0]

    def test_ohne_abschlag_still(self, projekt):
        auftrag = _beleg(projekt, BelegTyp.AUFTRAG,
                         ('1', 'LS', '10000', None))
        rechnung = _beleg(projekt, BelegTyp.RECHNUNG,
                          ('1', 'LS', '10000', auftrag.positionen.get()),
                          art=Rechnungsart.NORMAL, fest=False)

        assert services.rechnungshinweise(rechnung) == []

    @pytest.mark.parametrize('menge, anzahl', [('8', 0), ('10', 1)])
    def test_geaenderter_regiebericht(self, projekt, menge, anzahl):
        """8 Std berechnet, der Bericht danach auf 10 berichtigt."""
        rechnung = _beleg(projekt, BelegTyp.RECHNUNG,
                          ('8', 'HUR', '100', None),
                          art=Rechnungsart.NORMAL, fest=False)
        bericht = services.beleg_anlegen(projekt=projekt,
                                         typ=BelegTyp.REGIEBERICHT)
        position = services.position_hinzufuegen(
            beleg=bericht, bezeichnung='Montage', menge=D(menge),
            einheit='HUR')
        Belegposition.objects.filter(pk=position.pk).update(
            regie_berechnet_in=rechnung.positionen.get())

        assert len(services.rechnungshinweise(rechnung)) == anzahl
        assert Beleg.objects.get(pk=rechnung.pk).status == BelegStatus.ENTWURF


@pytest.mark.parametrize('vorher, nachher, satz, anzahl', [
    ('inland_13b', '', '0.00', 1),
    ('inland_13b', '', '19.00', 0),
    ('', '', '0.00', 0),
])
def test_hinweis_nach_entfallenem_steuerfall(projekt, monkeypatch, vorher,
                                             nachher, satz, anzahl):
    """Regression: Ein dupliziertes Angebot nach § 13b ging an einen Kunden
    mit Regelbesteuerung ohne Umsatzsteuer und ohne Hinweis hinaus."""
    beleg = _beleg(projekt, BelegTyp.RECHNUNG, ('1', 'LS', '1000', None),
                   art=Rechnungsart.NORMAL, fest=False)
    beleg.positionen.update(steuersatz=satz)
    beleg.steuerfall = nachher
    verwalter = admin.site._registry[Rechnung]
    meldungen = []
    monkeypatch.setattr(verwalter, 'message_user',
                        lambda request, text, stufe: meldungen.append(text))

    verwalter._auf_entfallenen_steuerfall_hinweisen(
        None, SimpleNamespace(instance=beleg, initial={'steuerfall': vorher}),
        True)

    assert len(meldungen) == anzahl
