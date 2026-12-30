"""Monitoring of llama.cpp servers: slots, requests and their log."""
# i18n: done

from __future__ import annotations

import contextlib
import json
import os
import re
import stat
import sys
import time
from collections import Counter, deque, namedtuple

from . import host, paths
from .i18n import N_, uebersetze
from .procs import sauber, startzeit_unix
from .sysfs import lies_roh

ANTWORT_FRIST = 30.0    # seconds a server may compute before it is asked again
NEUER_VERSUCH = 5.0     # seconds between two questions to a server that gives no answer
# Why a server shows no slots; "" once it answers
ZUSTAENDE = {"": "", "starting": N_("starting"), "unreachable": N_("not reachable"),
             "loading": N_("loading the model"), "locked": N_("protected by an API key"),
             "no_slots": N_("slot data is switched off (--no-slots)"), "silent": N_("gives no information")}
HTTP_ZUSTAND = {b"503": "loading", b"401": "locked", b"501": "no_slots"}

# zeit: end as unix time or None, treffer: (accepted, proposed) tokens of speculative decoding (MTP) or None
Anfrage = namedtuple("Anfrage", "zeit slot cache gelesen lesezeit geschrieben schreibzeit treffer")


class Anfragen:
    """The finished requests of a server and their sums"""

    def __init__(self, beobachtet=False):
        self.liste, self.summe = deque(maxlen=300), Counter()
        self.seit = None            # unix time from which on the sums count
        self.beobachtet = beobachtet    # only concluded from the slots: very short requests are missing

    def dazu(self, anfrage):
        self.liste.append(anfrage)
        self.summe["anzahl"] += 1
        for feld in ("cache", "gelesen", "lesezeit", "geschrieben", "schreibzeit"):
            self.summe[feld] += getattr(anfrage, feld)
        if anfrage.treffer:
            self.summe["angenommen"] += anfrage.treffer[0]
            self.summe["vorgeschlagen"] += anfrage.treffer[1]


