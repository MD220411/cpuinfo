"""Pty driver for the screen tests: runs the program in its own terminal, types, resizes, collects."""

from __future__ import annotations

import errno
import os
import re
import select
import shutil
import signal
import struct
import sys
import tempfile
import time

from . import REPO, SRC

# Key names for tasten(); everything else is sent as written. Sequences as xterm sends them in keypad mode.
TASTEN = {
    "Esc": "\x1b", "Enter": "\r", "Tab": "\t", "Space": " ", "Backspace": "\x7f",
    "Up": "\x1bOA", "Down": "\x1bOB", "Right": "\x1bOC", "Left": "\x1bOD", "Home": "\x1bOH", "End": "\x1bOF",
    "PgUp": "\x1b[5~", "PgDn": "\x1b[6~", "Del": "\x1b[3~", "ShiftTab": "\x1b[Z",
    "F1": "\x1bOP", "F2": "\x1bOQ", "F3": "\x1bOR", "F4": "\x1bOS", "F5": "\x1b[15~", "F6": "\x1b[17~",
    "F7": "\x1b[18~", "F8": "\x1b[19~", "F9": "\x1b[20~", "F10": "\x1b[21~",
}
SANDKASTEN = {      # environment variable -> directory below the private home of one run
    "HOME": "home", "XDG_CONFIG_HOME": "config", "XDG_DATA_HOME": "data", "XDG_STATE_HOME": "state",
    "XDG_CACHE_HOME": "cache", "XDG_RUNTIME_DIR": "run", "CPUINFO_STATE_DIR": "cpuinfo-state",
}
ENTFERNT = ("DBUS_SESSION_BUS_ADDRESS", "CPUINFO_ALLOW_LEGACY", "COLUMNS", "LINES", "NOTIFY_SOCKET")
# CSI, OSC, DCS and the short two- and three-byte escape sequences.
STEUERUNG = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]|\x1b[\]P][^\x07\x1b]*(?:\x07|\x1b\\)?|\x1b[()*+][0-9A-B]|\x1b[=>78DEHMNOZc]")
GERAETEFRAGE = b"\x1b[c"            # DA1; every terminal answers it
FARBFRAGE = b"\x1b]11;?"            # OSC 11, background colour


