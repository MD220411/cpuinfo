"""Stress test: one busy process per CPU thread (Last) and the thermal guard that watches it (Waechter)."""
# i18n: done

from __future__ import annotations

import os
import signal
import struct
import time

from . import host, paths
from .i18n import _
from .konst import UNBEWACHT

FALSCHE_PID = 1 << 23       # simulated children get numbers above every real pid (PID_MAX_LIMIT is 2**22)
NICHT_FEST = 3              # exit status of a child that could not be pinned to its CPU
KEINE_AUFSICHT = 0          # exit status of a child that nobody watched any more
_SIGNALE = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)

BLIND_SEKUNDEN = 60         # default run time without a usable sensor (stress.max_seconds_blind)
BLIND_HOECHSTENS = 300
LIMIT_MINDESTENS = 40       # °C, lowest --limit
STARR_NACH = 15             # seconds under load on at least half of the cores ...
STARR_GRAD = 2              # ... after which the temperature must have risen by this much
SCHNELL_HEISS = 30          # a limit reached within this many seconds is worth an explanation


class Last:
    """One busy process per CPU thread, each pinned to its thread.

    prozesse       {thread: pid}; beginn: time.monotonic() of the first one, None while nothing runs
    nicht_fest     threads that this program may not use (restricted cpuset); aktiv() and frei() leave them out
    nicht_gestartet  threads whose process could not be created at the last start()
    waechter       the guard. Once there is one, start() asks it, whoever calls; what it refused is in
                   'verweigert' (its answer) and nothing is started"""

    def __init__(self):
        self.prozesse = {}
        self.beginn = None
        self.nicht_fest, self.nicht_gestartet = set(), set()
        self.waechter = self.verweigert = None
        # In a fixture the children are only simulated: nothing is forked, signalled or pinned.
        self.simuliert = paths.FAKE
        self._bewacht = None    # shared memory: time of the last temperature check, the children read it

    def aktiv(self, kern) -> bool:
        """True when every usable thread of the core is loaded."""
        return (any(t in self.prozesse for t in kern.threads)
                and all(t in self.prozesse or t in self.nicht_fest for t in kern.threads))

    def frei(self, kerne) -> list:
        """The cores of 'kerne' that could still be loaded."""
        return [k for k in kerne if any(t not in self.prozesse and t not in self.nicht_fest for t in k.threads)]

    def bewacht(self) -> bool:
        """To be called at every temperature check. False when processes gave up because the checks had stopped."""
        if self.simuliert:
            return True
        aufgegeben = False
        for thread, pid in list(self.prozesse.items()):
            try:
                fertig, zustand = os.waitpid(pid, os.WNOHANG)
            except ChildProcessError:
                fertig, zustand = pid, None         # somebody else collected it; it is gone in any case
            except InterruptedError:
                continue
            if not fertig:
                continue
            del self.prozesse[thread]
            if zustand is not None and os.WIFEXITED(zustand):
                if os.WEXITSTATUS(zustand) == NICHT_FEST:
                    self.nicht_fest.add(thread)
                elif os.WEXITSTATUS(zustand) == KEINE_AUFSICHT:
                    aufgegeben = True
            # a process that somebody killed is just missing from now on
        self._stempeln()
        return not aufgegeben

    def _stempeln(self):
        if self._bewacht is None:
            import mmap
            self._bewacht = mmap.mmap(-1, 8)
        struct.pack_into("d", self._bewacht, 0, time.monotonic())

    def start(self, kerne) -> list:
        """Loads these cores. Returns the threads that could not be pinned; no process is left on them."""
        self.verweigert = None
        if self.waechter is not None:
            antwort = self.waechter.darf_starten(kerne)
            if antwort[0] != "ok":
                self.verweigert = antwort
                return []
        self.bewacht()
        if not self.prozesse:
            self.beginn = None
        self.nicht_gestartet = set()
        ohne = []
        for thread in (t for k in kerne for t in k.threads):
            if thread in self.prozesse:
                continue
            if self.simuliert:
                host.vermerke("last_start", thread)
                self.prozesse[thread] = FALSCHE_PID + thread
                continue
            try:
                pid = self._abzweigen(thread)
            except OSError:         # process limit or memory: what runs already keeps running
                self.nicht_gestartet.add(thread)
                continue
            try:
                host.setze_affinitaet(pid, {thread})    # the child does it too; here the error is known at once
            except OSError:
                self.nicht_fest.add(thread)
                ohne.append(thread)
                self._beenden([pid])
                continue
            self.nicht_fest.discard(thread)
            self.prozesse[thread] = pid
        if self.beginn is None and self.prozesse:
            self.beginn = time.monotonic()
        if self.waechter is not None and self.prozesse:
            self.waechter.gestartet(kerne)
        return ohne

    def _abzweigen(self, thread) -> int:
        """Forks the process of one thread. The child never returns from here."""
        eltern = os.getpid()
        # No signal handler of this program may run in the child: it would unwind into the caller's code.
        vorher = signal.pthread_sigmask(signal.SIG_BLOCK, _SIGNALE)
        try:
            pid = os.fork()
            if pid == 0:
                status = 1
                try:
                    signal.signal(signal.SIGINT, signal.SIG_IGN)
                    signal.signal(signal.SIGTERM, signal.SIG_DFL)
                    signal.signal(signal.SIGHUP, signal.SIG_DFL)
                    signal.pthread_sigmask(signal.SIG_SETMASK, vorher)
                    status = self._rechnen(thread, eltern)
                finally:
                    os._exit(status)
            return pid
        finally:
            signal.pthread_sigmask(signal.SIG_SETMASK, vorher)

    def _beenden(self, pids):
        for pid in pids:
            try:
                os.kill(pid, signal.SIGKILL)        # our own child
            except ProcessLookupError:
                pass
        for pid in pids:
            try:
                os.waitpid(pid, 0)
            except ChildProcessError:
                pass

    def stop(self, kerne=None) -> None:
        """Ends the load on these cores, without an argument all of it."""
        threads = list(self.prozesse) if kerne is None else [t for k in kerne for t in k.threads]
        pids = [self.prozesse.pop(t) for t in threads if t in self.prozesse]
        if self.simuliert:
            for pid in pids:
                host.signal(pid, signal.SIGKILL)    # only noted in actions.log
        else:
            self._beenden(pids)
        if not self.prozesse:
            self.beginn = None

    def _rechnen(self, thread, eltern) -> int:
        """The child: computes until it is killed. Returns its exit status."""
        try:
            host.setze_affinitaet(0, {thread})
        except OSError:
            return NICHT_FEST
        os.nice(19)     # other programs keep precedence
        x = 1
        # It ends by itself when the main program is gone or hangs, for example because the terminal accepts
        # nothing any more: then nobody watches the temperature.
        while time.monotonic() - struct.unpack_from("d", self._bewacht)[0] < UNBEWACHT:
            if os.getppid() != eltern:
                return 1
            for _runde in range(100_000):
                x = (x * 1103515245 + 12345) & 0x7FFFFFFF
        return KEINE_AUFSICHT


