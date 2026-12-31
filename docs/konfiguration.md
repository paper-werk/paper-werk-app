# Konfiguration

Referenz aller Umgebungsvariablen, die Paper-Werk liest. Die Variablen des
Stacks (Ports, Container, Paperless-ngx, Sicherung) beschreibt das Repo
`paper-werk`.

## Grundlagen

Die Settings liegen in `paperwerk/settings/`: `base.py` für alle Modi,
`dev.py` für die Entwicklung (Vorgabe von `manage.py` und pytest), `prod.py`
für den Betrieb (Vorgabe im Dockerfile). Gewählt wird mit
`DJANGO_SETTINGS_MODULE`.

Gelesen wird mit django-environ aus der Umgebung des Prozesses und aus der
Datei `.env` im Projektverzeichnis; ein Wert aus der Umgebung hat Vorrang.
Im Stack setzt Docker Compose die Umgebung aus `.env.app`. Vorlage zum
Kopieren ist `.env.example`.

Schreibweisen:

- Wahrheitswerte: `True` oder `False`; django-environ nimmt auch `1`, `yes`,
  `on`.
- Listen: durch Komma getrennt, ohne Leerzeichen, etwa
  `localhost,127.0.0.1`.
- Ein `$` im Wert wird von Docker Compose auch in `env_file`-Dateien als
  Variable gedeutet und entfernt. Schlüssel und Passwörter deshalb ohne `$`
  erzeugen.

Variablen ohne Vorgabe in der Spalte „Vorgabe“ sind Pflicht; fehlt eine,
startet die Anwendung nicht. „nur prod“ heißt, dass nur `prod.py` die
Variable liest.

## Django und Sicherheit

| Variable | Vorgabe | Wirkung |
| --- | --- | --- |
| `DJANGO_SECRET_KEY` | | Schlüssel für kryptografische Signaturen von Django, etwa der Links zum Zurücksetzen von Passwörtern. Für jede Installation neu erzeugen, Befehl in `.env.example`. |
| `DJANGO_ALLOWED_HOSTS` | `localhost,127.0.0.1` | Hostnamen, unter denen die Anwendung antwortet (Liste). |
| `DATABASE_URL` | | PostgreSQL, etwa `postgres://paperwerk:geheim@db:5432/paperwerk`. |
| `DJANGO_MEDIA_ROOT` | `media/` im Projekt | Ablage der erzeugten PDFs. Im Container `/app/media`. Teilen sich Container und `runserver` eine Datenbank, muss es derselbe Ordner sein, weil die Datenbank relative Pfade speichert. |
| `DJANGO_CSRF_TRUSTED_ORIGINS` | leer | nur prod. Origins, denen bei POST vertraut wird, etwa `https://paper-werk.example.de` (Liste). Fehlt die Adresse, scheitert jedes Speichern mit „CSRF verification failed“. |
| `DJANGO_COOKIE_SECURE` | `True` | nur prod. Session- und CSRF-Cookie nur über HTTPS. Ohne TLS `False`, sonst ist keine Anmeldung möglich. |
| `DJANGO_SSL_REDIRECT` | `False` | nur prod. Leitet HTTP auf HTTPS um. `True` ohne erreichbares HTTPS erzeugt eine Redirect-Schleife. |
| `DJANGO_HSTS_SEKUNDEN` | `0` | nur prod. Dauer des HSTS-Headers; `0` sendet keinen. Ein Browser hält sich an einen gesendeten Wert bis zu dessen Ablauf, deshalb zuerst mit `3600` prüfen. |
| `DJANGO_HINTER_PROXY` | `False` | Ein Reverse Proxy (Caddy aus `compose.https.yml`) steht vor der Anwendung. Nur dann gelten `X-Forwarded-Proto` und `X-Forwarded-For`, für HTTPS-Erkennung, Anmeldesperre und API-Drosselung. |
| `DJANGO_EINFACHE_PASSWOERTER` | `False` | Leert die Passwortregeln, für Test- und Vorführinstallationen. `manage.py check --deploy` warnt ohne `DEBUG` (`paperwerk.W001`). In der Entwicklung sind die Regeln ohnehin aus. |
| `GTK_BIN_DIR` | leer | Nur unter Windows: Verzeichnis der GTK3-Runtime für WeasyPrint, etwa `C:\Program Files\GTK3-Runtime Win64\bin`. |

## Anmeldung und API