class Schirm:
    """What a terminal shows after the given output: characters only, no colours. It knows the sequences that
    curses uses for TERM=xterm-256color; anything else is ignored."""
    TEILE = re.compile(r"\x1b\[([0-?]*)[ -/]*([@-~])|\x1b[\]P][^\x07\x1b]*(?:\x07|\x1b\\\\)?|\x1b[()*+][0-9A-B]"
                       r"|\x1b([=>78DEHMNOZc])|([\x00-\x1f])|([^\x00-\x1f]+)")

    def __init__(self, breite, hoehe):
        self.breite, self.hoehe = breite, hoehe
        self.zellen = [[" "] * breite for _ in range(hoehe)]
        self.y = self.x = 0
        self.oben, self.unten = 0, hoehe - 1        # scroll region
        self.letztes, self.gemerkt = " ", (0, 0)

    def groesse(self, breite, hoehe):
        """The terminal was resized: what fits stays."""
        alt, self.breite, self.hoehe = self.zellen, breite, hoehe
        self.zellen = [[alt[y][x] if y < len(alt) and x < len(alt[y]) else " " for x in range(breite)]
                       for y in range(hoehe)]
        self.oben, self.unten = 0, hoehe - 1
        self.y, self.x = min(self.y, hoehe - 1), min(self.x, breite - 1)

    def zeilen(self) -> list:
        return ["".join(zeile).rstrip() for zeile in self.zellen]

    def _rollen(self, oben, anzahl):
        """Lines from 'oben' to the end of the region move up (anzahl > 0) or down."""
        for _ in range(min(abs(anzahl), self.hoehe)):
            if anzahl > 0:
                del self.zellen[oben]
                self.zellen.insert(self.unten, [" "] * self.breite)
            else:
                del self.zellen[self.unten]
                self.zellen.insert(oben, [" "] * self.breite)

    def _schreibe(self, text):
        for zeichen in text:
            if self.x >= self.breite:       # the line is full: only the next character wraps
                self.x = 0
                self._weiter()
            self.zellen[self.y][self.x] = self.letztes = zeichen
            self.x += 1

    def _weiter(self):
        if self.y == self.unten:
            self._rollen(self.oben, 1)
        else:
            self.y = min(self.hoehe - 1, self.y + 1)

    def nimm(self, ausgabe):
        for teil in self.TEILE.finditer(ausgabe):
            if teil[5]:
                self._schreibe(teil[5])
            elif teil[4]:
                self._steuerzeichen(teil[4])
            elif teil[2]:
                self._csi(teil[1], teil[2])
            elif teil[3] == "M":
                if self.y == self.oben:
                    self._rollen(self.oben, -1)
                else:
                    self.y = max(0, self.y - 1)
            elif teil[3] == "7":
                self.gemerkt = self.y, self.x
            elif teil[3] == "8":
                self.y, self.x = self.gemerkt

    def _steuerzeichen(self, zeichen):
        if zeichen == "\r":
            self.x = 0
        elif zeichen == "\n":
            self._weiter()
        elif zeichen == "\b":
            self.x = max(0, min(self.x, self.breite - 1) - 1)
        elif zeichen == "\t":
            self.x = min(self.breite - 1, (self.x // 8 + 1) * 8)

    def _csi(self, werte, art):
        if werte[:1] in ("?", ">", "<", "="):
            if werte == "?1049" and art == "h":
                self.zellen = [[" "] * self.breite for _ in range(self.hoehe)]
            return
        zahlen = [int(w) if w.isdecimal() else 0 for w in werte.split(";")]
        n = max(1, zahlen[0])
        self.x = min(self.x, self.breite - 1) if art != "m" else self.x
        zeile = self.zellen[self.y]
        if art in "Hf":
            self.y = min(self.hoehe, n) - 1
            self.x = min(self.breite, max(1, zahlen[1] if len(zahlen) > 1 else 1)) - 1
        elif art == "d":
            self.y = min(self.hoehe, n) - 1
        elif art == "G":
            self.x = min(self.breite, n) - 1
        elif art == "A":
            self.y = max(0, self.y - n)
        elif art == "B":
            self.y = min(self.hoehe - 1, self.y + n)
        elif art == "C":
            self.x = min(self.breite - 1, self.x + n)
        elif art == "D":
            self.x = max(0, self.x - n)
        elif art == "K":
            von, bis = {0: (self.x, self.breite), 1: (0, self.x + 1)}.get(zahlen[0], (0, self.breite))
            zeile[von:bis] = [" "] * (bis - von)
        elif art == "J":
            von, bis = {0: (self.y + 1, self.hoehe), 1: (0, self.y)}.get(zahlen[0], (0, self.hoehe))
            for y in range(von, bis):
                self.zellen[y] = [" "] * self.breite
            if zahlen[0] < 2:
                self._csi(str(zahlen[0]), "K")
        elif art == "X":
            zeile[self.x:self.x + n] = [" "] * min(n, self.breite - self.x)
        elif art == "P":
            zeile[self.x:] = (zeile[self.x + n:] + [" "] * n)[:self.breite - self.x]
        elif art == "@":
            zeile[self.x:] = ([" "] * n + zeile[self.x:])[:self.breite - self.x]
        elif art == "b":
            self._schreibe(self.letztes * n)
        elif art in "LM":
            self._rollen(self.y, n if art == "M" else -n)
        elif art in "ST":
            self._rollen(self.oben, n if art == "S" else -n)
        elif art == "r":
            self.oben = n - 1
            self.unten = min(self.hoehe, zahlen[1] if len(zahlen) > 1 and zahlen[1] else self.hoehe) - 1
            self.y = self.x = 0


class Tui:
    """One run of the program in a pseudo terminal of its own.

        with Tui(80, 24) as tui:
            tui.tasten(["1", "Esc", "q"])
            code = tui.ende()
        tui.ausgabe     # everything the program wrote, escape sequences included

    Config, cache, runtime and state directories point into a temporary directory that is removed at
    the end, so a run never reads or changes the files of the user who runs the tests.
    umgebung adds or replaces environment variables (None removes one), e.g. CPUINFO_ROOT or LANG.
    antworten=False plays a terminal that answers no query; hintergrund="rgb:ffff/ffff/ffff" one that
    reports a light background."""

    def __init__(self, breite=80, hoehe=24, argumente=(), umgebung=None, antworten=True, hintergrund=None,
                 befehl=None):
        self.breite, self.hoehe = breite, hoehe
        self.befehl = list(befehl) if befehl else [sys.executable, "-m", "cpuinfo"]
        self.befehl += list(argumente)
        self.zusatz = dict(umgebung or {})
        self.antworten, self.hintergrund = antworten, hintergrund
        self.pid = self.fd = self.code = self.ordner = None
        self.abgewuergt = False         # True when ende() had to kill the program
        self.roh = b""
        self._geprueft = 0              # how much of roh was searched for terminal queries
        self._schirm, self._gezeigt = Schirm(breite, hoehe), 0      # and how much of ausgabe is on the screen

    # ------------------------------------------------------------ start and end

    def umgebung(self) -> dict:
        umgebung = {name: wert for name, wert in os.environ.items() if name not in ENTFERNT}
        for name, unterordner in SANDKASTEN.items():
            pfad = os.path.join(self.ordner, unterordner)
            os.makedirs(pfad, 0o700, exist_ok=True)
            umgebung[name] = pfad
        umgebung.update(TERM="xterm-256color", LANG="C.UTF-8", LC_ALL="C.UTF-8", PYTHONDONTWRITEBYTECODE="1")
        umgebung["PYTHONPATH"] = os.pathsep.join(filter(None, (SRC, os.environ.get("PYTHONPATH"))))
        for name, wert in self.zusatz.items():
            if wert is None:
                umgebung.pop(name, None)
            else:
                umgebung[name] = str(wert)
        return umgebung

    def start(self):
        import fcntl
        import pty
        import termios
        self.ordner = tempfile.mkdtemp(prefix="cpuinfo-tui-")
        umgebung = self.umgebung()
        groesse = struct.pack("HHHH", self.hoehe, self.breite, 0, 0)
        self.pid, self.fd = pty.fork()
        if self.pid == 0:       # child: its terminal is the new pty, never one that existed before
            try:
                fcntl.ioctl(0, termios.TIOCSWINSZ, groesse)
                os.chdir(REPO)
                os.execvpe(self.befehl[0], self.befehl, umgebung)
            except BaseException as fehler:     # noqa: nothing of the test process may run on in the child
                os.write(2, f"tui: cannot start {self.befehl[0]}: {fehler}\n".encode())
            os._exit(127)
        return self

    def __enter__(self):
        return self.start()

    def __exit__(self, *fehler):
        self.schliessen()

    def laeuft(self) -> bool:
        if self.pid is None or self.code is not None:
            return False
        pid, zustand = os.waitpid(self.pid, os.WNOHANG)
        if pid:
            self.code = self._code(zustand)
        return self.code is None

    @staticmethod
    def _code(zustand) -> int:
        """Exit code, or the negative signal number."""
        return os.WEXITSTATUS(zustand) if os.WIFEXITED(zustand) else -os.WTERMSIG(zustand)

    def ende(self, zeitlimit=10.0) -> int:
        """Waits for the program to end by itself and returns its exit code (negative: killed by that
        signal). After the time limit the program is killed and abgewuergt is set."""
        schluss = time.monotonic() + zeitlimit
        while self.laeuft() and time.monotonic() < schluss:
            self._lies(0.05)
        if self.code is None and self.pid is not None:
            self.abgewuergt = True
            try:
                os.kill(self.pid, signal.SIGKILL)       # our own child
            except ProcessLookupError:
                pass
            self.code = self._code(os.waitpid(self.pid, 0)[1])
        while self._lies(0.05):
            pass
        return self.code

    def schliessen(self):
        """Ends the program if it still runs, closes the terminal and removes the private directories."""
        if self.pid is not None and self.code is None:
            self.ende(0)
        if self.fd is not None:
            try:
                os.close(self.fd)
            except OSError:
                pass
            self.fd = None
        if self.ordner:
            shutil.rmtree(self.ordner, ignore_errors=True)
            self.ordner = None

    # ------------------------------------------------------------ output

    def _lies(self, warten) -> bool:
        """Takes what the program wrote within the time; False when nothing came."""
        if self.fd is None:
            return False
        try:
            if not select.select([self.fd], [], [], max(0.0, warten))[0]:
                return False
            teil = os.read(self.fd, 65536)
        except OSError as fehler:
            if fehler.errno not in (errno.EIO, errno.EBADF):    # EIO: the program closed its side
                raise
            return False
        if not teil:
            return False
        self.roh += teil
        self._beantworten()
        return True

    def _beantworten(self):
        """Plays the terminal for the two queries the program sends at its start."""
        if not self.antworten:
            self._geprueft = len(self.roh)
            return
        while True:
            stelle = self.roh.find(GERAETEFRAGE, self._geprueft)
            if stelle < 0:
                self._geprueft = max(self._geprueft, len(self.roh) - len(GERAETEFRAGE) + 1)
                return
            antwort = b""
            if self.hintergrund and FARBFRAGE in self.roh[self._geprueft:stelle]:
                antwort += b"\x1b]11;" + self.hintergrund.encode() + b"\x1b\\"
            self._geprueft = stelle + len(GERAETEFRAGE)
            self.sende(antwort + b"\x1b[?62;22c")

    @property
    def ausgabe(self) -> str:
        """Everything written so far, escape sequences included."""
        return self.roh.decode("utf-8", "replace")

    def text(self) -> str:
        """The output without escape sequences (not a screen picture: positions are lost)."""
        return STEUERUNG.sub(" ", self.ausgabe)

    def schirm(self) -> list:
        """The lines that the terminal shows now."""
        ausgabe = self.roh.decode("utf-8", "ignore")
        # a sequence may be cut at the end: leave a started one for the next call
        ende = ausgabe.rfind("\x1b")
        if ende < 0 or len(ausgabe) - ende > 40 or STEUERUNG.match(ausgabe, ende):
            ende = len(ausgabe)
        self._schirm.nimm(ausgabe[self._gezeigt:ende])
        self._gezeigt = max(self._gezeigt, ende)
        return self._schirm.zeilen()

    def warte(self, sekunden):
        """Lets the program run for that long and keeps collecting its output."""
        schluss = time.monotonic() + sekunden
        while True:
            rest = schluss - time.monotonic()
            if rest <= 0:
                return
            if not self._lies(min(rest, 0.05)) and not self.laeuft():
                return

    def warte_auf(self, muster, zeitlimit=10.0, ab=0) -> bool:
        """True as soon as the regular expression is found in text()[ab:]."""
        schluss = time.monotonic() + zeitlimit
        while True:
            if re.search(muster, self.text()[ab:]):
                return True
            if time.monotonic() >= schluss or (not self._lies(0.05) and not self.laeuft()):
                return bool(re.search(muster, self.text()[ab:]))

    def warte_auf_bild(self, zeitlimit=20.0) -> bool:
        """True when the first screen is drawn; keys typed before that could be lost in the start-up queries."""
        return self.warte_auf(r"\S{2,}\s+\S{2,}[\s\S]*\S{2,}\s+\S{2,}", zeitlimit)

    # ------------------------------------------------------------ input

    def sende(self, daten):
        if isinstance(daten, str):
            daten = daten.encode("utf-8")
        while daten and self.fd is not None:
            try:
                daten = daten[os.write(self.fd, daten):]
            except OSError as fehler:
                if fehler.errno in (errno.EIO, errno.EBADF):    # the program is gone
                    return
                raise

    def tasten(self, folge, pause=0.2):
        """Types the keys one after the other; names from TASTEN ("Esc", "Enter", "F1", …) or plain text.
        The pause lets the program draw after every key and keeps a lone Esc apart from what follows."""
        for taste in folge:
            self.sende(TASTEN.get(taste, taste))
            self.warte(pause)

    def groesse(self, breite, hoehe, pause=0.3):
        """Resizes the terminal while the program runs."""
        import fcntl
        import termios
        self.schirm()
        self.breite, self.hoehe = breite, hoehe
        self._schirm.groesse(breite, hoehe)
        fcntl.ioctl(self.fd, termios.TIOCSWINSZ, struct.pack("HHHH", hoehe, breite, 0, 0))
        self.warte(pause)
