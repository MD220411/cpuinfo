"""Mixin TeilGpu: GPU section: overview boxes, page with a selected card and its keys."""
# i18n: done

from __future__ import annotations

import curses
import functools
import math
import textwrap

from ..fmt import cpu_text, grad, groesse, passend, rate, zahl
from ..gpu.basis import DROSSEL_TEXTE, HINWEISE
from ..i18n import N_, _, uebersetze
from ..werte import GPUS_IM_VERLAUF
from .tables import GPU_SPALTEN, SPALTEN
from .theme import Kasten, Kurve, skala_prozent

ARTEN = {"dgpu": N_("dedicated"), "igpu": N_("integrated"), "soc": N_("part of the SoC"), "virtual": N_("virtual")}


def _mit(wert, text) -> str:
    """The text for a value; "" for one that the card does not tell. text: a format like '{:.0f} W' or a function."""
    return "" if wert is None else text(wert) if callable(text) else text.format(wert)


class TeilGpu:
    """GPU section: overview boxes, page with a selected card and its keys."""

    def _init_gpu(self):
        # the card whose details the page shows: the first one that is awake
        self.gpu_wahl = next((g.index for g in self.werte.gpus if not g.schlaeft), 0)

    # ------------------------------------------------------------ keys and clicks

    def gpu_taste(self, taste) -> bool:
        anzahl = len(self.werte.gpus)
        if taste not in (curses.KEY_LEFT, curses.KEY_RIGHT) or anzahl < 2:
            return False
        self.gpu_wahl = (self.gpu_wahl + (1 if taste == curses.KEY_RIGHT else -1)) % anzahl
        self.blick = 0
        return True

    def gpu_klick(self, index) -> None:
        self.gpu_wahl = index
        self.blick = 0
        if self.seite != "gpu":
            self.oeffnen("gpu")

    def gpu_bedarf(self) -> set:
        return {"gpu", "gpu_detail", "gpu_prozesse", "pcie", "prozesse"}

    # ------------------------------------------------------------ one card in words

    @staticmethod
    def gpu_titel(g) -> str:
        """'GPU RTX 3060', with several cards 'GPU1 RTX 3060'"""
        return f"{g.kurz} {g.name}"

    @staticmethod
    def _grenzen(g) -> tuple:
        return g.heiss - 10, g.heiss

    def _gemessen(self, g, name) -> bool:
        """True when the card has a history of this series ('gpu', 'gputemp', 'vram')."""
        return g.index < GPUS_IM_VERLAUF and any(wert is not None for wert in self.reihe(f"{name}{g.index}"))

    def _gpu_angaben(self, g, eng) -> list:
        """The values in the title line; what does not fit there is left out, the last ones first"""
        if g.schlaeft:
            return [(_("asleep"), self.blass)]
        gruende = ", ".join(sorted(uebersetze(DROSSEL_TEXTE.get(code, code)) for code in g.drossel_codes))
        luefter = next((prozent or drehzahl.strip() for _name, drehzahl, prozent in self._luefter(g)), "")
        art = {"own": _("own processes only"), "active": _("share of time awake")}.get(g.auslastung_art, "")
        return [(_mit(g.auslastung, "{:.0f} %"), 0),
                (_mit(g.temp, lambda temp: f"{grad(temp).strip()} °C"), self.farbe(g.temp, self._grenzen(g))),
                (_mit(g.watt, "{:.0f} W"), 0),
                (f"{_('Fan')} {luefter}" if eng and luefter else "", 0),
                (_("throttled: {reasons}", reasons=gruende) if gruende else "",
                 self.blass if set(g.drossel_codes) == {"power"} else self.heiss | curses.A_BOLD),
                (art if g.auslastung is not None else "", self.blass)]

    @staticmethod
    def _luefter(g) -> list:
        """[(name, speed, duty)] per fan"""
        liste = []
        for nummer, (drehzahl, prozent) in enumerate(g.luefter_liste, 1):
            name = _("Fan") if len(g.luefter_liste) == 1 else f"{_('Fan')} {nummer}"
            liste.append((name, _mit(drehzahl, "{:4} " + _("RPM")), _mit(prozent, "{:.0f} %")))
        return liste

    @staticmethod
    def _vram_text(g) -> str:
        if g.vram is None:
            return ""
        return f"{groesse(g.vram):>5} / {groesse(g.vram_gesamt)}" if g.vram_gesamt else groesse(g.vram)

    def _balkenzeilen(self, breite, g) -> list:
        """Load and video memory, side by side where there is room. Shared memory has no limit of its own."""
        teile = []
        if g.auslastung is not None:
            teile.append((_("Load"), g.auslastung / 100, f"{g.auslastung:3.0f} %", 5))
        if g.vram is not None and g.vram_gesamt and not g.geteilt:
            teile.append(("VRAM", g.vram / g.vram_gesamt, self._vram_text(g), 13))
        je_zeile = 2 if breite >= 54 else 1

        def zeile(paar):
            def zeichnen(y, x):
                feld = (breite + 2) // len(paar)
                for nummer, (name, anteil, wert, platz) in enumerate(paar):
                    self.messzeile(y, x + nummer * feld, feld - 2, name, ((anteil, self.stil("gpu")),), wert, platz,
                                   max(5, len(name) + 1))
            return zeichnen

        return [zeile(teile[von:von + je_zeile]) for von in range(0, len(teile), je_zeile)]

    def _hinweiszeilen(self, g, breite) -> list:
        """Why there are no values, or fewer than there could be"""
        if g.schlaeft:
            satz = _("Values follow when a program wakes the card; cpuinfo lets it sleep.")
        elif g.hinweis:
            satz = uebersetze(HINWEISE.get(g.hinweis, g.hinweis))
        elif all(wert is None for wert in (g.auslastung, g.temp, g.watt, g.takt, g.vram)) and not g.luefter_liste:
            satz = (_("The driver {name} reports no measurements.", name=g.treiber) if g.treiber
                    else _("No driver is loaded for this card."))
        else:
            return []
        return [lambda y, x, text=text: self.text(y, x, text, self.blass)
                for text in textwrap.wrap(satz, max(20, breite), break_on_hyphens=False)]

    def _gpu_messwerte(self, g) -> list:
        """(name, value, additions) for the grid of a box. What the card does not tell stays empty and is left out."""
        frei = "" if g.vram is None or (g.vram_gesamt and not g.geteilt) else f"{groesse(g.vram):>5}"
        return [(_("Clock"), _mit(g.takt, "{:4} MHz"), _mit(g.takt_max if g.takt is not None else None, "max {}"),
                 _mit(g.stufe, "P{}")),
                (_("VRAM clock"), _mit(g.vram_takt, "{:4} MHz")),
                (_("VRAM access"), _mit(g.speicher_last, "{:4.0f} %")),
                (_("Memory") if g.geteilt else "VRAM", frei, _("of the system RAM") if frei and g.geteilt else ""),
                ("PCIe", _mit(g.pcie, lambda p: "{}.0 x{}".format(*p))),
                (_("PCIe to the card"), _mit(g.empfangen, lambda byte: f"{rate(byte):>5}/s")),
                (_("PCIe from the card"), _mit(g.gesendet, lambda byte: f"{rate(byte):>5}/s")),
                (_("Hotspot"), _mit(g.temp_hotspot if g.temp_hotspot != g.temp else None, "{:4.0f} °C")),
                (_("VRAM temperature"), _mit(g.temp_mem, "{:4.0f} °C")),
                *self._luefter(g),
                (_("Encoder"), _mit(g.encoder, "{:4.0f} %")), (_("Decoder"), _mit(g.decoder, "{:4.0f} %"))]

    def _kartendaten(self, g) -> list:
        """The same for the page: limits and what never changes"""
        energie = None if g.schlaeft else g.energie()
        treiber = " ".join(filter(None, (g.treiber, g.treiber_version)))
        return [(_("Power limit"), _mit(g.watt_grenze, "{:4.0f} W"),
                 _mit(g.watt_bereich if g.watt_grenze is not None else None,
                      lambda b: _("adjustable {low}-{high} W", low=f"{b[0]:.0f}", high=f"{b[1]:.0f}"))),
                (_("Energy"), _mit(energie, self.energie_text),
                 self.zaehlt_seit(g) if energie is not None else ""),
                (_("throttles at"), _mit(None if g.temp is None else g.heiss, "{:4} °C")),
                (_("PCIe possible"), _mit(g.pcie_max if g.pcie_max and all(g.pcie_max) else None,
                                          lambda p: "{}.0 x{}".format(*p))),
                (_("PCIe errors"), _mit(g.pcie_fehler, "{:4}")),
                (_("Driver"), treiber), ("CUDA", g.cuda or ""),
                (_("Type"), uebersetze(ARTEN.get(g.art, g.art))),
                (_("Address"), g.id if len(self.werte.gpus) > 1 else "")]

    @staticmethod
    def energie_text(wattsekunden) -> str:
        if wattsekunden < 3.6e5:        # below 0.1 kWh
            return f"{zahl(wattsekunden / 3600):>4} Wh"
        return f"{zahl(wattsekunden / 3.6e6, 2):>4} kWh"

    @staticmethod
    def zaehlt_seit(g) -> str:
        """The NVIDIA driver counts the energy itself, for other cards the program adds it up."""
        return _("since the driver started") if g.treiber == "nvidia" else _("since cpuinfo started")

    # ------------------------------------------------------------ boxes

    def gpu_kasten(self, g, breite, eng=False, mehr=()):
        """The box of one card. eng: bars and one line of values, no grid; mehr: further entries of the grid."""
        zeilen, kurven = [], []
        if not g.schlaeft:
            if eng:
                zeilen += self._balkenzeilen(breite, g)
                pcie = "" if g.empfangen is None or g.gesendet is None else (
                    f"PCIe ↓ {rate(g.empfangen):>5}/s  ↑ {rate(g.gesendet):>5}/s")
                werte = passend([
                    _mit(g.takt, "{} MHz"), pcie,
                    _("{size} of the system RAM", size=groesse(g.vram)) if g.geteilt and g.vram is not None else
                    "" if g.vram is None or g.vram_gesamt else f"VRAM {groesse(g.vram)}",
                    _mit(g.vram_takt, "VRAM {} MHz"), _mit(g.stufe, "P{}"),
                    _mit(g.encoder, _("Encoder") + " {:.0f} %"), _mit(g.decoder, _("Decoder") + " {:.0f} %")], breite)
                if werte:
                    zeilen.append(lambda y, x: self.zahlen(y, x, werte))
            else:
                if g.vram_gesamt and not g.geteilt and g.vram is not None:
                    zeilen.append(lambda y, x: self.messzeile(
                        y, x, breite, "VRAM", ((g.vram / g.vram_gesamt, self.stil("gpu")),), self._vram_text(g), 13))
                zeilen += self.werteraster(breite, [*self._gpu_messwerte(g), *mehr], max(3, min(5, breite // 50)))
            if g.index < GPUS_IM_VERLAUF:
                if g.auslastung is not None:
                    kurven.append(Kurve([(self.reihe(f"gpu{g.index}"), "gpu")], "%", skala_prozent))
                if g.temp is not None:
                    kurven.append(self.temperaturkurve(f"gputemp{g.index}", "gpu", self._grenzen(g)))
        if not (eng and g.schlaeft):
            zeilen += self._hinweiszeilen(g, breite)
        return Kasten(("gpu",), self.gpu_titel(g), self._gpu_angaben(g, eng), kurven, zeilen, ("gpu", g.index))

    def werteraster(self, breite, paare, spalten) -> list:
        """raster() with at most that many columns, but only as many as leave room for every value: a name without
        its value says nothing."""
        paare = [paar for paar in paare if any(paar[1:])]
        for anzahl in range(spalten, 1, -1):
            je_spalte = max(1, -(-len(paare) // anzahl))
            bloecke = [paare[von:von + je_spalte] for von in range(0, len(paare), je_spalte)]
            if all(max(len(paar[0]) for paar in block) + 4 + max(len(next(filter(None, paar[1:]))) for paar in block)
                   <= (breite + 2) // anzahl for block in bloecke):
                return self.raster(breite, anzahl, paare)
        return self.raster(breite, 1, paare)

    def _detailkasten(self, g, breite):
        """Everything about the selected card, without curves: they follow in boxes of their own"""
        zeilen = [] if g.schlaeft else self._balkenzeilen(breite, g)
        paare = [*([] if g.schlaeft else self._gpu_messwerte(g)), *self._kartendaten(g)]
        zeilen += self._hinweiszeilen(g, breite) + self.werteraster(breite, paare, max(3, min(5, breite // 40)))
        return Kasten(("gpu",), self.gpu_titel(g), self._gpu_angaben(g, False), [],
                      zeilen)

    def _kartenliste(self, breite, platz):
        """One line per card to compare them and to choose the one for the rest of the page"""
        karten = self.werte.gpus
        texte = [[g.kurz, g.name, _mit(g.auslastung, "{:.0f} %"), _mit(g.temp, lambda t: f"{grad(t).strip()} °C"),
                  _mit(g.watt, "{:.0f} W"), self._vram_text(g).strip()] for g in karten]
        breiten = [max(len(zeile[spalte]) for zeile in texte) for spalte in range(6)]
        zeigt = [spalte for spalte in range(2, 6) if breiten[spalte]]
        while zeigt and breiten[0] + breiten[1] + 2 + sum(breiten[s] + 3 for s in zeigt) > breite:
            zeigt.pop()                                 # narrow windows show fewer values
        rest = breite - (breiten[0] + breiten[1] + 2 + sum(breiten[s] + 3 for s in zeigt))
        laenge = min(40, rest - 3) if 2 in zeigt and rest >= 13 else 0
        sichtbar = min(len(karten), max(3, platz // 3))
        start = max(0, min(self.gpu_wahl - sichtbar // 2, len(karten) - sichtbar))

        def zeile(g):
            def zeichnen(y, x):
                self.felder.append((y, x, 1, breite, ("gpu", g.index)))
                gewaehlt = g.index == self.gpu_wahl
                name = f"{'▸' if gewaehlt else ' '}{g.kurz:<{breiten[0]}} {g.name:<{breiten[1]}}"
                self.text(y, x, name, self.auf(curses.A_BOLD, "wahl") if gewaehlt else 0, x + breite)
                x += len(name)
                if g.schlaeft:
                    self.text(y, x + 3, _("asleep"), self.blass)
                    return
                if laenge:
                    if g.auslastung is not None:
                        self.balken(y, x + 3, laenge, ((g.auslastung / 100, self.stil("gpu")),))
                    x += laenge + 3 - 2     # the value stands close to its bar
                for spalte in zeigt:
                    text = texte[g.index][spalte].rjust(breiten[spalte])
                    stil = self.farbe(g.temp, self._grenzen(g)) if spalte == 3 else 0
                    x = (self.text if stil else self.zahlen)(y, x + 3, text, stil)
            return zeichnen

        weitere = len(karten) - sichtbar
        return Kasten(("gpu",), _("Graphics cards"), [
            (f"{start + 1}-{start + sichtbar} / {len(karten)}" if weitere else "", self.blass)], [],
            [zeile(g) for g in karten[start:start + sichtbar]])

    # ------------------------------------------------------------ page

    def gpu_plan(self, platz):
        w = self.werte
        if not w.gpus:
            return [(0, self.leerer_kasten("gpu", "GPU", _("No supported GPU found")))], []
        mehrere = len(w.gpus) > 1
        self.gpu_wahl = max(0, min(self.gpu_wahl, len(w.gpus) - 1))
        g = w.gpus[self.gpu_wahl]
        plan = [(1, functools.partial(self._kartenliste, platz=platz))] if mehrere else []
        plan.append((0, functools.partial(self._detailkasten, g)))
        plan += [(rang, *kaesten) for rang, kaesten in ((2, self._verlaufskaesten(g)), (4, self._mengenkaesten(g)))
                 if kaesten]
        if g.hat_prozesse and not g.schlaeft:
            plan.append((3, self.kartenprozesse("gpu", _("Processes on {gpu}", gpu=self.gpu_titel(g)) if mehrere else
                                                _("Processes on the graphics card"), lambda p: p.vram + p.gpu,
                                                ("pid", "nutzer", "gpu_art", "gpu", "vram", "cpu", "ram", "watt"), g)))
        wahl = [(curses.KEY_RIGHT, "←→", _("Select card"), 1)] if mehrere else []
        return plan, [*wahl, ("r", "R", _("Reset"), 5)]

    def _name_dazu(self, g) -> list:
        """Curves belong to one card: with several ones its name stands in their title."""
        return [(g.name, self.blass)] if len(self.werte.gpus) > 1 else []

    def _verlaufskaesten(self, g) -> list:
        """Load and temperature of the card, as far as they were ever measured"""
        kaesten, name = [], self._name_dazu(g)
        if self._gemessen(g, "gpu"):
            kaesten.append(self.kurvenkasten(
                "gpu", _("{gpu} load", gpu=g.kurz), [*name, (_mit(g.auslastung, "{:.0f} %"), 0)],
                Kurve([(self.reihe(f"gpu{g.index}"), "gpu")], "%", skala_prozent)))
        if self._gemessen(g, "gputemp"):
            grenzen = self._grenzen(g)
            kaesten.append(self.kurvenkasten(
                "gpu", _("{gpu} temperature", gpu=g.kurz),
                [*name, (_mit(g.temp, lambda temp: f"{grad(temp).strip()} °C"), self.farbe(g.temp, grenzen))],
                self.temperaturkurve(f"gputemp{g.index}", "gpu", grenzen)))
        return kaesten

    def _mengenkaesten(self, g) -> list:
        """Power and memory. The history knows the power of all cards together only, so it needs a single card."""
        w, kaesten = self.werte, []
        if len(w.gpus) == 1 and w.gpu_watt is not None:
            kaesten.append(self.wattkasten("gpu", _("{gpu} power", gpu=g.kurz), w.gpu_watt, g.watt_max))
        if self._gemessen(g, "vram"):
            voll = None if g.geteilt or not g.vram_gesamt else g.vram_gesamt / 2**30
            titel = _("{gpu} memory", gpu=g.kurz)
            kaesten.append(self.kurvenkasten(
                "gpu", titel, [*self._name_dazu(g), (self._vram_text(g).strip(), 0)],
                Kurve([(self.reihe(f"vram{g.index}"), "gpu")], "GB",
                      lambda punkte: (0, max(1, round(voll) if voll else math.ceil(max(punkte)))))))
        return kaesten

    # ------------------------------------------------------------ processes

    def kartenprozesse(self, thema, titel, wert, namen, karte=None):
        """List of the processes with the highest value, for machines with one or several cards.

        karte: only processes of this card, with what they use there. Without it a column names the cards of each
        process when there are several."""
        gpus = self.werte.gpus
        spalten = [(name, SPALTEN[name]) for name in namen
                   if name not in GPU_SPALTEN or any(g.hat_prozesse for g in gpus)]
        prozesse = [p for p in self.werte.prozesse.alle.values() if not p.ist_thread()]
        if karte is not None:
            eigene = karte.prozesse
            prozesse = [p for p in prozesse if p.pid in eigene]
            texte = {"gpu": lambda p: _mit(eigene[p.pid][0], "{:.0f}"),
                     "vram": lambda p: groesse(eigene[p.pid][1]) if eigene[p.pid][1] else "",
                     "gpu_art": lambda p: eigene[p.pid][2]}
            spalten = [(name, s._replace(text=texte[name]) if name in texte else s) for name, s in spalten]
            prozesse.sort(key=lambda p: ((eigene[p.pid][1] or 0) + (eigene[p.pid][0] or 0), p.cpu), reverse=True)
        else:
            prozesse = sorted((p for p in prozesse if (wert(p) or 0) > 0), key=wert, reverse=True)
            stelle = next((i for i, (name, _s) in enumerate(spalten) if name in GPU_SPALTEN), None)
            if len(gpus) > 1 and stelle is not None:
                karten = SPALTEN["gpu"]._replace(titel="GPU", breite=5, text=lambda p: cpu_text(
                    {g.index for g in gpus if p.gpu_nr >> g.index & 1}))
                spalten.insert(stelle, ("karten", karten))
        prozesse = prozesse[:100]

        def bauen(breite):
            def kopf(y, x):
                for _name, s in spalten:
                    text = uebersetze(s.titel)
                    x = self.text(y, x, text.ljust(-s.breite) if s.breite <= 0 else text.rjust(s.breite),
                                  self.blass) + 1
                self.text(y, x, uebersetze(SPALTEN["befehl"].titel), self.blass)

            def zeile(p):
                return lambda y, x: self.prozess_zeichnen(y, x, x + breite, p, "", spalten, False)

            if not prozesse:
                return Kasten((thema,), titel, [], [], [lambda y, x: self.text(y, x, _("none at the moment"),
                                                                               self.blass)])
            return Kasten((thema,), titel, [], [], [kopf] + [zeile(p) for p in prozesse], "", True)

        return bauen
