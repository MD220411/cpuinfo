"""Micro targets of system.py: one measuring tick of System, and the sensors alone."""

from __future__ import annotations

import sys
import time


def system(optionen: list):
    """System.messen() with ticks one second apart on its own clock, so that every interval counts as in real use.

    --hdd also reads rotating drives (this can wake them up), --quiet measures a page without sensors."""
    from cpuinfo.system import System
    bedarf = {"sensoren"}
    for option in list(optionen):
        if option == "--hdd":
            bedarf.add("hdd")
        elif option == "--quiet":
            bedarf.discard("sensoren")
        else:
            raise SystemExit(f"system: unknown option {option} (known: --hdd, --quiet)")
    jetzt = [time.monotonic()]
    ziel = System(uhr=lambda: jetzt[0])

    def tick():
        jetzt[0] += 1.0
        ziel.messen(bedarf)
    return tick


def sensoren(optionen: list):
    """Every sensor of the system pages one after the other; the cost of each driver goes to stderr first.

    Rotating drives are left out. Many drivers read the whole chip when one value is older than a second, so the
    first reading after a pause is the one that counts."""
    from cpuinfo.system import finde_sensoren
    if optionen:
        raise SystemExit("sensoren: no options")
    alle = [s for s in finde_sensoren() if s.rolle != "hdd"]
    if not alle:
        raise SystemExit("sensoren: none found")
    jetzt, kosten = 0.0, {}
    for _runde in range(5):
        jetzt += 1000.0
        for sensor in alle:
            beginn = time.thread_time()
            sensor.messen(jetzt, True)
            chip = kosten.setdefault(sensor.chip.partition("@")[0], [0, 0.0, 0.0])
            dauer = (time.thread_time() - beginn) * 1000
            chip[0] += 1
            chip[1] += dauer
            chip[2] = max(chip[2], dauer)
        time.sleep(1.2)
    for name, (anzahl, summe, laengste) in sorted(kosten.items(), key=lambda paar: -paar[1][1]):
        print(f"sensoren: {name}: {anzahl // 5} values, {summe / 5:.3f} ms CPU per round, slowest {laengste:.3f} ms",
              file=sys.stderr)

    def runde():
        nonlocal jetzt
        jetzt += 1000.0
        for sensor in alle:
            sensor.messen(jetzt, True)
    return runde


ZIELE = {"system": system, "sensoren": sensoren}
