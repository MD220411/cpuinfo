"""Everything that reads or acts on the host outside the file tree; a fixture root replaces all of it."""

from __future__ import annotations

import os
import time

from . import paths
from .sysfs import fehler_fuer, lies, lies_roh


_takte = _seite = _uid = None
_namen = {}             # uid -> user name
_gruppen = None         # (gids of this process, {group name: gid})

# In a fixture (paths.FAKE) nothing here touches the machine the tests run on:
#   reads    come from files below <root>/fake (uid, now, boot_offset, statvfs, addr/<if>, passwd, groups)
#            or from the fixture's own /proc;
#   actions  are appended to <root>/fake/actions.log as '<function> <args>' and not carried out.


def _fake_text(*teile):
    return lies(paths.fake(*teile))


def vermerke(funktion, *argumente) -> None:
    """Fixture only: notes an action that was not carried out in fake/actions.log."""
    if not paths.FAKE:
        return
    zeile = " ".join([funktion] + [str(a) for a in argumente])
    try:
        with open(paths.fake("actions.log"), "a", encoding="utf-8") as protokoll:
            protokoll.write(zeile + "\n")
    except OSError:
        pass


def _zuruecksetzen():
    global _takte, _seite, _uid, _gruppen
    _takte = _seite = _uid = _gruppen = None
    _namen.clear()


paths.bei_wechsel(_zuruecksetzen)


# ---------------------------------------------------------------- reads

def uid() -> int:
    """The uid this program runs as; read once."""
    global _uid
    if _uid is None:
        wert = None
        if paths.FAKE:
            try:
                wert = int(_fake_text("uid"))
            except (TypeError, ValueError):
                wert = None
        _uid = os.getuid() if wert is None else wert
    return _uid


def takte() -> int:
    """Clock ticks per second (SC_CLK_TCK); read once, at first use."""
    global _takte
    if _takte is None:
        try:
            _takte = os.sysconf("SC_CLK_TCK") or 100
        except (OSError, ValueError):
            _takte = 100
    return _takte


def seite() -> int:
    """Memory page size in bytes; read once, at first use."""
    global _seite
    if _seite is None:
        try:
            _seite = os.sysconf("SC_PAGE_SIZE") or 4096
        except (OSError, ValueError):
            _seite = 4096
    return _seite


def uhrzeit() -> float:
    """Unix time."""
    if paths.FAKE:
        try:
            return float(_fake_text("now"))
        except (TypeError, ValueError):
            pass
    return time.time()


def betriebszeit() -> float:
    """Seconds since boot, time asleep included (the clock that /proc start times count in)."""
    if paths.FAKE:
        try:
            return float(lies(f"{paths.PROC}/uptime", "").split()[0])
        except (IndexError, ValueError):
            return 0.0
    return time.clock_gettime(time.CLOCK_BOOTTIME)


def bootzeit_versatz() -> float:
    """Seconds the machine has spent asleep since boot; a jump means it just woke up."""
    if paths.FAKE:
        try:
            return float(_fake_text("boot_offset"))
        except (TypeError, ValueError):
            return 0.0
    return time.clock_gettime(time.CLOCK_BOOTTIME) - time.monotonic()


def last() -> tuple:
    """The three load averages."""
    try:
        eins, fuenf, fuenfzehn = lies(f"{paths.PROC}/loadavg", "").split()[:3]
        return float(eins), float(fuenf), float(fuenfzehn)
    except ValueError:
        return 0.0, 0.0, 0.0


def statvfs(ordner):
    """(bytes a user can fill in total, bytes still free for a user) of a mounted file system, or None."""
    if paths.FAKE:
        for zeile in (_fake_text("statvfs") or "").splitlines():
            teile = zeile.rsplit(None, 2)
            if len(teile) == 3 and teile[0] == ordner:
                try:
                    return int(teile[1]), int(teile[2])
                except ValueError:
                    return None
        return None
    try:
        fs = os.statvfs(ordner)
    except OSError:
        return None
    frei = fs.f_bavail * fs.f_frsize
    return (fs.f_blocks - fs.f_bfree) * fs.f_frsize + frei, frei


