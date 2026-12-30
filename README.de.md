[English](README.md) | Deutsch

# cpuinfo

Ein Systemmonitor für das Linux-Terminal: CPU, Grafikkarten, Speicher, Leistungsaufnahme, Temperaturen, Lüfter und
Prozesse auf einem Bildschirm. Auf Wunsch steuert er auch Lüfter und Wasserkühlungen.

Installiert ist er mit einer Zeile (Linux, Python ab 3.8, ohne sudo):

```sh
curl -fL -o cpuinfo.pyz https://github.com/MD220411/cpuinfo/releases/latest/download/cpuinfo.pyz && python3 cpuinfo.pyz --install
```

Danach ein neues Terminal öffnen und `cpuinfo` eingeben.

![cpuinfo mit CPU, Grafikkarte, Sprachmodell, Leistung, Kühlung, Speicher und Prozessen](docs/images/overview.de.png)

So sieht das Programm auf einem aufgezeichneten Rechner mit simulierter Last aus. Alles lässt sich anklicken. In
einem kleinen Fenster werden die Kästen kürzer und stehen untereinander.

## Was es zeigt

- **CPU**: Auslastung, Takt und Temperatur jedes Kerns, und warum sie gebremst wird.
- **Grafikkarten**: Auslastung, Grafikspeicher, Temperatur, Leistung, Takt, Lüfter. Von NVIDIA, AMD, Intel und anderen.
- **Leistung**: was CPU und Grafikkarten aufnehmen, die Energie seit dem Start, der Akku im Laptop.
- **Kühlung**: Lüfter, Pumpen, Temperatur der Kühlflüssigkeit, Sensoren der Hauptplatine.
- **Speicher**: RAM, Swap, Laufwerke, Netzwerk.
- **Prozesse**: sortieren, filtern, als Baum zeigen, beenden, Priorität ändern. Wo die Hardware es hergibt, auch mit
  GPU-Last, Grafikspeicher und geschätzter Leistung je Prozess.
- **LLM**: Slots, Tempo und Anfragen eines llama.cpp-Servers auf demselben Rechner.

Die Tasten `1` bis `6` öffnen die Kästen in voller Größe, `?` zeigt alle Tasten. `cpuinfo --once` gibt alle Werte einmal
aus und endet. Was der Rechner nicht hat, wird nicht angezeigt. Das Programm spricht Deutsch und Englisch. Es richtet
sich nach dem System; `cpuinfo --lang de` wählt die Sprache von Hand.

## Unterstützte Hardware

„Erprobt“ heißt: vom Entwickler auf einem echten Rechner benutzt. Davon gibt es genau einen. Alles andere ist nach
Quelltext und Dokumentation der Linux-Treiber geschrieben und nur mit aufgezeichneter oder simulierter Hardware
getestet.

| Hardware | Werte lesen | Lüfter steuern |
|---|---|---|
| NZXT Kraken 2023 | erprobt | Pumpe und Display erprobt; Lüfter: siehe unten |
| Intel-CPU (Core i7-12700KF) | erprobt | |
| NVIDIA-Grafikkarte (RTX 3060) | erprobt | nicht vorgesehen |
| Andere Intel-CPUs, AMD-CPUs, ARM-Boards | eingebaut, nicht erprobt | |
| Grafikkarten von AMD, Intel und anderen | eingebaut, nicht erprobt | nicht vorgesehen |
| Andere NZXT Kraken, Corsair, Aquacomputer, ARCTIC, Lian Li und weitere | eingebaut, nicht erprobt | eingebaut, nicht erprobt |
| Lüfter an der Hauptplatine (Chips von Nuvoton, ITE, Fintek) | eingebaut, nicht erprobt | eingebaut, nicht erprobt |
| Laptop-Lüfter (ThinkPad, Dell, Chromebook) | eingebaut, nicht erprobt | aus; nur über die Einstellungsdatei, nicht erprobt |

Die Wasserkühlung in diesem Rechner nimmt jede Lüfterdrehzahl von cpuinfo an und meldet sie zurück, die angeschlossenen
Lüfter drehen aber immer gleich schnell. Ein Lüfter, der einer Kraken-Kurve folgt, wurde also noch nicht beobachtet.

