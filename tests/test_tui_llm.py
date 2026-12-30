"""The LLM page and box on every machine, in three sizes and both languages, with the guard re-raising."""

from __future__ import annotations

import os
import re
import shutil
import sys
import unittest

from . import fake
from .test_llm import anfrage_zeilen, lege_server, setze_antwort, slot
from .tui import Tui

LINUX = sys.platform.startswith("linux")
MASCHINEN = "intel_nvidia_kraken", "amd_radeon_corsair", "laptop_igpu_dgpu", "server_multi_gpu", "arm_sbc", "vm_bare"
GROESSEN = (80, 24), (120, 40), (250, 70)
DEUTSCH = re.compile(r"[äöüÄÖÜß]|\b(schreibt|liest|lesen|frei|Anfragen?|seit|Summe|Modell|Eingabe|Kontext|Platz|Hilfe|Ende|"
                     r"Speicher|Leistung|nicht|von|je|Bild)\b")
ENGLISCH = re.compile(r"\b(writes?|writing|reads?|reading|free|requests?|since|total|prompts?|context|room|tokens|"
                      r"help|quit|memory|power|cooling|not|of|per|next|page)\b", re.I)


def slots(schritt) -> list:
    """A server that writes one answer and reads the prompt of another"""
    return [slot(0, 7, 1200 + 45 * schritt, 12400, 9800, 2600, 32768),
            slot(1, 8, 0, 14000, 1000, 1500 * schritt, 32768), slot(2), slot(3)]


def protokoll() -> bytes:
    return "".join(anfrage_zeilen(60 * n, n % 4, n, 300 + 170 * n, 0.4 + n / 5, 150 + 90 * n, 3.0 + 1.7 * n, 700 * n,
                                  (60 + n, 90 + n) if n % 3 else None) for n in range(1, 20)).encode()


class Lauf(unittest.TestCase):
    def baue(self, maschine) -> str:
        wurzel = fake.baue(maschine)
        self.addCleanup(fake.loesche, wurzel)
        return wurzel

    def tui(self, wurzel, breite=80, hoehe=24, sprache="en") -> Tui:
        tui = Tui(breite, hoehe, umgebung={"CPUINFO_ROOT": wurzel, "CPUINFO_LANG": sprache, "CPUINFO_STRICT_UI": "1",
                                           "CPUINFO_UI_ERRORS": f"{wurzel}/fake/ui-errors"})
        self.addCleanup(tui.schliessen)
        return tui.start()

    def gut(self, tui, wurzel):
        """Ends the program and looks whether everything went well."""
        tui.tasten(["q"], 0)
        self.assertEqual(tui.ende(), 0, "\n".join(tui.schirm()))
        self.assertNotIn("Traceback", tui.ausgabe, tui.ausgabe[-3000:])
        with open(f"{wurzel}/fake/ui-errors") as datei:
            self.assertEqual(datei.read(), "")

    def pruefe(self, schirm, breite, sprache):
        """Nothing of the other language, nothing outside of its box."""
        bild = "\n".join(schirm)
        fremd = (DEUTSCH if sprache == "en" else ENGLISCH).search(bild)
        self.assertIsNone(fremd, f"{fremd}\n{bild}")
        for zeile in schirm[1:-1]:
            self.assertIn(len(zeile), (0, breite), bild)
            self.assertIn(zeile[-1:], ("", "│", "╮", "╯", "┃"), bild)
        self.assertRegex(schirm[-1], "Q Quit$" if sprache == "en" else "Q Ende$", bild)
        self.assertIn("? Help" if sprache == "en" else "? Hilfe", schirm[-1])
        self.assertLess(len(schirm[-1]), breite)


