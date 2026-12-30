"""Graphics cards: enumeration, order, names, the values of every fixture, sleeping and idle cards."""

from __future__ import annotations

import gzip
import os
import sys
import unittest
from unittest import mock

from . import fake

MASCHINEN = ("intel_nvidia_kraken", "amd_radeon_corsair", "laptop_igpu_dgpu", "server_multi_gpu", "arm_sbc", "vm_bare",
             "amd_apu", "intel_arc_xe", "nouveau_old", "nvidia_no_lib")
LAPTOP_DGPU = "sys/devices/pci0000:00/0000:00:06.0/0000:01:00.0"


class Uhr:
    """The clock of the GPU package; only the test moves it."""

    def __init__(self, jetzt=1000.0):
        self.jetzt = jetzt

    def __call__(self):
        return self.jetzt

    def weiter(self, sekunden):
        self.jetzt += sekunden


class Lesungen:
    """Records every file that is read: kept descriptors, os.open() and open()."""

    def __init__(self, test):
        from cpuinfo import paths, sysfs
        self.pfade = []
        wurzel, roh, oeffne, oeffne_text = paths.ROOT, sysfs.Leser.roh, os.open, open

        def gelesen(leser):
            self.pfade.append(leser.pfad[len(wurzel):])
            return roh(leser)

        def geoeffnet(pfad, *argumente, **benannte):
            if str(pfad).startswith(wurzel):
                self.pfade.append(str(pfad)[len(wurzel):])
            return oeffne(pfad, *argumente, **benannte)

        def geoeffnet_text(pfad, *argumente, **benannte):
            if str(pfad).startswith(wurzel) and "/fake/" not in str(pfad):
                self.pfade.append(str(pfad)[len(wurzel):])
            return oeffne_text(pfad, *argumente, **benannte)
        for ersatz in (mock.patch.object(sysfs.Leser, "roh", gelesen), mock.patch("os.open", geoeffnet),
                       mock.patch("builtins.open", geoeffnet_text)):
            ersatz.start()
            test.addCleanup(ersatz.stop)

    def ausser(self, *endungen) -> set:
        return {p for p in self.pfade if not p.endswith(endungen)}


@unittest.skipUnless(sys.platform.startswith("linux"), "the package runs on Linux only")
class Basis(fake.Maschine):
    NUR = ("base", "gpu")

    def setUp(self):
        super().setUp()
        from cpuinfo.gpu import basis
        self.uhr = Uhr()
        ersatz = mock.patch.object(basis, "uhr", self.uhr)
        ersatz.start()
        self.addCleanup(ersatz.stop)

    def gpus(self, **benannte) -> list:
        from cpuinfo.gpu import basis
        return basis.finde_gpus(**benannte)

    def gpu(self, **benannte):
        liste = self.gpus(**benannte)
        self.assertEqual(len(liste), 1, liste)
        return liste[0]

    def karten(self) -> list:
        from cpuinfo.gpu import drm
        return drm.finde_karten()

    def takt(self, gpu, sekunden=1.0, langsam=False):
        self.uhr.weiter(sekunden)
        gpu.messen(langsam)

    def vergleiche(self, gpus):
        """All fields named in expect_gpu.json; tuples of the program are lists there."""
        erwartet = self.erwartet("gpu")["gpus"]
        self.assertEqual([g.id for g in gpus], [e["id"] for e in erwartet])
        for gpu, felder in zip(gpus, erwartet):
            for name, soll in felder.items():
                ist = getattr(gpu, name)
                if isinstance(ist, tuple):
                    ist = list(ist)
                elif isinstance(ist, list):
                    ist = [list(e) if isinstance(e, tuple) else e for e in ist]
                self.assertEqual(ist, soll, f"{self.MASCHINE} {gpu.id} {name}")
                self.assertIs(type(ist), type(soll), f"{self.MASCHINE} {gpu.id} {name}")


def _erwartet(maschine):
    """A test: this fixture shows exactly what its expect_gpu.json says."""
    class Erwartet(Basis):
        MASCHINE = maschine

        def runTest(self):
            gpus = self.gpus()
            self.vergleiche(gpus)
            for gpu in gpus:
                self.assertIsInstance(gpu.heiss, int)
                gpu.messen(True)
                gpu.prozesse_messen()
                gpu.schliessen()
                repr(gpu)
    return Erwartet()


