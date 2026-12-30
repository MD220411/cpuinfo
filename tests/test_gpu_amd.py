"""AMD cards: values, gpu_metrics tables, the PCIe link of the slot, processors with graphics, sleep."""

from __future__ import annotations

import struct
import unittest

from .test_gpu_drm import Basis, Lesungen

SLOT = "sys/devices/pci0000:00/0000:00:03.1/0000:0b:00.0"
KARTE = f"{SLOT}/0000:0c:00.0/0000:0d:00.0"
HWMON = f"{KARTE}/hwmon/hwmon10"


class Radeon(Basis):
    MASCHINE = "amd_radeon_corsair"

    def test_expected_values(self):
        self.vergleiche([self.gpu()])

    def test_fast_and_slow_values(self):
        gpu = self.gpu()
        self.aendere(f"{KARTE}/gpu_busy_percent", 12)
        self.aendere(f"{HWMON}/temp2_input", 70500)
        self.aendere(f"{HWMON}/fan1_input", 900)
        self.aendere(f"{HWMON}/power1_cap", 200000000)
        self.takt(gpu)
        self.assertEqual((gpu.auslastung, gpu.temp), (12, 70.5))
        self.assertEqual((gpu.drehzahl, gpu.watt_grenze), (1480, 272.0), "slow values wait")
        self.takt(gpu, langsam=True)
        self.assertEqual((gpu.drehzahl, gpu.watt_grenze), (900, 200.0))

    def test_blocking_file_is_never_read(self):
        lesungen = Lesungen(self)
        gpu = self.gpu()
        self.takt(gpu, langsam=True)
        self.assertFalse([p for p in lesungen.pfade if p.endswith("pcie_bw")])

    def test_replay_counter_is_a_difference(self):
        gpu = self.gpu()
        self.assertEqual(gpu.pcie_fehler, 0, "errors before the start do not count")
        self.aendere(f"{KARTE}/pcie_replay_count", 8)
        self.takt(gpu, langsam=True)
        self.assertEqual(gpu.pcie_fehler, 5)
        self.aendere(f"{KARTE}/pcie_replay_count", 1)       # driver reset
        self.takt(gpu, langsam=True)
        self.aendere(f"{KARTE}/pcie_replay_count", 2)
        self.takt(gpu, langsam=True)
        self.assertEqual(gpu.pcie_fehler, 6)

    def test_link_without_a_switch_on_the_card(self):
        for ort in (SLOT, f"{SLOT}/0000:0c:00.0"):
            self.aendere(f"{ort}/vendor", "0x1022")         # a bridge of the board, not of the card
        self.assertEqual(self.gpu().pcie, (4, 16))

    def test_missing_files_become_none(self):
        self.entferne(f"{KARTE}/hwmon")
        for name in ("gpu_metrics", "gpu_busy_percent", "mem_info_vram_used", "pp_dpm_sclk", "pcie_replay_count"):
            self.entferne(f"{KARTE}/{name}")
        gpu = self.gpu()
        self.takt(gpu, langsam=True)
        self.assertEqual([getattr(gpu, n) for n in ("temp", "watt", "takt", "takt_max", "auslastung", "vram", "luefter",
                                                    "pcie_fehler", "watt_grenze", "energie")][:9], [None] * 9)
        self.assertEqual((gpu.drossel_codes, gpu.luefter_liste, gpu.heiss, gpu.energie()), ([], [], 100, None))

    def test_unreadable_sensor(self):
        self.fehler(f"{HWMON}/temp2_input", "read", "EINVAL")
        gpu = self.gpu()
        self.assertEqual((gpu.temp, gpu.temp_hotspot), (52.0, None))

    def test_energy_is_integrated_in_watt_seconds(self):
        gpu = self.gpu()
        for _ in range(10):
            self.takt(gpu, 2.0)
        self.assertAlmostEqual(gpu.energie(), 236.0 * 20)

    def test_sleeping_card(self):
        gpu = self.gpu()
        self.aendere(f"{KARTE}/power/runtime_status", "suspended")
        lesungen = Lesungen(self)
        for _ in range(6):
            self.takt(gpu, langsam=True)
        self.assertTrue(gpu.schlaeft)
        self.assertEqual((gpu.temp, gpu.watt, gpu.pcie, gpu.luefter_liste), (None, None, None, []))
        self.assertEqual(set(lesungen.pfade), {f"/{KARTE}/power/runtime_status"})
        self.aendere(f"{KARTE}/power/runtime_status", "active")
        self.takt(gpu)
        self.assertEqual((gpu.temp, gpu.pcie), (61.0, (3, 16)), "slow values are there at once")

    def test_card_that_sleeps_at_the_start(self):
        self.aendere(f"{KARTE}/power/runtime_status", "suspended")
        lesungen = Lesungen(self)
        gpu = self.gpu()
        self.assertEqual((gpu.schlaeft, gpu.name, gpu.art), (True, "Radeon RX 6800 XT", "dgpu"))
        gelesen = {p.rpartition("/")[2] for p in lesungen.pfade if KARTE in p}
        self.assertLessEqual(gelesen, {"uevent", "revision", "boot_vga", "class", "runtime_status"})


