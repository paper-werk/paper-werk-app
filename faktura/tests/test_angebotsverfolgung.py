"""Offene Angebote (R-219) und Trefferquote (R-220).

Der Stand folgt dem Folgebeleg, sonst dem Eintrag, sonst dem Alter. Beträge
sind so gewählt, dass Quote nach Anzahl und nach Betrag auseinanderliegen.
"""

from datetime import date, timedelta
from decimal import Decimal

import pytest
from django.db import IntegrityError, transaction
from django.utils import timezone

from faktura import services
from faktura.models import (
    Angebotsergebnis,
    Angebotsverfolgung,
    Beleg,
    BelegStatus,
    BelegTyp,
    Kontakt,
    Projekt,
)

pytestmark = pytest.mark.django_db

STICHTAG = date(2026, 6, 30)
Stand = services.Angebotsstand


@pytest.fixture
def projekt(db):
    kunde = Kontakt.anlegen(nummer='K-5400', name='Bauherr Huber',
                            strasse='Am Hang 3', plz='84028', ort='Landshut')
    return Projekt.objects.create(nummer='2026-540', bezeichnung='Carport',
                                  kunde=kunde)


@pytest.fixture
def anlegen(projekt):
    """Ausgegebenes Angebot über ``netto``, ``tage`` vor dem Stichtag."""
    def _anlegen(netto='1000.00', tage=20, *, stichtag=STICHTAG,
                 projekt=projekt):
        beleg = services.beleg_anlegen(projekt=projekt, typ=BelegTyp.ANGEBOT,
                                       betreff='Carport')
        services.position_hinzufuegen(
            beleg=beleg, bezeichnung='Carport', menge=Decimal('1'),
            einheit='LS', einzelpreis=Decimal(netto), steuersatz='19.00')
        services.position_hinzufuegen(
            beleg=beleg, bezeichnung='Rinne', menge=Decimal('1'),
            einheit='LS', einzelpreis=Decimal('99.00'), steuersatz='19.00',
            optional=True)
        beleg = services.beleg_festschreiben(beleg_id=beleg.pk)
        Beleg.objects.filter(pk=beleg.pk).update(
            belegdatum=stichtag - timedelta(days=tage))
        return Beleg.objects.get(pk=beleg.pk)
    return _anlegen


def stand(beleg, stichtag=STICHTAG):
    return services.mit_angebotsstand(
        Beleg.objects.filter(pk=beleg.pk), stichtag).get().stand


