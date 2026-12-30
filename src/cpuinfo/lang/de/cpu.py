"""German catalog fragment: CPU backend: topology, temperature, power, stress test."""

from __future__ import annotations

# msgid (the English source text) -> German text. Shared terms live in core.py and are not repeated here.
TEXTE = {
    # cpu_topo.py
    "C{n}": "K{n}",
    "Unknown CPU": "Unbekannte CPU",

    # stress.py
    "No CPU temperature sensor: run the load for {n} s without thermal protection? (y/N)":
        "Kein CPU-Temperatursensor: Last {n} s lang ohne Überhitzungsschutz laufen lassen? (j/N)",
    "Load stopped automatically after {time} s: {temp} °C reached (limit {limit} °C)":
        "Last nach {time} s automatisch gestoppt: {temp} °C erreicht (Limit {limit} °C)",
    "This CPU is designed to run at its limit under full load; this alone does not mean the cooler is faulty. "
    "Use --limit to choose another cut-off.":
        "Diese CPU ist dafür gebaut, unter Volllast an ihrer Grenze zu laufen; das allein heißt nicht, dass der "
        "Kühler defekt ist. Mit --limit lässt sich eine andere Abschalttemperatur wählen.",
    "Load not started: the CPU is already at {temp} °C (limit {limit} °C)":
        "Last nicht gestartet: Die CPU hat schon {temp} °C (Limit {limit} °C)",
    "Load stopped: the window hung, nobody watched the temperature during that time":
        "Last gestoppt: Das Fenster hing, so lange war die Temperatur unbewacht",
    "No more load: the temperature sensor does not answer.":
        "Keine weitere Last: Der Temperatursensor antwortet nicht.",
    "Load stopped: the temperature sensor no longer answers.":
        "Last gestoppt: Der Temperatursensor antwortet nicht mehr.",
    "Load stopped: the temperature sensor did not react to the load.":
        "Last gestoppt: Der Temperatursensor hat nicht auf die Last reagiert.",
    "Load stopped after {n} s: without a temperature sensor it must not run longer.":
        "Last nach {n} s gestoppt: Ohne Temperatursensor darf sie nicht länger laufen.",
    "Load could not be pinned to CPU {n} (restricted cpuset)":
        "Last ließ sich nicht an CPU {n} binden (eingeschränktes Cpuset)",
}

# (singular msgid, plural msgid) -> (German singular, German plural)
MEHRZAHL = {
}

# msgids that read the same in both languages
GLEICH = frozenset((
))
