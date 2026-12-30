"""German catalog fragment: TUI CPU and power pages."""

from __future__ import annotations

# msgid (the English source text) -> German text. Shared terms live in core.py and are not repeated here.
TEXTE = {
    # sensors and cores (sec_cpu.py)
    "No CPU temperature sensor ({reason})": "Kein CPU-Temperatursensor ({reason})",
    "virtual machine": "virtuelle Maschine",
    "no driver": "kein Treiber",
    "The CPU temperature sensor does not answer": "Der CPU-Temperatursensor antwortet nicht",
    "This sensor (~) does not follow the CPU temperature reliably":
        "Dieser Sensor (~) folgt der CPU-Temperatur nicht zuverlässig",
    "throttled by heat": "bremst wegen Hitze",
    "{n} sensors {low}-{high} °C": "{n} Sensoren {low}-{high} °C",
    "Socket {n}": "Sockel {n}",
    "Other cores": "Übrige Kerne",
    "Load of thread {n}": "Last {n}. Thread",
    "LOAD": "LAST",
    "Load core": "Kern belasten",
    "CPU load": "CPU-Last",
    "CPU power": "CPU-Leistung",
    "more": "mehr",
    "less": "weniger",

    # power (sec_power.py)
    "limit {watt} W": "Grenze {watt} W",
    "cores {watt} W": "Kerne {watt} W",
    "CPU power is locked, enable it with: {command} --setup": "CPU-Watt gesperrt, freigeben: {command} --setup",
    "System (battery)": "System (Akku)",
    "Energy": "Verbrauch",
    "Average": "Durchschnitt",
    "average {watt} W": "Schnitt {watt} W",
    "Projection": "hochgerechnet",
    "{energy} kWh per day": "{energy} kWh am Tag",
    "{gpu} in total": "{gpu} insgesamt",
    "CPU cores": "CPU-Kerne",
    "Whole system": "Gesamtes System",
    "History": "Verlauf",
    "Processes by power": "Prozesse nach Watt",
}

# (singular msgid, plural msgid) -> (German singular, German plural)
MEHRZAHL = {
    ("GPU power", "GPU power of {n} cards together"): ("GPU-Leistung", "GPU-Leistung von {n} Karten zusammen"),
}

# msgids that read the same in both languages
GLEICH = frozenset((
    "container", "Reset",
))
