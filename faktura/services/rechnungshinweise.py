"""Hinweise zur gewöhnlichen Rechnung und zum Abschlag vor dem
Festschreiben.

Keine Sperren, weil jeder Fall gewollt sein kann. Die Schluss- und
Teilschlussrechnung prüft ``schlusspruefung.py``.
"""

from django.db.models import F, Q, Sum

from core import erweiterungen, rechnen

from ..models import (
    Abzugsgrundlage,
    Beleg,
    Belegposition,
    BelegStatus,
    BelegTyp,
    Leistungsart,
    Projekt,
    Rechnungsart,
    Zeilenart,
)
from .abschlaege import (
    ganz_abgerechnete,
    schlussrechnung_zu,
    von_hand_abgesetzt,
)
from .abzuege import auftragssumme, fehlende_umlage
from .summen import belegsummen, positionssumme
from .zuschlaege import zuschlaege_mit_anderem_steuersatz


def rechnungshinweise(rechnung: Beleg) -> list[str]:
    if rechnung.typ != BelegTyp.RECHNUNG:
        return []
    if rechnung.rechnungsart == Rechnungsart.ABSCHLAG:
        return warnungen_zuerst([
            *abweichender_steuerfall(rechnung),
            *abweichender_steuersatz(rechnung), *_schon_abgerechnet(rechnung),
            *gemischter_zuschlag(rechnung),
            *ohne_preis(rechnung), *_abweichender_preis(rechnung),
            *_umlage(rechnung),
            *(_abschlag_nach_schlussrechnung(rechnung)
              or _abschlaege_ueber_auftrag(rechnung)),
            *erweiterungen.rechnungshinweise(rechnung)])
    if rechnung.rechnungsart != Rechnungsart.NORMAL:
        return []
    return warnungen_zuerst([
        *abweichender_steuerfall(rechnung),
        *abweichender_steuersatz(rechnung), *gemischter_zuschlag(rechnung),
        *ohne_preis(rechnung), *erweiterungen.rechnungshinweise(rechnung),
        *_gegen_den_auftrag(rechnung),
        *_offene_abschlaege(rechnung), *_schlussgerechnet(rechnung),
        *_umlage(rechnung), *_fremde_umlagen(rechnung),
        *_abweichende_regie(rechnung)])


def warnungen_zuerst(texte: list[str]) -> list[str]:
    return sorted(texte, key=lambda t: not isinstance(
        t, erweiterungen.Warnung))


def _projekte(rechnung: Beleg) -> set[int]:
    """Projekte, deren Leistung die Rechnung enthält: ihr eigenes und die der
    Aufträge, erfassten Leistungen und Regieberichte ihrer Positionen. Eine
    Sammelrechnung hat selbst keines. Über die Reverse Relations, weil faktura
    nicht von erfassung abhängt."""
    gefunden = {rechnung.projekt_id}
    for weg in ('auftragsposition__beleg__projekt', 'erfassung__projekt',
                'fremdleistungen__projekt',
                'regiepositionen__beleg__projekt'):
        gefunden |= set(rechnung.positionen.values_list(weg, flat=True))
    return gefunden - {None}


def abweichender_steuersatz(rechnung: Beleg) -> list[str]:
    """Positionen mit einem anderen Steuersatz als ihre Auftragsposition, ohne
    diese mit einem Satz, den kein Auftrag des Projekts hat: Eine neue Zeile
    ist mit dem Regelsatz vorbelegt. Nicht bei einem Steuerfall ohne
    Umsatzsteuer; der Auftragsvergleich rechnet netto."""
    from ..formate import prozent

    if rechnung.steuerfall:
        return []
    auftraege = Belegposition.objects.filter(
        beleg__projekt=rechnung.projekt_id, beleg__typ=BelegTyp.AUFTRAG,
        beleg__status=BelegStatus.FESTGESCHRIEBEN, beleg__steuerfall='',
        zeilenart=Zeilenart.LEISTUNG) if rechnung.projekt_id else ()
    im_projekt = {p.steuersatz_dezimal for p in auftraege}
    texte = []
    for p in (rechnung.positionen
              .filter(ist_abzug=False, zeilenart=Zeilenart.LEISTUNG)
              .select_related('auftragsposition__beleg')
              .order_by('sortierung')):
        vertrag = p.auftragsposition
        if vertrag and vertrag.beleg.steuerfall:
            continue
        saetze = {vertrag.steuersatz_dezimal} if vertrag else im_projekt
        if saetze and p.steuersatz_dezimal not in saetze:
            texte.append(erweiterungen.Warnung(
                f'Position {p.position} {p.bezeichnung}: '
                f'{prozent(p.steuersatz_dezimal)} Umsatzsteuer, im Auftrag '
                f'{" und ".join(prozent(s) for s in sorted(saetze))}'))
    return texte


