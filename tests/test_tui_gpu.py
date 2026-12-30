"""The page and the boxes of the graphics cards on every machine, with the guard re-raising."""

from __future__ import annotations

import re
import sys
import unittest

from . import fake
from .test_tui_cpu import Lauf, klick

LINUX = sys.platform.startswith("linux")
# machine -> names of its cards; vm_bare is checked for its own text
KARTEN = {
    "intel_nvidia_kraken": ["GPU RTX 3060"], "amd_radeon_corsair": ["GPU Radeon RX 6800 XT"],
    "laptop_igpu_dgpu": ["GPU0 RTX 3050 Laptop GPU", "GPU1 Iris Xe"], "arm_sbc": ["GPU Mali (RK3588)"],
    "server_multi_gpu": ["GPU0 RTX A6000 #1", "GPU1 RTX A6000 #2", "GPU2 Tesla V100-PCIE-32GB", "GPU3 RTX A5000"],
    "vm_bare": [],
}
SCHLAFEND = "sys/devices/pci0000:00/0000:00:06.0/0000:01:00.0"


@unittest.skipUnless(LINUX, "needs a Linux pty")
class AlleMaschinen(Lauf):
    def test_page(self):
        def pruefung(maschine, sprache, breite, schirm):
            self.pruefe(schirm, breite, sprache)
            bild = "\n".join(schirm)
            for name in KARTEN[maschine]:
                self.assertIn(name, bild)
            for name in "Clock", "Takt", "VRAM clock", "VRAM-Takt", "Fan", "Lüfter", "Driver", "Treiber":
                self.assertNotRegex(bild, rf"[│ ] {name} *(│|  +[A-Z][a-z]+ )", "a name without its value")
        self.alle_maschinen("2", ["Right", "Left"], pruefung)


@unittest.skipUnless(LINUX, "needs a Linux pty")
class Auswahl(Lauf):
    def gewaehlt(self, tui) -> str:
        """The card that the page describes: the title of its second box"""
        titel = re.findall(r"^╭─ ■ (GPU\d .*?) ─ ", self.bild(tui), re.M)
        self.assertTrue(titel, self.bild(tui))
        return titel[0]

    def test_keys(self):
        """Right and left walk through the cards, and all of the page follows."""
        namen = KARTEN["server_multi_gpu"]
        wurzel, tui = self.offen("server_multi_gpu", "2", breite=200, hoehe=60)
        for name in namen + namen[:1]:
            bild = self.bild(tui)
            self.assertEqual(self.gewaehlt(tui), name)
            kurz, _leer, rest = name.partition(" ")
            self.assertIn(f"▸{kurz} {rest}", bild)
            for titel in f"{kurz} load ─ {rest} ─", f"{kurz} temperature ─ {rest} ─", f"Processes on {name} ─":
                self.assertIn(titel, bild)
            tui.tasten(["Right"])
        tui.tasten(["Left", "Left"])
        self.assertEqual(self.gewaehlt(tui), namen[3])
        self.gut(tui, wurzel)

    def test_each_card_has_its_own_processes(self):
        wurzel, tui = self.offen("server_multi_gpu", "2", breite=200, hoehe=60)
        gesehen = []
        for _karte in range(4):
            unten = self.bild(tui).split("Processes on ")[1]
            gesehen.append(re.findall(r"^│ +(\d+) ", unten, re.M))
            tui.tasten(["Right"])
        self.assertEqual([len(pids) for pids in gesehen], [1, 1, 1, 1])
        self.assertEqual(len({pids[0] for pids in gesehen}), 4)
        tui.tasten(["4"])           # the power page names the card of each process
        self.assertRegex(self.bild(tui), r"PID USER +WATT +CPU% +GPU +GPU%")
        self.gut(tui, wurzel)

    def test_clicks(self):
        """A box of the overview opens the page of that very card; the list on the page selects one as well."""
        wurzel, tui = self.offen("server_multi_gpu", breite=200, hoehe=60)
        tui.tasten([klick(*self.stelle(tui, "GPU2 Tesla"))])
        self.assertEqual(self.gewaehlt(tui), KARTEN["server_multi_gpu"][2])
        tui.tasten([klick(*self.stelle(tui, "GPU1 RTX A6000 #2"))])
        self.assertEqual(self.gewaehlt(tui), KARTEN["server_multi_gpu"][1])
        self.gut(tui, wurzel)


