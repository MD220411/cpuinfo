"""cpu_temp.py: the chain of temperature sources, its thresholds and what counts as a reading."""

from __future__ import annotations

import sys
import unittest

from . import fake

LINUX = sys.platform.startswith("linux")
INTEL, ZEN = "Intel(R) Core(TM) i5-9400F", "AMD Ryzen 7 5800X 8-Core Processor"


@unittest.skipUnless(LINUX, "the package runs on Linux only")
class Basis(fake.Maschine):
    NUR = ("base", "cpu")

    def setUp(self):
        if not self.MASCHINE:
            self.skipTest("base class")
        super().setUp()
        from cpuinfo import cpu_temp, cpu_topo
        self.modul, self.topo = cpu_temp, cpu_topo

    def finde(self, warn=None, crit=None, modell=None, familie=None):
        name, _, gelesen = self.topo.kennung()
        cfg = {"cpu": {"warn": warn, "crit": crit}}
        return self.modul.finde(self.topo.lies_topologie(), modell or name, familie or gelesen, cfg, True)

    def chip(self, n, name, **dateien):
        """Adds a platform chip: chip(5, 'nct6798', temp1_input=41000, temp1_label='CPUTIN')."""
        geraet = f"sys/devices/platform/{name}.{n}"
        for datei, wert in dateien.items():
            self.aendere(f"{geraet}/hwmon/hwmon{n}/{datei}", wert)
        self.aendere(f"{geraet}/hwmon/hwmon{n}/name", name)
        self.verknuepfe(f"{geraet}/hwmon/hwmon{n}/device", "../..")
        self.verknuepfe(f"sys/class/hwmon/hwmon{n}", f"../../devices/platform/{name}.{n}/hwmon/hwmon{n}")

    def zone(self, n, art, temp, *punkte):
        ordner = f"sys/class/thermal/thermal_zone{n}"
        self.aendere(f"{ordner}/type", art)
        self.aendere(f"{ordner}/temp", temp)
        for i, (name, wert) in enumerate(punkte):
            self.aendere(f"{ordner}/trip_point_{i}_type", name)
            self.aendere(f"{ordner}/trip_point_{i}_temp", wert)

    def schwellen(self, t):
        return t.warm, t.kritisch, t.kritisch_geraten


class Coretemp(Basis):
    MASCHINE = "intel_nvidia_kraken"

    def test_fast_zone_and_per_core_sensors(self):
        t = self.finde()
        self.assertEqual((t.quelle, t.verlaesslich, len(t.paket), len(t.schnell), len(t.kerne)), ("coretemp", True, 1, 1, 12))
        self.assertEqual(t.schnell_temp(), 45.0)        # the zone, not coretemp's cached 48
        self.assertEqual(t.kerne[8].milli(), 46.0)      # Core 16 is the core of CPU 8
        self.assertEqual(self.schwellen(t), (80, 100, False))
        self.assertTrue(t.betriebspunkt)

    def test_fast_zone_fails_then_the_package_sensor_answers(self):
        t = self.finde()
        self.fehler("sys/class/thermal/thermal_zone0/temp", "read", "ENODATA")
        self.assertEqual((t.schnell_temp(), t.fehlend), (48.0, 0))
        self.fehler("sys/devices/platform/coretemp.0/hwmon/hwmon0/temp1_input", "read", "EIO")
        self.assertEqual((t.schnell_temp(), t.fehlend), (None, 1))

    def test_settings_are_clamped(self):
        self.assertEqual(self.schwellen(self.finde(crit=120)), (80, 100, False))        # never above the driver's value
        self.assertEqual(self.schwellen(self.finde(crit=90)), (80, 90, False))
        self.assertFalse(self.finde(crit=90).betriebspunkt)
        self.assertEqual(self.schwellen(self.finde(warn=99)), (97, 100, False))
        self.assertEqual(self.schwellen(self.finde(warn=60, crit=70)), (60, 70, False))
        self.assertEqual(self.schwellen(self.finde(crit=75)), (72, 75, False))
        for leer in ({}, None, {"cpu": None}):
            t = self.modul.finde(self.topo.lies_topologie(), INTEL, 6, leer)
            self.assertEqual(self.schwellen(t), (80, 100, False))

    def test_driver_without_usable_limits(self):
        basis = "sys/devices/platform/coretemp.0/hwmon/hwmon0/temp1_"
        self.aendere(basis + "crit", 0)
        self.assertEqual(self.schwellen(self.finde()), (80, 100, True))
        self.entferne(basis + "crit")
        self.aendere(basis + "max", 100000)             # not 3 below the critical value: useless as a warning
        t = self.finde()
        self.assertEqual(self.schwellen(t), (85, 100, True))
        self.assertFalse(t.betriebspunkt)
        self.assertEqual(self.schwellen(self.finde(crit=120)), (85, 105, True))


