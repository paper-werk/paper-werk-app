/* Füllt das Empfängerfeld bei Auswahl eines Kunden oder Projekts im
 * Belegformular, damit das Ergebnis vor dem Speichern sichtbar ist.
 *
 * Nur Darstellung; die Übernahme steht in services.stammdaten_uebernehmen()
 * und läuft beim Speichern für alle leeren Felder. Ohne JavaScript entsteht
 * derselbe Beleg.
 *
 * Ein Endpunkt für Kunde und Projekt; der Parameter ist der Feldname
 * ('kunde' oder 'projekt'), wie bei den Textvorlagen, damit ein weiteres
 * Feld ohne Codeänderung funktioniert.
 *
 * Kunde oder Projekt, nie beides, wie Beleg.clean() und ein Constraint
 * verlangen: Solange eins gewählt ist, ist das andere gesperrt. Zum Wechseln
 * wird das gewählte Feld geleert. Verworfen: Die Auswahl leert die andere;
 * dabei blieb der alte Empfänger stehen.
 *
 * Drei Regeln. Verworfen: eine Rückfrage bei jedem "Sichern und weiter
 * bearbeiten".
 *
 * 1. Gefüllt wird nur bei einer Auswahl durch den Benutzer. Bei
 *    Autocomplete-Feldern und Feldern mit Suche (data-suche,
 *    core/js/suchauswahl.js) daher select2:select und select2:clear, weil
 *    change auch beim Laden ausgelöst wird: von Select2 beim Setzen des
 *    gespeicherten Werts, von suchauswahl.js als natives Nachreichen jedes
 *    jQuery-change. Bei einem gewöhnlichen <select> change, aber nur als
 *    Browserereignis: Djangos RelatedObjectLookups.js löst beim Laden per
 *    jQuery change an jedem Auswahlfeld mit Bearbeiten-Link aus, um die Links
 *    zu aktualisieren (tests/test_browser_formular.py,
 *    test_beim_oeffnen_wird_nichts_uebernommen).
 * 2. Gefüllt wird nur ein Feld, das der Benutzer nicht selbst ausgefüllt
 *    hat, ohne Rückfrage.
 * 3. Wird Kunde oder Projekt geleert oder gewechselt, werden die daraus
 *    übernommenen Werte zurückgesetzt. Übernommen ist ein Feld, dessen Wert
 *    dem der alten Auswahl gleicht; von Hand Geändertes bleibt. Der
 *    Vergleich gilt auch am gespeicherten Entwurf.
 *
 * Zu Regel 2: Beim Anlegen gilt ein unveränderter Default als leer
 * (Zahlungsziel 14, Land 'DE'), weil der Server beim Speichern den Wert
 * des Kunden einträgt (30 Tage, 'AT'). Verglichen wird mit defaultValue,
 * wie changed_data auf dem Server. In der Änderungsansicht nicht, deshalb
 * setzt der Server data-neuanlage nur beim Anlegen.
 */
'use strict';