def gemischter_zuschlag(rechnung: Beleg) -> list[str]:
    from ..formate import prozent

    return [
        erweiterungen.Warnung(
            f'{z.bezeichnung} (Position {z.position}) mit '
            f'{prozent(z.steuersatz_dezimal)} USt. rechnet auf Leistungen mit anderem '
            f'Steuersatz. Je Steuersatz eine Zeile anlegen, „Zuschlag auf“ '
            f'mit deren Nummern')
        for z in zuschlaege_mit_anderem_steuersatz(
            Belegposition.objects.filter(beleg=rechnung))]


def _umlage(rechnung: Beleg) -> list[str]:
    """Umlage vom Netto fehlt oder hat einen anderen Satz als im Projekt, etwa
    nach dem Duplizieren in ein anderes. An einer Sammelrechnung ohne Projekt
    gilt ``_fremde_umlagen``."""
    from ..formate import prozent

    projekt = rechnung.projekt
    if projekt is None:
        return []
    if fehlend := fehlende_umlage(rechnung):
        return [f'Umlage laut Projekt fehlt: {fehlend}']
    vereinbart = (projekt.umlage_prozent
                  if projekt.umlage_grundlage == Abzugsgrundlage.NETTO
                  else None)
    namen = {'umlage', *(n.strip().casefold() for n in Projekt.objects.order_by()
                         .values_list('umlage_bezeichnung', flat=True)
                         .distinct()
                         if n.strip())}
    return [
        f'{z.bezeichnung} {prozent(z.zuschlag_prozent)}, im Projekt '
        + (f'-{prozent(vereinbart)}' if vereinbart else 'nicht vereinbart')
        for z in rechnung.positionen.filter(
            zeilenart=Zeilenart.ZUSCHLAG, ist_abzug=False,
            zuschlag_prozent__lt=0).order_by('sortierung')
        if z.bezeichnung.strip().casefold() in namen
        and (vereinbart is None or z.zuschlag_prozent != -vereinbart)]


def _gegen_den_auftrag(rechnung: Beleg) -> list[str]:
    """Abweichungen einer gewöhnlichen Rechnung von ihrem Auftrag, die
    ``mengenueberschreitungen`` nicht sieht."""
    from .vollstaendigkeit import ohne_bezug_berechnet

    return [*ohne_bezug_berechnet(rechnung), *_geaenderter_auftrag(rechnung),
            *_je_position(rechnung), *_offene_nachtraege(rechnung)]


def _geaenderter_auftrag(rechnung: Beleg) -> list[str]:
    auftraege = Beleg.objects.filter(
        positionen__abrechnungen__beleg=rechnung).distinct().order_by('pk')
    return [
        f'{a} ist wieder geöffnet. Zuerst festschreiben, dann Preise und '
        f'Mengen vergleichen' if a.status == BelegStatus.ENTWURF else
        f'{a} wurde geändert, nachdem dieser Entwurf entstand. Preise, '
        f'Mengen und Zuschläge vergleichen'
        for a in auftraege
        if a.status == BelegStatus.ENTWURF or (
            a.geaendert_am and a.geaendert_am > rechnung.erstellt_am)]


