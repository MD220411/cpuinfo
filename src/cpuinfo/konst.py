"""Timing constants shared by the measuring code and the screen."""
# i18n: done

from __future__ import annotations

KONTROLLE = 0.1         # under load the temperature is checked this often
UNBEWACHT = 1.5         # the check may fail to appear for this long at most, then the load ends by itself
ZEITSTUFEN = 1, 5, 20, 60       # seconds per column of the curves
PCIE_TAKT = 0.15        # the PCIe counters wrap after 4 GB, at full traffic several times per second

LANGSAM = 5.0           # seconds between two readings of what changes rarely (fans, limits, link of a graphics card)
KUEHLUNG_TAKT = 2.0     # seconds between two looks at coolers and at the status of the service
PROZESSE_TAKT = 2.0     # seconds between two process scans while a page shows processes …
PROZESSE_SELTEN = 6.0   # … and otherwise: enough to notice a new llama-server
RUHE_FAKTOR = 3         # an unfocused terminal is refreshed this many times less often …
RUHE_HOECHSTENS = 5.0   # … but at least once in this many seconds
STICHPROBE = 0.3        # seconds between the two samples of --once
