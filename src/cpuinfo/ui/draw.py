"""Mixin Zeichnen: drawing helpers of the screen: colours, text, frames, bars and curves."""
# i18n: done

from __future__ import annotations

import curses
import functools
import itertools
import time
from collections import namedtuple

from ..fmt import passend, zeitspanne
from ..i18n import _
from .theme import DUNKEL, EINFACH, HELL, KANTE, Kurve, SKALA, ZAHL, saeule, skala_grad



class Gradfarbe(namedtuple("Gradfarbe", "gelb rot warm heiss")):
    """Colour number of a temperature in a curve. Compares by value, so that drawn curves can be kept."""
    __slots__ = ()

    def __call__(self, temp):
        return self.heiss if temp >= self.rot else self.warm if temp >= self.gelb else None


@functools.lru_cache(512)
def zerlege(inhalt) -> tuple:
    """The text in pieces: ((text, 0 for words, units and zeros or 1 for a number that says something), …)"""
    teile, ende = [], 0
    for treffer in ZAHL.finditer(inhalt):
        if not treffer[1]:
            continue
        if treffer.start() > ende:
            teile.append((inhalt[ende:treffer.start()], 0))
        teile.append((treffer[0], int(bool(treffer[0].strip("-0.,KMGTk")))))
        ende = treffer.end()
    if ende < len(inhalt):
        teile.append((inhalt[ende:], 0))
    return tuple(teile)


