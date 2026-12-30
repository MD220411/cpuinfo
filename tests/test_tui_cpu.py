"""The pages and boxes of the CPU and of the power, on every machine, with the guard re-raising."""

from __future__ import annotations

import re
import sys
import unittest

from . import fake
from .tui import Tui

LINUX = sys.platform.startswith("linux")
MASCHINEN = "intel_nvidia_kraken", "amd_radeon_corsair", "laptop_igpu_dgpu", "server_multi_gpu", "arm_sbc", "vm_bare"
GROESSEN = (80, 24), (120, 40), (250, 70)
OHNE_FUEHLER = "vm_bare",
# Words that only one of the languages has. The process list is left out: command lines are in no language.
DEUTSCH = re.compile(r"[äöüÄÖÜß]|\b(Kern|Kerne|Takt|Last|Grenze|Leistung|Verbrauch|Durchschnitt|Schnitt|Sockel|vor|jetzt|"
                     r"Karte|Karten|Treiber|Speicher|Speichers|Lüfter|bremst|schläft|zurzeit|Adresse|eigenständig|Prozesse|"
                     r"Verlauf|insgesamt|seit|kein|keine|Hilfe|Ende|LAST|Nutzer|Zeit|Befehl)\b", re.I)
ENGLISCH = re.compile(r"\b(core|cores|clock|load|limit|power|energy|average|socket|ago|now|card|cards|driver|memory|fan|"
                      r"throttled|throttles|asleep|none|address|dedicated|integrated|processes|history|total|since|no|"
                      r"help|quit|user|time|command)\b", re.I)


def klick(x, y) -> str:
    """Press and release of the left button as xterm reports them."""
    return f"\x1b[<0;{x + 1};{y + 1}M\x1b[<0;{x + 1};{y + 1}m"


class Lauf(unittest.TestCase):
    """Helpers for the page tests, also used by test_tui_gpu."""

    def baue(self, maschine) -> str:
        wurzel = fake.baue(maschine)
        self.addCleanup(fake.loesche, wurzel)
        return wurzel

    def tui(self, wurzel, breite=80, hoehe=24, sprache="en") -> Tui:
        tui = Tui(breite, hoehe, umgebung={"CPUINFO_ROOT": wurzel, "CPUINFO_LANG": sprache, "CPUINFO_STRICT_UI": "1",
                                           "CPUINFO_UI_ERRORS": f"{wurzel}/fake/ui-errors"})
        self.addCleanup(tui.schliessen)
        return tui.start()

    def offen(self, maschine, *tasten, breite=120, hoehe=40, sprache="en"):
        """(tree, terminal) after the first screen and these keys"""
        wurzel = self.baue(maschine)
        tui = self.tui(wurzel, breite, hoehe, sprache)
        self.bereit(tui)
        tui.tasten(tasten)
        return wurzel, tui

    def bereit(self, tui):
        self.assertTrue(tui.warte_auf_bild(), f"no screen:\n{tui.ausgabe[-2000:]}")
        self.warte_bis(tui, r"(Quit|Ende)$", 15)        # the bottom line is drawn last

    @staticmethod
    def ruhe(tui):
        """Reads until the program has drawn everything."""
        gelesen = -1
        while gelesen != len(tui.roh):
            gelesen = len(tui.roh)
            tui.warte(0.04)

    def gut(self, tui, wurzel):
        """Ends the program and looks whether everything went well."""
        tui.tasten(["q"], 0)
        self.assertEqual(tui.ende(), 0, tui.ausgabe[-3000:])
        self.assertNotIn("Traceback", tui.ausgabe, tui.ausgabe[-3000:])
        try:
            with open(f"{wurzel}/fake/ui-errors", encoding="utf-8") as datei:
                self.assertEqual(datei.read(), "")
        except FileNotFoundError:       # written at the first error in some versions, always in others
            pass

    @staticmethod
    def bild(tui) -> str:
        return "\n".join(tui.schirm())

    def warte_bis(self, tui, muster, sekunden=6.0) -> str:
        """The screen as soon as it shows the pattern."""
        for _versuch in range(int(sekunden / 0.1)):
            if re.search(muster, self.bild(tui)):
                break
            tui.warte(0.1)
        self.assertRegex(self.bild(tui), muster)
        return self.bild(tui)

    def stelle(self, tui, text) -> tuple:
        """(column, line) of the first place with this text"""
        for y, zeile in enumerate(tui.schirm()):
            if text in zeile:
                return zeile.index(text), y
        return self.fail(f"{text!r} is not on the screen:\n{self.bild(tui)}")

    def pruefe(self, schirm, breite, sprache):
        """Closed boxes, no guard text, nothing in the other language."""
        bild = "\n".join(schirm)
        for text in "not available on this hardware", "nicht verfügbar", "None", "nan":
            self.assertNotIn(text, bild)
        for zeile in schirm[1:-1]:
            self.assertLessEqual(len(zeile), breite, bild)
            if zeile.startswith(("│", "╭", "╰")):
                self.assertEqual(len(zeile), breite, bild)
                self.assertIn(zeile[-1], "│╮╯┃", bild)
        for titel in re.findall(r"^╭─ (.*?) ─*╮", bild, re.M):
            self.assertNotRegex(titel, r"─ ─|--", bild)
        eigen = re.split(r"\n[│ ] *PID ", bild)[0]
        fremd = (DEUTSCH if sprache == "en" else ENGLISCH).search(eigen)
        self.assertIsNone(fremd, f"{fremd}\n{bild}")
        self.assertRegex(schirm[-1], "Q Quit$" if sprache == "en" else "Q Ende$", bild)

    def alle_maschinen(self, seite, tasten, pruefung):
        """The page on all machines, in both languages and three sizes. Side by side they take no longer than one.
        pruefung(machine, language, width, lines)"""
        laeufe = [(maschine, sprache, wurzel, self.tui(wurzel, *GROESSEN[0], sprache))
                  for maschine in MASCHINEN for sprache in ("en", "de") for wurzel in [self.baue(maschine)]]
        for *_wer, tui in laeufe:
            self.bereit(tui)
            tui.tasten([seite], 0)
        for runde, (breite, hoehe) in enumerate(GROESSEN):
            for *_wer, tui in laeufe:
                if runde:
                    tui.groesse(breite, hoehe, 0)
            for taste in tasten:
                for *_wer, tui in laeufe:
                    tui.tasten([taste], 0.005)
            for maschine, sprache, _wurzel, tui in laeufe:
                with self.subTest(maschine=maschine, sprache=sprache, breite=breite):
                    self.ruhe(tui)
                    schirm = tui.schirm()
                    pruefung(maschine, sprache, breite, schirm)
        for *_wer, tui in laeufe:
            tui.tasten(["q"], 0)
        for maschine, _sprache, wurzel, tui in laeufe:
            with self.subTest(maschine=maschine):
                self.gut(tui, wurzel)
                self.assertEqual(fake.schreibfolge(wurzel), [])
                self.assertLessEqual({art for art, *_rest in fake.aktionen(wurzel)}, {"lade_bibliothek", "verbinde"})