def netz_adresse(name):
    """IPv4 address of a network interface, None when it has none."""
    if paths.FAKE:
        return _fake_text("addr", name) or None
    import fcntl
    import socket
    import struct
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            antwort = fcntl.ioctl(s.fileno(), 0x8915, struct.pack("256s", name.encode()[:15]))  # SIOCGIFADDR
    except (OSError, ValueError):
        return None
    return socket.inet_ntoa(antwort[20:24])


def besitzer(pid):
    """uid a process runs as, None when it is gone."""
    if paths.FAKE:
        for zeile in lies_roh(f"{paths.PROC}/{pid}/status").split(b"\n"):
            if zeile.startswith(b"Uid:"):
                try:
                    return int(zeile.split()[1])
                except (IndexError, ValueError):
                    return None
        return None
    try:
        return os.stat(f"{paths.PROC}/{pid}").st_uid
    except OSError:
        return None


def nutzername(uid) -> str:
    """User name of a uid; the number as text when nobody has it."""
    name = _namen.get(uid)
    if name is None:
        name = str(uid)
        if paths.FAKE:
            for zeile in (_fake_text("passwd") or "").splitlines():
                teile = zeile.split()
                if len(teile) >= 2 and teile[0] == name:
                    name = teile[1]
                    break
        else:
            try:
                import pwd
                name = pwd.getpwuid(uid).pw_name
            except (ImportError, KeyError, OverflowError, OSError, TypeError, ValueError):
                pass
        _namen[uid] = name
    return name


def gruppen():
    """(gids of this process, {group name: gid}); read once.

    Fixture: fake/groups with lines '<name> <gid> [member]'."""
    global _gruppen
    if _gruppen is None:
        eigene, namen = set(), {}
        if paths.FAKE:
            for zeile in (_fake_text("groups") or "").splitlines():
                teile = zeile.split()
                if len(teile) >= 2 and teile[1].isdecimal():
                    namen[teile[0]] = int(teile[1])
                    if len(teile) > 2 and teile[2] == "member":
                        eigene.add(int(teile[1]))
        else:
            try:
                eigene = set(os.getgroups()) | {os.getegid()}
            except OSError:
                pass
            try:
                import grp
                namen = {eintrag.gr_name: eintrag.gr_gid for eintrag in grp.getgrall()}
            except (ImportError, OSError, KeyError):
                pass
        _gruppen = (eigene, namen)
    return _gruppen


def affinitaet(pid):
    """CPUs a process may run on, None when unknown."""
    if paths.FAKE:
        return None
    try:
        return set(os.sched_getaffinity(pid))
    except (OSError, AttributeError, ValueError):
        return None


def _stat_felder(pid) -> list:
    """Fields of /proc/<pid>/stat after the name (index 0 is the state, field 3 of proc(5))."""
    roh = lies_roh(f"{paths.PROC}/{pid}/stat")
    return roh[roh.rindex(b")") + 2:].split() if b")" in roh else []


def nice(pid):
    """Nice value of a process, None when it is gone."""
    if paths.FAKE:
        try:
            return int(_stat_felder(pid)[16])
        except (IndexError, ValueError):
            return None
    try:
        return os.getpriority(os.PRIO_PROCESS, pid)
    except OSError:
        return None


def ist_drm_fd(pid, fd):
    """Minor number of the DRM device behind an open file of a process, None when it is something else."""
    pfad = f"{paths.PROC}/{pid}/fd/{fd}"
    if paths.FAKE:
        try:
            ziel = os.readlink(pfad)
        except OSError:
            return None
        if not ziel.startswith("/dev/dri/"):
            return None
        ziffern = "".join(z for z in os.path.basename(ziel) if z.isdecimal())
        return int(ziffern) if ziffern else None
    import stat
    try:
        zustand = os.stat(pfad)
    except OSError:
        return None
    if stat.S_ISCHR(zustand.st_mode) and os.major(zustand.st_rdev) == 226:
        return os.minor(zustand.st_rdev)
    return None


def boot_id() -> str:
    return lies(f"{paths.PROC}/sys/kernel/random/boot_id", "")


def lebt(pid) -> bool:
    """True while a process with this number exists."""
    if paths.FAKE:
        return os.path.isdir(f"{paths.PROC}/{pid}")
    try:
        os.kill(pid, 0)
    except PermissionError:
        return True         # somebody else's process, but it is there
    except (OSError, OverflowError, TypeError, ValueError):
        return False
    return True


