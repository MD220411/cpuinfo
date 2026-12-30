"""German catalog fragment: TUI cooling page."""

from __future__ import annotations

# msgid (the English source text) -> German text. Shared terms live in core.py and are not repeated here.
TEXTE = {
    # the list (ui/sec_cooling.py)
    "Fans and pumps": "Lüfter und Pumpen",
    "Temperatures": "Temperaturen",
    "from {temp}": "ab {temp}",
    "Brightness": "Helligkeit",
    "Rotation": "Drehung",
    "Read values": "Werte lesen",
    "own picture": "eigenes Bild",
    "test": "Test",
    "not managed": "nicht gesteuert",
    "monitoring only": "nur Überwachung",
    "service: ok": "Dienst: ok",
    "service: fault": "Dienst: Störung",
    "service: not running": "Dienst: läuft nicht",
    "service: applying…": "Dienst: übernimmt …",
    "applying…": "übernimmt …",

    # keys of the page
    "Select": "Zeile",
    "Change": "ändern",
    "Source": "Quelle",
    "Pump or fan": "Pumpe/Lüfter",
    "Identify": "Zuordnen",
    "Forget": "vergessen",
    "all": "alle",
    "fewer": "weniger",

    # lines below the list
    "Always {n} %, 100 % from {temp} °C on ({source})": "Immer {n} %, ab {temp} °C 100 % ({source})",
    "Own picture: {command} --display FILE": "Eigenes Bild: {command} --display DATEI",
    "This connector only repeats the speed of the pump.": "Dieser Anschluss wiederholt nur die Drehzahl der Pumpe.",
    "auto: cpuinfo leaves this channel alone. A curve that was set before stays in the cooler until it loses power.":
        "auto: cpuinfo lässt diesen Kanal in Ruhe. Eine früher gesetzte Kurve bleibt im Kühler, bis er stromlos wird.",
    "auto: cpuinfo leaves this channel alone; the device decides.":
        "auto: cpuinfo lässt diesen Kanal in Ruhe, das Gerät entscheidet selbst.",
    "auto: the BIOS or the firmware controls this channel.": "auto: Das BIOS oder die Firmware regelt diesen Kanal.",
    "cpuinfo can only control all fans of this device together.":
        "cpuinfo kann alle Lüfter dieses Geräts nur gemeinsam steuern.",
    "The cooling service reads this device over USB only when you switch it on here.":
        "Der Kühlungsdienst liest dieses Gerät nur dann über USB aus, wenn es hier eingeschaltet ist.",
    "the cooling service is not running: {command} --service-ctl start":
        "der Kühlungsdienst läuft nicht: {command} --service-ctl start",
    "This device is set up but not found. A makes cpuinfo forget its settings.":
        "Dieses Gerät ist eingerichtet, aber nicht zu finden. Mit A vergisst cpuinfo seine Einstellungen.",

    # why a channel is only monitored
    "This is a sensor, there is nothing to control.": "Das ist ein Sensor, hier gibt es nichts zu steuern.",
    "The driver reports this speed but cannot change it. The BIOS setup may offer fan curves.":
        "Der Treiber meldet diese Drehzahl, kann sie aber nicht ändern. Vielleicht bietet das BIOS-Setup Lüfterkurven.",
    "Monitoring only: there is no way for cpuinfo to control this device.":
        "Nur Überwachung: cpuinfo kann dieses Gerät nicht steuern.",
    "Check the plug.": "Bitte den Stecker prüfen.",
    "There is nothing to do.": "Es ist nichts zu tun.",
    "Write 'options thinkpad_acpi fan_control=1' into a file in /etc/modprobe.d and restart the computer.":
        "Dazu 'options thinkpad_acpi fan_control=1' in eine Datei in /etc/modprobe.d schreiben und den Rechner neu "
        "starten.",
    "Laptop fans are left to the firmware, which protects the laptop.":
        "Laptop-Lüfter bleiben der Firmware überlassen, die den Laptop schützt.",
    "cpuinfo does not know this driver and therefore only reads.":
        "cpuinfo kennt diesen Treiber nicht und liest darum nur.",
    "To control it anyway, set \"force\": true for the device {id} in {file}.":
        "Wer trotzdem steuern will, setzt \"force\": true beim Gerät {id} in {file}.",

    # the questions before a takeover
    "{channel} now: {values}": "{channel} jetzt: {values}",
    "Driver: {name}": "Treiber: {name}",
    "Its steady speed looks like a pump.": "Die gleichmäßige Drehzahl spricht für eine Pumpe.",
    "This device switches all its fans together, so each of them has to be named.":
        "Dieses Gerät schaltet alle Lüfter gemeinsam, darum wird nach jedem einzeln gefragt.",
    "A pump must never stop. If you are not sure, the limits of a pump apply: at least {n} %.":
        "Eine Pumpe darf nie stehen bleiben. Bei „Unklar“ gelten die Grenzen einer Pumpe: mindestens {n} %.",
    "First find out which fan reacts": "Erst herausfinden, welcher Lüfter reagiert",
    "Take control of {channel} on {device}?": "{channel} an {device} steuern?",
    "Take control of all fans of {device}: {list}?": "Alle Lüfter an {device} steuern: {list}?",
    "This device switches them together: all of them or none.":
        "Dieses Gerät schaltet sie gemeinsam: alle oder keinen.",
    "It starts with \"{value}\", temperature source: {source}.": "Beginn mit „{value}“, Temperaturquelle: {source}.",
    "The lowest speed is {n} %.": "Nie weniger als {n} %.",
    "The cooler stores the curve and follows it by itself, also without cpuinfo, until it loses power.":
        "Der Kühler speichert die Kurve und regelt danach selbst, auch ohne cpuinfo, bis er stromlos wird.",
    "The cooling service does this in the background, also when this window is closed.":
        "Das macht der Kühlungsdienst im Hintergrund, auch wenn dieses Fenster geschlossen ist.",
    "When it stops, automatic control is restored.": "Wenn er endet, gilt wieder die Automatik.",
    "This channel is already in manual mode. When cpuinfo stops it runs at full speed, because the automatic mode of "
    "this driver is not known.":
        "Dieser Kanal steht schon auf manuell. Wenn cpuinfo endet, läuft er mit voller Drehzahl, denn die Automatik "
        "dieses Treibers ist nicht bekannt.",
    "This window is too small for the question. Nothing was changed.":
        "Dieses Fenster ist zu klein für die Frage. Es wurde nichts geändert.",
    "There is no temperature sensor that a fan curve could follow. Nothing was changed.":
        "Es gibt keinen Temperatursensor, dem eine Lüfterkurve folgen könnte. Es wurde nichts geändert.",
    "{program} is running and uses this device too. Two programs would work against each other: stop {program} first. "
    "Nothing was changed.":
        "{program} läuft und benutzt dieses Gerät ebenfalls. Zwei Programme würden gegeneinander arbeiten: erst "
        "{program} beenden. Es wurde nichts geändert.",
    "Let cpuinfo control the display of {device}?": "Soll cpuinfo das Display von {device} steuern?",
    "It starts with: {value}.": "Beginn mit: {value}.",
    "When the cooling service stops, the cooler shows its own picture again, or the display goes dark.":
        "Wenn der Kühlungsdienst endet, zeigt der Kühler wieder sein eigenes Bild, oder das Display wird dunkel.",

    # after the first answer
    "All fans of this device went back to automatic together.":
        "Alle Lüfter dieses Geräts laufen gemeinsam wieder automatisch.",
    "The driver itself says that this is the pump.": "Der Treiber selbst sagt, dass das die Pumpe ist.",
    "Fan, never let it stand still": "Lüfter, darf nie stehen bleiben",
    "Fan, may stand still while it is cool": "Lüfter, darf stehen, solange es kühl ist",
    "Name for {channel}": "Name für {channel}",
    "Name for {channel}, or leave it empty": "Name für {channel} (oder leer lassen)",

    # identify
    "Run {channel} on {device} at 100 % for a few seconds, to see which fan reacts?":
        "{channel} an {device} einige Sekunden mit 100 % laufen lassen, um zu sehen, welcher Lüfter reagiert?",
    "After that the channel is given back.": "Danach wird der Kanal zurückgegeben.",
    "{channel} runs at 100 % for a few seconds …": "{channel} läuft einige Sekunden mit 100 % …",
    "Cancel": "Abbrechen",
    "{channel} drives the fan measured as {fan}.": "{channel} treibt den Lüfter an, der als {fan} gemessen wird.",
    "No measured speed reacted to {channel}.": "Auf {channel} hat keine gemessene Drehzahl reagiert.",
    "Finding out which fan reacts is not possible: {reason}":
        "Welcher Lüfter reagiert, lässt sich nicht herausfinden: {reason}",
    "the driver already says which speed belongs to this channel":
        "der Treiber sagt schon, welche Drehzahl zu diesem Kanal gehört",
    "this device switches all its fans together": "dieses Gerät schaltet alle Lüfter gemeinsam",
    "the cooling service is not installed, that needs {command} --install":
        "der Kühlungsdienst ist nicht installiert, dafür braucht es {command} --install",
    "the cooling service did not answer": "der Kühlungsdienst hat nicht geantwortet",
}

# (singular msgid, plural msgid) -> (German singular, German plural)
MEHRZAHL = {
    ("{n} more connector, U shows it", "{n} more connectors, U shows them"):
        ("{n} weiterer Anschluss, U zeigt ihn", "{n} weitere Anschlüsse, U zeigt sie"),
}

# msgids that read the same in both languages
GLEICH = frozenset((
    "CPU+GPU", "Name",
))
