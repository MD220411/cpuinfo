"""Colours, page table, box and curve types, axis scales, drawing characters and the block-character cell."""
# i18n: done

from __future__ import annotations

import curses
import functools
import json
import os
import re
import time
from collections import namedtuple

from .. import i18n, paths
from ..fmt import groesse
from ..i18n import N_

# Numbers of the 256-colour palette. Each topic has one hue in four steps: area below curves, darker, main colour,
# lighter. Yellow and red belong to no topic, they always mean: something is wrong here.
DUNKEL = {"blass": 245, "linie": 239, "spur": 237, "wahl": 238, "warm": 221, "heiß": 203,
          "cpu": (24, 32, 75, 153), "gpu": (22, 28, 71, 114), "llm": (54, 98, 141, 183),
          "kühlung": (23, 30, 37, 80), "speicher": (89, 132, 175, 218)}
HELL = {"blass": 242, "linie": 250, "spur": 253, "wahl": 253, "warm": 130, "heiß": 160,
        "cpu": (153, 75, 32, 25), "gpu": (151, 71, 28, 22), "llm": (183, 141, 98, 55),
        "kühlung": (116, 37, 30, 23), "speicher": (218, 175, 132, 89)}
WASSER = 45, 60     # liquid in °C: yellow from here, red from here
EINFACH = {"warm": curses.COLOR_YELLOW, "heiß": curses.COLOR_RED, "cpu": (curses.COLOR_BLUE,) * 4,
           "gpu": (curses.COLOR_GREEN,) * 4, "llm": (curses.COLOR_MAGENTA,) * 4,
           "kühlung": (curses.COLOR_CYAN,) * 4, "speicher": (curses.COLOR_MAGENTA,) * 4}
ZAHL = re.compile(r"[^\W\d_]\w*|(-?\d[\d.,:]*(?:[KMGTk](?!\w))?)")    # words like x16 or P2 are no numbers

# What is behind the keys 1 to 6: page -> (name, a msgid; colours)
SEITEN = {"kerne": (N_("CPU"), ("cpu",)), "gpu": (N_("GPU"), ("gpu",)), "llm": (N_("LLM"), ("llm",)),
          "leistung": (N_("Power"), ("cpu", "gpu")), "kühlung": (N_("Cooling"), ("kühlung",)),
          "speicher": (N_("Memory"), ("speicher",))}
NEBENEINANDER = 75      # a box on these pages has to be that wide before two share a row

# A section of the overview. angaben: (text, colour) for the title line, zeilen: functions (y, x), None stays empty,
# taste: opens its page (a key or a click target), liste: the first row is a heading, the rest can be scrolled
Kasten = namedtuple("Kasten", "themen titel angaben kurven zeilen taste liste", defaults=("", False))
# reihen: (points, topic), stacked. einheit: text or function for the labels,
# skala(points) -> (bottom, top), farbe(value) -> colour number or None
Kurve = namedtuple("Kurve", "reihen einheit skala farbe", defaults=(None,))


def skala_prozent(punkte):
    return 0, 100


