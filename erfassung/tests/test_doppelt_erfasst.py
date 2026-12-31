"""Dieselbe Leistung auf zwei Wegen, erneuter Import, geänderte Einheit,
Rückgaben. Jeder Fall ergab vorher einen falschen Betrag ohne Hinweis."""

from datetime import time
from decimal import Decimal as D

import pytest
import tablib
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError

from erfassung.models import Erfassungszeile, Fremdleistung
from erfassung.ressourcen import ErfassungszeileResource
from erfassung.services import (
    eingangsrechnung_aus_archiv,
    in_rechnung_uebernehmen,
    offene_leistungen,
    zeile_aendern,
    zeile_erfassen,
)
from faktura import services
from faktura.models import (
    Beleg,
    BelegTyp,
    Katalogposition,
    Rechnungsart,
)

from .test_import import SPALTEN
from .test_uebernahme_betraege import (  # noqa: F401
    TAG,
    _fremdleistung,
    _position,
    projekt,
)

pytestmark = pytest.mark.django_db


@pytest.fixture
def person():
    return get_user_model().objects.create_user(username='monteur')


@pytest.fixture
def montage():
    return Katalogposition.objects.create(
        bezeichnung='Montage', einheit='HUR', fester_preis=D('60'),
        kontierbar=True)


def netto(beleg):
    return services.belegsummen(Beleg.objects.get(pk=beleg.pk)).netto


@pytest.mark.parametrize('art', [Rechnungsart.NORMAL, Rechnungsart.ABSCHLAG])
class TestVonHandUndAusDerErfassung:

    @pytest.fixture
    def stunden(self, projekt, person, montage):  # noqa: F811
        def erfassen(tag, bis):
            return zeile_erfassen(
                projekt=projekt, benutzer=person, leistung=montage,
                beschreibung='Dach', datum=TAG.replace(day=tag), von=time(8),
                bis=time(bis))
        return erfassen

    def test_menge_von_hand_erhoeht(self, stunden, art):
        """10 übernommen, 5 kommen dazu, Menge von Hand auf 15: Die 5 kämen
        noch einmal."""
        stunden(2, 18)
        r, _ = in_rechnung_uebernehmen(zeilen=Erfassungszeile.objects.all(),
                                       rechnungsart=art)
        stunden(3, 13)
        assert not any('Erfasste' in h for h in
                       services.rechnungshinweise(r))

        r.positionen.update(menge=15)
        assert any('Erfasste' in h for h in services.rechnungshinweise(r))

    def test_zeile_von_hand(self, projekt, stunden, art):  # noqa: F811
        stunden(2, 18)
        r = services.beleg_anlegen(
            projekt=projekt, typ=BelegTyp.RECHNUNG, rechnungsart=art,
            leistungsdatum=TAG, leistungsdatum_bis=TAG)
        services.position_hinzufuegen(
            beleg=r, bezeichnung='Montage', menge=D('10'), einheit='HUR',
            einzelpreis=D('60'), steuersatz='19.00')
        assert any('Erfasste' in h for h in services.rechnungshinweise(r))


def test_fremdleistung_menge_erhoeht(projekt):  # noqa: F811
    bezug = _position(projekt, '40', 'H87', '65')
    _fremdleistung(projekt, '2', 'H87', '50', bezug)
    r, _ = in_rechnung_uebernehmen(
        zeilen=[], fremdleistungen=Fremdleistung.objects.all())
    erste = Fremdleistung.objects.get()
    Fremdleistung.objects.create(
        rechnung=erste.rechnung, projekt=projekt, bezeichnung='Probe',
        menge=D('1'), einheit='H87', einkaufspreis=D('50'),
        auftragsposition=bezug)
    assert not any('Fremdleistungen ohne' in h
                   for h in services.rechnungshinweise(r))
    r.positionen.update(menge=3)
    assert any('Fremdleistungen ohne' in h
               for h in services.rechnungshinweise(r))


