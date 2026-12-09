# Survey Monitor für SAMON und TMONA

Dieses Repository erstellt einen kompakten Befragungsüberblick pro Skigebiet oder Betrieb als deutsche E-Mail. Der Bericht zeigt Antwortzahlen und Befragungsquellen für den aktuellen Zeitraum und den Vorjahreszeitraum sowie die Entwicklung seit Saisonbeginn.

**Ohne Modusflag werden berechtigte E-Mails sofort über Amazon SES verschickt.** Für Tests ausdrücklich `--dry-run` verwenden. Mit `--manual-check-ui` werden die Mails zuerst zur Freigabe in einer internen Weboberfläche bereitgestellt.

| Aufruf | Verhalten |
| --- | --- |
| `python -m survey_monitor` | Berichte erstellen und berechtigte Mails direkt senden |
| `python -m survey_monitor --dry-run` | Nur HTML, Text, JSON und Logs erzeugen; kein Versand |
| `python -m survey_monitor --manual-check-ui` | Berichte zur manuellen Prüfung bereitstellen; Versand erst nach Auswahl und Klick |
| `python -m survey_monitor --serve-review-ui` | Dauerhafte Weboberfläche starten; keine Datenbankabfrage |

`--send` bleibt als ausdrücklicher Alias für den Direktversand verfügbar. Die vier Modusflags schließen sich gegenseitig aus. `--demo` verwendet immer Beispieldaten und versendet niemals echte Mails.

## Schnellstart für einen Test

Im Ordner dieses Repositorys ausführen; benötigt wird Python ab Version 3.11:

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -e ".[test]"
```

Die neun direkten Laufzeitabhängigkeiten stehen zentral in `pyproject.toml`: SQLAlchemy, psycopg2-binary und pandas für den vorhandenen Datenbankhelfer, python-dotenv für Umgebungsvariablen, Jinja2 für die Mails, tzdata für Zeitzonen, boto3 für Amazon SES sowie Flask und Waitress für die Webfreigabe. Weitere benötigte Unterabhängigkeiten installiert pip automatisch. `pytest` wird nur über die optionale Testinstallation `.[test]` hinzugefügt. Unter Linux heißt der Python-Pfad `.venv/bin/python`.

Für den normalen Betrieb genügt alternativ:

```powershell
.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Die `requirements.txt` verweist auf das lokale Projekt und verwendet dadurch dieselben Abhängigkeiten wie `pyproject.toml` und Docker. Installation aus dem Repositoryordner ausführen. Pakete künftig in `pyproject.toml` pflegen; kein vollständiges `pip freeze` aus einer gemeinsam genutzten Arbeitsumgebung in die `requirements.txt` übernehmen.

### Die vier häufigsten Aufrufe

**1. Webfreigabe mit Beispieldaten:**

```powershell
.venv\Scripts\python.exe -m survey_monitor --demo --manual-check-ui
```

Erstellt synthetische Berichte und eine Freigabeliste. Ohne laufenden UI-Dienst öffnet der Befehl einen Webdienst unter `http://127.0.0.1:8080`; die Adresse im Browser aufrufen. Es gibt **keinen Datenbankzugriff und niemals einen echten Versand**, auch wenn Empfänger und SES-Zugangsdaten konfiguriert sind und der Sendebutton gedrückt wird. Existiert eine Empfängerliste, verwendet die Demo deren IDs und Namen; andernfalls werden Demo-Einheiten angelegt.

**2. Webfreigabe mit echten Daten:**

```powershell
.venv\Scripts\python.exe -m survey_monitor --manual-check-ui
```

Lädt echte Antworten für die konfigurierten aktiven IDs und bereitet die Mails zur Prüfung vor. **Das Starten dieses Befehls versendet keine Mails, selbst bei vollständig eingerichteter SES-Konfiguration.** Erst Auswahl und Klick im UI erlauben den Versand. Ein leeres `email`-Feld kann direkt unter „Empfänger“ ergänzt werden; danach wird die Zeile auswählbar. Fehlen SES-Region oder SES-Absender, wird ein Versandversuch vor dem Senden mit einem Konfigurationsfehler abgebrochen; die Liste bleibt zur Freigabe offen. Gültige Adressänderungen werden dabei bereits gespeichert.

IDs müssen vorhanden sein: Eine fehlende oder vollständig leere Empfängerliste ohne aktive virtuelle Einheiten führt zu einer Fehlermeldung. Für einen UI-Test ohne Empfängeradresse kann eine ID direkt angegeben werden, beispielsweise `--pipeline samon_winter --unit-id 262552 --manual-check-ui`. Wird die Empfängeradresse später ergänzt, den Berichtslauf neu ausführen, damit die neue Adresse in die gespeicherte Freigabeliste übernommen wird.

**3. Dateivorschau mit echten Daten:**

```powershell
.venv\Scripts\python.exe -m survey_monitor --dry-run
```

Lädt echte Antworten und speichert HTML- und Textmails unter `output/mails/`, Auswertungen unter `output/reports/` sowie Logs unter `output/logs/`. Startet keine Weboberfläche und versendet **keine E-Mails**. Für Demo-Dateien ohne Datenbankzugriff kann zusätzlich `--demo` angegeben werden.

**4. Direktversand mit echten Daten:**

```powershell
.venv\Scripts\python.exe -m survey_monitor
```

Lädt echte Antworten, erstellt die Berichte und sendet berechtigte Mails **sofort ohne Freigabeseite**. Dafür sind Empfänger und eine gültige SES-Konfiguration erforderlich. Mindestens eine Antwort im aktuellen oder Vorjahreszeitraum sowie die Prüfung auf bereits erfolgten Versand gelten weiterhin. Fehlt eine Empfängeradresse bei einem berechtigten Bericht, wird die gemeinsame Versandphase vor SES abgebrochen. `--send` ist ein Alias für diesen Modus.

**Ein leerer AWS-Access-Key ist kein Dry Run:** SES kann auch Zugangsdaten aus Umgebungsvariablen, AWS-Profilen oder IAM-Rollen verwenden. Für einen garantiert versandfreien Test `--demo` oder `--dry-run` verwenden.

### Einzelne IDs testen

Ein echter Datenbanktest für genau eine SAMON_WINTER-ID:

```powershell
.venv\Scripts\python.exe -m survey_monitor --pipeline samon_winter --unit-id 262552 --dry-run
```

Für TMONA entsprechend:

```powershell
.venv\Scripts\python.exe -m survey_monitor --pipeline tmona --unit-id 20258177 --dry-run
```

Die Beispiel-ID durch die gewünschte ID ersetzen. Für solche Einzeltests ist keine Empfängeradresse notwendig. Mehrere IDs derselben Pipeline können mit wiederholtem `--unit-id` angegeben werden. Für einen Test mit echten Daten `--demo` weglassen.

Die HTML-Dateien liegen anschließend hier:

```text
output/mails/samon_winter/262552_<von>_<bis>.html
output/mails/tmona/20258177_<von>_<bis>.html
```

Diese Dateien können direkt im Browser geöffnet werden. Daneben liegt eine Textversion. Unter `output/reports/` werden die berechneten Kennzahlen als JSON gespeichert. Dort stehen auch `send_eligible` und gegebenenfalls `skip_reason`, also ob der Bericht für den Versand infrage kommt. Es werden keine individuellen Antworten oder Empfängeradressen in diese JSON-Berichte geschrieben. Vorhandene Vorschauen derselben ID und desselben Zeitraums werden ersetzt.

## Mails im Browser prüfen und freigeben

Zum ersten Ausprobieren mit Beispieldaten:

```powershell
.venv\Scripts\python.exe -m survey_monitor --demo --manual-check-ui --output output/review-demo
```

Der Befehl erstellt die Liste und startet die Oberfläche unter **http://127.0.0.1:8080**. Das Terminal bleibt für den Webdienst geöffnet. Mit `Strg+C` wird der Dienst beendet; die Freigabeliste bleibt gespeichert. Bei diesem Demoaufruf funktioniert die Auswahl einschließlich Abschluss, es wird aber keine echte E-Mail versendet. Für echte Daten `--demo` weglassen und die Empfängerliste konfigurieren. Demo und echten Betrieb mit getrennten Ausgabeordnern beziehungsweise Warteschlangen betreiben.

Die Tabelle enthält pro Empfänger Pipeline, ID, Name und E-Mail. Die Spalten **Aktuell / Vorjahreszeitraum** und **Saison bis jetzt** zeigen Antwortzahlen und Veränderungen. Über **Vorschau** lässt sich die vollständige fertige Mail in einem neuen Tab ansehen. Auch virtuelle Einheiten erscheinen als eine Zeile mit allen Quell-IDs.

### Empfängeradressen in der Mailfreigabe ändern

