"""Mixin Prozessliste: process list logic: build, sort, filter, search and act on processes."""
# i18n: done

from __future__ import annotations

import os
import re

from .. import config, cpu_topo, host, paths
from ..fmt import cpu_text
from ..i18n import _, n_, uebersetze
from ..procs import alle_threads
from ..sysfs import cpu_liste
from .tables import AUFSTEIGEND, SORTIERMENUE, SPALTEN, signale, spalte_da
from .widgets import Eingabe, Menue

CPU_ANGABE = re.compile(r"\d{1,5}(-\d{1,5})?(,\d{1,5}(-\d{1,5})?)*,?")


class Prozessliste:
    """Process list logic: build, sort, filter, search and act on processes."""

    def _init_prozessliste(self):
        ui = self.cfg["ui"]
        self.sortierung, self.umgekehrt = ui["sort"], False
        self.baum, self.threads, self.kernel = ui["tree"], ui["threads"], ui["kernel_threads"]
        self.ordner = ui["full_path"]       # show commands with the folder of the program
        self.wahl = ui["columns"]           # columns the user chose, None: by the width of the window
        self.filter, self.nutzer = "", None
        self.markiert, self.zugeklappt = set(), set()
        self.liste = []             # (process, lines of the tree)
        self.zeiger = self.oben = self.quer = 0
        self.folgt = None           # pid that stays selected when the list is sorted anew
        self.suchtext = ""
        self.detail, self.detail_zeilen = None, []

    # ------------------------------------------------------------ the list

    def ordnung(self) -> str:
        """The column that sorts the list. The settings may name one that this machine cannot fill."""
        return self.sortierung if spalte_da(self.werte, self.sortierung) else "cpu"

    def liste_bauen(self):
        such = self.filter.lower()
        prozesse = [p for p in self.werte.prozesse.alle.values()
                    if (self.kernel or not p.kernel) and (self.nutzer is None or p.nutzer == self.nutzer)
                    and (not such or such in p.befehl_klein or such == str(p.pid))]
        if self.baum:
            self.liste = self.baum_ordnen(prozesse)
        else:
            spalte = self.ordnung()
            wert = SPALTEN[spalte].wert
            # Equal ones always stand in the order of their numbers
            if (spalte not in AUFSTEIGEND) != self.umgekehrt:
                prozesse.sort(key=lambda p: (wert(p), -p.pid), reverse=True)
            else:
                prozesse.sort(key=lambda p: (wert(p), p.pid))
            self.liste = [(p, "") for p in prozesse]
        self.markiert &= self.werte.prozesse.alle.keys()
        if self.folgt is not None:
            stelle = next((i for i, (p, _linien) in enumerate(self.liste) if p.pid == self.folgt), None)
            if stelle is None:
                self.folgt = None
            else:
                self.zeiger = stelle
        self.zeiger = max(0, min(self.zeiger, len(self.liste) - 1))

    def baum_ordnen(self, prozesse):
        sichtbar = {p.pid for p in prozesse}
        kinder = {}
        for p in sorted(prozesse, key=lambda p: p.pid, reverse=self.umgekehrt):
            kinder.setdefault(p.eltern if p.eltern in sichtbar else None, []).append(p)
        ergebnis, stapel = [], [(p, "", "") for p in reversed(kinder.get(None, []))]
        while stapel:
            p, linien, einzug = stapel.pop()
            nachkommen = kinder.get(p.pid, [])
            zu = p.pid in self.zugeklappt and nachkommen
            ergebnis.append((p, linien + ("[+] " if zu else "")))
            if not zu:
                for i, kind in enumerate(reversed(nachkommen)):
                    zweig, weiter = ("├─ ", "│  ") if i else ("└─ ", "   ")
                    stapel.append((kind, einzug + zweig, einzug + weiter))
        return ergebnis

    def gewaehlter(self):
        return self.liste[self.zeiger][0] if self.liste else None

    def ziele(self):
        """The marked processes, else the selected one. Threads stand for their process."""
        alle = self.werte.prozesse.alle
        prozesse = [alle[pid] for pid in sorted(self.markiert) if pid in alle] or (
            [self.gewaehlter()] if self.liste else [])
        return list({p.haupt: alle.get(p.haupt, p) for p in prozesse}.values())

    def springen(self, stelle):
        if self.liste:
            self.zeiger = max(0, min(len(self.liste) - 1, stelle))
            self.folgt = self.gewaehlter().pid

    def sortieren(self, spalte):
        if not spalte_da(self.werte, spalte):
            self.melden(_("This machine does not measure its power consumption.") if spalte == "watt" else
                        _("The graphics card does not tell which processes use it."), 5)
            return
        if spalte == self.ordnung() and not self.baum:
            self.umgekehrt = not self.umgekehrt
        else:
            self.sortierung, self.umgekehrt, self.baum = spalte, False, False
        self.ansicht_merken()

    def ansicht_merken(self):
        """Keeps the view for the next start. Only the part 'ui' of the settings changes, so the service is left
        alone. Where the settings cannot be written, the view holds until the end of the program."""
        self.liste_bauen()

        def eintragen(cfg):
            cfg["ui"].update(sort=self.sortierung, tree=self.baum, threads=self.threads, kernel_threads=self.kernel,
                             full_path=self.ordner, columns=self.wahl, timescale=self.stufe)
        try:
            config.aendern(eintragen)
        except OSError:
            return
        self.cfg_abgleichen(eigen=True)

    def filtern(self, text):
        self.filter, self.folgt = text, None
        self.zeiger = 0
        self.liste_bauen()

    def suchen(self, text, weiter=0):
        self.suchtext = text
        such, anzahl = text.lower(), len(self.liste)
        for i in range(anzahl if such else 0):
            stelle = (self.zeiger + weiter + i) % anzahl
            p = self.liste[stelle][0]
            if such in p.befehl_klein or such == str(p.pid):
                self.springen(stelle)
                return

    # ------------------------------------------------------------ acting on processes

    def anwenden(self, prozesse, tat, erfolg):
        """Runs tat(process) for each one and says what became of it. erfolg(): the text for those that worked."""
        fertig, fehler = 0, []
        for p in prozesse:
            try:
                if not p.lebt():
                    raise ProcessLookupError
                tat(p)
                fertig += 1
            except ProcessLookupError:
                fehler.append(_("{pid} is no longer running", pid=p.pid))
            except PermissionError:
                fehler.append(_("no permission for {pid} ({user})", pid=p.pid, user=p.nutzer) if host.uid() == 0 else
                              _("no permission for {pid} ({user}), start this instead: sudo {command}", pid=p.pid,
                                user=p.nutzer, command=paths.programm()))
            except (OSError, ValueError) as grund:
                fehler.append(f"{p.pid}: {getattr(grund, 'strerror', None) or grund}")
        teile = []
        if fertig:
            name = n_("{n} process", "{n} processes", fertig) if len(prozesse) > 1 else (
                f"{prozesse[0].pid} {os.path.basename(prozesse[0].befehl.split(' ')[0])}")
            teile.append(f"{name}: {erfolg()}")
        if fehler:
            teile.append(fehler[-1] + (f" ({_('+{n} more', n=len(fehler) - 1)})" if len(fehler) > 1 else ""))
        self.melden(" | ".join(teile), 8)

    def signal_menue(self):
        ziele = self.ziele()
        if not ziele:
            return
        name = f"{ziele[0].pid} {ziele[0].befehl}"
        titel = _("Signal to {n} marked processes", n=len(ziele)) if len(ziele) > 1 else (
            _("Signal to {process}", process=name if len(name) <= 50 else name[:49] + "…"))

        def senden(nummer):
            self.anwenden(ziele, lambda p: host.signal(p.haupt, nummer), lambda: _("{signal} sent", signal=nummer.name))
            self.markiert.clear()

        self.menue = Menue(titel, lambda: [(f"{s.value:>2} {s.name:<10} {t}".rstrip(), s) for s, t in signale()], senden)

    def nutzer_menue(self):
        namen = sorted({p.nutzer for p in self.werte.prozesse.alle.values()})

        def waehlen(name):
            self.nutzer, self.folgt, self.zeiger = name, None, 0
            self.liste_bauen()

        self.menue = Menue(_("Processes of"), lambda: [(_("all users"), None)] + [(n, n) for n in namen], waehlen,
                           namen.index(self.nutzer) + 1 if self.nutzer in namen else 0)

    def vorrang(self, richtung):
        """Nice of the chosen processes up or down by one. On Linux every thread has a value of its own."""
        ziele = self.ziele()

        def setzen(p):
            bisher = host.nice(p.haupt)
            if bisher is None:
                raise ProcessLookupError
            wert = max(-20, min(19, bisher + richtung))
            self._alle_threads(p, lambda tid: host.setze_nice(tid, wert))
            p.nice = wert

        if ziele:
            self.anwenden(ziele, setzen, lambda: f"{_('Nice')} " + (
                str(ziele[0].nice) if len(ziele) == 1 else f"{richtung:+d}"))

    @staticmethod
    def _alle_threads(p, tat):
        """tat(thread) for every thread of a process. One that has just ended is no reason to stop."""
        for tid in alle_threads(p.haupt):
            try:
                tat(tid)
            except ProcessLookupError:
                if tid == p.haupt:
                    raise

    def cpus_festlegen(self):
        ziele = self.ziele()
        if not ziele:
            return
        erlaubt = host.affinitaet(ziele[0].haupt)

        def setzen(text):
            text = text.replace(" ", "")
            cpus = set(cpu_liste(text)) if CPU_ANGABE.fullmatch(text) else set()
            if not cpus:
                self.melden(_("Please enter CPUs like this: 0-7 or 0,2,16-19"), 8)
                return
            da = set(cpu_liste(cpu_topo.online_text()))
            if da and not cpus <= da:       # the kernel would leave them out without a word
                self.melden(_("This machine has no CPU {list}, only {all}", list=cpu_text(cpus - da),
                              all=cpu_text(da)), 8)
                return
            self.anwenden(ziele, lambda p: self._alle_threads(p, lambda tid: host.setze_affinitaet(tid, cpus)),
                          lambda: _("now runs on CPU {list}", list=cpu_text(cpus)))

        self.eingabe = Eingabe(_("Run only on these CPUs"), cpu_text(erlaubt) if erlaubt else "", fertig=setzen)

    # ------------------------------------------------------------ order and columns

    def sortier_menue(self):
        spalten = [s for s in SORTIERMENUE if spalte_da(self.werte, s)]

        def waehlen(spalte):
            if spalte != self.ordnung() or self.baum:
                self.sortieren(spalte)

        self.menue = Menue(_("Sort by"), lambda: [(uebersetze(SPALTEN[s].name), s) for s in spalten], waehlen,
                           spalten.index(self.ordnung()) if self.ordnung() in spalten else 0)

    def _spalten(self) -> list:
        """The columns this machine can fill, without the command, which is always there"""
        return [(name, s) for name, s in SPALTEN.items() if name != "befehl" and spalte_da(self.werte, name)]

    def sichtbare_spalten(self):
        breite = self.tabelle[3]
        return [(name, s) for name, s in self._spalten()
                if (breite >= s.ab if self.wahl is None else name in self.wahl)]

    def spalten_menue(self):
        def eintraege():
            sichtbar = {name for name, _s in self.sichtbare_spalten()}
            platz = max(len(uebersetze(s.titel)) for _name, s in self._spalten())
            liste = [(f"[{' ' if self.wahl is not None else 'x'}] {_('automatic, by the width of the window')}", None)]
            return liste + [(f"[{'x' if name in sichtbar else ' '}] {uebersetze(s.titel):<{platz}}  "
                             f"{uebersetze(s.name)}", name) for name, s in self._spalten()]

        def umschalten(name):
            # A choice made elsewhere may hold columns that this machine does not have: they stay chosen
            bisher = set(self.wahl) if self.wahl is not None else {n for n, _s in self.sichtbare_spalten()}
            self.wahl = None if name is None else [n for n in SPALTEN if n in bisher ^ {name}]
            self.ansicht_merken()

        self.menue = Menue(_("Columns"), eintraege, umschalten, bleibt=True)