def prozesse_namens(namen) -> list:
    """[(pid, comm)] of all processes whose name is one of namen."""
    treffer = []
    try:
        ordner = os.listdir(paths.PROC)
    except OSError:
        return treffer
    for eintrag in ordner:
        if eintrag.isdecimal():
            comm = lies_roh(f"{paths.PROC}/{eintrag}/comm").decode("utf-8", "replace").strip()
            if comm in namen:
                treffer.append((int(eintrag), comm))
    treffer.sort()
    return treffer


def darf_schreiben(pfad) -> bool:
    """True when this process may write the file."""
    if paths.FAKE:
        try:
            return bool(os.stat(pfad).st_mode & 0o222) and not fehler_fuer(pfad, "write")
        except OSError:
            return False
    return os.access(pfad, os.W_OK)


# ---------------------------------------------------------------- actions

def signal(pid, sig) -> None:
    """Sends a signal. Raises OSError."""
    if paths.FAKE:
        vermerke("signal", pid, int(sig))
        return
    os.kill(pid, sig)


def setze_nice(tid, wert) -> None:
    """Sets the nice value of one thread. Raises OSError."""
    if paths.FAKE:
        vermerke("setze_nice", tid, wert)
        return
    os.setpriority(os.PRIO_PROCESS, tid, wert)


def setze_affinitaet(tid, cpus) -> None:
    """Pins one thread to these CPUs. Raises OSError."""
    if paths.FAKE:
        vermerke("setze_affinitaet", tid, ",".join(str(c) for c in sorted(cpus)))
        return
    os.sched_setaffinity(tid, cpus)


class _Wiedergabe:
    """Fixture stand-in for a connected socket: answers with the content of a file, whatever is sent."""

    def __init__(self, antwort):
        self._antwort = antwort

    def sendall(self, daten):
        pass

    def setblocking(self, an):
        pass

    def settimeout(self, sekunden):
        pass

    def recv(self, n):
        teil, self._antwort = self._antwort[:n], self._antwort[n:]
        return teil

    def close(self):
        self._antwort = b""


def verbinde(adresse, timeout):
    """A connected TCP socket, None when nobody answers.

    Fixture: replays fake/llm/<port>.http (a whole HTTP response; bare newlines in its head become CR LF)."""
    if paths.FAKE:
        vermerke("verbinde", adresse[0], adresse[1])
        datei = paths.fake("llm", f"{adresse[1]}.http")
        if not os.path.isfile(datei):
            return None
        antwort = lies_roh(datei)
        if b"\r\n\r\n" not in antwort and b"\n\n" in antwort:
            kopf, _, inhalt = antwort.partition(b"\n\n")
            antwort = kopf.replace(b"\n", b"\r\n") + b"\r\n\r\n" + inhalt
        return _Wiedergabe(antwort)
    import socket
    try:
        return socket.create_connection(adresse, timeout=timeout)
    except (OSError, OverflowError, ValueError):
        return None


def lade_bibliothek(name):
    """A shared library opened with ctypes, None when it is not installed. Fixture: always None."""
    if paths.FAKE:
        vermerke("lade_bibliothek", name)
        return None
    try:
        import ctypes
        return ctypes.CDLL(name)
    except (ImportError, OSError):
        return None


def starte(argv, **kw):
    """subprocess.run for system tools (systemctl, udevadm, package tools).

    Fixture: nothing runs; the result has code 0 and the content of fake/run/<argv0> as stdout."""
    import subprocess
    if paths.FAKE:
        argv = [str(a) for a in argv]
        vermerke("starte", *argv)
        aus = lies_roh(paths.fake("run", os.path.basename(argv[0]))) if argv else b""
        als_text = kw.get("text") or kw.get("universal_newlines") or kw.get("encoding") or kw.get("errors")
        if als_text:
            return subprocess.CompletedProcess(argv, 0, aus.decode(kw.get("encoding") or "utf-8", "replace"), "")
        return subprocess.CompletedProcess(argv, 0, aus, b"")
    return subprocess.run(argv, **kw)
