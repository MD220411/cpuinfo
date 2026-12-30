"""Mixin TeilCpu: CPU section: overview box, page of the cores and its keys."""
# i18n: done

from __future__ import annotations

import curses
import textwrap

from ..fmt import cpu_text, grad, kurzname, zahl
from ..i18n import _
from .theme import Kasten, Kurve, WASSER, skala_prozent

DICHT_AB = 6            # more rows than this (or a quarter of the window) make the overview draw one cell per core
ZELLEN = (3, 1), (1, 0)     # width of a core and of the gap behind it in that form, the second for very many
JE_THREAD_AB = 110      # width of the page from which every thread gets a bar of its own


class TeilCpu:
    """CPU section: overview box, page of the cores and its keys."""

    def _init_cpu(self):
        self.auswahl = 0        # index into monitor.kerne of the core that is selected on the page
        self._kernseite = 10    # cores that the page showed last, for PgUp and PgDn

    # ------------------------------------------------------------ keys and clicks

    def kerne_taste(self, taste) -> bool:
        kerne, folge = self.monitor.kerne, self._kernfolge()
        if not kerne:
            return False
        stelle = folge.index(min(self.auswahl, len(kerne) - 1))     # CPUs can be switched off while the page is open
        schritte = {curses.KEY_UP: -1, curses.KEY_DOWN: 1, curses.KEY_PPAGE: -self._kernseite,
                    curses.KEY_NPAGE: self._kernseite, curses.KEY_HOME: -len(folge), curses.KEY_END: len(folge)}
        if taste == " ":
            self._last_umschalten(kerne[folge[stelle]])
        elif taste in (curses.KEY_UP, curses.KEY_DOWN):
            self.auswahl = folge[(stelle + schritte[taste]) % len(folge)]
        elif taste in schritte:
            self.auswahl = folge[max(0, min(len(folge) - 1, stelle + schritte[taste]))]
        else:
            return False
        return True

    def kern_klick(self, nummer) -> None:
        """The first click selects a core, the next one switches its load."""
        if nummer >= len(self.monitor.kerne):
            return
        if nummer == self.auswahl:
            self._last_umschalten(self.monitor.kerne[nummer])
        self.auswahl = nummer

    def _last_umschalten(self, kern) -> None:
        (self.last_stop if self.last.aktiv(kern) else self.last_start)([kern])

    # ------------------------------------------------------------ what this machine has

    def _cpu_temp(self, vorn="") -> tuple:
        """(text, colour) of the CPU temperature; pale and with ~ when the sensor cannot be trusted."""
        m = self.monitor
        if m.temp is None:
            return "", 0
        if not m.temp_verlaesslich:
            return f"{vorn}~{grad(m.temp).strip()} °C", self.blass
        return f"{vorn}{grad(m.temp).strip()} °C", self.farbe(m.temp)

    def _temp_hinweis(self) -> str:
        """Why the temperature is missing or pale, "" when all is well."""
        m = self.monitor
        if m.temp is None:
            if m.temp_grund is None:
                return _("The CPU temperature sensor does not answer")
            grund = {"vm": _("virtual machine"), "container": _("container")}.get(m.temp_grund, _("no driver"))
            return _("No CPU temperature sensor ({reason})", reason=grund)
        return "" if m.temp_verlaesslich else _("This sensor (~) does not follow the CPU temperature reliably")

    def _kernbloecke(self, schluessel) -> list:
        """[(key, [index into monitor.kerne])] sorted by key: boards may number the cores of two sockets alternately."""
        bloecke = {}
        for nummer, kern in enumerate(self.monitor.kerne):
            bloecke.setdefault(schluessel(kern), []).append(nummer)
        return sorted(bloecke.items())

    @staticmethod
    def _sensorblock(kern):
        """Cores that belong together on the page: same socket, same sensor."""
        return kern.paket, -1 if kern.gruppe is None else kern.gruppe

    def _kernfolge(self) -> list:
        """The cores in the order of the page."""
        return [nummer for _schluessel, nummern in self._kernbloecke(self._sensorblock) for nummer in nummern]

    def _einzelne_gruppen(self) -> list:
        """[(label, temperature)] of the sensors that cannot be assigned to cores"""
        m = self.monitor
        zugeordnet = {kern.gruppe for kern in m.kerne}
        gruppen = [(label, temp) for nummer, (label, temp, _cpus) in enumerate(m.temp_gruppen)
                   if nummer not in zugeordnet and temp is not None]
        return [] if len(gruppen) == 1 and gruppen[0][1] == m.temp else gruppen     # the title says that already

    @staticmethod
    def _mittlere_last(kerne) -> float:
        threads = sum(len(kern.threads) for kern in kerne)
        return sum(kern.auslastung * len(kern.threads) for kern in kerne) / max(1, threads)

    # ------------------------------------------------------------ overview

    def cpu_kasten(self, breite):
        m, w = self.monitor, self.werte
        hoechstens = max(DICHT_AB, self.mass[0] // 4)
        zeilen = self._kernraster(breite)
        if len(zeilen) > hoechstens:
            zeilen = self._kernzellen(breite, hoechstens)
        angaben = [(f"{m.auslastung:.0f} %", 0), self._cpu_temp(),
                   (_("no temperature sensor") if m.temp is None else "", self.blass),
                   ("" if w.cpu_watt is None else f"{w.cpu_watt:.0f} W", 0),
                   (_("throttled by heat") if w.cpu_gebremst() else "", self.heiss | curses.A_BOLD)]
        if m.temp_max is not None and m.temp_verlaesslich:
            angaben.append((f"max {grad(m.temp_max).strip()} °C", self.farbe(m.temp_max)))
        titel = f"CPU {kurzname(m.modell)}"
        angaben += self._gruppenangaben(breite - len(titel) - 12 - sum(len(text) + 3 for text, _stil in angaben if text))
        kurven = [Kurve([(self.reihe("cpu"), "cpu")], "%", skala_prozent)]
        if m.temp is not None:
            kurven.append(self.temperaturkurve("temp", "cpu"))
        return Kasten(("cpu",), titel, angaben, kurven, zeilen, "1")

    def _gruppenangaben(self, platz) -> list:
        """The sensors of parts of the CPU for the title line: all of them, their range, or nothing,
        whatever leaves room for the key at the end of the line"""
        m = self.monitor
        gruppen = [(label, temp) for label, temp, _cpus in m.temp_gruppen if temp is not None]
        if m.temp_je_kern or not gruppen or len(gruppen) == 1 and gruppen[0][1] == m.temp:
            return []
        angaben = [(f"{label} {grad(temp).strip()} °C", self.farbe(temp)) for label, temp in gruppen]
        if sum(len(text) + 3 for text, _stil in angaben) <= platz:
            return angaben
        tief, hoch = min(temp for _label, temp in gruppen), max(temp for _label, temp in gruppen)
        spanne = _("{n} sensors {low}-{high} °C", n=len(gruppen), low=grad(tief).strip(), high=grad(hoch).strip())
        return [(spanne, self.farbe(hoch))] if len(spanne) + 3 <= platz else []

    def _kernraster(self, breite) -> list:
        """One line per core, in columns"""
        kerne = self.monitor.kerne
        spalten = 3 if breite >= 76 else 2 if breite >= 44 else 1
        je_spalte, feld = -(-len(kerne) // spalten), (breite + 2) // spalten
        links = max([2] + [len(kern.name) for kern in kerne]) + 1

        def zeile(nummer):
            def zeichnen(y, x):
                for spalte, kern in enumerate(kerne[nummer::je_spalte]):
                    self.kern_zeichnen(y, x + spalte * feld, feld - 2, kern, links)
            return zeichnen

        return [zeile(nummer) for nummer in range(je_spalte)]

    def kern_zeichnen(self, y, x, breite, kern, links=3):
        m, lang = self.monitor, breite >= 40
        self.text(y, x, kern.name, self.stil("cpu") | curses.A_BOLD if self.last.aktiv(kern) else self.blass)
        werte, temp = f"{kern.auslastung:4.0f} %", ""
        if m.hat_takt:
            takt = "--" if kern.mhz is None else zahl(kern.mhz / 1000)
            werte += f"{takt:>5}{' GHz' if lang else 'G'}"
        if m.temp_je_kern:
            temp = f"{grad(kern.temp)}{' °C' if lang else '°'}"
        rechts = x + breite - len(werte) - len(temp) - (lang and bool(temp))
        self.zahlen(y, rechts, werte)
        if temp:
            stil = self.farbe(kern.temp)
            (self.text if stil else self.zahlen)(y, x + breite - len(temp), temp, stil)
        nice, programme, system = (sum(teil) / len(kern.threads) / 100
                                   for teil in zip(*(kern.anteile[t] for t in kern.threads)))
        self.balken(y, x + links, max(0, rechts - x - links), (
            (programme, self.stil("cpu")), (nice, self.stil("cpu", 3)), (system, self.stil("cpu", 1))))

    def _kernzellen(self, breite, hoechstens) -> list:
        """For many cores: a small bar per core, a block of lines per socket and kind of core"""
        m = self.monitor
        arten = len({kern.art for kern in m.kerne}) > 1
        bloecke = []
        for (paket, art), nummern in self._kernbloecke(lambda kern: (kern.paket, "PCMEL".find(kern.art))):
            name = [_("Socket {n}", n=paket)] * (m.pakete > 1) + ["PCMEL"[art]] * arten
            bloecke.append((" ".join(name), [m.kerne[nummer] for nummer in nummern]))
        links = max(len(name) for name, _kerne in bloecke)
        links += links > 0
        rechts = 13 if m.temp_je_kern else 6        # "  100 %  62 °C"
        for zelle, luecke in ZELLEN:
            je_zeile = max(1, (breite - links - rechts + luecke) // (zelle + luecke))
            teile = [(name if von == 0 else "", kerne, kerne[von:von + je_zeile])
                     for name, kerne in bloecke for von in range(0, len(kerne), je_zeile)]
            if len(teile) <= hoechstens:
                break

        def zeile(name, alle, kerne):
            def zeichnen(y, x):
                self.text(y, x, name, self.blass)
                for spalte, kern in enumerate(kerne):
                    self._kernzelle(y, x + links + spalte * (zelle + luecke), zelle, kern)
                if kerne[0] is alle[0]:
                    self.zahlen(y, x + breite - rechts + 1, f"{self._mittlere_last(alle):3.0f} %")
                    temp = max((kern.temp for kern in alle if kern.temp is not None), default=None)
                    if m.temp_je_kern:
                        stil = self.farbe(temp)
                        (self.text if stil else self.zahlen)(y, x + breite - 6, f"{grad(temp)} °C", stil)
            return zeichnen

        return [zeile(*teil) for teil in teile]

    def _kernzelle(self, y, x, zelle, kern):
        """The load of one core, exact to an eighth of a character"""
        stil = self.farbe(kern.temp) or self.stil("cpu", 3 if self.last.aktiv(kern) else 2)
        anteil = max(0.0, min(1.0, kern.auslastung / 100))
        if zelle == 1:
            self.text(y, x, "▁▂▃▄▅▆▇█"[min(7, int(anteil * 8))], stil)
            return
        voll, rest = divmod(round(anteil * zelle * 8), 8)
        ende = self.text(y, x, "█" * voll, stil)
        if rest:
            ende = self.text(y, ende, " ▏▎▍▌▋▊▉"[rest], self.auf(stil, "spur"))
        self.text(y, ende, ("░" if self.einfach else " ") * (x + zelle - ende),
                  self.blass if self.einfach else self.auf(0, "spur"))

    # ------------------------------------------------------------ page

    def _kernspalten(self, breite) -> tuple:
        """({column: width}, length of a bar, bars per core for its load). Narrow windows lose columns, not bars."""
        m = self.monitor
        namen = max([len(_("Core"))] + [len(kern.name) for kern in m.kerne]) + 3
        threads = max([len(_("Threads"))] + [len(self._threadtext(kern)) for kern in m.kerne]) + 2
        rand = len(_("LOAD")) + 2
        meiste = max([1] + [len(kern.threads) for kern in m.kerne])
        for ohne in (), ("max",), ("max", "threads"), ("max", "threads", "takt"), ("max", "threads", "takt", "marke"):
            spalten = {"name": namen, "threads": threads, "max": 8 * m.temp_je_kern, "takt": 11 * m.hat_takt,
                       "marke": rand}
            spalten.update(dict.fromkeys(ohne, 0))
            frei = breite - sum(spalten.values())
            for lasten in (meiste, 1) if breite >= JE_THREAD_AB else (1,):
                # a temperature is a bar and " 100 °C", a load two spaces, a bar and " 100 %"
                laenge = (frei - 7 * m.temp_je_kern - 8 * lasten) // (m.temp_je_kern + lasten)
                if laenge >= (14 if lasten > 1 else 6):
                    return spalten, laenge, lasten
        return spalten, max(3, laenge), 1

    @staticmethod
    def _threadtext(kern) -> str:
        return ",".join(map(str, kern.threads)) if len(kern.threads) <= 2 else cpu_text(kern.threads)

    def kerneseite(self, breite, platz):
        """The list of all cores, below a line per socket or sensor. It follows the selection."""
        m = self.monitor
        self.auswahl = max(0, min(self.auswahl, len(m.kerne) - 1))
        spalten, laenge, lasten = self._kernspalten(breite)
        bloecke = self._kernbloecke(self._sensorblock)
        mit_titel = len(bloecke) > 1 or any(gruppe >= 0 for (_paket, gruppe), _nummern in bloecke)
        liste = []
        for (paket, gruppe), nummern in bloecke:
            if mit_titel:
                liste.append(self._blockzeile(breite, paket, gruppe, [m.kerne[nummer] for nummer in nummern]))
            for nummer in nummern:
                if nummer == self.auswahl:
                    stelle = len(liste)
                liste.append(self._kernzeile(breite, nummer, spalten, laenge, lasten))
        oben = [lambda y, x, text=text: self.text(y, x + 1, text, self.blass)
                for text in textwrap.wrap(self._temp_hinweis(), max(10, breite - 1))]
        oben += self._gruppenzeilen(breite)
        sichtbar = max(1, min(len(liste), platz - 1 - len(oben)))
        self._kernseite = max(1, sichtbar - 1)
        start = max(0, min(stelle - sichtbar // 2, len(liste) - sichtbar)) if liste else 0
        if start == 1:
            start = 0 if stelle < sichtbar else 1       # do not hide just the title of the first block

        def kopf(y, x):
            self._kernkopf(y, x, spalten, laenge, lasten)
            self.rollbalken(y + 1, x + breite + 1, sichtbar, len(liste), start)

        return Kasten(("cpu",), f"CPU {kurzname(m.modell)}", self._kernangaben(), [],
                      oben + [kopf] + liste[start:start + sichtbar])

    def _kernangaben(self) -> list:
        m, w = self.monitor, self.werte
        angaben = [(f"{m.auslastung:.0f} %", 0), self._cpu_temp(),
                   ("" if w.cpu_watt is None else f"{w.cpu_watt:.0f} W", 0),
                   (_("throttled by heat") if w.cpu_gebremst() else "", self.heiss | curses.A_BOLD)]
        fluessig = w.kuehlung.fluessig()
        if fluessig is not None:
            angaben.append((f"{_('Liquid')} {zahl(fluessig)} °C", self.farbe(fluessig, WASSER)))
        pumpen = [kanal.rpm for _geraet, kanal in w.kuehlung.pumpen() if kanal.rpm is not None]
        if pumpen:
            angaben.append((f"{_('Pump')} {pumpen[0]} {_('RPM')}", 0))
        return angaben

    def _gruppenzeilen(self, breite) -> list:
        """Sensors that belong to no particular core, side by side"""
        gruppen = self._einzelne_gruppen()
        if not gruppen:
            return []
        links = max(len(label) for label, _temp in gruppen) + 1
        feld = links + 9
        je_zeile = max(1, (breite + 3) // feld)

        def zeile(teil):
            def zeichnen(y, x):
                for spalte, (label, temp) in enumerate(teil):
                    self.text(y, x + 1 + spalte * feld, label, self.blass)
                    stil = self.farbe(temp)
                    (self.text if stil else self.zahlen)(y, x + 1 + spalte * feld + links, f"{grad(temp)} °C", stil)
            return zeichnen

        return [zeile(gruppen[von:von + je_zeile]) for von in range(0, len(gruppen), je_zeile)]

    def _blockzeile(self, breite, paket, gruppe, kerne):
        """The title of the cores of one socket or one sensor: ' Socket 0 ─ 62 °C ─ 12 % ────'"""
        m = self.monitor
        name, temp = [_("Socket {n}", n=paket)] * (m.pakete > 1), None
        if gruppe >= 0 and gruppe < len(m.temp_gruppen):
            name.append(m.temp_gruppen[gruppe][0])
            temp = m.temp_gruppen[gruppe][1]
        elif m.temp_je_kern:
            temp = max((kern.temp for kern in kerne if kern.temp is not None), default=None)
        name = " ".join(name) or _("Other cores")
        last = f"{self._mittlere_last(kerne):.0f} %"

        def zeichnen(y, x):
            self.text(y, x, "─" * breite, self.linie)
            ende = self.text(y, x, f" {name} ", curses.A_BOLD)
            for text, stil in (("" if temp is None else f"{grad(temp).strip()} °C", self.farbe(temp)), (last, 0)):
                if text and ende + len(text) + 3 <= x + breite:
                    ende = self.text(y, ende + 1, " ")
                    ende = (self.text if stil else self.zahlen)(y, ende, text, stil)
                    ende = self.text(y, ende, " ")
        return zeichnen

    def _kernkopf(self, y, x, spalten, laenge, lasten):
        """Titles of the columns; the numbers follow _kernzeile()"""
        x = self.text(y, x, f" {_('Core'):<{spalten['name'] - 1}}", self.blass)
        if spalten["threads"]:
            x = self.text(y, x, f"{_('Threads'):<{spalten['threads']}}", self.blass)
        if self.monitor.temp_je_kern:
            titel = _("Temperature")
            self.text(y, x, titel, self.blass)
            x += laenge + 7
            if spalten["max"]:
                x = self.text(y, x, f"{'max':>5}   ", self.blass)
        if spalten["takt"]:
            x = self.text(y, x, f"{_('Clock'):>{spalten['takt']}}", self.blass)
        for nummer in range(1, lasten + 1):
            titel = _("Load") if lasten == 1 else _("Load of thread {n}", n=nummer)
            self.text(y, x + 2, titel if len(titel) <= laenge + 6 else _("Load"), self.blass)
            x += laenge + 8

    def _kernzeile(self, breite, nummer, spalten, laenge, lasten):
        m, kern = self.monitor, self.monitor.kerne[nummer]

        def zeichnen(y, x):
            self.felder.append((y, x, 1, breite, ("kern", nummer)))
            name = f" {kern.name:<{spalten['name'] - 1}}"
            if spalten["threads"]:
                name += f"{self._threadtext(kern):<{spalten['threads']}}"
            x = self.text(y, x, name[:-1], self.auf(curses.A_BOLD, "wahl") if nummer == self.auswahl else 0) + 1
            if m.temp_je_kern:
                stil = self.farbe(kern.temp)
                self.balken(y, x, laenge, (((kern.temp or 0) / m.kritisch, stil or self.stil("cpu", 1)),))
                x = (self.text if stil else self.zahlen)(y, x + laenge, f"{grad(kern.temp):>4} °C", stil)
                if spalten["max"]:
                    stil = self.farbe(kern.temp_max)
                    x = (self.text if stil else self.zahlen)(y, x, f"{grad(kern.temp_max):>5} °C", stil)
            if spalten["takt"]:
                takt = "--" if kern.mhz is None else kern.mhz
                x = self.zahlen(y, x, f"{takt:>{spalten['takt'] - 4}} MHz")
            einzeln = [sum(kern.anteile[thread]) for thread in kern.threads] if lasten > 1 else [kern.auslastung]
            for last in einzeln:
                self.balken(y, x + 2, laenge, ((last / 100, self.stil("cpu")),))
                x = self.zahlen(y, x + 2 + laenge, f"{last:4.0f} %")
            if self.last.aktiv(kern):
                x += (laenge + 8) * (lasten - len(einzeln))
                self.text(y, x + 2, _("LOAD"), self.stil("cpu") | curses.A_BOLD)
        return zeichnen

    def kerne_bedarf(self) -> set:
        return {"kerne", "takt"}

    def kerne_plan(self, platz):
        m, w = self.monitor, self.werte
        plan = [(0, lambda breite: self.kerneseite(breite, platz))]
        if m.temp is not None or m.temp_max is not None:
            plan.append((1, self.temperaturkasten()))
        plan.append((2, self.kurvenkasten("cpu", _("CPU load"), [(f"{m.auslastung:.0f} %", 0)],
                                          Kurve([(self.reihe("cpu"), "cpu")], "%", skala_prozent))))
        if w.cpu_watt is not None:
            plan.append((3, self.wattkasten("cpu", _("CPU power"), w.cpu_watt, w.cpu_watt_max)))
        return plan, [(curses.KEY_DOWN, "↑↓", _("Core"), 1), (" ", _("Space"), _("Load core"), 1),
                      ("l", "L", _("Full load"), 1), ("+", "+", _("more"), 6), ("-", "-", _("less"), 8),
                      ("r", "R", _("Reset"), 5)]