class ZweiSockel(Basis):
    MASCHINE = "server_multi_gpu"

    def test_both_sockets_count(self):
        t = self.finde()
        self.assertEqual((len(t.paket), len(t.schnell), len(t.kerne)), (2, 2, 32))
        self.assertEqual(t.schnell_temp(), 62.0)
        # Core 3 exists twice: 54 degrees on socket 0, 61 on socket 1
        self.assertEqual((t.kerne[3].milli(), t.kerne[19].milli()), (54.0, 61.0))
        self.assertEqual(t.regel_temp(), 61.0)          # a fan curve must not follow the cooler socket

    def test_one_socket_goes_silent(self):
        t = self.finde()
        self.fehler("sys/class/thermal/thermal_zone1/temp", "read", "EIO")
        self.assertEqual((t.schnell_temp(), t.fehlend), (61.0, 0))
        self.fehler("sys/devices/platform/coretemp.1/hwmon/hwmon1/temp1_input", "read", "EIO")
        self.assertEqual((t.schnell_temp(), t.fehlend), (55.0, 1))

    def test_lowest_limit_of_all_sockets(self):
        self.aendere("sys/devices/platform/coretemp.1/hwmon/hwmon1/temp1_crit", 88000)
        self.assertEqual(self.schwellen(self.finde()), (83, 88, False))

    def test_a_missing_zone_makes_the_fast_path_incomplete(self):
        self.entferne("sys/class/thermal/thermal_zone0")
        t = self.finde()
        self.assertEqual((t.schnell, t.schnell_temp()), ([], 61.0))


class Amd(Basis):
    MASCHINE = "amd_radeon_corsair"

    def test_tctl_and_core_complex(self):
        t = self.finde()
        self.assertEqual((t.quelle, t.verlaesslich, t.kerne), ("k10temp", True, {}))
        self.assertEqual([(g.label, g.lies(), g.cpus) for g in t.gruppen], [("CCD1", 47.5, list(range(16)))])
        self.assertEqual(self.schwellen(t), (80, 90, True))
        self.assertEqual(self.schwellen(self.finde(crit=120)), (80, 105, True))

    def test_table_of_zen_limits(self):
        for modell, grad in {
                "AMD Ryzen Threadripper 1950X 16-Core Processor": 68, "AMD Ryzen Threadripper 2990WX 32-Core Processor": 68,
                "AMD Ryzen Threadripper 3970X 32-Core Processor": 95, "AMD Ryzen Threadripper PRO 5995WX 64-Cores": 95,
                "AMD Ryzen 5 5600X 6-Core Processor": 90, "AMD Ryzen 9 5950X 16-Core Processor": 90,
                "AMD Ryzen 7 5800X3D 8-Core Processor": 90, "AMD Ryzen 7 7800X3D 8-Core Processor": 89,
                "AMD Ryzen 9 7945HX3D with Radeon Graphics": 89, "AMD Ryzen 9 7950X 16-Core Processor": 95,
                "AMD Ryzen 7 5800H with Radeon Graphics": 100, "AMD Ryzen 7 PRO 4750U with Radeon Graphics": 100,
                "AMD Ryzen 7 7840HS w/ Radeon 780M Graphics": 100, "AMD Ryzen 9 5900HX with Radeon Graphics": 100,
                "AMD Ryzen AI 9 HX 370 w/ Radeon 890M": 100, "AMD Ryzen 5 5600G with Radeon Graphics": 95,
                "AMD Ryzen 7 3700X 8-Core Processor": 95, "AMD EPYC 7H12 64-Core Processor": 95,
                "AMD EPYC 9754 128-Core Processor": 95}.items():
            with self.subTest(modell=modell):
                self.assertEqual(self.modul.zen_grenze(modell), grad)

    def test_zen_without_its_driver_keeps_its_limit(self):
        self.entferne("sys/class/hwmon/hwmon0")
        t = self.finde(modell="AMD Ryzen Threadripper 2950X 16-Core Processor", familie=23)
        self.assertEqual((t.quelle, t.verlaesslich) + self.schwellen(t), (None, False, 58, 68, True))


