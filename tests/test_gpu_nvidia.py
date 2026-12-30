"""NVIDIA cards: the adapter against a small imitation of the C library, and the card on fixtures."""

from __future__ import annotations

import ctypes
import subprocess
import sys
import unittest
from unittest import mock

from . import fake
from .test_gpu_drm import Basis

KARTE = "sys/devices/pci0000:00/0000:00:01.0/0000:01:00.0"


@unittest.skipUnless(sys.platform.startswith("linux"), "the package runs on Linux only")
class Karte(Basis):
    """Common part: a machine whose nvml.json is answered by the fake, reachable as self.nvml."""

    def setUp(self):
        super().setUp()
        from cpuinfo.gpu import nvidia
        self.nvidia = nvidia

    @property
    def nvml(self):
        return self.nvidia.nvml()


class Referenz(Karte):
    MASCHINE = "intel_nvidia_kraken"

    def test_expected_values(self):
        gpu = self.gpu()
        self.vergleiche([gpu])
        self.assertEqual((gpu.vram, gpu.vram_gesamt, gpu.temp, gpu.takt, gpu.vram_takt, gpu.takt_max, gpu.heiss),
                         (12344557568, 12884901888, 64, 1935, 7301, 2100, 93))
        self.assertEqual((gpu.watt, gpu.watt_grenze, gpu.watt_bereich, gpu.watt_standard, gpu.vram_takt_max),
                         (145.079, 187.0, (100, 187), 170, 7501))
        self.assertEqual((gpu.pcie, gpu.pcie_max, gpu.drehzahl, gpu.luefter, gpu.stufe), ((4, 16), (4, 16), 1454, 64, 2))
        self.assertEqual((gpu.treiber_version, gpu.cuda, gpu.drossel_codes), ("620.73.04", "13.5", []))
        self.assertAlmostEqual(gpu.energie(), 2616784.768)

    def test_types_the_pages_format(self):
        gpu = self.gpu()
        for name, art in (("temp", int), ("vram", int), ("takt", int), ("stufe", int), ("pcie", tuple), ("cuda", str),
                          ("watt", float), ("empfangen", float), ("gesendet", float), ("pcie_fehler", int)):
            self.assertIs(type(getattr(gpu, name)), art, name)

    def test_no_real_library_in_a_fixture(self):
        with mock.patch.object(ctypes, "CDLL", side_effect=AssertionError("the real library was loaded")):
            self.gpu().messen(True)
        self.assertEqual([a[1] for a in self.aktionen() if "nvidia" in str(a)], ["libnvidia-ml.so.1"], self.aktionen())

    def test_slow_values_only_when_asked(self):
        gpu = self.gpu()
        self.nvml.karten[0].update(fan_rpm=2000, util=[7, 1], pstate=0)
        for ruf in range(1, 11):
            self.uhr.weiter(1.0)
            gpu.messen(ruf % 5 == 0)
            self.assertEqual(gpu.auslastung, 7)
            self.assertEqual(gpu.drehzahl, 1454 if ruf < 5 else 2000 if ruf < 10 else 2500, ruf)
            if ruf == 5:
                self.nvml.karten[0]["fan_rpm"] = 2500

    def test_argument_decides_about_slow_values(self):
        gpu = self.gpu()
        self.nvml.karten[0]["pstate"] = 0
        for _ in range(8):
            self.takt(gpu)
        self.assertEqual(gpu.stufe, 2)
        self.takt(gpu, langsam=True)
        self.assertEqual(gpu.stufe, 0)

    def zaehler(self, senden=0, empfangen=0, wiederholt=0):
        stand = self.nvml.karten[0]["pcie_fields"]
        for feld, plus in (("197", senden), ("198", empfangen), ("94", wiederholt)):
            stand[feld] = (stand[feld] + plus) % 2**32

    def test_exact_counting_and_wrap_around(self):
        gpu = self.gpu()
        for _ in range(4):              # 197 starts at 4134890568 and wraps after 160 MB
            self.zaehler(senden=100_000_000, empfangen=1_000_000)
            self.uhr.weiter(0.25)
            self.assertTrue(gpu.pcie_zaehlen())
        gpu.messen(False)
        self.assertAlmostEqual(gpu.gesendet, 400e6)
        self.assertAlmostEqual(gpu.empfangen, 4e6)

    def test_no_second_count_in_the_same_turn(self):
        """The loop counts and measures right after it: one call of the library, and the rates stay exact."""
        gpu = self.gpu()
        self.takt(gpu)
        with mock.patch.object(type(gpu._nv), "pcie_felder", autospec=True,
                               side_effect=type(gpu._nv).pcie_felder) as zaehlen:
            for _ in range(5):
                self.zaehler(empfangen=1_000_000)
                self.uhr.weiter(1.0)
                self.assertTrue(gpu.pcie_zaehlen())
                self.uhr.weiter(0.001)
                gpu.messen(False)
                self.assertAlmostEqual(gpu.empfangen, 1e6, delta=2000)
            self.assertEqual(zaehlen.call_count, 5)
            self.zaehler(empfangen=1_000_000)
            self.takt(gpu)                      # nobody has counted since
            self.assertEqual(zaehlen.call_count, 6)
            self.assertAlmostEqual(gpu.empfangen, 1e6, delta=2000)

    def test_energy_counter_every_five_seconds(self):
        gpu = self.gpu()
        with mock.patch.object(type(gpu._nv), "energie", autospec=True, side_effect=type(gpu._nv).energie) as lesen:
            for _ in range(40):
                self.uhr.weiter(0.25)
                self.assertIsNotNone(gpu.energie())
        self.assertEqual(lesen.call_count, 2)

    def test_replay_errors_without_the_pcie_view(self):
        gpu = self.gpu()
        gpu.pcie_aktiv = False
        self.zaehler(wiederholt=12)
        self.takt(gpu)
        self.assertEqual(gpu.pcie_fehler, 0, "slow cadence")
        self.takt(gpu, langsam=True)
        self.assertEqual(gpu.pcie_fehler, 12)
        gpu.pcie_aktiv = True
        self.zaehler(wiederholt=3)
        self.takt(gpu, langsam=True)
        self.assertEqual(gpu.pcie_fehler, 15)

    def test_no_counting_while_nobody_looks(self):
        gpu = self.gpu()
        gpu.pcie_aktiv = False
        self.nvml.karten[0]["pcie_throughput"] = [1000, 3000]
        vorher = self.nvml.aufrufe
        for _ in range(10):
            self.assertFalse(gpu.pcie_zaehlen())
        self.assertEqual(self.nvml.aufrufe, vorher)
        self.takt(gpu, langsam=True)
        self.assertEqual((gpu.empfangen, gpu.gesendet), (3000 * 1024, 1000 * 1024))
        # Counting again: the bytes of the time in between must not look like one second of traffic.
        self.zaehler(senden=2_000_000_000)
        self.uhr.weiter(30.0)
        gpu.pcie_aktiv = True
        self.takt(gpu)
        self.assertEqual(gpu.gesendet, 1000 * 1024, "the last known rate until an interval is complete")
        self.zaehler(senden=5000)
        self.takt(gpu)
        self.assertAlmostEqual(gpu.gesendet, 5000.0)

    def test_throttle_codes(self):
        gpu = self.gpu()
        for maske, codes in ((0, []), (4, ["power"]), (0x20 | 0x40, ["thermal"]), (0x08 | 0x80, ["hw", "psu"]), (1, []),
                             (None, [])):
            self.nvml.karten[0]["throttle"] = maske
            self.takt(gpu, langsam=True)
            self.assertEqual(gpu.drossel_codes, codes)

    def test_everything_missing(self):
        gpu = self.gpu()
        karte = self.nvml.karten[0]
        for name in [n for n in karte if n not in ("bdf", "name")]:
            del karte[name]
        self.takt(gpu, langsam=True)
        gpu.prozesse_messen()
        for name in ("auslastung", "vram", "temp", "watt", "takt", "stufe", "luefter", "pcie", "empfangen", "encoder"):
            self.assertIsNone(getattr(gpu, name), name)
        self.assertEqual((gpu.prozesse, gpu.luefter_liste, gpu.drossel_codes, gpu.energie()), ({}, [], [], None))

    def test_card_the_library_does_not_know(self):
        self.nvml.karten[0]["bdf"] = "0000:99:00.0"
        gpu = self.gpu()
        self.assertEqual((type(gpu).__name__, gpu.hinweis, gpu.name), ("GenericDrmGpu", "nvml_failed", "NVIDIA GPU (10de:2504)"))

    def test_snapshot_without_address(self):
        del self.nvml.karten[0]["bdf"]
        self.assertEqual(self.gpu().temp, 64)

    def test_only_the_library_sees_the_card(self):
        for ort in ("sys/class/drm", "sys/bus/pci/devices"):
            self.entferne(ort)
        self.assertEqual(self.gpus(), [])
        self.aendere("proc/sys/kernel/osrelease", "5.15.153.1-microsoft-standard-WSL2")
        gpu = self.gpu()
        self.assertEqual((gpu.id, gpu.geraet, gpu.name, gpu.temp, gpu.schlaeft), ("0000:01:00.0", "", "RTX 3060", 64, False))


