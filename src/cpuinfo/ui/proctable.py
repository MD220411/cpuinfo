"""Mixin Prozesstabelle: drawing of the process table."""
# i18n: done

from __future__ import annotations

import curses

from .. import host
from ..i18n import _, uebersetze
from .tables import GPU_SPALTEN, SPALTEN
from .theme import Kasten


class Prozesstabelle:
    """Drawing of the process table."""

    def _init_prozesstabelle(self):
        self.tabelle = (0, 0, [], 0)    # first line, number of lines, positions of the columns, right edge

    def _ordnungstext(self) -> str:
        if self.baum:
            return _("Tree")
        name = uebersetze(SPALTEN[self.ordnung()].name)
        return _("Sort: {column}, reversed", column=name) if self.umgekehrt else _("Sort: {column}", column=name)

    def prozesse_zeichnen(self, y, zeilen, breite, rahmen):
        self.tabelle = (0, 0, [], breite)
        if zeilen < 3 + 2 * rahmen:
            return
        auffaellig = self.warm | curses.A_BOLD
        titel = Kasten((), _("Processes"), [
            (self._ordnungstext(), self.blass),
            (_("Filter: {filter}", filter=self.filter) if self.filter else "", auffaellig),
            (_("only {user}", user=self.nutzer) if self.nutzer else "", auffaellig),
            (_("{n} marked", n=len(self.markiert)) if self.markiert else "", auffaellig),
            (_("with threads") if self.threads else "", self.blass),
            (_("{a} of {b}", a=self.zeiger + 1, b=len(self.liste)) if self.liste else _("no matches"), self.blass)],
            [], [])
        if rahmen:
            self.rahmen(y, 0, breite, zeilen)
        else:
            self.text(y, 0, "─" * breite, self.linie)
        self.titelzeile(y, 1 + rahmen, breite - 2, titel)
        links, rechts = (1, breite - 1) if rahmen else (0, breite)
        spalten, ordnung = self.sichtbare_spalten(), self.ordnung()
        x, positionen = links, []
        for name, s in (*spalten, ("befehl", SPALTEN["befehl"])):
            positionen.append((name, x))
            titel = uebersetze(s.titel)
            text = titel.ljust(-s.breite) if s.breite <= 0 else titel.rjust(s.breite)
            aktiv = not self.baum and name == ordnung
            x = self.text(y + 1, x, text, curses.A_BOLD if aktiv else self.blass, rechts) + 1

        platz = zeilen - 2 - rahmen
        self.tabelle = (y + 2, platz, positionen, breite)
        self.oben = max(0, min(self.oben, self.zeiger, len(self.liste) - platz))
        self.oben = max(self.oben, self.zeiger - platz + 1)
        for nummer, (p, linien) in enumerate(self.liste[self.oben:self.oben + platz]):
            self.prozess_zeichnen(y + 2 + nummer, links, rechts, p, linien, spalten,
                                  self.oben + nummer == self.zeiger)
        if rahmen and len(self.liste) > platz:
            self.rollbalken(y + 2, breite - 1, platz, len(self.liste), self.oben)

    def prozess_zeichnen(self, y, x, bis, p, linien, spalten, gewaehlt):
        """Only what says something is bright: zeros, sleeping processes and minor values are pale"""
        aktiv = p.cpu >= 0.05 or p.gpu > 0
        markiert = self.warm | curses.A_BOLD if p.pid in self.markiert else None

        def stil(eigener):
            eigener = eigener if markiert is None else markiert
            return self.auf(eigener, "wahl") if gewaehlt else eigener

        if gewaehlt:
            self.text(y, x, " " * (bis - x), stil(0), bis)
        for name, s in spalten:
            inhalt = s.text(p)
            eigener = self.blass
            if name in GPU_SPALTEN:
                eigener = self.stil("gpu")
            elif not inhalt.strip("0.,-"):
                pass
            elif name == "cpu":
                eigener = self.stil("cpu") | (curses.A_BOLD if p.cpu >= 5 else 0)
            elif name == "status":
                eigener = self.stil("cpu") if p.status == "R" else self.warm if p.status == "Z" else self.blass
            elif name == "nutzer":
                eigener = 0 if p.uid == host.uid() else self.blass
            elif name in ("watt", "lesen", "schreiben", "nice") or name in ("ram", "mem", "pid", "zeit") and aktiv:
                eigener = 0
            x = self.text(y, x, inhalt.ljust(-s.breite) if s.breite < 0 else inhalt.rjust(s.breite), stil(eigener),
                          bis) + 1
        x = self.text(y, x, linien, stil(self.blass if gewaehlt else self.linie), bis)
        von, ende = p.programm
        ab = self.quer * (self.seite == "übersicht") + (0 if self.ordner else von)
        befehl, von, ende = p.befehl[ab:], max(0, von - ab), max(0, ende - ab)
        x = self.text(y, x, befehl[:von], stil(self.blass), bis)
        x = self.text(y, x, befehl[von:ende],
                      stil(self.stil("cpu", 3) if p.ist_thread() else curses.A_BOLD if aktiv else 0), bis)
        self.text(y, x, befehl[ende:], stil(self.blass), bis)