django.jQuery(function ($) {
    /* Die zu füllenden Felder ergeben sich aus der Response.
     *
     * Der Server liefert die Felder, die er beim Speichern einträgt
     * (services.stammdatenwerte()), und das Skript übernimmt deren Namen;
     * ein neues Stammdatenfeld braucht keine Änderung hier. Verworfen: eine
     * eigene Liste im Skript. */

    /* Die URL steht als Attribut am Feld, weil jede Belegart eine eigene
     * hat und eine relative URL je nach Seite verschieden wäre (add/ oder
     * 5/change/). Gesetzt in BelegAdmin.formfield_for_foreignkey(). */
    const zuordnungsfelder = $('select[data-stammdaten-url]');
    if (!zuordnungsfelder.length) {
        return;
    }

    const neuanlage = zuordnungsfelder.filter('[data-neuanlage="1"]').length > 0;

    /* Von Regel 3 zurückgesetzte Felder mit dem dabei gesetzten Wert. */
    const zurueckgesetzt = new Map();

    function istFrei(eingabefeld) {
        const feld = eingabefeld[0];
        if (String(feld.value).trim() === ''
                || zurueckgesetzt.get(feld) === feld.value) {
            return true;
        }
        return neuanlage && feld.value === feld.defaultValue;
    }

    function alsFeldwert(wert) {
        return String(wert === null || wert === undefined ? '' : wert)
            .replace(/\r\n/g, '\n');
    }

    /* Sperrt das leere Feld, solange das andere gewählt ist. Sind beide
     * gewählt (Neuanlage über den Button am Feld), bleibt beides offen, damit
     * keine Auswahl unbemerkt verloren geht; der Server meldet es. */
    function sperren() {
        zuordnungsfelder.each(function () {
            const feld = this;
            const andere = zuordnungsfelder.toArray().some(function (anderes) {
                return anderes !== feld && anderes.value;
            });
            feld.disabled = Boolean(andere && !feld.value);
        });
    }

    /* Der Feldname ist der Parametername. Ohne Wert liefert der Endpunkt die
     * Werte eines Belegs ohne Kunden. */
    function stammdaten(auswahlfeld, wert) {
        const adresse = auswahlfeld.dataset.stammdatenUrl + (wert
            ? '?' + encodeURIComponent(auswahlfeld.name)
                + '=' + encodeURIComponent(wert)
            : '');
        return fetch(adresse, {credentials: 'same-origin'})
            .then(function (antwort) {
                if (!antwort.ok) {
                    throw new Error('Stammdaten nicht abrufbar');
                }
                return antwort.json();
            });
    }

    /* Regel 3. */
    function zuruecksetzen(alt, leer) {
        Object.keys(alt).forEach(function (name) {
            const eingabefeld = $('#id_' + name);
            if (!eingabefeld.length
                    || eingabefeld.val() !== alsFeldwert(alt[name])) {
                return;
            }
            eingabefeld.val(alsFeldwert(leer[name]));
            zurueckgesetzt.set(eingabefeld[0], eingabefeld[0].value);
        });
    }

    function fuellen(daten) {
        Object.keys(daten).forEach(function (name) {
            const eingabefeld = $('#id_' + name);
            if (!eingabefeld.length || !istFrei(eingabefeld)) {
                return;
            }
            eingabefeld.val(daten[name]);
            zurueckgesetzt.delete(eingabefeld[0]);
            /* Kurz hervorheben, damit die automatische Änderung sichtbar
             * ist. */
            eingabefeld.css({
                transition: 'background-color 1.2s',
                backgroundColor: '#fff6c8',
            });
            window.setTimeout(function () {
                eingabefeld.css('background-color', '');
            }, 700);
        });
    }

    /* Nacheinander, damit bei schnellem Leeren und Neuwählen das
     * Zurücksetzen vor dem Füllen fertig ist. */
    let laufend = Promise.resolve();

    function wechseln(auswahlfeld, vorher) {
        const wert = auswahlfeld.value;
        laufend = laufend.then(async function () {
            if (vorher) {
                const [alt, leer] = await Promise.all([
                    stammdaten(auswahlfeld, vorher),
                    stammdaten(auswahlfeld, ''),
                ]);
                zuruecksetzen(alt, leer);
            }
            if (wert) {
                fuellen(await stammdaten(auswahlfeld, wert));
            }
        }).catch(function (fehler) {
            /* Ausgabe in der Konsole, ohne Dialog, damit der Benutzer
             * weiterarbeiten kann; das Speichern trägt die Werte nach.
             * Regression: Ein leerer catch verbarg einen Fehler. */
            console.error('Stammdaten nicht uebernommen:', fehler);
        });
    }

    zuordnungsfelder.each(function () {
        /* Autocomplete-Felder haben die Klasse von Djangos Widget. Bei ihnen
         * und bei Feldern mit Suche wird change auch beim Laden ausgelöst
         * (Regel 1 oben), bei einem gewöhnlichen <select> nicht. */
        const ereignis = ($(this).hasClass('admin-autocomplete')
                          || this.hasAttribute('data-suche'))
            ? 'select2:select select2:clear'
            : 'change';
        let vorher = this.value;
        $(this).on(ereignis, function (ereignisdaten) {
            /* Ohne originalEvent per jQuery ausgelöst, siehe Regel 1. */
            if (ereignis === 'change' && !ereignisdaten.originalEvent) {
                return;
            }
            if (this.value !== vorher) {
                wechseln(this, vorher);
                vorher = this.value;
            }
        });
        $(this).on('change', sperren);
    });
    sperren();
});
