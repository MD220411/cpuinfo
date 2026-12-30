"""Reads keys. The only place that calls get_wch(): it keeps reports of the terminal apart from what was typed."""
# i18n: done

from __future__ import annotations

import curses
import time

FOKUS_EIN, FOKUS_AUS = -1001, -1002     # the window got or lost the keyboard; handled by taste(), never by a page

ERSTES, WEITERES = 100, 25      # ms after Esc for the next character, and for each further one
CSI_LAENGE, OSC_LAENGE = 32, 256
OSC_DAUER = 200                 # ms for a whole OSC string


class TastenLeser:
    """lies() returns a character (str), a key code (int) or None when nothing was typed.

    curses turns the sequences of known keys into codes. What it does not know arrives as single characters:
    Esc [ I when the window gets the keyboard, or a late reply about the background colour. Taken for keys they
    would clear the filter and change the priority of a process."""

    def __init__(self, fenster, uhr=time.monotonic):
        self.fenster, self._uhr = fenster, uhr
        self._geduld = None             # until then a reply may trickle in: wait longer for its parts
        self._sonder = {}               # key code -> FOKUS_EIN, FOKUS_AUS or itself

    def erwarte_antwort(self, sekunden) -> None:
        """The terminal has not answered a question yet: for that long its reply is expected and dropped."""
        self._geduld = self._uhr() + sekunden

    def _hole(self, warten_ms):
        self.fenster.timeout(max(0, int(warten_ms)))
        try:
            return self.fenster.get_wch()
        except curses.error:
            return None

    def _code(self, taste):
        """Terminals whose description names the focus reports: curses made a key code of them."""
        if taste not in self._sonder:
            try:
                name = curses.keyname(taste)
            except (ValueError, curses.error):
                name = b""
            self._sonder[taste] = {b"kxIN": FOKUS_EIN, b"kxOUT": FOKUS_AUS}.get(name, taste)
        return self._sonder[taste]

    def _zurueck(self, zeichen) -> None:
        """Puts a key back; the next lies() returns it."""
        try:
            if isinstance(zeichen, int):
                curses.ungetch(zeichen)
            else:
                curses.unget_wch(zeichen)
        except (curses.error, OverflowError, ValueError):
            pass

    def lies(self, warten_ms):
        """The next key; None after warten_ms without one, and for a report that is not meant for the program."""
        taste = self._hole(warten_ms)
        if taste is None:
            return None
        if isinstance(taste, int):
            return self._code(taste)
        if taste != "\x1b":
            return taste
        faktor = 1
        if self._geduld is not None:
            if self._uhr() < self._geduld:
                faktor = 4
            else:
                self._geduld = None
        zweites = self._hole(ERSTES * faktor)
        if zweites is None:
            return "\x1b"
        if zweites == "[":
            return self._csi(WEITERES * faktor)
        if zweites == "]":
            return self._osc(faktor)
        if zweites == "O":
            self._hole(WEITERES * faktor)
            return None
        self._zurueck(zweites)          # Alt and a key
        return "\x1b"

    def _csi(self, warten_ms):
        """The rest of Esc [ up to its final character. An incomplete sequence is dropped, never replayed as keys."""
        for nummer in range(CSI_LAENGE):
            zeichen = self._hole(warten_ms)
            if zeichen is None:
                return None
            if isinstance(zeichen, int):        # a real key in between: that sequence was broken
                self._zurueck(zeichen)
                return None
            if "\x40" <= zeichen <= "\x7e":
                return {"I": FOKUS_EIN, "O": FOKUS_AUS}.get(zeichen) if nummer == 0 else None
        return None

    def _osc(self, faktor):
        """Swallows Esc ] … up to BEL or Esc backslash."""
        ende, vorher = self._uhr() + OSC_DAUER * faktor / 1000, ""
        for _ in range(OSC_LAENGE):
            rest = (ende - self._uhr()) * 1000
            if rest <= 0:
                return None
            zeichen = self._hole(max(1, min(rest, ERSTES * faktor)))
            if zeichen is None or zeichen == "\x07" or vorher == "\x1b" and zeichen == "\\":
                return None
            if isinstance(zeichen, int):
                self._zurueck(zeichen)
                return None
            vorher = zeichen
        return None
