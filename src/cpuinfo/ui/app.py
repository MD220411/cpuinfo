"""The live view: class Oberflaeche, assembled from the section mixins, its main loop, and starte()."""
# i18n: done

from __future__ import annotations

import contextlib
import curses
import json
import os
import signal
import sys
import termios
import time

from . import state
from .. import config, paths, sysfs
from ..i18n import _
from ..konst import KONTROLLE, PCIE_TAKT, PROZESSE_SELTEN, PROZESSE_TAKT, RUHE_FAKTOR, RUHE_HOECHSTENS
from ..stress import Last, Waechter, text_nicht_fest
from ..werte import FEHLER, Werte
from .chrome import Rahmenwerk
from .draw import Zeichnen
from .keys import RAD_RUNTER, SEITEN_NAME, Tasten
from .layout import Anordnung
from .proclist import Prozessliste
from .proctable import Prozesstabelle
from .sec_cooling import TeilKuehlung
from .sec_cpu import TeilCpu
from .sec_gpu import TeilGpu
from .sec_llm import TeilLlm
from .sec_memory import TeilSpeicher
from .sec_power import TeilLeistung
from .tasten_leser import TastenLeser
from .theme import Glyphen, heller_hintergrund
from .widgets import Frage

INIT_TEILE = ("cpu", "gpu", "llm", "leistung", "kuehlung", "speicher", "prozessliste", "prozesstabelle")
# What a page needs measured, until its section names it itself with <page>_bedarf()
SEITEN_BEDARF = {
    "übersicht": {"kerne", "takt", "gpu", "pcie", "prozesse", "gpu_prozesse", "io_sichtbar"},
    "kerne": {"kerne", "takt"},
    "gpu": {"gpu", "gpu_detail", "gpu_prozesse", "pcie", "prozesse"},
    "llm": {"gpu", "prozesse"},
    "leistung": {"gpu", "gpu_prozesse", "prozesse"},
    "kühlung": {"gpu", "platine"},
    "speicher": {"hdd", "prozesse", "gpu_prozesse", "io", "shr"},
    "details": {"prozesse", "gpu_prozesse", "io", "shr"},
}
SICHTBAR_SPALTEN = {"shr", "lesen", "schreiben"}    # read only for the rows on screen
VERSCHMUTZT = 0.5       # seconds between two ticks at least: over less time the counters say little
FEHLERARTEN = TypeError, AttributeError, KeyError, IndexError, ValueError, ZeroDivisionError