class Vier(Karte):
    MASCHINE = "server_multi_gpu"

    def test_expected_values(self):
        self.vergleiche(self.gpus())

    def test_processes_per_card(self):
        gpus = self.gpus()
        self.assertEqual([list(g.prozesse) for g in gpus], [[50304], [50306], [50305], [50307]])
        self.assertEqual(gpus[0].prozesse[50304], (97.0, 41 * 2**30 - 500 * 2**20, "C"))


class OhneBibliothek(Karte):
    MASCHINE = "nvidia_no_lib"

    def test_hint(self):
        gpu = self.gpu()
        self.assertEqual((type(gpu).__name__, gpu.hinweis, gpu.treiber_version), ("GenericDrmGpu", "nvml_missing", "570.86.16"))


class Programm(unittest.TestCase):
    """The whole program must not load ctypes for a card that needs no library."""

    @unittest.skipUnless(sys.platform.startswith("linux"), "the package runs on Linux only")
    def test_no_ctypes_without_an_nvidia_card(self):
        wurzel = fake.baue("amd_radeon_corsair")
        self.addCleanup(fake.loesche, wurzel)
        code = ("import sys\nfrom cpuinfo.gpu import basis, fdinfo\ngpus = basis.finde_gpus()\n"
                "s = fdinfo.FdinfoScanner(gpus)\ns.entdecken([(2101, 1, 1000)])\ns.messen()\n"
                "print(len(gpus), 'ctypes' in sys.modules, 'cpuinfo.gpu.nvidia' in sys.modules)")
        lauf = subprocess.run([sys.executable, "-c", code], env=fake.umgebung(wurzel), stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, timeout=60)
        self.assertEqual((lauf.stdout.decode().split(), lauf.stderr), (["1", "False", "False"], b""))