class AlteThreadripper(Basis):
    MASCHINE = "amd_threadripper"

    def test_tdie_counts_and_tctl_controls(self):
        t = self.finde()
        self.assertEqual((t.schnell_temp(), t.regel.milli(), t.regel_temp()), (43.5, 68.0, 68.0))
        self.assertEqual(self.schwellen(t), (58, 68, True))
        self.assertEqual(t.gruppen, [])


class Zenpower(Basis):
    MASCHINE = "amd_zenpower"

    def test_channels_by_label(self):
        t = self.finde()
        self.assertEqual((t.quelle, t.schnell_temp(), len(t.paket)), ("zenpower", 55.125, 1))
        self.assertEqual([(g.label, g.cpus) for g in t.gruppen], [("CCD1", []), ("CCD2", [])])   # 2 sensors, 4 L3 groups


class VorZen(Basis):
    MASCHINE = "amd_prezen"

    def test_unlabelled_channel(self):
        t = self.finde()
        self.assertEqual((t.quelle, t.schnell_temp()) + self.schwellen(t), ("k10temp", 21.25, 60, 70, True))
        self.aendere("sys/class/hwmon/hwmon0/temp1_crit", 90000)
        self.assertEqual(self.schwellen(self.finde()), (80, 90, False))


class AlterIntel(Basis):
    MASCHINE = "intel_offline"

    def test_no_package_sensor(self):
        t = self.finde()
        self.assertEqual((len(t.paket), t.schnell_temp(), sorted(t.kerne)), (2, 41.0, [0, 1]))
        self.assertEqual(self.schwellen(t), (89, 105, False))


class Zonen(Basis):
    MASCHINE = "arm_sbc"

    def test_groups_and_trip_points(self):
        t = self.finde()
        self.assertEqual([g.label for g in t.gruppen], ["soc", "bigcore0", "bigcore1", "littlecore"])   # not the npu
        self.assertEqual((t.quelle, t.verlaesslich, t.schnell_temp()), ("zone", True, 43.5))
        self.assertEqual(self.schwellen(t), (75, 115, False))
        self.zone(7, "gpu-thermal", 80000)
        self.zone(8, "cpu-ddr-thermal", 81000)
        self.assertEqual(self.finde().schnell_temp(), 43.5)

    def test_zones_without_trip_points(self):
        for n in range(4):
            for i in range(3):
                self.entferne(f"sys/devices/virtual/thermal/thermal_zone{n}/trip_point_{i}_type")
        self.assertEqual(self.schwellen(self.finde()), (70, 85, True))

    def test_zones_that_are_off_or_dead_do_not_count(self):
        self.aendere("sys/class/thermal/thermal_zone1/mode", "disabled")
        self.aendere("sys/class/thermal/thermal_zone2/temp", 0)
        self.fehler("sys/class/thermal/thermal_zone3/temp", "read", "EINVAL")
        self.assertEqual([g.label for g in self.finde().gruppen], ["soc"])