@unittest.skipUnless(LINUX, "needs a Linux pty")
class AlleMaschinen(Lauf):
    def test_core_page(self):
        def pruefung(maschine, sprache, breite, schirm):
            self.pruefe(schirm, breite, sprache)
            bild = "\n".join(schirm)
            self.assertNotRegex(bild, r"--\s*°", "a sensor that does not exist gets no column")
            self.assertRegex(bild, r"│ +(P0|C0|K0|E0) ")
            kopf = next(zeile for zeile in schirm if "Threads" in zeile)
            je_kern = maschine in ("intel_nvidia_kraken", "laptop_igpu_dgpu", "server_multi_gpu")
            self.assertEqual("Temperatur" in kopf, je_kern, bild)
            hinweis = "No CPU temperature sensor (virtual machine)" if sprache == "en" else \
                "Kein CPU-Temperatursensor (virtuelle Maschine)"
            self.assertEqual(hinweis in bild, maschine in OHNE_FUEHLER, bild)
            if maschine in OHNE_FUEHLER:
                self.assertNotRegex(bild, "°C|CPU temperature ─|CPU-Temperatur ─")
        self.alle_maschinen("1", ["Down", "PgDn", "End", "PgUp", "Up", "Home"], pruefung)

    def test_power_page(self):
        def pruefung(maschine, sprache, breite, schirm):
            bild = "\n".join(schirm)
            if maschine in ("arm_sbc", "vm_bare"):      # nothing measures power there
                self.assertNotRegex(schirm[0], "4 (Power|Leistung)")
                return
            self.pruefe(schirm, breite, sprache)
            self.assertRegex(bild, r"╭─ ■+ (Power|Leistung) ")
            karten = {"laptop_igpu_dgpu": ["GPU0 RTX 3050 Laptop GPU", "GPU1 Iris Xe"], "server_multi_gpu": [
                "GPU0 RTX A6000 #1", "GPU1 RTX A6000 #2", "GPU2 Tesla V100-PCIE-32GB", "GPU3 RTX A5000"]}
            for name in karten.get(maschine, ["GPU "]):
                if maschine != "laptop_igpu_dgpu" or name.startswith("GPU0"):
                    self.assertIn(f"│ {name}", bild)
        self.alle_maschinen("4", ["<", ">"], pruefung)


