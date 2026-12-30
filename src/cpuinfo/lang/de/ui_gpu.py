"""German catalog fragment: TUI GPU page."""

from __future__ import annotations

# msgid (the English source text) -> German text. Shared terms live in core.py and are not repeated here.
TEXTE = {
    # kinds of cards
    "dedicated": "eigenständig",
    "integrated": "integriert",
    "part of the SoC": "Teil des SoC",
    "virtual": "virtuell",

    # title line and hints
    "throttled: {reasons}": "bremst: {reasons}",
    "own processes only": "nur eigene Prozesse",
    "share of time awake": "Anteil der Zeit wach",
    "Values follow when a program wakes the card; cpuinfo lets it sleep.":
        "Werte gibt es, sobald ein Programm die Karte weckt; cpuinfo lässt sie schlafen.",
    "The driver {name} reports no measurements.": "Der Treiber {name} meldet keine Messwerte.",
    "No driver is loaded for this card.": "Für diese Karte ist kein Treiber geladen.",
    "No supported GPU found": "Keine unterstützte Grafikkarte gefunden",

    # values
    "VRAM clock": "VRAM-Takt",
    "VRAM access": "VRAM-Zugriff",
    "VRAM temperature": "VRAM-Temperatur",
    "of the system RAM": "vom RAM des Systems",
    "{size} of the system RAM": "{size} vom RAM des Systems",
    "PCIe to the card": "PCIe zur Karte",
    "PCIe from the card": "PCIe zurück",
    "adjustable {low}-{high} W": "einstellbar {low}-{high} W",
    "since the driver started": "seit Treiberstart",
    "since cpuinfo started": "seit Programmstart",
    "throttles at": "bremst ab",
    "PCIe possible": "PCIe möglich",
    "PCIe errors": "PCIe-Fehler",
    "Driver": "Treiber",
    "Type": "Art",
    "Address": "Adresse",

    # page
    "Graphics cards": "Grafikkarten",
    "Select card": "Karte wählen",
    "{gpu} load": "{gpu}-Last",
    "{gpu} temperature": "{gpu}-Temperatur",
    "{gpu} power": "{gpu}-Leistung",
    "{gpu} memory": "{gpu}-Speicher",
    "Processes on {gpu}": "Prozesse auf {gpu}",
    "Processes on the graphics card": "Prozesse auf der Grafikkarte",
    "none at the moment": "zurzeit keine",
}

# (singular msgid, plural msgid) -> (German singular, German plural)
MEHRZAHL = {
}

# msgids that read the same in both languages
GLEICH = frozenset((
    "Hotspot", "Encoder", "Decoder", "Reset",
))
