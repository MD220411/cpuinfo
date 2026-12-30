"""Mixin TeilLlm: LLM section: overview box and page."""
# i18n: done

from __future__ import annotations

import curses
import functools
from collections import Counter

from .. import host
from ..fmt import dauer_text, groesse, passend, tausend, uhrzeit, zahl, zeitspanne
from ..i18n import _, n_
from ..procs import startzeit_unix
from .theme import Kasten, Kurve, skala_ab_null

ZIFFER = 3              # room for the digit in the corner of a box
HOECHSTENS = 12         # so many lines in the box of the overview; more would be no overview


def gekuerzt(text, platz) -> str:
    """The text, or its beginning with an ellipsis."""
    return text if len(text) <= platz else text[:max(0, platz - 1)] + "…"


class TeilLlm:
    """LLM section: overview box and page."""

    def llm_bedarf(self) -> set:
        """What the page shows: the servers with their memory and share of the graphics card."""
        return {"gpu", "gpu_prozesse", "prozesse"}

    # ------------------------------------------------------------ overview

    def llm_kasten(self, breite, eng=False):
        alle = list(self.werte.llm.values())
        kurven = [Kurve([(self.reihe("token"), "llm")], "", skala_ab_null)]
        if len(alle) == 1:
            angaben = self.llm_angaben(alle[0], eng)
            return Kasten(("llm",), self._llm_titel(alle[0].name, angaben, breite), angaben, kurven,
                          [] if eng else self.slot_zeilen(alle[0], breite), "3")

        links = min(30, max((len(server.name) for server in alle), default=0) + 3)

        def kopf(server):
            werte = passend([text for text, _stil in self.llm_angaben(server, False)], breite - links)

            def zeichnen(y, x):
                self.text(y, x, gekuerzt(server.name, links - 2), curses.A_BOLD)
                if server.slots:
                    self.zahlen(y, x + links, werte)
                else:
                    self.text(y, x + links, werte, self.warm)
            return zeichnen

        schreibt = sum(server.summe("schreibtempo") for server in alle)
        angaben = [(_("writes {n} tokens/s", n=f"{schreibt:.0f}") if schreibt >= 0.5 else "", 0)]
        bloecke = [] if eng else [[kopf(server)] + self.slot_zeilen(server, breite) for server in alle]
        zeilen = sum(bloecke, [])
        if len(zeilen) > HOECHSTENS:
            zeilen = [block[0] for block in bloecke[:HOECHSTENS]]
        return Kasten(("llm",), "LLM " + n_("{n} server", "{n} servers", len(alle)), angaben, kurven, zeilen, "3")

    @staticmethod
    def _llm_titel(name, angaben, breite) -> str:
        """The title with as much of the name as the values beside it leave room for"""
        platz = breite - ZIFFER - len(" ■ LLM  ") - sum(len(text) + 3 for text, _stil in angaben if text)
        return f"LLM {gekuerzt(name, max(12, platz))}"

    def llm_angaben(self, server, eng):
        schreibt, liest, w = server.summe("schreibtempo"), server.summe("lesetempo"), self.werte
        if not server.slots:
            return [(server.zustand, self.warm)]
        voll = max(server.slots.values(), key=lambda slot: slot.belegt)
        angaben = [(_("writes {n} tokens/s", n=f"{schreibt:.0f}") if schreibt >= 0.5 else "", 0),
                   (_("reads {n} tokens/s", n=f"{liest:.0f}") if liest >= 0.5 else "", 0),
                   (n_("{active} of {n} slot active", "{active} of {n} slots active", len(server.slots),
                       active=server.aktive()), 0),
                   (_("context {used} / {size}", used=tausend(voll.belegt), size=tausend(voll.kontext))
                    if eng and voll.belegt else "", 0)]
        # While a prompt is read, part of the energy goes there and the sum would be wrong.
        if schreibt >= 1 and not liest and w.summe and len(w.llm) == 1:
            angaben.append((_("{n} J/token", n=zahl(w.summe / schreibt)), 0))
        return angaben

    # ------------------------------------------------------------ slots

    def slot_zeilen(self, server, breite, genau=False):
        slots = sorted(server.slots.items())
        spalten = 2 if breite >= 104 and len(slots) > 1 else 1
        zeilen = min(8 if genau else 4, -(-len(slots) // spalten))
        if len(slots) > zeilen * spalten:   # those that work come first
            slots.sort(key=lambda eintrag: not eintrag[1].arbeitet)
        feld = (breite + 2) // spalten
        weitere = len(slots) - zeilen * spalten

        def zeile(nummer):
            def zeichnen(y, x):
                for spalte, (name, slot) in enumerate(slots[nummer * spalten:(nummer + 1) * spalten]):
                    self.slot_zeichnen(y, x + spalte * feld, feld - 2, name, slot)
            return zeichnen

        def einzelheiten(nummer):
            def zeichnen(y, x):
                for spalte, (_name, slot) in enumerate(slots[nummer * spalten:(nummer + 1) * spalten]):
                    self.zahlen(y, x + spalte * feld + 8, passend(self.slot_angaben(server, slot), feld - 10))
            return zeichnen

        fertig = [zeile(nummer) for nummer in range(zeilen)]
        if genau:
            fertig = sum(([fertig[nummer], einzelheiten(nummer), None] for nummer in range(zeilen)), [])
            if weitere > 0:
                fertig[-1] = lambda y, x: self.text(y, x + 8, _("+{n} more", n=weitere), self.blass)
                fertig.append(None)
            return fertig
        return [fertig[0], None, fertig[1]] if zeilen == 2 else fertig

    @staticmethod
    def slot_angaben(server, slot):
        """What the page adds below the bar"""
        if not slot.arbeitet:
            return []
        offen = slot.eingabe - slot.gelesen
        liest_noch, dauer = not slot.geschrieben and slot.lesetempo and offen > 0, server.dauer(slot)
        return [_("prompt {n}", n=tausend(slot.eingabe)) if slot.eingabe else "",
                _("{n} % from the cache", n=f"{100 * min(1, slot.cache / slot.eingabe):.0f}") if slot.eingabe else "",
                _("{time} left to read", time=zeitspanne(offen / slot.lesetempo)) if liest_noch else "",
                _("working for {time}", time=zeitspanne(int(dauer))) if dauer is not None else "",
                _("room for {n} more", n=tausend(max(0, slot.kontext - slot.belegt))) if slot.kontext else ""]

    def slot_zeichnen(self, y, x, breite, name, slot):
        breit = breite >= 70
        self.text(y, x, f"Slot {name}", 0, x + 8)
        if not slot.arbeitet:
            self.zahlen(y, x + 8, _("free, last answer {n} tokens/s", n=f"{slot.zuletzt:.0f}") if slot.zuletzt else
                        _("free"), 0, x + breite)
            return
        platz = 43 if breit else 34         # of these 15 for the context, which very narrow windows go without
        if slot.geschrieben:
            zustand = [_("writes {n}/s", n=f"{slot.schreibtempo:.0f}") if slot.schreibtempo else _("writes"),
                       _("{n} tokens", n=tausend(slot.geschrieben)) if breit else ""]
        else:
            zustand = [_("reads {n} %", n=f"{100 * min(1, slot.gelesen / max(1, slot.eingabe)):.0f}"),
                       f"{tausend(round(slot.lesetempo))}/s" if slot.lesetempo else ""]
        text = passend(zustand, platz - 15, ", ")
        if breite >= 46:
            text = f"{tausend(slot.belegt):>5} / {tausend(slot.kontext)}".ljust(15) + text
        else:
            platz = 19
        self.dicker_balken(y, x + 8, max(3, breite - platz - 9), slot.belegt / (slot.kontext or 1), "llm")
        self.zahlen(y, x + breite - platz, text, 0, x + breite)

    # ------------------------------------------------------------ page

    def llm_plan(self, platz):
        server = list(self.werte.llm.values())
        if not server:
            return [(0, self.leerer_kasten("llm", "LLM", _(
                "No llama-server is running at the moment. As soon as one starts, it appears here.")))], []
        plan = [(0, bauen) for bauen in self._server_kaesten(server, platz)]
        if any(eine.anfragen.liste for eine in server):
            plan.append((2, self.summen_kasten))
        plan.append((3, *(self.kurvenkasten("llm", titel, [
            (_("{n} tokens/s", n=f"{sum(e.summe(tempo) for e in server):.0f}"), 0)],
            Kurve([(self.reihe(reihe), "llm")], "", skala_ab_null)) for titel, tempo, reihe in (
                (_("Writing"), "schreibtempo", "token"), (_("Reading"), "lesetempo", "lesen")))))
        plan.append((1, self.anfragen_kasten))
        return plan, [(curses.KEY_NPAGE, _("PgDn"), _("Scroll"), 4)]

    def _server_kaesten(self, server, platz) -> list:
        """The builders of the boxes with as many details as fit above a few lines of requests, otherwise at least by
        themselves. When there are too many servers even for that, they share the box of the overview."""
        breite = self.mass[1] - 4
        hoehen = [sum(2 + len(self.server_kasten(eine, breite, stufe).zeilen) for eine in server)
                  for stufe in range(3)]
        liste = max(len(eine.anfragen.liste) for eine in server)
        for rest in ((2 + min(6, 1 + liste), 0) if liste else (0,)):
            for stufe, hoehe in enumerate(hoehen):
                if hoehe + rest <= platz + 2:
                    return [functools.partial(self.server_kasten, eine, stufe=stufe) for eine in server]
        if len(server) == 1:
            return [functools.partial(self.server_kasten, server[0])]
        return [lambda breite: self.llm_kasten(breite)._replace(kurven=[])]

    def server_kasten(self, server, breite, stufe=0):
        """The slots as in the overview, only with more values, below them the server itself. With little room without
        the additional values (stufe 1), then without the server too (2)."""
        angaben = self.llm_angaben(server, False)
        titel = self._llm_titel(server.name, angaben, breite)
        zeilen = self.slot_zeilen(server, breite, stufe == 0) if server.slots else []
        if stufe == 2:
            return Kasten(("llm",), titel, angaben, [], zeilen)
        if stufe == 1 and zeilen:
            zeilen.append(None)
        p = self.werte.prozesse.alle.get(server.pid)
        if server.modell:
            zeilen.append(lambda y, x: self.text(y, self.text(y, x, _("Model") + "  ", self.blass), gekuerzt(
                server.modell, breite - len(_("Model")) - 2)))
        if p:
            kontext = max((slot.kontext for slot in server.slots.values()), default=0)
            zeilen += self.raster(breite, max(1, min(4, breite // 38)), [
                (_("Context per slot"), tausend(kontext) if kontext else ""),
                (_("Running for"), dauer_text(max(0, host.uhrzeit() - startzeit_unix(p)))), ("PID", str(p.pid)),
                ("RAM", groesse(p.ram) if p.ram else ""), ("VRAM", groesse(p.vram) if p.vram else ""),
                ("CPU", "" if p.cpu is None else f"{p.cpu:.0f} %"),
                ("GPU", f"{p.gpu:.0f} %" if p.vram and p.gpu_gemessen and p.gpu is not None else "")])
        return Kasten(("llm",), titel, angaben, [], zeilen)

    def summen_kasten(self, breite):
        summe, seit = Counter(), []
        for server in self.werte.llm.values():
            if server.anfragen.liste:
                summe.update(server.anfragen.summe)
                seit.append(server.anfragen.seit)

        def tempo(token, sekunden):
            return _("{n} tokens/s", n=f"{token / sekunden:.0f}") if sekunden >= 1 else ""

        eingabe, anzahl = summe["cache"] + summe["gelesen"], summe["anzahl"]
        dauer = summe["lesezeit"] + summe["schreibzeit"]
        titel = n_("{n} request since {time}", "{n} requests since {time}", anzahl, time=uhrzeit(min(seit)))
        return Kasten(("llm",), _("Total"), [(titel, 0)], [], self.raster(
            breite, max(1, min(4, breite // 38)), [
                (_("Prompts"), f"{tausend(eingabe):>5}", _("tokens")),
                (_("From the cache"), f"{tausend(summe['cache']):>5}",
                 f"{100 * summe['cache'] / max(1, eingabe):.0f} %"),
                (_("Tokens read"), f"{tausend(summe['gelesen']):>5}", tempo(summe["gelesen"], summe["lesezeit"])),
                (_("Tokens written"), f"{tausend(summe['geschrieben']):>5}",
                 tempo(summe["geschrieben"], summe["schreibzeit"])),
                (_("Total time"), dauer_text(dauer)),
                (_("of that reading"), dauer_text(summe["lesezeit"])),
                (_("Per request"), zeitspanne(dauer / max(1, anzahl))),
                (_("MTP hits"), f"{100 * summe['angenommen'] / summe['vorgeschlagen']:.0f} %"
                 if summe["vorgeschlagen"] else "")]))

    def anfragen_kasten(self, breite):
        """The last LLM requests, the newest first. The bar shows how long was spent reading and writing."""
        alle = sorted((a for server in self.werte.llm.values() for a in server.anfragen.liste),
                      key=lambda a: a.zeit, reverse=True)

        def tempo(token, sekunden):
            return f"{tausend(round(token / sekunden))}/s" if sekunden > 0.001 else ""

        # Title, width, text, rank: with little room the highest rank goes first. A time that is not of today starts
        # with the weekday.
        uhr = max(8, len(_("Mon Tue Wed Thu Fri Sat Sun").split()[0]) + 6)
        spalten = [(_("DONE"), uhr, lambda a: uhrzeit(a.zeit), 0), ("SLOT", 4, lambda a: str(a.slot), 6),
                   (_("PROMPT"), 7, lambda a: tausend(a.cache + a.gelesen), 3),
                   ("CACHE", 5, lambda a: f"{100 * a.cache / max(1, a.cache + a.gelesen):.0f} %", 5),
                   (_("NEW"), 7, lambda a: tausend(a.gelesen), 4),
                   (_("RATE"), 7, lambda a: tempo(a.gelesen, a.lesezeit), 4),
                   (_("ANSWER"), 7, lambda a: tausend(a.geschrieben), 0),
                   (_("RATE"), 7, lambda a: tempo(a.geschrieben, a.schreibzeit), 1),
                   ("MTP", 5, lambda a: f"{100 * a.treffer[0] / a.treffer[1]:.0f} %" if a.treffer and a.treffer[1]
                    else "", 7),
                   (_("TOOK"), 9, lambda a: zeitspanne(a.lesezeit + a.schreibzeit), 2)]
        if not any(a.treffer for a in alle):
            spalten = [spalte for spalte in spalten if spalte[0] != "MTP"]
        while len(spalten) > 2 and sum(platz + 1 for _titel, platz, _text, _rang in spalten) - 1 > breite:
            spalten.remove(max(spalten, key=lambda spalte: spalte[3]))
        ende = sum(platz + 1 for _titel, platz, _text, _rang in spalten)
        laenge = breite - ende - 1
        laengste = max((a.lesezeit + a.schreibzeit for a in alle), default=0) or 1
        legende = _("reading"), _("writing")

        def kopf(y, x):
            frei = laenge - 3 - sum(map(len, legende))      # two bars and a blank between the words
            if frei >= 0:
                luft = " " if frei >= 2 else ""
                rechts = self.text(y, x + ende + 1, "━", self.stil("llm", 1))
                rechts = self.text(y, self.text(y, rechts, f"{luft}{legende[0]} ", self.blass), "━", self.stil("llm"))
                self.text(y, rechts, f"{luft}{legende[1]}", self.blass)
            for titel, platz, _text, _rang in spalten:
                x = self.text(y, x, titel.rjust(platz), self.blass) + 1

        def zeile(a):
            def zeichnen(y, x):
                if laenge >= 12:
                    self.balken(y, x + ende + 1, laenge, ((a.lesezeit / laengste, self.stil("llm", 1)),
                                                          (a.schreibzeit / laengste, self.stil("llm"))), False)
                for _titel, platz, text, _rang in spalten:
                    x = self.zahlen(y, x, text(a).rjust(platz)) + 1
            return zeichnen

        stand, laeufe = _("none yet"), [s.anfragen for s in self.werte.llm.values() if s.anfragen.liste]
        if laeufe:
            anzahl, seit = sum(e.summe["anzahl"] for e in laeufe), uhrzeit(min(e.seit for e in laeufe))
            stand = (_("{n} observed since {time}", n=anzahl, time=seit) if any(e.beobachtet for e in laeufe) else
                     _("{n} since {time}", n=anzahl, time=seit))
        return Kasten(("llm",), _("Requests"), [(stand, 0)], [],
                      [kopf] + [zeile(a) for a in alle] if alle else [], "", True)
