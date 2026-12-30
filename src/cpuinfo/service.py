"""Background service: drives fans, pumps and displays as configured and gives them back at the end."""
# i18n: done

from __future__ import annotations

import os
import signal
import time

from . import host, paths
from .cooling import zustand

# --restore-fans imports nothing but the lines above, so that it works when half of the program is broken. Everything
# else is imported where it is needed.

HOECHSTENS = 10.0           # seconds between two turns of the loop: heartbeat and watchdog
STANDBY = 1.0               # a jump of the time asleep by more than this many seconds is a resume
LCD_PROBEN = 4              # samples of the CPU temperature in the mean on the display
HERZSCHLAG = 30.0           # the supervisor kills a worker that is silent for so long (WatchdogSec of the unit)
FRIST = 10.0                # seconds a worker gets to stop by itself
WARTEN = (5.0, 60.0)        # shortest and longest pause before a worker is started again
STABIL = 300.0              # a worker that ran for so long starts again with the shortest pause
ENDVERSUCHE, ENDPAUSE = 3, 1.0      # what cannot be given back at the end is tried again
UEBERSPRUNGEN = "another cpuinfo service is running"


def _melde(zeile) -> None:
    """One line for the journal (or service.log). A closed or full log never stops the service."""
    try:
        print(zeile, flush=True)
    except (OSError, ValueError):
        pass


# ---------------------------------------------------------------- one service per user

def _sperren(schreiben=True):
    """The locked file descriptor, None when a running service holds the lock. Raises OSError.

    schreiben: note our pid in it, by which dienstctl finds and wakes the service."""
    import fcntl
    datei = paths.dienst_sperre()
    os.makedirs(os.path.dirname(datei), 0o700, exist_ok=True)
    fd = os.open(datei, os.O_RDWR | os.O_CREAT | os.O_CLOEXEC | os.O_NOFOLLOW, 0o600)
    try:
        # dienstctl probes the lock for an instant with a shared lock: that must not look like another service.
        for versuch in range(5):
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if versuch == 4:
                    os.close(fd)
                    return None
                time.sleep(0.02)
        if schreiben:
            os.ftruncate(fd, 0)
            os.pwrite(fd, f"{os.getpid()}\n".encode(), 0)
    except BaseException:
        try:
            os.close(fd)
        except OSError:
            pass
        raise
    return fd


def _entsperren(fd) -> None:
    """Closing gives the lock back. The file stays: removing it would allow two services."""
    try:
        os.ftruncate(fd, 0)
        os.close(fd)
    except OSError:
        pass


# ---------------------------------------------------------------- giving back

def _wiederherstellen(warum) -> int:
    """Replays the records of the state file. Returns how many could not be given back."""
    vorher = len(zustand.offen())
    if not vorher:
        return 0
    fehler = zustand.wiederherstellen()
    for eintrag, text in fehler:
        _melde(f"{zustand.name(eintrag)}: could not be given back: {text}")
    if vorher > len(fehler):
        _melde(f"restored {vorher - len(fehler)} channels {warum}")
    return len(fehler)


def restore_fans() -> int:
    """--restore-fans: gives back what a service left behind. 0 also when a running service holds the channels."""
    if paths.NUR_LESEN:
        _melde("started with sudo: run this as the user whose service controls the fans")
        return 1
    try:
        fd = _sperren(schreiben=False)
        if fd is None:
            return 0                        # ExecStopPost of a second instance: not our channels
    except (ImportError, OSError) as fehler:
        _melde(f"service lock: {fehler}")   # better without the lock than fans that stay as they are
        fd = -1
    try:
        return 1 if _wiederherstellen("left over from an earlier run") else 0
    finally:
        if fd >= 0:
            os.close(fd)


# ---------------------------------------------------------------- signals