def _je_position(rechnung: Beleg) -> list[str]:
    """Preis anders als im Auftrag, Leistung schon in anderer Einheit
    berechnet, Option ein weiteres Mal."""
    from ..formate import euro
    from .festschreiben import abgerechnete_mengen

    zeilen = list(rechnung.positionen.filter(
        auftragsposition__isnull=False, zeilenart=Zeilenart.LEISTUNG,
        ist_abzug=False).select_related('auftragsposition')
        .order_by('sortierung'))
    frueher = abgerechnete_mengen([p.auftragsposition for p in zeilen])
    texte = []
    for p in zeilen:
        vertrag = p.auftragsposition
        name = f'Position {p.position} {p.bezeichnung}'
        if p.einheit == vertrag.einheit and (
                p.einzelpreis != vertrag.einzelpreis):
            texte.append(
                f'{name}: {euro(p.einzelpreis)} je {p.einheit_anzeige}, im '
                f'Auftrag {euro(vertrag.einzelpreis)}. Die Menge gilt danach '
                f'als ganz berechnet')
        andere = Belegposition.objects.filter(
            auftragsposition=vertrag, ist_abzug=False,
            beleg__typ=BelegTyp.RECHNUNG,
            beleg__status=BelegStatus.FESTGESCHRIEBEN,
            beleg__rechnungsart__in=Rechnungsart.endgueltige()).exclude(
            einheit=vertrag.einheit).select_related('beleg').order_by('pk')
        texte += [f'{name}: {euro(_netto(q))} netto schon in {q.beleg}, in '
                  f'anderer Einheit' for q in andere]
        vorher = frueher.get(vertrag.pk, 0)
        if vertrag.optional and vorher and vertrag.menge and (
                vorher + p.menge > vertrag.menge):
            texte.append(f'{name} (optional): schon in einer anderen Rechnung '
                         f'berechnet')
    return texte


def _offene_nachtraege(rechnung: Beleg) -> list[str]:
    """Nachträge zum Auftrag, aus dem die Rechnung entstand, die in keiner
    Rechnung stehen, auch Minderungen."""
    from ..formate import euro

    auftrag = rechnung.vorgaenger
    if auftrag is None or auftrag.typ != BelegTyp.AUFTRAG:
        return []
    texte = []
    for nachtrag in auftrag.nachtraege.filter(
            status=BelegStatus.FESTGESCHRIEBEN).order_by('pk'):
        offen = [p for p in nachtrag.positionen.filter(
                     zeilenart=Zeilenart.LEISTUNG, optional=False)
                 if p.offene_menge > 0]
        if offen and not rechnung.positionen.filter(
                auftragsposition__beleg=nachtrag).exists():
            texte.append(f'Nachtrag {nachtrag.nummer} noch nicht berechnet: '
                         f'{euro(sum(_netto(p) for p in offen))} netto')
    return texte


def abweichender_steuerfall(rechnung: Beleg) -> list[str]:
    """Steuerfall nur am Auftrag gewählt: Eine neue Rechnung bekommt den des
    Kunden. Verglichen mit den Aufträgen der Positionen, sonst denen des
    Projekts, wenn alle denselben haben."""
    auftraege = list(Beleg.objects.filter(
        positionen__abrechnungen__beleg=rechnung).distinct())
    if not auftraege and rechnung.projekt_id:
        auftraege = list(Beleg.objects.filter(
            projekt=rechnung.projekt_id, typ=BelegTyp.AUFTRAG,
            status=BelegStatus.FESTGESCHRIEBEN))
    if (len({a.steuerfall for a in auftraege}) != 1
            or auftraege[0].steuerfall == rechnung.steuerfall):
        return []
    return [erweiterungen.Warnung(
        f'Steuerfall „{rechnung.get_steuerfall_display()}“, im Auftrag '
        f'„{auftraege[0].get_steuerfall_display()}“')]


def _schon_abgerechnet(abschlag: Beleg) -> list[str]:
    """Zeilen ohne erfasste Leistung, die ein früherer Abschlag mit gleicher
    Menge und gleichem Preis aus der Erfassung berechnet, meist nach „Rechnung
    duplizieren“."""
    texte = []
    for p in abschlag.positionen.filter(
            zeilenart=Zeilenart.LEISTUNG, ist_abzug=False, erfassung=None,
            fremdleistungen=None).order_by('sortierung'):
        frueher = Belegposition.objects.filter(
            beleg__projekt=abschlag.projekt_id, beleg__typ=BelegTyp.RECHNUNG,
            beleg__rechnungsart=Rechnungsart.ABSCHLAG,
            beleg__status=BelegStatus.FESTGESCHRIEBEN,
            bezeichnung=p.bezeichnung, menge=p.menge, einheit=p.einheit,
            einzelpreis=p.einzelpreis, auftragsposition=p.auftragsposition_id,
        ).filter(Q(erfassung__isnull=False)
                 | Q(fremdleistungen__isnull=False)).order_by('pk').first()
        if frueher is not None:
            texte.append(
                f'Position {p.position} {p.bezeichnung}: dieselbe Menge ist '
                f'erfasst und mit {frueher.beleg} berechnet. Nur für neue '
                f'Leistung stehen lassen')
    return texte


