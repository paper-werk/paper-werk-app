/* Verkaufspreis und Summe im Dialog „In Angebot übernehmen“, nur Anzeige.
 * Gespeichert wird services.fremdangebot.verkaufsposition (R-226).
 *
 * Gerechnet wird mit BigInt in Millionsteln, weil 1.005 * 100 als Number
 * 100.49999 ergibt und der angezeigte Cent dann vom gespeicherten abweicht. */
'use strict';

(function () {
    const STELLEN = 6;
    const EINS = 10n ** BigInt(STELLEN);

    function lesen(text) {
        const [, minus, ganz, bruch = ''] =
            /^(-?)(\d*)(?:\.(\d*))?/.exec(String(text).trim().replace(',', '.'));
        const wert = BigInt((ganz || '0')
            + bruch.slice(0, STELLEN).padEnd(STELLEN, '0'));
        return minus ? -wert : wert;
    }

    // Kaufmännisch, die Hälfte von der Null weg, wie core.rechnen.
    function teilen(zaehler, nenner) {
        const betrag = zaehler < 0n ? -zaehler : zaehler;
        const ergebnis = (2n * betrag + nenner) / (2n * nenner);
        return zaehler < 0n ? -ergebnis : ergebnis;
    }

    const anzeige = new Intl.NumberFormat('de-DE', {
        minimumFractionDigits: 2, maximumFractionDigits: 2,
    });
    const euro = (cent) => anzeige.format(Number(cent) / 100);

    const aufschlag = document.getElementById('id_aufschlag');
    const alle = document.querySelector('[data-alle]');
    const zeilen = [...document.querySelectorAll('tr[data-einkauf]')];
    const haken = zeilen.map((z) => z.querySelector('[data-zeile]'));

    function rechnen() {
        const faktor = 100n * EINS + lesen(aufschlag.value);
        let summe = 0n;
        zeilen.forEach(function (zeile, i) {
            // Cent: Einkauf (6 Stellen) mal Prozent (6 Stellen) / 10^12.
            const preis = teilen(lesen(zeile.dataset.einkauf) * faktor,
                EINS * EINS);
            let betrag = teilen(preis * lesen(zeile.dataset.menge), EINS);
            const soll = teilen(lesen(zeile.dataset.netto) * faktor,
                EINS * EINS);
            const abweichung = betrag > soll ? betrag - soll : soll - betrag;
            const pauschal = abweichung * 100n > (soll < 0n ? -soll : soll);
            if (pauschal) {
                betrag = soll;
            }
            zeile.querySelector('[data-verkauf]').textContent =
                pauschal ? 'pauschal' : euro(preis);
            zeile.querySelector('[data-betrag]').textContent = euro(betrag);
            if (haken[i].checked && !('optional' in zeile.dataset)) {
                summe += betrag;
            }
        });
        document.querySelector('[data-summe]').textContent = `${euro(summe)} €`;
        const gesetzt = haken.filter((h) => h.checked).length;
        alle.checked = gesetzt === haken.length;
        alle.indeterminate = gesetzt > 0 && gesetzt < haken.length;
    }

    aufschlag.addEventListener('input', rechnen);
    alle.addEventListener('change', function () {
        haken.forEach((h) => { h.checked = alle.checked; });
        rechnen();
    });
    haken.forEach((h) => h.addEventListener('change', rechnen));
    rechnen();
})();