| Variable | Vorgabe | Wirkung |
| --- | --- | --- |
| `DJANGO_ANMELDUNG_VERSUCHE` | `5` | Fehlversuche je Benutzername und IP-Adresse bis zur Sperre. |
| `DJANGO_ANMELDUNG_SPERRMINUTEN` | `15` | Dauer der Sperre. Aufheben unter Verwaltung > Anmeldesperren oder mit `manage.py axes_reset_username <name>`. |
| `DJANGO_API_RATE` | `600/min` | Requests je Benutzer an die API. |
| `DJANGO_API_FEHLVERSUCHE` | `10/min` | Requests mit ungültigem Token je IP-Adresse. |

Single Sign-on per OIDC, etwa mit Microsoft Entra ID, ist aktiv, sobald
`SSO_CLIENT_ID` gesetzt ist. Die Anmeldung mit Benutzername und Passwort
bleibt daneben bestehen. Beim Anbieter wird als Redirect-URI
`<adresse-der-app>/accounts/oidc/<SSO_PROVIDER_ID>/login/callback/`
registriert.

| Variable | Vorgabe | Wirkung |
| --- | --- | --- |
| `SSO_CLIENT_ID` | leer | Client-ID der App-Registrierung. |
| `SSO_SECRET` | leer | Client-Secret. |
| `SSO_SERVER_URL` | leer | Discovery-URL, bei Entra `https://login.microsoftonline.com/<tenant-id>/v2.0/.well-known/openid-configuration`. |
| `SSO_PROVIDER_ID` | `entra` | Kennung in der Redirect-URI. |
| `SSO_NAME` | `Microsoft` | Beschriftung des Knopfs „Anmelden mit …“. |
| `SSO_HTTP_PROTOKOLL` | `https` | Protokoll der Redirect-URI. Ohne TLS `http`, sonst passt sie nicht zur Registrierung. |

Rollen und Gruppen: `core/gruppen.py`.

## Name und Logo

Name und Logo der Oberfläche (`core/marke.py`). PDFs, E-Rechnungen und Mails
tragen die Firma aus den Stammdaten und sind nicht betroffen.

Ohne Angaben zeigt der Kopf der Seitenleiste das Paper-Werk-Logo. Sobald
Name, Icon oder Symbol gesetzt sind, ersetzen sie das Logo; ein nicht
gesetzter Teil entfällt. Ein eigenes Logo mit Schriftzug wird als Icon ohne
Namen eingetragen.

| Variable | Vorgabe | Wirkung |
| --- | --- | --- |
| `PAPER_WERK_MARKE_NAME` | leer | Name in Seitenleiste, Browsertab und Anmeldeseite. Leer steht in Browsertab und Anmeldeseite „Paper-Werk“. |
| `PAPER_WERK_MARKE_SYMBOL` | leer | Material Symbol als Icon, solange `PAPER_WERK_MARKE_LOGO` leer ist. |
| `PAPER_WERK_MARKE_LOGO` | leer | Icon, 38 Pixel hoch. Pfad relativ zu `DJANGO_MEDIA_ROOT`, etwa `marke/logo.svg`. Fehlt die Datei, warnt `manage.py check` (`paperwerk.W002`). |
| `PAPER_WERK_MARKE_LOGO_DUNKEL` | leer | Icon für den Dunkelmodus; leer gilt `PAPER_WERK_MARKE_LOGO`. |
| `PAPER_WERK_MARKE_FAVICON` | leer | Favicon, Pfad wie beim Icon. Leer gilt das Paper-Werk-Zeichen. |
| `PAPER_WERK_MARKE_WEBSEITE` | `https://www.paper-werk.de` | Ziel von „Webseite anzeigen“ im Benutzermenü; leer blendet den Eintrag aus. |

## Archiv

Kopie jedes festgeschriebenen PDFs in einem Dokumentensystem
(`faktura/archiv/`). Maßgeblich bleibt `DJANGO_MEDIA_ROOT`.

| Variable | Vorgabe | Wirkung |
| --- | --- | --- |
| `ARCHIV_SYSTEM` | leer | `paperless`, `nextcloud` oder leer. Leer mit `PAPERLESS_ARCHIVIERUNG=True` bedeutet `paperless`, sonst wird nicht archiviert. Ein anderer Wert führt beim Archivieren zu einem Fehler. |

### Nextcloud