class _Signale:
    """SIGTERM, SIGINT and SIGHUP end the service, SIGUSR1 wakes it. The handlers only set flags; the wakeup
    descriptor makes select() return at once, so that nothing is ever interrupted in the middle of a write."""

    def __init__(self):
        self.ende = self.geweckt = False
        self.lesen, self._schreiben = os.pipe()
        for fd in (self.lesen, self._schreiben):
            os.set_blocking(fd, False)
        self._vorher = {}
        for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            self._vorher[sig] = signal.signal(sig, self._beenden)
        self._vorher[signal.SIGUSR1] = signal.signal(signal.SIGUSR1, self._wecken)
        self._fd_vorher = signal.set_wakeup_fd(self._schreiben, warn_on_full_buffer=False)

    def _beenden(self, *_):
        self.ende = True

    def _wecken(self, *_):
        self.geweckt = True

    def warte(self, sekunden, *weitere) -> list:
        """Sleeps until a signal arrives, one of the descriptors can be read or the time is over."""
        import select
        if self.ende:
            sekunden = 0
        bereit, _, _ = select.select([self.lesen, *weitere], [], [], max(0.0, sekunden))
        if self.lesen in bereit:
            try:
                while os.read(self.lesen, 512):
                    pass
            except BlockingIOError:
                pass
        return bereit

    def zuruecksetzen(self) -> None:
        """The state before; for tests, and in the worker that gets handlers of its own."""
        signal.set_wakeup_fd(self._fd_vorher)
        for sig, vorher in self._vorher.items():
            signal.signal(sig, vorher)
        for fd in (self.lesen, self._schreiben):
            os.close(fd)


def _sd_notify(text) -> None:
    """Tells systemd that the service is alive (Type=notify protocol). Without NOTIFY_SOCKET nothing is loaded."""
    adresse = os.environ.get("NOTIFY_SOCKET")
    if not adresse:
        return
    import socket
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM | socket.SOCK_CLOEXEC) as s:
            s.settimeout(1)
            s.sendto(text.encode(), "\0" + adresse[1:] if adresse.startswith("@") else adresse)
    except OSError:
        pass


# ---------------------------------------------------------------- the display

class _Schirm:
    """One display that the settings name."""

    def __init__(self, geraet, uhr):
        from .cooling.lcd import Lcd
        breite, hoehe, produkt = geraet.lcd
        self.geraet, self.lcd = geraet, Lcd(geraet.id, produkt, (breite, hoehe), uhr=uhr)
        self.einst, self.trotzdem = {}, False
        self.ab = 0.0                       # time of the next step
        self.vermerkt = False               # a record of the state file exists
        self.fremd_ab, self.fremde = 0.0, []
        self.status = {"state": "ok"}

    def schritt(self, cpu, fluessig, warm, kritisch, jetzt) -> float:
        from .cooling import konflikt
        if jetzt >= self.fremd_ab:
            self.fremd_ab = jetzt + 60.0
            self.fremde = [] if self.trotzdem else konflikt.fremde(self.geraet, lcd=True)
        if self.fremde:                     # two programs on one connection break its protocol
            self.beenden()
            self.status = {"state": "error", "code": "conflict", "detail": self.fremde[0][1]}
            return self.fremd_ab - jetzt
        if self.einst["mode"] != "off" and not self.vermerkt:
            self.vermerkt = zustand.merke(self.lcd.eintrag())
        rest = self.lcd.schritt(self.einst, cpu, fluessig, warm, kritisch)
        if self.einst["mode"] == "off":
            self._austragen()
        self.status = dict(self.lcd.status)
        return rest

    def beenden(self) -> None:
        self.lcd.beenden()
        self._austragen()

    def _austragen(self) -> None:
        if self.vermerkt and not self.lcd.gezeigt:
            zustand.vergiss(self.lcd.eintrag())
            self.vermerkt = False