@unittest.skipUnless(LINUX, "needs a Linux pty")
class AlleMaschinen(Lauf):
    def test_page(self):
        """All machines and languages side by side: together they take no longer than one."""
        laeufe = []
        for maschine in MASCHINEN:
            for sprache in "en", "de":
                wurzel = self.baue(maschine)
                port = 8080 if maschine == "intel_nvidia_kraken" else 9000   # that one has a server of its own
                if port != 8080:
                    lege_server(wurzel, port=port, slots=slots(0), protokoll=protokoll())
                laeufe.append((maschine, sprache, wurzel, port, self.tui(wurzel, *GROESSEN[0], sprache)))
        for maschine, _sprache, _wurzel, _port, tui in laeufe:
            self.assertTrue(tui.warte_auf_bild(), f"{maschine}: no screen\n{tui.ausgabe[-2000:]}")
            tui.tasten(["3"], 0)
        for runde, (breite, hoehe) in enumerate(GROESSEN):
            for *_wer, wurzel, port, tui in laeufe:
                setze_antwort(wurzel, port, slots(runde + 1))
                if runde:
                    tui.groesse(breite, hoehe, 0)
                tui.tasten(["PgDn", "Down", "PgUp", "Home", "End"], 0)
            for _ in range(3):
                for *_wer, tui in laeufe:
                    tui.warte(0.06)
            for maschine, sprache, _wurzel, _port, tui in laeufe:
                with self.subTest(maschine=maschine, sprache=sprache, breite=breite):
                    schirm = tui.schirm()
                    self.pruefe(schirm, breite, sprache)
                    bild = "\n".join(schirm)
                    self.assertRegex(bild, r"│ Slot 0  █+.* / ")
                    self.assertRegex(bild, "(Model|Modell)  ")
                    self.assertIn("PID", bild)
                    if maschine != "intel_nvidia_kraken":
                        self.assertRegex(bild, r"(DONE|FERTIG) SLOT +(PROMPT|EINGABE) CACHE")
                        self.assertRegex(bild, r"\d\d:\d\d +\d +[\d,.]+k? +\d+ % .*/s .* s ")
        for _maschine, _sprache, wurzel, _port, tui in laeufe:
            self.gut(tui, wurzel)


@unittest.skipUnless(LINUX, "needs a Linux pty")
class Verhalten(Lauf):
    MASCHINE = "vm_bare"

    def setUp(self):
        self.wurzel = self.baue(self.MASCHINE)

    def offen(self, breite, hoehe, *tasten, sprache="en"):
        tui = self.tui(self.wurzel, breite, hoehe, sprache)
        self.assertTrue(tui.warte_auf_bild(), tui.ausgabe[-2000:])
        tui.warte(0.5)
        tui.tasten(tasten, 0.1)
        return tui

    def test_overview(self):
        """The box, and in a very wide window the requests beside the processes."""
        self.wurzel = self.baue("amd_radeon_corsair")
        lege_server(self.wurzel, port=9000, slots=slots(0), protokoll=protokoll())
        tui = self.offen(240, 60)
        for _versuch in range(25):          # the answer of the server and its log come after the first picture
            bild = "\n".join(tui.schirm())
            if "Slot 2  free" in bild and "■ Requests" in bild:
                break
            tui.warte(0.2)
        self.assertRegex(bild, "■ LLM qwen3-coder ─")
        self.assertRegex(bild, "■ Requests ─ 19 since ")
        self.assertRegex(bild, r"Slot 2  free")
        self.gut(tui, self.wurzel)

    def test_very_narrow(self):
        lege_server(self.wurzel, port=9000, slots=slots(0))
        tui = self.offen(40, 24, "3")
        bild = "\n".join(tui.schirm())
        self.assertRegex(bild, r"│ Slot 0  █.* writes +│")
        self.assertRegex(bild, r"│ PID +4000 +│")
        self.gut(tui, self.wurzel)

    def test_more_servers_than_lines(self):
        for nummer in range(2):
            lege_server(self.wurzel, 4000 + nummer, 9000 + nummer, slots(0), protokoll(), f"model-{nummer}")
        tui = self.offen(80, 24, "3")
        bild = "\n".join(tui.schirm())
        for nummer in range(2):
            self.assertIn(f"■ LLM model-{nummer} ─", bild)
        self.assertNotIn("PID", bild, "only the slots")
        for nummer in range(2, 6):
            lege_server(self.wurzel, 4000 + nummer, 9000 + nummer, slots(0), None, f"model-{nummer}")
        self.assertTrue(tui.warte_auf("6 servers", 5), "\n".join(tui.schirm()))
        tui.warte(0.3)
        bild = "\n".join(tui.schirm())
        for nummer in range(6):
            self.assertIn(f"│ model-{nummer} ", bild)
        self.gut(tui, self.wurzel)

    def test_server_ends_and_states(self):
        """A server that is still loading, then none any more while its page is open."""
        lege_server(self.wurzel, port=9000, slots=b"HTTP/1.1 503 Service Unavailable\r\n\r\n{}")
        tui = self.offen(80, 24, "3", sprache="de")
        self.assertIn("lädt das Modell", "\n".join(tui.schirm()))
        shutil.rmtree(os.path.join(self.wurzel, "proc", "4000"))
        self.assertTrue(tui.warte_auf("Zurzeit läuft kein llama-server", 6), "\n".join(tui.schirm()))
        self.gut(tui, self.wurzel)


if __name__ == "__main__":
    unittest.main()