Unter **„Empfänger“** ist die E-Mail-Adresse direkt bearbeitbar. Auch eine fehlende Adresse kann hier ergänzt werden; bei einer gültigen Eingabe wird das Auswahlfeld für den Versand freigegeben. Bereits versendete oder unklare Zustellungen bleiben durch das Versandprotokoll gesperrt.

Beim Klick auf **„Mails senden & Liste abschließen“** werden zuerst alle Adressänderungen geprüft und gespeichert. Einzelne Einheiten aktualisieren die passende Zeile in `config/recipients.csv`; virtuelle Einheiten ihre gemeinsame Adresse in `config/virtual_units.json`. Bei eigenen Dateipfaden, etwa über `--recipients`, wird die ursprüngliche Datei des Berichtslaufs verwendet. Der anschließende Versand verwendet die bearbeitete Adresse. Name, Begrüßung, Aktivierungsstatus, Quell-IDs und andere Einträge bleiben erhalten. Für einen Bericht, der über `--unit-id` ohne CSV-Zeile erzeugt wurde, wird bei einer Adressänderung eine neue Zeile angelegt.

**Auch Änderungen an nicht ausgewählten Zeilen werden gespeichert.** Versendet werden ausschließlich die ausgewählten Berichte. Sollen nur Adressen gespeichert werden, alle Auswahlfelder leer lassen und **„Adressen speichern & ohne Versand abschließen“** drücken. Damit wird die aktuelle Freigabeliste ebenfalls abgeschlossen und geleert.

Für einzelne Einheiten mehrere Empfänger mit Semikolon trennen, beispielsweise `team@example.com;office@example.com`. Virtuelle Einheiten verwenden weiterhin genau eine gemeinsame Adresse. Ungültige Adressen oder fehlende Adressen bei ausgewählten Berichten verhindern das Speichern und den Versand. Bei einem Schreibfehler im Konfigurationsordner startet ebenfalls kein Versand. Wurde dieselbe Adresse inzwischen außerhalb dieser Liste geändert, wird sie nicht still überschrieben; in diesem Fall die Berichte neu erzeugen.

**Ohne gültige SES-Konfiguration werden gültige Adressänderungen trotzdem gespeichert, aber keine Mails versendet.** Die Freigabeliste bleibt offen. Das spätere Eintragen von SES-Zugangsdaten löst keinen Versand aus: Die Mails müssen erneut ausdrücklich freigegeben werden. Im **Demo-Modus** ändern bearbeitete Adressen nur den Demo-Stapel; echte CSV-/JSON-Empfängerdateien werden nicht verändert und es werden keine Mails versendet.

„Adressen speichern & ohne Versand abschließen“ benötigt keinen AWS-Zugang. Eine HTTP-403-Meldung betrifft die Netzwerk-/Formularprüfung und entsteht vor dem Speichern, etwa bei einem veralteten Formularschlüssel oder einer ungültigen Formularherkunft. Nach einem UI-Update den Webdienst neu starten und die Browserseite vollständig neu laden (`Strg+F5`), bevor Adressen erneut bearbeitet werden. Dateiberechtigungsfehler werden ausdrücklich mit einem Hinweis auf die Schreibrechte des Konfigurationsordners angezeigt.

1. Mails über die Vorschau prüfen.
2. Gewünschte Zeilen ankreuzen. Anfangs ist **keine Zeile ausgewählt**. Die Liste lässt sich nach Pipeline filtern und durch Klick auf die jeweilige Spaltenüberschrift nach Pipeline oder prozentualer Änderung zum Vorjahr oder zur Vorsaison sortieren. „Sichtbare geeignete auswählen“ markiert die angezeigten versendbaren Berichte mit Daten. Bereits markierte Berichte bleiben beim Filtern ausgewählt.
3. **Mails senden & Liste abschließen** drücken. Nur die ausgewählten Empfänger werden an SES übergeben.

**Nicht ausgewählte Zeilen werden beim Abschluss verworfen.** Mit „Ohne Versand abschließen“ kann die gesamte Liste verworfen werden. Danach ist die Oberfläche leer, bis der nächste Berichtslauf eine neue Liste einstellt. Die Seite prüft alle zehn Sekunden auf eine neue Liste.

Rot bedeutet: weder aktuell noch im Vorjahr Antworten. Solche Berichte bleiben sichtbar und können **trotzdem ausdrücklich angekreuzt und gesendet** werden; die Ausnahme steht im Versandlog. Fehlende Empfänger lassen sich im Adressfeld ergänzen. Bereits gesendete oder unklare Zustellungen bleiben gesperrt. Eine bewusste Wiederholung muss bei der Erstellung mit `--manual-check-ui --resend` angefordert werden; aktive `sending`-Einträge bleiben gesperrt.

### Dauerhafter Dienst und wiederkehrende Berichtsläufe

Auf einem Server den Webdienst unabhängig vom Cronjob betreiben. Ohne Docker beispielsweise in einem Dienstprozess:

```powershell
.venv\Scripts\python.exe -m survey_monitor --serve-review-ui
```

Die wiederkehrenden Jobs starten dann nur:

```powershell
.venv\Scripts\python.exe -m survey_monitor --manual-check-ui
```

Der Job erkennt einen laufenden Dienst mit derselben Warteschlange und beendet sich nach dem Bereitstellen der Daten. Gibt es keinen Dienst und ist `service_url` leer, startet er selbst die Oberfläche im Vordergrund. Für Cron daher den Dienst vorab starten. Ist eine feste `service_url` konfiguriert und der Dienst nicht erreichbar, bleibt die Liste gespeichert; der Job meldet einen Fehler und startet keinen Ersatzdienst.

Cronjob und UI müssen denselben Konfigurations- und Ausgabeordner verwenden. Standardmäßig liegt die dauerhafte Warteschlange unter `output/state/review_queue.sqlite3`. `paths.review_queue` oder `--review-queue` kann den Pfad ändern. Die Datenbank enthält die fertigen Mails und Empfänger, jedoch keine SES-Zugangsdaten. Der angezeigte Mailinhalt wird bei Freigabe aus diesem gespeicherten Stand versendet, auch wenn eine HTML-Ausgabedatei später geändert wurde. Bei älteren Freigabelisten werden Vorschau und Versand aus den gespeicherten Antwortzahlen und Befragungsquellen mit der aktuellen Vorlage erstellt. Fehlende Saisonwerte erscheinen als Strich. Ein neuer Berichtslauf mit `--manual-check-ui` lädt auch die Saisonwerte. Empfängeradressen können vor dem Versand ausdrücklich im UI bearbeitet werden und werden dort ebenfalls gespeichert. SES-Einstellungen werden vor der Freigabe erneut aus der Konfiguration gelesen.

**Ein neuer Lauf ersetzt eine noch nicht freigegebene Liste vollständig.** Es gibt eine gemeinsame Liste für alle Pipelines und Zeiträume. Gewünschte Empfänger deshalb zusammen bereitstellen. Alte offene Browserformulare können danach nichts mehr versenden. Bereits laufende Sendungen werden nicht ersetzt. Doppelklicks und erneute Formularübermittlungen lösen keinen zweiten Versand desselben Stapels aus.

Die Warteschlange und das Versandprotokoll liegen auf einem persistenten lokalen Datenträger. Nach einem abgebrochenen Versand gibt es **keine automatische Wiederholung**. Bleibt ein Stapel in „Versand läuft“, zuerst die Logs und SES-Ereignisse prüfen, dann einen neuen Berichtslauf erzeugen. Bereits angenommene Mails bleiben durch das Versandprotokoll gesperrt; unklare `sending`-Einträge wie im Abschnitt zum Versandprotokoll behandeln.

### Zugriff im lokalen Netzwerk

In `config/settings.toml`:

```toml
[review_ui]
host = "0.0.0.0"                  # LAN und VPN: auf allen IPv4-Schnittstellen lauschen
port = 8080
service_url = ""                  # bei getrennten Prozessen optional http://192.168.1.20:8080
username = "reviewer"
password = ""                     # lokalen Login aktivieren: Passwort setzen
allowed_hosts = ["localhost", "review-ui"] # internen DNS-Namen hier ergänzen
allowed_networks = ["127.0.0.0/8", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "::1/128", "fc00::/7", "fe80::/10"]
```

Mit `host = "0.0.0.0"` ist derselbe Dienst über die privaten IPv4-Adressen des Rechners im LAN und im VPN erreichbar. Im Browser **`http://<private LAN- oder VPN-IP>:8080`** öffnen; `0.0.0.0` ist eine Bindeadresse, keine Adresse zum Teilen. `127.0.0.1` funktioniert ausschließlich auf dem Rechner selbst. Die öffentliche IP einer „What is my IP“-Seite gehört häufig zum Router oder VPN-Ausgang und ist dafür ungeeignet. Die tatsächlichen Adapteradressen zeigt unter Windows `ipconfig` an. Nur eine einzelne Schnittstelle freigeben: `host` stattdessen auf deren private IP setzen. Nach Änderungen den UI-Dienst neu starten.

