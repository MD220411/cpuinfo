"""German catalog fragment: command line, one-shot output, warnings; TUI core: frame, footer, help, menus, overview."""

from __future__ import annotations

# msgid (the English source text) -> German text. Shared terms live in core.py and are not repeated here.
TEXTE = {
    # --help (cli.py)
    "Shows CPU, graphics cards, memory, power and processes, and controls fans and liquid coolers.":
        "Zeigt CPU, Grafikkarten, Speicher, Leistungsaufnahme und Prozesse und steuert Lüfter und Wasserkühlungen.",
    "F1 shows all keys in the program.": "Alle Tasten zeigt F1 im Programm.",
    "View": "Anzeige",
    "Installation and service": "Installation und Dienst",
    "DEG": "GRAD",
    "SEC": "SEK",
    "VALUE": "WERT",
    "must be a number from {low} to {high}": "muss eine Zahl von {low} bis {high} sein",
    "show this help": "diese Hilfe zeigen",
    "print all values once instead of opening the live view":
        "Werte einmal ausgeben statt die Live-Ansicht zu öffnen",
    "print the version": "die Version ausgeben",
    "stop the stress test at this CPU temperature (default: 5 °C below the maximum of the CPU)":
        "Last bei dieser CPU-Temperatur abschalten (Standard: 5 °C unter dem Maximum der CPU)",
    "language": "Sprache",
    "colors; auto asks the terminal for its background": "Farben; auto fragt das Terminal nach seinem Hintergrund",
    "seconds between two measurements, 0.5 to 5": "Sekunden zwischen zwei Messungen, 0,5 bis 5",
    "auto, quiet, normal, cool or 20 to 100 (percent)":
        "auto, quiet (leise), normal, cool (kühl) oder 20 bis 100 (Prozent)",
    "list the coolers, fans and pumps with their numbers": "Kühler, Lüfter und Pumpen mit ihren Nummern auflisten",
    "control a fan or pump. DEV: number or id from --list-devices; VALUE: auto, quiet, normal, cool or 20 to 100 "
    "(percent); SOURCE: liquid, cpu, gpu or max":
        "einen Lüfter oder eine Pumpe steuern. DEV: Nummer oder Kennung aus --list-devices; VALUE: auto, quiet "
        "(leise), normal, cool (kühl) oder 20 bis 100 (Prozent); SOURCE: liquid (Kühlmittel), cpu, gpu oder max",
    "with --set: what is connected to the channel": "mit --set: was an dem Kanal angeschlossen ist",
    "pump of the liquid cooler: {values}": "Pumpe der Wasserkühlung: {values}",
    "fan of the liquid cooler: {values}": "Lüfter der Wasserkühlung: {values}",
    "display of the cooler: cpu, liquid, off or an image file":
        "Display des Kühlers: cpu, liquid (Kühlmittel), off (aus) oder eine Bilddatei",
    "install this copy for your user account, or update the installed one":
        "diese Kopie für das eigene Nutzerkonto installieren oder die installierte aktualisieren",
    "remove the program": "das Programm entfernen",
    "go back to the version before the last update": "zur Version vor der letzten Aktualisierung zurückgehen",
    "look for a newer version": "nach einer neueren Version sehen",
    "download and install the newest version": "die neueste Version herunterladen und installieren",
    "once: unlock fan control and more sensors (asks for the administrator password)":
        "einmalig: Lüftersteuerung und weitere Sensoren freischalten (fragt nach dem Administratorpasswort)",
    "install what the displays of some coolers need": "installieren, was die Displays mancher Kühler brauchen",
    "check this machine and explain what is missing": "diesen Rechner prüfen und erklären, was fehlt",
    "control the cooling service": "den Kühlungsdienst steuern",
    "return all fans to their automatic control": "alle Lüfter an ihre Automatik zurückgeben",
    "answer yes to every question": "jede Frage mit Ja beantworten",
    "only show what would be done": "nur zeigen, was getan würde",
    "do not set up the cooling service": "den Kühlungsdienst nicht einrichten",
    "no entry in the application menu": "kein Eintrag im Anwendungsmenü",
    "skip everything that needs administrator rights": "alles auslassen, was Administratorrechte braucht",
    "with --uninstall: remove the settings too": "mit --uninstall: auch die Einstellungen entfernen",
    "go on where the program would refuse": "weitermachen, wo das Programm sich weigern würde",
    # texts of argparse itself
    "usage: ": "Aufruf: ",
    "%(prog)s: error: %(message)s\n": "%(prog)s: %(message)s\n",
    "argument %(argument_name)s: %(message)s": "%(argument_name)s: %(message)s",
    "expected one argument": "hier fehlt ein Wert",
    "invalid %(type)s value: %(value)r": "%(value)r ist kein gültiger Wert",
    "unrecognized arguments: %s": "unbekannte Angaben: %s",
    "invalid choice: %(value)r (choose from %(choices)s)": "%(value)r geht hier nicht, möglich sind: %(choices)s",
    "ignored explicit argument %r": "der Wert %r gehört hier nicht hin",

    "{a} and {b} cannot be combined": "{a} und {b} gehen nicht zusammen",
    "{a} needs {b}": "{a} braucht {b}",
    "--limit must be between {low} and {high}": "--limit muss zwischen {low} und {high} liegen",

    # --service-ctl, --list-devices, --set, --pump, --fan, --display (cli.py)
    "The cooling service is running (process {pid}).": "Der Kühlungsdienst läuft (Prozess {pid}).",
    "It failed: journalctl --user -u cpuinfo shows why.": "Er ist gescheitert: journalctl --user -u cpuinfo zeigt, warum.",
    "It is not set up. It starts by itself as soon as a fan is controlled.":
        "Er ist nicht eingerichtet. Er startet von selbst, sobald ein Lüfter gesteuert wird.",
    "No cooler, fan or pump found that the system knows.":
        "Das System kennt hier keinen Kühler, keinen Lüfter und keine Pumpe.",
    "only monitored": "wird nur überwacht",
    "can be controlled": "lässt sich steuern",
    "flow sensor": "Durchfluss",
    "Started with sudo: settings cannot be changed here.":
        "Mit sudo gestartet: Einstellungen lassen sich hier nicht ändern.",
    "The settings were written by a newer version of cpuinfo and are not changed.":
        "Die Einstellungen stammen von einer neueren cpuinfo-Version und werden nicht geändert.",
    "The settings file cannot be read, so it is not overwritten.":
        "Die Einstellungsdatei ist nicht lesbar, darum wird sie nicht überschrieben.",
    "Saving failed: {error}": "Speichern fehlgeschlagen: {error}",
    "Saved: {what}": "Gespeichert: {what}",
    "The cooling service is not running, so nothing changes yet. {detail}":
        "Der Kühlungsdienst läuft nicht, darum ändert sich noch nichts. {detail}",
    "--set needs DEV:CHANNEL=VALUE, for example 0:fan2=quiet. --list-devices shows the names.":
        "--set braucht DEV:CHANNEL=VALUE, zum Beispiel 0:fan2=quiet. --list-devices zeigt die Namen.",
    "There is no device {name}. --list-devices shows all of them.":
        "Es gibt kein Gerät {name}. --list-devices zeigt alle.",
    "{name} fits several devices: {list}": "{name} passt auf mehrere Geräte: {list}",
    "{device} has no channel {name}, only: {list}": "{device} hat keinen Kanal {name}, nur: {list}",
    "No liquid cooler with a controllable pump found. --list-devices shows what there is.":
        "Keine Wasserkühlung mit steuerbarer Pumpe gefunden. --list-devices zeigt, was da ist.",
    "No liquid cooler with a controllable fan found. --list-devices shows what there is.":
        "Keine Wasserkühlung mit steuerbarem Lüfter gefunden. --list-devices zeigt, was da ist.",
    "{value} is not possible here: auto, quiet, normal, cool or 20 to 100":
        "{value} geht hier nicht: auto, quiet, normal, cool oder 20 bis 100",
    "{channel} must run at {n} % at least": "{channel} muss mit mindestens {n} % laufen",
    "It is not known what is connected to {channel}: add --role fan or --role pump.":
        "Es ist nicht bekannt, was an {channel} angeschlossen ist: --role fan oder --role pump angeben.",
    "What is connected to {channel}?": "Was ist an {channel} angeschlossen?",
    "Not sure": "Unklar",
    "Take control of {channel} on {device}? Automatic control is restored when cpuinfo stops.":
        "{channel} an {device} steuern? Die Automatik gilt wieder, sobald cpuinfo endet.",
    "Nothing was changed.": "Es wurde nichts geändert.",
    "No cooler with a display found.": "Kein Kühler mit Display gefunden.",
    "CPU temperature": "CPU-Temperatur",
    "liquid temperature": "Kühlmitteltemperatur",
    "{device}, display: {what}": "{device}, Display: {what}",
    "Pictures need the Python package Pillow. Install it with: {command} --install-deps":
        "Bilder brauchen das Python-Paket Pillow. Installieren mit: {command} --install-deps",
    "{file} is not a readable image: {error}": "{file} ist kein lesbares Bild: {error}",

    # start of the live view (cli.py, ui/app.py)
    "The live view needs a real terminal, but TERM is not set or 'dumb'.":
        "Die Live-Ansicht braucht ein richtiges Terminal, aber TERM ist nicht gesetzt oder 'dumb'.",
    "The live view cannot start: this system does not know how to control a terminal of type {name}.":
        "Die Live-Ansicht kann nicht starten: Dieses System weiß nicht, wie ein Terminal der Art {name} zu steuern ist.",
    "Fan control left over from an earlier run was returned to automatic.":
        "Eine von früher übrig gebliebene Lüftersteuerung wurde auf Automatik zurückgestellt.",
    "Fans left over from an earlier run could not be returned to automatic: {detail}":
        "Von früher übrig gebliebene Lüfter ließen sich nicht auf Automatik zurückstellen: {detail}",
    "not installed: python3 {path} --install": "nicht installiert: python3 {path} --install",

    # one-shot output (oneshot.py)
    "power not readable (run once: {command} --setup)": "Stromverbrauch gesperrt (einmalig: {command} --setup)",
    "no temperature sensor": "kein Temperatursensor",
    "System {watt} W (battery)": "System {watt} W (Akku)",
    "asleep": "schläft",
    "PCIe to the card {down}/s, back {up}/s": "PCIe zur Karte {down}/s, zurück {up}/s",
    "writes {n} tokens/s": "schreibt {n} Token/s",
    "reads {n} tokens/s": "liest {n} Token/s",
    "Load average": "Load",
    "reads {read}/s, writes {write}/s": "liest {read}/s, schreibt {write}/s",
    "receives {down}/s, sends {up}/s": "empfängt {down}/s, sendet {up}/s",

    # warnings (werte.py)
    "CPU slows down because of heat": "CPU bremst wegen Hitze",
    "CPU {temp}, at its thermal limit": "CPU {temp}, an ihrer Temperaturgrenze",
    "{device}: the pump reports 0 RPM": "{device}: Die Pumpe meldet 0 U/min",
    "Cooling service is not running, {program} controls fans": "Kühlungsdienst läuft nicht, {program} steuert Lüfter",
    "Cooling service is not running, see page 5": "Kühlungsdienst läuft nicht, siehe Seite 5",
    "{gpu}: VRAM full": "{gpu}: VRAM voll",
    "RAM almost full, only {size} left": "RAM fast voll, nur noch {size} frei",
    "Programs are waiting for RAM": "Programme warten auf RAM",
    "{folder} almost full, only {size} left": "{folder} fast voll, nur noch {size} frei",

    # stress test (ui/app.py, ui/chrome.py)
    "Load could not be started on CPU {n}: too many processes or too little memory":
        "Last ließ sich auf CPU {n} nicht starten: zu viele Prozesse oder zu wenig Speicher",
    "Press L again to load all cores. The load stops by itself at {limit} °C.":
        "Noch einmal L drücken für Volllast auf allen Kernen. Bei {limit} °C endet sie von selbst.",
    "Load is running, L stops it": "Last läuft, L beendet sie",
    "Load on {a} of {b} cores for {time}": "Last auf {a} von {b} Kernen seit {time}",
    "stops at {limit} °C": "Abschaltung bei {limit} °C",
    "stops after {n} s": "endet nach {n} s",

    # frame of the screen (ui/chrome.py, ui/keys.py, ui/draw.py)
    "not available on this hardware": "auf dieser Hardware nicht verfügbar",
    "nothing to show": "nichts anzuzeigen",
    "window too small (need {w}×{h})": "Fenster zu klein (nötig: {w}×{h})",
    "Load average {values}": "Load {values}",
    "{n} running": "{n} aktiv",
    "+{n} more": "+{n} weitere",
    "Help": "Hilfe",
    "Open box": "Kasten öffnen",
    "Time span": "Zeitraum",
    "Full load": "Volllast",
    "Sort": "Sortieren",
    "Tree": "Baum",
    "Columns": "Spalten",
    "End process": "Prozess beenden",
    "Quit": "Ende",
    "Back": "zurück",
    "Page down": "weiter",
    "Page up": "zurück",
    "Next page": "nächste Seite",
    "Enter on/off, Esc done": "Enter an/aus, Esc fertig",
    "Enter choose, Esc cancel": "Enter ausführen, Esc abbrechen",
    "Enter done  Esc cancel": "Enter fertig  Esc abbrechen",
    "F3 next match": "F3 nächster Treffer",
    "ended, last known state": "beendet, letzter Stand",
    "{time} ago": "vor {time}",
    "now": "jetzt",
    "No graphics card found.": "Keine Grafikkarte gefunden.",
    "No llama-server is running.": "Es läuft kein llama-server.",
    "This machine does not measure its power consumption.": "Dieser Rechner misst seinen Stromverbrauch nicht.",
    "No cooler, fan or board sensor found.": "Kein Kühler, Lüfter oder Board-Sensor gefunden.",
}

# (singular msgid, plural msgid) -> (German singular, German plural)
MEHRZAHL = {
    ("{active} of {n} slot active", "{active} of {n} slots active"):
        ("{active} von {n} Slot aktiv", "{active} von {n} Slots aktiv"),
    ("{gpu}: {n} transfer error on PCIe", "{gpu}: {n} transfer errors on PCIe"):
        ("{gpu}: {n} Übertragungsfehler auf PCIe", "{gpu}: {n} Übertragungsfehler auf PCIe"),
    ("{n} thread", "{n} threads"): ("{n} Thread", "{n} Threads"),
    ("{n} graphics card", "{n} graphics cards"): ("{n} Grafikkarte", "{n} Grafikkarten"),
    ("{n} more graphics card", "{n} more graphics cards"): ("{n} weitere Grafikkarte", "{n} weitere Grafikkarten"),
}

# msgids that read the same in both languages
GLEICH = frozenset((
    "Details",
))
