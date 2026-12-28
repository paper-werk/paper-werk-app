/* Macht die Katalogauswahl über der Positionszeile durchsuchbar.
 *
 * Das HTML enthält nur die gewählte Position (KatalogsucheWidget); die
 * Treffer liefert der Endpunkt in data-katalog-suche
 * (KatalogpositionAdmin.suche), dieselbe Suche wie in der Katalogliste
 * (Nummer, Bezeichnung, Langtext, Lieferant, Artikelnummer, Notizen), mit
 * Pagination.
 *
 * Die Übernahme nach der Auswahl steht in katalog_uebernehmen.js; Select2
 * löst ein 'change' am <select> aus.
 *
 * Neue Zeilen: Unfold löst 'formset:added' an der Positionszeile aus, die
 * Katalogsuche steht in der Zeile darüber; daher Suche im ganzen tbody.
 * Die Vorlage für neue Zeilen (__prefix__) wird nicht initialisiert, weil
 * ihre Kopie ein nicht funktionierendes Select2 enthielte.
 */
'use strict';

django.jQuery(function ($) {
    /* Treffer mit Artikel, Einheit und Preis in einer zweiten Zeile. Über
     * .text(), weil die Angaben aus Importdateien stammen. */
    function trefferzeile(treffer, mitPreis) {
        if (!treffer.titel) {
            return treffer.text;
        }
        const angaben = [treffer.artikel, treffer.einheit,
            mitPreis ? treffer.preis : ''].filter(Boolean).join(' · ');
        return $('<div>').append(
            $('<div>').text(treffer.titel),
            $('<div class="pw-treffer-angaben">').text(angaben)
        );
    }

    function einrichten(bereich) {
        $(bereich).find('select[data-katalog-suche]').each(function () {
            if (this.id.indexOf('__prefix__') !== -1
                    || $(this).hasClass('select2-hidden-accessible')) {
                return;
            }
            const mitPreis = 'katalogMitPreis' in this.dataset;
            /* Kalkulation: Preis, den die Zeile übernimmt. */
            const mitEinkauf = 'katalogEinkauf' in this.dataset;
            $(this).select2({
                templateResult: function (treffer) {
                    return trefferzeile(treffer, mitPreis);
                },
                ajax: {
                    url: this.dataset.katalogSuche,
                    dataType: 'json',
                    delay: 250,
                    data: function (angaben) {
                        const abfrage = {term: angaben.term, page: angaben.page};
                        if (mitEinkauf) {
                            abfrage.einkauf = 1;
                        }
                        return abfrage;
                    },
                },
                allowClear: true,
                dropdownCssClass: 'pw-katalogtreffer',
                language: 'de',
                placeholder: 'Leistung oder Artikel suchen: Nummer, '
                    + 'Bezeichnung, Lieferant',
                theme: 'admin-autocomplete',
                width: '100%',
            });
        });
    }

    einrichten(document);

    document.addEventListener('formset:added', function (ereignis) {
        einrichten($(ereignis.target).closest('tbody.form-group'));
    });
});