class Zeichnen:
    """Drawing helpers of the screen: colours, text, frames, bars and curves."""

    # ------------------------------------------------------------ colours

    def farben_anlegen(self, hell, einfach=False):
        self.paare, self._gemischt, self._hinten = {}, {}, -1
        self.farbig = curses.has_colors()
        if self.farbig:
            try:
                curses.use_default_colors()
            except curses.error:
                self._hinten = curses.COLOR_BLACK       # this terminal has no "own background"
        # COLORS and COLOR_PAIRS exist only when start_color() could do its work
        self.einfach = einfach or not self.farbig or getattr(curses, "COLORS", 0) < 256
        self._paare_frei = max(0, min(getattr(curses, "COLOR_PAIRS", 0), 32767) - 1)
        self.ton = EINFACH if self.einfach else HELL if hell else DUNKEL
        self.blass, self.linie = (curses.A_DIM, curses.A_DIM) if self.einfach else (
            self.paar(self.ton["blass"]), self.paar(self.ton["linie"]))
        self.warm, self.heiss = self.paar(self.ton["warm"]), self.paar(self.ton["heiß"])

    def paar(self, vorn, hinten=-1):
        """Text colour on a background, created when it is first used. 0, the plain text, when none is left."""
        schluessel = vorn, hinten
        paar = self.paare.get(schluessel)
        if paar is None:
            paar, nummer = 0, len(self.paare) + 1
            if self.farbig and nummer <= self._paare_frei:
                try:
                    curses.init_pair(nummer, vorn if vorn >= 0 or self._hinten < 0 else curses.COLOR_WHITE,
                                     hinten if hinten >= 0 else self._hinten)
                    paar = curses.color_pair(nummer)
                except (curses.error, ValueError, OverflowError):
                    pass
            self.paare[schluessel] = paar
        return paar

    def stil(self, thema, stufe=2):
        return self.paar(self.ton[thema][stufe])

    def auf(self, stil, grund):
        """The same text on another background: 'wahl' for the selection, 'spur' for empty bars"""
        if self.einfach:
            return stil | curses.A_REVERSE if grund == "wahl" else stil
        gemischt = self._gemischt.get((stil, grund))
        if gemischt is None:
            nummer = curses.pair_number(stil)
            vorn = curses.pair_content(nummer)[0] if nummer else -1
            gemischt = self._gemischt[stil, grund] = stil & ~curses.A_COLOR | self.paar(vorn, self.ton[grund])
        return gemischt

    def farbe(self, temp, grenzen=None):
        """Temperatures only stand out when they are high. grenzen: yellow from here, red from here"""
        gelb, rot = grenzen or self.cpu_grenzen
        if temp is None or gelb is None or temp < gelb:
            return 0
        return (self.heiss if temp >= rot else self.warm) | curses.A_BOLD

    # ------------------------------------------------------------ text

    def ausmessen(self) -> tuple:
        """(height, width) of the window, asked once per frame."""
        self.mass = self.fenster.getmaxyx()
        return self.mass

    def text(self, y, x, inhalt, stil=0, bis=None):
        hoehe, breite = self.mass
        rand = breite - (y == hoehe - 1)    # the character at the bottom right would scroll the window
        if bis is not None and bis < rand:
            rand = bis
        if 0 <= y < hoehe and 0 <= x < rand:
            sichtbar = self.glyphen(inhalt) if self.glyphen.noetig else inhalt
            try:
                self.fenster.addnstr(y, x, sichtbar, rand - x, stil)
            except (curses.error, ValueError):
                pass        # the window has just been made smaller
            except UnicodeEncodeError:
                try:
                    self.fenster.addnstr(y, x, sichtbar.encode("ascii", "replace"), rand - x, stil)
                except curses.error:
                    pass
        return x + len(inhalt)

    def zahlen(self, y, x, inhalt, stil=0, bis=None):
        """Text in which the numbers stand out: words, units and zeros are pale"""
        for teil, hell in zerlege(inhalt):
            x = self.text(y, x, teil, stil if hell else self.blass, bis)
        return x

    def rahmen(self, y, x, breite, hoehe, stil=None):
        stil = self.linie if stil is None else stil
        if breite < 2 or hoehe < 2:
            return
        ecken = "┌┐└┘" if self.einfach else "╭╮╰╯"
        self.text(y, x, ecken[0] + "─" * (breite - 2) + ecken[1], stil)
        for zeile in range(y + 1, y + hoehe - 1):
            self.text(zeile, x, "│", stil)
            self.text(zeile, x + breite - 1, "│", stil)
        self.text(y + hoehe - 1, x, ecken[2] + "─" * (breite - 2) + ecken[3], stil)

    def titelzeile(self, y, x, bis, kasten):
        """Writes the title and the values into a finished line. Returns where the line is free again."""
        name, leer, zusatz = kasten.titel.partition(" ")
        x = self.text(y, x, " ", 0, bis)
        for thema in kasten.themen:
            x = self.text(y, x, "■", self.stil(thema), bis)
        x = self.text(y, x, f" {name} " if kasten.themen else f"{name} ", curses.A_BOLD, bis)
        if zusatz:
            x = self.text(y, x, f"{zusatz} ", self.blass, bis)
        for inhalt, stil in kasten.angaben:
            if inhalt and x + len(inhalt) + 3 <= bis:
                x = self.text(y, x + 1, " ", 0, bis)
                x = self.text(y, x, inhalt, stil, bis) if stil else self.zahlen(y, x, inhalt, curses.A_BOLD, bis)
                x = self.text(y, x, " ", 0, bis)
        return x

    # ------------------------------------------------------------ bars and tables

    def balken(self, y, x, laenge, teile, spur=True):
        """Thin bar, exact to half a character. teile: (share 0-1, colour), one after the other"""
        summe, spalte = 0.0, 0
        for anteil, stil in teile:
            summe = min(1.0, summe + max(0.0, anteil or 0))
            halbe = round(summe * laenge * 2)
            voll = halbe // 2 - spalte
            if voll > 0:
                self.text(y, x + spalte, "━" * voll, stil)
                spalte += voll
            if halbe > 2 * spalte:
                self.text(y, x + spalte, "╾", stil)     # the next part overwrites it when it goes on
        rest = spalte + (round(summe * laenge * 2) > 2 * spalte)
        if spur:
            self.text(y, x + rest, "─" * (laenge - rest), self.linie)

    def dicker_balken(self, y, x, laenge, anteil, thema):
        """The full height of a line, exact to an eighth of a character"""
        voll, rest = divmod(round(max(0.0, min(1.0, anteil)) * laenge * 8), 8)
        stil = self.stil(thema)
        x = self.text(y, x, "█" * voll, stil)
        if rest:
            x = self.text(y, x, " ▏▎▍▌▋▊▉"[rest], self.auf(stil, "spur"))
        leer = laenge - voll - (rest > 0)
        self.text(y, x, ("░" if self.einfach else " ") * leer, self.blass if self.einfach else self.auf(0, "spur"))

    def messzeile(self, y, x, breite, name, teile, wert, platz, links=5):
        """Name, bar and to its right the value, for which 'platz' characters are kept free"""
        self.text(y, x, name, self.blass, x + links)
        self.balken(y, x + links, max(3, breite - platz - links - 1), teile)
        self.zahlen(y, x + breite - platz, wert, 0, x + breite)

    def raster(self, breite, spalten, paare):
        """Names and values in neat columns, filled column by column. Returns rows for a box."""
        paare = [(name, teile) for name, *teile in paare if any(teile)]
        je_spalte = max(1, -(-len(paare) // spalten))
        feld = (breite + 2) // spalten
        bloecke = [paare[i:i + je_spalte] for i in range(0, len(paare), je_spalte)]

        def zeile(nummer):
            def zeichnen(y, x):
                for spalte, block in enumerate(bloecke):
                    if nummer < len(block):
                        name, teile = block[nummer]
                        links = max(len(n) for n, _teile in block) + 2
                        self.text(y, x + spalte * feld, name, self.blass)
                        self.zahlen(y, x + spalte * feld + links, passend(teile, feld - links - 2, "  "))
            return zeichnen

        return [zeile(nummer) for nummer in range(je_spalte)] if paare else []

    # ------------------------------------------------------------ curves

    def reihe(self, name):
        """A series of measurements in the chosen time step"""
        return self.werte.verlauf.reihen[self.stufe].get(name, ())

    @staticmethod
    def spalten(kurve, laenge):
        """The values of all series per column, the newest last, None where nothing was measured"""
        reihen = [itertools.islice(reversed(punkte), laenge) for punkte, _thema in kurve.reihen]
        spalten = [None if all(wert is None for wert in werte) else tuple(wert or 0 for wert in werte)
                   for werte in itertools.zip_longest(*reihen)]
        return spalten[::-1]

    def _merke(self, schluessel, baue):
        """Results that stay the same until the next measurement, another time step or another window size.
        schluessel None: nothing can be kept, for a curve with a colour function of its own."""
        stand = self.werte.stand, self.stufe, self.mass
        if self._bilder_stand != stand:
            self._bilder.clear()
            self._bilder_stand = stand
        if schluessel is None:
            return baue()
        if schluessel not in self._bilder:
            self._bilder[schluessel] = baue()
        return self._bilder[schluessel]

    def _punkte(self, kurve, laenge):
        """(columns, their sums without gaps)"""
        def baue():
            spalten = self.spalten(kurve, laenge)
            return spalten, [sum(werte) for werte in spalten if werte]
        return self._merke(("punkte", laenge, tuple(id(punkte) for punkte, _thema in kurve.reihen)), baue)

    def _bild(self, kurve, spalten, unten, oben, zeilen):
        """Per row the runs of equal colour: [[(offset from the left end, characters, foreground, background)]]"""
        toene = tuple((self.ton[thema][0], self.ton[thema][2]) for _punkte, thema in kurve.reihen)
        hoch, bereich = zeilen * 8, (oben - unten) or 1
        saeulen = [werte and saeule(tuple(round((wert - unten * (nummer == 0)) / bereich * hoch)
                                          for nummer, wert in enumerate(werte)),
                                    toene, kurve.farbe and kurve.farbe(werte[0]), zeilen) for werte in spalten]
        bild = []
        for zeile in range(zeilen):
            stelle, laeufe = 0, []
            for stil, gruppe in itertools.groupby((saeule_ and saeule_[zeile] for saeule_ in saeulen),
                                                  key=lambda zelle: zelle and zelle[1:]):
                zeichen = "".join(zelle[0] if zelle else " " for zelle in gruppe)
                if stil:
                    laeufe.append((stelle, zeichen, *stil))
                stelle += len(zeichen)
            bild.append(laeufe)
        return bild

    def kurve_zeichnen(self, y, x, zeilen, breite, kurve):
        """History as an area with a scale on the left; the right end is now. Where values are missing only the base
        line remains."""
        laenge = breite - SKALA
        if laenge < 1 or zeilen < 1:
            return
        self.text(y + zeilen - 1, x + SKALA, "▁" * laenge, self.linie)
        spalten, punkte = self._punkte(kurve, laenge)
        if not punkte:
            return
        unten, oben = kurve.skala(punkte)
        einheit = kurve.einheit if callable(kurve.einheit) else lambda wert: f"{wert} {kurve.einheit}".strip()
        self.text(y, x, einheit(oben).rjust(SKALA - 1), self.blass)
        if zeilen > 1:
            self.text(y + zeilen - 1, x, einheit(unten).rjust(SKALA - 1), self.blass)
        schluessel = None
        if kurve.farbe is None or isinstance(kurve.farbe, Gradfarbe):
            schluessel = ("bild", tuple((id(p), thema) for p, thema in kurve.reihen), laenge, zeilen, unten, oben,
                          kurve.farbe)
        bild = self._merke(schluessel, lambda: self._bild(kurve, spalten, unten, oben, zeilen))
        links = x + breite - len(spalten)
        for nummer, laeufe in enumerate(bild):
            for stelle, zeichen, vorn, hinten in laeufe:
                self.text(y + nummer, links + stelle, zeichen,
                          self.paar(vorn % KANTE or -1, hinten % KANTE or -1) if vorn else 0)

    def achse_zeichnen(self, y, x, breite):
        """Time axis below a curve"""
        laenge, ende = breite - SKALA, x + breite
        schritt = 60 if laenge >= 110 else 30
        for spalten in range(schritt, laenge + 1, schritt):
            self.text(y, ende - spalten, "└ " + _("{time} ago", time=zeitspanne(spalten * self.stufe)), self.blass, ende)
        if laenge >= 30:
            jetzt = _("now")
            self.text(y, ende - len(jetzt), jetzt, self.blass)

    def kleine_kurve(self, y, x, bis, kasten):
        """History in the title line when there is no room for real curves. Not above the slots of the LLM: their thick
        bars would stick to it."""
        platz = bis - x - 3
        if platz < 6 or not kasten.kurven or "llm" in kasten.themen and kasten.zeilen:
            return
        kurve = kasten.kurven[0]
        spalten, punkte = self._punkte(kurve, platz)
        if punkte:
            unten, oben = kurve.skala(punkte)
            bereich = (oben - unten) or 1
            text = "".join("▁▂▃▄▅▆▇█"[max(0, min(7, int(8 * (sum(werte) - unten) / bereich)))] if werte else " "
                           for werte in spalten).lstrip()
            stil = self.stil(kurve.reihen[0][1]) if len(kurve.reihen) == 1 else self.blass
            self.text(y, bis - len(text) - 2, f" {text} ", stil)

    def temperaturkurve(self, name, thema, grenzen=None):
        gelb, rot = grenzen or self.cpu_grenzen
        return Kurve([(self.reihe(name), thema)], "°C", skala_grad,
                     Gradfarbe(gelb, rot, self.ton["warm"], self.ton["heiß"]))

    # ------------------------------------------------------------ messages

    def melden(self, text, sekunden=None):
        """One message above the page; it goes after that many seconds, or with the next action."""
        self.meldung = text
        self.meldung_bis = None if sekunden is None else time.monotonic() + sekunden
