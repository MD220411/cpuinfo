"""German catalog fragment: TUI memory page."""

from __future__ import annotations

# msgid (the English source text) -> German text. Shared terms live in core.py and are not repeated here.
TEXTE = {
    "Memory + Network": "Speicher + Netz",
    "none": "keiner",
    "reads {rate}/s": "liest {rate}/s",
    "writes {rate}/s": "schreibt {rate}/s",
    "{n} % active": "{n} % aktiv",
    "total ↓ {down}  ↑ {up}": "gesamt ↓ {down}  ↑ {up}",
    "Wait time": "Wartezeit",
    "Programs": "Programme",
    "Shared": "geteilt",
    "File cache": "Datei-Cache",
    "Waiting to be written": "noch zu schreiben",
    "Free": "frei",
    "Free on demand": "bei Bedarf frei",
    "Locked in RAM": "festgehalten",
    "Processes by RAM": "Prozesse nach RAM",
}

# (singular msgid, plural msgid) -> (German singular, German plural)
MEHRZAHL = {
}

# msgids that read the same in both languages
GLEICH = frozenset((
    "Cache {size}", "Kernel",
))