class LlmProtokoll:
    """Follows what llama-server writes to its log file. It has the exact times of every request, of earlier ones
    too."""

    LESEN = 2**20           # at most that much at a time, at the start from the end of the file
    UHR = re.compile(rb"(\d+)\.(\d\d)\.(\d{3})\.\d{3} ")     # minutes, seconds, milliseconds since the start
    ZEILE = re.compile(rb"(?:" + UHR.pattern + rb")?.*? id +(\d+) \| task -?\d+ \|\s*(.*)")
    ZEIT = re.compile(rb"(prompt eval|eval) time = +(\d+(?:\.\d+)?) ms / +(\d+) tokens")
    TREFFER = re.compile(rb"draft acceptance.*?\( *(\d+) accepted / *(\d+) generated")
    ENDE = re.compile(rb"stop processing: n_\w+ = +(\d+)")

    def __init__(self, datei, start, lesen=True):
        self._datei, self._gestartet = datei, start
        self._start = start         # when the clock of the server stood at zero
        self._neu_beginnen()
        zu_viel = os.fstat(datei.fileno()).st_size - self.LESEN
        self.anfragen.seit = start
        if zu_viel > 0:
            datei.seek(zu_viel)
            datei.readline()
            self.anfragen.seit = None   # then it counts from the first request that was read
        if lesen:
            self.lesen()

    @classmethod
    def finden(cls, prozess, eigene_datei, lesen=True):
        """The log of a server: where its output goes, or the file of --log-file. None when there is none."""
        ordner = f"{paths.PROC}/{prozess.pid}"
        pfade = [f"{ordner}/fd/2", f"{ordner}/fd/1"]
        if eigene_datei:
            pfade.append(paths.ROOT + eigene_datei if os.path.isabs(eigene_datei) else
                         os.path.join(ordner, "cwd", eigene_datei))
        for pfad in pfade:
            with contextlib.suppress(OSError, ValueError):
                if stat.S_ISREG(os.stat(pfad).st_mode):
                    datei = open(pfad, "rb")
                    try:
                        return cls(datei, startzeit_unix(prozess), lesen)
                    except BaseException:
                        datei.close()
                        raise
        return None

    def schliessen(self):
        """Closes the file. What was read stays."""
        self._datei.close()

    def _neu_beginnen(self):
        self.anfragen, self._offen, self._rest, self._stand = Anfragen(), {}, b"", 0.0
        self._kopf = None           # start of a print_timing line whose values follow on lines of their own
        self.beginn = {}            # slot -> unix time since which it works on its request

    def lesen(self):
        """Takes what was added since the last call; nothing is read when the size is the same."""
        if self._datei.closed:
            return
        try:
            groesse, stelle = os.fstat(self._datei.fileno()).st_size, self._datei.tell()
            if groesse == stelle:
                return
            if groesse < stelle:
                self._datei.seek(0)     # the file was emptied
                self._rest = b""
            *zeilen, self._rest = (self._rest + self._datei.read(self.LESEN)).split(b"\n")
            geschrieben = os.fstat(self._datei.fileno()).st_mtime
            aufgeholt = self._datei.tell() >= groesse
        except OSError:
            return
        self._rest = self._rest[-self.LESEN:]
        if aufgeholt and zeilen and (uhr := self.UHR.match(zeilen[-1])):
            # The clock of the server stands still in standby. The file knows when the last line came.
            nachgang = geschrieben - self._start - self._sekunden(*uhr.groups())
            if nachgang > 3:
                self._start += nachgang
        for zeile in zeilen:
            if b"print_timing" in zeile or b"release" in zeile or b"launch_slot_" in zeile:
                treffer, self._kopf = self.ZEILE.match(zeile), None
                if treffer and treffer[5].strip():
                    self._auswerten(*treffer.groups())
                elif treffer:
                    self._kopf = treffer.groups()[:4]
            elif self._kopf and (b"eval time =" in zeile or b"draft acceptance" in zeile):
                self._auswerten(*self._kopf, zeile.strip())

    @staticmethod
    def _sekunden(minuten, sekunden, tausendstel):
        return int(minuten) * 60 + int(sekunden) + int(tausendstel) / 1000

    def _auswerten(self, minuten, sekunden, tausendstel, slot, text):
        ende = host.uhrzeit()
        if minuten:     # time since the start of the server
            stand = self._sekunden(minuten, sekunden, tausendstel)
            if stand < self._stand - 1:     # a new server began in the same file
                rest, kopf = self._rest, self._kopf
                self._neu_beginnen()
                self._rest, self._kopf, self.anfragen.seit = rest, kopf, self._gestartet
            self._stand, ende = stand, self._start + stand
        if text.startswith(b"processing task"):
            self.beginn[int(slot)] = ende
        elif treffer := self.ZEIT.match(text):
            art, ms, token = treffer.groups()
            self._offen.setdefault(slot, {})[art] = int(token), float(ms) / 1000
        elif treffer := self.TREFFER.match(text):
            self._offen.setdefault(slot, {})[b"treffer"] = tuple(map(int, treffer.groups()))
        elif treffer := self.ENDE.match(text):
            daten = self._offen.pop(slot, {})
            self.beginn.pop(int(slot), None)
            if b"eval" in daten:            # otherwise cancelled before anything was written
                gelesen, lesezeit = daten.get(b"prompt eval", (0, 0.0))
                geschrieben, schreibzeit = daten[b"eval"]
                cache = max(0, int(treffer[1]) - gelesen - geschrieben)
                self.anfragen.seit = self.anfragen.seit or ende
                self.anfragen.dazu(Anfrage(ende, int(slot), cache, gelesen, lesezeit, geschrieben, schreibzeit,
                                           daten.get(b"treffer")))


