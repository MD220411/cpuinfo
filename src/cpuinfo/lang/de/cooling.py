"""German catalog fragment: cooling model, fan control, service, LCD."""

from __future__ import annotations

# msgid (the English source text) -> German text. Shared terms live in core.py and are not repeated here.
TEXTE = {
    # devices and channels (cooling/treiber.py, cooling/modell.py)
    "Fan {n}": "Lüfter {n}",
    "Motherboard ({chip})": "Hauptplatine ({chip})",
    "Motherboard sensors ({chip})": "Sensoren der Hauptplatine ({chip})",
    "Power supply (Corsair)": "Netzteil (Corsair)",
    "Fan (pwm-fan)": "Lüfter (pwm-fan)",
    "Laptop fan (Dell)": "Laptop-Lüfter (Dell)",
    "Laptop fan (ThinkPad)": "Laptop-Lüfter (ThinkPad)",
    "Laptop fan (Chromebook)": "Laptop-Lüfter (Chromebook)",

    # what to know before taking over a channel (cooling/treiber.py)
    "This device has no automatic mode. When cpuinfo stops, the channel returns to the speed it has now, or to "
    "full speed.":
        "Dieses Gerät hat keinen automatischen Modus. Wenn cpuinfo endet, bekommt der Kanal wieder die jetzige "
        "Einstellung oder läuft mit voller Drehzahl.",
    "This overwrites the fan configuration stored in the device (as set with aquasuite). It is not reverted.":
        "Das überschreibt die im Gerät gespeicherte Lüfterkonfiguration (aus aquasuite). Sie wird nicht "
        "wiederhergestellt.",
    "The hub currently runs its own fan curve. After cpuinfo that curve is gone until the hub is power-cycled.":
        "Der Hub regelt derzeit mit seiner eigenen Lüfterkurve. Nach cpuinfo ist diese Kurve weg, bis der Hub "
        "einmal stromlos war.",
    "Laptop fan control through the BIOS interface can cause short freezes, switches all fans at once and knows "
    "only a few speed steps.":
        "Die Lüftersteuerung über die BIOS-Schnittstelle des Laptops kann kurze Aussetzer verursachen, schaltet "
        "alle Lüfter gemeinsam und kennt nur wenige Drehzahlstufen.",
    "This channel is already in manual mode (BIOS setting or another program). When cpuinfo stops it will be "
    "switched to the chip's automatic mode.":
        "Dieser Kanal steht schon auf manuell (BIOS-Einstellung oder ein anderes Programm). Wenn cpuinfo endet, "
        "wird er auf die Automatik des Chips gestellt.",
    "Control of this device has not been tested by the developers.":
        "Die Steuerung dieses Geräts wurde von den Entwicklern nicht getestet.",
    "The Aquaero assigns its fans to controllers of its own. Writing a speed replaces that assignment.":
        "Der Aquaero ordnet seinen Lüftern eigene Regler zu. Eine geschriebene Drehzahl ersetzt diese Zuordnung.",
    "The kernel already controls this fan by temperature.":
        "Der Kernel regelt diesen Lüfter bereits nach Temperatur.",
    "Fan control is switched off in the thinkpad_acpi module. It needs the module option fan_control=1.":
        "Die Lüftersteuerung ist im Modul thinkpad_acpi abgeschaltet. Es braucht die Moduloption fan_control=1.",

    # codes of the service (cooling/status.py)
    "no write access: run cpuinfo --setup": "keine Schreibrechte: cpuinfo --setup ausführen",
    "log out and back in (or reboot) to activate the new group":
        "ab- und wieder anmelden (oder neu starten), damit die neue Gruppe gilt",
    "this driver does not allow control on this board":
        "dieser Treiber erlaubt auf dieser Hauptplatine keine Steuerung",
    "device not found": "Gerät nicht gefunden",
    "the device did not accept the value": "das Gerät hat den Wert nicht angenommen",
    "the device did not accept the value ({detail})": "das Gerät hat den Wert nicht angenommen ({detail})",
    "this device is only monitored": "dieses Gerät wird nur überwacht",
    "this device switches all fans at once: set every fan of it, or none":
        "dieses Gerät schaltet alle Lüfter gemeinsam: alle seine Lüfter einstellen oder keinen",
    "already in manual mode (BIOS setting or another program): confirm the takeover first":
        "steht schon auf manuell (BIOS-Einstellung oder anderes Programm): Übernahme erst bestätigen",
    "run cpuinfo --install to update the service": "cpuinfo --install ausführen, um den Dienst zu aktualisieren",
    "another program keeps changing this channel, cpuinfo has let go of it":
        "ein anderes Programm ändert diesen Kanal ständig, cpuinfo hat ihn freigegeben",
    "{program} is running and controls fans too": "{program} läuft und steuert ebenfalls Lüfter",
    "temperature sensor lost: running at 100 %": "Temperatursensor ausgefallen: läuft mit 100 %",
    "CPU too hot: all controlled fans run at 100 %": "CPU zu heiß: alle gesteuerten Lüfter laufen mit 100 %",
    "the fan stands still although it should turn: running at 100 %":
        "der Lüfter steht, obwohl er drehen sollte: Ansteuerung mit 100 %",
    "liquidctl is missing: run cpuinfo --install-deps": "liquidctl fehlt: cpuinfo --install-deps ausführen",
    "this device needs a newer liquidctl: run cpuinfo --install-deps":
        "dieses Gerät braucht ein neueres liquidctl: cpuinfo --install-deps ausführen",
    "run cpuinfo --install-deps": "cpuinfo --install-deps ausführen",
    "the display does not answer": "das Display antwortet nicht",
    "no image chosen for the display": "kein Bild für das Display gewählt",
    "Pillow is missing: run cpuinfo --install-deps": "Pillow fehlt: cpuinfo --install-deps ausführen",
    "no usable font for the display: install DejaVu Sans":
        "keine brauchbare Schrift für das Display: DejaVu Sans installieren",
    "the hub detects no fan on this connector": "der Hub erkennt an diesem Anschluss keinen Lüfter",
    "the module thinkpad_acpi must be loaded with fan_control=1":
        "das Modul thinkpad_acpi muss mit fan_control=1 geladen werden",
    "the kernel already controls this fan by temperature": "der Kernel regelt diesen Lüfter bereits nach Temperatur",

    # start and stop of the service (dienstctl.py)
    "The cooling service is running.": "Der Kühlungsdienst läuft.",
    "The cooling service is running. If your session does not start programs from {dir}, add this line to its "
    "start-up: {line}":
        "Der Kühlungsdienst läuft. Falls die Sitzung keine Programme aus {dir} startet, diese Zeile in ihren "
        "Autostart eintragen: {line}",
    "The cooling service has nothing to do yet and has ended.":
        "Der Kühlungsdienst hat noch nichts zu tun und hat sich beendet.",
    "The cooling service did not start. Its messages are in {file}.":
        "Der Kühlungsdienst ist nicht gestartet. Seine Meldungen stehen in {file}.",
    "The cooling service is not running.": "Der Kühlungsdienst läuft nicht.",
    "The cooling service was stopped.": "Der Kühlungsdienst wurde beendet.",
    "The cooling service (process {pid}) could not be stopped.":
        "Der Kühlungsdienst (Prozess {pid}) ließ sich nicht beenden.",
    "Process {pid} is not a cpuinfo service and was left alone.":
        "Prozess {pid} ist kein cpuinfo-Dienst und wurde nicht angetastet.",
    "systemctl failed: {detail}": "systemctl ist gescheitert: {detail}",
    "Install first: {command} --install": "Zuerst installieren: {command} --install",
    "Run this as your normal user, without sudo.": "Bitte als normaler Nutzer ausführen, ohne sudo.",
}

# (singular msgid, plural msgid) -> (German singular, German plural)
MEHRZAHL = {
}

# msgids that read the same in both languages
GLEICH = frozenset((
))
