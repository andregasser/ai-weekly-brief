# AI Weekly Brief auf dem Ubuntu-Server

Der systemd-Timer startet täglich einen kurzlebigen Container. Für jeden Tageslauf lädt der Container den aktuellen Stand von `main` in ein temporäres Verzeichnis und protokolliert die Commit-ID. Nach dem Lauf löscht er dieses Verzeichnis. Das Entwicklungsprojekt unter `/srv/projects/ai-weekly-brief` bleibt für T3 verfügbar. Der Tageslauf braucht dort weder einen Mount noch ein `git pull`.

- In `/srv/docker/ai-weekly-brief` liegen `Dockerfile`, `.dockerignore`, `compose.yaml`, `.env` und `entrypoint.sh`.
- In `/srv/data/ai-weekly-brief` bleiben der ChatGPT-Login unter `.codex`, der GitHub-Schlüssel unter `.ssh` und die Laufdaten unter `runs`. Im Container ist das Verzeichnis als `/home/developer` eingebunden.

## Themenauswahl mit Feedback steuern

Beim ersten Lauf mit der neuen Vorauswahl legt der Container die Datei
`/srv/data/ai-weekly-brief/runs/feedback.json` mit VitalWall als Beispiel
für «weniger davon» an. Die Datei bleibt beim nächsten Start erhalten.
Zum Bearbeiten genügt auf dem Server

```bash
nano /srv/data/ai-weekly-brief/runs/feedback.json
```

Trage Beispiele als JSON-Liste ein. Mit `more` wünschst du dir mehr solcher
Beiträge, mit `less` weniger. Am hilfreichsten ist der konkrete Grund.
So kann die Liste beispielsweise aussehen.

```json
[
  {
    "rating": "less",
    "title": "VitalWall und direkte MCP-Aufrufe",
    "reason": "Ein Integrationstipp für Bestandskunden ohne neue Erkenntnis."
  },
  {
    "rating": "more",
    "title": "Lokales Sprachmodell auf einem gewöhnlichen Laptop",
    "reason": "Der Test vergleicht Laufzeit und Speicher auf zwei nachvollziehbaren Aufgaben."
  }
]
```

Bei der nächsten neuen Recherche erhält Codex je die letzten vier Beispiele
pro Bewertung. Titel und Begründung stehen auch im lokalen Auswahlbericht.
Trage keine vertraulichen Informationen ein. Mit `[]` deaktivierst du das
Feedback. Ist die Datei fehlerhaft, läuft die Auswahl ohne Beispiele weiter
und schreibt eine Warnung ins Protokoll. Die Datei bleibt unverändert.

## Bestehenden Server umstellen

Für die einmalige [Umstellung auf AI Weekly Brief](MIGRATION.md) zuerst das neue Image bauen. Den bisherigen Timer erst danach anhalten. Die Verzeichnisse für Docker und Daten sind getrennt. Das Datenverzeichnis enthält auch die versteckten Ordner für die Anmeldungen.

## Erstinstallation

Bei einer Neuinstallation mit Docker Compose `Dockerfile`, `.dockerignore`, `compose.yaml`, `entrypoint.sh` und `.env.example` aus `deploy/` in das Docker-Verzeichnis übertragen. Die beiden Verzeichnisse müssen dem Benutzer mit Docker-Zugriff gehören. Unter `/srv/data/ai-weekly-brief/.ssh` müssen der eigene GitHub-Deploy-Key `id_ed25519` mit Schreibzugriff auf das Repository und eine geprüfte `known_hosts` für den ED25519-Hostschlüssel von GitHub liegen. Andere Repositories lassen sich über `BRIEF_REMOTE` in `.env` einstellen.

```bash
cd /srv/docker/ai-weekly-brief
cp -n .env.example .env
id -u
id -g
nano .env
```

Trage die beiden Zahlen als `USER_UID` und `USER_GID` ein. Baue das Image und melde dich mit ChatGPT an. Bestätige den Gerätecode im Browser.

```bash
docker compose config --quiet
docker compose build
docker compose run --rm ai-weekly-brief codex login --device-auth
docker compose run --rm -T ai-weekly-brief codex login status
docker compose run --rm -T ai-weekly-brief --test
```

Erwartet werden `Logged in using ChatGPT`, eine Commit-ID und bestandene Tests. Bei abgelaufener Sitzung die Anmeldung wiederholen. Zugangsdaten bleiben ausserhalb des Build-Kontexts.

## Tägliche Sammlung und Sonntagsausgabe

Montag bis Samstag speichert der Container die Feed-Einträge im jeweiligen Lauf unter `.ai-weekly/feed-items.json`. Diese Läufe brauchen kein Codex-Kontingent. Am Sonntag prüft er zusätzlich die aktuellen Feeds, wählt die stärksten Entwicklungen der vergangenen sieben Tage und erstellt genau eine Ausgabe auf Deutsch und Englisch. GitHub Actions akzeptiert nur Sonntagsausgaben. Die Veröffentlichung erfolgt nach den Prüfungen.

Die beiden Units in `deploy/` sind auf den Ubuntu-Benutzer `aga` ausgelegt. Passe `User=` bei Bedarf an. Führe die folgenden Befehle aus dem Ordner `deploy/` des Projekts aus. Der Timer startet den Dienst von Montag bis Samstag um 07:00 Uhr und am Sonntag um 08:00 Uhr Schweizer Zeit. Die Veröffentlichung folgt nach der Generierung und den Tests.

```bash
sudo install -m 644 ai-weekly-brief.{service,timer} /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemd-analyze verify /etc/systemd/system/ai-weekly-brief.{service,timer}
sudo systemctl enable --now ai-weekly-brief.timer
systemctl list-timers ai-weekly-brief.timer --no-pager
tail -n 50 /srv/data/ai-weekly-brief/weekly.log
```