def load_tests(lader, tests, muster):
    if sys.platform.startswith("linux"):
        tests.addTests(_erwartet(m) for m in MASCHINEN)
    return tests


class Server(Basis):
    MASCHINE = "server_multi_gpu"

    def test_order_and_names(self):
        gpus = self.gpus()
        self.assertEqual([(g.kurz, g.name, g.id) for g in gpus], [
            ("GPU0", "RTX A6000 #1", "0000:1b:00.0"), ("GPU1", "RTX A6000 #2", "0000:af:00.0"),
            ("GPU2", "Tesla V100-PCIE-32GB", "0000:5e:00.0"), ("GPU3", "RTX A5000", "0000:d8:00.0")])
        self.assertEqual([g.index for g in gpus], [0, 1, 2, 3])
        self.assertEqual([g.primaer for g in gpus], [True, False, False, False])

    def test_management_chip_is_no_gpu(self):
        self.assertNotIn("0000:04:00.0", [k.id for k in self.karten()])
        self.entferne("sys/devices/pci0000:00/0000:00:1c.5/0000:03:00.0/0000:04:00.0/driver")
        self.aendere("sys/devices/pci0000:00/0000:00:1c.5/0000:03:00.0/0000:04:00.0/uevent",
                     "PCI_CLASS=30000\nPCI_ID=1A03:2000\nPCI_SLOT_NAME=0000:04:00.0")
        self.entferne("sys/class/drm/card0")
        self.assertNotIn("0000:04:00.0", [k.id for k in self.karten()])

    def test_one_broken_card_does_not_cost_the_others(self):
        from cpuinfo.gpu import nvidia
        echt = nvidia.baue

        def baue(karte):
            if karte.id == "0000:5e:00.0":
                raise RuntimeError("odd card")
            return echt(karte)
        with mock.patch.object(nvidia, "baue", baue):
            gpus = self.gpus()
        self.assertEqual(len(gpus), 4)
        self.assertEqual({g.id: type(g).__name__ for g in gpus}["0000:5e:00.0"], "GenericDrmGpu")
        self.assertEqual(gpus[0].name, "RTX A6000 #1")


class Mischung(Basis):
    MASCHINE = "laptop_igpu_dgpu"

    def test_mixed_vendors(self):
        karten = self.karten()
        self.assertEqual([(k.id, k.art, k.treiber, k.karte, k.render_minor, k.boot_vga) for k in karten], [
            ("0000:01:00.0", "dgpu", "nvidia", "card0", 129, False),
            ("0000:00:02.0", "igpu", "i915", "card1", 128, True)])
        self.assertEqual((karten[0].vid, karten[0].did, karten[0].svid, karten[0].sdid, karten[0].rev, karten[0].pci_klasse),
                         ("10de", "25a2", "17aa", "22e7", "a1", 0x030200))

    def test_card_without_driver_or_drm_device(self):
        self.entferne("sys/class/drm/card0")
        self.entferne(f"{LAPTOP_DGPU}/drm")
        self.entferne(f"{LAPTOP_DGPU}/driver")
        self.aendere(f"{LAPTOP_DGPU}/uevent", "PCI_CLASS=30200\nPCI_ID=10DE:25A2\nPCI_SLOT_NAME=0000:01:00.0")
        gpu = self.gpus()[0]
        self.assertEqual((gpu.id, gpu.treiber, type(gpu).__name__, gpu.minoren), ("0000:01:00.0", "", "GenericDrmGpu", ()))

    def test_enumeration_reads_nothing_that_wakes(self):
        lesungen = Lesungen(self)
        self.karten()
        karte = [os.path.basename(p) for p in lesungen.pfade if "0000:01:00.0/" in p and p.startswith("/sys/")]
        self.assertLessEqual(set(karte), {"uevent", "revision", "boot_vga", "class", "runtime_status"})

    def test_machine_without_any_card(self):
        for ort in ("sys/class/drm", "sys/bus/pci/devices"):
            self.entferne(ort)
        self.assertEqual(self.gpus(), [])


