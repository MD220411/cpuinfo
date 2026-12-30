"""Mixin Rahmenwerk: page frame: header, footer, menus, text pages and the shared box builders."""
# i18n: done

from __future__ import annotations

import curses
import textwrap
import time

from . import tables
from ..fmt import dauer_text, grad, passend, zahl
from ..i18n import _, ja_tasten, n_, uebersetze
from .keys import SEITEN_NAME
from .tables import SPALTEN, spalte_da
from .theme import Kasten, Kurve, NEBENEINANDER, SEITEN, skala_ab_null

KLEINSTES = 40, 10      # width and height below which nothing useful fits
MELDUNGSZEILEN = 3


class Rahmenwerk:
    """Page frame: header, footer, menus, text pages and the shared box builders."""

    nicht_installiert = ""      # hint in the footer of a downloaded file that runs without being installed

    def zeichnen(self):
        self.zaehler["frames"] += 1
        self.fenster.erase()
        self.felder = []
        hoehe, breite = self.ausmessen()
        if breite < KLEINSTES[0] or hoehe < KLEINSTES[1]:
            self._zu_klein(hoehe, breite)
            self.fenster.refresh()
            return
        if self.seite == "übersicht":
            self.uebersicht_zeichnen(hoehe, breite)
        elif self.seite in SEITEN:
            self.seite_zeichnen(hoehe, breite)
        else:
            self.text_zeichnen(hoehe, breite)
        if self.menue:
            self.menue_zeichnen(hoehe, breite)
        if self.eingabe:
            (self.frage_zeichnen if self.eingabe.art == "frage" else self.eingabe_zeichnen)(hoehe, breite)
        self.fenster.refresh()

    def _zu_klein(self, hoehe, breite):
        """A running load stays visible even here."""
        texte = [_("window too small (need {w}×{h})", w=KLEINSTES[0], h=KLEINSTES[1])]
        if self.last.prozesse:
            texte.insert(0, _("Load is running, L stops it"))
        if self.meldung:
            texte.append(self.meldung)
        zeilen = [zeile for text in texte for zeile in textwrap.wrap(text, max(1, breite - 1))]
        for y, zeile in enumerate(zeilen[:hoehe]):
            self.text(y, 0, zeile)

    # ------------------------------------------------------------ top of the page

    def uhr_zeichnen(self, breite):
        self.text(0, breite - 10, time.strftime("%H:%M:%S"), curses.A_BOLD)

    def kopfzeile(self, breite, mit_watt=False):
        w, s, x = self.werte, self.werte.system, 2
        if mit_watt and w.summe is not None:
            x = self.text(0, x, f"{w.summe:.0f} W", curses.A_BOLD)
            x = self.text(0, x, f" {w.summe_name()}   ", self.blass)
        self.zahlen(0, x, passend([_("Load average {values}", values=" ".join(map(zahl, s.last))),
                                   f"{_('Uptime')} {dauer_text(s.laufzeit)}",
                                   n_("{n} process", "{n} processes", w.prozesse.anzahl),
                                   _("{n} running", n=w.prozesse.laufend),
                                   n_("{n} thread", "{n} threads", w.prozesse.threads)], breite - x - 13))
        self.uhr_zeichnen(breite)

    def lastzeile(self, y):
        """Lines that are only there when there is something to say. Returns the next free line."""
        breite = self.mass[1]
        if self.meldung:
            zeilen = textwrap.wrap(self.meldung, breite - 4) or [""]
            for zeile in zeilen[:MELDUNGSZEILEN]:
                self.text(y, 2, zeile, self.warm | curses.A_BOLD)
                y += 1
        if self.last.prozesse:
            self.text(y, 2, self._lasttext(breite - 4), self.stil("cpu") | curses.A_BOLD)
            y += 1
        hinweise = [text for _rang, _name, text in self.werte.hinweise()]
        if hinweise:
            x = self.text(y, 2, f"{_('Warning')}: ", self.heiss | curses.A_BOLD)
            self.text(y, x, self._hinweistext(hinweise, breite - 2 - x), self.heiss | curses.A_BOLD)
            y += 1
        return y

    def _lasttext(self, platz):
        sekunden = int(time.monotonic() - (self.last.beginn or time.monotonic()))
        ende = _("stops at {limit} °C", limit=self.limit) if self.monitor.temp is not None else _(
            "stops after {n} s", n=self.waechter.max_sekunden)
        return passend([_("Load on {a} of {b} cores for {time}", a=sum(self.last.aktiv(k) for k in self.monitor.kerne),
                          b=len(self.monitor.kerne), time=f"{sekunden // 60}:{sekunden % 60:02d}"), ende], platz)

    @staticmethod
    def _hinweistext(hinweise, platz):
        """The most urgent ones that fit, then how many more there are."""
        for anzahl in range(len(hinweise), 0, -1):
            text = ",  ".join(hinweise[:anzahl])
            if anzahl < len(hinweise):
                text += "  " + _("+{n} more", n=len(hinweise) - anzahl)
            if len(text) <= platz:
                return text
        return text

    # ------------------------------------------------------------ overview

    def uebersicht_zeichnen(self, hoehe, breite):
        y = self.lastzeile(1)
        reihen = self.anordnen(y, hoehe, breite) if breite >= 76 else []
        self.kopfzeile(breite, not reihen)
        for kaesten, reihenhoehe in reihen:
            for kasten, x, kastenbreite in kaesten:
                self.kasten_zeichnen(kasten, y, x, kastenbreite, reihenhoehe)
            y += reihenhoehe
        if not reihen:
            y = self.kompakt_zeichnen(y, hoehe, breite)
        rand = breite
        if reihen:
            # In wide windows the last LLM requests stand beside the processes, flush with the box above
            links = reihen[-1][0][-1][1]
            if links >= 150 and breite - links >= 77 and any(s.anfragen.liste for s in self.werte.llm.values()):
                rand = links
                kasten = self.bauen("llm", "LLM", self.anfragen_kasten, breite - links - 4)
                self.kasten_zeichnen(kasten._replace(taste="3"), y, links, breite - links, hoehe - 1 - y)
        if callable(self.sicher("", "", self.prozesse_zeichnen, y, hoehe - 1 - y, rand, bool(reihen))):
            self.text(y + 1, 2, _("not available on this hardware"), self.blass)
        self.fusszeile(("?", "?", _("Help"), 0), ("1", "1-6", _("Open box"), 1), (">", "<>", _("Time span"), 7),
                       ("l", "L", _("Full load"), 9), ("\n", "Enter", _("Details"), 6), ("/", "/", _("Filter"), 3),
                       ("s", "S", _("Sort"), 4), ("t", "T", _("Tree"), 10), ("e", "E", _("Columns"), 8),
                       ("h", "H", _("Threads"), 11), ("u", "U", _("User"), 12), ("x", "X", _("End process"), 5),
                       ("q", "Q", _("Quit"), 0))

    def fusszeile(self, *eintraege):
        """Keys to read and to click: (key, shown key, label, rank). With little room the highest rank goes first."""
        hoehe, breite = self.mass
        liste = list(eintraege)

        def laenge(abstand):
            return sum(len(anzeige) + 1 + len(name) + abstand for _t, anzeige, name, _r in liste)

        while laenge(2) > breite - 1 and len(liste) > 2:
            liste.remove(max(liste, key=lambda e: e[3]))
        abstand = 3 if laenge(3) <= breite - 1 else 2
        x = 2
        for taste, anzeige, name, _rang in liste:
            self.felder.append((hoehe - 1, x, 1, len(anzeige) + 1 + len(name), taste))
            x = self.text(hoehe - 1, x, anzeige, curses.A_BOLD) + 1
            x = self.text(hoehe - 1, x, name, self.blass) + abstand
        if self.nicht_installiert and x + len(self.nicht_installiert) < breite - 1:
            self.text(hoehe - 1, breite - 2 - len(self.nicht_installiert), self.nicht_installiert, self.warm)

    # ------------------------------------------------------------ menu, text line, question

    def menue_zeichnen(self, hoehe, breite):
        m, eintraege = self.menue, self.menue.eintraege()
        fuss = " " + (_("Enter on/off, Esc done") if m.bleibt else _("Enter choose, Esc cancel")) + " "
        innen = min(breite - 6, max([len(m.titel) + 4, len(fuss) + 2] + [len(t) + 4 for t, _wert in eintraege]))
        platz = max(1, min(len(eintraege), hoehe - 5))
        start = max(0, min(m.stelle - platz // 2, len(eintraege) - platz))
        y, x = max(0, (hoehe - platz - 3) // 2), max(0, (breite - innen - 2) // 2)
        m.lage = (y + 1, platz, start)
        self.rahmen(y, x, innen + 2, platz + 2, self.blass)
        self.text(y, x + 2, f" {m.titel} "[:innen - 1], curses.A_BOLD)
        self.text(y + 1 + platz, x + 2, fuss[:innen - 1], self.blass)
        for nummer, (text, _wert) in enumerate(eintraege[start:start + platz]):
            self.text(y + 1 + nummer, x + 1, f"  {text}"[:innen].ljust(innen),
                      self.auf(curses.A_BOLD, "wahl") if start + nummer == m.stelle else 0)

    def eingabe_zeichnen(self, hoehe, breite):
        e, y = self.eingabe, hoehe - 1
        self.text(y, 0, " " * breite)
        x = self.text(y, 2, f"{e.titel}: ", self.stil("cpu") | curses.A_BOLD)
        text = e.text[-max(1, breite - x - 3):]     # the end is where it is typed
        x = self.text(y, x, text)
        x = self.text(y, x, "█", self.stil("cpu"))
        self.text(y, x, "   " + passend([_("Enter done  Esc cancel"), _("F3 next match") if e.art == "suche" else ""],
                                       breite - x - 4, "  "), self.blass)

    def frage_zeichnen(self, hoehe, breite):
        """A question in the middle, with its two answers to click"""
        platz = min(breite - 8, 72)
        zeilen = textwrap.wrap(self.eingabe.text, platz)[:max(1, hoehe - 4)]
        ja, nein = f" {ja_tasten()[-1].upper()}  {_('yes')} ", f" N  {_('no')} "
        innen = max([len(zeile) for zeile in zeilen] + [len(ja) + len(nein) + 2]) + 2
        y, x = max(0, (hoehe - len(zeilen) - 4) // 2), max(0, (breite - innen - 2) // 2)
        rand = self.warm | curses.A_BOLD
        for nummer in range(len(zeilen) + 3):
            self.text(y + nummer, x, " " * (innen + 2))
        self.rahmen(y, x, innen + 2, len(zeilen) + 3, rand)
        for nummer, zeile in enumerate(zeilen, 1):
            self.text(y + nummer, x + 2, zeile, curses.A_BOLD)
        self.felder = []            # nothing behind the question can be clicked
        y, x = y + len(zeilen) + 1, x + 2
        for taste, text, vorgabe in (("y", ja, self.eingabe.standard), ("n", nein, not self.eingabe.standard)):
            self.felder.append((y, x, 1, len(text), taste))
            x = self.text(y, x, text, self.auf(curses.A_BOLD, "wahl") if vorgabe else self.blass) + 2

    # ------------------------------------------------------------ pages of text

    def text_zeichnen(self, hoehe, breite):
        """Help and details of a process: the name on the left, wrapped text on the right"""
        if self.seite == "hilfe":
            titel, zeilen = _("Help"), tables.hilfe(self.werte)
        else:
            titel, zeilen = f"{_('Process')} {self.detail.pid}", self.detail_zeilen
        links = max([10] + [len(name) for name, text in zeilen if text is not None]) + 2
        links = min(links, breite // 3)
        platz = max(20, breite - links - 5)
        ausgabe = []
        for name, text in zeilen:
            if text is None:
                ausgabe += [("", "", 0)] * bool(ausgabe) + [(name, "", curses.A_BOLD)]
                continue
            if self.seite == "hilfe":
                stuecke = textwrap.wrap(text, platz) or [""]
            else:                   # paths and variables: nothing may get lost at the breaks
                stuecke = [text[i:i + platz] for i in range(0, max(1, len(text)), platz)]
            for i, stueck in enumerate(stuecke):
                ausgabe.append((name if i == 0 else "", stueck, self.stil("cpu")))
        self.kopfzeile(breite)
        y = self.lastzeile(1)
        sichtbar = max(1, hoehe - 3 - y)
        self.blick = max(0, min(self.blick, len(ausgabe) - sichtbar))
        beendet = self.seite == "details" and self.detail.pid not in self.werte.prozesse.alle
        self.rahmen(y, 0, breite, hoehe - 1 - y)
        self.titelzeile(y, 2, breite - 2, Kasten((), titel, [
            (_("ended, last known state") if beendet else "", self.heiss | curses.A_BOLD)], [], []))
        for nummer, (name, text, stil) in enumerate(ausgabe[self.blick:self.blick + sichtbar], 1):
            self.text(y + nummer, 2, name, stil, None if not text else 2 + links - 1)
            self.text(y + nummer, 2 + links, text)
        if len(ausgabe) > sichtbar:
            self.rollbalken(y + 1, breite - 1, sichtbar, len(ausgabe), self.blick)
        beenden = [("x", "X", _("End process"), 2)] if self.seite == "details" else []
        self.fusszeile(("\x1b", "Esc", _("Back"), 0), (curses.KEY_NPAGE, _("PgDn"), _("Page down"), 1),
                       (curses.KEY_PPAGE, _("PgUp"), _("Page up"), 1), *beenden, ("q", "Q", _("Quit"), 0))

    # ------------------------------------------------------------ pages of boxes

    def seitenleiste(self, breite):
        """All pages to click, the open one stands out. When it gets tight only the digits of the others remain."""
        seiten = [(str(ziffer), seite, uebersetze(name)) for ziffer, (seite, (name, _farben)) in
                  enumerate(SEITEN.items(), 1) if seite in self.seiten()]
        lang = sum(len(name) + 5 for _ziffer, _seite, name in seiten) + 12 <= breite
        x = 1
        for ziffer, seite, name in seiten:
            offen = seite == self.seite
            name = f"{name} " if lang or offen else ""
            grund = self.auf(curses.A_BOLD, "wahl") if offen else curses.A_BOLD
            self.felder.append((0, x, 1, len(name) + 3, ziffer))
            x = self.text(0, x, f" {ziffer} ", grund)
            x = self.text(0, x, name, grund if offen else self.blass) + lang
        if x + 10 <= breite:
            self.uhr_zeichnen(breite)

    def _plan(self, platz):
        """(plan, footer) of the open page, or a box that says why there is none"""
        name, themen = SEITEN[self.seite]
        funktion = getattr(self, SEITEN_NAME.get(self.seite, self.seite) + "_plan")
        ergebnis = self.sicher(themen[0], uebersetze(name), funktion, platz)
        if callable(ergebnis):
            return [(0, ergebnis)], []
        plan, eigene = ergebnis
        return plan or [(0, self.leerer_kasten(themen[0], uebersetze(name), _("nothing to show")))], eigene

    def seite_zeichnen(self, hoehe, breite):
        """The values at the top, below them curves and lists, side by side where there is room. When the height is not
        enough for everything, the highest rank goes first."""
        self.seitenleiste(breite)
        y = self.lastzeile(1)
        frei = max(3, hoehe - 1 - y)
        plan, eigene = self._plan(frei - 2)
        name, themen = SEITEN[self.seite]
        reihen = []     # [rank, height, highest useful height, [(box, x, width)]]
        for rang, *bauer in plan:
            je_reihe = max(1, min(len(bauer), breite // NEBENEINANDER))
            for erster in range(0, len(bauer), je_reihe):
                gruppe, kaesten, x = bauer[erster:erster + je_reihe], [], 0
                for nummer, bauen in enumerate(gruppe, 1):
                    bis = breite * nummer // len(gruppe)
                    kasten = self.bauen(themen[0], uebersetze(name), bauen, max(1, bis - x - 4))
                    if not isinstance(kasten.taste, tuple):     # a digit leads here anyway
                        kasten = kasten._replace(taste="")
                    kaesten.append((kasten, x, bis - x))
                    x = bis
                # Of lists not every row has to be there, below curves stands the time axis
                kleinste = max(2 + (min(6, len(k.zeilen)) if k.liste else len(k.zeilen)) + 5 * bool(k.kurven)
                               for k, _x, _breite in kaesten)
                groesste = max(2 + len(k.zeilen) + 13 * bool(k.kurven) for k, _x, _breite in kaesten)
                reihen.append([rang, kleinste, groesste, kaesten])
        while len(reihen) > 1 and sum(reihe[1] for reihe in reihen) > frei:
            reihen.remove(max(reversed(reihen), key=lambda reihe: reihe[0]))
        reihen[0][1] = min(reihen[0][1], frei)
        for _nummer in range(frei - sum(reihe[1] for reihe in reihen)):
            # The rest goes to the lowest ones first. When all have enough, the curves go on growing.
            wachsend = [reihe for reihe in reihen if reihe[1] < reihe[2]] or [
                reihe for reihe in reihen if any(k.kurven for k, _x, _breite in reihe[3])]
            if wachsend:
                min(wachsend, key=lambda reihe: reihe[1])[1] += 1
        for _rang, reihenhoehe, _hoechstens, kaesten in reihen:
            for kasten, x, kastenbreite in kaesten:
                if reihenhoehe >= 3:
                    self.kasten_zeichnen(kasten, y, x, kastenbreite, reihenhoehe, bool(kasten.kurven))
            y += reihenhoehe
        self.fusszeile(("\x1b", "Esc", _("Overview"), 0), *eigene, ("\t", "Tab", _("Next page"), 2),
                       (">", "<>", _("Time span"), 3), ("?", "?", _("Help"), 1), ("q", "Q", _("Quit"), 0))

    # ------------------------------------------------------------ shared builders

    def kurvenkasten(self, thema, titel, angaben, kurve):
        return lambda breite: Kasten((thema,), titel, [(text, stil) for text, stil in angaben if text], [kurve], [])

    def leerer_kasten(self, thema, titel, satz):
        def zeile(text):
            return lambda y, x: self.text(y, x, text, self.blass)

        return lambda breite: Kasten((thema,) if thema else (), titel, [], [], [
            zeile(text) for text in textwrap.wrap(satz, max(10, breite)) or [""]])

    def temperaturkasten(self):
        m, titel = self.monitor, _("CPU temperature")
        if m.temp is None and m.temp_max is None:
            return self.leerer_kasten("cpu", titel, _("no temperature sensor"))
        return self.kurvenkasten("cpu", titel, [
            (f"{grad(m.temp).strip()} °C", self.farbe(m.temp)), (f"min {grad(m.temp_min).strip()} °C", 0),
            (f"max {grad(m.temp_max).strip()} °C", self.farbe(m.temp_max))], self.temperaturkurve("temp", "cpu"))

    def wattkasten(self, thema, titel, watt, hoechstens):
        return self.kurvenkasten(thema, titel, [(f"{watt or 0:.0f} W", 0), (f"max {hoechstens or 0:.0f} W", 0)],
                                 Kurve([(self.reihe(f"{thema}watt"), thema)], "W", skala_ab_null))

    def prozesskasten(self, thema, titel, wert, namen):
        """List of the processes with the highest value"""
        spalten = [(name, SPALTEN[name]) for name in namen if spalte_da(self.werte, name)]
        prozesse = sorted((p for p in self.werte.prozesse.alle.values() if not p.ist_thread() and (wert(p) or 0) > 0),
                          key=wert, reverse=True)[:100]

        def bauen(breite):
            def kopf(y, x):
                for _name, s in spalten:
                    text = uebersetze(s.titel)
                    x = self.text(y, x, text.ljust(-s.breite) if s.breite <= 0 else text.rjust(s.breite),
                                  self.blass) + 1
                self.text(y, x, uebersetze(SPALTEN["befehl"].titel), self.blass)

            def zeile(p):
                return lambda y, x: self.prozess_zeichnen(y, x, x + breite, p, "", spalten, False)

            return Kasten((thema,), titel, [], [], [kopf] + [zeile(p) for p in prozesse], "", True)

        return bauen