Das Log entsteht beim ersten Start des Dienstes. Ein nachgeholter Start verwendet den aktuellen Schweizer Wochentag.

Für einen manuellen Lauf im Docker-Verzeichnis den gewünschten Modus angeben, zum Beispiel `docker compose run --rm -T ai-weekly-brief --preview`.

| Modus | Ergebnis |
| --- | --- |
| `--test` | Lädt `main` und führt die Python-Tests ohne echte KI-Anfragen aus. |
| `--preview` | Erstellt auch unter der Woche eine Wochenvorschau im angezeigten Laufverzeichnis. |
| `--local` (Standard) | Sammelt täglich und aktualisiert sonntags nach erfolgreicher Validierung `runs/latest` und übernimmt beim nächsten lokalen Lauf dessen Archiv. |
| `--submit` | Sammelt täglich und überträgt sonntags die validierte Ausgabe auf `brief/YYYY-MM-DD`. GitHub Actions prüft sie vor der Veröffentlichung. |

Die drei redaktionellen Modi verwenden bei einer neuen Generierung Codex-Kontingent. Bereits auf `main` veröffentlichte Ausgaben desselben Datums werden übersprungen. Bei `--submit` verhindert auch ein bestehender Sonntagsbranch eine erneute Einreichung. Alte Laufverzeichnisse bleiben für die Diagnose erhalten. Beim Aufräumen das Ziel von `runs/latest` aufbewahren.

Änderungen an Generator, Textvorgaben und Quellen kommen mit dem nächsten Lauf von `main`. Änderungen an den Dateien in `deploy/` müssen separat ins Docker-Verzeichnis übernommen werden. Bei geänderten Python-Abhängigkeiten die Versionen im Dockerfile mit `automation/requirements.txt` abgleichen und das Image neu bauen.

## Tokenverbrauch prüfen

Nach jeder Codex-Phase zeigt die Konsole Laufzeit, Eingabe, Cache, Ausgabe, Reasoning und abgeschlossene Websuchaktionen. Am Ende der Generierung folgt die Summe des aktuellen Versuchs. Das Monitoring benötigt keinen zusätzlichen Modellaufruf.

Reine Sammelläufe erzeugen keine Tokenstatistik. Die Tagesdatei enthält unter `runs` alle gemessenen Versuche einschließlich Vorschauen und Fehlversuchen. Der Schlüssel entspricht dem Namen des jeweiligen Laufverzeichnisses. `totals` auf oberster Ebene summiert die gemeldeten Werte des Tages. Bei einer Wiederaufnahme zählen nur neu ausgeführte Phasen.

```bash
cat "/srv/data/ai-weekly-brief/runs/metrics/$(TZ=Europe/Zurich date +%F).json"
```

Im einzelnen Lauf liegt eine Kopie unter `.ai-weekly/diagnostics/token-usage.json`. Der Generierungsstatus sagt nichts über das spätere Rendering oder die Veröffentlichung aus. Cache-Tokens sind in der Eingabe und Reasoning-Tokens in der Ausgabe enthalten. Die Summe ist Eingabe plus Ausgabe. Bei fehlenden Angaben steht `null` bzw. `?`. Bei `complete: false` sind die gemeldeten Summen unvollständig. Das ist keine Abrechnung des ChatGPT-Kontingents. Laufende und frühere Versuche ohne Monitoring werden nicht nachträglich erfasst.

Unter `stages` stehen je Aufruf die Anzahl der übergebenen Quellenauszüge (`evidence_pages`) und die Zeichenanzahl ihrer Texte (`evidence_chars`). Die Konsole zeigt für Entwurf und Review zusätzlich die Werte vor der Auswahl. Die Zeichenanzahl umfasst nur die Auszüge, keine weiteren Anweisungen oder Websuchergebnisse.

## Themenauswahl der Woche

Unter `runs/JJJJ-MM-TT/run.*/.ai-weekly/selection.md` stehen das Zeitfenster
in Schweizer Zeit, die Gründe für abgelehnte Themen, fehlende Belege und
die Anzahl der vorgesehenen Webaufrufe. Die tatsächlich gemeldeten Aufrufe
stehen unter `web_searches`. Codex darf bei dünner Quellenlage in der Recherche
bis zu dreimal suchen. Das unabhängige Review darf einmal suchen.

Die letzten 14 Tage der Laufverzeichnisse liefern zusätzliche Themen aus
`feed-items.json`. Ohne diese Dateien funktionieren die aktuellen Feeds weiterhin.
Für öffentliche GitHub-Metadaten ist kein zusätzlicher Schlüssel nötig.

## Tagescache für Quellenauszüge

Der Starter speichert erfolgreich geladene Artikelauszüge in `/srv/data/ai-weekly-brief/runs/evidence.sqlite3`. Vorschau und reguläre Läufe teilen sich den Cache. Beim ersten Zugriff nach Mitternacht in der konfigurierten Zeitzone werden ältere Auszüge entfernt. Änderungen am selben Artikel können deshalb bis zum nächsten Tag fehlen. Die RSS-Feeds werden weiterhin bei jeder neuen Vorbereitung abgefragt.

Die Konsole meldet pro Abrufgruppe die Anzahl neuer Abrufe, wiederverwendeter Auszüge und vorübergehend ausgesetzter Abrufe. HTTP 403 pausiert die URL für 30 Minuten, HTTP 429 die Domain. Bereits laufende Anfragen werden nicht abgebrochen. Bei zwei Fehlern oder einem HTTP 429 innerhalb von sechs Stunden erhält die Domain niedrigere Priorität. Codex erhält diese Hinweise unter `recent_fetch_problems`. Fehler und pausierte Abrufe zählen nie als Beleg.
