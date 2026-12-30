"""Mixin Anordnung: layout of the overview boxes, and drawing of a single box."""
# i18n: done

from __future__ import annotations

import functools

from ..i18n import _, n_
from .theme import Kasten

DIREKT = {"kern": "1", "gpu": "2", "llm": "3", "kanal": "5"}    # click target of a box -> digit in its corner
PROZESSZEILEN = 12      # a small window gives up details until that many lines remain for the processes
WENIGSTENS = 7          # and whole boxes until these remain


class Anordnung:
    """Layout of the overview boxes, and drawing of a single box."""

    # ------------------------------------------------------------ building, guarded

    def bauen(self, thema, titel, bauer, breite) -> Kasten:
        """The box of a builder, or one that says why there is none."""
        kasten = self.sicher(thema, titel, bauer, breite)
        return kasten(breite) if callable(kasten) else kasten

    def zeile_zeichnen(self, zeile, y, x) -> None:
        """One row of a box; None stays empty."""
        if zeile is not None and callable(self.sicher("", "", zeile, y, x)):
            self.text(y, x, _("not available on this hardware"), self.blass)

    def _hauptkaesten(self, eng, anzahl) -> list:
        """[(width it needs, function(width) -> Kasten)]: CPU, the first graphics cards, LLM"""
        w = self.werte
        liste = [(54, functools.partial(self.bauen, "cpu", "CPU", self.cpu_kasten))]
        for nummer, g in enumerate(w.gpus[:anzahl], 1):
            bauen = functools.partial(self.bauen, "gpu", self.gpu_titel(g),
                                      lambda breite, g=g: self.gpu_kasten(g, breite, eng))
            if nummer == anzahl < len(w.gpus):
                bauen = functools.partial(self._mit_rest, bauen, len(w.gpus) - anzahl)
            liste.append((54, bauen))
        if w.llm:
            liste.append((72, functools.partial(self.bauen, "llm", "LLM", self.llm_kasten)))
        return liste

    def _mit_rest(self, bauen, weitere, breite) -> Kasten:
        """The last graphics card that has a box says how many follow."""
        kasten = bauen(breite)
        return kasten._replace(angaben=[(_("+{n} more", n=weitere), self.blass), *kasten.angaben])

    def _nebenkaesten(self) -> list:
        """Power, cooling and memory, as far as they have something to say. Whether a box is empty is known from its last
        frame; only the empty ones are built to look again, once per measurement."""
        fertig = []
        for name, thema, titel, bauer in (("leistung", "cpu", _("Power"), self.leistung_kasten),
                                          ("kuehlung", "kühlung", _("Cooling"), self.kuehlung_kasten),
                                          ("speicher", "speicher", _("Memory"), self.speicher_kasten)):
            bauen = functools.partial(self.bauen, thema, titel, bauer)
            if self._leer.get(name, -1) != self.werte.stand:
                if name in self._leer or name not in self._gesehen:
                    self._gesehen.add(name)
                    if bauen(36).zeilen:
                        self._leer.pop(name, None)
                    else:
                        self._leer[name] = self.werte.stand
            if name not in self._leer:
                fertig.append((36, functools.partial(self._nebenkasten, name, bauen)))
        return fertig

    def _nebenkasten(self, name, bauen, breite) -> Kasten:
        kasten = bauen(breite)
        if not kasten.zeilen:
            self._leer[name] = self.werte.stand
        return kasten

    def layout_neu(self) -> None:
        """Forgets what earlier frames found out about the boxes."""
        self._leer, self._gesehen = {}, set()   # name -> tick at which it was empty; names that were built once
        self._weite_stufe, self._enge_stufe = (None, 0), (None, 0)

    # ------------------------------------------------------------ wide windows

    def _stufen(self) -> list:
        """(short GPU boxes, number of GPU boxes), from everything to the least"""
        anzahl = len(self.werte.gpus)
        stufen = [(False, anzahl)]
        if anzahl > 1:
            stufen.append((True, anzahl))
        while anzahl > 2:
            anzahl = max(2, anzahl // 2)
            stufen.append((True, anzahl))
        return stufen

    def anordnen(self, y, hoehe, breite):
        """Puts the boxes into rows and makes the curves so high that enough room remains for the processes.
        Returns per row (boxes with position, height), nothing for a window that is too small."""
        stufen = self._stufen()
        merkmal = y, hoehe, breite, len(stufen), sum(len(s.slots) for s in self.werte.llm.values()), tuple(self._leer)
        beginn = self._weite_stufe[1] if self._weite_stufe[0] == merkmal else 0
        for stufe in range(beginn, len(stufen)):
            fertig = self._verteilen(*stufen[stufe], y, hoehe, breite)
            if fertig:
                self._weite_stufe = merkmal, stufe
                return fertig
        self._weite_stufe = merkmal, len(stufen)    # not worth another try before something changes
        return []

    def _verteilen(self, eng, anzahl, y, hoehe, breite):
        reihen = []
        for gruppe in self._hauptkaesten(eng, anzahl), self._nebenkaesten():
            reihen.append([])
            for mindestens, bauen in gruppe:
                if reihen[-1] and sum(m for m, _bauen in reihen[-1]) + mindestens > breite:
                    reihen.append([])
                reihen[-1].append((mindestens, bauen))
        fertig = []
        for reihe in filter(None, reihen):
            gleich = all(m <= breite // len(reihe) for m, _bauen in reihe)
            frei = breite - (0 if gleich else sum(m for m, _bauen in reihe))
            x, kaesten = 0, []
            for nummer, (_mindestens, bauen) in enumerate(reihe, 1):
                bis = round(nummer * frei / len(reihe)) + (0 if gleich else sum(m for m, _b in reihe[:nummer]))
                kaesten.append((bauen(bis - x - 4), x, bis - x))
                x = bis
            fertig.append(kaesten)
        platz = hoehe - 1 - y - max(13, hoehe * 2 // 5)
        for kurven in (9, 8, 7, 6, 5, 4, 3, 0):
            hoehen = []
            for nummer, kaesten in enumerate(fertig):
                hoch = kurven if nummer == 0 else kurven * 2 // 3 if nummer < len(fertig) - 1 else (kurven + 1) // 2
                hoehen.append(2 + max(len(k.zeilen) + (hoch + self.luft(k, hoch) if k.kurven else 0)
                                      for k, _x, _breite in kaesten))
            if sum(hoehen) <= platz:
                return list(zip(fertig, hoehen))
        return []

    # ------------------------------------------------------------ one box

    @staticmethod
    def luft(kasten, kurvenhoehe):
        """Empty lines below the curves. The thick bars of the LLM slots must not stick to them."""
        return int(kurvenhoehe > 4 or kurvenhoehe > 0 and "llm" in kasten.themen)

    @staticmethod
    def ziffer(kasten) -> str:
        """The digit that opens the page of this box"""
        if isinstance(kasten.taste, tuple):
            return DIREKT.get(kasten.taste[0], "")
        return kasten.taste if isinstance(kasten.taste, str) else ""

    def titel_zeichnen(self, kasten, y, x, bis):
        """Title in a finished line, to its right the digit that opens the box. Returns the free part of the line."""
        ziffer = self.ziffer(kasten)
        laenge = len(kasten.themen) + len(kasten.titel) + 3 + sum(len(text) + 3 for text, _s in kasten.angaben if text)
        if ziffer and not bis - 3 < x + laenge <= bis:      # a digit should not push out a value
            bis -= 3
            self.text(y, bis, f" {ziffer} ", self.blass)
        return self.titelzeile(y, x, bis, kasten), bis

    def kasten_zeichnen(self, kasten, y, x, breite, hoehe, achse=False):
        """Frame with a title, the rows at the bottom. Curves fill the room above them."""
        if kasten.taste:
            self.felder.append((y, x, hoehe, breite, kasten.taste))
        self.rahmen(y, x, breite, hoehe)
        ende, bis = self.titel_zeichnen(kasten, y, x + 2, x + breite - 2)
        zeilen = self.rollen(kasten, y, x + breite - 1, hoehe - 2)
        frei = hoehe - 2 - len(zeilen)
        luft = max(int(achse), self.luft(kasten, frei - 1)) if zeilen or achse else 0
        hoch = frei - luft
        if hoch < 2:
            self.sicher("", "", self.kleine_kurve, y, ende, bis, kasten)
        y, x, breite = y + 1, x + 2, breite - 4
        if kasten.kurven and hoch >= 2:
            zweite = round(hoch * 0.4) if len(kasten.kurven) > 1 and hoch > 4 else 0
            self.sicher("", "", self.kurve_zeichnen, y, x, hoch - zweite, breite, kasten.kurven[0])
            if zweite:
                self.sicher("", "", self.kurve_zeichnen, y + hoch - zweite, x, zweite, breite, kasten.kurven[1])
            if luft and (achse or self.stufe > 1):
                self.achse_zeichnen(y + hoch, x, breite)
            y += frei
        for nummer, zeile in enumerate(zeilen):
            self.zeile_zeichnen(zeile, y + nummer, x)

    def rollen(self, kasten, y, rand, platz):
        """The rows that fit. In lists the right edge shows which part can be seen."""
        zeilen, platz = kasten.zeilen, max(0, platz)
        if not kasten.liste or len(zeilen) <= platz or platz < 2:
            return zeilen[:platz]
        self.blick = max(0, min(self.blick, len(zeilen) - platz))
        self.rollbalken(y + 2, rand, platz - 1, len(zeilen) - 1, self.blick)
        return zeilen[:1] + zeilen[1 + self.blick:self.blick + platz]

    def rollbalken(self, y, x, platz, anzahl, oben):
        if platz < 1 or anzahl <= platz:
            return
        laenge = max(1, platz * platz // anzahl)
        beginn = round(oben / (anzahl - platz) * (platz - laenge))
        for nummer in range(beginn, beginn + laenge):
            self.text(y + nummer, x, "┃", self.blass)

    # ------------------------------------------------------------ small windows

    def _enge_kaesten(self, stufe, innen) -> list:
        """[(what to give up first, Kasten)] for a level of detail from 0 to 2"""
        w = self.werte
        kaesten = [(0, self.bauen("cpu", "CPU", self.cpu_kasten, innen))]
        for nummer, g in enumerate(w.gpus):
            kaesten.append((3 + nummer if nummer else 1, self.bauen(
                "gpu", self.gpu_titel(g), lambda breite, g=g: self.gpu_kasten(g, breite, stufe > 0), innen)))
        if w.llm:
            kaesten.append((1, self.bauen("llm", "LLM", lambda breite: self.llm_kasten(breite, stufe == 2), innen)))
        neben = (("cpu", _("Power"), self.leistung_kasten), ("kühlung", _("Cooling"), self.kuehlung_kasten))
        kaesten += [(3, kasten) for kasten in (self.bauen(*teile, innen) for teile in neben[:2 - stufe])
                    if kasten.zeilen]
        kaesten.append((2, self.bauen("speicher", _("Memory"),
                                      lambda breite: self.speicher_kasten(breite, stufe > 0), innen)))
        return kaesten

    def kompakt_zeichnen(self, y, hoehe, breite):
        """For small windows: lines instead of frames, and only so much that enough lines remain for the processes.
        Returns the next free line."""
        def rest():
            return hoehe - 1 - y - sum(1 + len(k.zeilen) for _rang, k in kaesten)

        w, innen = self.werte, breite - 2
        merkmal = y, hoehe, breite, len(w.gpus), sum(len(s.slots) for s in w.llm.values())
        for stufe in range(self._enge_stufe[1] if self._enge_stufe[0] == merkmal else 0, 3):
            kaesten = self._enge_kaesten(stufe, innen)
            if rest() >= PROZESSZEILEN:
                break
        self._enge_stufe = merkmal, stufe
        karten = 0
        while rest() < WENIGSTENS and len(kaesten) > 1:     # more cards than lines
            weg = max(kaesten, key=lambda eintrag: eintrag[0])
            kaesten = [eintrag for eintrag in kaesten if eintrag is not weg]
            karten += len(w.gpus) > 1 and "gpu" in weg[1].themen
        if rest() < WENIGSTENS:         # one box with more cores than lines: its title still says the most important
            _rang, kasten = kaesten[0]
            kaesten = [(0, kasten._replace(zeilen=kasten.zeilen[:max(0, len(kasten.zeilen) + rest() - WENIGSTENS)]))]
        for _rang, kasten in kaesten:
            self.felder.append((y, 0, 1 + len(kasten.zeilen), breite, kasten.taste))
            self.text(y, 0, "─" * breite, self.linie)
            self.sicher("", "", self.kleine_kurve, y, *self.titel_zeichnen(kasten, y, 1, breite - 1), kasten)
            for nummer, zeile in enumerate(kasten.zeilen, 1):
                self.zeile_zeichnen(zeile, y + nummer, 1)
            y += 1 + len(kasten.zeilen)
        if karten:
            self.felder.append((y, 0, 1, breite, "2"))
            text = (n_("{n} graphics card", "{n} graphics cards", karten) if karten == len(w.gpus) else
                    n_("{n} more graphics card", "{n} more graphics cards", karten))
            self.text(y, 1, text, self.blass)
            self.text(y, breite - 3, "2", self.blass)
            y += 1
        return y