| Variable | Vorgabe | Wirkung |
| --- | --- | --- |
| `NEXTCLOUD_URL` | leer | Adresse aus Sicht der App, ohne `/remote.php`, etwa `http://nextcloud`. |
| `NEXTCLOUD_ANSICHT_URL` | `NEXTCLOUD_URL` | Adresse aus Sicht des Browsers für den Link `/f/<id>`. |
| `NEXTCLOUD_BENUTZER` | leer | Dienstkonto, in dessen Dateien abgelegt wird. |
| `NEXTCLOUD_PASSWORT` | leer | App-Passwort des Dienstkontos (Nextcloud: Persönliche Einstellungen > Sicherheit), nicht das Anmeldepasswort. |
| `NEXTCLOUD_PFAD` | `Paper-Werk/{jahr}/{dokumenttyp}/{titel}` | Pfadvorlage für Ordner und Dateiname, siehe [nextcloud-pfad.md](nextcloud-pfad.md). |
| `NEXTCLOUD_PFAD_ANGEBOT` | leer | Vorlage für Angebote; leer gilt `NEXTCLOUD_PFAD`. |
| `NEXTCLOUD_PFAD_AUFTRAGSBESTAETIGUNG` | leer | Vorlage für Auftragsbestätigungen. |
| `NEXTCLOUD_PFAD_LIEFERSCHEIN` | leer | Vorlage für Lieferscheine. |
| `NEXTCLOUD_PFAD_REGIEBERICHT` | leer | Vorlage für Regieberichte. |
| `NEXTCLOUD_PFAD_RECHNUNG` | leer | Vorlage für Rechnungen, Stornorechnungen, Rechnungskorrekturen und Mahnungen. |
| `NEXTCLOUD_PFAD_ARBEITSZEITNACHWEIS` | leer | Vorlage für Monatslisten der Arbeitszeit. |
| `NEXTCLOUD_TIMEOUT` | `20` | Timeout je WebDAV-Request in Sekunden. |

### Paperless-ngx

| Variable | Vorgabe | Wirkung |
| --- | --- | --- |
| `PAPERLESS_ARCHIVIERUNG` | `False` | Archivierung in Paperless ohne `ARCHIV_SYSTEM`. Aus als Vorgabe, damit eine Kopie der Datenbank keine Dokumente hochlädt. |
| `PAPERLESS_URL` | leer | Adresse aus Sicht der App: im Stack `http://paperless:8000`, bei `runserver` der veröffentlichte Port. |
| `PAPERLESS_ANSICHT_URL` | `PAPERLESS_URL` | Adresse aus Sicht des Browsers für den Link zum Dokument. Im Container setzen, weil `paperless:8000` nur im Compose-Netz gilt. |
| `PAPERLESS_TOKEN` | leer | API-Token eines Paperless-Benutzers (`manage.py drf_create_token <benutzer>` im Paperless-Container). |
| `PAPERLESS_TIMEOUT` | `10` | Timeout je Request in Sekunden. |
| `PAPERLESS_WARTEN_BEIM_FESTSCHREIBEN` | `False` | Festschreiben wartet auf die Dokumentnummer. Aus: Die Nummer setzt `manage.py belege_archivieren`, der dann regelmäßig laufen muss. Gilt nur für Belege; für Dokumente von Lieferanten läuft `manage.py eingang_archivieren`. |
| `PAPERLESS_WARTEZEIT` | `15` | Höchste Wartezeit auf die Dokumentnummer in Sekunden. |
| `PAPERLESS_SPEICHERPFAD` | `Buchführung` | Name des Speicherpfads in Paperless für Belege; leer setzt keinen. |

## Postausgang

Versand von Belegen per SMTP. Ohne `EMAIL_HOST` schreibt Django jede Mail in
die Konsole bzw. das Log des Containers.

| Variable | Vorgabe | Wirkung |
| --- | --- | --- |
| `EMAIL_HOST` | leer | SMTP-Server. |
| `EMAIL_PORT` | `587` | Port. |
| `EMAIL_HOST_USER` | leer | Benutzername. |
| `EMAIL_HOST_PASSWORD` | leer | Passwort. |
| `EMAIL_USE_TLS` | `True` | STARTTLS. |
| `EMAIL_TIMEOUT` | `20` | Timeout in Sekunden. |
| `DEFAULT_FROM_EMAIL` | leer | Absender; leer die Adresse aus den Firmenstammdaten. |
| `FAKTURA_VERSAND_KOPIE` | `True` | Blindkopie jeder Mail an die Firmenadresse aus den Stammdaten. |
| `EMAIL_ECHT_SENDEN` | `False` | Nur `dev.py`: In der Entwicklung geht Post auch mit `EMAIL_HOST` in die Konsole, außer dieser Schalter ist gesetzt. |

Eigene Postausgänge für Angebote (`ANGEBOT_`) und Rechnungen (`RECHNUNG_`,
auch Storno, Korrektur und Mahnung), etwa wenn die Adressen bei
verschiedenen Anbietern liegen. Jeder ist ein vollständiger SMTP-Zugang mit
denselben Vorgaben wie oben und gilt, sobald sein `…_EMAIL_HOST` gesetzt ist;
sonst gilt der Zugang oben. Zuordnung der Belegarten:
`faktura.services.versand.POSTAUSGANG`.