class TestStand:
    def test_offen_ohne_eintrag(self, anlegen):
        assert stand(anlegen()) == Stand.OFFEN

    def test_entwurf_hat_keinen_stand(self, projekt):
        entwurf = services.beleg_anlegen(projekt=projekt,
                                         typ=BelegTyp.ANGEBOT, betreff='x')
        assert stand(entwurf) == ''

    @pytest.mark.parametrize('typ', [BelegTyp.AUFTRAG, BelegTyp.RECHNUNG])
    def test_folgebeleg_nimmt_an(self, anlegen, typ):
        angebot = anlegen()
        services.beleg_umwandeln(beleg_id=angebot.pk, neuer_typ=typ)
        assert stand(angebot) == Stand.ANGENOMMEN

    def test_geloeschter_auftragsentwurf_oeffnet_wieder(self, anlegen):
        angebot = anlegen()
        auftrag = services.beleg_umwandeln(beleg_id=angebot.pk,
                                           neuer_typ=BelegTyp.AUFTRAG)
        auftrag.delete()
        assert stand(angebot) == Stand.OFFEN

    def test_stornierte_rechnung_zaehlt_nicht(self, anlegen):
        angebot = anlegen()
        rechnung = services.beleg_umwandeln(beleg_id=angebot.pk,
                                            neuer_typ=BelegTyp.RECHNUNG)
        Beleg.objects.filter(pk=rechnung.pk).update(
            status=BelegStatus.STORNIERT, nummer='RE-X')
        assert stand(angebot) == Stand.OFFEN

    @pytest.mark.parametrize(('ergebnis', 'erwartet'), [
        (Angebotsergebnis.ANGENOMMEN, Stand.ANGENOMMEN),
        (Angebotsergebnis.PREIS, Stand.VERLOREN),
        (Angebotsergebnis.ENTFALLEN, Stand.VERLOREN),
        (Angebotsergebnis.KEINE_ANTWORT, Stand.VERLOREN),
        (Angebotsergebnis.ERSETZT, Stand.ERSETZT),
    ])
    def test_eingetragenes_ergebnis(self, anlegen, ergebnis, erwartet):
        angebot = anlegen()
        services.angebotsstand_eintragen(angebot_ids=[angebot.pk],
                                         ergebnis=ergebnis)
        assert stand(angebot) == erwartet

    def test_folgebeleg_geht_dem_ergebnis_vor(self, anlegen):
        angebot = anlegen()
        services.angebotsstand_eintragen(angebot_ids=[angebot.pk],
                                         ergebnis=Angebotsergebnis.PREIS)
        services.beleg_umwandeln(beleg_id=angebot.pk,
                                 neuer_typ=BelegTyp.AUFTRAG)
        assert stand(angebot) == Stand.ANGENOMMEN

    def test_ablauf_nach_180_tagen(self, anlegen):
        assert stand(anlegen(tage=180)) == Stand.OFFEN
        assert stand(anlegen(tage=181)) == Stand.VERLOREN

    def test_wiedervorlage_haelt_offen(self, anlegen):
        angebot = anlegen(tage=300)
        services.angebotsstand_eintragen(
            angebot_ids=[angebot.pk],
            wiedervorlage_am=STICHTAG - timedelta(days=180))
        assert stand(angebot) == Stand.OFFEN
        assert stand(angebot, STICHTAG + timedelta(days=1)) == Stand.VERLOREN

    def test_abgeschlossenes_projekt(self, anlegen, projekt):
        angebot = anlegen()
        projekt.abgeschlossen = True
        projekt.save()
        assert stand(angebot) == Stand.VERLOREN


class TestOffeneAngebote:
    def test_nachfassen_ab_dem_14_tag(self, anlegen):
        anlegen(tage=13)
        anlegen(tage=14)
        juenger, aelter = sorted(services.offene_angebote(STICHTAG),
                                 key=lambda a: a.tage)
        assert (juenger.tage, juenger.ist_faellig) == (13, False)
        assert (aelter.tage, aelter.ist_faellig) == (14, True)

    def test_wiedervorlage_verschiebt(self, anlegen):
        angebot = anlegen(tage=40)
        services.angebotsstand_eintragen(
            angebot_ids=[angebot.pk],
            wiedervorlage_am=STICHTAG + timedelta(days=1))
        (offen,) = services.offene_angebote(STICHTAG)
        assert not offen.ist_faellig
        (offen,) = services.offene_angebote(STICHTAG + timedelta(days=1))
        assert offen.ist_faellig

    def test_frueheste_zuerst_mit_netto_ohne_optionale(self, anlegen):
        spaet, frueh = anlegen('500.00', 10), anlegen('700.00', 50)
        offene = services.offene_angebote(STICHTAG)
        assert [(a.beleg.pk, a.netto) for a in offene] == [
            (frueh.pk, Decimal('700.00')), (spaet.pk, Decimal('500.00'))]

    def test_abfragen_unabhaengig_von_der_anzahl(
            self, anlegen, django_assert_max_num_queries):
        for tage in range(1, 6):
            anlegen(tage=tage)
        with django_assert_max_num_queries(8):
            for a in services.offene_angebote(STICHTAG):
                kunde = a.beleg.projekt.kunde
                assert kunde.telefon == ''
                assert a.wiedervorlage_am is None