@unittest.skipUnless(LINUX, "needs a Linux pty")
class Schlaf(Lauf):
    def test_a_sleeping_card_stays_asleep(self):
        """Neither its box nor its page nor the power page asks the driver, which would wake it."""
        wurzel, tui = self.offen("laptop_igpu_dgpu")
        self.assertIn("GPU0 RTX 3050 Laptop GPU ─ asleep ─", self.bild(tui))
        tui.tasten(["2"])
        self.assertIn("▸GPU1 Iris Xe", self.bild(tui), "the page starts with a card that has something to tell")
        tui.tasten(["Left"])
        bild = self.bild(tui)
        self.assertRegex(bild, "▸GPU0 RTX 3050 Laptop GPU +asleep")
        self.assertIn("cpuinfo lets it sleep", bild)
        self.assertNotIn("GPU0 load", bild)
        tui.tasten(["4"])
        self.assertRegex(self.bild(tui), "GPU0 RTX 3050 Laptop GPU +asleep")
        tui.warte(1.2)
        self.gut(tui, wurzel)
        self.assertEqual(fake.aktionen(wurzel), [], "not even the library of the driver was loaded")

    def test_values_come_when_it_wakes_up(self):
        wurzel, tui = self.offen("laptop_igpu_dgpu", "2", "Left")
        self.assertIn("asleep", self.bild(tui))
        with open(f"{wurzel}/{SCHLAFEND}/power/runtime_status", "w", encoding="utf-8") as datei:
            datei.write("active\n")
        bild = self.warte_bis(tui, r"■ GPU0 RTX 3050 Laptop GPU ─ \d+ % ─ \d+ °C", 12)
        self.assertNotIn("asleep", bild)
        self.gut(tui, wurzel)


@unittest.skipUnless(LINUX, "needs a Linux pty")
class Teilwerte(Lauf):
    """Cards that tell only some of the values"""

    def test_shared_memory(self):
        wurzel, tui = self.offen("laptop_igpu_dgpu", "2", breite=120)
        self.assertRegex(self.bild(tui), r"Memory +504M +of the system RAM")
        self.assertNotRegex(self.bild(tui), r"VRAM [━─]")
        self.gut(tui, wurzel)

    def test_hints(self):
        for maschine, text in ("nouveau_old", "Install the NVIDIA driver"), ("nvidia_no_lib", "needs the NVML library"):
            with self.subTest(maschine=maschine):
                wurzel, tui = self.offen(maschine)
                self.assertIn(text, self.bild(tui))
                tui.tasten(["2"])
                self.assertIn(text, self.bild(tui))
                self.gut(tui, wurzel)

    def test_other_cards(self):
        for maschine, texte in ("amd_apu", ["Radeon 680M", "integrated"]), ("intel_arc_xe", ["Fan 1", "Fan 2", "105 °C"]):
            with self.subTest(maschine=maschine):
                wurzel, tui = self.offen(maschine, "2")
                for text in texte:
                    self.assertIn(text, self.bild(tui))
                self.pruefe(tui.schirm(), 120, "en")
                self.gut(tui, wurzel)

    def test_narrow(self):
        """Load and memory stand below each other where they do not fit side by side."""
        wurzel, tui = self.offen("server_multi_gpu", "2", breite=40, hoehe=30)
        self.assertRegex(self.bild(tui), r"│ Load +[━╾─]+ +\d+ % +│\n│ VRAM +[━╾─]+ +41\.0G / 48\.0G +│")
        self.gut(tui, wurzel)


class Leer(unittest.TestCase):
    """Any value may be missing on any card."""

    def test_no_value_at_all(self):
        from cpuinfo.ui.sec_gpu import TeilGpu, _mit
        self.assertEqual(_mit(None, "{:.0f} W"), "")
        self.assertEqual(_mit(None, lambda wert: wert + 1), "")
        self.assertEqual(_mit(0, "{:.0f} W"), "0 W")
        self.assertEqual(TeilGpu.energie_text(7200).strip(), "2.0 Wh")
        self.assertEqual(TeilGpu.energie_text(3.6e6).strip(), "1.00 kWh")


if __name__ == "__main__":
    unittest.main()
