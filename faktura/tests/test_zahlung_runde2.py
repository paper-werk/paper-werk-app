"""Mahnung, Sicherheitseinbehalt, Kürzung und Nachlass neben Zahlungen.
Sollwerte von Hand gerechnet."""

import threading
from datetime import timedelta
from decimal import Decimal as D

import pytest
from django.db import connection
from django.urls import reverse
from django.utils import timezone

from faktura import services
from faktura.models import (
    Abnahme,
    Abnahmeart,
    Beleg,
    BelegStatus,
    BelegTyp,
    Firma,
    Kontakt,
    Projekt,
    Rechnungsart,
    Zahlung,
    Zahlungszuordnung,
)
from faktura.services import festschreiben


def _projekt(**felder):
    Firma.objects.create(
        name='Zimmerei Beispiel GmbH', strasse='Weg 1', plz='84028',
        ort='Landshut', steuernummer='132/218/40391')
    kunde = Kontakt.anlegen(nummer='K-9600', name='Bauherr GmbH',
                            strasse='Am Platz 1', plz='84028', ort='Landshut')
    return Projekt.objects.create(nummer='2026-960', bezeichnung='Halle',
                                  kunde=kunde, **felder)


def _rechnung(projekt, preis='1000', art=Rechnungsart.NORMAL):
    tag = timezone.localdate() - timedelta(days=60)
    beleg = services.beleg_anlegen(
        projekt=projekt, typ=BelegTyp.RECHNUNG, rechnungsart=art,
        leistungsdatum=tag, leistungsdatum_bis=tag)
    services.position_hinzufuegen(
        beleg=beleg, bezeichnung='Dach', menge=D('1'), einheit='LS',
        einzelpreis=D(preis), steuersatz='19.00')
    beleg = services.beleg_festschreiben(beleg_id=beleg.pk, belegdatum=tag)
    Beleg.objects.filter(pk=beleg.pk).update(
        faellig_am=tag + timedelta(days=14))
    return Beleg.objects.get(pk=beleg.pk)


def _zahlen(beleg, betrag, **felder):
    return services.zahlung_verbuchen(
        beleg_id=beleg.pk, betrag=D(betrag), datum=timezone.localdate(),
        **felder)


@pytest.mark.django_db
class TestMahnung:

    def test_nach_zahlung_nicht_herunterladbar(self, admin_client):
        rechnung = _rechnung(_projekt())
        mahnung = services.mahnung_erstellen(beleg_id=rechnung.pk, stufe=1)
        services.beleg_festschreiben(beleg_id=mahnung.pk)
        _zahlen(rechnung, '1000')

        antwort = admin_client.post(
            reverse('admin:faktura_mahnung_detail_versenden',
                    args=[mahnung.pk]), {'herunterladen': '1'})

        assert 'speichern=1' not in antwort.url

    def test_hinweis_auf_nicht_zugeordnete_zahlung(self):
        projekt = _projekt()
        rechnung = _rechnung(projekt)
        mahnung = services.mahnung_erstellen(beleg_id=rechnung.pk, stufe=1)
        assert services.mahnungshinweise(mahnung) == []

        Zahlung.objects.create(datum=timezone.localdate(), betrag=D('1190'),
                               kunde=projekt.kunde)

        assert len(services.mahnungshinweise(mahnung)) == 1


@pytest.mark.django_db
class TestSicherheitseinbehaltAusgezahlt:
    """Abschlag 10.000 netto, Einbehalt 1.000: Zahlbetrag 10.900."""

    @pytest.fixture
    def abschlag(self):
        return _rechnung(_projekt(einbehalt_prozent=D('10')), '10000',
                         art=Rechnungsart.ABSCHLAG)

    def test_nach_der_zahlung(self, abschlag):
        _zahlen(abschlag, '10900')
        assert services.einbehalten_am_abschlag(abschlag) == D('1000')

        _zahlen(abschlag, '1000')

        assert services.offener_betrag(abschlag) == 0
        assert services.einbehalten_am_abschlag(abschlag) == 0
        assert services.sicherheitseinbehalte() == []

    def test_teilweise(self, abschlag):
        _zahlen(abschlag, '10900')
        _zahlen(abschlag, '400')

        (stand,) = services.sicherheitseinbehalte()
        assert stand.betrag == D('600')

    def test_schlussrechnung_setzt_alles_ab(self, abschlag):
        """Leistung 10.000, bezahlt 11.900 brutto: Rest 0."""
        _zahlen(abschlag, '11900')
        schluss = services.beleg_anlegen(
            projekt=abschlag.projekt, typ=BelegTyp.RECHNUNG,
            rechnungsart=Rechnungsart.SCHLUSS,
            leistungsdatum=timezone.localdate())
        services.position_hinzufuegen(
            beleg=schluss, bezeichnung='Dach', menge=D('1'), einheit='LS',
            einzelpreis=D('10000'), steuersatz='19.00')

        services.abschlaege_absetzen(beleg_id=schluss.pk)

        assert services.belegsummen(
            Beleg.objects.get(pk=schluss.pk)).netto == 0

    def test_nicht_ueber_brutto(self, abschlag):
        with pytest.raises(services.UngueltigerBetrag):
            _zahlen(abschlag, '11900.01')