class TestErfolg:
    def test_quote_nach_anzahl_und_betrag(self, anlegen):
        """Ein Auftrag über 3.000, zwei Absagen über zusammen 1.000, ein
        offenes und ein ersetztes Angebot: 1 von 3 und 3.000 von 4.000."""
        gewonnen = anlegen('3000.00', 100)
        services.beleg_umwandeln(beleg_id=gewonnen.pk,
                                 neuer_typ=BelegTyp.AUFTRAG)
        services.angebotsstand_eintragen(
            angebot_ids=[anlegen('400.00', 90).pk],
            ergebnis=Angebotsergebnis.TERMIN)
        services.angebotsstand_eintragen(
            angebot_ids=[anlegen('600.00', 80).pk],
            ergebnis=Angebotsergebnis.PREIS)
        services.angebotsstand_eintragen(
            angebot_ids=[anlegen('9000.00', 70).pk],
            ergebnis=Angebotsergebnis.ERSETZT)
        anlegen('5000.00', 10)

        erfolg = services.angebotserfolg(
            seit=date(2026, 1, 1), stichtag=STICHTAG)
        assert (erfolg.angenommen.anzahl, erfolg.angenommen.netto) == (
            1, Decimal('3000.00'))
        assert (erfolg.verloren.anzahl, erfolg.verloren.netto) == (
            2, Decimal('1000.00'))
        assert erfolg.offen.netto == Decimal('5000.00')
        assert erfolg.quote == 33
        assert erfolg.quote_netto == 75
        assert [(g.anzahl, g.netto) for g in erfolg.gruende] == [
            (1, Decimal('600.00')), (1, Decimal('400.00'))]

    def test_ohne_entschiedenes_angebot_keine_quote(self, anlegen):
        anlegen()
        erfolg = services.angebotserfolg(seit=date(2026, 1, 1),
                                         stichtag=STICHTAG)
        assert erfolg.quote is None
        assert erfolg.quote_netto is None

    def test_abgelaufene_zaehlen_als_eigener_grund(self, anlegen):
        heute = timezone.localdate()
        anlegen('800.00', 200, stichtag=heute)
        erfolg = services.angebotserfolg()
        assert erfolg.verloren.anzahl == 1
        assert erfolg.quote == 0
        (grund,) = erfolg.gruende
        assert grund.netto == Decimal('800.00')

    def test_zeitraum_nach_belegdatum(self, anlegen):
        anlegen(tage=30)
        assert services.angebotserfolg(
            seit=STICHTAG - timedelta(days=29),
            stichtag=STICHTAG).offen.anzahl == 0


class TestEintragen:
    def test_ergebnis_loescht_wiedervorlage(self, anlegen):
        angebot = anlegen()
        services.angebotsstand_eintragen(
            angebot_ids=[angebot.pk], wiedervorlage_am=STICHTAG, notiz='ruft an')
        services.angebotsstand_eintragen(
            angebot_ids=[angebot.pk], ergebnis=Angebotsergebnis.PREIS)
        eintrag = Angebotsverfolgung.objects.get(angebot=angebot)
        assert eintrag.wiedervorlage_am is None
        assert eintrag.ergebnis_am == timezone.localdate()
        assert eintrag.notiz == 'ruft an'

    def test_ergebnis_zuruecknehmen(self, anlegen):
        angebot = anlegen()
        for ergebnis in (Angebotsergebnis.PREIS, ''):
            services.angebotsstand_eintragen(angebot_ids=[angebot.pk],
                                             ergebnis=ergebnis)
        assert Angebotsverfolgung.objects.get(
            angebot=angebot).ergebnis_am is None
        assert stand(angebot) == Stand.OFFEN

    def test_mehrere_oder_keines(self, anlegen, projekt):
        angebote = [anlegen(), anlegen()]
        entwurf = services.beleg_anlegen(projekt=projekt,
                                         typ=BelegTyp.ANGEBOT, betreff='x')
        with pytest.raises(services.FalscherStatus):
            services.angebotsstand_eintragen(
                angebot_ids=[angebote[0].pk, entwurf.pk],
                ergebnis=Angebotsergebnis.PREIS)
        assert not Angebotsverfolgung.objects.exists()
        assert services.angebotsstand_eintragen(
            angebot_ids=[a.pk for a in angebote],
            ergebnis=Angebotsergebnis.PREIS) == 2

    def test_datenbank_lehnt_wiedervorlage_mit_ergebnis_ab(self, anlegen):
        with pytest.raises(IntegrityError), transaction.atomic():
            Angebotsverfolgung.objects.create(
                angebot=anlegen(), ergebnis=Angebotsergebnis.PREIS,
                wiedervorlage_am=STICHTAG)
