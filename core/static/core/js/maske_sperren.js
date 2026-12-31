/* Sperrt die Anlege- und Änderungsmaske, während gespeichert wird.
 *
 * Bis die Antwort da ist, zeigt der Browser die alte Maske mit der alten
 * Version (core/optimistic_locking.py). Ein zweiter Klick auf "Sichern"
 * scheiterte dann an der Änderung des ersten, und in der Anlegemaske entstand
 * ein zweiter Datensatz. Auf einem schnellen Server fällt das nicht auf.
 * Ebenso auf den Zwischenseiten "Zahlung vermerken", "Auszahlung vermerken"
 * und "In Angebot übernehmen".
 *
 * Schnittstelle: ``pwMaske.sperren()`` und ``pwMaske.freigeben()`` für
 * Skripte, die ohne submit speichern (aktion_erst_speichern.js).
 *
 * ``inert`` statt deaktivierter Buttons, weil auch Eingaben bis zum Neuladen
 * verloren gingen. Andere Formulare bleiben frei, weil ein Download als
 * Antwort die Seite nicht ersetzt und die Sperre bestehen bliebe.
 *
 * Nach "Zurück" auf eine schon abgesendete Maske wird sie neu geladen: Der
 * Browser stellt sonst die Eingaben wieder her, und ein zweites Absenden
 * bucht Zahlung, Nachlass oder Stunden noch einmal.
 */
'use strict';

(function () {
    function setze(gesperrt) {
        document.body.inert = gesperrt;
        document.documentElement.classList.toggle('pw-gesperrt', gesperrt);
    }

    window.pwMaske = {
        sperren: function () { setze(true); },
        freigeben: function () { setze(false); }
    };

    /* Bubble-Phase an window, damit ein preventDefault() anderer Listener
     * schon erfolgt ist. */
    window.addEventListener('submit', function (ereignis) {
        if (!ereignis.defaultPrevented && ereignis.target.method === 'post'
                && /\/(add|change|zahlung|auszahlen|in-angebot)\/$/.test(window.location.pathname)) {
            window.pwMaske.sperren();
        }
    });

    const merker = 'pw-abgesendet:' + window.location.pathname;

    window.addEventListener('submit', function (ereignis) {
        if (!ereignis.defaultPrevented && ereignis.target.method === 'post'
                && ereignis.target.id !== 'changelist-form') {
            sessionStorage.setItem(merker, '1');
        }
    });

    window.addEventListener('pageshow', function (ereignis) {
        const [aufruf] = performance.getEntriesByType('navigation');
        const zurueck = ereignis.persisted
            || (aufruf && aufruf.type === 'back_forward');
        if (zurueck && sessionStorage.getItem(merker)) {
            sessionStorage.removeItem(merker);
            window.location.replace(window.location.href);
            return;
        }
        if (ereignis.persisted) {
            /* Die Seite aus dem bfcache trägt noch die Sperre. */
            window.pwMaske.freigeben();
        }
    });
})();
