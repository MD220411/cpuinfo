"""Mixin TeilLeistung: power section: overview box and page."""
# i18n: done

from __future__ import annotations

import textwrap

from .. import paths
from ..fmt import dauer_text, passend, zahl
from ..i18n import _, n_
from .theme import Kasten, Kurve, skala_ab_null

BREIT = 70              # from this width on a line has room for the highest value and the limit
HOCHRECHNEN_AB = 60     # seconds of measuring before a day is estimated from them


class TeilLeistung:
    """Power section: overview box and page."""

    def _wattzeilen(self, breite, seite) -> list:
        """A line with a bar per CPU and graphics card that tells its power; the page also names sleeping cards"""
        w, strom = self.werte, self.werte.strom
        eintraege = []      # (label, name, topic, watts, full scale, additions)
        if w.cpu_watt is not None:
            # The limit is often set to "unlimited"; then the highest value measured is the better scale.
            grenze, kerne = strom.limit, strom.watt.get("core")
            zusatz = _("limit {watt} W", watt=f"{grenze:.0f}") if grenze else (
                "" if kerne is None else _("cores {watt} W", watt=f"{kerne:.0f}"))
            eintraege.append(("CPU", "", "cpu", w.cpu_watt,
                              grenze or max(strom.nennwert or 0, w.cpu_watt_max or 0), w.cpu_watt_max, zusatz))
        for g in w.gpus:
            if g.watt is not None:
                zusatz = _("limit {watt} W", watt=f"{g.watt_grenze:.0f}") if g.watt_grenze else ""
                eintraege.append((g.kurz, g.name, "gpu", g.watt, g.watt_grenze or g.watt_max, g.watt_max, zusatz))
            elif seite and g.schlaeft:
                eintraege.append((g.kurz, g.name, "gpu", None, None, None, ""))
        platz = 36 if breite >= BREIT else 17
        namen = [kurz for kurz, *_rest in eintraege]
        if len(w.gpus) > 1:         # the full names only where all of them fit
            lang = [f"{kurz} {name}".strip() for kurz, name, *_rest in eintraege]
            if max(map(len, lang), default=0) + platz + 8 <= breite:
                namen = lang
        links = max([4] + [len(name) for name in namen]) + 1
        return [self._wattzeile(breite, platz, links, name, *teile)
                for name, (_kurz, _name, *teile) in zip(namen, eintraege)]

    def _wattzeile(self, breite, platz, links, name, thema, watt, voll, hoechstens, zusatz):
        def zeichnen(y, x):
            if watt is None:
                self.text(y, x, name, self.blass)
                self.text(y, x + links, _("asleep"), self.blass)
                return
            werte = passend([f"{watt:4.0f} W", "" if hoechstens is None else f"max {hoechstens:3.0f} W", zusatz], platz)
            self.messzeile(y, x, breite, name, ((watt / (voll or 1), self.stil(thema)),), werte, platz, links)
        return zeichnen

    def _gesperrt(self, breite) -> list:
        """How to get the power of the CPU when only root may read the counters"""
        strom = self.werte.strom
        if self.werte.cpu_watt is not None or not strom.zaehler or strom.lesbar():
            return []
        satz = _("CPU power is locked, enable it with: {command} --setup", command=paths.programm(kurz=True))
        return [lambda y, x, text=text: self.text(y, x, text, self.warm)
                for text in textwrap.wrap(satz, max(20, breite), break_on_hyphens=False)]

    def _titel(self, name) -> str:
        return f"{name} {self.werte.summe_name()}".strip()

    def leistung_kasten(self, breite):
        w = self.werte
        zeilen = self._gesperrt(breite) + self._wattzeilen(breite, False)
        akku = w.strom.watt.get("battery")
        if akku is not None:
            zeilen.append(lambda y, x: self.zahlen(y, x, f"{_('System (battery)')}  {akku:.0f} W"))
        if w.messdauer:
            verbrauch = passend([f"{_('Energy')} {zahl(w.wattsekunden / 3600)} Wh",
                                 _("average {watt} W", watt=f"{w.wattsekunden / w.messdauer:.0f}"),
                                 _("in {time}", time=dauer_text(w.messdauer))], breite)
            zeilen.append(lambda y, x: self.zahlen(y, x, verbrauch))
        reihen = [(self.reihe(name), thema) for name, thema, watt in
                  (("cpuwatt", "cpu", w.cpu_watt), ("gpuwatt", "gpu", w.gpu_watt)) if watt is not None]
        return Kasten([thema for _punkte, thema in reihen], self._titel(_("Power")), self._summe(),
                      [Kurve(reihen, "W", skala_ab_null)] if reihen else [], zeilen, "4")

    def _summe(self) -> list:
        w = self.werte
        return [] if w.summe is None else [(f"{w.summe:.0f} W", 0), (f"max {w.summe_max or 0:.0f} W", 0)]

    # ------------------------------------------------------------ page

    def _werteseite(self, breite, themen):
        w, watt = self.werte, self.werte.strom.watt
        zeilen = self._gesperrt(breite) + self._wattzeilen(breite, True)
        paare = []
        if w.messdauer:
            schnitt = w.wattsekunden / w.messdauer
            paare = [(_("Energy"), f"{zahl(w.wattsekunden / 3600)} Wh", _("in {time}", time=dauer_text(w.messdauer))),
                     (_("Average"), f"{schnitt:.0f} W"),
                     (_("Projection"), "" if w.messdauer < HOCHRECHNEN_AB else
                      _("{energy} kWh per day", energy=zahl(schnitt * 0.024)))]
        for g in w.gpus:
            energie = g.energie() if g.treiber == "nvidia" and not g.schlaeft else None     # others count from now on
            if energie is not None:
                paare.append((_("{gpu} in total", gpu=g.kurz), self.energie_text(energie).strip(), self.zaehlt_seit(g)))
        in_zeile = breite >= BREIT and not w.strom.limit        # then the line of the CPU names its cores
        for name, titel in (("core", _("CPU cores")), ("dram", "RAM"), ("psys", _("Whole system")),
                            ("battery", _("System (battery)"))):
            if watt.get(name) is not None and not (name == "core" and in_zeile):
                paare.append((titel, f"{watt[name]:.0f} W"))
        raster = self.werteraster(breite, paare, max(1, min(4, breite // 38)))
        if zeilen and raster:
            zeilen.append(None)
        return Kasten(themen, self._titel(_("Power")), self._summe(), [], zeilen + raster)

    def leistung_plan(self, platz):
        w, kasten = self.werte, self.leistung_kasten(100)
        plan = [(0, lambda breite: self._werteseite(breite, kasten.themen))]
        if kasten.kurven:
            plan.append((1, lambda breite: Kasten(kasten.themen, self._titel(_("History")), [], kasten.kurven, [])))
        if w.cpu_watt is not None and w.gpu_watt is not None:
            messen = [g for g in w.gpus if g.watt is not None]
            plan.append((3, self.wattkasten("cpu", _("CPU power"), w.cpu_watt, w.cpu_watt_max),
                         self.wattkasten("gpu", n_("GPU power", "GPU power of {n} cards together", len(messen)),
                                         w.gpu_watt, sum(g.watt_max or 0 for g in w.gpus))))
        plan.append((2, self.kartenprozesse("cpu", _("Processes by power"), lambda p: p.watt if p.watt >= 0.05 else 0,
                                            ("pid", "nutzer", "watt", "cpu", "gpu", "vram", "zeit"))))
        return plan, [("l", "L", _("Full load"), 4), ("r", "R", _("Reset"), 5)]