class Slot:
    """A place for one request in llama-server"""

    def __init__(self, nummer):
        self.nummer = nummer
        self.auftrag = None         # number of the current request
        self.beginn = None          # since when it runs, None for those that were there before this program
        self.arbeitet = False
        self.kontext = self.belegt = self.eingabe = self.cache = self.gelesen = self.geschrieben = 0
        self.lesetempo = self.schreibtempo = 0.0    # tokens/s
        self.zuletzt = None         # speed of the last finished answer
        self._lesen = deque(maxlen=4)               # (time, tokens read), only when it went on
        self._schreiben = deque(maxlen=5)           # (time, tokens written)
        self._erster = self._letzter = None         # begin and end of the answer, as in _schreiben
        self._ungenau = False       # at the first entry in _lesen that part had been finished for some time
        self._vorher = None         # time of the previous report

    def neu(self, zeit, daten):
        """Returns the request that was finished since the previous report, otherwise None"""
        arbeitet, auftrag = bool(daten.get("is_processing")), daten.get("id_task")
        fertig = self._fertig() if self.arbeitet and (not arbeitet or auftrag != self.auftrag) else None
        if arbeitet and (not self.arbeitet or auftrag != self.auftrag):
            self.beginn = zeit if self._vorher is not None else None
        if not arbeitet or auftrag != self.auftrag:
            self._lesen.clear()
            self._schreiben.clear()
            self._erster = None
            self.lesetempo = self.schreibtempo = 0.0
        self.arbeitet, self.auftrag = arbeitet, auftrag
        naechstes = daten.get("next_token") or [{}]     # a list or a single entry, depending on the version
        naechstes = naechstes[0] if isinstance(naechstes, list) else naechstes
        self.kontext = int(daten.get("n_ctx") or 0)
        self.eingabe = int(daten.get("n_prompt_tokens") or 0)
        self.cache = int(daten.get("n_prompt_tokens_cache") or 0)
        self.gelesen = self.cache + int(daten.get("n_prompt_tokens_processed") or 0)
        self.geschrieben = int(naechstes.get("n_decoded") or 0)
        self.belegt = (self.eingabe if self.geschrieben else self.gelesen) + self.geschrieben if arbeitet else 0
        if arbeitet and self.geschrieben:
            self._letzter = (zeit, self.geschrieben)
            self._erster = self._erster or self._letzter
            self._schreiben.append(self._letzter)
            # In the first second all that is known is that these tokens came since the previous report.
            punkte = self._schreiben
            if len(punkte) < 2:
                punkte = [(zeit if self._vorher is None else self._vorher, 0), self._letzter]
            self.lesetempo, self.schreibtempo = 0.0, self._tempo(punkte)
        elif arbeitet and (not self._lesen or self.gelesen != self._lesen[-1][1]):
            # A prompt is read in large parts that can take several seconds
            if self._ungenau:
                self._lesen.clear()
            self._ungenau = self._vorher is None
            self._lesen.append((zeit, self.gelesen))
            self.lesetempo = self._tempo(self._lesen)
        self._vorher = zeit
        return fertig

    @staticmethod
    def _tempo(punkte):
        (t1, n1), (t2, n2) = punkte[0], punkte[-1]
        return max(0, n2 - n1) / (t2 - t1) if t2 > t1 else 0.0

    def _fertig(self):
        if not self._erster:
            return None
        tempo = self._tempo((self._erster, self._letzter))
        if self._letzter[0] - self._erster[0] >= 1:
            self.zuletzt = tempo
        if self.beginn is None or not tempo:
            return None
        # Only exact to a second. When the first token came is known only from the speed of the others.
        schreibzeit = self.geschrieben / tempo
        return Anfrage(host.uhrzeit(), self.nummer, self.cache, self.gelesen - self.cache,
                       max(0.0, self._letzter[0] - self.beginn - schreibzeit), self.geschrieben, schreibzeit, None)


def argumente(prozess) -> list:
    """The command line in its parts. A path may contain blanks, so the joined text is only the second choice."""
    roh = lies_roh(f"{paths.PROC}/{prozess.pid}/cmdline").rstrip(b"\0")
    return [sauber(teil.decode("utf-8", "replace")) for teil in roh.split(b"\0")] if roh else prozess.befehl.split()


def option(teile, *namen):
    """Value of a command line option, '--port 8080' or '--port=8080'; the last one counts. None without one."""
    wert = None
    for stelle, teil in enumerate(teile):
        name, gleich, rest = teil.partition("=")
        if name in namen:
            if gleich:
                wert = rest
            elif stelle + 1 < len(teile):
                wert = teile[stelle + 1]
    return wert or None


def ziel(rechner, port) -> tuple:
    """(addresses to try, port) for the values of --host and --port; no address when it is no TCP server."""
    port = int(port) if port and port.isdecimal() and 0 < int(port) < 65536 else 8080
    rechner = (rechner or "").strip().strip("[]").lower()
    if "/" in rechner or rechner.endswith(".sock"):     # listens on a socket file
        return (), port
    if rechner in ("", "*", "0.0.0.0", "::"):           # all addresses, so this one too
        return ("127.0.0.1",), port
    return ("127.0.0.1", "::1") if rechner == "localhost" else (rechner,), port


