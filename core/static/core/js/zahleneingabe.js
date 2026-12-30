/* Punkt in Zahlenfeldern, wenn der Browser das Komma als Dezimalzeichen hat.
 *
 * Ein <input type="number"> liest einen getippten Punkt dort trotzdem als
 * Dezimalzeichen: Aus "1.000" Stück wird 1. Am Wert ist das nicht erkennbar,
 * weil "1,000" denselben ergibt. Deshalb wird das Feld geleert und die
 * Schreibweise genannt; umgerechnet wird nicht, weil "1.5" auch 1,5 heißen
 * kann. Gespeichert wird erst nach einer neuen Eingabe, weil ein Klick auf
 * "Sichern" sonst das geleerte Feld übernähme.
 */
'use strict';

(function () {
    if (!(1.1).toLocaleString(navigator.language).includes(',')) {
        return;
    }

    const MELDUNG =
        'Tausender ohne Punkt, Nachkommastellen mit Komma: 1000 oder 1,5';

    function istZahl(feld) {
        return feld instanceof HTMLInputElement && feld.type === 'number';
    }

    document.addEventListener('beforeinput', function (ereignis) {
        if (istZahl(ereignis.target) && ereignis.data
                && ereignis.data.includes('.')) {
            ereignis.target.dataset.pwPunkt = '1';
        }
    });

    document.addEventListener('input', function (ereignis) {
        const feld = ereignis.target;
        if (!istZahl(feld)) {
            return;
        }
        feld.setCustomValidity('');
        /* Der Punkt ist wieder gelöscht. */
        if ((ereignis.inputType || '').startsWith('delete')
                && !feld.value.includes('.') && !feld.validity.badInput) {
            delete feld.dataset.pwPunkt;
        }
    });

    /* Capture-Phase, damit Skripte, die beim Verlassen rechnen, das leere
     * Feld sehen. */
    document.addEventListener('change', function (ereignis) {
        const feld = ereignis.target;
        if (!istZahl(feld) || !feld.dataset.pwPunkt) {
            return;
        }
        delete feld.dataset.pwPunkt;
        feld.value = '';
        feld.setCustomValidity(MELDUNG);
        feld.reportValidity();
    }, true);

    /* Die Masken des Admins haben novalidate; der Browser prüft nicht. */
    window.addEventListener('submit', function (ereignis) {
        const feld = Array.from(ereignis.target.elements).find(function (f) {
            return istZahl(f) && f.validationMessage === MELDUNG;
        });
        if (feld) {
            ereignis.preventDefault();
            ereignis.stopImmediatePropagation();
            feld.reportValidity();
        }
    }, true);
})();