class Schlaf(Basis):
    """The runtime-PM guard with an NVIDIA card; test_gpu_amd covers a card read through sysfs."""
    MASCHINE = "laptop_igpu_dgpu"

    def setUp(self):
        super().setUp()
        from cpuinfo.gpu import nvidia, nvml_fake
        self.nvidia = nvidia
        self.fakes = []
        echt = nvml_fake.NvmlFake

        def merke(datei):
            self.fakes.append(echt(datei))
            return self.fakes[-1]
        ersatz = mock.patch.object(nvml_fake, "NvmlFake", merke)
        ersatz.start()
        self.addCleanup(ersatz.stop)

    def nvml_aufrufe(self) -> int:
        return sum(f.aufrufe for f in self.fakes)

    def test_suspended_card_is_left_alone(self):
        from cpuinfo.gpu import fdinfo
        lesungen = Lesungen(self)
        gpus = self.gpus()
        dgpu = gpus[0]
        scanner = fdinfo.FdinfoScanner(gpus)
        for runde in range(30):
            self.uhr.weiter(1.0)
            for g in gpus:
                g.messen(runde % 5 == 0)
                g.prozesse_messen()
                g.pcie_zaehlen()
            dgpu.energie()
            scanner.messen()
        self.assertTrue(dgpu.schlaeft)
        self.assertFalse(self.nvidia.geladen())
        self.assertEqual(self.fakes, [])
        self.assertEqual(self.nvml_aufrufe(), 0)
        self.assertEqual([a for a in self.aktionen() if "nvidia" in str(a)], [], "the library was asked for")
        gelesen = {p for p in lesungen.ausser("/power/runtime_status") if "0000:01:00.0/" in p and p.startswith("/sys/")}
        self.assertLessEqual({os.path.basename(p) for p in gelesen}, {"uevent", "revision", "boot_vga", "class"})
        self.assertIsNone(dgpu.energie())

    def test_only_the_status_is_read_per_tick(self):
        dgpu = self.gpus()[0]
        lesungen = Lesungen(self)
        for _ in range(12):
            self.takt(dgpu, 1.0, True)
        self.assertEqual(set(lesungen.pfade), {f"/{LAPTOP_DGPU}/power/runtime_status"})
        self.assertLessEqual(len(lesungen.pfade), 13, "one read per tick, and the opening of the descriptor")

    def test_waking_up_and_falling_asleep(self):
        dgpu = self.gpus()[0]
        self.aendere(f"{LAPTOP_DGPU}/power/runtime_status", "active")
        self.takt(dgpu)
        self.assertFalse(dgpu.schlaeft)
        self.assertEqual((dgpu.temp, dgpu.watt, dgpu.stufe, dgpu.pcie, dgpu.cuda), (41, 6.1, 8, (1, 4), "13.0"))
        self.assertEqual(dgpu.name, "RTX 3050 Laptop GPU")
        self.assertGreater(self.nvml_aufrufe(), 0)
        self.aendere(f"{LAPTOP_DGPU}/power/runtime_status", "suspended")
        vorher = self.nvml_aufrufe()
        self.takt(dgpu)
        self.assertTrue(dgpu.schlaeft)
        self.assertEqual([getattr(dgpu, n) for n in ("temp", "watt", "takt", "vram", "pcie", "stufe", "auslastung")], [None] * 7)
        self.assertEqual((dgpu.luefter_liste, dgpu.prozesse), ([], {}))
        self.assertEqual(self.nvml_aufrufe(), vorher)

    def test_resuming_and_suspending_count_as_asleep(self):
        dgpu = self.gpus()[0]
        for zustand, schlaeft in (("suspending", True), ("resuming", True), ("active", False), ("unsupported", False)):
            self.aendere(f"{LAPTOP_DGPU}/power/runtime_status", zustand)
            self.takt(dgpu)
            self.assertEqual(dgpu.schlaeft, schlaeft, zustand)
        self.entferne(f"{LAPTOP_DGPU}/power/runtime_status")
        self.assertTrue(self.gpus()[0].wach(), "no file: no runtime power management")

    def _wach_und_untaetig(self):
        self.aendere(f"{LAPTOP_DGPU}/power/runtime_status", "active")
        dgpu = self.gpus()[0]
        for _ in range(9):
            self.takt(dgpu)
        self.assertFalse(dgpu.im_ruhetakt())
        self.takt(dgpu)
        self.assertTrue(dgpu.im_ruhetakt())
        return dgpu

    def test_idle_card_is_asked_every_15_seconds(self):
        dgpu = self._wach_und_untaetig()
        vorher = self.nvml_aufrufe()
        for _ in range(14):
            self.takt(dgpu)
            dgpu.prozesse_messen()
            dgpu.pcie_zaehlen()
            dgpu.energie()
        self.assertEqual(self.nvml_aufrufe(), vorher)
        self.assertEqual(dgpu.temp, 41, "the last values stay")
        self.takt(dgpu)
        self.assertGreater(self.nvml_aufrufe(), vorher)
        self.assertTrue(dgpu.im_ruhetakt())

    def test_a_process_ends_the_rest(self):
        dgpu = self._wach_und_untaetig()
        dgpu.wecke_takt()
        vorher = self.nvml_aufrufe()
        self.takt(dgpu)
        self.assertGreater(self.nvml_aufrufe(), vorher)

    def test_load_power_and_a_monitor_prevent_the_rest(self):
        self.aendere(f"{LAPTOP_DGPU}/power/runtime_status", "active")
        dgpu = self.gpus()[0]
        karte = self.fakes[-1].karten[0]
        for schluessel, wert, ruhe in (("util", [3, 0], [0, 0]), ("power_mw", 16000, 6100),
                                       ("processes", [{"pid": 5, "type": "C", "util": 0, "vram": 1}], [])):
            karte[schluessel] = wert
            for _ in range(15):
                self.takt(dgpu)
                dgpu.prozesse_messen()
            self.assertFalse(dgpu.im_ruhetakt(), schluessel)
            karte[schluessel] = ruhe
            self.takt(dgpu)
            dgpu.prozesse_messen()
        self.aendere(f"{LAPTOP_DGPU}/drm/card0/card0-HDMI-A-1/enabled", "enabled")
        for _ in range(15):
            self.takt(dgpu, langsam=True)
        self.assertFalse(dgpu.im_ruhetakt(), "the card drives a monitor and cannot sleep")

    def test_card_without_autosuspend_is_always_measured(self):
        self.aendere(f"{LAPTOP_DGPU}/power/runtime_status", "active")
        self.aendere(f"{LAPTOP_DGPU}/power/control", "on")
        dgpu = self.gpus()[0]
        for _ in range(20):
            self.takt(dgpu)
        self.assertFalse(dgpu.im_ruhetakt())