Interne DNS-Namen müssen zusätzlich in `allowed_hosts` stehen. `allowed_networks` kann eingeschränkt werden; dabei auch Loopback und gegebenenfalls das interne Docker-Subnetz für die Croncontainer berücksichtigen. Öffentliche Gegenstellen werden weiterhin abgelehnt, auch bei der Bindung an alle Schnittstellen. Die tatsächliche Gegenstelle wird geprüft, weitergeleitete Proxy-Header werden nicht vertraut. Ein gesetztes UI-Passwort gilt auch für Kollegen im Netzwerk: Sie können nach Anmeldung dieselben Vorschauen, Auswahlfelder und Sendebuttons verwenden. Bei leerem Passwort können alle zugelassenen Netzwerkclients die Freigabe bedienen.

Die Betriebssystem-Firewall muss eingehendes TCP auf Port 8080 für das eigene LAN/VPN erlauben. Falls VPN-Teilnehmer sich gegenseitig nicht erreichen können, muss das VPN-Routing beziehungsweise die Client-zu-Client-Regel dies zusätzlich erlauben. Eine Verbindung zum VPN allein garantiert diese Erreichbarkeit nicht. Der Dienst verwendet [Waitress](https://flask.palletsprojects.com/en/stable/deploying/waitress/) und lädt keine externen Webfonts oder CDN-Dateien. Inria Serif und Lato werden verwendet, wenn lokal installiert, sonst passende Ersatzschriften.

Keine Portweiterleitung ins Internet einrichten. In Docker wird die Bindung an die Host-IP über `.env` gesteuert, siehe unten. Ein optionales Passwort schützt die Freigabe zusätzlich; HTTP-Basic über HTTP ist für ein vertrauenswürdiges internes Netz gedacht. Bei Transportverschlüsselung einen intern erreichbaren TLS-Dienst und passende Netzwerkregeln verwenden.

### Windows-Firewall: eingehende Verbindungen erlauben

Auf dem **Rechner, auf dem der Webdienst läuft**, PowerShell über das Startmenü **als Administrator** öffnen. Für den Standardport 8080 einmalig folgende Regel anlegen:

```powershell
New-NetFirewallRule -Name "SurveyMonitorReviewUI8080" `
  -DisplayName "Survey Monitor - LAN und VPN" `
  -Direction Inbound -Action Allow -Protocol TCP -LocalPort 8080 `
  -RemoteAddress "10.0.0.0/8","172.16.0.0/12","192.168.0.0/16" `
  -Profile Any
```

Die Regel erlaubt eingehendes TCP auf Port 8080 aus den privaten IPv4-Netzen, die auch in `allowed_networks` stehen. Damit sind sowohl Firmenadressen wie `10.0.0.143` als auch private LAN-/VPN-Adressen berücksichtigt. Eine Regel ausschließlich für `192.168.x.x` würde einen Firmenclient mit `10.x.x.x` nicht zulassen. Für einen einzelnen Kollegen kann bei `-RemoteAddress` stattdessen seine konkrete IP stehen; für ein engeres Firmennetz dessen tatsächlichen Netzbereich verwenden. `-Profile Any` berücksichtigt auch WLAN-/VPN-Schnittstellen, die Windows als öffentliches Netzwerkprofil einstuft; die Quelladressen bleiben auf die angegebenen privaten Netze beschränkt.

Bei einem anderen UI-Port `-LocalPort` und den Regelnamen entsprechend anpassen. Eine Meldung „Zugriff verweigert“ bedeutet, dass Administratorrechte oder eine Freigabe durch die IT fehlen. Ein bereits vorhandener Regelname kann nicht nochmals angelegt werden. Die hier angelegte Regel und ihre Quelladressen lassen sich prüfen mit:

```powershell
Get-NetFirewallRule -Name "SurveyMonitorReviewUI8080"
Get-NetFirewallRule -Name "SurveyMonitorReviewUI8080" | Get-NetFirewallAddressFilter
```

Die Firewallfreigabe ersetzt weder den UI-Login noch die Prüfung von `allowed_networks`. Details zum Befehl: [Microsoft – New-NetFirewallRule](https://learn.microsoft.com/en-us/powershell/module/netsecurity/new-netfirewallrule).

**Verbindung vom Rechner des Kollegen aus prüfen:** Zuerst mit `ipconfig` die aktuelle private VPN-/LAN-IP des Hosts ermitteln. Beispiel für einen Host mit der VPN-IP `192.168.210.3`:

```powershell
Test-NetConnection 192.168.210.3 -Port 8080
```

Danach `http://192.168.210.3:8080/` im Browser des Kollegen öffnen. `http://127.0.0.1:8080/` zeigt auf seinen eigenen Rechner und ist für den Zugriff auf den Host ungeeignet.

| Ergebnis | Bedeutung und nächster Schritt |
| --- | --- |
| `TcpTestSucceeded: False` oder Zeitüberschreitung | Verbindung erreicht den Webdienst nicht: laufenden Dienst, IP, Windows-Firewall und VPN-/Firmenrouting prüfen lassen |
| HTTP 403 | Die angezeigte Begründung prüfen: Bei Netzwerk-/Hostfehlern Quell-IP in `allowed_networks` bzw. DNS-Name in `allowed_hosts` prüfen; bei Formularfehlern die aktuelle Liste vollständig neu laden und erneut prüfen |
| Loginfenster bzw. HTTP 401 | Webdienst wurde erreicht; mit den konfigurierten UI-Zugangsdaten anmelden |

Ein Firmenrechner im `10.x`-Netz benötigt gegebenenfalls eine Route zum VPN-Client. Bleibt der TCP-Test trotz laufendem Dienst und passender Windows-Freigabe erfolglos, muss die IT Verbindungen vom Firmennetz zur VPN-IP des Hosts auf TCP 8080 prüfen. Änderungen an `allowed_networks` beheben eine fehlende Route nicht. Bei `10.0.0.143` ist die Anwendung mit dem Standardbereich `10.0.0.0/8` bereits passend konfiguriert.

Die oben angelegte Firewallregel bei Bedarf wieder deaktivieren oder aktivieren, jeweils in einer administrativen PowerShell:

```powershell
Disable-NetFirewallRule -Name "SurveyMonitorReviewUI8080"
```

```powershell
Enable-NetFirewallRule -Name "SurveyMonitorReviewUI8080"
```

### Webdienst beenden und wieder starten

**Der Webdienst hat keinen automatischen Abschaltzeitpunkt.** Nach dem Mailversand wird nur die Freigabeliste geleert. Das Schließen des Browserfensters beendet den Webdienst ebenfalls nicht. Vor dem Beenden einen laufenden Versand abschließen lassen; nach einem Abbruch Versandlogs und SES-Ereignisse prüfen.

**Im Terminal gestartet, auch im integrierten VS-Code-Terminal:** Entscheidend ist, welcher Prozess in diesem Terminal noch läuft. Das Verhalten hängt nicht davon ab, ob PowerShell separat oder innerhalb von VS Code geöffnet wurde.

| Aufruf / Situation | Verhalten | So wird die Seite beendet |
| --- | --- | --- |
| `--serve-review-ui` | Der Webdienst läuft im Vordergrund; die Eingabeaufforderung kehrt währenddessen nicht zurück | In genau diesem Terminal **Strg+C** drücken |
| `--manual-check-ui`, noch kein Webdienst vorhanden | Erst Berichte erstellen, danach selbst den Webdienst im Vordergrund starten | Nach dem Serverstart in genau diesem Terminal **Strg+C** drücken |
| `--manual-check-ui`, Webdienst läuft bereits | Nur neue Berichte bereitstellen; der Berichtslauf endet und die Eingabeaufforderung kehrt zurück | Den separat laufenden Webdienst beenden, etwa in dessen ursprünglichem Terminal, über seine Prozess-ID oder mit Docker Compose |

**Wenn der Befehl schon fertig ist, kann Strg+C in diesem Terminal den bestehenden Webdienst nicht mehr beenden.** Eine Meldung wie `Manual review ready at ...; batch producer finished.` zeigt, dass der Berichtslauf einen bereits laufenden Dienst verwendet hat. Dieser kann aus einem anderen Terminal, einem Hintergrundprozess oder Docker stammen. Auch das Schließen des VS-Code-Terminals mit dem bereits abgeschlossenen Berichtslauf stoppt diesen separaten Dienst nicht.

Damit Strg+C den Webdienst direkt kontrolliert, zuerst einen vorhandenen Dienst wie unten beschrieben beenden und anschließend `--serve-review-ui` im gewünschten VS-Code-Terminal starten. Dieses Terminal bleibt dann dem laufenden Server zugeordnet. Nach dem Beenden ist die Seite für alle Benutzer dieses Dienstes nicht mehr erreichbar.

Erneut starten, ohne neue Berichte zu laden oder Mails zu versenden:

```powershell
.venv\Scripts\python.exe -m survey_monitor --serve-review-ui
```

**Unter Windows im Hintergrund gestartet:** Wenn kein zugehöriges Terminal verfügbar ist, zunächst den Prozess am UI-Port ermitteln. Bei einem abweichenden Port die `8080` ersetzen; bei fehlenden Rechten PowerShell als Administrator öffnen:

```powershell
Get-NetTCPConnection -LocalPort 8080 -State Listen |
  Select-Object LocalAddress,LocalPort,OwningProcess
```

Die `OwningProcess`-ID des Webdienstes eingeben und den zugehörigen Prozess prüfen. Mehrere Listener-Zeilen können zum selben Prozess gehören:

```powershell
[int]$reviewUiProcessId = Read-Host "OwningProcess-ID des Survey-Monitor-Webdienstes"
Get-Process -Id $reviewUiProcessId | Select-Object Id,ProcessName,Path
```

Wenn diese ID zum Survey-Monitor-Webdienst gehört, genau diesen Prozess beenden:

```powershell
Stop-Process -Id $reviewUiProcessId
```

Dieser Weg beendet den Prozess unmittelbar. Er ist für einen ruhenden Webdienst gedacht; bei laufendem Versand zuerst dessen Abschluss abwarten. Hintergründe zum gezielten Beenden nach Prozess-ID: [Microsoft – Stop-Process](https://learn.microsoft.com/en-us/powershell/module/microsoft.powershell.management/stop-process).

**Mit Docker Compose gestartet:** Im Repositoryordner nur den UI-Dienst stoppen:

```sh
docker compose stop review-ui
```

Den vorhandenen Container wieder starten:

```sh
docker compose start review-ui
```

Nach Änderungen an der Docker-Konfiguration stattdessen `docker compose up -d review-ui` verwenden. `stop` erhält den Container; Details: [Docker Compose stop](https://docs.docker.com/reference/cli/docker/compose/stop/).

Freigabelisten, HTML-Dateien und Versandprotokoll bleiben beim Beenden erhalten. Beim Neustart mit demselben Ausgabeordner steht eine noch offene Freigabeliste wieder bereit. Ein Herunterfahren des Rechners beendet einen lokal gestarteten Python-Webdienst ebenfalls; anschließend muss er neu gestartet werden. Als Systemdienst oder Docker-Dienst eingerichtete Prozesse können je nach Dienstkonfiguration beim Rechnerstart automatisch anlaufen. Das Beenden des Webdienstes entfernt keine Firewallregel; deren Deaktivierung ist oben separat beschrieben.

## Welche Datei wird wofür bearbeitet?

| Datei | Hier eintragen |
| --- | --- |
| `config/settings.toml` | Zeitraum, Fenstergröße, SES-Region, Absender, AWS-Zugangsdaten und Webfreigabe |
| `config/recipients.csv` | Einzelne SAMON- oder TMONA-ID mit Name und Empfängeradresse |
| `config/virtual_units.json` | Mehrere Quell-IDs, die gemeinsam genau einen Bericht und eine E-Mail erhalten |
| `config/mappings.json` | Quellenbezeichnungen und Codes für fehlende Quellen |
| `.env` | Datenbankzugang; optional AWS-Umgebungsvariablen |

Die lokale `settings.toml`, Empfängerliste, virtuelle Einheiten, `.env` und `output/` werden durch `.gitignore` von Git ausgeschlossen. Die Beispiele enthalten keine echten Kundenadressen. Eine vorhandene Konfiguration, `.env` oder Empfängerliste beim Einrichten nicht überschreiben.

## Datenbankzugang einrichten

Falls noch keine `.env` vorhanden ist, `.env.example` nach `.env` kopieren. Anschließend die echten Datenbankwerte eintragen:

```dotenv
DB_WRITER_HOST=mein-postgres-server
DB_WRITER_PORT=5432
DB_WRITER_NAME_ZA=zeitauswahl
DB_WRITER_USER=mein-benutzer
DB_WRITER_PASSWORD=mein-passwort
DB_WRITER_SSLMODE=require
PGCONNECT_TIMEOUT=15
```

Standardmäßig wird der vorhandene Helfer `get_connection_to_insert(db="zeitauswahl")` aus `load_data.py` verwendet. Trotz seines Namens laufen die Reporting-Abfragen in einer ausdrücklich lesenden PostgreSQL-Transaktion. Die Anwendung ändert keine Datenbankobjekte. Die nötigen Views müssen für den verwendeten Benutzer lesbar sein; ein eventuell notwendiges VPN muss erreichbar sein.

Alternativ lässt sich in `[database]` der Konfiguration `connection = "reader"` setzen. Dann wird der vorhandene Reader mit `DB_READER_URL` beziehungsweise `DATABASE_URL` verwendet.

Pro Pipeline werden alle ausgewählten Quell-IDs und Vergleichszeiträume mit einer gemeinsamen Datenabfrage geladen. Python gruppiert die Daten nach IDs und berechnet die Berichte. Auch virtuelle Einheiten verwenden diese gemeinsamen Abfragen.

## Einzelne IDs und Empfänger in recipients.csv

Die dauerhafte Liste liegt in `config/recipients.csv`. Wenn die Datei fehlt, `config/recipients.example.csv` als Vorlage verwenden. Die erste Zeile muss die Spaltennamen enthalten:

```csv
pipeline,unit_id,name,greeting,email,enabled
samon_winter,262552,Mein Skigebiet,"Liebes Team des Skigebiets,",kunde@example.com,true
tmona,20258177,Mein Betrieb,"Liebes Team des Betriebs,",betrieb@example.com,true
```

| Spalte | Bedeutung |
| --- | --- |
| `pipeline` | `samon_winter`, `samon_sommer` oder `tmona`, kleingeschrieben |
| `unit_id` | `ku0.parentid` für SAMON oder `gasbet.unitid` für TMONA |
| `name` | Name des Skigebiets/Betriebs für Betreff und Überschrift; optional |
| `greeting` | Begrüßung; optional. Text mit Komma in Anführungszeichen setzen |
| `email` | Empfängeradresse; für den Dry Run darf sie leer bleiben |
| `enabled` | `true` aktiviert die Zeile, `false` überspringt sie |

Die Datei ist eine **kommagetrennte CSV in UTF-8**. Werden mehrere Empfänger für denselben Einzelbericht benötigt, können sie in `email` mit Semikolon getrennt werden. Pro Pipeline und ID darf es nur eine aktivierte Zeile geben. Name und Begrüßung sind optional; mindestens die Spalten `pipeline`, `unit_id` und `email` sind erforderlich.

Alle konfigurierten Einzel- und virtuellen Einheiten als Vorschau erzeugen:

```powershell
.venv\Scripts\python.exe -m survey_monitor --dry-run
```

Die Auswahl steht unter `[report]` in `pipeline`, zum Beispiel `pipeline = ["samon_winter", "tmona"]`. Die Liste filtert sowohl Einzel- als auch virtuelle Einheiten. `--pipeline samon_winter`, `--pipeline samon_sommer` oder `--pipeline tmona` überschreibt die Auswahl für einen Lauf. `--pipeline all` und der bisherige Alias `both` wählen alle registrierten Pipelines. SAMON_SOMMER nutzt dieselbe Datenabfrage wie SAMON_WINTER. Ein anderer CSV-Pfad ist mit `--recipients pfad/zur/datei.csv` möglich.

## Mehrere IDs zu einem Resort zusammenfassen

Für virtuelle Einheiten gibt es `config/virtual_units.json`. Ohne Gruppen lautet der Inhalt:

```json
{"virtual_units": []}
```

Beispiel: SAMON_WINTER-IDs **123, 124 und 125** gehören zu einem Resort und sollen nur gemeinsam angeschrieben werden:

```json
{
  "virtual_units": [
    {
      "id": "resort-123-125",
      "pipeline": "samon_winter",
      "unit_ids": [123, 124, 125],
      "name": "Unser gemeinsames Skigebiet",
      "greeting": "Liebes Team,",
      "email": "resort@example.com",
      "enabled": true
    }
  ]
}
```

`id` ist eine selbst gewählte, eindeutige Kennung aus Buchstaben, Zahlen, Bindestrichen oder Unterstrichen. `unit_ids` enthält die echten Datenbank-IDs als Zahlen. Alle Mitglieder einer Gruppe gehören derselben Pipeline an. Für eine TMONA-Gruppe einfach `pipeline` entsprechend setzen. Jede aktive Gruppe enthält mindestens zwei unterschiedliche Quell-IDs und genau eine Empfängeradresse; diese Adresse darf beim Dry Run zunächst leer sein.

Die Antworten aller Mitglieder werden zusammengeführt. Daraus werden gemeinsame Antwortzahlen und Anteile je Befragungsquelle berechnet.

Aktive Gruppen ersetzen beim Gesamtlauf vorhandene Einzelzeilen ihrer Mitglieder in `recipients.csv`. Dadurch entstehen für 123, 124 und 125 keine drei zusätzlichen E-Mails. Eine Quell-ID darf innerhalb derselben Pipeline nur einer aktiven Gruppe angehören. Mit `enabled: false` wird die Gruppe deaktiviert; vorhandene Einzelzeilen greifen dann wieder.

Nur diese Gruppe testen:

```powershell
.venv\Scripts\python.exe -m survey_monitor --pipeline samon_winter --virtual-unit resort-123-125 --dry-run
```

Die gemeinsame Vorschau heißt zum Beispiel:

```text
output/mails/samon_winter/virtual_resort-123-125_2026-11-02_2026-11-08.html
```

Im JSON-Bericht stehen die beteiligten IDs unter `source_unit_ids`. Eine Vorlage liegt in `config/virtual_units.example.json`; deren Beispielgruppe ist absichtlich deaktiviert.

## Zeitraum und Fenstergröße einstellen

Die Einstellungen stehen in `config/settings.toml`:

```toml
[window]
period = "week"
size_days = 7
end_date = ""
end_date_inclusive = false
week_start = "monday"
rolling = false
year_alignment = "auto"
```

### Standard: letzte abgeschlossene Woche

Bei leerem `end_date`, `period = "week"` und `week_start = "monday"` wird die letzte abgeschlossene Montag–Sonntag-Woche verwendet. Beispiel für einen Lauf am **11.11.2026**:

| Vergleich | Enthaltene Tage |
| --- | --- |
| Aktueller Berichtszeitraum | 02.11.–08.11.2026 |
| Vorperiode | 26.10.–01.11.2026 |
| Vorjahr bei `auto` | 03.11.–09.11.2025, genau 52 Wochen zurück |

Die Anwendung verwendet das heutige Datum in `report.timezone`, standardmäßig `Europe/Vienna`. Einmalig lässt es sich mit `--as-of 11.11.2026` vorgeben.

`week_start = "sunday"` oder `"Sonntag"` ändert die Wochen auf Sonntag–Samstag. Auch andere englische oder deutsche Wochentagsnamen sind möglich. `size_days` ist die Fensterlänge: beispielsweise 14 Tage, die bei automatischer Wochenauswahl an der letzten erreichten Wochengrenze enden. Die Vorperiode hat dann ebenfalls 14 Tage.

### Einen bestimmten historischen Zeitraum auswählen

```toml
[window]
period = "week"
size_days = 7
end_date = "08.01.2026"
end_date_inclusive = false
week_start = "monday"
```

**Das ergibt den 01.01. bis einschließlich 07.01.2026.** Der 08.01. um 00:00 Uhr ist die exklusive Grenze. So sind es genau sieben Tage. Bei einem festen `end_date` wird `week_start` für die Datumsberechnung ignoriert.

| Einstellung bei `end_date = "08.01.2026"` und 7 Tagen | Enthaltene Tage |
| --- | --- |
| `end_date_inclusive = false` | 01.01.–07.01.2026 |
| `end_date_inclusive = true` | 02.01.–08.01.2026 |

Der 01.01. **bis einschließlich** 08.01. wären acht Tage. Wenn genau diese acht Tage gewünscht sind: `size_days = 8` und `end_date_inclusive = true` verwenden. Datumswerte sind als `08.01.2026` oder `2026-01-08` möglich.

Für einen einzelnen Lauf lassen sich die Werte auch ohne Bearbeiten der Datei überschreiben:

```powershell
.venv\Scripts\python.exe -m survey_monitor --window-days 7 --cutoff 08.01.2026 --dry-run
```

Mit `--cutoff-inclusive` wird der Endtag eingeschlossen. Die automatische Ermittlung lässt sich wieder aktivieren, indem `end_date = ""` gesetzt wird. Das ist insbesondere vor dem regelmäßigen Betrieb wichtig, damit ein historisches Datum nicht dauerhaft festgeschrieben bleibt.

### Monat, rollende Tage und freie Datumsbereiche

- `period = "month"`: letzter abgeschlossener Kalendermonat; `size_days` wird dabei nicht verwendet. Verglichen werden der vorherige Monat und derselbe Monat im Vorjahr.
- `period = "days"`: die letzten `size_days` abgeschlossenen Tage bis gestern. Die Wochentagsausrichtung wird nicht verwendet.
- `rolling = true`: bei Woche/Monat endet der Zeitraum gestern statt an der letzten Kalendergrenze. Ein festes `end_date` hat weiterhin Vorrang.
- `year_alignment = "auto"`: bei `week` genau 52 Wochen zurück, bei `month`/`days` entsprechende Kalenderdaten. Mit `"calendar"` oder `"weekday"` lässt sich das überschreiben.

Beispiel für einen Monatsbericht:

```powershell
.venv\Scripts\python.exe -m survey_monitor --period month --dry-run
```

Vollständig freier Bereich, beide CLI-Datumsangaben einschließlich:

```powershell
.venv\Scripts\python.exe -m survey_monitor --period custom --start 01.01.2026 --end 08.01.2026 --dry-run
```

`custom` verwendet diese beiden Datumsangaben und ignoriert ein festes `end_date` aus der Datei. Eine explizite Kombination mit `--cutoff` ist nicht zulässig. Die Vorperiode ist gleich lang. Fehlende Schalttage werden beim Kalendervergleich auf den 28. Februar begrenzt. Monatszeiträume können unterschiedlich viele Tage haben; Quellenzahlen sind Summen, keine auf Tageswerte normierten Werte.

## Amazon SES und Zugangsdaten

Der Versand nutzt die **Amazon SES API v2 über HTTPS**. Region, Absender und die
Anmeldemethode stehen in **`config/settings.toml` unter `[ses]`**. Beim
Einrichten `config/settings.example.toml` nach `config/settings.toml` kopieren,
falls die lokale Datei noch nicht vorhanden ist. Eine vorhandene Datei erhalten.

```toml
[ses]
region = "eu-central-1"             # Beispiel: tatsächliche SES-Region eintragen
sender = "befragung@meine-firma.at"  # verifizierte SES-Absenderadresse
sender_name = "MANOVA"
reply_to = "support@manova.at"      # Standardadresse für Antworten
configuration_set = ""             # optionaler vorhandener SES-Konfigurationssatz
aws_access_key_id = ""             # hier lokal den AWS Access Key eintragen
aws_secret_access_key = "AMAZON_SES_KEY" # Name der Variable in .env
aws_session_token = ""             # nur bei temporären Zugangsdaten
profile_name = ""                  # Alternative zu Zugangsdaten in dieser Datei
timeout_seconds = 30
```

Die Region im Beispiel muss durch die Region des eigenen SES-Kontos ersetzt
werden. SES benötigt eine verifizierte Absenderidentität. Befindet sich das Konto
noch in der SES-Sandbox, müssen auch die Empfänger verifiziert sein; für reguläre
Kundenmails ist der entsprechende Produktionszugang erforderlich.
[Amazon SES – Produktionszugang](https://docs.aws.amazon.com/ses/latest/dg/request-production-access.html).

Die lokale `settings.toml` wird von Git und vom Docker-Build ausgeschlossen.
Docker verwendet beim Bau die leere `settings.example.toml`; im Betrieb wird die
lokale Konfiguration über den `config`-Mount bereitgestellt. Die SES-Einstellungsdatei bleibt in beiden Diensten schreibgeschützt; der UI-Dienst darf Empfängerdateien aktualisieren. Den AWS Secret Access Key als `AMAZON_SES_KEY` in `.env` oder in der Umgebung hinterlegen. Beim lokalen Start kann `--env-file` eine andere Datei angeben.

Als Zugangsdaten werden **AWS API Access Key und Secret Access Key** verwendet.
Die Anmeldung über ein AWS-Profil ist mit `profile_name = "mein-profil"` möglich;
in diesem Fall die drei direkten Zugangsdatenfelder leer lassen. Sind sowohl
Profil als auch direkte Zugangsdaten leer, nutzt Boto3 seine normale AWS-Suche,
etwa Umgebungsvariablen, AWS-Konfigurationsdateien oder eine IAM-Rolle des
Containers. Für ein benanntes Profil müssen die zugehörigen AWS-Dateien auch im
Container verfügbar sein. Details: [Boto3 – Zugangsdaten](https://docs.aws.amazon.com/boto3/latest/guide/credentials.html).

Der verwendete AWS-Benutzer beziehungsweise die Rolle benötigt die Berechtigung
für den SES-Aufruf `ses:SendEmail` zur verwendeten Absenderidentität. Ein optionaler
`configuration_set` muss in der ausgewählten SES-Region bereits existieren.
Alte SMTP-Zugangsdaten oder ein SendGrid-API-Key werden von diesem API-Versand
nicht verwendet. Die Anwendung bestimmt den HTTPS-Endpunkt anhand der Region;
Host, SMTP-Port und TLS-Modus müssen nicht mehr konfiguriert werden.

Die vorhandene HTML-E-Mail wird einschließlich Textalternative und Inline-Logo
als MIME-Nachricht an SES übergeben. Das entspricht dem
[Raw-Format der SES API v2](https://docs.aws.amazon.com/ses/latest/dg/send-email-raw.html).
Bei Annahme werden die SES-`MessageId` im Log und unter `provider_message_id` in
der Ergebnisdatei gespeichert. Damit kann die Nachricht bei Bedarf in den
konfigurierten SES-Ereignissen zugeordnet werden.

Ein Dry Run erzeugt weder einen AWS-Client noch SES-Anfragen oder eine Suche nach
AWS-Zugangsdaten. Die Anwendung lädt weiterhin `.env` für die Datenbank. Die
SES-Konfiguration und der AWS-Zugriff werden erst beim tatsächlichen Versand verwendet: direkt ohne Modusflag beziehungsweise mit `--send`, oder nach dem Klick in der Webfreigabe. Das Bereitstellen und Ansehen der Freigabeliste greift nicht auf AWS zu.

## Wann wird eine E-Mail versendet?

Eine Einheit oder Gruppe wird nur versendet, wenn:

1. der Aufruf ohne Modusflag oder mit `--send` erfolgt,
2. im aktuellen Berichtszeitraum **oder** im entsprechenden Vorjahreszeitraum mindestens eine gültige Antwort vorhanden ist,
3. für diesen Bericht eine Empfängeradresse und passende SES-Einstellungen vorhanden sind,
4. der Bericht für diese ID und diesen Zeitraum nicht bereits erfolgreich versendet wurde.

Für den Versand zählt mindestens eine Antwort im aktuellen Zeitraum oder im Vorjahreszeitraum. Das gilt auch für Berichte mit Antworten in den Saisonfenstern.

In der Webfreigabe entscheidet stattdessen die ausdrückliche Auswahl. Dort darf auch ein roter Bericht ohne Antworten freigegeben werden. Empfänger-, SES- und Duplikatprüfungen gelten weiterhin.

Bei virtuellen Einheiten gilt die Regel für die gemeinsam ausgewerteten Mitgliedseinheiten. Sind aktueller Zeitraum und Vorjahr leer, wird der Versand übersprungen. Sind alle Berichte leer, wird Amazon SES überhaupt nicht eingerichtet. Im Dry Run bleiben auch für solche Einheiten die Vorschauen erhalten; die Logs und JSON-Berichte erklären, dass sie beim Versand übersprungen würden.

Nach Prüfung der Vorschauen tatsächlich senden:

```powershell
.venv\Scripts\python.exe -m survey_monitor --send
```

Die Anwendung bereitet alle ausgewählten Berichte vor, bevor die erste E-Mail verschickt wird. Scheitert eine Datenabfrage, startet die Versandphase nicht. Der Versand startet höchstens fünf SES-Anfragen pro Sekunde. Bei einer E-Mail mit mehreren Empfängern verlängert sich der Abstand zur nächsten Anfrage um 200 ms je zusätzlicher Adresse. Direkter Versand und Webfreigabe teilen dieselbe Drosselung, wenn sie dasselbe Versandprotokoll verwenden.

Bei einer SES-Drosselung oder einem fehlgeschlagenen Verbindungsaufbau versucht der Lauf den Versand bis zu zweimal erneut. Die jeweils übrigen Berichte werden weiter verarbeitet. Eindeutig fehlgeschlagene Sendungen bleiben für einen späteren Lauf desselben Berichtszeitraums wiederholbar. Erfolgreiche Zustellungen bleiben dabei im Versandprotokoll gesperrt.

Ein Versandprotokoll unter `output/state/deliveries.sqlite3` verhindert wiederholte Zustellungen für dieselbe Pipeline, Berichts-ID und denselben Zeitraum. Diese Datei dauerhaft aufbewahren, insbesondere im Containerbetrieb. Bei einer unterbrochenen oder unklar angenommenen SES-Zustellung ist der Status `uncertain`. Nach Prüfung der SES-Ereignisse erlaubt `--resend` einen bewussten erneuten Versuch. Ein aktiver `sending`-Eintrag wird nicht überschrieben. Nach einem Prozessabbruch diesen Eintrag anhand der SES-Ereignisse prüfen und bei Bedarf auf `uncertain` setzen; nicht das gesamte Protokoll löschen. Automatische Wiederholungen des SES-Sendeaufrufs sind im AWS SDK deaktiviert.

Die Winterpipeline heißt durchgehend `samon_winter`. Bestehende Versandprotokolle
aus der früheren Pipelinebezeichnung bleiben wirksam: Im Dry Run werden sie
lesend berücksichtigt; beim Versand werden die Schlüssel auf die Winterkennung
übertragen. Bereits versendete Berichte werden durch die Umbenennung nicht erneut
freigegeben. Die Winterabfrage und ihre Variablen stehen getrennt unter
`survey_monitor/pipelines/samon_winter/`.

Erfolgreiche Dry Runs, erfolgreiche Sendeläufe und regulär übersprungene leere/bereits versendete Berichte liefern Exit-Code 0. Konfigurations-, Datenbank- und Versandfehler liefern einen Fehlercode.

## Nach jedem Lauf sehen, wer eine E-Mail erhalten hat

Am Ende steht in der Konsole eine **VERSANDUEBERSICHT**. Darunter folgt für jede
ausgewählte, aktive Berichtseinheit eine **ERGEBNIS**-Zeile mit Pipeline, ID, Name,
Quell-IDs, Antwortzahlen und einem konkreten Status samt Begründung. Virtuelle
Einheiten erscheinen als gemeinsamer Bericht mit ihren beteiligten Quell-IDs.

Dieselbe Übersicht wird automatisch gespeichert. Pro Lauf entstehen zwei Dateien:

```text
output/logs/<Zeitstempel>_<Kennung>.log    Lesbares Ablaufprotokoll und Versandübersicht
output/logs/<Zeitstempel>_<Kennung>.json   Strukturierte Ergebnisse pro Einheit
```

Jeder Lauf bekommt eigene Dateien, auch wenn derselbe Zeitraum erneut ausgeführt
wird. Die Pfade werden in der Konsole ausgegeben. Die Zeitstempel verwenden die
konfigurierte Zeitzone. Im Docker-Standardbetrieb liegen die Dateien im dauerhaft
eingebundenen `output`-Ordner.

| Status | Bedeutung |
| --- | --- |
| `SENT` | Die E-Mail wurde in diesem Lauf von Amazon SES angenommen |
| `QUEUED_MANUAL_REVIEW` | Mail erstellt und zur Webfreigabe bereitgestellt; noch nicht gesendet |
| `MANUAL_NOT_SELECTED` | Beim Abschluss der Freigabeliste nicht ausgewählt; nicht gesendet |
| `DEMO_NOT_SENT` | Demo-Freigabe verarbeitet; keine echte E-Mail versendet |
| `DRY_RUN_WOULD_SEND` | Daten und Empfänger sind vorhanden; laut Versandprotokoll wäre ein Versand vorgesehen |
| `SKIPPED_NO_DATA` | Keine Antworten im Berichtszeitraum und im Vorjahreszeitraum; keine E-Mail vorgesehen |
| `SKIPPED_INELIGIBLE` | Die Versandbedingung der Pipeline ist nicht erfüllt; der Grund steht im Laufprotokoll |
| `SKIPPED_ALREADY_SENT` | Dieser Bericht wurde laut Versandprotokoll bereits gesendet |
| `DRY_RUN_MISSING_RECIPIENT` | Vorschau vorhanden, aber Empfängeradresse fehlt |
| `DRY_RUN_BLOCKED_CONFIGURATION` | Eine fehlende Empfängeradresse in einem anderen Bericht würde den gemeinsamen Versandlauf verhindern |
| `NOT_SENT_MISSING_RECIPIENT` | Echter Versandlauf vor dem Senden wegen fehlender Empfängeradresse abgebrochen |
| `NOT_SENT_CONFIGURATION` | Keine E-Mail wegen fehlender/ungültiger Amazon SES- oder Empfängerkonfiguration |
| `BLOCKED_PREVIOUS_DELIVERY` / `DRY_RUN_BLOCKED_PREVIOUS_DELIVERY` | Vorheriger Versandstatus ist unklar oder noch in Bearbeitung; manuelle Prüfung erforderlich |
| `FAILED_UNCERTAIN` | Amazon SES-Fehler; eine teilweise Zustellung ist möglich und muss anhand der SES-Ereignisse geprüft werden |
| `FAILED_RETRYABLE` | Amazon SES hat diesen Versuch eindeutig nicht angenommen. Nach Behebung der Ursache kann der Versuch wiederholt werden. |
| `NOT_SENT_RUN_FAILED` | Der Lauf wurde vor der Verarbeitung oder Zustellung dieser Einheit abgebrochen, etwa wegen einer fehlgeschlagenen Datenabfrage |

**Im Dry Run wird immer ausdrücklich protokolliert, dass keine E-Mail verschickt
wurde.** Vorhandene Einträge im Versandprotokoll werden nur lesend geprüft; das
Protokoll wird weder angelegt noch verändert. SES-Einstellungen und die
Erreichbarkeit der SES-API werden im Dry Run nicht geprüft. `SENT` bedeutet
die Annahme durch Amazon SES, keine Bestätigung über die spätere Zustellung im Postfach.

Ein anderer Logordner kann mit `--log-dir output/meine-logs` oder in
`config/settings.toml` unter `[paths]` eingestellt werden:

```toml
logs = ""  # leer = <output>/logs; eigener relativer Pfad bezieht sich auf den Konfigurationsordner
```

Bei Webfreigaben gibt es getrennte Logs für das Bereitstellen (`MANUAL_REVIEW`) und die spätere Auswahl samt Versand (`MANUAL_SEND`, bei Demo `MANUAL_DEMO`). Nach dem Abschluss wird jede Zeile als gesendet, nicht ausgewählt oder mit einem konkreten Fehler protokolliert. Ausgewählte rote Berichte erhalten beim Status `SENT` zusätzlich den Hinweis auf die manuelle Freigabe trotz fehlender Antworten.

## Docker einrichten und nutzen

Voraussetzungen sind eine Docker-Installation mit Compose sowie Netzwerkzugriff des Containers auf die Datenbank und die SES-API über HTTPS. `survey-monitor` erstellt einmalig die Berichte. Der zusätzliche Dienst `review-ui` läuft für die manuelle Freigabe dauerhaft.

Vor dem ersten Lauf:

1. Falls nötig `config/settings.example.toml` nach `config/settings.toml` kopieren; `.env` anhand von `.env.example` ergänzen.
2. IDs und Adressen in `config/recipients.csv` und gegebenenfalls `config/virtual_units.json` eintragen.
3. Zeitfenster und den Abschnitt `[ses]` mit Region, Absender und AWS-Zugangsdaten in `config/settings.toml` prüfen.
4. Den Ordner `output` anlegen.

Unter PowerShell:

```powershell
New-Item -ItemType Directory -Force output
docker compose build
docker compose run --rm survey-monitor --dry-run
```

Ein Demo-Test ohne Datenbankabfrage ist ebenfalls möglich:

```powershell
docker compose run --rm survey-monitor --demo --dry-run
```

Nach Prüfung tatsächlich versenden:

```powershell
docker compose run --rm survey-monitor --send
```

Ein Aufruf von `docker compose run --rm survey-monitor` ohne Modusflag versendet ebenfalls direkt.

### Docker mit manueller Webfreigabe

In `.env` die eigene private Server-IP eintragen, wenn andere Geräte im LAN zugreifen sollen. Standardmäßig ist die Oberfläche nur auf dem Docker-Host erreichbar:

```dotenv
REVIEW_UI_BIND_IP=0.0.0.0
REVIEW_UI_PORT=8080
```

`0.0.0.0` bindet den Port an alle IPv4-Schnittstellen, sodass LAN und VPN denselben Dienst erreichen. Für eine einzelne Schnittstelle stattdessen deren private Server-IP eintragen. Die privaten Quellnetzfilter der Anwendung gelten in beiden Fällen. Optional in `config/settings.toml` unter `[review_ui]` ein Passwort setzen. Danach:

```sh
docker compose build
docker compose up -d review-ui
docker compose run --rm -T survey-monitor --manual-check-ui
```

Anschließend `http://<private Server-IP>:8080` über LAN oder VPN öffnen, beispielsweise `http://192.168.1.20:8080`. Der Croncontainer nutzt intern `http://review-ui:8080`; diese Adresse ist nur für die Kommunikation zwischen den Containern gedacht. Beide Dienste teilen `config` und `output`, deshalb erscheint der neue Stapel sofort im laufenden UI-Dienst. Ohne laufenden Dienst bleibt er gespeichert, und der Cronlauf meldet einen Fehler. Mit `docker compose logs review-ui` lässt sich der Dienst prüfen; `docker compose stop review-ui` beendet ihn. Änderungen an der Portbindung erfordern `docker compose up -d review-ui`; bei Änderungen am Login den Dienst neu starten. SES-Einstellungen werden bei Freigabe neu gelesen.

Bei getrennten Wochen- und Monatsjobs darauf achten, dass der spätere Lauf eine noch offene Liste des früheren ersetzt. Für unabhängig wartende Listen getrennte Ausgabeordner, Dienste und Ports verwenden.

Die Compose-Datei bindet `./config` im Berichtsdienst schreibgeschützt ein. Der **UI-Dienst** erhält einen beschreibbaren Konfigurationsordner für Adressänderungen; `settings.toml` und `mappings.json` sind darin zusätzlich schreibgeschützt eingebunden. Beide Dienste dürfen `./output` beschreiben. Änderungen an Konfigurationsdateien stehen beim nächsten Berichtslauf ohne Image-Neubau zur Verfügung. Die `.env` liefert die Umgebungsvariablen des Containers. Die lokale `settings.toml`, privaten Empfängerlisten und `.env` werden nicht in das Image kopiert.

Nach Änderungen an den einzeln eingebundenen Dateien `settings.toml` oder `mappings.json` den UI-Container mit `docker compose up -d --force-recreate review-ui` neu erstellen. So werden auch Dateien übernommen, die der Editor auf dem Host durch einen neuen Dateistand ersetzt hat. Änderungen an Empfängeradressen aus dem UI werden direkt im gemeinsamen Konfigurationsordner gespeichert.

Auf Linux läuft der Container mit Benutzer-ID **10001**. Der Ausgabeordner muss dafür beschreibbar sein, beispielsweise:

```sh
mkdir -p output
sudo chown -R 10001:10001 output
sudo chown 10001:10001 config
docker compose build
docker compose run --rm survey-monitor --dry-run
```

Der UI-Benutzer benötigt Schreibrechte auf den Konfigurationsordner, damit er Empfängerdateien unter Dateisperre atomar ersetzen kann. Die vorhandenen CSV-/JSON-Dateien müssen für ihn lesbar sein. Bei gesonderten Besitzrechten gegebenenfalls auch `config/recipients.csv` und die vorhandene `config/virtual_units.json` für Benutzer-ID 10001 freigeben. Nach Aktualisierung der Compose-Datei `docker compose up -d --build review-ui` ausführen, damit die neuen Mounts und die Anwendung verwendet werden.

Ein Test mit einer anderen Konfiguration ist mit `--config` möglich. Relative Dateipfade innerhalb einer TOML-Datei beziehen sich auf deren eigenen Ordner; relative Pfade auf der Kommandozeile beziehen sich auf das aktuelle Arbeitsverzeichnis.

```powershell
.venv\Scripts\python.exe -m survey_monitor --config config/settings.toml --dry-run
```

### Täglich, wöchentlich oder monatlich starten

`config/settings.toml` bleibt die Datei für den Wochenlauf und enthält die gemeinsamen Einstellungen, darunter Amazon SES. `config/settings.daily.toml` und `config/settings.monthly.toml` erben diese Einstellungen per `extends` und legen ihr eigenes Berichtsfenster und ihre eigene Pipeline-Liste fest. Der Tageslauf berichtet über gestern, der Monatslauf über den letzten abgeschlossenen Kalendermonat. `pipeline = []` überspringt Datenerhebung und Versand. Sobald eine Pipeline für einen Lauf vorgesehen ist, ihren registrierten Namen in die entsprechende Liste eintragen. Relative Pfade, auch `extends`, beziehen sich auf die TOML-Datei, in der sie stehen.

Für den regelmäßigen Betrieb einen Host-Scheduler nutzen. Beispiel für einen Linux-Cron mit Unterstützung für `CRON_TZ`, jeweils 08:00 Uhr Wien:

```cron
CRON_TZ=Europe/Vienna
0 8 * * * cd /opt/survey-monitor-py && docker compose run --rm -T survey-monitor --config config/settings.daily.toml --send >> output/daily.log 2>&1
0 8 * * 1 cd /opt/survey-monitor-py && docker compose run --rm -T survey-monitor --config config/settings.toml --send >> output/weekly.log 2>&1
0 8 1 * * cd /opt/survey-monitor-py && docker compose run --rm -T survey-monitor --config config/settings.monthly.toml --send >> output/monthly.log 2>&1
```

Für den gewünschten Betrieb **mit vorheriger Prüfung** zuerst `docker compose up -d review-ui` ausführen und im Cron `--manual-check-ui` statt `--send` verwenden, zum Beispiel wöchentlich:

```cron
CRON_TZ=Europe/Vienna
0 8 * * 1 cd /opt/survey-monitor-py && docker compose run --rm -T survey-monitor --period week --manual-check-ui >> output/weekly.log 2>&1
```

Ein neuer Prüflauf ersetzt die offene Freigabeliste in derselben Warteschlange. Wenn Tages-, Wochen- und Monatsläufe gleichzeitig auf Freigabe warten sollen, braucht jede Frequenz eine eigene `paths.review_queue` mit einem passenden UI-Dienst.

Bei anderen Scheduler-Systemen deren Zeitzone entsprechend einstellen. Auf Windows kann die Aufgabenplanung `.venv\Scripts\python.exe` mit `-m survey_monitor --send` ausführen; als Arbeitsverzeichnis den Repositoryordner verwenden. Es werden durch dieses Repository keine Zeitpläne automatisch installiert.

### Vorlage für eine neue Pipeline

[`survey_monitor/pipelines/mock_daily/`](survey_monitor/pipelines/mock_daily/) zeigt die Schnittstelle für alle drei Versandfrequenzen. Die Vorlage enthält synthetische SQL-Daten und ist nicht für den Versand registriert. Die produktiven SAMON- und TMONA-Module verwenden dieselbe Schnittstelle und importieren die gemeinsamen Umfragefunktionen aus [`pipelines/survey.py`](survey_monitor/pipelines/survey.py).

1. Den Ordner unter einem eigenen Namen kopieren und `query.sql` anpassen. `fetch_rows(context)` lädt einmal die Daten für die ausgewählten Quell-IDs und den Berichtszeitraum. Für `--demo` liefert die Funktion Beispieldaten.
2. `process_rows` verarbeitet die Abfrageergebnisse. `build_email` erstellt Betreff, HTML und Klartext. `prepare_reminder(rows, context)` ruft beide Schritte auf und liefert je ausgewähltem Kontakt einen `MailDraft`, auch wenn der Versand ausfällt. `send_eligible` enthält die Versandentscheidung, `skip_reason` den Grund für eine geplante Auslassung. Der gemeinsame Runner übernimmt Vorschauen, Freigabe, Versandprotokoll und SES.
3. Den Namen in [`pipelines/__init__.py`](survey_monitor/pipelines/__init__.py) unter `PIPELINES` registrieren. Anschließend die Empfänger hinterlegen, den Namen in die passende TOML-Liste eintragen und zunächst mit `--dry-run` prüfen.

## Auswertung und Quellenbezeichnungen

Antwortzahlen und Quellenanteile sind ungewichtet und enthalten alle durch die SQL-Filter zugelassenen Antworten. Die Quellentabelle zeigt Anzahl und Anteil für den aktuellen Zeitraum und den Vorjahreszeitraum. **Δ n** zeigt die prozentuale Änderung zum Vorjahr. Positive Änderungen sind grün, negative rot.

**Saison bis jetzt** vergleicht die Antworten seit Saisonbeginn mit demselben Kalenderzeitraum der Vorsaison. Die Saison beginnt am 1. November für SAMON_WINTER und TMONA sowie am 1. Mai für SAMON_SOMMER. Beide Fenster enden am entsprechenden Kalenderdatum des letzten Berichtstags. Die Spalte zeigt die Differenz in Antworten und die prozentuale Veränderung. Bei einer Ausgangsanzahl von null erscheint für die Prozentangabe ein Strich. Der separate Wochenvergleich bleibt standardmäßig um 52 Wochen verschoben.

Die Quellenbezeichnungen werden in `config/mappings.json` getrennt nach Pipeline unter `source` gepflegt. SAMON verwendet die `fit`-Codes. SAMON_SOMMER übernimmt standardmäßig die Zuordnungen von SAMON_WINTER. Quellen unter `labels` erscheinen auch bei null Antworten. Quellen unter `seasonal_labels` erscheinen je Betrieb, sobald es dafür mindestens eine Antwort seit Saisonbeginn oder im entsprechenden Abschnitt der Vorjahressaison gibt. Gleich benannte Quellen werden zusammengezählt, etwa `qr` und `qr_mail`. Mit `missing_values` können weitere Codes der Kategorie „Keine Angabe“ zugeordnet werden. Unbekannte SAMON-Codes behalten ihre Schreibweise.

TMONA bildet die Quellen aus `fit` und `med`. Der Zuordnungsschlüssel hat das Format `fit:med`. Die genaue Zuordnung `wlan:30` ergibt „QR-Code Link“. Für andere `med`-Werte und fehlende Werte bei `fit=wlan` greift `wlan:*` und ergibt „WLAN“. Nicht zugeordnete Kombinationen zählen unter „Keine Angabe“.

Die Datei als UTF-8 und gültiges JSON speichern. Mit `--mappings` kann ein anderer Dateipfad angegeben werden. Änderungen wirken sich beim nächsten Berichtslauf auf HTML, Klartext, JSON und Webvorschau aus. Um eine bestehende Freigabeliste mit geänderten Quellenbezeichnungen neu zu erstellen, `--manual-check-ui` erneut ausführen.

Das E-Mail-Design folgt der MANOVA-Vorlage: Grün `#007B45`, dunkle Schrift `#131024`, Inria Serif für Überschriften und Lato für Texte mit passenden Ersatzschriften. Das Logo ist in Vorschauen eingebettet und wird beim Versand als Inline-Bild angehängt.

## Technischer Überblick und Tests

```text
config/
  settings.example.toml        Vorlage ohne Zugangsdaten
  settings.toml                Lokale Einstellungen einschließlich SES-Zugangsdaten
  recipients.csv               Lokale Empfängerliste
  virtual_units.json           Lokale virtuelle Einheiten
  virtual_units.example.json   Deaktiviertes Gruppenbeispiel
  mappings.json                Beschriftungen und Wertezuordnungen
survey_monitor/
  pipelines/samon_winter/query.sql     SAMON_WINTER-Abfrage
  pipelines/tmona/query.sql     TMONA-Abfrage
  settings.py                  TOML-Konfiguration
  periods.py                   Datumsberechnung
  database.py                  Gemeinsamer lesender Datenexport
  analysis.py                  Antwortzahlen und Vergleiche nach Befragungsquelle
  runner.py                    Gruppieren, speichern, Versandentscheidung
  run_logging.py               Logdatei und Ergebnisübersicht für jede Einheit
  rendering.py                 HTML und Text
  templates/overview.html      E-Mail-Vorlage
  mailer.py                    Amazon SES und Versandprotokoll
  review_queue.py              Dauerhafte Freigabelisten und gespeicherte Mailstände
  review_ui.py                 Interner Waitress-Webdienst und Auswahlfreigabe
  recipient_store.py           Geprüfte Adressänderungen in CSV und virtuellen Einheiten
  templates/review/            Deutsche Freigabeoberfläche und Vorschau
  review_static/               Lokales CSS und JavaScript
output/
  mails/                       HTML- und Textvorschauen
  reports/                     Berechnete Kennzahlen und Versandentscheidung
  state/                       Versandprotokoll und review_queue.sqlite3
  logs/                        Pro Lauf ein Ablaufprotokoll und strukturierte Ergebnisse
```

Tests ausführen:

```powershell
.venv\Scripts\python.exe -m pytest -q
```

Die Tests verwenden simulierte Datenbank- und SES-Verbindungen und verschicken keine echten E-Mails. Geprüft werden unter anderem Datumsgrenzen, Befragungsquellen, gebündelte Abfragen, virtuelle Einheiten, Versandbedingungen, Konfiguration, HTML-Sicherheit, Auswahlfreigabe, rote Nullmeldungen, persistente Listen, konkurrierende Freigaben und wiederholte Versandversuche.
