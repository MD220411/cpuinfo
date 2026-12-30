"""werte.py: measurements that follow the needs of the page, history per card, energy, warnings."""

from __future__ import annotations

import sys
import unittest
from unittest import mock

from . import fake

LINUX = sys.platform.startswith("linux")
MASCHINEN = "intel_nvidia_kraken", "amd_radeon_corsair", "laptop_igpu_dgpu", "server_multi_gpu", "arm_sbc", "vm_bare"


class AufMaschine(fake.Maschine):
    """A Werte object on a fixture, with a clock that the test moves."""

    def setUp(self):
        super().setUp()
        from cpuinfo import i18n
        self.addCleanup(i18n.setze_sprache, i18n.SPRACHE)
        i18n.setze_sprache("en")
        self.jetzt = 1000.0
        flicken = mock.patch("time.monotonic", lambda: self.jetzt)
        flicken.start()
        self.addCleanup(flicken.stop)

    def werte(self, cfg=None, laden=False):
        from cpuinfo import config
        from cpuinfo.cpu import Monitor
        from cpuinfo.werte import Werte
        cfg = cfg or config.laden()
        w = Werte(Monitor(cfg), cfg, laden)
        self.addCleanup(w.trennen)
        return w

    def takte(self, w, anzahl=1, sekunden=1.0):
        for _ in range(anzahl):
            self.jetzt += sekunden
            w.takt(sekunden)

    @staticmethod
    def texte(w) -> list:
        return [text for _rang, _name, text in w.hinweise()]


@unittest.skipUnless(LINUX, "the package runs on Linux only")
class AlleMaschinen(unittest.TestCase):
    """Each machine takes ticks, scans and changes of the needs; what it does not have stays None."""

    def test_ticks_and_scans(self):
        from cpuinfo.ui.app import SEITEN_BEDARF
        for maschine in MASCHINEN:
            with self.subTest(maschine=maschine):
                fall = type("Fall", (AufMaschine,), {"MASCHINE": maschine, "runTest": lambda self: None})()
                fall.setUp()
                try:
                    w = fall.werte()
                    for bedarf in [None, set(), *SEITEN_BEDARF.values()]:
                        w.setze_bedarf(bedarf)
                        fall.takte(w)
                        w.prozesse_messen(False, None if bedarf is None else {1})
                        w.zwischendurch()
                        w.hinweise()
                    w.reset()
                    self.assertGreater(w.prozesse.anzahl, 0)
                    for reihen in w.verlauf.reihen.values():
                        self.assertNotIn(None, reihen)
                finally:
                    fall.doCleanups()


@unittest.skipUnless(LINUX, "the package runs on Linux only")
class Summe(unittest.TestCase):
    def test_integrated_graphics_count_once(self):
        """The counter of the CPU package contains the graphics unit in the processor."""
        from types import SimpleNamespace as Attrappe
        from cpuinfo.werte import Werte
        karte = Attrappe(watt=65.0, geteilt=True)
        eigene = Attrappe(watt=100.0, geteilt=False)
        for cpu, gpus, name, watt in ((65.0, [karte], "CPU", 65.0), (65.0, [karte, eigene], "CPU+GPU", 165.0),
                                      (None, [karte], "GPU", 65.0), (None, [], "", None)):
            with self.subTest(cpu=cpu, gpus=len(gpus)):
                werte = Werte.__new__(Werte)
                werte.gpus, werte.strom = gpus, Attrappe(watt={} if cpu is None else {"package": cpu})
                self.assertEqual((werte.summe_name(), werte.summe), (name, watt))


