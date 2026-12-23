/* Entfernt eine ungesicherte Inline-Zeile, ohne die Eingaben der folgenden
 * Zeilen zu verwerfen.
 *
 * Django verlangt lückenlose Indizes, deshalb rücken die folgenden Zeilen
 * auf. Unfold (app.js, deleteInlineTemplateHandler) ersetzt dazu deren
 * innerHTML. Eingegebene Werte stehen in den Properties der Felder und gehen
 * dabei verloren, ebenso Listener und Select2. Regression: Drei neue
 * Positionen, die erste entfernt, die beiden anderen waren leer.
 *
 * Dieses Skript ändert nur die Attribute. Select2 führt seine Daten unter der
 * ID des Felds; es wird vor dem Umbenennen abgebaut und mit denselben
 * Optionen neu aufgebaut.
 *
 * Der Handler läuft am document in der Capture-Phase und damit vor dem von
 * Unfold am Button. Ändert Unfold das Markup, greift wieder dessen Verhalten;
 * abgesichert durch tests/test_browser_positionen.py.
 */
'use strict';

(function () {
    const ZEILE = ':scope > .form-group';
    const ZEILEN = `${ZEILE}:not(.empty-form)`;

    document.addEventListener('click', function (ereignis) {
        const knopf = ereignis.target.closest
            && ereignis.target.closest('.delete-template');
        const zeile = knopf && knopf.closest('.form-group');
        const formset = knopf && knopf.closest('.formset');
        const huelle = formset && formset.closest('.formset-wrapper');
        if (!zeile || !huelle || !formset.dataset.inlineFormset) {
            return;
        }
        ereignis.stopImmediatePropagation();
        entfernen(zeile, formset, huelle);
    }, true);

    function entfernen(zeile, formset, huelle) {
        const zahl = (name) => huelle.querySelector(
            `input[type=hidden][name$='${name}_FORMS']`);
        const gesamt = zahl('TOTAL');
        if (Number(gesamt.value) === Number(zahl('MIN_NUM').value)) {
            return;
        }
        const prefix = JSON.parse(formset.dataset.inlineFormset).options.prefix;
        const zeilen = [...formset.querySelectorAll(ZEILEN)];
        const stelle = zeilen.indexOf(zeile);

        // Vom Anfang her, damit kein Name zweimal vorkommt.
        const eltern = zeile.parentElement;
        zeile.remove();
        zeilen.slice(stelle + 1).forEach(function (folgende, abstand) {
            const alt = stelle + 1 + abstand;
            umbenennen(folgende, `${prefix}-${alt}`, `${prefix}-${alt - 1}`);
        });

        gesamt.value = zeilen.length - 1;
        if (zeilen.length - 1 < Number(zahl('MAX_NUM').value)) {
            formset.querySelector('.add-row').classList.remove('hidden');
        }
        // Funktionen aus Unfolds app.js.
        window.updateStackedCounter(eltern);
        window.applyLastClass(formset);
        window.checkFormsetEmpty(formset);
        document.dispatchEvent(new CustomEvent('formset:removed', {
            detail: {formsetName: prefix},
        }));
    }

    /* Ersetzt den Index in allen Attributen außer ``value`` (Eingabe) und
     * ``data-select2-id``, das Select2 selbst vergibt. */
    function umbenennen(zeile, alt, neu) {
        const aufbauen = select2Abbauen(zeile);
        const muster = new RegExp(`${alt}(?!\\d)`, 'g');
        for (const element of [zeile, ...zeile.querySelectorAll('*')]) {
            for (const attribut of [...element.attributes]) {
                if (attribut.name !== 'value'
                        && attribut.name !== 'data-select2-id'
                        && attribut.value.includes(alt)) {
                    attribut.value = attribut.value.replace(muster, neu);
                }
            }
        }
        aufbauen.forEach((neuAufbauen) => neuAufbauen());
    }

    function select2Abbauen(zeile) {
        const $ = window.django && window.django.jQuery;
        if (!$ || !$.fn.select2) {
            return [];
        }
        return [...zeile.querySelectorAll('.select2-hidden-accessible')]
            .filter((feld) => $(feld).data('select2'))
            .map(function (feld) {
                const optionen = $(feld).data('select2').options.options;
                $(feld).select2('destroy');
                return () => $(feld).select2(optionen);
            });
    }
})();