| Variable | Vorgabe | Wirkung |
| --- | --- | --- |
| `ANGEBOT_EMAIL_HOST` | leer | SMTP-Server für Angebote. |
| `ANGEBOT_EMAIL_PORT` | `587` | |
| `ANGEBOT_EMAIL_HOST_USER` | leer | |
| `ANGEBOT_EMAIL_HOST_PASSWORD` | leer | |
| `ANGEBOT_EMAIL_USE_TLS` | `True` | |
| `ANGEBOT_EMAIL_TIMEOUT` | `20` | |
| `ANGEBOT_EMAIL_FROM` | `ANGEBOT_EMAIL_HOST_USER` | Absender. |
| `RECHNUNG_EMAIL_HOST` | leer | SMTP-Server für Rechnungen. |
| `RECHNUNG_EMAIL_PORT` | `587` | |
| `RECHNUNG_EMAIL_HOST_USER` | leer | |
| `RECHNUNG_EMAIL_HOST_PASSWORD` | leer | |
| `RECHNUNG_EMAIL_USE_TLS` | `True` | |
| `RECHNUNG_EMAIL_TIMEOUT` | `20` | |
| `RECHNUNG_EMAIL_FROM` | `RECHNUNG_EMAIL_HOST_USER` | Absender. |

## E-Rechnung

Dokumentart (BT-3) im XML je Rechnungsart. Möglich sind etwa `386`
(Vorauszahlungsrechnung) oder `875`, `876`, `877` (Teil-, Teilschluss- und
Schlussrechnung im Bau). Storno und Korrektur erhalten immer `381`. Siehe
[e-rechnung.md](e-rechnung.md).

| Variable | Vorgabe | Wirkung |
| --- | --- | --- |
| `ERECHNUNG_TYPCODE_RECHNUNG` | `380` | Rechnung ohne besondere Art. |
| `ERECHNUNG_TYPCODE_ABSCHLAG` | `380` | Abschlagsrechnung. |
| `ERECHNUNG_TYPCODE_TEILSCHLUSS` | `380` | Teilschlussrechnung. |
| `ERECHNUNG_TYPCODE_SCHLUSS` | `380` | Schlussrechnung. |

## Installation

| Variable | Vorgabe | Wirkung |
| --- | --- | --- |
| `PAPERWERK_ZUSATZAPPS` | leer | Django-Apps außerhalb dieses Repos (Liste), eingehängt unter `/opt/paperwerk-zusatz`. Sie registrieren sich über `core/erweiterungen.py`. |
| `PAPERWERK_OHNE_APPS` | leer | Weggelassene Apps (Liste). Erlaubt ist nur `auswertung`; ein anderer Eintrag verhindert den Start. |
| `PAPERWERK_ANPASSUNG` | `/opt/paperwerk-anpassung` | Anpassungsordner der Installation; Templates unter `<Ordner>/templates` ersetzen gleichnamige der Anwendung. Siehe [anpassung.md](anpassung.md). |
| `FAKTURA_DEMODATEN_ERLAUBT` | `False` | Erlaubt das Einspielen von Demodaten mit `DEBUG=False`. Demodaten verbrauchen Nummern aus den lückenlosen Nummernkreisen; auf einer Installation mit echten Daten aus lassen. |
| `PAPER_WERK_HOSTNAME` | leer | Hostname der Installation, gesetzt von `compose.https.yml`. |
| `PAPER_WERK_TLS_MODE` | leer | Herkunft des Zertifikats, gesetzt von `compose.https.yml`. Mit `datei` zeigt die Startseite Verwaltern den nahenden Ablauf (`core/zertifikat.py`). |
| `ZERTIFIKAT_PRUEFADRESSE` | `caddy` | Host, bei dem die App das Zertifikat abfragt. |
| `PAPER_WERK_URL` | `https://<PAPER_WERK_HOSTNAME>` | Öffentliche Adresse für absolute Links in Webhooks ([webhooks.md](webhooks.md)); ohne sie und ohne Hostname enthalten die Ereignisse nur Pfade. |

## Tests

`core/tests/test_konfiguration.py` führt die Settings aus, protokolliert
jeden gelesenen Variablennamen und vergleicht die Menge mit den Tabellen
dieser Seite. Eine neue Variable braucht deshalb eine Zeile hier, eine
entfernte Variable verliert ihre Zeile.