# ---------------------------------------------------------------- the adapter

def _setze(ziel, wert):
    ziel._obj.value = wert
    return 0


class Bibliothek:
    """Functions with the C signatures. Attributes that do not exist are symbols an old driver lacks."""

    def __init__(self, ohne=(), **ersatz):
        self.gerufen = []
        self._ohne = ohne
        self._funktionen = {
            "nvmlInit_v2": lambda: 0,
            "nvmlSystemGetDriverVersion": lambda puffer, n: self._text(puffer, b"470.256.02"),
            "nvmlSystemGetCudaDriverVersion_v2": lambda ziel: _setze(ziel, 11040),
            "nvmlDeviceGetCount_v2": lambda ziel: _setze(ziel, 2),
            "nvmlDeviceGetHandleByIndex_v2": lambda nummer, ziel: _setze(ziel, 100 + nummer),
            "nvmlDeviceGetHandleByPciBusId_v2": lambda bdf, ziel: _setze(ziel, 7) if bdf == b"0000:01:00.0" else 6,
            "nvmlDeviceGetName": lambda g, puffer, n: self._text(puffer, b"NVIDIA T400"),
        }
        self._funktionen.update(ersatz)

    @staticmethod
    def _text(puffer, text):
        puffer.value = text
        return 0

    def __getattr__(self, name):
        funktionen = self.__dict__.get("_funktionen", {})
        if name.startswith("_") or name in self._ohne or name not in funktionen:
            raise AttributeError(name)

        def ruf(*argumente):
            self.gerufen.append(name)
            return funktionen[name](*argumente)
        return ruf