class _Anzeigen:
    """All displays that the settings name. A display without an entry is never touched."""

    def __init__(self, uhr):
        self._uhr, self._schirme = uhr, {}
        self._proben, self._probe_ab = [], 0.0

    def einstellen(self, cfg, kuehlung) -> None:
        from . import config
        da = {geraet.id: geraet for geraet in kuehlung.geraete}
        gewollt = {}
        for geraet_id, geraet in da.items():
            eigene = config.geraet(cfg, geraet_id)
            if geraet.lcd and (eigene.get("lcd") or {}).get("mode"):
                gewollt[geraet_id] = eigene
        for geraet_id in list(self._schirme):
            if geraet_id in da and geraet_id not in gewollt:    # one that is unplugged keeps its place
                self._schirme.pop(geraet_id).beenden()
        for geraet_id, eigene in gewollt.items():
            schirm = self._schirme.get(geraet_id)
            if schirm is None:
                schirm = self._schirme[geraet_id] = _Schirm(da[geraet_id], self._uhr)
            trotzdem = eigene.get("ignore_conflict") is True
            if (schirm.einst, schirm.trotzdem) != (eigene["lcd"], trotzdem):
                schirm.einst, schirm.trotzdem = eigene["lcd"], trotzdem
                schirm.ab = schirm.fremd_ab = 0.0

    def schritt(self, quellen) -> float:
        """Shows what is due; returns the seconds until the next picture."""
        naechstes = HOECHSTENS
        for schirm in self._schirme.values():
            jetzt = self._uhr()
            if jetzt >= schirm.ab - 0.05:
                werte = (None, None, None, None)
                if schirm.einst["mode"] in ("cpu", "liquid"):
                    werte = self._werte(schirm.geraet, quellen, jetzt)
                schirm.ab = jetzt + schirm.schritt(*werte, jetzt)
            naechstes = min(naechstes, schirm.ab - jetzt)
        return naechstes

    def _werte(self, geraet, quellen, jetzt) -> tuple:
        """(CPU temperature, liquid temperature, warm, critical)"""
        cpu = quellen.cpu
        if jetzt >= self._probe_ab:         # one sample for all displays
            self._probe_ab = jetzt + 1.0
            wert = quellen.cpu_schnell()
            self._proben = [] if wert is None else (self._proben + [wert])[-LCD_PROBEN:]
        mittel = sum(self._proben) / len(self._proben) if self._proben else None
        fluessig, art = quellen.wert("liquid", geraet)
        return mittel, fluessig if art == "ok" else None, cpu and cpu.warm, cpu and cpu.kritisch

    def nach_standby(self) -> None:
        for schirm in self._schirme.values():
            schirm.lcd.trennen()
            schirm.ab = 0.0
        self._proben = []

    def beenden(self) -> None:
        for schirm in self._schirme.values():
            schirm.beenden()

    def status(self) -> dict:
        return {geraet_id: schirm.status for geraet_id, schirm in self._schirme.items()}


# ---------------------------------------------------------------- the service itself

def _baue_cpu(cfg):
    """A function for regler.Quellen that finds the CPU temperature."""
    def baue(neu):
        from . import cpu_temp, cpu_topo
        modell, _, familie = cpu_topo.kennung()
        return cpu_temp.finde(cpu_topo.lies_topologie(), modell, familie, cfg(), neu=neu)
    return baue