class Server(AufMaschine):
    MASCHINE = "server_multi_gpu"

    def test_history_per_card(self):
        w = self.werte()
        self.takte(w, 3)
        reihen = w.verlauf.reihen[1]
        for i in range(4):
            for name in f"gpu{i}", f"gputemp{i}", f"vram{i}":
                self.assertIn(name, reihen)
        self.assertNotIn("gpu", reihen)
        self.assertNotIn("liquid", reihen, "no liquid cooler, no series")
        self.assertIn("gpuwatt", reihen)
        self.assertAlmostEqual(w.gpu_watt, sum(g.watt for g in w.gpus))

    def test_no_more_than_four_series(self):
        w = self.werte()
        w.gpus = w.gpus + w.gpus[:2]
        self.takte(w, 2)
        self.assertNotIn("gpu4", w.verlauf.reihen[1])

    def test_pcie_is_sampled_only_for_a_view_that_shows_it(self):
        """The sample of a card without exact counters blocks for 40 ms."""
        from cpuinfo.gpu.nvml_fake import NvmlGeraetFake
        w = self.werte()
        proben = []
        echt = NvmlGeraetFake.pcie_durchsatz
        with mock.patch.object(NvmlGeraetFake, "pcie_durchsatz", lambda nv: proben.append(nv) or echt(nv)):
            for gpu in w.gpus:
                gpu.pcie_genau = False
            w.setze_bedarf({"gpu", "prozesse"})
            self.takte(w, 20)
            self.assertEqual(proben, [])
            self.assertFalse(w.pcie_zaehlt)
            w.setze_bedarf({"gpu", "pcie"})
            self.takte(w, 6)
            self.assertTrue(proben)
        self.assertIsNotNone(w.gpus[0].empfangen)

    def test_exact_pcie_counting_only_while_the_window_is_in_use(self):
        w = self.werte()
        w.gpus[0].pcie_genau = True
        w.setze_bedarf({"gpu", "pcie"})
        self.takte(w)
        self.assertTrue(w.pcie_zaehlt)
        w.setze_bedarf({"gpu", "pcie"}, False)
        self.takte(w, 6)
        self.assertFalse(w.pcie_zaehlt)
        self.assertIsNotNone(w.gpus[0].empfangen, "sampled now and then instead")
        w.setze_bedarf({"gpu", "pcie"}, True)
        self.assertTrue(w.pcie_zaehlt)


