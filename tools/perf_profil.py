"""The live view under cProfile, counting CPU time only and leaving out the start: 'perf.py tui --profile'.

    python3 perf_profil.py OUTPUT-FILE        (PYTHONPATH names the package)"""

from __future__ import annotations

import cProfile
import sys
import time

AB = 5          # so many ticks belong to the start

if __name__ == "__main__":
    ziel, sys.argv[1:] = sys.argv[1], []
    from cpuinfo import cli
    from cpuinfo.ui import app
    profil, takte, messen = cProfile.Profile(time.thread_time), [0], app.Oberflaeche.messen

    def gezaehlt(selbst):
        takte[0] += 1
        if takte[0] == AB:
            profil.enable()
        return messen(selbst)

    app.Oberflaeche.messen = gezaehlt
    try:
        cli.main()
    finally:
        profil.disable()
        profil.dump_stats(ziel)