Die vollständige Liste mit allen Geräten, Treibern und Einschränkungen steht in [docs/SUPPORT.md](docs/SUPPORT.md)
(englisch).

**Ein Gerät fehlt oder zeigt falsche Werte?** `cpuinfo --doctor` erklärt, was fehlt, und gibt einen Bericht ohne
Rechnername, Benutzername und Seriennummern aus. Bitte durchlesen und dann in ein
[neues Issue](https://github.com/MD220411/cpuinfo/issues) kopieren, gern auf Deutsch. Auch die Meldung, dass etwas
funktioniert, hilft weiter.

## Lüfter steuern

**Die Lüftersteuerung ist aus.** cpuinfo liest nur, bis du selbst einen Lüfter oder eine Pumpe umstellst: einzeln, auf
der Seite Kühlung (Taste `5`) oder mit `cpuinfo --set`. Vor der ersten Änderung fragt das Programm, was angeschlossen
ist, und nennt die bekannten Risiken. Für eine Kraken 2023 bietet auch `cpuinfo --setup` die empfohlenen Kurven an.

![Die Seite Kühlung mit einer NZXT Kraken 2023](docs/images/cooling.de.png)

Das tut cpuinfo für die Sicherheit:

- Was du nicht umgestellt hast, regeln weiterhin das BIOS oder das Gerät.
- Beim Beenden gehen die Lüfter zurück in ihre Automatik. Nach einem Absturz stößt systemd das Aufräumen an.
- Fällt ein Temperatursensor aus oder kommt die CPU ihrer Grenze nahe, laufen die gesteuerten Lüfter mit 100 %. Kühler,
  die eine Kurve speichern, etwa die NZXT Kraken, folgen stattdessen selbstständig dieser Kurve.
- Eine Pumpe und jeder Anschluss, bei dem du unsicher bist, laufen nie unter 50 %. Bei der NZXT Kraken haben die Kurven
  eigene Grenzen.
- Solange ein anderes Programm die Lüfter steuert, übernimmt cpuinfo sie nicht.

Das kann trotzdem schiefgehen:

- **Falsche Einstellungen können Hardware überhitzen.** Wer eine Pumpe als Lüfter angibt, lässt sie womöglich zu langsam
  laufen. Wer nicht weiß, was angeschlossen ist, sollte „Unklar“ antworten.
- Bei fast allen Geräten wurde die Steuerung noch nie an echter Hardware ausprobiert. Nach jeder Änderung Temperaturen
  und Drehzahlen beobachten.
- Manche Geräte haben keine Automatik, in die sie zurückkehren könnten. Ihre Lüfter bekommen die vorherige Drehzahl
  zurück oder laufen mit voller. Manche speichern die neuen Werte dauerhaft. Das Programm sagt das vor der Zustimmung,
  und [docs/SUPPORT.md](docs/SUPPORT.md) führt diese Geräte auf.
- Ohne systemd gilt: Werden alle Prozesse von cpuinfo auf einmal abgeschossen, behalten die Lüfter ihre letzte Drehzahl,
  bis cpuinfo wieder läuft oder du `cpuinfo --restore-fans` aufrufst.
- Eine Kurve in der NZXT Kraken bleibt dort, bis die Kühlung stromlos war, auch wenn du zur Automatik zurückkehrst.

Es gibt keinerlei Gewährleistung. Alles auf einmal zurücknehmen: `cpuinfo --restore-fans`.

## Andere Wege zur Installation

Mit wget:

```sh
wget -O cpuinfo.pyz https://github.com/MD220411/cpuinfo/releases/latest/download/cpuinfo.pyz && python3 cpuinfo.pyz --install
```

Von Hand:

1. Auf der [Release-Seite](https://github.com/MD220411/cpuinfo/releases) die Datei `cpuinfo.pyz` herunterladen.
2. Ein Terminal öffnen und in den Ordner mit der Datei wechseln, meist mit `cd ~/Downloads`.
3. Installieren:

   ```sh
   python3 cpuinfo.pyz --install
   ```

4. Ein neues Terminal öffnen und `cpuinfo` eingeben.

Den Installer **nicht** mit sudo starten. Er installiert nur für das eigene Benutzerkonto, unterhalb von `~/.local`. Wenn
etwas das Administratorpasswort braucht, fragt er danach.

Ausprobieren geht ohne Installation: Datei herunterladen und `python3 cpuinfo.pyz` aufrufen.

Es gibt schon ein anderes Programm namens `cpuinfo`, etwa aus dem Python-Paket py-cpuinfo? Es bleibt unberührt. Der
Installer bietet dann den Namen `cpuinfo-monitor` an.

### Freiwillig: mehr freischalten

```sh
cpuinfo --setup
```

Manche Werte zeigt Linux nur dem Administrator, und nur er darf Lüfter verstellen. Dieser Befehl schaltet die
Leistungsaufnahme der CPU, weitere Sensoren und, falls ausgewählt, Lüfter frei. Vorher zeigt er das vollständige Skript,
das als Administrator laufen soll, und fragt nach. Die Displays mancher Kühler brauchen zwei weitere Pakete:
`cpuinfo --install-deps`.

## Aktualisieren

```sh
cpuinfo --check-update
cpuinfo --update
```

Der erste Befehl sieht nur nach, der zweite lädt herunter und installiert. Gefällt die neue Version nicht, führt
`cpuinfo --rollback` zur vorherigen zurück.

Von sich aus geht cpuinfo nie ins Internet. Das tun nur diese beiden Befehle und, nach Rückfrage, `cpuinfo --install-deps`
beim Herunterladen von Paketen. Es werden keine Nutzungsdaten gesammelt.

Die Aktualisierung vergleicht den Download mit der Prüfsumme des Releases. Das erkennt beschädigte und unvollständige
Dateien. Es schützt nicht, falls jemand dieses Repository übernimmt, denn die Prüfsumme kommt von derselben Stelle. Um
einen Download von Hand zu prüfen, `SHA256SUMS` aus demselben Release danebenlegen und aufrufen:

```sh
sha256sum -c --ignore-missing SHA256SUMS
```

## Deinstallieren

```sh
cpuinfo --uninstall --purge
```

Das gibt die Lüfter an ihre Automatik zurück und entfernt dann das Programm, den Hintergrunddienst und die Einstellungen.
Ohne `--purge` bleiben die Einstellungen erhalten. Wer `cpuinfo --setup` benutzt hat, bekommt angeboten, auch diese
Änderungen zurückzunehmen; dafür ist das Administratorpasswort nötig. Pakete, die `cpuinfo --install-deps` über die
Distribution installiert hat, bleiben. Der Befehl, um sie zu entfernen, wird angezeigt.

## Voraussetzungen

- Linux. Nicht Windows, nicht macOS. In WSL2 ist nur zu sehen, was Windows durchreicht.
- Python ab 3.8, also zum Beispiel Ubuntu 20.04, Debian 11 oder alles Neuere. Sonst nichts. Einige Distributionen
  liefern das Python-Modul curses als eigenes Paket; der Installer weist darauf hin.
- Ein Terminal mit mindestens 80 x 24 Zeichen und UTF-8.

Wie viel Rechenzeit und Speicher es braucht, steht in [docs/PERFORMANCE.md](docs/PERFORMANCE.md) (englisch). Das Programm
liest nur, was gerade zu sehen ist, und misst seltener, solange sein Fenster im Hintergrund liegt. Ein Hintergrunddienst
läuft nur, wenn es einen Lüfter, eine Pumpe oder das Display eines Kühlers zu steuern gibt.

## Hilfe und Mitarbeit

- Frage oder Fehler: ein [Issue](https://github.com/MD220411/cpuinfo/issues) öffnen und die Ausgabe von
  `cpuinfo --doctor` dazulegen.
- Was sich geändert hat: [CHANGELOG.md](CHANGELOG.md) (englisch).
- Die Tests starten: `python3 -m unittest discover -s tests -t .` Sie brauchen keine besondere Hardware und rühren die
  eigene nicht an.

Lizenz: [MIT](LICENSE).
