"""Einbehalt an der Schlussrechnung nach Nachlass, bei doppelt gesendetem
Formular, ohne Zahlung und bei neu gefassten Abschlägen (R-190, R-227)."""

from datetime import date, timedelta
from decimal import Decimal as D

import pytest
from django.apps import apps
from django.contrib import messages
from django.urls import reverse
from django.utils import timezone

from faktura import services
from faktura.models import (
    Abnahme,
    Abnahmeart,
    Beleg,
    BelegTyp,
    Kontakt,
    Projekt,
    Rechnungsart,
    Zahlung,
    Zahlungszuordnung,
)

pytestmark = pytest.mark.django_db

_AUSWERTUNG_NOETIG = pytest.mark.skipif(
    not apps.is_installed('auswertung'),
    reason='Die Übersicht der Einbehalte steht in auswertung; siehe '
           '"nur Kern" (paperwerk/settings/kern.py).')


@pytest.fixture
def kunde(db):
    return Kontakt.anlegen(nummer='K-5100', name='Gemeinde Tiefenbach',
                           strasse='Rathausplatz 1', plz='84184',
                           ort='Tiefenbach')


def _projekt(kunde, **felder):
    return Projekt.objects.create(
        nummer=f'2026-{Projekt.objects.count() + 500}', bezeichnung='Dach',
        kunde=kunde, **felder)


def _position(beleg, preis, auftragsposition=None):
    services.position_hinzufuegen(
        beleg=beleg, bezeichnung='Dachstuhl', menge=D('1'), einheit='LS',
        einzelpreis=D(preis), steuersatz='19.00',
        auftragsposition=auftragsposition)


def _auftrag(projekt, preis='10000.00'):
    auftrag = services.beleg_anlegen(projekt=projekt, typ=BelegTyp.AUFTRAG)
    _position(auftrag, preis)
    return services.beleg_festschreiben(beleg_id=auftrag.pk)


def _abschlag(auftrag, preis):
    abschlag = services.beleg_anlegen(
        projekt=auftrag.projekt, typ=BelegTyp.RECHNUNG,
        rechnungsart=Rechnungsart.ABSCHLAG,
        leistungsdatum=date(2026, 1, 1), leistungsdatum_bis=date(2026, 1, 31))
    _position(abschlag, preis, auftrag.positionen.get())
    services.zuschlaege_ergaenzen(abschlag)
    return services.beleg_festschreiben(beleg_id=abschlag.pk)


def _schluss(auftrag):
    abnahme = Abnahme.objects.create(
        auftrag=auftrag, art=Abnahmeart.GESAMT, abgenommen_am=date(2026, 3, 1))
    rechnung = services.rechnung_aus_abnahme(abnahme_id=abnahme.pk)
    if not rechnung.positionen.exists():
        position = auftrag.positionen.get()
        _position(rechnung, position.einzelpreis, position)
    return services.beleg_festschreiben(beleg_id=rechnung.pk)


def _zahlen(rechnung, betrag, **felder):
    return services.zahlung_verbuchen(
        beleg_id=rechnung.pk, datum=date(2026, 3, 20), betrag=D(betrag),
        **felder)


def _nachlass(rechnung, netto):
    korrektur = services.rechnungskorrektur_erstellen(
        beleg_id=rechnung.pk, betrag_netto=D(netto), grund='Mangel')
    services.beleg_festschreiben(beleg_id=korrektur.pk)


def _gestern():
    return timezone.localdate() - timedelta(days=1)


@pytest.fixture
def schluss(kunde):
    """11.900,00 brutto, 11.305,00 gezahlt, 595,00 einbehalten, frei."""
    rechnung = _schluss(_auftrag(_projekt(kunde)))
    _zahlen(rechnung, '11305.00', einbehalten=D('595.00'),
            einbehalten_bis=_gestern())
    return rechnung


@pytest.fixture
def zuordnung(schluss):
    return Zahlungszuordnung.objects.get(beleg=schluss)


def _auszahlen_url(zuordnung):
    return reverse('admin:faktura_zahlungszuordnung_auszahlen',
                   args=[zuordnung.pk])