def _schlussgerechnet(rechnung: Beleg) -> list[str]:
    """Aufträge der Positionen, die schon eine Schlussrechnung haben. Deren
    von Hand eingetragene Leistung mindert die offene Menge nicht, deshalb
    fehlt sonst jeder Hinweis. Ohne Auftragsposition, wenn alle Aufträge des
    Projekts schlussgerechnet sind; nicht an Regieleistungen, die daneben
    stehen."""
    auftraege = list(Beleg.objects.filter(
        positionen__abrechnungen__beleg=rechnung).distinct().order_by('pk'))
    if not auftraege and rechnung.projekt_id and rechnung.positionen.filter(
            zeilenart=Zeilenart.LEISTUNG, einzelpreis__gt=0,
            regiepositionen=None).exists():
        auftraege = list(Beleg.objects.filter(
            projekt=rechnung.projekt_id, typ=BelegTyp.AUFTRAG,
            status=BelegStatus.FESTGESCHRIEBEN).order_by('pk'))
        if not all(schlussrechnung_zu(a) for a in auftraege):
            return []
    return [f'{a} ist mit {schluss} schlussgerechnet. Hier nur berechnen, '
            f'was dort fehlt'
            for a in auftraege if (schluss := schlussrechnung_zu(a))]


def _fremde_umlagen(rechnung: Beleg) -> list[str]:
    """Umlagen anderer Projekte als dem der Rechnung; abgezogen wird nur
    dessen."""
    from ..formate import prozent

    namen = {z.bezeichnung.strip().casefold() for z in
             rechnung.positionen.filter(zeilenart=Zeilenart.ZUSCHLAG)}
    return [
        f'Projekt {p.nummer}: {p.umlage_bezeichnung.strip() or "Umlage"} '
        f'{prozent(p.umlage_prozent)} vereinbart, hier nicht abgezogen'
        for p in Projekt.objects.filter(
            pk__in=_projekte(rechnung) - {rechnung.projekt_id},
            umlage_prozent__gt=0).order_by('nummer')
        if (p.umlage_bezeichnung.strip() or 'Umlage').casefold() not in namen]


def ohne_preis(rechnung: Beleg) -> list[str]:
    nummern = rechnung.positionen.filter(
        zeilenart=Zeilenart.LEISTUNG, ist_abzug=False, einzelpreis=0,
        ).order_by('sortierung').values_list('position', flat=True)
    return ([f'Ohne Preis, 0,00 €: Position {", ".join(nummern)}']
            if nummern else [])


def _abweichender_preis(abschlag: Beleg) -> list[str]:
    """Leistungen nach Zeit oder Menge, die der Abschlag zu einem anderen Preis
    berechnet als der Auftrag. Die Schlussrechnung nimmt den Auftragspreis
    (R-179). Ohne Pauschalen, dort ist es ein Teilbetrag."""
    from ..formate import euro

    return [
        f'Position {p.position} {p.bezeichnung}: {euro(p.einzelpreis)} je '
        f'{p.einheit_anzeige}, im Auftrag '
        f'{euro(p.auftragsposition.einzelpreis)}. Die Schlussrechnung rechnet '
        f'mit dem Auftragspreis'
        for p in abschlag.positionen.filter(
            auftragsposition__isnull=False, zeilenart=Zeilenart.LEISTUNG,
            ist_abzug=False, einheit=F('auftragsposition__einheit'))
        .exclude(einzelpreis=F('auftragsposition__einzelpreis'))
        .select_related('auftragsposition').order_by('sortierung')
        if p.erfassungsart != Leistungsart.PAUSCHALE]


