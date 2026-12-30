"""Measurement history for the curves, in several time resolutions."""
# i18n: done

from __future__ import annotations

import json
import os
import time
import weakref
from array import array

from . import host, paths
from .konst import ZEITSTUFEN
from .sysfs import Takt, ersetze_datei, lies_roh


LAENGE = 600                # columns per series
SPITZEN = ("temp", "gputemp")   # here the highest value of a column counts, otherwise the average
SICHERN_ALLE = 60           # seconds between two saves
GRENZE = 1e15               # anything beyond is not a measurement
LEER = float("nan")         # "nothing measured" inside the ring buffers; no reader ever sees it
SCHLUESSEL = {1: ("zeit", "spalte", "reihen"), 2: ("time", "columns", "series")}    # per version of the file
GPU_NAMEN = {"gpu": "gpu0", "gputemp": "gputemp0", "vram": "vram0"}

_verlaeufe = weakref.WeakSet()      # objects that may hold the lock


def ist_spitze(name) -> bool:
    """temp, gputemp and the numbered gputemp0, gputemp1, …"""
    return name.rstrip("0123456789") in SPITZEN


def brauchbar(wert) -> bool:
    """A finite number of sensible size (NaN fails the comparison)."""
    return isinstance(wert, (int, float)) and abs(wert) < GRENZE


class Reihe:
    """One series: a ring buffer that reads like a list, the newest value last, None where nothing was measured."""
    __slots__ = ("_feld", "_ende", "_laenge", "_anzahl", "_spitze", "belegt")

    def __init__(self, werte=(None,), spitze=False):
        self._feld = array("f", [LEER]) * LAENGE
        self._ende = self._laenge = 0       # position after the newest value, number of columns
        self._anzahl = 0                    # measurements that the newest column holds
        self._spitze = spitze
        self.belegt = 0                     # columns with a value
        for wert in werte:
            self.weiter(1, wert if brauchbar(wert) else None)
        self._anzahl = 1

    def __len__(self):
        return self._laenge

    # Positions are counted back from _ende and may be negative, which the array understands.

    def __iter__(self):
        feld = self._feld
        for stelle in range(self._ende - self._laenge, self._ende):
            wert = feld[stelle]
            yield wert if wert == wert else None

    def __reversed__(self):
        feld = self._feld
        for stelle in range(self._ende - 1, self._ende - self._laenge - 1, -1):
            wert = feld[stelle]
            yield wert if wert == wert else None

    def __getitem__(self, stelle):
        if isinstance(stelle, slice):
            return [self[i] for i in range(*stelle.indices(self._laenge))]
        if stelle < 0:
            stelle += self._laenge
        if not 0 <= stelle < self._laenge:
            raise IndexError(stelle)
        wert = self._feld[self._ende - self._laenge + stelle]
        return wert if wert == wert else None

    def weiter(self, spalten, wert=None):
        """Appends columns that hold wert; the oldest ones drop out."""
        feld, neu = self._feld, LEER if wert is None else wert
        for _ in range(min(spalten, LAENGE)):
            alt = feld[self._ende]
            self.belegt += (wert is not None) - (alt == alt)
            feld[self._ende] = neu
            self._ende = (self._ende + 1) % LAENGE
        self._laenge = min(LAENGE, self._laenge + spalten)
        self._anzahl = 0

    def nimm(self, wert):
        """Adds a measurement to the newest column."""
        stelle = self._ende - 1
        bisher = self._feld[stelle]
        if bisher != bisher:
            self._feld[stelle] = wert
            self._anzahl = 1
            self.belegt += 1
            return
        self._anzahl += 1
        self._feld[stelle] = max(bisher, wert) if self._spitze else bisher + (wert - bisher) / self._anzahl

    def als_json(self) -> str:
        return "[" + ",".join(["%.1f" % wert if wert == wert else "null" for wert in
                               (self._feld[i] for i in range(self._ende - self._laenge, self._ende))]) + "]"


def migriere_gpu(reihen):
    """Renames the series gpu, gputemp and vram of the time with a single GPU to gpu0, gputemp0 and vram0.

    reihen is {time step: {name: series}}; it is changed in place and returned. A series that already has
    the new name stays. Not called here: Werte switches the names over."""
    for serien in reihen.values():
        for alt, neu in GPU_NAMEN.items():
            if alt in serien:
                reihe = serien.pop(alt)
                serien.setdefault(neu, reihe)
    return reihen


