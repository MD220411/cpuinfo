"""German catalog fragment: memory, disks, network, board sensors, one-shot output."""

from __future__ import annotations

# msgid (the English source text) -> German text. Shared terms live in core.py and are not repeated here.
TEXTE = {
    # names of sensors
    "Board fan {n}": "Board-Lüfter {n}",
    "Motherboard": "Mainboard",
    "Chipset": "Chipsatz",
    "Wi-Fi": "WLAN",
    "Battery": "Akku",
}

# (singular msgid, plural msgid) -> (German singular, German plural)
MEHRZAHL = {
}

# msgids that read the same in both languages
GLEICH = frozenset((
    "NVMe", "SSD", "HDD", "VRM", "Ethernet", "System (ACPI)",
))