class Adapter(unittest.TestCase):

    def nvml(self, *argumente, **benannte):
        from cpuinfo.gpu.nvidia import Nvml
        self.bibliothek = Bibliothek(*argumente, **benannte)
        return Nvml(self.bibliothek)

    def test_struct_sizes_of_nvml_h(self):
        from cpuinfo.gpu import nvidia as n
        for struktur, groesse in ((n.NvmlSpeicher, 40), (n.NvmlSpeicherAlt, 24), (n.NvmlProzess, 24), (n.NvmlProbe, 32),
                                  (n.NvmlDrehzahl, 12), (n.NvmlTemperatur, 12), (n.NvmlFeld, 40), (n.NvmlLast, 8),
                                  (n.NvmlPci, 68)):
            self.assertEqual(ctypes.sizeof(struktur), groesse, struktur.__name__)

    def test_system_and_devices(self):
        nvml = self.nvml()
        self.assertEqual((nvml.treiber, nvml.cuda), ("470.256.02", "11.4"))
        self.assertEqual(nvml.geraet("0000:01:00.0").name(), "NVIDIA T400")
        self.assertIsNone(nvml.geraet("0000:02:00.0"))
        self.assertEqual(len(nvml.geraete()), 2)

    def test_failing_start(self):
        with self.assertRaises(OSError):
            self.nvml(nvmlInit_v2=lambda: 9)
        with self.assertRaises(OSError):
            self.nvml(ohne=("nvmlInit_v2",))

    def test_every_missing_symbol_gives_none(self):
        g = self.nvml().geraete()[0]
        for name in ("bdf", "auslastung", "speicher", "temperatur", "schwelle", "watt", "watt_grenze", "watt_bereich",
                     "watt_standard", "stufe", "pcie", "pcie_max", "pcie_durchsatz", "drossel", "energie"):
            self.assertIsNone(getattr(g, name)(), name)
        self.assertEqual((g.takt(), g.takt_max(), g.video()), ((None, None),) * 3)
        self.assertEqual((g.luefter(), g.pcie_felder(), g.prozesse()), ([], {}, {}))

    def test_older_functions_stand_in(self):
        def alt(g, ziel):
            ziel._obj.belegt, ziel._obj.gesamt = 5, 9
            return 0
        g = self.nvml(nvmlDeviceGetMemoryInfo_v2=lambda g, ziel: 3, nvmlDeviceGetMemoryInfo=alt,
                      nvmlDeviceGetTemperature=lambda g, art, ziel: _setze(ziel, 44),
                      nvmlDeviceGetFanSpeed=lambda g, ziel: _setze(ziel, 33),
                      nvmlDeviceGetCurrentClocksThrottleReasons=lambda g, ziel: _setze(ziel, 4)).geraete()[0]
        self.assertEqual((g.speicher(), g.temperatur(), g.luefter(), g.drossel()), ((5, 9), 44, [(None, 33)], 4))

    def test_unknown_performance_state(self):
        g = self.nvml(nvmlDeviceGetPerformanceState=lambda g, ziel: _setze(ziel, 32)).geraete()[0]
        self.assertIsNone(g.stufe())

    def test_several_fans(self):
        def drehzahl(g, ziel):
            ziel._obj.drehzahl = 1000 + ziel._obj.luefter
            return 0
        g = self.nvml(nvmlDeviceGetNumFans=lambda g, ziel: _setze(ziel, 2), nvmlDeviceGetFanSpeedRPM=drehzahl,
                      nvmlDeviceGetFanSpeed_v2=lambda g, nummer, ziel: _setze(ziel, 30 + nummer)).geraete()[0]
        self.assertEqual(g.luefter(), [(1000, 30), (1001, 31)])
        g = self.nvml(nvmlDeviceGetNumFans=lambda g, ziel: _setze(ziel, 0)).geraete()[0]
        self.assertEqual(g.luefter(), [])

    def test_field_errors(self):
        def felder(g, anzahl, feld):
            for einer in feld:
                einer.fehler, einer.wert = (3 if einer.nummer == 197 else 0), 2**32 + 5
            return 0
        g = self.nvml(nvmlDeviceGetFieldValues=felder).geraete()[0]
        self.assertEqual(g.pcie_felder(), {198: 5, 94: 5})

    def test_process_buffer_grows_once_and_is_kept(self):
        anzahl_prozesse = 100

        def rechnen(g, anzahl, puffer):
            platz, anzahl._obj.value = anzahl._obj.value, anzahl_prozesse
            if platz < anzahl_prozesse:
                return 7
            for i in range(anzahl_prozesse):
                puffer[i].pid, puffer[i].vram = 1000 + i, 2**64 - 1 if i == 0 else i
            return 0

        def zeichnen(g, anzahl, puffer):
            anzahl._obj.value = 1
            puffer[0].pid, puffer[0].vram = 1005, 77
            return 0

        def proben(g, puffer, anzahl, seit):
            anzahl._obj.value = 3
            for i, (pid, last) in enumerate(((1005, 20), (1005, 40), (1006, 2**32 - 1))):
                puffer[i].pid, puffer[i].gpu = pid, last
            return 0
        g = self.nvml(nvmlDeviceGetComputeRunningProcesses_v3=rechnen, nvmlDeviceGetGraphicsRunningProcesses_v2=zeichnen,
                      nvmlDeviceGetProcessUtilization=proben).geraete()[0]
        prozesse = g.prozesse()
        self.assertEqual(len(prozesse), 100)
        self.assertEqual((prozesse[1000], prozesse[1005], prozesse[1006]),
                         ((0.0, None, "C"), (30.0, 77, "C+G"), (0.0, 6, "C")))
        self.bibliothek.gerufen.clear()
        g.prozesse()
        self.assertEqual(self.bibliothek.gerufen.count("nvmlDeviceGetComputeRunningProcesses_v3"), 1)

    def test_same_interface_as_the_fake(self):
        from cpuinfo.gpu import nvidia, nvml_fake

        def oeffentlich(klasse):
            return {n for n in vars(klasse) if not n.startswith("_") and callable(getattr(klasse, n))}
        self.assertEqual(oeffentlich(nvidia.NvmlGeraet), oeffentlich(nvml_fake.NvmlGeraetFake))
        self.assertLessEqual({"geraet", "geraete"}, oeffentlich(nvml_fake.NvmlFake))


if __name__ == "__main__":
    unittest.main()
