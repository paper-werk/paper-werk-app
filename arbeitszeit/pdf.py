"""Monatsliste einer Person als PDF.

Django-Template, HTML, WeasyPrint, PDF wie beim Leistungsnachweis
(``erfassung/nachweis.py``); WeasyPrint und ``BelegUrlFetcher`` kommen aus
``faktura/pdf.py``. Eigenes Seitenlayout ohne Briefkopf und Anschriftfeld,
weil die Liste nicht versandt, sondern aufbewahrt und dem Lohnbüro
vorgelegt wird.

PDF/A-3b wie bei den Belegen, weil die Fassung beim Monatsabschluss ins
Archiv geht und dort mindestens zwei Jahre aufzubewahren ist (§ 17 MiLoG).
"""

from django.template.loader import render_to_string
from django.utils import timezone

from erfassung.formate import dauer_zeigen, personenname

from .lodas import stunden_text
from .monat import Monatsliste

VORLAGE = 'arbeitszeit/pdf/monatsliste.html'

#: Version des Templates, klein in der Fußzeile, damit sich ältere
#: Fassungen zuordnen lassen. Bei jeder sichtbaren Änderung inkrementieren.
VORLAGENVERSION = 'v2'

#: Transliteration für den Dateinamen wie bei den Belegen.
UMSCHRIFT = str.maketrans({'ä': 'ae', 'ö': 'oe', 'ü': 'ue', 'Ä': 'Ae',
                           'Ö': 'Oe', 'Ü': 'Ue', 'ß': 'ss', ' ': '_'})


def monatsliste_als_html(liste: Monatsliste, *, abschluss=None,
                         erzeugt_von=None) -> str:
    """Die Monatsliste als HTML. ``abschluss`` ist der
    ``Monatsabschluss`` des Monats oder ``None``; nur ein gesetzter
    Abschluss steht in der Fußzeile."""
    from faktura.models import Firma

    return render_to_string(VORLAGE, {
        'liste': liste,
        'name': personenname(liste.person),
        'firma': Firma.aktuelle(),
        'summe': dauer_zeigen(liste.summe_minuten),
        'stunden': stunden_text(liste.summe_minuten),
        'abschluss': abschluss if abschluss and abschluss.abgeschlossen
        else None,
        'erzeugt_am': timezone.localtime(),
        'erzeugt_von': erzeugt_von,
        'vorlagenversion': VORLAGENVERSION,
    })


def monatsliste_als_pdf(liste: Monatsliste, *, abschluss=None,
                        erzeugt_von=None) -> bytes:
    """Die Monatsliste als PDF/A-3b.

    Import in der Funktion, weil ``faktura.pdf`` beim Import unter Windows
    die DLL-Suchpfade für WeasyPrint einrichtet.
    """
    from django.conf import settings

    from faktura.pdf import BelegUrlFetcher, weasyprint

    html = weasyprint.HTML(
        string=monatsliste_als_html(liste, abschluss=abschluss,
                                    erzeugt_von=erzeugt_von),
        base_url=str(settings.BASE_DIR),
        url_fetcher=BelegUrlFetcher(),
    )
    return html.write_pdf(pdf_variant='pdf/a-3b')


def dateiname(liste: Monatsliste) -> str:
    """``Arbeitszeit_2026-12_14_Hans_Halle.pdf``: Monat vorn, damit die
    Dateien eines Monats beieinanderstehen."""
    teile = ['Arbeitszeit', liste.monat.text]
    if liste.person.personalnummer:
        teile.append(liste.person.personalnummer)
    teile.append(personenname(liste.person))
    return ('_'.join(teile).translate(UMSCHRIFT).replace('/', '-')
            + '.pdf')
