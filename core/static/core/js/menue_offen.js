/* Hält aufgeklappte Abschnitte der Seitenleiste über Seitenwechsel offen.
 *
 * Unfold rendert jeden einklappbaren Abschnitt mit
 * ``x-data="{navigationOpen: …}"``, ``true`` nur beim Abschnitt der aktuellen
 * Seite, und speichert keinen Zustand. Dieses Skript legt die Titel der von
 * Hand aufgeklappten Abschnitte in localStorage ab und setzt ihr ``x-data``
 * vor der Initialisierung durch Alpine (``alpine:init``) auf offen. Der
 * Abschnitt der aktuellen Seite bleibt wie bei Unfold immer offen.
 *
 * Unfold lädt die Skripte aus ``UNFOLD['SCRIPTS']`` synchron im ``<head>``,
 * Alpine mit ``defer``; der Listener steht deshalb vor dem Start von Alpine.
 * Der Titel ist der erste Textknoten der Überschrift, weil dahinter Badge und
 * Chevron folgen.
 *
 * Verworfen: eine Kopie von ``unfold/helpers/app_list.html`` mit ``$persist``,
 * weil sie bei jedem Update von Unfold abgeglichen werden müsste. Ändert Unfold
 * das Markup, entfällt hier nur das Offenhalten. Abgesichert durch
 * tests/test_browser_seitenleiste.py.
 */
'use strict';

(function () {
    const SCHLUESSEL = 'pw-menue-offen';
    const ABSCHNITT = '#nav-sidebar-apps > div[x-data*="navigationOpen"]';

    function gespeichert() {
        try {
            const titel = JSON.parse(localStorage.getItem(SCHLUESSEL));
            return new Set(Array.isArray(titel) ? titel : []);
        } catch (e) {
            return new Set();
        }
    }

    function titel(abschnitt) {
        const ueberschrift = abschnitt.querySelector(':scope > h2');
        return ueberschrift ? ueberschrift.firstChild.textContent.trim() : '';
    }

    document.addEventListener('alpine:init', function () {
        const offen = gespeichert();
        for (const abschnitt of document.querySelectorAll(ABSCHNITT)) {
            if (offen.has(titel(abschnitt))) {
                abschnitt.setAttribute('x-data', '{navigationOpen: true}');
            }
        }
    });

    // Läuft nach Alpines Klick-Handler an der Überschrift, der den Zustand
    // bereits umgeschaltet hat.
    document.addEventListener('click', function (ereignis) {
        const ueberschrift = ereignis.target.closest(`${ABSCHNITT} > h2`);
        if (!ueberschrift || !window.Alpine) {
            return;
        }
        const abschnitt = ueberschrift.parentElement;
        const offen = gespeichert();
        if (window.Alpine.$data(abschnitt).navigationOpen) {
            offen.add(titel(abschnitt));
        } else {
            offen.delete(titel(abschnitt));
        }
        localStorage.setItem(SCHLUESSEL, JSON.stringify([...offen]));
    });
})();