@unittest.skipUnless(LINUX, "needs a Linux pty")
class Kerne(Lauf):
    """Keys and clicks. The load is simulated in a fixture: it is noted in actions.log and nothing runs."""

    @staticmethod
    def gestartet(wurzel) -> list:
        return [int(thread) for art, *rest in fake.aktionen(wurzel) if art == "last_start" for thread in rest]

    def unter_last(self, tui) -> list:
        """Names of the cores that the page marks"""
        return re.findall(r"^│ +(\w+) .* LOAD +[│┃]", self.bild(tui), re.M)

    def test_keys(self):
        wurzel, tui = self.offen("intel_nvidia_kraken", "1", "Down", "Down", "Space")
        self.assertEqual(self.unter_last(tui), ["P2"])
        self.assertEqual(self.gestartet(wurzel), [4, 5])
        tui.tasten(["Space"])
        self.assertEqual(self.unter_last(tui), [])
        tui.tasten(["+", "+"])
        self.assertEqual(self.unter_last(tui), ["P0", "P1"])
        tui.tasten(["-"])
        self.assertEqual(self.unter_last(tui), ["P0"])
        tui.tasten(["-", "l"])
        self.assertEqual(self.unter_last(tui), [], "the first L only asks")
        self.assertIn("Press L again", self.bild(tui))
        tui.tasten(["l"])
        self.assertEqual(len(self.unter_last(tui)), 12)
        tui.tasten(["l"])
        self.assertEqual(self.unter_last(tui), [])
        tui.tasten(["Up", "Up", "Up", "Space"])        # beyond the first core comes the last one
        self.assertEqual(self.unter_last(tui), ["E3"])
        self.gut(tui, wurzel)

    def test_clicks(self):
        """The first click selects a core, the second one loads it, the third one stops that."""
        wurzel, tui = self.offen("intel_nvidia_kraken", "1")
        for erwartet in [], ["P3"], []:
            x, y = self.stelle(tui, " P3 ")         # the line about the running load moves the list down by one
            tui.tasten([klick(x + 6, y)])
            self.assertEqual(self.unter_last(tui), erwartet)
        self.assertEqual(self.gestartet(wurzel), [6, 7])
        self.gut(tui, wurzel)

    def test_a_long_list_follows_the_selection(self):
        wurzel, tui = self.offen("server_multi_gpu", "1", breite=80, hoehe=24)
        self.assertIn(" C0 ", self.bild(tui))
        self.assertIn("Socket 0 ─ ", self.bild(tui))
        tui.tasten(["End"])
        self.assertIn(" C31 ", self.bild(tui))
        self.assertNotIn(" C0 ", self.bild(tui))
        tui.tasten(["Space"])
        self.assertEqual(self.unter_last(tui), ["C31"])
        tui.tasten(["Space", "PgUp", "PgUp", "PgUp"])
        self.assertRegex(self.bild(tui), r"│ +Socket 0 ─ [\s\S]* C0 ")
        self.gut(tui, wurzel)

    def test_no_sensor_no_load_without_a_question(self):
        wurzel, tui = self.offen("vm_bare", "1", "Space")
        self.assertIn("without thermal", self.bild(tui))
        tui.tasten(["n"])
        self.assertEqual(self.gestartet(wurzel), [])
        tui.tasten(["Space", "y"])
        self.assertEqual(self.unter_last(tui), ["C0"])
        tui.tasten(["Space"])
        self.assertEqual(self.unter_last(tui), [])
        self.gut(tui, wurzel)


@unittest.skipUnless(LINUX, "needs a Linux pty")
class Uebersicht(Lauf):
    def test_no_sensor(self):
        """No empty places where other machines show a temperature."""
        for sprache, text in ("en", "no temperature sensor"), ("de", "kein Temperatursensor"):
            with self.subTest(sprache=sprache):
                wurzel, tui = self.offen("vm_bare", breite=80, hoehe=24, sprache=sprache)
                bild = self.bild(tui)
                self.assertRegex(bild, rf"■ CPU QEMU Virtual \S+ \S+ ─ \d+ % ─ {text} ─")
                self.assertNotRegex(bild, r"--\s*°")
                self.gut(tui, wurzel)

    def test_a_sensor_for_the_whole_cpu(self):
        """One temperature, or one per cluster, but none per core."""
        for maschine, muster in ("amd_radeon_corsair", r"CPU Ryzen 7 5800X ─ .* ─ CCD1 \d+ °C"), \
                                ("arm_sbc", r"CPU Radxa ROCK 5B ─ .* ─ (soc \d+ °C|4 sensors \d+-\d+ °C)"):
            with self.subTest(maschine=maschine):
                wurzel, tui = self.offen(maschine, breite=80, hoehe=24)
                self.assertRegex(self.bild(tui), muster)
                self.assertNotRegex(self.bild(tui), r"--\s*°")
                self.gut(tui, wurzel)

    def test_many_cores(self):
        """A small bar per core, by socket, instead of a list that fills the window."""
        wurzel, tui = self.offen("server_multi_gpu", breite=80, hoehe=24)
        bild = self.bild(tui)
        self.assertRegex(bild, r"\n Socket 0 .* \d+ % +54 °C\n")
        self.assertRegex(bild, r"\n Socket 1 .* \d+ % +61 °C\n")
        self.assertIn("PID", bild)
        self.gut(tui, wurzel)

    def test_cards_have_their_names_in_the_power_box(self):
        wurzel, tui = self.offen("server_multi_gpu", breite=200, hoehe=60)
        for name in "GPU0 RTX A6000 #1", "GPU1 RTX A6000 #2", "GPU2 Tesla V100-PCIE-32GB", "GPU3 RTX A5000":
            self.assertRegex(self.bild(tui), rf"│ {name} +[━╾]")
        self.gut(tui, wurzel)


if __name__ == "__main__":
    unittest.main()
