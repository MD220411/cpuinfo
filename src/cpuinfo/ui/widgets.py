"""Menu, text input and question state objects."""
# i18n: done

from __future__ import annotations


class Menue:
    """Selection list above the page. eintraege() returns (text, value). bleibt: stays open after a choice."""

    def __init__(self, titel, eintraege, aktion, stelle=0, bleibt=False):
        self.titel, self.eintraege, self.aktion, self.stelle, self.bleibt = titel, eintraege, aktion, stelle, bleibt
        self.lage = (0, 0, 0)       # first line, number of lines, first visible entry, for the mouse


class Eingabe:
    """Text line at the bottom. 'live' runs at every change, 'fertig' on Enter, 'abbruch' on Esc.

    art: what the text is for ('suche', 'filter', ''); the logic asks this and never the translated title."""

    def __init__(self, titel, text, live=None, fertig=None, abbruch=None, *, art=""):
        self.titel, self.text, self.art = titel, text, art
        self.live, self.fertig, self.abbruch = live, fertig, abbruch


class Frage(Eingabe):
    """Yes/no question in the middle of the screen. bei_ja runs on yes; standard: what Enter means."""

    def __init__(self, text, bei_ja, standard=False):
        super().__init__("", text, art="frage")
        self.bei_ja, self.standard = bei_ja, standard
