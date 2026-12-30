"""Mixin Tasten: keyboard and mouse dispatch."""
# i18n: done

from __future__ import annotations

import curses
import time

from ..i18n import _, ja_tasten, uebersetze
from ..konst import ZEITSTUFEN
from .tasten_leser import FOKUS_AUS, FOKUS_EIN
from .theme import SEITEN
from .widgets import Eingabe

SEITEN_TASTE = {"übersicht": "uebersicht_taste", "kerne": "kerne_taste", "gpu": "gpu_taste", "llm": "llm_taste",
                "leistung": "leistung_taste", "kühlung": "kuehlung_taste", "speicher": "speicher_taste"}
SEITEN_NAME = {"übersicht": "uebersicht", "kühlung": "kuehlung"}    # page id -> the same in ASCII, for names of methods
ENTER = "\n", "\r", curses.KEY_ENTER
# The wheel moved down. The curses module of Python 3.8 and 3.9 has no name for it, but ncurses 6 reports it (5 bits
# for each button; with the 6 bits of ncurses 5 there is no room for a fifth button).
RAD_RUNTER = getattr(curses, "BUTTON5_PRESSED", 2 << 20 if curses.BUTTON4_PRESSED == 2 << 15 else 0)
LOESCHEN = "\x7f", "\b", curses.KEY_BACKSPACE
SORTIER_TASTEN = {"p": "cpu", "m": "ram", "g": "gpu", "v": "vram", "w": "watt", "z": "zeit"}