class _Dienst:
    """The work of the service without signals, lock and sleeping: runde() is one turn of the loop."""

    def __init__(self, alt=False, uhr=time.monotonic):
        self._alt, self._uhr = alt, uhr
        self._beginn, self.runden = uhr(), 0
        self.cfg = self._marke = self.regler = self.anzeigen = self.kuehlung = self.quellen = None
        self._geraete = None                # the list that the displays were compared with
        self._versatz = None
        self._unlesbar = False
        self.geladen = 0                    # how often the settings were read
        self._zu_ende = False

    def beginne(self) -> None:
        """Gives back what an earlier run left behind, reads the settings and looks for the devices."""
        _wiederherstellen("left over from an earlier run")
        self._lade()
        if self._noetig():
            self._baue()

    def _lade(self) -> bool:
        """Reads the settings; False when they cannot be read right now (then the old ones stay in force)."""
        from . import config
        marke = config.marke()              # first: a change while we read is noticed in the next turn
        cfg = config.laden()
        self.geladen += 1
        self._marke = marke
        if cfg.nur_lesen == "unreadable" and self.cfg is not None:
            if not self._unlesbar:
                _melde("the settings file cannot be read: going on with the old settings")
            self._unlesbar = True
            return False
        self._unlesbar = False
        self.cfg = cfg
        return True

    def _noetig(self) -> bool:
        from . import config
        if config.dienst_noetig(self.cfg):
            return True
        return any(config.kanal(self.cfg, geraet_id, kanal_id)["mode"] == "identify"
                   for geraet_id, werte in self.cfg["cooling"]["devices"].items()
                   for kanal_id in (werte.get("channels") or {}))

    def _baue(self) -> None:
        from .cooling import liquid, modell, regler
        mit_liquidctl = any(liquid.kennt(geraet_id) for geraet_id in self.cfg["cooling"]["devices"])
        self.kuehlung = modell.finde(self.cfg, mit_liquidctl=mit_liquidctl)
        self.quellen = regler.Quellen(self.kuehlung, _baue_cpu(lambda: self.cfg), self._uhr)
        self.regler = regler.Regler(self.kuehlung, self.cfg, self.quellen, self._uhr, alt=self._alt, melde=_melde)
        self.anzeigen = _Anzeigen(self._uhr)
        self._versatz = host.bootzeit_versatz()

    def runde(self, geweckt=False):
        """One turn; returns the seconds until the next one, None when there is nothing left to manage."""
        from . import config
        from .cooling import status
        self.runden += 1
        if geweckt or config.marke() != self._marke:
            if self._lade() and self.regler is not None:
                self.regler.neu_laden(self.cfg)
                self._geraete = None
        if not self._noetig():
            return None
        if self.regler is None:
            self._baue()
        versatz = host.bootzeit_versatz()
        if versatz - self._versatz > STANDBY:
            _melde("resumed from standby")
            self.regler.nach_standby()
            self.anzeigen.nach_standby()
        self._versatz = versatz
        naechstes = self.regler.schritt()
        if self.kuehlung.geraete is not self._geraete:
            self._geraete = self.kuehlung.geraete
            self.anzeigen.einstellen(self.cfg, self.kuehlung)
        naechstes = min(naechstes, self.anzeigen.schritt(self.quellen))
        geraete = {geraet_id: dict(eintrag) for geraet_id, eintrag in self.regler.status.items()}
        for geraet_id, eintrag in self.anzeigen.status().items():
            geraete.setdefault(geraet_id, {})["lcd"] = eintrag
        weiteres = {} if self.regler.identify is None else {"identify": self.regler.identify}
        status.schreibe_wenn_neu(geraete, self._marke, self.regler.zustand(), **weiteres)
        return max(0.0, min(naechstes, HOECHSTENS))

    def ende(self) -> int:
        """Gives everything back; may be called again. Returns how many channels could not be given back."""
        if self._zu_ende:
            return 0
        self._zu_ende = True
        fehler = []
        try:
            if self.regler is not None:
                fehler = self.regler.freigeben()
            for _versuch in range(ENDVERSUCHE - 1):
                if not fehler:
                    break
                time.sleep(ENDPAUSE)
                fehler = zustand.wiederherstellen(lambda e: e.get("backend") != "lcd")
            for eintrag, text in fehler:
                _melde(f"{zustand.name(eintrag)}: could not be given back: {text}")
        finally:
            try:
                if self.anzeigen is not None:
                    self.anzeigen.beenden()
            finally:
                _entferne_status()
                self._schreibe_messwerte()
        return len(fehler)

    def _schreibe_messwerte(self) -> None:
        """CPUINFO_PERF=<file>: how much work this run was."""
        datei = os.environ.get("CPUINFO_PERF")
        if not datei:
            return
        import json
        import sys
        from .sysfs import ZAEHLER
        lcd = sys.modules.get(f"{__package__}.cooling.lcd")
        bilder = lcd.ZAEHLER if lcd is not None else {"gerendert": 0, "gesendet": 0}
        inhalt = {"seconds": self._uhr() - self._beginn, "iterations": self.runden, "sysfs": dict(ZAEHLER),
                  "lcd_rendered": bilder["gerendert"], "lcd_sent": bilder["gesendet"]}
        try:
            with open(datei, "w", encoding="utf-8") as ziel:
                json.dump(inhalt, ziel)
        except OSError:
            pass


def _entferne_status() -> None:
    from .cooling import status
    status.entferne()


def _laufen(signale, alt, herz=None, eltern=None) -> int:
    """The loop until a signal comes or nothing is left to manage; whatever happens, the fans are given back."""
    import atexit
    arbeit = _Dienst(alt)
    atexit.register(arbeit.ende)
    try:
        arbeit.beginne()
        while not signale.ende:
            geweckt, signale.geweckt = signale.geweckt, False
            rest = arbeit.runde(geweckt)
            if rest is None:
                _melde("nothing to manage")
                break
            _sd_notify("WATCHDOG=1")
            if herz is not None:
                try:
                    os.write(herz, b".")
                except BlockingIOError:
                    pass
                except OSError:
                    break                       # the supervisor is gone
            if eltern is not None and os.getppid() != eltern:
                _melde("the supervisor is gone")
                break
            signale.warte(rest)
    finally:
        offen = arbeit.ende()
        atexit.unregister(arbeit.ende)
    return 1 if offen else 0


# ---------------------------------------------------------------- without systemd: a supervisor

def _arbeiter(signale, alt, herz) -> None:
    """The forked worker. Never returns."""
    code = 1
    try:
        eltern = os.getppid()
        signale.zuruecksetzen()
        os.set_blocking(herz, False)
        code = _laufen(_Signale(), alt, herz, eltern)
    except BaseException:
        import traceback
        traceback.print_exc()
    finally:
        import sys
        for strom in (sys.stdout, sys.stderr):
            try:
                strom.flush()
            except (OSError, ValueError):
                pass
        os._exit(code)