def test_import_nach_dem_umkontieren(projekt, person, montage,  # noqa: F811
                                     admin_user):
    """Regression: Die umkontierte Zeile entstand beim nächsten Import noch
    einmal."""
    def importieren(*tage):
        daten = tablib.Dataset(headers=SPALTEN)
        for tag in tage:
            daten.append([f'{tag:02d}.11.2026', 'monteur', projekt.nummer, '',
                          '', 'Montage', '08:00', '16:00', '', 'Dach', ''])
        ergebnis = ErfassungszeileResource().import_data(
            daten, dry_run=False, user=admin_user)
        assert not ergebnis.has_errors() and not ergebnis.invalid_rows

    importieren(2)
    zeile_aendern(zeile_id=Erfassungszeile.objects.get().pk, leistung=None,
                  auftragsposition=_position(projekt, '40', 'HUR', '60'))
    importieren(2, 3)
    assert Erfassungszeile.objects.count() == 2


class TestEingangsrechnungZweimal:

    @pytest.mark.parametrize('nummer, betrag, genannt', [
        ('L 1', '500', True), ('L-1', '700', False), ('L-2', '500', False)])
    def test_andere_schreibweise(self, projekt, nummer, betrag,  # noqa: F811
                                 genannt):
        _fremdleistung(projekt, '1', 'LS', '500', None)
        eingangsrechnung_aus_archiv(
            paperless_id=17, lieferant='Labor GmbH', nummer=nummer, datum=TAG,
            betrag_netto=D(betrag), projekt=projekt.nummer)
        r, _ = in_rechnung_uebernehmen(
            zeilen=[], fremdleistungen=Fremdleistung.objects.all())
        assert any('zweimal' in h
                   for h in services.rechnungshinweise(r)) is genannt


class TestEinheit:

    def test_auftragsposition(self, projekt, person):  # noqa: F811
        """Regression: Die erfassten 30 Stück verschwanden."""
        bezug = _position(projekt, '40', 'H87', '10')
        zeile_erfassen(projekt=projekt, benutzer=person, datum=TAG,
                       auftragsposition=bezug, menge=D('30'), beschreibung='')
        services.beleg_wiedereroeffnen(beleg_id=bezug.beleg_id)
        bezug = type(bezug).objects.get(pk=bezug.pk)
        bezug.einheit = 'HUR'
        with pytest.raises(ValidationError) as fehler:
            bezug.full_clean()
        assert 'einheit' in fehler.value.message_dict

    def test_katalog(self, projekt, person, montage):  # noqa: F811
        zeile_erfassen(projekt=projekt, benutzer=person, leistung=montage,
                       datum=TAG, von=time(8), bis=time(16), beschreibung='')
        montage = Katalogposition.objects.get(pk=montage.pk)
        montage.full_clean()
        montage.einheit = 'LS'
        with pytest.raises(ValidationError) as fehler:
            montage.full_clean()
        assert 'einheit' in fehler.value.message_dict


class TestRueckgabe:
    """Regression: Die negative Menge wurde ausgelassen, 300 statt 200."""

    @pytest.fixture
    def duebel(self, projekt, person):  # noqa: F811
        leistung = Katalogposition.objects.create(
            bezeichnung='Dübel', einheit='H87', fester_preis=D('10'),
            kontierbar=True)
        return lambda menge: zeile_erfassen(
            projekt=projekt, benutzer=person, leistung=leistung, datum=TAG,
            menge=D(menge), beschreibung=menge)

    def test_verrechnet(self, projekt, duebel):  # noqa: F811
        duebel('30')
        duebel('-10')
        gruppe, = offene_leistungen(projekt)[0].gruppen
        assert gruppe.menge == D('20')
        r, _ = in_rechnung_uebernehmen(zeilen=Erfassungszeile.objects.all())
        assert netto(r) == D('200')
        assert not Erfassungszeile.objects.filter(
            abgerechnet_in=None).exists()

    def test_allein_bleibt_offen_mit_grund(self, projekt, duebel):  # noqa: F811
        duebel('30')
        r, _ = in_rechnung_uebernehmen(zeilen=Erfassungszeile.objects.all())
        rueckgabe = duebel('-10')
        from erfassung.services import NichtsAbzurechnen
        with pytest.raises(NichtsAbzurechnen):
            in_rechnung_uebernehmen(
                zeilen=Erfassungszeile.objects.filter(pk=rueckgabe.pk))
        assert netto(r) == D('300')