class OhneTreiber(Basis):
    """The virtual machine has no sensor of its own; every weaker source is added by hand."""
    MASCHINE = "vm_bare"

    def test_nothing(self):
        t = self.finde()
        self.assertEqual((t.quelle, t.verlaesslich, t.paket, t.schnell_temp(), t.regel_temp()), (None, False, [], None, None))
        self.assertEqual(self.schwellen(t), (85, 100, True))
        self.assertEqual(self.schwellen(self.finde(modell="Some CPU", familie=None))[1], 100)    # vendor from /proc/cpuinfo
        self.assertEqual(self.modul.grund(), "vm")

    def test_package_zone_without_coretemp(self):
        self.zone(0, "x86_pkg_temp", 51000, ("passive", -274000))
        t = self.finde()
        self.assertEqual((t.quelle, t.verlaesslich, t.gruppen, t.schnell_temp()), ("zone", True, [], 51.0))
        self.assertEqual(self.schwellen(t), (85, 100, True))

    def test_board_sensors_in_order(self):
        self.zone(0, "acpitz", 40000)
        self.assertEqual((self.finde().quelle, self.finde().verlaesslich), ("acpitz", False))
        self.chip(3, "nct6798", temp1_input=36000, temp1_label="SYSTIN", temp2_input=52000, temp2_label="CPUTIN")
        t = self.finde()
        self.assertEqual((t.quelle, t.verlaesslich, t.schnell_temp()), ("board", False, 52.0))
        self.chip(4, "thinkpad", temp1_input=47000, temp1_label="CPU", temp2_input=60000, temp2_label="GPU")
        t = self.finde()
        self.assertEqual((t.quelle, t.verlaesslich, t.schnell_temp()), ("board", True, 47.0))
        self.chip(5, "nct6687", temp1_input=45000, temp1_label="PECI Agent 0")
        self.assertEqual(self.finde().schnell_temp(), 45.0)
        self.aendere("sys/class/hwmon/hwmon5/temp1_input", 0)           # nothing connected
        self.assertEqual(self.finde().schnell_temp(), 47.0)

    def test_acpi_dummies(self):
        for milli in (27800, 16800, 0, -5000, 128000):
            self.zone(0, "acpitz", milli)
            self.assertIsNone(self.finde().quelle, milli)
        self.zone(0, "acpitz", 27900)
        t = self.finde()
        self.assertEqual(t.schnell_temp(), 27.9)
        self.aendere("sys/class/thermal/thermal_zone0/temp", 27800)
        self.assertIsNone(t.schnell_temp())

    def test_old_drivers(self):
        self.chip(1, "k8temp", temp1_input=38000, temp2_input=44000)
        t = self.finde(modell="AMD Athlon(tm) 64 X2", familie=15)
        self.assertEqual((t.quelle, t.schnell_temp()) + self.schwellen(t), ("k8temp", 44.0, 60, 70, True))
        self.entferne("sys/class/hwmon/hwmon1")
        self.chip(2, "via_cputemp", temp1_input=39000, temp1_label="Core 0")
        t = self.finde(modell="VIA Nano")
        self.assertEqual((t.quelle, t.schnell_temp(), 0 in t.kerne), ("via_cputemp", 39.0, True))


class Plausibel(unittest.TestCase):
    def test_range(self):
        from cpuinfo.cpu_temp import plausibel
        for wert, gut in ((None, False), (0, False), (-40.0, False), (127.9, True), (128, False), (255, False),
                          (0.1, True), (27.8, True)):
            self.assertEqual(plausibel(wert), gut, wert)
        self.assertFalse(plausibel(27.8, (27.8, 16.8)))


if __name__ == "__main__":
    unittest.main()