class Tasten:
    """Keyboard and mouse dispatch."""

    _ohne_seite = None      # the message about a page that this machine does not have

    def taste(self, taste):
        """False ends the program"""
        if taste == curses.KEY_RESIZE:
            return True
        if taste == curses.KEY_MOUSE:
            return self.maus()
        if taste in (FOKUS_EIN, FOKUS_AUS):
            self.fokus = taste == FOKUS_EIN
            if self.fokus:      # what is on the screen may be some seconds old
                self._naechster_takt = min(self._naechster_takt, self._letzter_takt + self.abstand)
            return True
        if self.eingabe:
            self.eingabe_taste(taste)
            return True
        if self.menue:
            self.menue_taste(taste)
            return True
        if isinstance(taste, str):
            taste = taste.lower()
        if taste in ("q", curses.KEY_F10):
            return False
        if taste in ("?", curses.KEY_F1):
            if self.seite == "hilfe":
                self.oeffnen(self.vorher)
            else:
                self.vorher = self.seite
                self.oeffnen("hilfe")
        elif taste in ("k", "c"):
            self.umschalten("kühlung" if taste == "k" else "kerne")
        elif isinstance(taste, str) and len(taste) == 1 and taste in "123456":
            self.umschalten(list(SEITEN)[int(taste) - 1], zurueck=False)
        elif taste in ("\t", curses.KEY_BTAB):
            reihenfolge = ["übersicht", *self.seiten()]
            stelle = reihenfolge.index(self.seite) if self.seite in reihenfolge else 0
            self.oeffnen(reihenfolge[(stelle + (1 if taste == "\t" else -1)) % len(reihenfolge)])
        elif taste == "0" or taste == "\x1b" and self.seite != "übersicht":
            self.oeffnen("übersicht")
        elif isinstance(taste, str) and len(taste) == 1 and taste in "<>,.":
            stelle = ZEITSTUFEN.index(self.stufe) + (1 if taste in ">." else -1)
            self.stufe = ZEITSTUFEN[stelle % len(ZEITSTUFEN)]
            self.ansicht_merken()
        elif taste == "l":
            self.volllast()
        elif taste == "+":
            freie = [k for k in self.monitor.kerne if not self.last.aktiv(k)][:1]
            if freie:
                self.last_start(freie)
        elif taste == "-":
            self.last_stop([k for k in self.monitor.kerne if self.last.aktiv(k)][-1:])
        elif taste == "r":
            self.werte.reset()
            self.melden("")
        elif not self._seiten_taste(taste):
            self.text_taste(taste)
        return True

    def _seiten_taste(self, taste) -> bool:
        """The handler of the open page. True when it used the key."""
        seite = self.seite                      # the key may open another page, which must not get it as well
        handler = getattr(self, SEITEN_TASTE.get(seite, ""), None)
        if handler is None:
            return False
        verbraucht = self.sicher("", "", handler, taste)
        return bool(verbraucht) or self.seite != seite

    # ------------------------------------------------------------ pages

    def hat_seite(self, seite) -> bool:
        """False for a page that this machine has nothing to show on."""
        w = self.werte
        return {"gpu": lambda: bool(w.gpus), "llm": lambda: bool(w.llm),
                "leistung": lambda: bool(w.strom.quelle or w.strom.zaehler or w.strom.watt or w.summe is not None),
                "kühlung": lambda: bool(w.kuehlung.geraete or w.system.sensoren)}.get(seite, lambda: True)()

    def seiten(self) -> list:
        """Pages of the bar at the top. The digits keep their meaning when one is missing."""
        return [seite for seite in SEITEN if seite == self.seite or self.hat_seite(seite)]

    def umschalten(self, seite, zurueck=True) -> None:
        """Opens a page, or says why there is none. zurueck: the same key again leads back."""
        if self.seite == seite:
            if zurueck:
                self.oeffnen("übersicht")
        elif self.hat_seite(seite):
            self.oeffnen(seite)
        else:
            self._ohne_seite = {"gpu": _("No graphics card found."),
                                "llm": _("No llama-server is running."),
                                "leistung": _("This machine does not measure its power consumption."),
                                "kühlung": _("No cooler, fan or board sensor found.")}.get(
                                    seite, uebersetze(SEITEN[seite][0]))
            self.melden(self._ohne_seite, 5)

    def oeffnen(self, seite):
        self.seite, self.blick = seite, 0
        if self.meldung and self.meldung == self._ohne_seite:
            self.melden("")
        self.bald_messen()

    # ------------------------------------------------------------ text line, question, menu

    def eingabe_taste(self, taste):
        e = self.eingabe
        if e.art == "frage":
            self._frage_taste(taste)
        elif taste in ENTER:
            self.eingabe = None
            if e.fertig:
                e.fertig(e.text)
        elif taste == "\x1b":
            self.eingabe = None
            if e.abbruch:
                e.abbruch()
        elif taste in LOESCHEN or taste == "\x15":     # Ctrl+U
            e.text = "" if taste == "\x15" else e.text[:-1]
            if e.live:
                e.live(e.text)
        elif taste == curses.KEY_F3 and e.art == "suche":
            self.suchen(e.text, 1)
        elif isinstance(taste, str) and taste.isprintable():
            e.text += taste
            if e.live:
                e.live(e.text)

    def _frage_taste(self, taste):
        f = self.eingabe
        ja = isinstance(taste, str) and taste.lower() in tuple(ja_tasten())
        if taste in ENTER:
            ja = f.standard
        elif not ja and taste not in ("n", "N", "\x1b", "q", "Q"):
            return                  # any other key answers nothing
        self.eingabe = None
        if ja:
            f.bei_ja()

    def menue_taste(self, taste):
        m, eintraege = self.menue, self.menue.eintraege()
        if taste in ENTER or m.bleibt and taste == " ":
            if not m.bleibt:
                self.menue = None
            if eintraege:
                m.aktion(eintraege[min(m.stelle, len(eintraege) - 1)][1])
        elif taste in ("\x1b", "q", "Q"):
            self.menue = None
        elif not eintraege:
            return
        elif taste == curses.KEY_UP:
            m.stelle = (m.stelle - 1) % len(eintraege)
        elif taste == curses.KEY_DOWN:
            m.stelle = (m.stelle + 1) % len(eintraege)
        elif taste in (curses.KEY_HOME, curses.KEY_PPAGE):
            m.stelle = 0
        elif taste in (curses.KEY_END, curses.KEY_NPAGE):
            m.stelle = len(eintraege) - 1

    # ------------------------------------------------------------ overview

    def uebersicht_taste(self, taste) -> bool:
        seite = max(1, self.tabelle[1] - 1)
        spruenge = {curses.KEY_UP: -1, curses.KEY_DOWN: 1, curses.KEY_PPAGE: -seite, curses.KEY_NPAGE: seite}
        if taste in spruenge:
            self.springen(self.zeiger + spruenge[taste])
        elif taste == curses.KEY_HOME:
            self.zeiger, self.folgt = 0, None
        elif taste == curses.KEY_END:
            self.springen(len(self.liste) - 1)
        elif taste in (curses.KEY_LEFT, curses.KEY_RIGHT):
            rechts, p = taste == curses.KEY_RIGHT, self.gewaehlter()
            if self.baum and p:
                self.zugeklappt.discard(p.pid) if rechts else self.zugeklappt.add(p.pid)
                self.folgt = p.pid
                self.liste_bauen()
            else:
                self.quer = max(0, self.quer + (8 if rechts else -8))
        elif taste == "\x1b":
            self.markiert.clear()
            self.nutzer, self.quer = None, 0
            self.melden("")
            self.filtern("")
        elif taste in ENTER and self.liste:
            self.detail = self.gewaehlter()
            self.details_lesen()
            self.oeffnen("details")
        elif taste in ("/", "\\", curses.KEY_F4):
            self.eingabe = Eingabe(_("Filter"), self.filter, live=self.filtern, abbruch=lambda: self.filtern(""),
                                   art="filter")
        elif taste in ("f", curses.KEY_F3):
            self.eingabe = Eingabe(_("Search"), self.suchtext, live=self.suchen, art="suche")
        elif taste == "n":
            self.suchen(self.suchtext, 1)
        elif taste in ("e", curses.KEY_F2):
            self.spalten_menue()
        elif taste in ("s", curses.KEY_F6):
            self.sortier_menue()
        elif taste in SORTIER_TASTEN:
            self.sortieren(SORTIER_TASTEN[taste])
        elif taste == "i":
            self.umgekehrt = not self.umgekehrt
            self.liste_bauen()
        elif taste in ("t", curses.KEY_F5):
            self.baum = not self.baum
            self.ansicht_merken()
        elif taste == "h":
            self.threads = not self.threads
            self.prozesse_neu()
            self.ansicht_merken()
        elif taste == "o":
            self.kernel = not self.kernel
            self.ansicht_merken()
        elif taste == "d":
            self.ordner, self.quer = not self.ordner, 0
            self.ansicht_merken()
        elif taste == "u":
            self.nutzer_menue()
        elif taste == " " and self.liste:
            self.markiert ^= {self.gewaehlter().pid}
            self.springen(self.zeiger + 1)
        elif taste in ("x", curses.KEY_F9, curses.KEY_DC):
            self.signal_menue()
        elif taste in ("]", "[", curses.KEY_F7, curses.KEY_F8):
            self.vorrang(-1 if taste in ("]", curses.KEY_F7) else 1)
        elif taste == "a":
            self.cpus_festlegen()
        else:
            return False
        return True

    # ------------------------------------------------------------ mouse

    def ziel(self, y, x):
        """What was clicked: a key or (name, *args), None for nothing. The last thing drawn lies on top."""
        for oben, links, hoehe, breite, ziel in reversed(self.felder):
            if oben <= y < oben + hoehe and links <= x < links + breite:
                return ziel
        return None

    def ausloesen(self, ziel):
        """A key goes the way of a typed one, (name, *args) calls <name>_klick(*args). False ends the program."""
        if not isinstance(ziel, tuple):
            return self.taste(ziel)
        handler = getattr(self, f"{ziel[0]}_klick", None)
        if handler is not None:
            self.sicher("", "", handler, *ziel[1:])
            self.cfg_abgleichen(eigen=True)
        return True

    def maus(self):
        """False ends the program, for 'Q Quit' can be clicked too"""
        try:
            _nummer, x, y, _z, knopf = curses.getmouse()
        except curses.error:
            return True
        rad = -1 if knopf & curses.BUTTON4_PRESSED else 1 if knopf & RAD_RUNTER else 0
        gedrueckt = knopf & curses.BUTTON1_PRESSED
        if not (rad or gedrueckt):
            return True
        if self.eingabe:
            if gedrueckt and self.eingabe.art == "frage":
                ziel = self.ziel(y, x)
                if ziel in ("y", "n"):
                    self._frage_taste(ziel)
            return True
        if self.menue:
            self._menue_maus(y, rad)
            return True
        ziel = self.ziel(y, x) if gedrueckt else None
        if ziel is not None and ziel != "":
            return self.ausloesen(ziel)
        if self.seite != "übersicht":
            if rad and self.seite in ("kerne", "kühlung"):      # lists that follow the selection
                self._seiten_taste(curses.KEY_DOWN if rad > 0 else curses.KEY_UP)
            elif rad:
                self.blick = max(0, self.blick + 3 * rad)
            return True
        return self._tabelle_maus(y, x, rad)

    def _menue_maus(self, y, rad):
        m = self.menue
        erste, anzahl, start = m.lage
        if rad:
            self.menue_taste(curses.KEY_DOWN if rad > 0 else curses.KEY_UP)
        elif erste <= y < erste + anzahl:
            stelle, vorher = start + y - erste, m.stelle
            m.stelle = stelle
            if m.bleibt or stelle == vorher:    # otherwise the first click selects and the second one acts
                self.menue_taste("\n")

    def _tabelle_maus(self, y, x, rad):
        erste, anzahl, spalten, rand = self.tabelle
        if rad:
            self.springen(self.zeiger + 3 * rad)
        elif x >= rand:
            pass
        elif y == erste - 1:
            getroffen = [name for name, von in spalten if x >= von]
            if getroffen:
                self.sortieren({"mem": "ram"}.get(getroffen[-1], getroffen[-1]))
        elif erste <= y < erste + anzahl and self.oben + y - erste < len(self.liste):
            self.springen(self.oben + y - erste)
            jetzt, pid = time.monotonic(), self.gewaehlter().pid
            if self.klick[1] == pid and jetzt - self.klick[0] < 0.5:
                return self.taste("\n")
            self.klick = (jetzt, pid)
        return True

    # ------------------------------------------------------------ pages of text

    def text_taste(self, taste):
        seite = max(1, self.mass[0] - 4)
        self.blick = max(0, self.blick + {curses.KEY_UP: -1, curses.KEY_DOWN: 1, curses.KEY_PPAGE: -seite,
                                          curses.KEY_NPAGE: seite, curses.KEY_HOME: -10**9,
                                          curses.KEY_END: 10**6}.get(taste, 0))
        if self.seite == "details":
            if taste in ENTER:
                self.oeffnen("übersicht")
            elif taste in ("x", curses.KEY_F9, curses.KEY_DC):
                self.markiert.clear()
                self.springen(next((i for i, (p, _linien) in enumerate(self.liste) if p is self.detail), self.zeiger))
                if self.gewaehlter() is self.detail:
                    self.signal_menue()