def _offene_abschlaege(rechnung: Beleg) -> list[str]:
    """Abschläge, die diese Rechnung nicht absetzt: die ihrer ``_projekte``
    und, fehlt an Rechnung, Auftrag oder Abschlag das Projekt, die des Kunden.
    Ohne solche, die nur zu Aufträgen gehören, die hier nicht berechnet
    werden."""
    from ..formate import euro

    kunde = (rechnung.projekt.kunde_id if rechnung.projekt_id
             else rechnung.kunde_id)
    auftraege = {p.auftragsposition.beleg for p in rechnung.positionen
                 .filter(auftragsposition__isnull=False)
                 .select_related('auftragsposition__beleg')}
    projekte = _projekte(rechnung)
    gemeint = Q(projekt__in=projekte)
    if kunde:
        gemeint |= Q(kunde=kunde, projekt=None)
        if not projekte or any(
                not a.projekt_id for a in auftraege):
            gemeint |= Q(kunde=kunde) | Q(projekt__kunde=kunde)
    abschlaege = list(
        Beleg.objects.filter(
            gemeint, typ=BelegTyp.RECHNUNG,
            rechnungsart=Rechnungsart.ABSCHLAG,
            status=BelegStatus.FESTGESCHRIEBEN)
        .select_related('projekt').order_by('belegdatum', 'pk'))
    erledigt = ganz_abgerechnete([a.pk for a in abschlaege])
    texte = []
    for a in abschlaege:
        if a.pk in erledigt or (a.projekt_id and a.nummer
                                in von_hand_abgesetzt(a.projekt_id)):
            continue
        if _betrifft_andere(a, rechnung, auftraege):
            continue
        wo = ('' if a.projekt_id == rechnung.projekt_id else
              f' ({a.projekt or "ohne Projekt"})')
        texte.append(
            f'{a.rechnungsbezeichnung} {a.nummer}{wo} über '
            f'{euro(belegsummen(a).netto)} netto wird hier nicht abgesetzt. '
            f'Für dieselbe Leistung eine Schlussrechnung anlegen')
    return texte


def _betrifft_andere(abschlag: Beleg, rechnung: Beleg, auftraege) -> bool:
    """Ob Abschlag und Rechnung mit allen Leistungen zu verschiedenen
    Hauptaufträgen gehören."""
    eigene = rechnung.positionen.filter(ist_abzug=False,
                                        zeilenart=Zeilenart.LEISTUNG)
    fremde = abschlag.positionen.filter(ist_abzug=False,
                                        zeilenart=Zeilenart.LEISTUNG)
    if (not auftraege or eigene.filter(auftragsposition=None).exists()
            or fremde.filter(auftragsposition=None).exists()):
        return False
    haupt = {a.nachtrag_zu_id or a.pk for a in auftraege}
    return not haupt & {
        p.auftragsposition.beleg.nachtrag_zu_id or p.auftragsposition.beleg_id
        for p in fremde.select_related('auftragsposition__beleg')}


def _abschlag_nach_schlussrechnung(abschlag: Beleg) -> list[str]:
    """Abschlag, dessen Auftrag schon schlussgerechnet ist. Ohne
    Auftragsposition gilt das nur, wenn kein Auftrag des Projekts mehr offen
    ist; ein ohne Schlussrechnung ganz abgerechneter, etwa über
    Teilschlussrechnungen, ist es auch nicht."""
    auftraege = list(Beleg.objects.filter(
        positionen__abrechnungen__beleg=abschlag).distinct())
    schluss = None
    if not auftraege:
        auftraege = list(Beleg.objects.filter(
            projekt=abschlag.projekt_id, typ=BelegTyp.AUFTRAG,
            status=BelegStatus.FESTGESCHRIEBEN))
        schluss = Beleg.objects.filter(
            projekt=abschlag.projekt_id, typ=BelegTyp.RECHNUNG,
            rechnungsart=Rechnungsart.SCHLUSS,
            status=BelegStatus.FESTGESCHRIEBEN).order_by('-pk').first()
    rechnungen = []
    for a in auftraege:
        if rechnung := schlussrechnung_zu(a):
            rechnungen.append(rechnung)
        elif schluss is None or any(p.offene_menge > 0 for p in (
                a.positionen.filter(zeilenart=Zeilenart.LEISTUNG,
                                    optional=False))):
            return []
    schluss = rechnungen[0] if rechnungen else schluss
    if schluss is None:
        return []
    return [f'Die Leistung ist schon mit {schluss} schlussgerechnet. Dieser '
            f'Abschlag wird zusätzlich gefordert']