class TestAusDemAuftragUndDerErfassung:
    """30 m² erfasst, Auftrag über 100. Regression: über „Rechnung erzeugen“
    und noch einmal aus der Erfassung berechnet, ohne Hinweis."""

    @pytest.fixture
    def schalung(self, projekt, person):  # noqa: F811
        bezug = _position(projekt, '100', 'MTK', '45')

        def erfassen(menge):
            zeile_erfassen(projekt=projekt, benutzer=person, datum=TAG,
                           auftragsposition=bezug, menge=D(menge),
                           beschreibung=menge)
        erfassen('30')
        return bezug, erfassen

    @staticmethod
    def aus_auftrag(bezug, menge):
        r = services.beleg_umwandeln(beleg_id=bezug.beleg_id,
                                     neuer_typ=BelegTyp.RECHNUNG)
        r.positionen.update(menge=menge)
        r.leistungsdatum = TAG
        r.save()
        return services.beleg_festschreiben(beleg_id=r.pk)

    def test_genannt(self, schalung):
        bezug, _ = schalung
        erste = self.aus_auftrag(bezug, 30)
        zweite, _ = in_rechnung_uebernehmen(
            zeilen=Erfassungszeile.objects.all())
        assert any(erste.nummer in h and 'Erfassung' in h
                   for h in services.rechnungshinweise(zweite))

    def test_zwei_uebernahmen_ohne_hinweis(self, schalung):
        _, erfassen = schalung
        erste, _ = in_rechnung_uebernehmen(
            zeilen=Erfassungszeile.objects.all())
        erste.leistungsdatum = TAG
        erste.save()
        services.beleg_festschreiben(beleg_id=erste.pk)
        erfassen('20')
        zweite, _ = in_rechnung_uebernehmen(
            zeilen=Erfassungszeile.objects.filter(abgerechnet_in=None))
        assert services.rechnungshinweise(zweite) == []


class TestSchlussrechnungGegenErfasstes:
    """40 Stunden beauftragt, 10 erfasst."""

    @pytest.fixture
    def schluss(self, projekt, person):  # noqa: F811
        bezug = _position(projekt, '40', 'HUR', '60')
        zeile_erfassen(projekt=projekt, benutzer=person, datum=TAG,
                       auftragsposition=bezug, von=time(8), bis=time(18),
                       beschreibung='')
        s = services.beleg_anlegen(
            projekt=projekt, typ=BelegTyp.RECHNUNG,
            rechnungsart=Rechnungsart.SCHLUSS, leistungsdatum=TAG)

        def mit(menge):
            services.position_hinzufuegen(
                beleg=s, bezeichnung='Materialprobe', menge=D(menge),
                einheit='HUR', einzelpreis=D('60'), steuersatz='19.00',
                auftragsposition=bezug)
            return services.schluss_pruefen(s).hinweise
        return mit

    def test_mehr_als_erfasst(self, schluss):
        """Regression: 30 nicht erfasste Stunden ohne Hinweis. Die erfassten
        gelten als berechnet und nicht als vergessen."""
        hinweise = schluss('40')
        assert sum('erfasst 10' in h for h in hinweise) == 1
        assert not any('ohne Rechnung' in h for h in hinweise)

    def test_genau_das_erfasste(self, schluss):
        hinweise = schluss('10')
        assert not any('rfasst' in h for h in hinweise)

    def test_weniger_als_erfasst(self, schluss):
        assert any('ohne Rechnung' in h for h in schluss('4'))
