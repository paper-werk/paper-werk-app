// Terminal der Zeiterfassung: Uhr, Rückkehr zu den Kacheln, PIN-Tasten und
// Pause. Die gebuchte Uhrzeit setzt der Server; die Uhr hier ist Anzeige.
(function () {
  'use strict';

  var start = document.body.dataset.start;

  function uhr() {
    var jetzt = new Date();
    var text = String(jetzt.getHours()).padStart(2, '0') + ':' +
      String(jetzt.getMinutes()).padStart(2, '0');
    document.querySelectorAll('[data-uhr]').forEach(function (el) {
      el.textContent = text;
    });
  }
  uhr();
  setInterval(uhr, 5000);

  // Bestätigung nach dem Buchen ausblenden.
  document.querySelectorAll('[data-ausblenden]').forEach(function (el) {
    setTimeout(function () { el.classList.add('weg'); }, 4000);
    setTimeout(function () { el.remove(); }, 4700);
  });

  // Seite einer Person: nach Sekunden ohne Eingabe zurück zu den Kacheln,
  // damit die nächste Person nicht unter fremdem Namen bucht.
  var rueckkehr = parseInt(document.body.dataset.rueckkehr || '0', 10);
  if (rueckkehr) {
    var timer;
    var neu = function () {
      clearTimeout(timer);
      timer = setTimeout(function () { location.href = start; }, rueckkehr * 1000);
    };
    ['pointerdown', 'keydown'].forEach(function (art) {
      document.addEventListener(art, neu);
    });
    neu();
  } else {
    // Kacheln: jede Minute neu laden, damit Buchungen von anderen Geräten
    // erscheinen; nicht, solange eine Bestätigung steht.
    setInterval(function () {
      if (!document.querySelector('[data-ausblenden]')) { location.reload(); }
    }, 60000);
  }

  var formular = document.querySelector('[data-buchen]');
  if (!formular) { return; }
  var knopf = formular.querySelector('button[type=submit]');

  // Pause in Viertelstunden.
  var wert = formular.querySelector('[data-pause-wert]');
  var anzeige = formular.querySelector('[data-pause-anzeige]');
  formular.querySelectorAll('[data-pause]').forEach(function (b) {
    b.addEventListener('click', function () {
      var minuten = Math.max(0, parseInt(wert.value, 10) + parseInt(b.dataset.pause, 10));
      wert.value = minuten;
      anzeige.textContent = minuten + ' Min.';
    });
  });

  // PIN über Tasten; der Knopf wird ab vier Ziffern frei.
  var pin = formular.querySelector('[data-pin-wert]');
  if (pin) {
    var punkte = formular.querySelector('[data-pin-anzeige]');
    var zeigen = function () {
      punkte.textContent = pin.value ? '•'.repeat(pin.value.length) : 'PIN eingeben';
      punkte.classList.toggle('voll', !!pin.value);
      knopf.disabled = pin.value.length < 4;
    };
    formular.querySelectorAll('[data-ziffer]').forEach(function (b) {
      b.addEventListener('click', function () {
        if (b.dataset.ziffer === 'loeschen') {
          pin.value = pin.value.slice(0, -1);
        } else if (pin.value.length < 6) {
          pin.value += b.dataset.ziffer;
        }
        zeigen();
      });
    });
    zeigen();
  }

  // Doppeltes Tippen sendet nur einmal.
  formular.addEventListener('submit', function () {
    setTimeout(function () { knopf.disabled = true; }, 0);
  });
})();
