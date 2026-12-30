"""Mixin TeilSpeicher: memory, disk and network section: overview box and page."""
# i18n: done

from __future__ import annotations

import curses

from ..fmt import grad, groesse, passend, rate
from ..i18n import _
from .tables import spalte_da
from .theme import Kasten, Kurve, NEBENEINANDER, rund, skala_byte

KLEIN = 2 * 2**30           # partitions like /boot/efi are of interest only when they fill up
LISTE = "pid", "nutzer", "ram", "mem", "shr", "vram", "lesen", "schreiben"


class TeilSpeicher:
    """Memory, disk and network section: overview box and page."""

    def _fuellstand(self, anteil):
        return self.heiss if anteil >= 0.95 else self.warm if anteil >= 0.9 else self.stil("speicher")

    def speicher_kasten(self, breite, eng=False, ganz=False):
        s, platz = self.werte.system, 27 if breite >= 60 else 14
        ram, swap = s.ram_belegt / s.ram_gesamt, s.swap_belegt / (s.swap_gesamt or 1)
        ram_teile = ((ram, self._fuellstand(ram)), (s.ram_puffer / s.ram_gesamt, self.stil("speicher", 0)))
        swap_teile = ((swap, self.stil("speicher")),)
        ram_text = f"{groesse(s.ram_belegt):>5} / {groesse(s.ram_gesamt)}"
        swap_text = f"{groesse(s.swap_belegt):>5} / {groesse(s.swap_gesamt)}" if s.swap_gesamt else (
            "    " + _("none"))
        ordner = [d for d in s.dateisysteme if d[2] > KLEIN or d[1] > 0.9 * d[2]]
        grade = self._plattengrade() if ganz else {}
        platten = [(n, _("reads {rate}/s", rate=f"{rate(r.pro_s[0]):>5}"),
                    _("writes {rate}/s", rate=f"{rate(r.pro_s[1]):>5}"), _("{n} % active", n=f"{r.aktiv:.0f}"),
                    grade.get(n, "")) for n, r in s.platten.items()]
        netze = [(n, f"↓ {rate(r.pro_s[0]):>5}/s", f"↑ {rate(r.pro_s[1]):>5}/s",
                  _("total ↓ {down}  ↑ {up}", down=groesse(r.stand[0]), up=groesse(r.stand[1])) if r.stand else "",
                  s.netz_info.get(n, "")) for n, r in s.netze.items()]
        if eng:
            def balken(y, x):
                halb = breite // 2
                self.messzeile(y, x, halb - 1, _("RAM"), ram_teile, ram_text, 13)
                self.messzeile(y, x + halb + 1, breite - halb - 1, _("Swap"), swap_teile, swap_text, 13)
            texte = [" ".join(" ".join(teile[:3]).split()) for teile in (*platten, *netze)]
            texte.insert(len(platten), " ".join(f"{o} {groesse(b)} / {groesse(g)}" for o, b, g in ordner[:1]))
            werte = passend(texte, breite)
            return Kasten(("speicher",), _("Memory"), [], [], [balken, lambda y, x: self.zahlen(y, x, werte)], "6")

        ordner = s.dateisysteme if ganz else ordner[:3]
        links = max([6] + [min(max(12, breite // 5), len(o) + 1) for o, _belegt, _gesamt in ordner])
        cache = "   " + _("Cache {size}", size=groesse(s.ram_puffer)) if platz > 14 else ""
        zeilen = [lambda y, x: self.messzeile(y, x, breite, _("RAM"), ram_teile, ram_text + cache, platz, links),
                  lambda y, x: self.messzeile(y, x, breite, _("Swap"), swap_teile, swap_text, platz, links)]
        zeilen += [self._ordnerzeile(breite, platz, links, *d) for d in ordner]
        if ganz:
            zeilen += [None] + self.raster(breite, max(2, min(4, breite // 40)), self._aufteilung())
        warten = [f"{name} {s.engpass[art]:.0f} %" for name, art in (
            (_("CPU"), "cpu"), (_("RAM"), "memory"), (_("Drive"), "io")) if art in s.engpass]
        return Kasten(("speicher",), _("Memory + Network"), [], [], zeilen + [None] * (breite >= 60) + self.raster(
            breite, 1, platten + netze + [(_("Wait time"), *warten)]), "6")

    def _ordnerzeile(self, breite, platz, links, ordner, belegt, gesamt):
        anteil = belegt / (gesamt or 1)
        name = ordner if len(ordner) < links else "…" + ordner[2 - links:]
        text = f"{groesse(belegt):>5} / {groesse(gesamt)}" + (f"   {100 * anteil:.0f} %" if platz > 14 else "")
        return lambda y, x: self.messzeile(y, x, breite, name, ((anteil, self._fuellstand(anteil)),), text, platz, links)

    def _plattengrade(self) -> dict:
        """Drive -> its temperature as text. A drive with several sensors shows the highest one."""
        werte = {}
        for sensor in self.werte.system.sensoren:
            if sensor.art == "temp" and sensor.laufwerk and sensor.wert is not None:
                werte[sensor.laufwerk] = max(sensor.wert, werte.get(sensor.laufwerk, 0))
        return {name: f"{grad(wert).strip()} °C" for name, wert in werte.items()}

    def _aufteilung(self) -> list:
        """What the RAM is used for, as far as this kernel tells."""
        s = self.werte.system

        def summe(*namen):
            teile = [s.speicher[name] for name in namen if name in s.speicher]
            return f"{groesse(sum(teile)):>5}" if teile else ""

        return [(_("Programs"), summe("AnonPages")), (_("Shared"), summe("Shmem")),
                (_("Kernel"), summe("SUnreclaim", "KernelStack", "PageTables", "Percpu")),
                (_("File cache"), f"{groesse(s.ram_puffer):>5}"),
                (_("Waiting to be written"), summe("Dirty", "Writeback")), (_("Free"), summe("MemFree")),
                (_("Free on demand"), summe("MemAvailable")), (_("Locked in RAM"), summe("Mlocked"))]

    def speicher_plan(self, platz):
        s = self.werte.system
        voll = s.ram_gesamt / 2**30

        def tempo(raten, richtung):
            return rate(sum(r.pro_s[richtung] for r in raten.values()))

        kurven = [self.kurvenkasten("speicher", _("RAM"), [(f"{groesse(s.ram_belegt)} / {groesse(s.ram_gesamt)}", 0)],
                                    Kurve([(self.reihe("ram"), "speicher")], "GB",
                                          lambda _punkte: (0, max(1, round(voll)))))]
        if s.platten:
            kurven.append(self.kurvenkasten("speicher", _("Drives"), [
                (_("reads {rate}/s", rate=tempo(s.platten, 0)), 0), (_("writes {rate}/s", rate=tempo(s.platten, 1)), 0)],
                Kurve([(self.reihe("platte"), "speicher")], rund, skala_byte)))
        if s.netze:
            kurven.append(self.kurvenkasten("speicher", _("Network"), [
                (f"↓ {tempo(s.netze, 0)}/s", 0), (f"↑ {tempo(s.netze, 1)}/s", 0)],
                Kurve([(self.reihe("netz"), "speicher")], rund, skala_byte)))
        namen = [name for name in LISTE if spalte_da(self.werte, name)]
        # The list is the first to go in a small window (Rahmenwerk.seite_zeichnen); then there is nothing to scroll
        breite = self.mass[1]
        reihen = -(-len(kurven) // max(1, min(len(kurven), breite // NEBENEINANDER)))
        mit_liste = len(self.speicher_kasten(breite - 4, ganz=True).zeilen) + 7 * reihen + 8 <= platz
        return [(0, lambda breite: self.speicher_kasten(breite, ganz=True)), (1, *kurven),
                (2, self.prozesskasten("speicher", _("Processes by RAM"), lambda p: p.ram, namen))], [
                    (curses.KEY_NPAGE, _("PgDn"), _("Scroll"), 4)] * mit_liste
