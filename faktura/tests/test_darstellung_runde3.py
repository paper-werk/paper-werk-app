"""Betrag in Mail, XML und Listen gegen den festgeschriebenen Beleg."""

import re
from decimal import Decimal as D

import pytest
from django.urls import reverse

from faktura import facturx, services
from faktura.models import (
    Abnahme,
    Abnahmeart,
    Beleg,
    BelegTyp,
    Firma,
    Kontakt,
    Projekt,
)

from .test_doppelte_abrechnung import von_hand
from .test_vollstaendigkeit import (
    TAG,
    abschlagsentwurf,
    auftrag,
    fest,
    leistung,
    pos,
    zuschlag,
)

pytestmark = pytest.mark.django_db


@pytest.fixture
def projekt(db):
    kunde = Kontakt.anlegen(nummer='K-9100', name='Bauherr GmbH',
                            strasse='Am Platz 1', plz='84028', ort='Landshut')
    return Projekt.objects.create(nummer='2026-900', bezeichnung='Haus',
                                  kunde=kunde)


class TestVersandNachAenderungAmProjekt:
    """Regression: Mail über 11.900, Rechnung über 11.400."""

    @pytest.fixture
    def abschlag(self, projekt):
        ab = abschlagsentwurf(projekt, leistung('10', 'Abschlag', '1',
                                                '10000'))
        services.zuschlaege_nachrechnen(ab)
        return ab

    @staticmethod
    def url(beleg):
        return reverse('admin:faktura_abschlagsrechnung_detail_versenden',
                       args=[beleg.pk])

    @staticmethod
    def einbehalt(projekt):
        projekt.einbehalt_prozent = D('5')
        projekt.save()

    def test_vor_dem_oeffnen(self, admin_client, projekt, abschlag):
        self.einbehalt(projekt)
        seite = admin_client.get(self.url(abschlag))
        assert seite.context['summe'] == D('11400')
        assert '11.900' not in seite.context['form'].initial['nachricht']

    def test_waehrend_die_seite_offen_ist(self, admin_client, projekt,
                                          abschlag):
        angezeigt = admin_client.get(self.url(abschlag)).context['summe']
        self.einbehalt(projekt)
        antwort = admin_client.post(self.url(abschlag), {
            'zahlbetrag': str(angezeigt), 'festschreiben': '1'})
        abschlag.refresh_from_db()
        assert abschlag.ist_entwurf
        assert antwort.context['summe'] == D('11400')

        admin_client.post(self.url(abschlag), {
            'zahlbetrag': '11400.00', 'festschreiben': '1'})
        abschlag.refresh_from_db()
        assert not abschlag.ist_entwurf


def test_kleinunternehmer_erst_nach_der_rechnung(projekt):
    """Regression: Das XML nannte 0 % und 190,00 Steuer; das Storno ließ sich
    nicht festschreiben."""
    firma = Firma.objects.create(
        name='Zimmerei Beispiel GmbH', strasse='Weg 1', plz='84028',
        ort='Landshut', steuernummer='132/218/40391')
    r = fest(von_hand(projekt, leistung('10', 'Dach', '1', '1000')))
    firma.kleinunternehmer = True
    firma.save()

    xml = facturx.xml_erzeugen(Beleg.objects.get(pk=r.pk))
    text = xml.decode() if isinstance(xml, bytes) else str(xml)
    assert set(re.findall(r'<ram:CategoryCode>(\w+)', text)) == {'S'}

    storno, _ = services.rechnung_korrigieren(beleg_id=r.pk)
    assert services.belegsummen(storno).brutto == D('-1190')


@pytest.mark.parametrize('auf, genannt', [('', True), ('10', False)])
def test_zuschlag_ueber_zwei_steuersaetze(projekt, auf, genannt):
    """Regression: 120 € Steuer zu wenig, ohne Hinweis."""
    r = von_hand(projekt, leistung('10', 'Dach', '1', '10000'),
                 leistung('20', 'Pflanzen', '1', '10000', satz='7.00'),
                 zuschlag('90', 'Nachlass', '-10', auf))
    assert any('Steuersatz' in h
               for h in services.rechnungshinweise(r)) is genannt


def test_offener_posten_nach_teilschluss_ueber_eine_minderung(projekt):
    """Regression: Der Abschlag fehlte in den offenen Posten."""
    a = auftrag(projekt, leistung('10', 'Dach', '1', '10000'),
                leistung('20', 'Minderung', '1', '-2000'))
    ab = fest(abschlagsentwurf(
        projekt, leistung('10', 'Dach', '1', '10000', pos(a, '10')),
        leistung('20', 'Minderung', '1', '-2000', pos(a, '20'))))
    abnahme = Abnahme.objects.create(auftrag=a, art=Abnahmeart.TEIL,
                                     abgenommen_am=TAG)
    abnahme.positionen.add(pos(a, '20'))
    fest(services.rechnung_aus_abnahme(abnahme_id=abnahme.pk))
    services.zahlung_verbuchen(beleg_id=ab.pk, datum=TAG, betrag=D('10000'))

    offen = {p.beleg.pk: p.offen for p in services.offene_posten().posten}
    assert offen[ab.pk] == services.offener_betrag(
        Beleg.objects.get(pk=ab.pk)) == D('1900')
    assert Beleg.objects.filter(typ=BelegTyp.RECHNUNG).count() == 2


class TestErneutVersenden:
    """Regression: Die Nachricht forderte immer den vollen Betrag."""

    @pytest.mark.parametrize('gezahlt, genannt', [
        ('9900', '2.000,00'), ('11900', None)])
    def test_nur_der_offene_betrag(self, admin_client, projekt, gezahlt,
                                   genannt):
        r = fest(von_hand(projekt))
        services.zahlung_verbuchen(beleg_id=r.pk, datum=TAG,
                                   betrag=D(gezahlt))
        text = admin_client.get(reverse(
            'admin:faktura_rechnung_detail_versenden',
            args=[r.pk])).context['form'].initial['nachricht']
        if genannt:
            assert genannt in text
        assert ('überweisen' in text) is bool(genannt)


def test_naechste_mahnung_erst_nach_der_vorigen(projekt):
    """Regression: Stufe 2 mit Gebühr, während Stufe 1 noch Entwurf war."""
    r = fest(von_hand(projekt))
    Beleg.objects.filter(pk=r.pk).update(faellig_am=TAG)
    erste = services.mahnung_erstellen(beleg_id=r.pk, stufe=1)
    with pytest.raises(services.FalscherStatus):
        services.mahnung_erstellen(beleg_id=r.pk, stufe=2)
    services.beleg_festschreiben(beleg_id=erste.pk)
    assert services.mahnung_erstellen(beleg_id=r.pk, stufe=2).mahnstufe == 2

