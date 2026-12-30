"""Reports of the terminal (focus, late replies about the background) are never taken for typed keys."""

from __future__ import annotations

import sys
import unittest

from . import fake
from .tui import Tui

LINUX = sys.platform.startswith("linux")
OSC_ANTWORT = "\x1b]11;rgb:1e1e/1e1e/2e2e\x1b\\"
DA1_ANTWORT = "\x1b[?62;22c"


class Fenster:
    """get_wch() from a list. A number is a pause in ms before what follows; an int above 255 is a key code."""

    def __init__(self, *folge):
        self.folge, self.zeit, self.warten = [], 0.0, 0
        for teil in folge:
            self.folge += list(teil) if isinstance(teil, str) else [teil]

    def timeout(self, ms):
        self.warten = ms

    def get_wch(self):
        import curses
        rest = self.warten
        while self.folge and isinstance(self.folge[0], float):
            if self.folge[0] > rest:
                self.folge[0] -= rest
                self.zeit += rest / 1000
                raise curses.error("no input")
            rest -= self.folge[0]
            self.zeit += self.folge.pop(0) / 1000
        if not self.folge:
            self.zeit += rest / 1000
            raise curses.error("no input")
        return self.folge.pop(0)


@unittest.skipUnless(LINUX, "needs curses")
class Lesen(unittest.TestCase):
    def setUp(self):
        import curses
        from unittest import mock
        from cpuinfo.ui import tasten_leser
        self.m = tasten_leser
        # ungetch and keyname need a started screen
        namen = {600: b"kxIN", 601: b"kxOUT", curses.KEY_UP: b"KEY_UP"}
        for name, ersatz in (("unget_wch", lambda z: self.fenster.folge.insert(0, z)),
                             ("ungetch", lambda z: self.fenster.folge.insert(0, z)),
                             ("keyname", lambda taste: namen.get(taste, b"?"))):
            flicken = mock.patch.object(curses, name, ersatz)
            flicken.start()
            self.addCleanup(flicken.stop)

    def lies(self, *folge, geduld=None):
        """Everything that lies() returns for the input, without the None in between."""
        self.fenster = Fenster(*folge)
        leser = self.m.TastenLeser(self.fenster, uhr=lambda: self.fenster.zeit)
        if geduld:
            leser.erwarte_antwort(geduld)
        ergebnis = []
        for _ in range(500):
            taste = leser.lies(1000)
            if taste is not None:
                ergebnis.append(taste)
            elif not self.fenster.folge:
                return ergebnis
        self.fail("lies() does not get to the end")

    def test_plain_keys(self):
        self.assertEqual(self.lies("aä1", 259, "\n"), ["a", "ä", "1", 259, "\n"])

    def test_lone_esc(self):
        self.assertEqual(self.lies("\x1b"), ["\x1b"])
        self.assertEqual(self.lies("\x1b", 150.0, "q"), ["\x1b", "q"])
        self.assertLess(self.fenster.zeit, 3)

    def test_alt_key_is_esc_and_the_key(self):
        self.assertEqual(self.lies("\x1bx"), ["\x1b", "x"])
        self.assertEqual(self.lies("\x1b\x1b"), ["\x1b", "\x1b"])

    def test_focus_reports(self):
        ein, aus = self.m.FOKUS_EIN, self.m.FOKUS_AUS
        self.assertEqual(self.lies("\x1b[I"), [ein])
        self.assertEqual(self.lies("\x1b[Oa\x1b[I"), [aus, "a", ein])
        self.assertEqual(self.lies("\x1b", 40.0, "[", 10.0, "O"), [aus], "split across writes")
        self.assertEqual(self.lies(600, 601), [ein, aus], "ncurses 6.5 names them itself")

    def test_unknown_sequences_are_dropped(self):
        self.assertEqual(self.lies("\x1b[1;5Pa"), ["a"])
        self.assertEqual(self.lies("\x1bOSa"), ["a"])
        self.assertEqual(self.lies("\x1b[200~a"), ["a"])

    def test_incomplete_sequence_is_not_replayed(self):
        self.assertEqual(self.lies("\x1b[1;", 500.0, "b"), ["b"])

    def test_real_key_inside_a_sequence_survives(self):
        self.assertEqual(self.lies("\x1b[1", 259, "b"), [259, "b"])

    def test_late_background_reply(self):
        self.assertEqual(self.lies(OSC_ANTWORT + DA1_ANTWORT + "s"), ["s"])
        self.assertEqual(self.lies(OSC_ANTWORT.replace("\x1b\\", "\x07") + "s"), ["s"])

    def test_late_reply_in_pieces(self):
        """A slow line delivers the reply in parts; while one is expected the pauses may be longer."""
        self.assertEqual(self.lies("\x1b", 150.0, "]11;rgb:1e1e/", 150.0, "1e1e/2e2e\x1b", 150.0, "\\", "s", geduld=2.0),
                         ["s"])

    def test_endless_string_ends(self):
        """A string without an end takes neither the whole input nor much time."""
        ergebnis = self.lies("\x1b]" + "x" * 300 + "q")
        self.assertEqual(ergebnis[-1], "q")
        self.assertLess(len(ergebnis), 60)


@unittest.skipUnless(LINUX, "needs a Linux pty")
class ImProgramm(unittest.TestCase):
    """The same through the real terminal layer: filter, sort order and actions.log stay as they were."""

    def setUp(self):
        self.wurzel = fake.baue("arm_sbc")
        self.addCleanup(fake.loesche, self.wurzel)

    def test_reports_change_nothing(self):
        with Tui(120, 40, umgebung={"CPUINFO_ROOT": self.wurzel, "CPUINFO_LANG": "en"}) as tui:
            self.assertTrue(tui.warte_auf_bild(), tui.ausgabe[-2000:])
            tui.warte(0.5)
            tui.tasten(["/", "d", "Enter"], 0.1)
            vorher = [z for z in tui.schirm() if "dbus" in z or "systemd" in z]
            self.assertTrue(vorher)
            for teile in (["\x1b[O"], ["\x1b[I"], ["\x1b", "[O"], ["\x1b[", "I"], [OSC_ANTWORT + DA1_ANTWORT],
                          [OSC_ANTWORT[:9], OSC_ANTWORT[9:] + DA1_ANTWORT]):
                for teil in teile:
                    tui.sende(teil)
                    tui.warte(0.01)
                tui.warte(0.15)
            nachher = [z for z in tui.schirm() if "dbus" in z or "systemd" in z]
            self.assertEqual(tui.tasten(["q"]) or tui.ende(), 0, tui.ausgabe[-2000:])
        self.assertEqual([z.split()[0] for z in nachher], [z.split()[0] for z in vorher], "same processes, same order")
        arten = {aktion[0] for aktion in fake.aktionen(self.wurzel)}
        self.assertLessEqual(arten, {"lade_bibliothek", "verbinde"})


if __name__ == "__main__":
    unittest.main()
