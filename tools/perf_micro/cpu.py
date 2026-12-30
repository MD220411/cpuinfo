"""Micro targets of the CPU backend: one measuring tick, the guard's temperature read, the power counters."""

from __future__ import annotations


def _keine_weiteren(ziel: str, optionen: list, bekannt: str):
    if optionen:
        raise SystemExit(f"{ziel}: unknown option {optionen[0]} (known: {bekannt or 'none'})")


def monitor(optionen: list):
    """Monitor.messen(). --kerne 0|1: without or with the sensors of the single cores (default 1)."""
    from cpuinfo.cpu import Monitor
    kerne = "1"
    if "--kerne" in optionen:
        stelle = optionen.index("--kerne")
        kerne = optionen[stelle + 1] if stelle + 1 < len(optionen) else ""
        if kerne not in ("0", "1"):
            raise SystemExit("monitor: --kerne needs 0 or 1")
        del optionen[stelle:stelle + 2]
    _keine_weiteren("monitor", optionen, "--kerne 0|1")
    einer = Monitor()
    mit = kerne == "1"
    return lambda: einer.messen(kerne=mit)


def wache(optionen: list):
    """Monitor.paket_temp(): what the load guard reads ten times a second."""
    from cpuinfo.cpu import Monitor
    _keine_weiteren("wache", optionen, "")
    return Monitor().paket_temp


def drossel(optionen: list):
    """Monitor.gebremst(): the throttle counters, once a second."""
    from cpuinfo.cpu import Monitor
    _keine_weiteren("drossel", optionen, "")
    return Monitor().gebremst


def strom(optionen: list):
    """Strom.messen() with a clock that jumps 1 s per call, so that every call reads the counters."""
    from cpuinfo.power import Strom
    _keine_weiteren("strom", optionen, "")
    zeit = [0.0]

    def uhr():
        zeit[0] += 1.0
        return zeit[0]
    return Strom(uhr).messen


ZIELE = {"monitor": monitor, "wache": wache, "drossel": drossel, "strom": strom}