class Verlauf:
    """The series of the curves in several time steps. One column covers 1 to 60 seconds.

    They survive a restart of the program, but not of the machine (the file lies in the runtime directory).
    Of several running instances only the one that holds the lock writes the file."""

    LAENGE = LAENGE

    def __init__(self, laden=True, uhr=time.monotonic):
        self.reihen = {stufe: {} for stufe in ZEITSTUFEN}   # per time step: name -> Reihe, only those with a value
        self._spalte = {}           # per time step: running number of the newest column
        self._zuletzt = 0.0         # time of the last measurement
        self._gesichert = 0.0       # _zuletzt when the file was written or read
        self._sperre = -1           # descriptor of the lock file while this instance is the one that writes
        self._uhr, self._takt = uhr, Takt(SICHERN_ALLE)
        self._takt.faellig(uhr())   # the first save is due one interval from now
        _verlaeufe.add(self)
        if laden:
            self._laden()

    def neu(self, werte, abstand=1.0):
        """Once per measurement: name -> value or None. abstand: seconds between two measurements."""
        jetzt = host.uhrzeit()
        # A measurement that comes a little late leaves no gap.
        pause = not 0 <= jetzt - self._zuletzt < max(3, 2 * abstand + 1)
        self._zuletzt = jetzt
        werte = {name: wert for name, wert in werte.items() if brauchbar(wert)}
        for stufe, reihen in self.reihen.items():
            nummer = int(jetzt // stufe)
            neue = min(LAENGE, nummer - self._spalte.get(stufe, nummer))
            if neue < 0:        # the clock was set back
                neue = 1
            self._spalte[stufe] = nummer
            if neue:
                for name, reihe in reihen.items():
                    if neue > 1:
                        reihe.weiter(neue - 1, None if pause else werte.get(name))
                    reihe.weiter(1)
            for name, wert in werte.items():
                reihe = reihen.get(name)
                if reihe is None:
                    reihe = reihen[name] = Reihe(spitze=ist_spitze(name))
                reihe.nimm(wert)
            if neue:
                for name in [name for name, reihe in reihen.items() if not reihe.belegt]:
                    del reihen[name]

    # ------------------------------------------------------------ file

    def sichern(self) -> bool:
        """Writes the history now, unless another instance does that or there is nothing new. True: written."""
        if paths.NUR_LESEN or self._zuletzt == self._gesichert:
            return False
        datei = paths.verlauf_datei()
        if not os.path.isdir(os.path.dirname(datei)):
            return False        # creating the runtime directory is up to the system
        if not self._sperren(datei):
            return False
        reihen = ",".join(f'"{stufe}":{{' + ",".join(f"{json.dumps(name)}:{reihe.als_json()}" for name, reihe in
                                                    serien.items()) + "}" for stufe, serien in self.reihen.items())
        kopf = json.dumps({"version": 2, "time": self._zuletzt, "columns": self._spalte})
        try:
            ersetze_datei(datei, f'{kopf[:-1]}, "series": {{{reihen}}}}}\n', 0o600)
        except OSError:
            return False
        self._gesichert = self._zuletzt
        return True

    def sichern_wenn_faellig(self) -> bool:
        """For the main loop: sichern() once per SICHERN_ALLE seconds, however often it is called."""
        return self._takt.faellig(self._uhr()) and self.sichern()

    def _sperren(self, datei) -> bool:
        """True while this instance is the one that writes. The first one to save is, until it ends."""
        if self._sperre >= 0:
            return True
        import fcntl
        name = datei[:-len("-v2.json")] + ".lock"
        try:
            fd = os.open(name, os.O_RDWR | os.O_CREAT | os.O_CLOEXEC | os.O_NOFOLLOW, 0o600)
        except OSError:
            return False
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            os.close(fd)
            return False
        except OSError:
            pass        # a file system without locks: the file is still replaced in one step
        self._sperre = fd
        return True

    def freigeben(self) -> None:
        """Lets another instance write from now on. The end of the program does the same."""
        fd, self._sperre = self._sperre, -1
        if fd >= 0:
            os.close(fd)

    def _laden(self):
        """Reads the file; that of version 1 only while there is none of version 2."""
        roh = lies_roh(paths.verlauf_datei()) or lies_roh(paths.verlauf_alt())
        if not roh:
            return
        try:
            daten = json.loads(roh)
            zeit, spalte, reihen = SCHLUESSEL[daten.get("version", 1)]
            neu = {stufe: {name: Reihe(werte[-LAENGE:], ist_spitze(name))
                           for name, werte in daten[reihen][str(stufe)].items()} for stufe in ZEITSTUFEN}
            spalten = {stufe: int(daten[spalte][str(stufe)]) for stufe in ZEITSTUFEN}
            zuletzt = float(daten[zeit])
        except (ValueError, KeyError, TypeError, AttributeError, OverflowError, RecursionError):
            return      # damaged or from a program this one does not know: start empty
        self.reihen = {stufe: {name: reihe for name, reihe in serien.items() if reihe.belegt}
                       for stufe, serien in neu.items()}
        self._spalte, self._zuletzt, self._gesichert = spalten, zuletzt, zuletzt


def _zuruecksetzen():
    for verlauf in list(_verlaeufe):
        verlauf.freigeben()


paths.bei_wechsel(_zuruecksetzen)