@pytest.mark.django_db
def test_einbehalt_nach_der_teilschlussrechnung():
    """Abschlag 5.000 + 4.000, Einbehalt 10 %: 900. Die Teilschlussrechnung
    fordert den Anteil der ersten Leistung, 400 bleiben am Abschlag."""
    projekt = _projekt(einbehalt_prozent=D('10'))
    auftrag = services.beleg_anlegen(projekt=projekt, typ=BelegTyp.AUFTRAG)
    for nummer in ('10', '20'):
        services.position_hinzufuegen(
            beleg=auftrag, position=nummer, bezeichnung=f'Leistung {nummer}',
            menge=D('1'), einheit='LS', einzelpreis=D('10000'),
            steuersatz='19.00')
    auftrag = services.beleg_festschreiben(beleg_id=auftrag.pk)
    dach, fassade = auftrag.positionen.order_by('sortierung')
    tag = timezone.localdate()
    abschlag = services.beleg_anlegen(
        projekt=projekt, typ=BelegTyp.RECHNUNG,
        rechnungsart=Rechnungsart.ABSCHLAG, leistungsdatum=tag,
        leistungsdatum_bis=tag)
    for bezug, preis in ((dach, '5000'), (fassade, '4000')):
        services.position_hinzufuegen(
            beleg=abschlag, bezeichnung=bezug.bezeichnung, menge=D('1'),
            einheit='LS', einzelpreis=D(preis), steuersatz='19.00',
            auftragsposition=bezug)
    abschlag = services.beleg_festschreiben(beleg_id=abschlag.pk)
    assert services.einbehalten_am_abschlag(abschlag) == D('900.00')

    abnahme = Abnahme.objects.create(auftrag=auftrag, art=Abnahmeart.TEIL,
                                     abgenommen_am=tag)
    abnahme.positionen.add(dach)
    services.beleg_festschreiben(
        beleg_id=services.rechnung_aus_abnahme(abnahme_id=abnahme.pk).pk)

    assert services.einbehalten_am_abschlag(abschlag) == D('400.00')


@pytest.mark.django_db
def test_ganz_gekuerzter_abschlag():
    abschlag = _rechnung(_projekt(), art=Rechnungsart.ABSCHLAG)

    _zahlen(abschlag, '0', kuerzung=D('1190'))

    assert services.offener_betrag(abschlag) == 0


@pytest.mark.django_db
def test_zahlung_ueber_null_loesen(admin_client):
    """Vor einem Storno muss sich auch die Zuordnung einer Zahlung über 0
    lösen lassen."""
    projekt = _projekt()
    abschlag = _rechnung(projekt, art=Rechnungsart.ABSCHLAG)
    zahlung = _zahlen(abschlag, '0', kuerzung=D('1190'))
    zeile = zahlung.zuordnungen.get()

    admin_client.post(
        reverse('admin:faktura_zahlung_change', args=[zahlung.pk]), {
            'version_beim_laden': str(Zahlung.objects.get(
                pk=zahlung.pk).version),
            'datum': zahlung.datum.strftime('%d.%m.%Y'), 'betrag': '0.00',
            'erstattet': '0.00', 'zahlungsart': zahlung.zahlungsart,
            'kunde': str(projekt.kunde_id), 'zahlername': 'Bauherr GmbH',
            'verwendungszweck': '', 'referenz': '', 'notiz': '',
            'zuordnungen-TOTAL_FORMS': '1', 'zuordnungen-INITIAL_FORMS': '1',
            'zuordnungen-MIN_NUM_FORMS': '0',
            'zuordnungen-MAX_NUM_FORMS': '1000',
            'zuordnungen-0-id': str(zeile.pk),
            'zuordnungen-0-zahlung': str(zahlung.pk),
            'zuordnungen-0-beleg': str(abschlag.pk),
            'zuordnungen-0-betrag': '0.00', 'zuordnungen-0-skonto': '0.00',
            'zuordnungen-0-kuerzung': '1190.00',
            'zuordnungen-0-einbehalten': '0.00',
            'zuordnungen-0-einbehalten_bis': '', 'zuordnungen-0-notiz': '',
            'zuordnungen-0-DELETE': 'on'})

    assert not Zahlungszuordnung.objects.exists()


@pytest.mark.django_db(transaction=True)
def test_zwei_nachlaesse_gleichzeitig(monkeypatch):
    """Zweimal 714 brutto auf 1.190: nur einer geht durch."""
    rechnung = _rechnung(_projekt())
    entwuerfe = []
    for _ in range(2):
        entwuerfe.append(services.rechnungskorrektur_erstellen(
            beleg_id=rechnung.pk, betrag_netto=D('600'), grund='Mangel').pk)
        # Bestand: Zwei Entwürfe ließen sich nebeneinander anlegen.
        Beleg.objects.filter(pk__in=entwuerfe).update(vorgaenger=None)
    Beleg.objects.filter(pk__in=entwuerfe).update(vorgaenger=rechnung)
    drin, weiter = threading.Event(), threading.Event()
    echt = festschreiben.pruefe_rechnungskorrektur

    def langsam(korrektur):
        echt(korrektur)
        if not drin.is_set():
            drin.set()
            weiter.wait(3)

    monkeypatch.setattr(festschreiben, 'pruefe_rechnungskorrektur', langsam)
    fehler = []

    def lauf(pk):
        try:
            services.beleg_festschreiben(beleg_id=pk)
        except services.FakturaError as f:
            fehler.append(f)
        finally:
            connection.close()

    erster = threading.Thread(target=lauf, args=[entwuerfe[0]])
    zweiter = threading.Thread(target=lauf, args=[entwuerfe[1]])
    erster.start()
    drin.wait(10)
    zweiter.start()
    weiter.set()
    erster.join(30)
    zweiter.join(30)

    assert len(fehler) == 1
    assert Beleg.objects.filter(
        typ=BelegTyp.GUTSCHRIFT,
        status=BelegStatus.FESTGESCHRIEBEN).count() == 1