@unittest.skipUnless(LINUX, "the package runs on Linux only")
class Kraken(AufMaschine):
    MASCHINE = "intel_nvidia_kraken"

    def test_series_of_older_versions(self):
        """gpu, gputemp, vram and wasser of a file that version 1 wrote."""
        w = self.werte()
        reihe = object()
        w.verlauf.reihen = {1: {"gpu": reihe, "gputemp": reihe, "vram": reihe, "wasser": reihe, "cpu": reihe}}
        w._reihen_umbenennen()
        self.assertEqual(set(w.verlauf.reihen[1]), {"gpu0", "gputemp0", "vram0", "liquid", "cpu"})

    def test_energy_is_passed_on_raw(self):
        """The idle baseline is subtracted in procs.Prozesse, so nothing may be missing from the joules here."""
        w = self.werte()
        w.strom.joule = {"package": 5000.0}
        energie = w._energie()
        self.assertEqual((energie.joule, energie.quelle), (5000.0, "package"))
        w.strom.joule = {"package": 5000.0, "core": 3000.0}
        self.assertEqual((w._energie().joule, w._energie().quelle), (3000.0, "core"))
        w.strom.joule = {}
        self.assertIsNone(w._energie())

    def test_consumption_adds_up(self):
        w = self.werte()
        self.takte(w, 11)
        self.assertAlmostEqual(w.messdauer, 10)
        self.assertAlmostEqual(w.wattsekunden, 10 * w.summe, delta=w.summe)
        w.reset()
        self.assertEqual((w.wattsekunden, w.messdauer), (0.0, 0.0))

    def test_llm_can_be_switched_off(self):
        from cpuinfo import config
        w = self.werte()
        w.prozesse_messen(False)
        self.assertEqual(len(w.llm), 1)
        cfg = config.laden()
        cfg["llm"]["enabled"] = False
        w.einstellen(cfg)
        w.prozesse_messen(False)
        self.assertEqual(w.llm, {})

    def test_peak_between_two_ticks_reaches_the_history(self):
        w = self.werte()
        self.takte(w)
        w.temperatur_merken(91)
        w.temperatur_merken(50)
        self.assertEqual(w._verlaufswerte()["temp"], 91)
        self.assertIsNone(w.spitze)

    def test_history_file_is_left_alone(self):
        with mock.patch("cpuinfo.history.Verlauf._laden", side_effect=AssertionError("must not be read")):
            self.werte(laden=False)

    # ------------------------------------------------------------ warnings

    def test_nothing_to_say(self):
        """The card of this machine is nearly full; apart from that everything is fine."""
        w = self.werte()
        self.takte(w, 3)
        self.assertEqual([t for t in self.texte(w) if "VRAM" not in t], [])

    def test_pump_stands_still(self):
        w = self.werte()
        geraet, _kanal = next(iter(w.kuehlung.pumpen()))
        self.takte(w, 2)
        self.aendere(self.pumpendatei(), 0)
        self.takte(w, 4)
        self.assertNotIn("0 RPM", " ".join(self.texte(w)), "a short dropout is no alarm")
        self.takte(w, 6)
        erste = w.hinweise()[0]
        self.assertEqual(erste[2], f"{geraet.anzeige()}: the pump reports 0 RPM")
        self.aendere(self.pumpendatei(), 2900)
        self.takte(w, 20)
        self.assertNotIn("0 RPM", " ".join(self.texte(w)))

    def pumpendatei(self) -> str:
        import glob
        import os
        for name in glob.glob(self.wurzel + "/sys/class/hwmon/hwmon*/name"):
            with open(name) as datei:
                if datei.read().startswith("kraken"):
                    return os.path.relpath(os.path.dirname(name) + "/fan1_input", self.wurzel)
        self.fail("no Kraken in the fixture")

    def test_missing_service(self):
        from cpuinfo import config
        w = self.werte()
        self.takte(w)
        self.assertNotIn("service", " ".join(self.texte(w)))

        def steuern(cfg):
            geraet, kanal = next(iter(w.kuehlung.pumpen()))
            config.eintrag(cfg, geraet.id, kanal.id).update(mode="preset", preset="quiet", source="liquid")
        w.einstellen(config.aendern(steuern))
        self.takte(w, 3)
        self.assertIn("Cooling service is not running, see page 5", self.texte(w))

    def test_search_for_other_fan_programs(self):
        """It reads a file of every process: at most every 10 s while the service is missing."""
        from cpuinfo import config, werte
        w = self.werte()

        def steuern(cfg):
            geraet, kanal = next(iter(w.kuehlung.pumpen()))
            config.eintrag(cfg, geraet.id, kanal.id).update(mode="preset", preset="quiet", source="liquid")
        w.einstellen(config.aendern(steuern))
        with mock.patch.object(werte, "fremde", return_value=[]) as suche:
            for _ in range(30):
                self.takte(w)
                w.hinweise()
            self.assertIn(suche.call_count, (3, 4))
            suche.return_value = [(4711, "coolercontrold")]
            self.takte(w, 11)
            self.assertIn("Cooling service is not running, coolercontrold controls fans", self.texte(w))

    def test_little_memory(self):
        with open(self.pfad("proc/meminfo")) as datei:
            zeilen = datei.read().splitlines()
        self.aendere("proc/meminfo", "\n".join("MemAvailable: 1000000 kB" if z.startswith("MemAvailable") else z
                                               for z in zeilen))
        w = self.werte()
        self.takte(w, 2)
        self.assertIn("RAM almost full, only 977M left", self.texte(w))

    def test_most_urgent_first_and_for_a_while(self):
        from cpuinfo import werte
        w = self.werte()
        w.warne("a", werte.HINWEIS, "small", 20)
        w.warne("b", werte.GEFAHR, "danger", 5)
        w.warne("c", werte.FEHLER, "error", 20)
        eigene = [text for text in self.texte(w) if text in ("small", "danger", "error")]
        self.assertEqual(eigene, ["danger", "error", "small"])
        self.jetzt += 10
        w.warne("c", werte.FEHLER, "", 0)
        self.assertEqual([t for t in self.texte(w) if t in ("small", "danger", "error")], ["small"])


@unittest.skipUnless(LINUX, "the package runs on Linux only")
class OhneSensoren(AufMaschine):
    MASCHINE = "vm_bare"

    def test_what_is_missing_is_none(self):
        w = self.werte()
        self.takte(w, 2)
        self.assertEqual((w.cpu_watt, w.gpu_watt, w.summe, w.monitor.temp, w.dienst), (None,) * 5)
        self.assertEqual(self.texte(w), [])
        self.assertFalse(w.cpu_gebremst())
        self.assertNotIn("temp", w.verlauf.reihen[1])
        self.assertNotIn("cpuwatt", w.verlauf.reihen[1])


if __name__ == "__main__":
    unittest.main()
