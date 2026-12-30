"""German catalog fragment: GPU backends."""

from __future__ import annotations

# msgid (the English source text) -> German text. Shared terms live in core.py and are not repeated here.
TEXTE = {
    # hints in the GPU box (basis.HINWEISE)
    "Install the NVIDIA driver for full telemetry": "Für alle Messwerte den NVIDIA-Treiber installieren",
    "NVIDIA telemetry needs the NVML library (libnvidia-ml); cpuinfo --doctor names the package":
        "NVIDIA-Messwerte brauchen die NVML-Bibliothek (libnvidia-ml); cpuinfo --doctor nennt das Paket",
    "The NVIDIA library does not answer; after a driver update a reboot usually helps":
        "Die NVIDIA-Bibliothek antwortet nicht; nach einem Treiber-Update hilft meist ein Neustart",
    # throttle reasons (basis.DROSSEL_TEXTE)
    "Current limit": "Stromgrenze",
    "Power limit": "Leistungsgrenze",
    "Power supply": "Netzteil",
}

# (singular msgid, plural msgid) -> (German singular, German plural)
MEHRZAHL = {
}

# msgids that read the same in both languages
GLEICH = frozenset((
    "Hardware",
))