class Oberflaeche(Zeichnen, Prozessliste, Tasten, Anordnung, Rahmenwerk, Prozesstabelle, TeilCpu, TeilGpu, TeilLlm,
                  TeilLeistung, TeilKuehlung, TeilSpeicher):
    """The state of the whole view. Each section adds its own in _init_<section>()."""

    def __init__(self, fenster, werte, last, limit, hell, cfg=None, glyphen=None, einfach=False, takt=None):
        self.fenster, self.werte, self.monitor, self.last = fenster, werte, werte.monitor, last
        self.cfg = werte.cfg if cfg is None else cfg
        self.cfg_marke = config.marke()
        self.waechter = Waechter(self.monitor, last, limit, self.cfg["stress"]["max_seconds_blind"])
        self.glyphen = glyphen or Glyphen()
        self.leser = TastenLeser(fenster)
        state.ram_gesamt = werte.system.ram_gesamt or 1
        self.seite = "übersicht"    # or one of SEITEN, details, hilfe
        self.vorher = "übersicht"   # the help returns there
        self.blick = 0              # first line of a list that is scrolled
        self.stufe = self.cfg["ui"]["timescale"]    # seconds per column of the curves
        self.felder = []            # (y, x, height, width, target) of everything that can be clicked
        self.menue = self.eingabe = None
        self.meldung, self.meldung_bis = "", None
        self.fokus = True           # this window has the keyboard
        self.takt_wunsch = takt     # --interval
        self.klick = (0.0, None)    # time and pid of the last click
        self.ui_fehler = []         # tracebacks of what the guard caught, one per place
        self._fehlerorte = set()
        self._streng = os.environ.get("CPUINFO_STRICT_UI") == "1"
        self._bilder, self._bilder_stand = {}, None     # drawn curves, see Zeichnen._merke
        self.layout_neu()
        self._last_frage = 0.0      # until then a second L starts the load
        self._anwender = None       # thread that starts or wakes the service
        self._anwender_text = None  # its result
        self.anhalten = False       # Ctrl+Z was typed
        self.zaehler = {"iterations": 0, "frames": 0, "ticks": 0, "scans": 0}
        self._letzter_takt = self._letzte_liste = self._letzte_kontrolle = -1e9
        self._naechster_takt = 0.0
        self.ausmessen()
        with contextlib.suppress(curses.error):     # very old terminals cannot hide the cursor
            curses.curs_set(0)
        self.farben_anlegen(hell, einfach)
        self.cpu_grenzen = self.monitor.warm, self.monitor.kritisch - 10
        for teil in INIT_TEILE:
            getattr(self, f"_init_{teil}", lambda: None)()
        with contextlib.suppress(termios.error, curses.error):
            # Ctrl+S would freeze the window and with it the watch over the temperature
            modus = termios.tcgetattr(0)
            modus[0] &= ~termios.IXON
            termios.tcsetattr(0, termios.TCSANOW, modus)
            curses.def_prog_mode()
        self.modi_an()

    @property
    def limit(self) -> int:
        """Temperature at which the load stops."""
        return self.waechter.limit

    # ------------------------------------------------------------ settings

    @property
    def abstand(self) -> float:
        """Seconds between two measurements. A window nobody types in is refreshed less often, but not under load."""
        abstand = self.takt_wunsch or self.cfg["ui"]["interval"]
        if self.fokus or self.last.prozesse:
            return abstand
        return max(abstand, min(abstand * RUHE_FAKTOR, RUHE_HOECHSTENS))

    def cfg_aendern(self, funktion) -> bool:
        """funktion(cfg) changes the settings: saved, in use at once and passed on to the service. False: refused."""
        try:
            neu = config.aendern(funktion)
        except config.NurLesbar as grund:
            from ..cli import nur_lesbar
            self.melden(nur_lesbar(grund.grund), 10)
            return False
        except OSError as fehler:
            self.melden(_("Saving failed: {error}", error=fehler), 10)
            return False
        self._cfg_uebernehmen(neu)
        self.dienst_anwenden()
        return True

    def _cfg_uebernehmen(self, neu) -> bool:
        """True when what the service manages has changed."""
        alt, self.cfg, self.cfg_marke = self.cfg, neu, config.marke()
        self.werte.einstellen(neu)
        self.cpu_grenzen = self.monitor.warm, self.monitor.kritisch - 10
        return alt["cooling"] != neu["cooling"]

    def cfg_abgleichen(self, eigen=False) -> None:
        """Reads the settings again when the file has changed. eigen: this program just changed it."""
        if config.marke() != self.cfg_marke and self._cfg_uebernehmen(config.laden()) and eigen:
            self.dienst_anwenden()

    def dienst_anwenden(self) -> None:
        """Wakes or starts the service. Starting takes seconds, during which the screen has to go on, so it happens
        in a thread; a failure is shown when it is known."""
        import threading
        from .. import dienstctl
        self._auf_anwender_warten()
        cfg = self.cfg

        def lauf():
            try:
                ergebnis = dienstctl.anwenden(cfg)
            except Exception as fehler:     # noqa: whatever goes wrong there must not take the screen down
                ergebnis = f"failed: {fehler}"
            if ergebnis.startswith("failed: "):
                self._anwender_text = ergebnis.partition(" ")[2]

        self._anwender = threading.Thread(target=lauf, daemon=True)
        self._anwender.start()

    def _auf_anwender_warten(self) -> None:
        """Until the thread is done; a running load stays watched meanwhile. No load may be forked before that."""
        while self._anwender is not None and self._anwender.is_alive():
            self._anwender.join(KONTROLLE / 2)
            self.ueberwachen()
        self._anwender = None

    # ------------------------------------------------------------ guard around the sections

    def sicher(self, thema, titel, funktion, *args):
        """funktion(*args). When this machine lacks something that a section takes for granted, a box that says so
        takes its place: one broken box must not take the monitor down."""
        try:
            return funktion(*args)
        except FEHLERARTEN as fehler:
            if self._streng:
                raise
            self.fehler_merken(fehler)
            return self.leerer_kasten(thema, titel, _("not available on this hardware"))

    def fehler_merken(self, fehler) -> None:
        import traceback
        ort = fehler.__traceback__
        while ort.tb_next is not None:
            ort = ort.tb_next
        ort = ort.tb_frame.f_code.co_filename, ort.tb_lineno, type(fehler)
        if ort not in self._fehlerorte:
            self._fehlerorte.add(ort)
            self.ui_fehler.append("".join(traceback.format_exception(type(fehler), fehler, fehler.__traceback__)))

    # ------------------------------------------------------------ stress test

    def last_start(self, kerne) -> bool:
        """The only way to more load: asks the guard, and the user where the guard wants that. True: it runs now."""
        self.melden("")
        self._auf_anwender_warten()
        return self._last_antwort(self.waechter.starte(kerne), kerne)

    def _last_antwort(self, antwort, kerne) -> bool:
        art, wert = antwort
        if art == "confirm":
            self.frage(self.waechter.frage_text(wert),
                       lambda: self._last_antwort(self.waechter.starte(kerne, bestaetigt=True), kerne))
            return False
        if art != "ok":
            self.melden(self.waechter.text(wert), 10)
            return False
        ohne = sorted({t for k in kerne for t in k.threads} & (set(wert) | self.last.nicht_gestartet))
        if self.last.nicht_gestartet:
            self.melden(_("Load could not be started on CPU {n}: too many processes or too little memory",
                          n=", ".join(map(str, ohne))), 10)
        elif ohne:
            self.melden(text_nicht_fest(ohne), 10)
        return bool(self.last.prozesse)

    def last_stop(self, kerne=None) -> None:
        self.melden("")
        self.last.stop(kerne)

    def volllast(self) -> None:
        """The key L: all cores on or off. Starting needs the key a second time, unless a question follows anyway."""
        if self.last.prozesse:
            self.last_stop()
            return
        jetzt = time.monotonic()
        if (self.cfg["ui"]["confirm_stress"] and jetzt >= self._last_frage
                and self.waechter.darf_starten(self.monitor.kerne)[0] == "ok"):
            self._last_frage = jetzt + 3
            self.melden(_("Press L again to load all cores. The load stops by itself at {limit} °C.",
                          limit=self.limit), 3)
            return
        self._last_frage = 0.0
        self.last_start(self.monitor.kerne)

    def ueberwachen(self) -> bool:
        """The look at the temperature that a running load needs every 0.1 s. True when the load was just stopped."""
        if not self.last.prozesse:
            return False
        self._letzte_kontrolle = time.monotonic()
        ergebnis = self.waechter.pruefe()
        temp = self.waechter.temp
        if temp is not None:
            self.werte.temperatur_merken(temp)
            self.monitor.temp_max = max(temp, self.monitor.temp_max or 0)
        if ergebnis is None:
            return False
        self.melden(self.waechter.text(*ergebnis))
        return True

    def frage(self, text, bei_ja, standard=False) -> None:
        """Yes/no question; bei_ja() runs on yes. standard: what Enter means."""
        self.eingabe = Frage(text, bei_ja, standard)

    # ------------------------------------------------------------ measuring

    def bedarf(self) -> set:
        """What the open page needs measured."""
        haken = getattr(self, SEITEN_NAME.get(self.seite, self.seite) + "_bedarf", None)
        bedarf = set(haken() if haken else SEITEN_BEDARF.get(self.seite, ()))
        bedarf.add("sensoren")          # a hot drive is a warning on every page
        if self.cfg["ui"]["hdd_temps"]:
            bedarf.add("hdd")
        return bedarf

    def sichtbare_pids(self, bedarf):
        """Processes whose shared memory and disk rates are wanted; None: all."""
        if self.zaehler["scans"] < 2 or {"io", "shr"} & bedarf:
            return None
        if "io_sichtbar" not in bedarf:
            return set()
        if not self.baum and self.sortierung in SICHTBAR_SPALTEN:
            return None
        if not SICHTBAR_SPALTEN & {name for name, _spalte in self.sichtbare_spalten()}:
            return set()
        oben, platz = self.oben, self.tabelle[1]
        return {p.pid for p, _linien in self.liste[max(0, oben - 2):oben + platz + 2]}

    def prozesse_neu(self) -> None:
        """A process scan and what follows from it."""
        self._letzte_liste = time.monotonic()
        self.werte.prozesse_messen(self.threads, self.sichtbare_pids(self.werte.bedarf or set()))
        self.zaehler["scans"] += 1
        self.liste_bauen()

    def details_lesen(self) -> None:
        """The lines of the details page. A process that was off screen has no shared memory measured yet."""
        from .details import prozess_details
        if self.detail.shr is None:
            self.werte.prozesse_messen(self.threads)
            self.zaehler["scans"] += 1
        try:
            self.detail_zeilen = prozess_details(self.detail, self.werte.gpus, self.cfg["ui"].get("mask_secrets", True))
        except FEHLERARTEN as fehler:
            if self._streng:
                raise
            self.fehler_merken(fehler)
            self.detail_zeilen = [("", _("not available on this hardware"))]

    def messen(self) -> None:
        """One tick. Under load the temperature is looked at between the steps."""
        bedarf = self.bedarf()
        self.werte.setze_bedarf(bedarf, self.fokus)
        jetzt = time.monotonic()
        self._letzter_takt = jetzt
        self.zaehler["ticks"] += 1
        self.werte.takt(self.abstand)
        self.ueberwachen()
        # The second scan comes early: only it knows CPU%
        abstand = PROZESSE_TAKT if "prozesse" in bedarf else PROZESSE_SELTEN
        if self.zaehler["scans"] < 2 or jetzt - self._letzte_liste >= abstand - 0.1:
            self.prozesse_neu()
            if self.seite == "details" and self.detail is not None and self.detail.lebt():
                self.details_lesen()
            self.ueberwachen()
        self.werte.verlauf.sichern_wenn_faellig()
        self.cfg_abgleichen()
        if self._anwender_text is not None:
            text, self._anwender_text = self._anwender_text, None
            self.werte.warne("anwenden", FEHLER, text, 20)
        if self.meldung_bis is not None and jetzt >= self.meldung_bis:
            self.melden("")

    def bald_messen(self) -> None:
        """For a page that has just been opened: its values, as soon as that makes sense."""
        self._naechster_takt = min(self._naechster_takt, self._letzter_takt + VERSCHMUTZT)

    # ------------------------------------------------------------ main loop

    def laufen(self) -> None:
        while True:
            self.zaehler["iterations"] += 1
            if self.anhalten:
                self.pause()
            jetzt = time.monotonic()
            zeichnen = False
            self.werte.zwischendurch()
            if self.last.prozesse and jetzt - self._letzte_kontrolle >= KONTROLLE * 0.8:
                zeichnen = self.ueberwachen()
            if jetzt >= self._naechster_takt:
                self.messen()
                erste = self.zaehler["ticks"] == 1
                self._naechster_takt = jetzt + (min(VERSCHMUTZT, self.abstand) if erste else self.abstand)
                zeichnen = True
            if zeichnen:
                self.zeichnen()
            taste = self.leser.lies(max(1, int(self._warten() * 1000)))
            if taste is None:
                continue
            for _nummer in range(50):   # keys that are held down together, but without holding up the measurements
                if not self.taste(taste):
                    return
                if self.last.prozesse and time.monotonic() - self._letzte_kontrolle >= KONTROLLE * 0.8:
                    break
                taste = self.leser.lies(0)
                if taste is None:
                    break
            self.werte.zwischendurch()
            self.zeichnen()

    def _warten(self) -> float:
        """Seconds until something has to be done without a key."""
        jetzt = time.monotonic()
        bis = self._naechster_takt
        if self.last.prozesse:
            bis = min(bis, self._letzte_kontrolle + KONTROLLE * 0.8)
        elif self.werte.pcie_zaehlt:
            bis = min(bis, jetzt + PCIE_TAKT)
        return max(0.0, bis - jetzt)

    # ------------------------------------------------------------ modes of the terminal

    def modi_an(self) -> None:
        curses.mouseinterval(0)
        curses.mousemask(curses.BUTTON1_PRESSED | curses.BUTTON4_PRESSED | RAD_RUNTER)
        if self.cfg["ui"]["focus_events"] and self.glyphen.modus != "linux":
            _schreibe(b"\x1b[?1004h")

    @staticmethod
    def modi_aus() -> None:
        _schreibe(b"\x1b[?1004l")
        with contextlib.suppress(curses.error):
            curses.mousemask(0)

    def pause(self) -> None:
        """Ctrl+Z: gives the terminal back and stops, until the shell continues the program."""
        self.anhalten = False
        if self.last.prozesse:
            return                  # nobody would watch the temperature
        self.modi_aus()
        curses.endwin()
        vorher = signal.signal(signal.SIGTSTP, signal.SIG_DFL)
        signal.raise_signal(signal.SIGTSTP)
        signal.signal(signal.SIGTSTP, vorher)
        self.fokus, self._naechster_takt = True, 0.0
        self.fenster.clear()
        self.fenster.refresh()
        with contextlib.suppress(curses.error):
            curses.curs_set(0)
        self.modi_an()


