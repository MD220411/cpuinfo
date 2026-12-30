"""Micro targets of the I/O layer: one sensor value through a kept descriptor, and by open/read/close."""

from __future__ import annotations

import glob


def _datei(optionen: list) -> str:
    """The file to read: --file PATH (below the root), else the first temperature input of any hwmon chip."""
    from cpuinfo import paths
    if "--file" in optionen:
        stelle = optionen.index("--file")
        if stelle + 1 >= len(optionen):
            raise SystemExit("leser: --file needs a path")
        pfad = optionen[stelle + 1]
        del optionen[stelle:stelle + 2]
        return paths.ROOT + pfad if pfad.startswith("/") else pfad
    from cpuinfo import hwmon
    for chip in hwmon.scan():
        for _, _, pfad in chip.temps:
            return pfad
    for pfad in sorted(glob.glob(f"{paths.SYS}/class/thermal/thermal_zone*/temp")):
        return pfad
    return f"{paths.PROC}/uptime"       # a machine without any sensor still has this


def _keine_weiteren(optionen: list):
    if optionen:
        raise SystemExit(f"leser: unknown option {optionen[0]} (known: --file PATH)")


def leser(optionen: list):
    """Leser.roh(): one pread on the descriptor that the pool keeps open."""
    from cpuinfo import sysfs
    pfad = _datei(optionen)
    _keine_weiteren(optionen)
    einer = sysfs.leser(pfad)
    if einer is None:
        raise SystemExit(f"leser: cannot open {pfad}")
    return einer.roh


def lies(optionen: list):
    """sysfs.lies(): open, read, close for every value. The comparison for 'leser'."""
    from cpuinfo import sysfs
    pfad = _datei(optionen)
    _keine_weiteren(optionen)
    return lambda: sysfs.lies(pfad)


ZIELE = {"leser": leser, "lies": lies}