class TestNachlass:
    """Nachlass 100,00 netto, 119,00 brutto: 595 - 119 = 476,00 gefordert."""

    @_AUSWERTUNG_NOETIG
    def test_uebersicht_und_akte(self, buero, schluss):
        _nachlass(schluss, '100.00')

        assert buero.get(reverse('einbehalte')).context['summe_frei'] == D('476.00')
        stand = services.einbehalten(Beleg.objects.filter(pk=schluss.pk))
        assert (stand.gesamt, stand.frei) == (D('476.00'), D('476.00'))

    @_AUSWERTUNG_NOETIG
    def test_anschreiben_und_vorbelegung(self, buero, schluss, zuordnung):
        _nachlass(schluss, '100.00')

        zeile, = buero.get(reverse('einbehalte')).context['zeilen']
        brief = buero.get(zeile['anforderung_url']).context['form']
        assert '476,00' in brief.initial['nachricht']
        maske = buero.get(_auszahlen_url(zuordnung)).context['form']
        assert maske.initial['betrag'] == D('476.00')

    def test_ganz_erlassen(self, buero, schluss, zuordnung):
        """500,00 netto sind 595,00 brutto: nichts mehr gefordert."""
        _nachlass(schluss, '500.00')

        assert services.einbehalte() == []
        assert buero.get(_auszahlen_url(zuordnung)).status_code == 302

    def test_zwei_einbehalte(self, kunde):
        """200 und 300 einbehalten, 119 Nachlass: 81 und 300, zusammen 381.
        Der spätere ist zuerst ganz auszahlbar."""
        rechnung = _schluss(_auftrag(_projekt(kunde)))
        _zahlen(rechnung, '6000.00', einbehalten=D('200.00'),
                einbehalten_bis=_gestern())
        _zahlen(rechnung, '5400.00', einbehalten=D('300.00'),
                einbehalten_bis=date(2099, 1, 1))
        _nachlass(rechnung, '100.00')

        frueh, spaet = services.einbehalte()
        assert (frueh.betrag, spaet.betrag) == (D('81.00'), D('300.00'))

        services.einbehalt_auszahlen(
            zuordnung_id=spaet.zuordnung.pk, datum=timezone.localdate(),
            betrag=D('300.00'))
        rest, = services.einbehalte()
        assert rest.betrag == D('81.00')
        assert services.offener_betrag(rechnung) == 0


def test_nachlass_auf_den_einbehalt_ist_kein_guthaben(buero, schluss):
    """595,00 einbehalten, 119,00 Nachlass: nichts zu erstatten. 714,00
    Nachlass: 119,00 zu viel bezahlt."""
    url = reverse('admin:faktura_schlussrechnung_detail_nachlass',
                  args=[schluss.pk])

    def warnungen(netto):
        antwort = buero.post(url, {
            'betrag_netto': netto, 'grund': 'Mangel', 'steuersatz': '19.00',
            'anwenden': '1'}, follow=True)
        # Je Rechnung nur ein Nachlass im Entwurf.
        schluss.nachfolger.filter(typ=BelegTyp.GUTSCHRIFT).get().delete()
        return [m for m in antwort.context['messages']
                if m.level == messages.WARNING]

    assert warnungen('100,00') == []
    assert '119,00' in str(warnungen('600,00')[0])


def test_mahnung_nennt_nur_gezahltes_bezahlt(kunde):
    """11.900,00: 11.000,00 gezahlt, 100,00 Skonto, 595,00 einbehalten,
    205,00 offen."""
    rechnung = _schluss(_auftrag(_projekt(kunde)))
    _zahlen(rechnung, '11000.00', skonto=D('100.00'),
            einbehalten=D('595.00'), einbehalten_bis=date(2099, 1, 1))
    Beleg.objects.filter(pk=rechnung.pk).update(faellig_am=date(2026, 4, 1))

    mahnung = services.mahnung_erstellen(beleg_id=rechnung.pk, stufe=1)

    zeile = mahnung.positionen.get(bezeichnung__startswith='Rechnung')
    assert zeile.einzelpreis == D('205.00')
    for teil in ('Skonto 100,00', 'einbehalten 595,00',
                 'bezahlt 11.000,00'):
        assert teil in zeile.bezeichnung


