"""Hinweise der Versandseite zu einzelnen Positionen, Rechnung mit Guthaben,
Abschlag mit Umsatzsteuer vor einer Schlussrechnung nach § 13b."""

from decimal import Decimal as D

import pytest
from django.urls import reverse

from faktura import pdf, services
from faktura.models import (
    Beleg,
    BelegTyp,
    Kontakt,
    Projekt,
    Rechnungsart,
    Steuerfall,
)

from .test_vollstaendigkeit import (
    TAG,
    abnahme,
    abschlag,
    abschlagsentwurf,
    auftrag,
    eintragen,
    fest,
    leistung,
    pos,
    rechnung,
    sperre,
    zahlen,
)

pytestmark = pytest.mark.django_db


@pytest.fixture
def projekt(db):
    kunde = Kontakt.anlegen(nummer='K-9100', name='Bauherr GmbH',
                            strasse='Am Platz 1', plz='84028', ort='Landshut')
    return Projekt.objects.create(nummer='2026-900', bezeichnung='Haus',
                                  kunde=kunde)


@pytest.mark.parametrize('einheit, preis, anzahl', [
    ('MTK', '100', 0), ('MTK', '120', 1), ('MTK', '80', 1),
    # Pauschale: Teilbetrag
    ('LS', '80', 0)])
def test_abschlag_mit_anderem_preis(projekt, einheit, preis, anzahl):
    a = auftrag(projekt, leistung('10', 'Putz', '1' if einheit == 'LS' else
                                  '200', '100', einheit=einheit))
    entwurf = abschlagsentwurf(projekt, leistung(
        '10', 'Putz', '1', preis, pos(a, '10'), einheit))

    assert len(services.rechnungshinweise(entwurf)) == anzahl


@pytest.mark.parametrize('art', [Rechnungsart.NORMAL, Rechnungsart.SCHLUSS])
def test_position_ohne_preis(projekt, art):
    beleg = services.beleg_anlegen(projekt=projekt, typ=BelegTyp.RECHNUNG,
                                   rechnungsart=art, leistungsdatum=TAG)
    eintragen(beleg, leistung('10', 'Dach', '1', '5000'),
              leistung('20', 'Rinne', '1', '0'))

    hinweise = (services.schluss_pruefen(beleg).hinweise
                if art == Rechnungsart.SCHLUSS
                else services.rechnungshinweise(beleg))

    assert [h for h in hinweise if 'Position 20' in h]


class TestGuthaben:
    """80 m² bezahlt, Aufmaß 70: 1.190 brutto zurück."""

    @pytest.fixture
    def schluss(self, projekt):
        a = auftrag(projekt, leistung('10', 'Putz', '100', '100',
                                      einheit='MTK'))
        abschlag(projekt, leistung('10', 'Putz', '80', '100', pos(a, '10'),
                                   'MTK'))
        beleg = rechnung(abnahme(a))
        beleg.positionen.filter(ist_abzug=False).update(menge=D('70'))
        return Beleg.objects.get(pk=beleg.pk)

    def test_pdf(self, schluss):
        html = pdf.beleg_als_html(schluss)

        assert 'Guthaben' in html
        assert 'Zahlbar' not in html and 'IBAN' not in html.split(
            'class="zahlung"')[1].split('</table>')[0]

    def test_mail(self, schluss, buero):
        text = buero.get(reverse(
            'admin:faktura_schlussrechnung_detail_versenden',
            args=[schluss.pk])).context['form']['nachricht'].value()

        assert '1.190,00' in text and '-1.190,00' not in text
        assert 'überweisen' not in text


def test_abschlag_mit_steuer_vor_schlussrechnung_13b(projekt):
    """Der genannte Weg: Abschlag mit § 13b neu schreiben. 10.000 - 3.000."""
    a = auftrag(projekt, leistung('10', 'Dach', '1', '10000'))
    alt = abschlag(projekt, leistung('1', 'Abschlag', '1', '3000'))
    gesamt = abnahme(a)

    def schluss_13b():
        beleg = rechnung(gesamt)
        eintragen(beleg, leistung('10', 'Dach', '1', '10000', satz='0.00'))
        beleg.steuerfall = Steuerfall.INLAND_13B
        beleg.empfaenger_ust_id = 'DE123456789'
        beleg.save()
        return beleg
    entwurf = schluss_13b()
    assert alt.nummer in sperre(entwurf)

    entwurf.delete()
    alt.zahlungszuordnungen.get().zahlung.delete()
    _, neu = services.rechnung_korrigieren(beleg_id=alt.pk)
    neu.positionen.update(steuersatz='0.00')
    neu.steuerfall = Steuerfall.INLAND_13B
    neu.empfaenger_ust_id = 'DE123456789'
    neu.save()
    zahlen(fest(neu))

    assert services.belegsummen(fest(schluss_13b())).brutto == D('7000')