class LlmServer:
    """A running llama-server. It answers only when it is done with its current step, which can take seconds. So
    nobody ever waits here: send the question, collect the answer later.

    lesen=False: the caller reads the log later with protokoll.lesen()."""

    def __init__(self, prozess, uhr=time.monotonic, lesen=True):
        teile = argumente(prozess)
        self.pid, self.start, self._uhr = prozess.pid, prozess.start, uhr
        self._rechner, self._port = ziel(option(teile, "--host"), option(teile, "--port"))
        datei = option(teile, "--model", "-m") or option(teile, "--hf-repo", "-hf", "-hfr") or ""
        self.modell = re.sub(r"(-\d+-of-\d+)?\.gguf$", "", os.path.basename(datei))
        self.name = option(teile, "--alias", "-a") or self.modell or "llama-server"
        self.slots = {}
        self.protokoll = LlmProtokoll.finden(prozess, option(teile, "--log-file"), lesen)
        self._eigene = Anfragen(True)   # in case the log has nothing
        self.lage = "starting"          # key of ZUSTAENDE
        self._verbindung, self._antwort = None, b""
        self._gesendet = self._leer = 0.0   # when the question was sent; when there was no answer yet
        self._pause_bis = None          # no question before that

    @property
    def zustand(self) -> str:
        """Why there are no slots, in the language of the user; empty as soon as the server gives information."""
        return uebersetze(ZUSTAENDE[self.lage])

    def _auflegen(self):
        if self._verbindung is not None:
            self._verbindung.close()
        self._verbindung, self._antwort = None, b""

    def trennen(self):
        """The end: closes the connection and the log file."""
        self._auflegen()
        if self.protokoll:
            self.protokoll.schliessen()

    def _ohne_antwort(self, lage):
        self.slots, self.lage = {}, lage
        if lage != "loading":           # that is over soon; the others would only fill the log of the server
            self._pause_bis = self._uhr() + NEUER_VERSUCH

    def abfragen(self):
        """Sends the next question, unless the server still works on the previous one."""
        jetzt = self._uhr()
        if self._verbindung is not None:
            if jetzt - self._gesendet < ANTWORT_FRIST:
                return
            self._auflegen()
        if self._pause_bis is not None and jetzt < self._pause_bis:
            return
        self._pause_bis = None
        try:
            for rechner in self._rechner:
                self._verbindung = host.verbinde((rechner, self._port), 0.1)
                if self._verbindung is not None:
                    self._rechner = rechner,
                    break
            else:
                raise OSError("no answer")
            self._verbindung.sendall(b"GET /slots HTTP/1.0\r\nHost: localhost\r\n\r\n")
            self._verbindung.setblocking(False)
            self._gesendet = self._leer = self._uhr()
        except OSError:
            self._auflegen()
            self._ohne_antwort("unreachable")

    def _zeitpunkt(self, jetzt) -> float:
        """When the counters in the answer were read. It is collected up to a tick later, or earlier after a key; taken
        for the time of the reading, that would make the speed jump. The kernel knows how long ago the last data
        arrived (TCP_INFO, tcpi_last_data_recv in ms). Without it: the middle of the time in question."""
        try:
            info = self._verbindung.getsockopt(6, 11, 56)       # IPPROTO_TCP, TCP_INFO
            if len(info) == 56:
                return min(jetzt, max(self._gesendet, jetzt - int.from_bytes(info[52:], sys.byteorder) / 1000))
        except (OSError, AttributeError):
            pass
        return (self._leer + jetzt) / 2

    def abholen(self):
        """Takes the answer when it is there."""
        if self._verbindung is None:
            return
        try:
            while teil := self._verbindung.recv(65536):
                self._antwort += teil
        except BlockingIOError:
            if not self._antwort:
                self._leer = self._uhr()
            return
        except OSError:
            pass
        antwort, zeit = self._antwort, self._zeitpunkt(self._uhr())
        self._auflegen()
        kopf, _leer, inhalt = antwort.partition(b"\r\n\r\n")
        nummer = (kopf.split(b" ")[1:2] or [b""])[0]
        try:
            daten = json.loads(inhalt) if nummer == b"200" else None
            if not isinstance(daten, list):
                raise ValueError
            alt = self.slots
            self.slots = {d["id"]: alt.get(d["id"]) or Slot(d["id"]) for d in daten}
            for d in daten:
                fertig = self.slots[d["id"]].neu(zeit, d)
                if fertig:
                    self._eigene.seit = self._eigene.seit or fertig.zeit
                    self._eigene.dazu(fertig)
            self.lage = ""
        except (ValueError, KeyError, TypeError, AttributeError, OverflowError, RecursionError):
            self._ohne_antwort(HTTP_ZUSTAND.get(nummer, "silent"))

    def summe(self, name):
        return sum(getattr(slot, name) for slot in self.slots.values())

    def aktive(self):
        return sum(slot.arbeitet for slot in self.slots.values())

    def dauer(self, slot):
        """For how many seconds the slot has been working on its request, None when unknown"""
        if self.protokoll and slot.nummer in self.protokoll.beginn:
            return max(0.0, host.uhrzeit() - self.protokoll.beginn[slot.nummer])
        return None if slot.beginn is None else max(0.0, self._uhr() - slot.beginn)

    @property
    def anfragen(self):
        return self.protokoll.anfragen if self.protokoll and self.protokoll.anfragen.liste else self._eigene
