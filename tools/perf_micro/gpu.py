"""Micro targets of the graphics backends."""

from __future__ import annotations

import os
import sys


def _gpus():
    from cpuinfo.gpu import basis
    gpus = basis.finde_gpus()
    if not gpus:
        raise SystemExit("gpu: no graphics card found")
    print("gpu: " + ", ".join(f"{g.name} ({type(g).__name__}{', asleep' if g.schlaeft else ''})" for g in gpus),
          file=sys.stderr)
    return gpus


def gpu(optionen: list):
    """One second of all cards. --slow: the slow values as well; --alt: every 5th call slow, as in use, with the
    process list every 2nd; --prozesse: only the process list of the driver library; --pcie: only one byte count."""
    art = optionen.pop(0) if optionen else "--schnell"
    if art not in ("--schnell", "--slow", "--alt", "--prozesse", "--pcie") or optionen:
        raise SystemExit("gpu: one of --slow, --alt, --prozesse, --pcie")
    gpus, runde = _gpus(), [0]
    for g in gpus:
        g.pcie_aktiv = art == "--pcie"      # otherwise the 0.15 s counting is not part of the figure

    def einmal():
        runde[0] += 1
        for g in gpus:
            g.wecke_takt()                  # no 15 s rest in this loop
            if art == "--prozesse":
                g.prozesse_messen()
            elif art == "--pcie":
                g.pcie_zaehlen()
            else:
                g.messen(art == "--slow" or (art == "--alt" and runde[0] % 5 == 0))
                if art == "--alt" and runde[0] % 2 == 0:
                    g.prozesse_messen()
    return einmal


def fdinfo(optionen: list):
    """FdinfoScanner.messen() over all own processes; --suchen: list the open files of all of them every time."""
    from cpuinfo import host, paths
    from cpuinfo.gpu.fdinfo import FdinfoScanner
    suchen = "--suchen" in optionen
    if suchen:
        optionen.remove("--suchen")
    if optionen:
        raise SystemExit("fdinfo: only --suchen")
    scanner = FdinfoScanner(_gpus())
    if not scanner.gpus:
        raise SystemExit("fdinfo: no card reports its clients")
    pids = []
    for name in os.listdir(paths.PROC):
        if name.isdecimal():
            try:
                pids.append((int(name), 0, host.uid() if paths.FAKE else os.stat(f"{paths.PROC}/{name}").st_uid))
            except OSError:
                continue
    scanner.entdecken(pids)
    print(f"fdinfo: {len(pids)} processes, {sum(len(p.fds) for p in scanner._pids.values())} graphics files",
          file=sys.stderr)

    def einmal():
        if suchen:
            scanner._pids.clear()
            scanner.entdecken(pids)
        scanner.messen()
    return einmal


ZIELE = {"gpu": gpu, "fdinfo": fdinfo}
