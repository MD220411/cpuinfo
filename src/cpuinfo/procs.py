"""Process and thread table read from procfs."""
# i18n: done

from __future__ import annotations

import os
import time
from collections import namedtuple

from . import host, paths
from .host import nutzername
from .i18n import _
from .sysfs import ZAEHLER, fehler_fuer, lies_roh


KERNEL_PROZESS = 0x00200000     # PF_KTHREAD in the flags of /proc/<pid>/stat
BESCHREIBEN_ALLE = 16           # every that many scans the command line and the owner are read again
LEERLAUF = 0.03                 # below this share of busy CPU time the package power counts as idle power
MONATE = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()  # strftime's %b would follow the locale

# What messen() needs for the watts of a process. joule and the two tick counts are running totals:
# joule of the CPU cores (quelle "core") or of the whole package (quelle "package"), ticks the busy and
# gesamt all ticks of all CPUs. A plain (joule, ticks) means the cores.
Energie = namedtuple("Energie", "joule ticks gesamt quelle", defaults=(0, "core"))


def sauber(text):
    return text if text.isprintable() else "".join(z if z.isprintable() else " " for z in text)


def _lies(pfad):
    """One read of a small procfs file, which the kernel always hands out whole; b"" when it cannot be read.

    Runs some 400 times per scan, hence without the loop of sysfs.lies_roh()."""
    if paths.FAKE and fehler_fuer(pfad, "read"):
        return b""
    ZAEHLER["open"] += 1
    try:
        fd = os.open(pfad, os.O_RDONLY | os.O_CLOEXEC)
    except OSError:
        return b""
    try:
        return os.read(fd, 4096)
    except OSError:         # ended between open and read (ESRCH), or not ours to read
        return b""
    finally:
        os.close(fd)


class Prozess:
    """One process or, when threads are listed, one thread. Then pid is the number of the thread.

    None means "not measured": shr, lesen and schreiben (bytes per second) of a process that was not
    among the visible ones, lesen and schreiben also at the first reading, always for threads and for
    processes of other users. io is (bytes read, bytes written) since the start; a thread has those of
    its process."""
    __slots__ = ("pid", "haupt", "eltern", "name", "befehl", "befehl_klein", "programm", "nutzer", "uid", "status",
                 "pri", "nice", "threads", "start", "ticks", "cpu", "virt", "ram", "shr", "io", "lesen", "schreiben",
                 "gpu", "vram", "gpu_art",
                 "gpu_nr",          # bit n set: uses the GPU with index n
                 "gpu_gemessen",    # False: no GPU reported a percentage, gpu = 0 then means unknown
                 "watt", "kern", "kernel",
                 "_roh",            # text of the stat file at the last scan
                 "_rss", "_rss_fehlt",      # pages: resident according to stat, and what stat is short of statm
                 "_jung")           # started since the scan before; may still be about to exec its program

    def ist_thread(self):
        return self.pid != self.haupt

    def lebt(self):
        """Still the same process? Numbers are given out again after the end."""
        return Prozesse.startzeit(self.pid) == self.start