# ---------------------------------------------------------------- the guard

def limit_bereich(monitor) -> tuple:
    """(lowest, highest) cut-off temperature that --limit accepts on this CPU."""
    return LIMIT_MINDESTENS, max(LIMIT_MINDESTENS, monitor.kritisch - (5 if monitor.kritisch_geraten else 0))


class _Lauf:
    """One run: from the first loaded core to the moment no core is loaded."""
    __slots__ = ("beginn", "blind", "start_temp", "start_last", "tiefste", "hoechste", "gelesen", "fehlend",
                 "halb_seit", "reagiert")


class Waechter:
    """Decides whether load may start and when it has to stop.

    It binds itself to 'last': from then on Last.start() starts nothing that this guard does not allow, so no
    path to more load can forget to ask. The user interface calls

        antwort = waechter.starte(kerne)
        if antwort[0] == "confirm": ask waechter.frage_text(antwort[1]); on yes waechter.starte(kerne, bestaetigt=True)
        elif antwort[0] == "no":    show waechter.text(antwort[1])

    and, while last.prozesse is not empty, pruefe() at least every 0.1 s (konst.KONTROLLE).

    monitor needs paket_temp(), temp_verlaesslich, temp_quelle, kritisch, kritisch_geraten, auslastung, kerne.
    limit: the --limit value or None; max_sekunden: stress.max_seconds_blind or None; uhr: a monotonic clock.
    temp is the last temperature it saw."""

    def __init__(self, monitor, last, limit=None, max_sekunden=None, uhr=time.monotonic):
        self.monitor, self.last, self._wunsch, self._uhr = monitor, last, limit, uhr
        self.max_sekunden = min(BLIND_HOECHSTENS, max(1, BLIND_SEKUNDEN if max_sekunden is None else max_sekunden))
        self.temp = None
        self._lauf = None
        self._zugesagt = False      # the user just agreed to a run without thermal protection
        self._starr_bei = None      # temperature at which a run found the sensor frozen
        last.waechter = self

    @property
    def limit(self) -> int:
        """Cut-off temperature. Follows the monitor, whose thresholds may change with a new sensor."""
        m = self.monitor
        if self._wunsch is None:
            return m.kritisch - (10 if m.kritisch_geraten else 5)
        unten, oben = limit_bereich(m)
        return min(oben, max(unten, self._wunsch))

    # ------------------------------------------------------------ helpers

    def _messen(self):
        self.temp = self.monitor.paket_temp()
        if self._starr_bei is not None and self.temp is not None and abs(self.temp - self._starr_bei) >= 1:
            self._starr_bei = None      # it moves again
        return self.temp

    def _glaubhaft(self) -> bool:
        """True when the last value can protect the CPU."""
        m = self.monitor
        return (self.temp is not None and m.temp_quelle is not None and m.temp_verlaesslich
                and self._starr_bei is None)

    def _aktueller_lauf(self):
        if not self.last.prozesse:
            self._lauf = None
        return self._lauf

    def _restzeit(self, lauf) -> float:
        return self.max_sekunden - (self._uhr() - lauf.beginn)

    # ------------------------------------------------------------ before the start

    def darf_starten(self, kerne) -> tuple:
        """('ok', None), ('confirm', seconds): only after the user agreed to a blind run of that length, or
        ('no', reason): 'no_cores', 'too_hot', 'sensor_lost' or 'time_limit'. text(reason) says it in words."""
        if not kerne:
            return "no", "no_cores"
        lauf = self._aktueller_lauf()
        temp = self._messen()
        glaubhaft = self._glaubhaft()
        if glaubhaft and temp >= self.limit:
            return "no", "too_hot"
        if lauf is None:
            return ("ok", None) if glaubhaft or self._zugesagt else ("confirm", self.max_sekunden)
        if lauf.blind:              # agreed to for the whole run, but the time does not start again
            return ("ok", None) if self._restzeit(lauf) > 0 else ("no", "time_limit")
        return ("ok", None) if glaubhaft else ("no", "sensor_lost")

    def starte(self, kerne, bestaetigt=False) -> tuple:
        """Asks darf_starten() and starts the load if it may. bestaetigt=True: the user agreed to the blind run.

        Returns ('ok', [threads that could not be pinned]) or the other answers of darf_starten()."""
        self._zugesagt = bool(bestaetigt)
        try:
            ohne = self.last.start(kerne)
            return self.last.verweigert or ("ok", ohne)
        finally:
            self._zugesagt = False

    def gestartet(self, kerne=()) -> None:
        """Remembers the beginning of a run. Last.start() calls it; within a run it changes nothing."""
        if self._aktueller_lauf() is not None or not self.last.prozesse:
            return
        temp = self._messen()
        self._lauf = lauf = _Lauf()
        lauf.beginn = lauf.gelesen = self._uhr()
        lauf.blind = not self._glaubhaft()
        lauf.start_temp = lauf.tiefste = lauf.hoechste = temp
        lauf.start_last = self.monitor.auslastung
        lauf.fehlend = getattr(self.monitor, "temp_fehlend", 0)
        lauf.halb_seit, lauf.reagiert = None, False
        self._halb_merken(lauf, lauf.beginn)

    # ------------------------------------------------------------ while it runs

    def pruefe(self):
        """None: keep running. Otherwise the load has been stopped and (code, data) says why; see text()."""
        if not self.last.prozesse:
            self._lauf = None
            return None
        temp = self._messen()       # first the temperature, then the sign of life for the processes
        beaufsichtigt = self.last.bewacht()
        if self._lauf is None:
            self.gestartet()        # load that was there before this guard
        lauf, jetzt = self._lauf, self._uhr()
        if not beaufsichtigt:
            return self._anhalten("stalled", lauf, jetzt)
        if lauf is None:            # the last process is gone, nothing left to watch
            return None
        if temp is not None:
            lauf.tiefste = temp if lauf.tiefste is None else min(temp, lauf.tiefste)
            lauf.hoechste = temp if lauf.hoechste is None else max(temp, lauf.hoechste)
            if lauf.start_temp is None:
                lauf.start_temp = temp
        if lauf.blind:
            # The user agreed to run without protection, but a value that followed the load up to the limit is real.
            gestiegen = temp is not None and temp - lauf.start_temp >= 5
            if temp is not None and temp >= self.limit and (gestiegen or self._glaubhaft()):
                return self._anhalten("limit", lauf, jetzt)
            return self._anhalten("time_limit", lauf, jetzt) if self._restzeit(lauf) <= 0 else None
        if temp is not None and temp >= self.limit:
            return self._anhalten("limit", lauf, jetzt)
        if temp is not None and getattr(self.monitor, "temp_fehlend", 0) <= lauf.fehlend:
            lauf.gelesen = jetzt    # every sensor that answered at the start still does
        elif jetzt - lauf.gelesen > UNBEWACHT:
            return self._anhalten("sensor_lost", lauf, jetzt)
        if temp is not None and self._ist_starr(lauf, jetzt):
            self._starr_bei = temp
            return self._anhalten("sensor_frozen", lauf, jetzt)
        return None

    def _halb_merken(self, lauf, jetzt):
        """Since when at least half of the cores have been loaded."""
        kerne = self.monitor.kerne
        if 2 * sum(1 for k in kerne if self.last.aktiv(k)) < len(kerne):
            lauf.halb_seit = None
        elif lauf.halb_seit is None:
            lauf.halb_seit = jetzt

    def _ist_starr(self, lauf, jetzt) -> bool:
        if not lauf.reagiert:
            self._halb_merken(lauf, jetzt)
            lauf.reagiert = lauf.hoechste - lauf.start_temp >= STARR_GRAD
            if not lauf.reagiert and lauf.halb_seit is not None and jetzt - lauf.halb_seit >= STARR_NACH:
                # Other programs may have kept the CPU hot already, then more load changes little. A sensor
                # that moved at all is alive; one that shows the very same value is not.
                lauf.reagiert = lauf.start_last >= 50 and lauf.hoechste - lauf.tiefste >= 1
                return not lauf.reagiert
        return not self.monitor.temp_verlaesslich       # the monitor's own test, see Monitor.temp_verlaesslich

    def _anhalten(self, code, lauf, jetzt) -> tuple:
        self.last.stop()
        self._lauf = None
        dauer = 0.0 if lauf is None else jetzt - lauf.beginn
        return code, {"dauer": dauer, "temp": self.temp, "limit": self.limit, "ausgelegt": (
            code == "limit" and dauer <= SCHNELL_HEISS and bool(getattr(self.monitor, "betriebspunkt", False)))}

    # ------------------------------------------------------------ in words

    def frage_text(self, sekunden) -> str:
        """The question behind ('confirm', seconds). The answer keys are i18n.ja_tasten()."""
        return _("No CPU temperature sensor: run the load for {n} s without thermal protection? (y/N)", n=sekunden)

    def text(self, code, daten=None) -> str:
        """The message for a reason of darf_starten() or a result of pruefe()."""
        daten = daten or {}
        limit, dauer = daten.get("limit", self.limit), daten.get("dauer", 0.0)
        temp = daten.get("temp", self.temp)
        grad = "--" if temp is None else f"{temp:.0f}"
        if code == "limit":
            from .fmt import zahl
            satz = _("Load stopped automatically after {time} s: {temp} °C reached (limit {limit} °C)",
                     time=zahl(dauer), temp=grad, limit=limit)
            if daten.get("ausgelegt"):
                satz += ". " + _("This CPU is designed to run at its limit under full load; this alone does not mean "
                                 "the cooler is faulty. Use --limit to choose another cut-off.")
            return satz
        if code == "too_hot":
            return _("Load not started: the CPU is already at {temp} °C (limit {limit} °C)", temp=grad, limit=limit)
        if code == "stalled":
            return _("Load stopped: the window hung, nobody watched the temperature during that time")
        if code == "sensor_lost":
            if self.last.prozesse:
                return _("No more load: the temperature sensor does not answer.")
            return _("Load stopped: the temperature sensor no longer answers.")
        if code == "sensor_frozen":
            return _("Load stopped: the temperature sensor did not react to the load.")
        if code == "time_limit":
            return _("Load stopped after {n} s: without a temperature sensor it must not run longer.",
                     n=self.max_sekunden)
        return ""


def text_nicht_fest(threads) -> str:
    """The message for threads that could not be pinned, '' for none."""
    threads = sorted(threads)
    if not threads:
        return ""
    return _("Load could not be pinned to CPU {n} (restricted cpuset)", n=", ".join(map(str, threads)))