@_AUSWERTUNG_NOETIG
def test_anschreiben_fordert_nur_das_freie(buero, kunde):
    rechnung = _schluss(_auftrag(_projekt(kunde)))
    _zahlen(rechnung, '6000.00', einbehalten=D('200.00'),
            einbehalten_bis=_gestern())
    _zahlen(rechnung, '5400.00', einbehalten=D('300.00'),
            einbehalten_bis=date(2099, 1, 1))

    url = buero.get(reverse('einbehalte')).context['zeilen'][0]['anforderung_url']
    brief = buero.get(url).context['form'].initial['nachricht']

    assert '200,00' in brief
    assert '500,00' not in brief


class TestDoppeltGesendet:

    def _daten(self, betrag, stand):
        return {'datum': f'{timezone.localdate():%d.%m.%Y}', 'betrag': betrag,
                'stand': stand, 'zahlungsart': 'ueberweisung',
                'verwendungszweck': '', 'zurueck': reverse('admin:faktura_zahlung_changelist')}

    def test_teilauszahlung(self, buero, zuordnung):
        for _ in range(2):
            buero.post(_auszahlen_url(zuordnung),
                       self._daten('200,00', '595.00'))

        zuordnung.refresh_from_db()
        assert zuordnung.einbehalten == D('395.00')
        assert Zahlung.objects.filter(betrag=D('200.00')).count() == 1

    def test_teilzahlung(self, buero, kunde):
        rechnung = _schluss(_auftrag(_projekt(kunde)))
        url = reverse('admin:faktura_schlussrechnung_detail_zahlung',
                      args=[rechnung.pk])
        stand = buero.get(url).context['form'].initial['stand']
        daten = {**self._daten('1000,00', str(stand)), 'anwenden': '1'}

        for _ in range(2):
            buero.post(url, daten)

        assert services.offener_betrag(rechnung) == D('10900.00')


def test_alles_einbehalten_ohne_zahlung(kunde):
    """Abschlag über die volle Leistung, 5 % von 11.900,00 = 595,00
    einbehalten. Die Schlussrechnung fordert nur diese 595,00."""
    projekt = _projekt(kunde, einbehalt_prozent=D('5'),
                       einbehalt_grundlage='brutto')
    auftrag = _auftrag(projekt)
    _zahlen(_abschlag(auftrag, '10000.00'), '11305.00')
    schluss = _schluss(auftrag)
    assert services.offener_betrag(schluss) == D('595.00')

    _zahlen(schluss, '0.00', einbehalten=D('595.00'),
            einbehalten_bis=_gestern())

    assert services.offener_betrag(schluss) == 0
    einbehalt, = services.einbehalte()
    services.einbehalt_auszahlen(
        zuordnung_id=einbehalt.zuordnung.pk, datum=timezone.localdate(),
        betrag=D('595.00'))
    assert services.einbehalte() == []
    assert services.offener_betrag(schluss) == 0
    assert not Zahlung.objects.filter(betrag=0).exists()


def test_ohne_jeden_betrag_wird_abgelehnt(kunde):
    with pytest.raises(services.UngueltigerBetrag):
        _zahlen(_schluss(_auftrag(_projekt(kunde))), '0.00')


class TestGrenzeBeiNeufassung:
    """10 % bis 5 % von 10.000,00 Auftragssumme, zusammen höchstens 500,00."""

    @pytest.mark.parametrize('erster, zweiter, neu, erwartet', [
        # 200 + 300 = 500 erreicht; neu bleibt neben 300 noch 200.
        ('2000.00', '3000.00', '4000.00', '200.00'),
        # 300 + 200; neu 10 % von 5.000 = 500, abzüglich 200.
        ('3000.00', '3000.00', '2000.00', '300.00'),
        # Ohne Grenze: 100 und 100; neu 10 % von 3.000 = 300, abzüglich 100.
        ('1000.00', '1000.00', '2000.00', '200.00'),
    ])
    def test_erster_abschlag_neu(self, kunde, erster, zweiter, neu, erwartet):
        auftrag = _auftrag(_projekt(
            kunde, einbehalt_prozent=D('10'), einbehalt_grenze=D('5')))
        alt = _abschlag(auftrag, erster)
        _abschlag(auftrag, zweiter)

        _, neufassung = services.rechnung_korrigieren(beleg_id=alt.pk)
        neufassung.positionen.update(einzelpreis=D(neu))
        neufassung = services.beleg_festschreiben(beleg_id=neufassung.pk)

        assert neufassung.einbehalt == D(erwartet)
