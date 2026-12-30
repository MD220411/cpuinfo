"""Small file helpers for sysfs and procfs: read, write, atomic replace, kept descriptors."""

from __future__ import annotations

import errno
import os
import time

from . import paths


# How often the program opened, re-read and wrote a file. Always counted, dumped on request.
ZAEHLER = {"pread": 0, "open": 0, "write": 0}

_KEIN_WERT = (errno.ENODATA, errno.EAGAIN)      # "no value right now": not a reason to reopen or re-scan
_POOL_GRENZE = 256
_pool = {}              # path -> Leser with a kept descriptor
_fehler_tabelle = None  # fixture only: (stamp of fake/errno, {(real path, "read"|"write"): errno})


# ---------------------------------------------------------------- injected errors (fixture only)

def _fehler_laden():
    """The table of fake/errno; re-read when the file changed."""
    global _fehler_tabelle
    datei = paths.fake("errno")
    try:
        zustand = os.stat(datei)
        stempel = (datei, zustand.st_mtime_ns, zustand.st_size)
    except OSError:
        stempel = (datei, 0, 0)
    if _fehler_tabelle is not None and _fehler_tabelle[0] == stempel:
        return _fehler_tabelle[1]
    tabelle = {}
    if stempel[1]:
        try:
            with open(datei, encoding="utf-8") as quelle:
                zeilen = quelle.read().splitlines()
        except OSError:
            zeilen = []
        for zeile in zeilen:
            teile = zeile.split()
            if len(teile) != 3 or teile[0].startswith("#") or teile[1] not in ("read", "write"):
                continue
            nummer = getattr(errno, teile[2], None)
            if isinstance(nummer, int):
                ziel = os.path.realpath(paths.ROOT + "/" + teile[0].lstrip("/"))
                tabelle[ziel, teile[1]] = nummer
    _fehler_tabelle = (stempel, tabelle)
    return tabelle


def fehler_fuer(pfad, art) -> int:
    """Fixture only: the errno that fake/errno injects for reading or writing this file, else 0."""
    if not paths.FAKE:
        return 0
    tabelle = _fehler_laden()
    if not tabelle:
        return 0
    return tabelle.get((os.path.realpath(pfad), art), 0)


def _wirf(pfad, art):
    nummer = fehler_fuer(pfad, art)
    if nummer:
        raise OSError(nummer, os.strerror(nummer), pfad)


# ---------------------------------------------------------------- one-off reads

def lies(pfad, standard=None):
    """Stripped text of a file; standard when it cannot be read."""
    try:
        if paths.FAKE:
            _wirf(pfad, "read")
        ZAEHLER["open"] += 1
        with open(pfad, encoding="utf-8", errors="replace") as datei:
            return datei.read().strip()
    except (OSError, ValueError, TypeError):
        return standard


def lies_zahl(pfad, standard=None):
    try:
        return int(lies(pfad))
    except (TypeError, ValueError):
        return standard


def lies_roh(pfad, n=65536):
    """Raw content, read in pieces of up to n bytes; b"" when the file cannot be read."""
    try:
        if paths.FAKE:
            _wirf(pfad, "read")
        ZAEHLER["open"] += 1
        fd = os.open(pfad, os.O_RDONLY | os.O_CLOEXEC)
    except (OSError, ValueError, TypeError):
        return b""
    try:
        # procfs lists (mounts, diskstats, maps) hand out a page or so per read, so a short read is not the end.
        teile = []
        while True:
            teil = os.read(fd, n)
            if not teil:
                return b"".join(teile)
            teile.append(teil)
    except OSError:
        return b""
    finally:
        os.close(fd)


def cpu_liste(text):
    """'0-3,8' -> [0, 1, 2, 3, 8]"""
    cpus = []
    for teil in (text or "").split(","):
        if teil:
            von, _, bis = teil.partition("-")
            cpus.extend(range(int(von), int(bis or von) + 1))
    return cpus


# ---------------------------------------------------------------- writes

def schreibe(pfad, wert):
    """Writes one value to an existing attribute file. Raises OSError.

    In a fixture every write that would reach the hardware is first appended to fake/writes.log as
    '<monotonic_ns> <path> <value>', so tests can check the order of hardware writes."""
    daten = str(wert).encode("utf-8")
    if paths.FAKE:
        _wirf(pfad, "write")
        if not os.stat(pfad).st_mode & 0o222:       # 0444: the driver lets nobody write (also when we are root)
            raise PermissionError(errno.EACCES, os.strerror(errno.EACCES), pfad)
        with open(paths.fake("writes.log"), "a", encoding="utf-8") as protokoll:
            protokoll.write(f"{time.monotonic_ns()} {paths.echt(pfad)} {wert}\n")
    ZAEHLER["write"] += 1
    fd = os.open(pfad, os.O_WRONLY | os.O_TRUNC | os.O_CLOEXEC)     # no O_CREAT: a vanished attribute stays gone
    try:
        os.write(fd, daten)
    finally:
        os.close(fd)