class Prozesse:
    def __init__(self, uhr=time.monotonic):
        self.alle = {}          # PID -> Prozess
        self.zeit = None
        self.takt = 0
        self.anzahl = self.threads = self.laufend = 0
        self.grundlast = 0.0    # W: lowest package power seen while the CPU was idle, 0 until then
        self._uhr = uhr
        self._energie = None    # Energie at the last scan
        self._neu_ab = None     # start time (ticks) from which on a process is younger than the last scan
        self._an_gpu = []       # processes whose GPU fields the last scan filled

    @staticmethod
    def startzeit(pid):
        roh = _lies(f"{paths.PROC}/{pid}/stat")
        try:
            return int(roh[roh.rindex(b")") + 2:].split()[19])
        except (IndexError, ValueError):
            return None

    def messen(self, mit_threads, gpus, energie=None, sichtbar=None):
        """Reads all processes.

        energie: Energie or (joules of the cores, busy ticks of all CPUs), both running totals, or None.
        sichtbar: only for these PIDs (or thread numbers) shared memory and disk I/O are read, which cost two
        more files each; None means for all, an empty set for none."""
        jetzt = self._uhr()
        dauer = None if self.zeit is None else jetzt - self.zeit
        self.zeit = jetzt
        self.takt += 1
        for p in self._an_gpu:
            p.gpu, p.vram, p.gpu_art, p.gpu_nr, p.gpu_gemessen = 0.0, 0, "", 0, False
        self._neu_ab = (host.betriebszeit() - dauer) * host.takte() if dauer else None
        if sichtbar is not None:    # a visible thread shows the values of its process
            sichtbar = {self.alle[pid].haupt if pid in self.alle else pid for pid in sichtbar}
        neu, anzahl, threads, laufend = {}, 0, 0, 0
        eigene_uid = host.uid()
        try:
            with os.scandir(paths.PROC) as eintraege:
                ordner = [(int(e.name), e.path) for e in eintraege if e.name.isdecimal()]
        except OSError:
            ordner = []
        for pid, pfad in ordner:
            p = self._lesen(pfad, pid, dauer)
            if p is None:
                continue
            neu[pid] = p
            anzahl += 1
            if p.status == "R":
                laufend += 1
            zu_sehen = sichtbar is None or pid in sichtbar
            if zu_sehen and (p.uid == eigene_uid or eigene_uid == 0):
                self._io_lesen(p, pfad, dauer)
            else:
                p.io = p.lesen = p.schreiben = None
            if not p.kernel:
                if zu_sehen:
                    self._speicher_lesen(p, pfad)
                else:
                    p.shr = None
                threads += p.threads
                if mit_threads and p.threads > 1:
                    self._threads_lesen(p, pfad, dauer, neu)
        self.anzahl, self.threads, self.laufend = anzahl, threads, laufend
        self._watt_verteilen(neu, energie, dauer)
        self._gpu_eintragen(neu, gpus)
        self.alle = neu

    def _threads_lesen(self, p, pfad, dauer, neu):
        """Only the stat file of each thread; memory, owner and I/O total are those of the process."""
        try:
            tids = os.listdir(f"{pfad}/task")
        except OSError:
            return
        for name in tids:
            if not name.isdecimal() or int(name) == p.pid:
                continue
            thread = self._lesen(f"{pfad}/task/{name}", int(name), dauer, p)
            if thread is not None:
                thread.uid, thread.nutzer, thread.ram, thread.shr, thread.io = p.uid, p.nutzer, p.ram, p.shr, p.io
                neu[thread.pid] = thread

    def _lesen(self, pfad, pid, dauer, haupt=None):
        roh = _lies(f"{pfad}/stat")
        p = self.alle.get(pid)
        if p is not None and p._roh == roh:
            # Most processes sleep all the time. The same text means: same process, no CPU time used.
            p.cpu = p.watt = 0.0
        else:
            ende = roh.rfind(b")")
            f = roh[ende + 2:].split()
            if ende < 0 or len(f) < 37:
                return None     # gone, cut off or from a kernel this program does not know
            try:
                p = self._auswerten(p, pid, dauer, haupt, roh[roh.index(b"(") + 1:ende], f)
            except ValueError:
                return None
            p._roh = roh
        if haupt is None and (p.befehl is None or not p.kernel and (pid + self.takt) % BESCHREIBEN_ALLE == 0):
            self._beschreiben(p, pfad)
        elif p.befehl is None:
            self._benennen(p, [])
        return p

    def _auswerten(self, p, pid, dauer, haupt, name, f):
        start, ticks, takte = int(f[19]), int(f[11]) + int(f[12]), host.takte()
        # All numbers first: a malformed line must not leave a half-changed process behind.
        eltern = int(f[1]) if haupt is None else haupt.pid
        kernel, zahlen = bool(int(f[6]) & KERNEL_PROZESS), [int(f[i]) for i in (15, 16, 17, 20, 21, 36)]
        if p is None or p.start != start:
            p = Prozess()
            p.pid, p.haupt, p.start, p.name = pid, pid if haupt is None else haupt.pid, start, name
            p.befehl = p.uid = p.io = p.lesen = p.schreiben = None
            p.shr, p._rss_fehlt = 0 if kernel else None, 0
            p.gpu, p.vram, p.gpu_art, p.gpu_nr, p.gpu_gemessen = 0.0, 0, "", 0, False
            # For those that just started all CPU time so far counts.
            p._jung = self._neu_ab is not None and start >= self._neu_ab
            p.ticks = 0 if p._jung else ticks
        elif name != p.name or p._jung:
            # Another program (exec) or a renamed thread. A young process was perhaps seen between fork
            # and exec, when it still had the command line of its parent.
            p.name, p.befehl, p._jung, p._rss_fehlt = name, None, False, 0
        p.cpu = 100 * (ticks - p.ticks) / takte / dauer if dauer else 0.0
        p.watt = 0.0
        p.ticks, p.status, p.eltern, p.kernel = ticks, f[0].decode("ascii", "replace"), eltern, kernel
        p.pri, p.nice, p.threads, p.virt, p._rss, p.kern = zahlen
        p.ram = max(0, p._rss + p._rss_fehlt) * host.seite()
        return p

    @staticmethod
    def _beschreiben(p, pfad):
        """Command line and owner. They rarely change, so this runs only now and then."""
        if p.uid is None or not p.kernel:
            besitzer = host.besitzer(p.pid)
            if besitzer is not None or p.uid is None:
                p.uid = -1 if besitzer is None else besitzer
                p.nutzer = nutzername(p.uid)
        Prozesse._benennen(p, [] if p.kernel else lies_roh(f"{pfad}/cmdline").rstrip(b"\0").split(b"\0"))

    @staticmethod
    def _benennen(p, teile):
        if not teile or not teile[0]:
            name = sauber(p.name.decode("utf-8", "replace"))
            p.befehl = f"[{name}]" if p.kernel else name
            p.programm = (0, len(p.befehl))
        else:
            p.befehl = sauber(b" ".join(teile).decode("utf-8", "replace"))
            # The name of the program without its directory is what gets highlighted.
            erstes = teile[0].decode("utf-8", "replace")
            if erstes.startswith("/") or " " not in erstes:
                p.programm = (erstes.rfind("/") + 1, len(erstes))
            else:
                p.programm = (0, len(erstes.split(" ")[0]))
        p.befehl_klein = p.befehl.lower()       # for filter, search and sorting

    @staticmethod
    def _speicher_lesen(p, pfad):
        """Shared memory, and the exact resident size.

        The kernel adds up the counters of all CPUs for statm only; stat may lack a few megabytes. What it
        lacks is remembered, so that a process keeps its place in the list when its row leaves the screen."""
        seiten = _lies(f"{pfad}/statm").split()
        try:
            resident, geteilt = int(seiten[1]), int(seiten[2])
        except (IndexError, ValueError):
            p.shr = 0 if p.shr is None else p.shr       # it just ended
            return
        p._rss_fehlt = resident - p._rss
        p.ram, p.shr = resident * host.seite(), geteilt * host.seite()

    @staticmethod
    def _io_lesen(p, pfad, dauer):
        werte = _lies(f"{pfad}/io").split()
        try:
            stand = (int(werte[werte.index(b"read_bytes:") + 1]), int(werte[werte.index(b"write_bytes:") + 1]))
        except (IndexError, ValueError):    # not ours to read, or a text this program does not understand
            p.io = p.lesen = p.schreiben = None
            return
        if p.io is not None and dauer:
            p.lesen, p.schreiben = (stand[0] - p.io[0]) / dauer, (stand[1] - p.io[1]) / dauer
        else:
            p.lesen = p.schreiben = None    # a rate needs two readings
        p.io = stand

    def _watt_verteilen(self, neu, energie, dauer):
        """The watts of a process are an estimate: the cores need power almost only while they compute, so
        everybody gets a share by CPU time."""
        if energie is not None:
            energie = Energie(*energie)
        vorher, self._energie = self._energie, energie
        if energie is None or vorher is None or not dauer or energie.quelle != vorher.quelle:
            return
        ticks, joule = energie.ticks - vorher.ticks, energie.joule - vorher.joule
        if energie.quelle != "core":
            joule = self._ohne_grundlast(joule, dauer, ticks, energie.gesamt - vorher.gesamt)
        if ticks <= 0 or joule <= 0:
            return
        je_prozent = host.takte() * joule / ticks / 100
        for p in neu.values():
            if p.cpu:
                p.watt = p.cpu * je_prozent

    def _ohne_grundlast(self, joule, dauer, ticks, gesamt):
        """A package also draws power when no process computes: memory controller, caches, graphics. The
        lowest power seen while the CPU was idle is taken for that part."""
        # After a very short interval (a key press triggers a scan) the energy counter may be older than the scan.
        if dauer >= 1 and joule > 0 and gesamt > 0 and ticks < LEERLAUF * gesamt:
            watt = joule / dauer
            self.grundlast = min(watt, self.grundlast) if self.grundlast else watt
        return joule - self.grundlast * dauer

    def _gpu_eintragen(self, neu, gpus):
        """Adds up what all GPUs report per process."""
        an_gpu = {}
        for nummer, gpu in enumerate(gpus):
            for pid, (prozent, vram, art) in (gpu.prozesse or {}).items():
                p = neu.get(pid)
                if p is None:
                    continue
                an_gpu[pid] = p
                p.gpu_nr |= 1 << nummer
                p.vram += vram or 0
                if art and art != p.gpu_art:
                    arten = p.gpu_art.split("+") if p.gpu_art else []
                    p.gpu_art = "+".join(arten + [a for a in art.split("+") if a not in arten])
                if prozent is not None:
                    p.gpu_gemessen = True
                    p.gpu += prozent
                    p.watt += (gpu.watt or 0) * prozent / 100
        self._an_gpu = list(an_gpu.values())


def alle_threads(pid):
    try:
        return [int(t) for t in os.listdir(f"{paths.PROC}/{pid}/task") if t.isdecimal()]
    except OSError:
        return [pid]


def startzeit_unix(p):
    return host.uhrzeit() - host.betriebszeit() + p.start / host.takte()


def start_text(p, lang=False):
    """Start time for a narrow column: the time of day, or the date when it was not today. lang: both in full."""
    beginn = time.localtime(startzeit_unix(p))
    if lang:
        return time.strftime(_("%Y-%m-%d") + " %H:%M:%S", beginn)
    if beginn[:3] == time.localtime(host.uhrzeit())[:3]:
        return time.strftime("%H:%M", beginn)
    return time.strftime(_("%b %d").replace("%b", MONATE[beginn.tm_mon - 1]), beginn)