def _abschlaege_ueber_auftrag(abschlag: Beleg) -> list[str]:
    """Auftragspositionen, auf die mit diesem Abschlag mehr berechnet ist als
    beauftragt, sonst die Summe des Projekts über der Auftragssumme. Keine
    Sperre (R-157): Eine Mehrmenge ist zulässig, zeigt sich sonst aber erst an
    der Schlussrechnung. Eine Option mit Menge nur, wenn ein anderer Abschlag
    sie auch berechnet, meist nach „Rechnung duplizieren“."""
    from ..formate import euro

    zeilen = Belegposition.objects.filter(
        Q(beleg=abschlag) | Q(beleg__status=BelegStatus.FESTGESCHRIEBEN),
        beleg__projekt=abschlag.projekt_id, beleg__typ=BelegTyp.RECHNUNG,
        ist_abschlagsrest=False)
    abgesetzt = {p.abgesetzte_position_id for p in zeilen}
    texte = []
    vertraege = (Belegposition.objects
                 .filter(abrechnungen__beleg=abschlag)
                 .distinct().select_related('beleg')
                 .order_by('beleg', 'sortierung'))
    for vertrag in vertraege:
        beauftragt = _netto(vertrag)
        einzeln = [_netto(p) for p in zeilen
                   if p.auftragsposition_id == vertrag.pk
                   and p.pk not in abgesetzt]
        berechnet = sum(einzeln)
        # Ein Cent je Zeile, weil einzeln gerundet wird.
        if beauftragt > 0 and (
                berechnet > beauftragt + rechnen.CENT * len(einzeln)
                and (len(einzeln) > 1 or not vertrag.optional)):
            texte.append(
                f'{vertrag.beleg.nummer}, Position {vertrag.position} '
                f'{vertrag.bezeichnung}: mit diesem Abschlag '
                f'{euro(berechnet)} netto berechnet, beauftragt '
                f'{euro(beauftragt)}')
    if texte:
        return texte
    beauftragt = auftragssumme(abschlag.projekt, Abzugsgrundlage.NETTO)
    # Leistung neben dem Auftrag: eine abgerufene Option, Regie und Erfasstes
    # ohne Auftragsposition.
    zusaetzlich = set(zeilen.filter(
        Q(auftragsposition__optional=True) | Q(auftragsposition=None) & (
            Q(regiepositionen__isnull=False) | Q(erfassung__isnull=False)
            | Q(fremdleistungen__isnull=False))).values_list('pk', flat=True))
    einzeln = [_netto(p) for p in zeilen
               if (p.abgesetzte_position_id or p.pk) not in zusaetzlich]
    berechnet = sum(einzeln)
    if beauftragt > 0 and (
            berechnet > beauftragt + rechnen.CENT * len(einzeln)):
        texte.append(
            f'Mit diesem Abschlag {euro(berechnet)} netto berechnet, '
            f'beauftragt {euro(beauftragt)}')
    return texte


def _netto(position: Belegposition):
    return positionssumme(menge=position.menge,
                          einzelpreis=position.einzelpreis)


def _abweichende_regie(rechnung: Beleg) -> list[str]:
    """Positionen, deren Regiebericht nach der Übernahme geändert wurde."""
    texte = []
    for p in (rechnung.positionen.filter(regiepositionen__isnull=False)
              .distinct().order_by('sortierung')):
        bericht = p.regiepositionen.aggregate(menge=Sum('menge'))['menge']
        gleiche_einheit = not p.regiepositionen.exclude(
            einheit=p.einheit).exists()
        if bericht != p.menge or not gleiche_einheit:
            texte.append(
                f'Position {p.position} {p.bezeichnung}: im Regiebericht '
                f'{bericht.normalize():f}, hier {p.menge.normalize():f} '
                f'{p.einheit_anzeige}')
    return texte