def skala_ab_null(punkte):
    return 0, max(50, int(-(-max(punkte) // 50) * 50))


def rund(byte):
    """Label of an axis: 0, 10K, 2M"""
    return groesse(byte).replace(i18n.DEZIMAL + "0", "") if byte else "0"


def skala_byte(punkte):
    """Next round number: 10K, 20K, 50K, 100K, ... 1M"""
    stufen = (mal * zehner * einheit for einheit in (2**10, 2**20, 2**30, 2**40) for zehner in (1, 10, 100)
              for mal in (1, 2, 5))
    return 0, next(stufe for stufe in stufen if stufe >= max(10240, *punkte) or stufe >= 2**48)


def skala_grad(punkte):
    unten = int(min(punkte) // 10 * 10)
    return unten, max(unten + 20, int(-(-max(punkte) // 10) * 10))


# ---------------------------------------------------------------- characters

class Glyphen:
    """Replaces characters that the terminal cannot show, one for one, so that every position stays right.

    modus  'voll'   everything (a UTF-8 terminal)
           'linux'  the text console: its font has frames and full blocks, but no eighths and no arrows
           'ascii'  only what the character set 'kodierung' has"""

    _BALKEN = dict(zip("▁▂▃▄▅▆▇", "_.-:=+*")), dict(zip("▏▎▍▌▋▊▉", "|||||||"))
    _PFEILE = dict(zip("↑↓←→◂▸", "^v<><>"))
    _LINUX = {**_BALKEN[0], **_BALKEN[1], **_PFEILE, "━": "=", "╾": "-", "┃": "#", "…": ">", "⚠": "!",
              "╭": "┌", "╮": "┐", "╰": "└", "╯": "┘"}
    _ASCII = {**_LINUX, "█": "#", "░": ".", "■": "*", "─": "-", "│": "|", "×": "x", "°": " ",
              **dict.fromkeys("┌┐└┘├┤╭╮╰╯", "+")}

    def __init__(self, modus="voll", kodierung="utf-8"):
        self.modus, self.kodierung = modus, kodierung
        self._tabelle = str.maketrans({"linux": self._LINUX, "ascii": self._ASCII}.get(modus, {}))
        self.noetig = bool(self._tabelle)

    @classmethod
    def fuer(cls, kodierung, term):
        """The set for a character encoding and the value of TERM."""
        if kodierung.lower().replace("-", "") != "utf8":
            return cls("ascii", kodierung)
        return cls("linux" if term.partition("-")[0] == "linux" else "voll")

    def __call__(self, text) -> str:
        if self.modus == "ascii":
            text = text.replace("°C", "C ").translate(self._tabelle)
            try:
                return text.encode(self.kodierung, "replace").decode(self.kodierung)
            except (LookupError, UnicodeError):
                return text.encode("ascii", "replace").decode("ascii")
        return text.translate(self._tabelle)


# ---------------------------------------------------------------- background colour of the terminal

STUMM_TAGE = 7          # that long a terminal that gave no answer is not asked again


def frage_hintergrund(frist=1.0):
    """Asks the terminal for its background colour: True for light, False for dark, '' when it does not know the
    question, None when it answered nothing at all within the time. Every terminal answers the second question, for its
    type: once that reply is here, nothing can follow that would look like a key."""
    import select
    import termios
    import tty
    antwort, vorher = b"", termios.tcgetattr(0)
    fertig = None
    try:
        tty.setcbreak(0)
        os.write(1, b"\x1b]11;?\x1b\\\x1b[c")
        ende = time.monotonic() + frist
        while fertig is None:
            if not select.select([0], [], [], max(0, ende - time.monotonic()))[0]:
                break
            teil = os.read(0, 1000)
            if not teil:
                break
            antwort += teil
            fertig = re.search(rb"\x1b\[\?[\d;]*c", antwort)
    finally:
        termios.tcsetattr(0, termios.TCSAFLUSH, vorher)
    farbe = re.search(rb"\x1b\]11;rgba?:([\da-f]+)/([\da-f]+)/([\da-f]+)", antwort, re.I)
    if not farbe:
        return "" if fertig else None
    rot, gruen, blau = (int(anteil, 16) / (16 ** len(anteil) - 1) for anteil in farbe.groups())
    return 0.3 * rot + 0.59 * gruen + 0.11 * blau > 0.5


def _merkmale() -> str:
    """What tells terminals apart, for the note that one of them does not answer."""
    da = [name for name in ("TMUX", "STY", "SSH_CONNECTION") if os.environ.get(name)]
    return "|".join([os.environ.get(name, "") for name in ("TERM", "TERM_PROGRAM", "COLORTERM")] + da)


def _stumme() -> dict:
    """{terminal: time of the last vain question}"""
    try:
        with open(os.path.join(paths.cache_dir(), "terminal.json"), encoding="utf-8") as datei:
            inhalt = json.load(datei)
        return {name: zeit for name, zeit in inhalt.items() if isinstance(zeit, (int, float))
                and 0 <= time.time() - zeit < STUMM_TAGE * 86400}
    except (OSError, ValueError, AttributeError):
        return {}


def _merke_stumm(stumme) -> None:
    if paths.NUR_LESEN:
        return
    from ..sysfs import ersetze_datei
    try:
        os.makedirs(paths.cache_dir(), 0o700, exist_ok=True)
        ersetze_datei(os.path.join(paths.cache_dir(), "terminal.json"), json.dumps(stumme))
    except OSError:
        pass        # then it is asked again next time


def _nach_umgebung() -> bool:
    """COLORFGBG is 'foreground;background' with the numbers of the first 16 colours."""
    return os.environ.get("COLORFGBG", "").rpartition(";")[2] in ("7", "15")


def heller_hintergrund(frist=1.0) -> tuple:
    """(light background, a reply may still come). Only the fact that a terminal does not answer is remembered,
    never a colour: TERM is the same for light and dark profiles."""
    import termios
    stumme, name = _stumme(), _merkmale()
    if name in stumme:
        return _nach_umgebung(), False
    try:
        antwort = frage_hintergrund(frist)
    except (OSError, termios.error):
        return _nach_umgebung(), False
    if antwort is None:
        _merke_stumm({**stumme, name: int(time.time())})
        return _nach_umgebung(), True
    return (_nach_umgebung() if antwort == "" else antwort), False


# ---------------------------------------------------------------- curves

KANTE = 256     # added to the colour number in curves where the light upper edge is
SKALA = 6       # characters to the left of the curves for the labels


@functools.lru_cache(4096)
def zelle(achtel):
    """One character for eight colours on top of each other (0 is empty): (character, foreground, background). None can
    show more than two colours, so the split that falsifies least wins. Edges and empty parts count three times."""
    def fehler(teil, farbe):
        return sum(3 if ist >= KANTE or not ist or not farbe else 1 for ist in teil if ist != farbe)

    moeglich = [(fehler(achtel[:teilung], vorn) + fehler(achtel[teilung:], hinten), zeichen, vorn, hinten)
                for teilung, zeichen in enumerate("▁▂▃▄▅▆▇█", 1)
                for vorn in set(achtel[:teilung]) - {0} for hinten in set(achtel[teilung:]) or {0}]
    return min(moeglich)[1:] if moeglich else (" ", 0, 0)


@functools.lru_cache(1024)
def saeule(hoehen, toene, eigene, zeilen):
    """One column of a curve as cells from top to bottom: muted areas with a light upper edge.

    hoehen: eighths of a row per series, toene: its (area, edge) colours, eigene: another edge colour or None"""
    achtel, laenge = [], zeilen * 8
    for hoehe, (flaeche, hell) in zip(hoehen, toene):
        anzahl = min(laenge - len(achtel), max(not achtel, hoehe))
        achtel += [flaeche] * (anzahl - 3) + [(eigene or hell) + KANTE] * min(3, anzahl)
    achtel += [0] * (laenge - len(achtel))
    return tuple(zelle(tuple(achtel[boden:boden + 8])) for boden in range(laenge - 8, -1, -8))
