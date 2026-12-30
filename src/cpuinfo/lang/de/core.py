"""German catalog fragment: shared vocabulary, number and date patterns, key names."""

from __future__ import annotations

# msgid (the English source text) -> German text. The wording follows the original German program.
# A msgid that is listed here is never repeated in another fragment.
TEXTE = {
    # yes/no prompts: the letter that i18n.ja_tasten() accepts besides "y"
    "y": "j",

    # dates, durations, proportions
    "%b %d": "%d.%m.",
    "%Y-%m-%d": "%d.%m.%Y",
    "Mon Tue Wed Thu Fri Sat Sun": "Mo Di Mi Do Fr Sa So",
    "d": "T",
    "{a} of {b}": "{a} von {b}",

    # units
    "RPM": "U/min",

    # glossary
    "Liquid": "Kühlmittel",
    "Fan": "Lüfter",
    "Pump": "Pumpe",
    "Power": "Leistung",
    "Load": "Last",
    "Cooling": "Kühlung",
    "Memory": "Speicher",
    "Overview": "Übersicht",
    "Temperature": "Temperatur",
    "Cores": "Kerne",
    "Core": "Kern",
    "Clock": "Takt",
    "Usage": "Auslastung",
    "Uptime": "Laufzeit",
    "Process": "Prozess",
    "Processes": "Prozesse",
    "Drive": "Laufwerk",
    "Drives": "Laufwerke",
    "Network": "Netz",
    "Service": "Dienst",
    "Consumption": "Verbrauch",
    "Warning": "Warnung",
    "Search": "Suche",
    "User": "Nutzer",
    "Command": "Befehl",
    "unknown": "unbekannt",
    "untested": "ungetestet",
    "read-only": "nur lesbar",
    "quiet": "leise",
    "cool": "kühl",
    "off": "aus",
    "on": "an",
    "yes": "ja",
    "no": "nein",

    # key names
    "PgUp": "Bild↑",
    "PgDn": "Bild↓",
    "Home": "Pos1",
    "Del": "Entf",
    "Space": "Leertaste",
    "Scroll": "blättern",
    "Ctrl+C": "Strg+C",
}

# (singular msgid, plural msgid) -> (German singular, German plural)
MEHRZAHL = {
    ("{n} process", "{n} processes"): ("{n} Prozess", "{n} Prozesse"),
}

# msgids that read the same in both languages
GLEICH = frozenset((
    "CPU", "GPU", "VRAM", "RAM", "LLM", "PID", "normal", "auto",
    "Display", "Swap", "Threads", "Filter", "in {time}",
))
