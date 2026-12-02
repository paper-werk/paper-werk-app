"""Seiten des Terminals: Namenskacheln und die Seite einer Person.

Eigene Seiten ohne Admin-Rahmen, weil das Terminal auf einem Tablet steht
und große Flächen zum Tippen braucht. Erreichbar nur mit
``RECHT_TERMINAL``; angemeldet wird über die Anmeldung des Admin.
"""

from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from erfassung.formate import dauer_zeigen, personenname
from faktura.models import Firma

from . import terminal
from .models import RECHT_TERMINAL

#: Laufzeit der Sitzung am Terminal; jeder Aufruf verlängert sie. Das
#: Konto bleibt angemeldet, weil morgens niemand die Zugangsdaten eintippt.
SITZUNG_SEKUNDEN = 180 * 24 * 60 * 60

WOCHENTAGE = ['Montag', 'Dienstag', 'Mittwoch', 'Donnerstag', 'Freitag',
              'Samstag', 'Sonntag']
MONATE = ['Januar', 'Februar', 'März', 'April', 'Mai', 'Juni', 'Juli',
          'August', 'September', 'Oktober', 'November', 'Dezember']


def _zugang(request) -> None:
    if not request.user.has_perm(RECHT_TERMINAL):
        raise PermissionDenied
    request.session.set_expiry(SITZUNG_SEKUNDEN)


def _rahmen() -> dict:
    heute = timezone.localdate()
    firma = Firma.aktuelle()
    return {
        'firma': firma.name if firma else '',
        'datum_lang': f'{WOCHENTAGE[heute.weekday()]}, {heute.day}. '
                      f'{MONATE[heute.month - 1]} {heute.year}',
        'uhrzeit': f'{terminal.jetzt():%H:%M}',
    }


def _initialen(person) -> str:
    teile = personenname(person).split()
    return ''.join(t[0] for t in teile[:2]).upper()


def uebersicht(request):
    """Kacheln aller Personen mit ihrem Stand heute."""
    _zugang(request)
    kacheln = [{
        'person': s.person,
        'name': personenname(s.person),
        'initialen': _initialen(s.person),
        'zustand': s.zustand,
        'tag': s.tag,
    } for s in terminal.staende()]
    return render(request, 'arbeitszeit/terminal/uebersicht.html', {
        **_rahmen(), 'kacheln': kacheln,
    })


def person(request, pk):
    """Kommen oder Gehen einer Person, mit PIN, wenn die Firma sie
    verlangt. Nach dem Buchen zurück zu den Kacheln mit Bestätigung."""
    _zugang(request)
    mensch = get_object_or_404(terminal.personen(), pk=pk)
    mit_pin = terminal.pin_abfragen()
    fehler = ''

    if request.method == 'POST':
        try:
            if mit_pin:
                terminal.pin_pruefen(mensch, request.POST.get('pin', ''))
            aktion = request.POST.get('aktion')
            if aktion == 'kommen':
                tag = terminal.kommen(mensch)
                text = f'{personenname(mensch)}: Kommen {tag.beginn:%H:%M}'
            elif aktion == 'gehen':
                pause = int(request.POST.get('pause') or 0)
                tag = terminal.gehen(mensch, pause)
                text = (f'{personenname(mensch)}: Gehen {tag.ende:%H:%M}, '
                        f'heute {tag.dauer} Stunden')
            else:
                raise terminal.TerminalFehler('Kommen oder Gehen wählen.')
        except terminal.TerminalFehler as ausnahme:
            fehler = str(ausnahme)
        except ValidationError as ausnahme:
            fehler = ' '.join(ausnahme.messages)
        except ValueError:
            fehler = 'Pause in ganzen Minuten angeben.'
        else:
            messages.success(request, text)
            return redirect('arbeitszeit_terminal')

    stand = terminal.stand(mensch)
    zeit = terminal.jetzt()
    pause = (terminal.pause_beim_gehen(stand.tag, zeit.time())
             if stand.zustand == 'anwesend' else 0)
    return render(request, 'arbeitszeit/terminal/person.html', {
        **_rahmen(),
        'person': mensch,
        'name': personenname(mensch),
        'initialen': _initialen(mensch),
        'stand': stand,
        'pause': pause,
        'pause_anzeige': dauer_zeigen(pause),
        'mit_pin': mit_pin,
        'ohne_pin': mit_pin and not mensch.pin,
        'gesperrt': mit_pin and terminal.gesperrt(mensch),
        'fehler': fehler,
    }, status=400 if fehler else 200)
