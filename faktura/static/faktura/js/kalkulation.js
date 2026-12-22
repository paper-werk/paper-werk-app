/* Kalkulation: Rechenansätze in Menge und Preis, Beträge während der Eingabe,
 * Übernahme aus dem Katalog.
 *
 * Gerechnet wird auf dem Server (KalkulationAdminBasis.ansicht_rechnen) mit
 * denselben Formularen und Regeln wie beim Sichern; gespeichert wird dabei
 * nichts. Verworfen: Parser und Rundung ein zweites Mal in JavaScript.
 *
 * Ein Feld mit data-ansatz zeigt das Ergebnis, beim Bearbeiten die Rechnung
 * aus dem Hidden Input "<name>_ansatz". Gesendet werden beide; welcher Text
 * gilt, entscheidet KalkulationszeileForm._ansatz. Ohne dieses Skript bleibt
 * die Maske benutzbar, die Beträge erscheinen dann nach dem Sichern.
 */
'use strict';

(function () {
    const seite = document.querySelector('[data-kalkulation]');
    const formular = document.querySelector('form.warn-unsaved-form');
    if (!seite || !formular || !formular.querySelector('[data-ansatz]')) {
        return;
    }

    /* Felder, deren Änderung keinen Betrag ändert. */
    const OHNE_BETRAG = /-(bezeichnung|bemerkung|katalog|reihenfolge)$/;
    let laufend = null;

    function feld(name) {
        return formular.elements.namedItem(name);
    }

    function ansatzfeld(eingabe) {
        return feld(eingabe.name + '_ansatz');
    }

    /* ── Rechnen ─────────────────────────────────────────────────────── */

    /* Eine neue Anfrage bricht die laufende ab, damit keine ältere Antwort
     * eine jüngere überschreibt. */
    function rechnen(uebernehmen) {
        if (laufend) {
            laufend.abort();
        }
        const abbruch = new AbortController();
        laufend = abbruch;
        const daten = new FormData(formular);
        if (uebernehmen) {
            daten.set('_uebernehmen', uebernehmen);
        }
        return fetch(seite.dataset.rechnen, {
            method: 'POST',
            body: daten,
            credentials: 'same-origin',
            signal: abbruch.signal,
        }).then(function (antwort) {
            if (!antwort.ok) {
                throw new Error('Status ' + antwort.status);
            }
            return antwort.json();
        }).then(function (daten) {
            laufend = null;
            anzeigen(daten);
        }).catch(function (fehler) {
            if (fehler.name === 'AbortError') {
                return;
            }
            laufend = null;
            console.error('Kalkulation nicht gerechnet:', fehler);
            veraltet(true);
            hinweis('Beträge nicht aktuell. Sichern rechnet neu.');
        });
    }

    function veraltet(ist) {
        document.querySelectorAll('[data-wert], td.field-betrag .readonly')
            .forEach(function (stelle) {
                stelle.classList.toggle('pw-veraltet', ist);
            });
    }

    function hinweis(text) {
        const stelle = document.querySelector('[data-rechenhinweis]');
        if (stelle) {
            stelle.textContent = text;
            stelle.hidden = !text;
        }
    }

    function anzeigen(daten) {
        veraltet(false);
        formular.querySelectorAll('tbody.form-group').forEach(function (gruppe) {
            const menge = gruppe.querySelector('[data-ansatz][name$="-menge"]');
            if (!menge || menge.name.includes('__prefix__')) {
                return;
            }
            zeileAnzeigen(gruppe, menge.name.replace(/-menge$/, ''),
                daten.zeilen[menge.name.replace(/-menge$/, '')] || {});
        });
        ['menge', 'zuschlag_material', 'zuschlag_lohn',
            'zuschlag_fremdleistung'].forEach(function (name) {
            if (feld(name)) {
                fehlerZeigen(feld(name), (daten.fehler || {})[name]);
            }
        });

        const werte = daten.werte || {};
        document.querySelectorAll('[data-wert]').forEach(function (stelle) {
            const wert = werte[stelle.dataset.wert];
            stelle.textContent = wert === undefined ? '-' : wert;
        });
        const fehlend = daten.unvollstaendig;
        const abweichung = document.querySelector('[data-abweichung]');
        if (abweichung) {
            /* Ohne die fehlenden Zeilen ist die Abweichung ohne Aussage. */
            abweichung.hidden = !werte.abweichung || fehlend > 0;
        }
        hinweis(!fehlend ? '' : fehlend === 1
            ? '1 Zeile unvollständig, nicht in der Summe'
            : fehlend + ' Zeilen unvollständig, nicht in der Summe');
    }

    function zeileAnzeigen(gruppe, prefix, zeile) {
        if (zeile.katalog) {
            ausKatalog(prefix, zeile.katalog);
        }
        const fehler = zeile.fehler || {};
        ['menge', 'preis'].forEach(function (name) {
            const eingabe = feld(prefix + '-' + name);
            fehlerZeigen(eingabe, fehler[name]);
            /* Das Feld, in dem gerade getippt wird, bleibt unverändert. */
            if (zeile[name] === undefined || eingabe === document.activeElement) {
                return;
            }
            eingabe.value = zeile[name];
            ansatzfeld(eingabe).value = zeile[name + '_ansatz'];
            kennzeichnen(eingabe);
        });
        const betrag = gruppe.querySelector('td.field-betrag .readonly');
        if (betrag) {
            betrag.textContent = zeile.betrag || '-';
        }
    }

    function fehlerZeigen(eingabe, text) {
        const zelle = eingabe.parentElement;
        /* Die Meldung vom letzten Sichern (tabular_field.html) ist überholt,
         * sobald das Feld einen Inhalt hat. */
        if (eingabe.value.trim()) {
            (eingabe.closest('td') || zelle)
                .querySelectorAll('div.text-red-600')
                .forEach(function (alte) { alte.remove(); });
        }
        let meldung = zelle.querySelector('.pw-feldfehler');
        if (!text) {
            if (meldung) {
                meldung.remove();
                eingabe.removeAttribute('aria-invalid');
            }
            return;
        }
        if (!meldung) {
            meldung = document.createElement('div');
            meldung.className = 'pw-feldfehler';
            zelle.appendChild(meldung);
        }
        meldung.textContent = text;
        eingabe.setAttribute('aria-invalid', 'true');
    }

    /* ── Rechenansatz im Feld ────────────────────────────────────────── */

    /* Strich unter dem Ergebnis und die Rechnung als Tooltip. */
    function kennzeichnen(eingabe) {
        const ansatz = ansatzfeld(eingabe).value;
        eingabe.classList.toggle('pw-mit-ansatz', Boolean(ansatz));
        eingabe.title = ansatz;
    }

    formular.addEventListener('focusin', function (ereignis) {
        const eingabe = ereignis.target;
        if (!eingabe.matches('[data-ansatz]')) {
            return;
        }
        eingabe.dataset.ergebnis = eingabe.value;
        if (ansatzfeld(eingabe).value) {
            eingabe.value = ansatzfeld(eingabe).value;
        }
        eingabe.dataset.text = eingabe.value;
    });

    formular.addEventListener('focusout', function (ereignis) {
        const eingabe = ereignis.target;
        if (!eingabe.matches('[data-ansatz]')) {
            return;
        }
        if (eingabe.value === eingabe.dataset.text) {
            eingabe.value = eingabe.dataset.ergebnis;
            return;
        }
        /* Der alte Ansatz gilt nicht mehr; eine Rechnung im Feld liest der
         * Server aus dem Feld selbst. */
        ansatzfeld(eingabe).value = '';
        /* Nach dem Fokuswechsel, damit activeElement das neue Feld ist. */
        window.setTimeout(rechnen, 0);
    });

    /* Enter rechnet und geht zum nächsten Feld. Ohne diese Behandlung
     * schickte es das Formular ab. */
    formular.addEventListener('keydown', function (ereignis) {
        const eingabe = ereignis.target;
        if (ereignis.key !== 'Enter' || !eingabe.matches('input:not([type="submit"])')
                || !(eingabe.closest('tbody.form-group') || eingabe.closest('fieldset'))) {
            return;
        }
        ereignis.preventDefault();
        const felder = Array.from(formular.querySelectorAll(
            'input:not([type="hidden"]):not([type="checkbox"]), select'))
            .filter(function (f) { return f.offsetParent !== null; });
        const naechstes = felder[felder.indexOf(eingabe) + 1];
        if (naechstes) {
            naechstes.focus();
        } else {
            eingabe.blur();
        }
    });

    /* ── Übrige Felder ───────────────────────────────────────────────── */

    formular.addEventListener('change', function (ereignis) {
        const eingabe = ereignis.target;
        if (eingabe.matches('[data-vorlage]')) {
            /* Die Vorlage füllt beim Sichern die leere Kalkulation. */
            const bleiben = document.createElement('input');
            bleiben.type = 'hidden';
            bleiben.name = '_continue';
            bleiben.value = '1';
            formular.appendChild(bleiben);
            formular.requestSubmit();
            return;
        }
        if (!eingabe.name || eingabe.matches('[data-ansatz]')
                || OHNE_BETRAG.test(eingabe.name)) {
            return;
        }
        if (eingabe.name.startsWith('zuschlag_')) {
            zuschlagAnzeigen(eingabe);
        }
        rechnen();
    });

    /* Der Zuschlag des Abschnitts als Platzhalter der leeren Felder seiner
     * Zeilen, auch in der Vorlage für neue Zeilen. */
    function zuschlagAnzeigen(eingabe) {
        const abschnitt = eingabe.name.replace('zuschlag_', '');
        formular.querySelectorAll('[name^="' + abschnitt + '-"][name$="-zuschlag"]')
            .forEach(function (ziel) {
                ziel.placeholder = eingabe.value.replace('.', ',');
            });
        document.querySelectorAll('template').forEach(function (vorlage) {
            vorlage.content.querySelectorAll(
                '[name^="' + abschnitt + '-"][name$="-zuschlag"]')
                .forEach(function (ziel) {
                    ziel.placeholder = eingabe.value.replace('.', ',');
                });
        });
    }

    document.addEventListener('formset:added', function () {
        ['material', 'lohn', 'fremdleistung'].forEach(function (abschnitt) {
            zuschlagAnzeigen(feld('zuschlag_' + abschnitt));
        });
    });
    document.addEventListener('formset:removed', function () { rechnen(); });

    const mengeKnopf = seite.querySelector('[data-menge-uebernehmen]');
    if (mengeKnopf) {
        mengeKnopf.addEventListener('click', function () {
            feld('menge').value = mengeKnopf.dataset.mengeUebernehmen;
            mengeKnopf.closest('[data-menge-hinweis]').remove();
            rechnen();
        });
    }

    /* ── Katalog ─────────────────────────────────────────────────────── */

    /* jQuery, weil Select2 sein change darüber auslöst. */
    django.jQuery(formular).on('change', 'select[data-katalog-suche]', function () {
        const prefix = this.name.replace(/-katalog$/, '');
        if (!this.value) {
            return;
        }
        rechnen(prefix).then(function () {
            const menge = feld(prefix + '-menge');
            if (menge && !menge.value) {
                menge.focus();
            }
        });
    });

    function ausKatalog(prefix, werte) {
        const einheit = feld(prefix + '-einheit');
        /* Eine abgewählte Einheit des Katalogs fehlt in der Auswahl. */
        if (werte.einheit && !Array.from(einheit.options).some(
            function (o) { return o.value === werte.einheit; })) {
            einheit.add(new Option(werte.einheit_anzeige, werte.einheit));
        }
        ['bezeichnung', 'einheit', 'preis', 'preis_ansatz', 'zuschlag']
            .forEach(function (name) {
                feld(prefix + '-' + name).value = werte[name];
            });
    }

    /* ── Beim Laden ──────────────────────────────────────────────────── */

    ['material', 'lohn', 'fremdleistung'].forEach(function (abschnitt) {
        zuschlagAnzeigen(feld('zuschlag_' + abschnitt));
    });
    formular.querySelectorAll('[data-ansatz]').forEach(function (eingabe) {
        if (!eingabe.name.includes('__prefix__')) {
            kennzeichnen(eingabe);
        }
    });
    /* Nach einem Fehler beim Sichern stehen die Beträge des Servers noch auf
     * dem gespeicherten Stand. */
    if (document.querySelector('.errornote, td.errors')) {
        rechnen();
    }
})();