class Prozessorgrafik(Basis):
    MASCHINE = "amd_apu"
    ORT = "sys/devices/pci0000:00/0000:00:08.1/0000:33:00.0"

    def test_expected_values(self):
        self.vergleiche([self.gpu()])

    def test_power_of_the_package_is_not_shown_as_gpu_power(self):
        tabelle = bytearray(open(self.pfad(f"{self.ORT}/gpu_metrics"), "rb").read())
        tabelle[46:48] = b"\xff\xff"                        # Renoir and others do not fill the field
        self.aendere(f"{self.ORT}/gpu_metrics", bytes(tabelle))
        self.assertIsNone(self.gpu().watt)

    def test_recognised_without_the_table(self):
        self.entferne(f"{self.ORT}/gpu_metrics")
        self.assertEqual(self.gpu().art, "igpu")


class Tabelle(unittest.TestCase):
    """lies_metrik(): only known versions of sufficient length."""

    def baue(self, form, inhalt, groesse, watt=None, drossel=None, laenge=None):
        from cpuinfo.gpu.amd import METRIK
        daten = bytearray(b"\xff" * groesse)
        daten[:4] = struct.pack("<HBB", groesse, form, inhalt)
        _, watt_ort, drossel_ort = METRIK.get((form, inhalt), (0, None, None))
        if watt is not None:
            daten[watt_ort:watt_ort + 2] = struct.pack("<H", watt)
        if drossel is not None:
            daten[drossel_ort:drossel_ort + 8] = struct.pack("<Q", drossel)
        return bytes(daten[:laenge])

    def test_versions(self):
        from cpuinfo.gpu.amd import lies_metrik
        nichts = {"watt": None, "drossel": None}
        self.assertEqual(lies_metrik(self.baue(1, 1, 96)), nichts)
        self.assertEqual(lies_metrik(self.baue(1, 3, 120, drossel=5)), {"watt": None, "drossel": 5})
        self.assertEqual(lies_metrik(self.baue(2, 1, 120, watt=4200)), {"watt": 4.2, "drossel": None})
        self.assertEqual(lies_metrik(self.baue(2, 2, 128, watt=0, drossel=1 << 40)), {"watt": 0.0, "drossel": 1 << 40})
        self.assertEqual(lies_metrik(self.baue(2, 4, 168)), nichts)
        self.assertEqual(lies_metrik(self.baue(2, 3, 160, watt=1000)), {"watt": 1.0, "drossel": None}, "longer is fine")

    def test_unknown_or_damaged(self):
        from cpuinfo.gpu.amd import lies_metrik
        for roh in (None, b"", b"\x78", self.baue(1, 0, 96), self.baue(1, 4, 200), self.baue(3, 0, 264),
                    self.baue(1, 3, 120, laenge=80), self.baue(2, 3, 100)):
            self.assertEqual(lies_metrik(roh), {})


if __name__ == "__main__":
    unittest.main()