def _schreibe(folge) -> None:
    with contextlib.suppress(OSError):
        os.write(1, folge)


# ---------------------------------------------------------------- start and end

def _altes_freigeben(meldungen, werte) -> None:
    """Fans that a killed service left in manual mode go back to automatic, through a process of its own: this one
    never writes to hardware."""
    from ..cooling import zustand
    if paths.NUR_LESEN or not zustand.offen():
        return
    import subprocess
    from .. import dienstctl, host
    if dienstctl.dienst_pid() is not None:
        return                      # they belong to the service that runs
    try:
        lauf = host.starte([*paths.aufruf(), "--restore-fans"], env=paths.umgebung_kind(), timeout=60,
                           stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        code, text = lauf.returncode, (lauf.stdout or b"").decode("utf-8", "replace").strip()
    except (OSError, subprocess.SubprocessError) as fehler:
        code, text = 1, str(fehler)
    if code == 0:
        meldungen.append(_("Fan control left over from an earlier run was returned to automatic."))
    else:
        text = " ".join(text.split("\n")[-1:]) or f"exit {code}"
        werte.warne("rest", FEHLER, _("Fans left over from an earlier run could not be returned to automatic: {detail}",
                                      detail=text), 60)


def _startmeldungen(cfg, werte) -> str:
    meldungen = []
    if cfg.beiseite:
        meldungen.append(_("The settings file was damaged and has been set aside as {file}.", file=cfg.beiseite))
    if paths.NUR_LESEN:
        meldungen.append(_("Started with sudo: settings cannot be changed here."))
    _altes_freigeben(meldungen, werte)
    return "  ".join(meldungen)


def nicht_installiert() -> str:
    """The hint for somebody who tries the downloaded file; '' for an installed copy and for a source tree."""
    archiv = paths.archiv()
    if not archiv or paths.starter() is not None:
        return ""
    import shlex
    return _("not installed: python3 {path} --install", path=shlex.quote(archiv))


def _bericht(werte, ui, beginn) -> None:
    """For the tests and for tools/perf.py."""
    ziel = os.environ.get("CPUINFO_PERF")
    if ziel:
        with open(ziel, "w", encoding="utf-8") as datei:
            json.dump({"seconds": round(time.monotonic() - beginn, 3), **(ui.zaehler if ui else {}),
                       "sysfs": dict(sysfs.ZAEHLER)}, datei)
    ziel = os.environ.get("CPUINFO_UI_ERRORS")
    if ziel and ui is not None:
        with open(ziel, "w", encoding="utf-8") as datei:
            datei.write("\n".join(ui.ui_fehler))


def starte(monitor, cfg, limit=None, kodierung="utf-8", thema=None, takt=None) -> int:
    """Runs the live view until the user ends it. thema and takt: --theme and --interval."""
    beginn = time.monotonic()
    werte, last, ui = Werte(monitor, cfg), Last(), None
    hinweis = nicht_installiert()

    def beenden(*_signal):
        sys.exit(0)             # through the finally below: the load ends and the terminal is reset

    def anhalten(*_signal):
        if ui is not None:
            ui.anhalten = True  # the main loop stops where the screen is complete

    # Before initscr(): curses installs handlers of its own only where there are none
    signal.signal(signal.SIGTERM, beenden)
    signal.signal(signal.SIGHUP, beenden)
    signal.signal(signal.SIGTSTP, anhalten)
    os.environ.setdefault("ESCDELAY", "25")
    fenster = None
    try:
        text = _startmeldungen(cfg, werte)
        thema, spaet = thema or cfg["ui"]["theme"], False
        hell = thema == "light"
        if thema == "auto":
            hell, spaet = heller_hintergrund()
        fenster = curses.initscr()
        curses.noecho()
        curses.cbreak()
        fenster.keypad(True)
        with contextlib.suppress(curses.error):
            curses.start_color()
        ui = Oberflaeche(fenster, werte, last, limit, hell, cfg, Glyphen.fuer(kodierung, os.environ.get("TERM", "")),
                         thema == "basic", takt)
        ui.nicht_installiert = hinweis
        if spaet:
            ui.leser.erwarte_antwort(2.0)
        if text or hinweis:
            ui.melden(text or hinweis, 20)
        ui.laufen()
    except KeyboardInterrupt:
        pass
    finally:
        for nummer in (signal.SIGTERM, signal.SIGHUP, signal.SIGTSTP):
            signal.signal(nummer, signal.SIG_IGN)
        last.stop()
        if fenster is not None:
            Oberflaeche.modi_aus()
            with contextlib.suppress(curses.error):
                fenster.keypad(False)
                curses.nocbreak()
                curses.echo()
                curses.endwin()
        werte.trennen()
        werte.verlauf.sichern()
        _bericht(werte, ui, beginn)
    if hinweis:
        print(hinweis)
    return 0
