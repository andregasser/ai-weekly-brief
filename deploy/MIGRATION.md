# Umstellung auf AI Weekly Brief unter Ubuntu

Die Befehle sind für Bash und den Benutzer `aga` vorgesehen. Die Abschnitte nacheinander im selben Terminal ausführen. Bei einem Fehler anhalten. Das bisherige Image und die alten Docker-Dateien bleiben für den Rückweg erhalten.

## 1. Neues Image vorbereiten

Das öffentliche Repository in ein temporäres Verzeichnis laden. Der bestehende T3-Arbeitsordner bleibt dabei unberührt. Wenn der Zielordner für Docker oder Daten bereits existiert, zuerst dessen Inhalt prüfen. Die folgenden Befehle gehen von einer erstmaligen Umstellung aus.

```bash
old=ai-daily-brief
new=ai-weekly-brief
src=$(mktemp -d)
git clone --depth 1 --branch main https://github.com/andregasser/ai-weekly-brief.git "$src"
cd /srv/docker
sudo mkdir "$new"
sudo chown aga:aga "$new"
cp "$src"/deploy/{Dockerfile,.dockerignore,compose.yaml,entrypoint.sh} "$new/"
install -m 600 "$old/.env" "$new/.env"
sed -i 's/ai-daily-brief/ai-weekly-brief/g' "$new/.env"
cd "$new"
docker compose config --quiet
docker compose build
```

Die neue Compose-Datei verwendet den bisherigen SSH-Schlüssel. Individuelle Änderungen an Compose oder am Dockerfile vor dem Umschalten mit der bisherigen Konfiguration vergleichen.

## 2. Daten übernehmen und Zugang prüfen

Den alten Timer anhalten. Falls der Dienst noch läuft, bis zum Abschluss warten. Auch ein manuell gestarteter Container muss vorher fertig sein. Die folgenden Prüfungen dürfen keinen laufenden Dienst oder Container anzeigen.

```bash
sudo systemctl stop "$old.timer"
systemctl is-active "$old.service"
docker ps --filter "label=com.docker.compose.project=$old"
```

Nur bei inaktivem Dienst und leerer Containerliste fortfahren. Das Verschieben erhält die Zugriffsrechte, den ChatGPT-Login, den SSH-Schlüssel, die Auswahlregeln und die gesammelten Quellen. Frühere Läufe behalten ihre ursprünglichen Dateinamen. Die neue Version liest auch ihre Feed-Daten.

```bash
sudo mv -Tn "/srv/data/$old" "/srv/data/$new"
if test -f "/srv/data/$new/daily.log"; then
  mv -n "/srv/data/$new/daily.log" "/srv/data/$new/weekly.log"
fi
docker compose run --rm -T "$new" codex login status
docker compose run --rm -T "$new" --test
```

Erwartet werden `Logged in using ChatGPT`, der aktuelle Commit von `main` und ein erfolgreiches Testergebnis. Der Test klont das neue Repository per SSH. Er erstellt keine Ausgabe.

## 3. Timer wechseln

```bash
sudo install -m 644 "$src"/deploy/ai-weekly-brief.{service,timer} /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemd-analyze verify /etc/systemd/system/ai-weekly-brief.{service,timer}
sudo systemctl disable --now "$old.timer"
sudo systemctl enable --now "$new.timer"
systemctl list-timers --all "$old.timer" "$new.timer" --no-pager
```

Nur der neue Timer darf einen nächsten Start anzeigen. Die Zeiten beziehen sich auf Zürich. Die Ausgabe startet sonntags um 08:00 Uhr. Montag bis Samstag werden um 07:00 Uhr Feeds gesammelt. Die alte Ergänzung `weekly.conf` wird für den neuen Timer nicht benötigt.

## 4. Alte Dateien sichern

Nach dem erfolgreichen Wechsel können die inaktiven Dateien aus den aktiven Verzeichnissen verschoben werden. Die Sicherung enthält die alte `.env` und bleibt für andere Benutzer gesperrt.

```bash
backup="/var/backups/ai-weekly-brief-$(date +%Y%m%d-%H%M%S)"
sudo install -d -m 700 "$backup"
sudo mv "/srv/docker/$old" "$backup/docker"
sudo mv /etc/systemd/system/ai-daily-brief.{service,timer} "$backup/"
for dir in /etc/systemd/system/ai-daily-brief.{service,timer}.d; do
  if test -d "$dir"; then sudo mv "$dir" "$backup/"; fi
done
sudo systemctl daemon-reload
echo "$backup"
```

## Rückweg

Falls die Prüfung nach dem Datenumzug scheitert, den neuen Timer zuerst anhalten, sofern er bereits installiert ist. Sicherstellen, dass kein Lauf aktiv ist. Falls Abschnitt 4 ausgeführt wurde, die Sicherung zuerst zurückspielen.

```bash
sudo mv "$backup/docker" "/srv/docker/$old"
sudo mv "$backup"/ai-daily-brief.* /etc/systemd/system/
```

Danach das Datenverzeichnis zurückverschieben und den bisherigen Timer aktivieren.

```bash
sudo mv -Tn "/srv/data/$new" "/srv/data/$old"
sudo systemctl daemon-reload
sudo systemctl enable --now "$old.timer"
```

## Optionaler T3-Arbeitsordner

Der Container klont bei jedem Start das Repository. Der Ordner unter `/srv/projects` dient nur der Entwicklung. Falls er von T3 geöffnet ist, vor dem Verschieben alle Arbeiten abschliessen. Beim gezeigten Mount von `/srv/projects` auf `/workspace` danach den T3-Projektpfad auf `/workspace/ai-weekly-brief` setzen.

```bash
cd /srv/projects
sudo mv -Tn ai-daily-brief ai-weekly-brief
git -C ai-weekly-brief remote set-url origin git@github.com:andregasser/ai-weekly-brief.git
```