class Namen(Basis):
    MASCHINE = "laptop_igpu_dgpu"
    IRIS = ("8086", "46a6", "17aa", "22e7", "0c")

    def test_pci_ids(self):
        from cpuinfo.gpu import drm
        self.assertEqual(drm.name_aus_ids(*self.IRIS), "Iris Xe Graphics")
        self.assertEqual(drm.name_aus_ids("10de", "25a2", "", "", ""), "GeForce RTX 3050 Mobile")
        self.assertEqual(drm.name_aus_ids("1002", "73c3", "", "", ""), "Navi 22")
        self.assertIsNone(drm.name_aus_ids("8086", "ffff", "", "", ""))
        self.assertIsNone(drm.name_aus_ids("0300", "0000", "", "", ""), "the classes are not vendors")

    def test_one_id_for_several_models(self):
        from cpuinfo.gpu import drm
        self.assertEqual(drm.name_aus_ids("1002", "73bf", "1da2", "438e", "c1"), "Radeon RX 6800 XT")

    def test_amdgpu_ids_come_first(self):
        from cpuinfo.gpu import drm
        self.aendere("usr/share/libdrm/amdgpu.ids", "1.0.0\n73BF,\tC1,\tAMD Radeon RX 6800 XT\n73BF,\tC0,\tAMD Radeon RX 6900 XT")
        self.assertEqual(drm.name_aus_ids("1002", "73bf", "1da2", "438e", "c0"), "AMD Radeon RX 6900 XT")

    def test_compressed_database(self):
        from cpuinfo.gpu import drm
        with open(self.pfad("usr/share/hwdata/pci.ids"), "rb") as quelle:
            inhalt = quelle.read()
        self.entferne("usr/share/hwdata/pci.ids")
        self.aendere("usr/share/misc/pci.ids.gz", gzip.compress(inhalt))
        self.assertEqual(drm.name_aus_ids(*self.IRIS), "Iris Xe Graphics")
        self.aendere("usr/share/misc/pci.ids.gz", b"\x1f\x8bnot a gzip file")
        os.utime(self.pfad("usr/share/misc/pci.ids.gz"), (5, 5))
        self.assertIsNone(drm.name_aus_ids(*self.IRIS))

    def test_search_runs_once(self):
        from cpuinfo import paths
        from cpuinfo.gpu import drm
        drm.name_aus_ids(*self.IRIS)
        self.assertTrue(os.path.isfile(os.path.join(paths.cache_dir(), "gpu-names.json")))
        drm._zuruecksetzen()
        with mock.patch.object(drm, "_aus_pci_ids", side_effect=AssertionError("searched again")):
            self.assertEqual(drm.name_aus_ids(*self.IRIS), "Iris Xe Graphics")
        os.utime(self.pfad("usr/share/hwdata/pci.ids"), (5, 5))         # an updated database is searched again
        with mock.patch.object(drm, "_aus_pci_ids", return_value="new") as suche:
            self.assertEqual(drm.name_aus_ids(*self.IRIS), "new")
        suche.assert_called_once()

    def test_damaged_cache(self):
        from cpuinfo import paths
        from cpuinfo.gpu import drm
        for inhalt in ("[1, 2]", "{", '{"a": 5}'):
            os.makedirs(paths.cache_dir(), exist_ok=True)
            with open(os.path.join(paths.cache_dir(), "gpu-names.json"), "w", encoding="utf-8") as datei:
                datei.write(inhalt)
            drm._zuruecksetzen()
            self.assertEqual(drm.name_aus_ids(*self.IRIS), "Iris Xe Graphics")

    def test_name_without_database(self):
        self.entferne("usr/share/hwdata/pci.ids")
        self.entferne("proc/driver")
        self.assertEqual([k.name for k in self.karten()], ["NVIDIA GPU (10de:25a2)", "Intel GPU (8086:46a6)"])
        self.assertEqual([g.name for g in self.gpus()], ["NVIDIA GPU (10de:25a2)", "Intel GPU (8086:46a6)"])

    def test_short_names(self):
        from cpuinfo.gpu.drm import kurznamen
        for lang, kurz in (
                (["NVIDIA GeForce RTX 3060"], ["RTX 3060"]),
                (["AMD Radeon RX 6800 XT", "AMD Radeon 780M Graphics"], ["Radeon RX 6800 XT", "Radeon 780M"]),
                (["NVIDIA RTX A6000"] * 3, ["RTX A6000 #1", "RTX A6000 #2", "RTX A6000 #3"]),
                (["Intel(R) Arc(TM) A770 Graphics"], ["Arc A770"]),
                (["NVIDIA GPU (10de:2504)"], ["NVIDIA GPU (10de:2504)"]),
                ([], [])):
            self.assertEqual(kurznamen(lang), kurz)
        self.assertEqual(len(set(kurznamen(["NVIDIA GeForce GT 1030", "GeForce GT 1030"]))), 2)


class Baum(Basis):
    """Platform devices: names from the device tree, display controllers."""
    MASCHINE = "arm_sbc"

    def test_display_controller_is_hidden_behind_the_gpu(self):
        self.assertEqual([k.id for k in self.karten()], ["fb000000.gpu"])

    def test_display_controller_alone_stays(self):
        self.entferne("sys/class/drm/card1")
        self.assertEqual([(k.id, k.art) for k in self.karten()], [("display-subsystem", "soc")])

    def test_names(self):
        from cpuinfo.gpu.drm import _name_aus_baum
        for namen, erwartet in ((["arm,mali-g610"], "Mali-G610"), (["qcom,adreno-618.0", "qcom,adreno"], "Adreno 618"),
                                (["rockchip,rk3588-mali", "arm,mali-valhall-csf"], "Mali (RK3588)"),
                                (["allwinner,sun50i-h6-mali", "arm,mali-t720"], "Mali-T720"),
                                (["brcm,2711-v3d"], "VideoCore (V3D)"), (["acme,x1"], "x1"), ([], None)):
            felder = {f"OF_COMPATIBLE_{n}": name for n, name in enumerate(namen)}
            self.assertEqual(_name_aus_baum(felder), erwartet)


if __name__ == "__main__":
    unittest.main()
