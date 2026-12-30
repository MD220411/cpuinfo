"""Micro targets of the process table and the curve history."""

from __future__ import annotations

import os
import sys
import time

ZEILEN = 45         # rows of the process list on a 180x50 terminal


def _nimm(optionen: list, name: str, vorgabe: str) -> str:
    if name not in optionen:
        return vorgabe
    stelle = optionen.index(name)
    if stelle + 1 >= len(optionen):
        raise SystemExit(f"scan: {name} needs a value")
    wert = optionen[stelle + 1]
    del optionen[stelle:stelle + 2]
    return wert


def _zahl(optionen: list, name: str, vorgabe: int) -> int:
    try:
        return int(_nimm(optionen, name, str(vorgabe)))
    except ValueError:
        raise SystemExit(f"scan: {name} needs a number")


def scan(optionen: list):
    """Prozesse.messen(): --bedarf stat (stat of all, statm and io of the visible rows) | alles (of all).

    --zeilen N    visible rows (default 45)
    --bewegt N    processes whose stat text counts as changed before every scan. A scan is quick for processes
                  that did not run since the one before, and in this loop almost none does; on a live system
                  the default is therefore what really changes in 2 seconds (measured once at the start).
    --threads     also list all threads"""
    from cpuinfo import paths
    from cpuinfo.procs import Prozesse
    bedarf = _nimm(optionen, "--bedarf", "stat")
    zeilen = _zahl(optionen, "--zeilen", ZEILEN)
    bewegt = _zahl(optionen, "--bewegt", -1)
    mit_threads = "--threads" in optionen
    if mit_threads:
        optionen.remove("--threads")
    if bedarf not in ("stat", "alles") or optionen:
        raise SystemExit("scan: options are --bedarf stat|alles, --zeilen N, --bewegt N, --threads")
    tabelle = Prozesse()
    tabelle.messen(mit_threads, [])
    if bewegt < 0:
        vorher = {pid: p._roh for pid, p in tabelle.alle.items()}
        if not paths.FAKE:
            time.sleep(2)
        tabelle.messen(mit_threads, [])
        bewegt = sum(vorher.get(pid) != p._roh for pid, p in tabelle.alle.items())
    # The own processes first: only their io file can be read, which makes them the expensive rows.
    reihenfolge = sorted((p for p in tabelle.alle.values() if not p.kernel),
                         key=lambda p: (p.uid != os.getuid(), -p.cpu, p.pid))
    sichtbar = None if bedarf == "alles" else {p.pid for p in reihenfolge[:zeilen]}
    unruhig = [p.pid for p in reihenfolge[:bewegt]]
    print(f"scan: {tabelle.anzahl} processes, {len(tabelle.alle)} rows, "
          f"{'all' if sichtbar is None else len(sichtbar)} with statm and io, {len(unruhig)} changed per scan",
          file=sys.stderr)

    def einmal():
        alle = tabelle.alle
        for pid in unruhig:
            if pid in alle:
                alle[pid]._roh = b""
        tabelle.messen(mit_threads, [], None, sichtbar)
    return einmal


def verlauf(optionen: list):
    """Verlauf.sichern(): the text of a full history (14 series in 4 time steps), without writing the file."""
    from cpuinfo.history import LAENGE, Reihe
    if optionen:
        raise SystemExit("verlauf: no options")
    reihen = [Reihe([(i * 7919 % 1000) / 10 for i in range(LAENGE)]) for _ in range(14 * 4)]
    return lambda: [reihe.als_json() for reihe in reihen]


ZIELE = {"scan": scan, "verlauf": verlauf}