def ersetze_datei(pfad, inhalt, modus=0o644, sync=False):
    """Replaces a file in one step, so that nobody reads a half-written one. Raises OSError.

    Written through '<pfad>.<pid>.tmp' (two windows may save at the same time); a stale temporary file
    of an earlier run is removed. sync=True also flushes the file and its directory to disk."""
    if paths.NUR_LESEN:
        raise PermissionError(errno.EPERM, "started with sudo: no file is written", pfad)
    ordner = os.path.dirname(pfad) or "."
    os.makedirs(ordner, exist_ok=True)
    daten = inhalt if isinstance(inhalt, bytes) else str(inhalt).encode("utf-8")
    neu = f"{pfad}.{os.getpid()}.tmp"
    try:
        os.unlink(neu)
    except OSError:
        pass
    fd = os.open(neu, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, modus)
    try:
        try:
            rest = memoryview(daten)
            while rest:
                rest = rest[os.write(fd, rest):]
            if sync:
                os.fsync(fd)
        finally:
            os.close(fd)
        os.replace(neu, pfad)
    except BaseException:
        try:
            os.unlink(neu)
        except OSError:
            pass
        raise
    if sync:
        try:
            ordner_fd = os.open(ordner, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
        except OSError:
            return
        try:
            os.fsync(ordner_fd)
        except OSError:
            pass
        finally:
            os.close(ordner_fd)


# ---------------------------------------------------------------- kept descriptors

class Leser:
    """Keeps one polled file open and re-reads it from the start (pread), which saves open and close."""
    __slots__ = ("pfad", "fd", "n")

    def __init__(self, pfad, n=64):
        self.pfad, self.fd, self.n = pfad, -1, n

    def _oeffnen(self) -> int:
        try:
            ZAEHLER["open"] += 1
            self.fd = os.open(self.pfad, os.O_RDONLY | os.O_CLOEXEC)
        except (OSError, ValueError, TypeError):
            self.fd = -1
        return self.fd

    def _veraltet(self) -> bool:
        """Fixture only. A regular file keeps answering after it was removed or replaced; a sysfs
        attribute whose device went away does not (ENODEV). The fixture behaves like sysfs."""
        try:
            offen, jetzt = os.fstat(self.fd), os.stat(self.pfad)
        except OSError:
            return True
        return (offen.st_ino, offen.st_dev) != (jetzt.st_ino, jetzt.st_dev)

    def roh(self):
        """The first n bytes, or None: unreadable, or the driver has no value right now."""
        fd = self.fd
        if paths.FAKE:
            nummer = fehler_fuer(self.pfad, "read")
            if nummer in _KEIN_WERT:
                return None
            if nummer or (fd >= 0 and self._veraltet()):
                self.schliessen()
                if nummer:
                    return None
                fd = -1
        if fd >= 0:
            try:
                ZAEHLER["pread"] += 1
                return os.pread(fd, self.n, 0)
            except OSError as fehler:
                if fehler.errno in _KEIN_WERT:
                    return None
                self.schliessen()
        if self._oeffnen() < 0:         # first use, or once more after an error (device re-plugged)
            return None
        try:
            ZAEHLER["pread"] += 1
            return os.pread(self.fd, self.n, 0)
        except OSError as fehler:
            if fehler.errno not in _KEIN_WERT:
                self.schliessen()
            return None

    def zahl(self):
        try:
            return int(self.roh())      # int() accepts the trailing newline
        except (TypeError, ValueError):
            return None

    def milli(self):
        wert = self.zahl()
        return None if wert is None else wert / 1000

    def schliessen(self) -> None:
        fd, self.fd = self.fd, -1
        if fd >= 0:
            try:
                os.close(fd)
            except OSError:
                pass


class _Einzelleser(Leser):
    """Beyond the pool limit: same interface, but opens and closes for every read."""
    __slots__ = ()

    def roh(self):
        try:
            return super().roh()
        finally:
            self.schliessen()


def leser(pfad, n=64):
    """The shared Leser of a file, None when the file does not exist or cannot be opened."""
    vorhanden = _pool.get(pfad)
    if vorhanden is not None:
        if n > vorhanden.n:
            vorhanden.n = n
        return vorhanden
    if len(_pool) >= _POOL_GRENZE:
        return _Einzelleser(pfad, n) if os.path.exists(pfad) else None
    neu = Leser(pfad, n)
    if neu._oeffnen() < 0:
        return None
    _pool[pfad] = neu
    return neu


def schliesse_alle() -> None:
    """Closes every pooled descriptor (root switch, before a fork that must not inherit them)."""
    for einer in list(_pool.values()):
        einer.schliessen()
    _pool.clear()


class Takt:
    """Rate limiter: faellig() is true at most once per interval."""
    __slots__ = ("sekunden", "naechstes")

    def __init__(self, sekunden):
        self.sekunden, self.naechstes = sekunden, None

    def faellig(self, jetzt) -> bool:
        if self.naechstes is not None and jetzt < self.naechstes:
            return False
        self.naechstes = jetzt + self.sekunden
        return True


def _zuruecksetzen():
    global _fehler_tabelle
    schliesse_alle()
    _fehler_tabelle = None
    for name in ZAEHLER:
        ZAEHLER[name] = 0


paths.bei_wechsel(_zuruecksetzen)
