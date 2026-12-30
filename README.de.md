[English](README.md) | Deutsch

# cpuinfo

Ein Systemmonitor für das Linux-Terminal: CPU, Grafikkarten, Speicher, Leistungsaufnahme, Temperaturen, Lüfter und
Prozesse auf einem Bildschirm. Auf Wunsch steuert er auch Lüfter und Wasserkühlungen.

Installiert ist er mit einer Zeile (Linux, Python ab 3.8, ohne sudo):

```sh
curl -fL -o cpuinfo.pyz https://github.com/MD220411/cpuinfo/releases/latest/download/cpuinfo.pyz && python3 cpuinfo.pyz --install
```

Danach ein neues Terminal öffnen und `cpuinfo` eingeben.

<!-- screen: overview -->
```text
  203 W CPU+GPU   Load 1,0 1,1 1,2   Laufzeit 6:03 h   376 Prozesse   2 aktiv         13:49:11
─ ■ CPU i7-12700KF ─ 18 % ─ 46 °C ─ 58 W ─ max 46 °C ──────────────────────────────────── ▂  1 ─
 P0 ━━━━───────  38 %  4,7G 31°  P4 ━━─────────  20 %  4,7G 46°  E0 ━╾─────────  14 %  3,6G 32°
 P1 ━━╾────────  24 %  4,7G 30°  P5 ━──────────  10 %  4,7G 31°  E1 ━──────────   7 %  3,5G 32°
 P2 ━━━━━──────  44 %  4,7G 33°  P6 ━──────────   8 %  4,7G 36°  E2 ━──────────  11 %  3,6G 32°
 P3 ━╾─────────  14 %  4,7G 31°  P7 ╾──────────   6 %  4,7G 36°  E3 ╾──────────   5 %  3,6G 32°
─ ■ GPU RTX 3060 ─ 89 % ─ 64 °C ─ 145 W ─ Lüfter 64 % ─────────────────────────────────── █  2 ─
 Last ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━────  89 %  VRAM ━━━━━━━━━━━━━━━━━━━━━━━━━━─ 11,5G / 12,0G
 1935 MHz   PCIe ↓     0/s  ↑     0/s   VRAM 7301 MHz   P2   Encoder 0 %   Decoder 0 %
─ ■ LLM example ─ 1 von 2 Slots aktiv ─ Kontext 2,0k / 16,4k ──────────────────────────── ▁  3 ─
─ ■ Speicher ─────────────────────────────────────────────────────────────────────────────── 6 ─
 RAM  ━━━━━━━━━━━━━━━━━━━━━━━━━╾─  7,7G / 45,7G  Swap ───────────────────────────    0K / 4,0G
 sda liest 0/s schreibt 0/s   / 149G / 225G   enp3s0 ↓ 0/s ↑ 0/s
─ Prozesse ─ nach CPU ─ 1 von 121 ──────────────────────────────────────────────────────────────
    PID NUTZER    NI   RAM S  CPU% GPU%  VRAM  WATT BEFEHL
   4489 user       0 34,6G R 148,9   90 10,9G 147,5 llama-server --model /models/example-model-q
   2994 user       0 65,2M S  31,0              3,5 app
   2741 user       0  452M S   7,0    0  526M   0,8 gnome-shell
   3192 user       0 43,7M S   4,0              0,5 app
   1975 root       0 45,9M S   1,0              0,1 snapd
      1 root       0 17,0M S   0,0                  systemd
    573 root      -1 20,5M S   0,0                  systemd-journald
    618 systemd-   0  7,3M S   0,0                  systemd-oomd
    621 root       0 15,3M S   0,0                  systemd-udevd
    625 systemd-   0 14,2M S   0,0                  systemd-resolved
   1941 avahi      0  4,7M S   0,0                  avahi-daemon:
   1942 root       0  1,9M S   0,0                  sh
   1943 messageb   0  8,5M S   0,0                  @dbus-daemon
   1958 root       0 29,1M S   0,0                  python3
  ? Hilfe  1-6 Kasten öffnen  Enter Details  / Filter  S Sortieren  X Prozess beenden  Q Ende
```

So sieht das Programm auf einem aufgezeichneten Rechner mit simulierter Last aus. Im Terminal ist es farbig, und alles
lässt sich anklicken.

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

<!-- screen: cooling -->
```text
  1 CPU   2 GPU   3 LLM   4 Leistung   5 Kühlung   6 Speicher                         13:49:17
╭─ ■ Lüfter und Pumpen ────────────────────────────────────────────────────────────────────────╮
│ NZXT Kraken 2023                                        Kühlmittel 29,4 °C   nicht gesteuert │
│   Pumpe    ◂ auto   ▸            2940 U/min   89 %                                           │
│   Lüfter     auto                1372 U/min   68 %                                           │
│   Display    auto                                                                            │
│ Hauptplatine (NCT6687)                                                       nur Überwachung │
│   10 weitere Anschlüsse, U zeigt sie                                                         │
│ ──────────────────────────────────────────────────────────────────────────────────────────── │
│ auto: cpuinfo lässt diesen Kanal in Ruhe. Eine früher gesetzte Kurve bleibt im Kühler, bis   │
│ er stromlos wird.                                                                            │
╰──────────────────────────────────────────────────────────────────────────────────────────────╯


  Esc Übersicht  ↑↓ Zeile  ←→ ändern  A auto  Tab nächste Seite  <> Zeitraum  ? Hilfe  Q Ende
```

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