def _warte_auf_ende(pid, sekunden):
    """Exit status of the worker, None when it still runs after that time."""
    ende = time.monotonic() + sekunden
    while True:
        try:
            fertig, code = os.waitpid(pid, os.WNOHANG)
        except ChildProcessError:
            return 0
        if fertig:
            return code
        if time.monotonic() >= ende:
            return None
        time.sleep(0.02)


def _beaufsichtige(signale, pid, lesen):
    """Waits until the worker is gone or has to go; returns its exit status (None: it cannot be stopped)."""
    letzter = time.monotonic()
    while not signale.ende:
        bereit = signale.warte(letzter + HERZSCHLAG - time.monotonic(), lesen)
        if signale.geweckt:
            signale.geweckt = False
            os.kill(pid, signal.SIGUSR1)
        if lesen in bereit:
            if not os.read(lesen, 512):
                return _toete(pid, 1.0)
            letzter = time.monotonic()
        elif time.monotonic() - letzter >= HERZSCHLAG:
            _melde("the worker does not answer any more")
            return _toete(pid, 0.0)
    try:
        os.kill(pid, signal.SIGTERM)
    except ProcessLookupError:
        pass
    return _toete(pid, FRIST)


def _toete(pid, frist):
    """Waits for the end of the worker for so long, then kills it."""
    code = _warte_auf_ende(pid, frist)
    if code is None:
        os.kill(pid, signal.SIGKILL)
        code = _warte_auf_ende(pid, FRIST)      # one that hangs in the kernel does not die: go on without it
    return code


def _ueberwachen(signale, alt) -> int:
    """--supervised: does what systemd does elsewhere. Restores the fans whenever the worker is gone."""
    from . import dienstctl
    from .sysfs import schliesse_alle
    try:
        os.setsid()                         # the end of the session reaches us as a signal, not as a kill
    except OSError:
        pass                                # leads its session already
    pause = WARTEN[0]
    while not signale.ende:
        dienstctl.protokoll_kuerzen()
        schliesse_alle()
        lesen, schreiben = os.pipe()
        beginn = time.monotonic()
        pid = os.fork()
        if pid == 0:
            os.close(lesen)
            _arbeiter(signale, alt, schreiben)
        os.close(schreiben)
        try:
            code = _beaufsichtige(signale, pid, lesen)
        finally:
            os.close(lesen)
        offen = _wiederherstellen("after the worker had stopped")
        if code == 0 and not signale.ende:
            return 1 if offen else 0        # nothing left to manage
        if code != 0:
            _entferne_reste(pid)
        if signale.ende:
            return 1 if offen else 0
        pause = WARTEN[0] if time.monotonic() - beginn >= STABIL else pause
        _melde(f"the worker ended unexpectedly, next start in {pause:.0f} s")
        ab = time.monotonic() + pause
        while not signale.ende and not signale.geweckt and time.monotonic() < ab:
            signale.warte(ab - time.monotonic())
        signale.geweckt = False
        pause = min(WARTEN[1], pause * 2)
    return 0


def _entferne_reste(pid) -> None:
    """Status files of a worker that was killed."""
    import json
    try:
        with open(paths.status_datei(), encoding="utf-8") as datei:
            if json.load(datei).get("pid") != pid:
                return
        os.unlink(paths.status_datei())
    except (OSError, ValueError, AttributeError):
        pass


# ---------------------------------------------------------------- entry points

def dienst(ueberwacht=False, alt=False) -> int:
    """--service [--supervised]. alt: started as --dienst, by the unit of version 1 that neither restores the fans
    after a crash nor watches us; the runtime directory that this unit asks for gives it away as well."""
    if paths.NUR_LESEN:
        _melde("started with sudo: run the service as the user whose settings it applies")
        return 1
    alt = alt or bool(os.environ.get("RUNTIME_DIRECTORY"))
    signale = _Signale()                    # before the lock: from then on dienstctl may send signals
    try:
        try:
            sperre = _sperren()
        except OSError as fehler:
            _melde(f"service lock: {fehler}")
            return 1
        if sperre is None:
            _melde(UEBERSPRUNGEN)
            return 0
        try:
            return _ueberwachen(signale, alt) if ueberwacht else _laufen(signale, alt)
        finally:
            _entsperren(sperre)             # only now: the fans are given back
    finally:
        signale.zuruecksetzen()
