"""power.py: RAPL on one and two sockets, counters that wrap, restart or are locked, AMD drivers, battery."""

from __future__ import annotations

import sys
import unittest

from . import fake
from .test_cpu import MASCHINEN

LINUX = sys.platform.startswith("linux")
RAPL = "sys/class/powercap/intel-rapl:"
UEBERLAUF = 262143328850


@unittest.skipUnless(LINUX, "the package runs on Linux only")
class Basis(fake.Maschine):
    NUR = ("base", "cpu")

    def setUp(self):
        if not self.MASCHINE:
            self.skipTest("base class")
        super().setUp()
        from cpuinfo import power
        self.zeit, self.power = 50.0, power

    def strom(self):
        return self.power.Strom(uhr=lambda: self.zeit)

    def verbrauche(self, zone, joule):
        datei = f"{RAPL}{zone}/energy_uj"
        with open(self.pfad(datei), encoding="ascii") as offen:
            stand = int(offen.read())
        self.aendere(datei, (stand + round(joule * 1e6)) % UEBERLAUF)


class JedeMaschine(Basis):
    def test_expected_facts(self):
        soll, s = self.erwartet("cpu"), self.strom()
        self.assertEqual((s.quelle, sorted(s.zaehler)), (soll["strom"], soll["zaehler"]))
        self.assertEqual((s.grenze, s.limit, s.nennwert), (soll["grenze"], soll["limit"], soll["nennwert"]))
        self.assertEqual(s.lesbar(), bool(soll["zaehler"]))
        s.messen()
        self.zeit += 1
        s.messen()
        if soll["strom"] is None:
            self.assertEqual((s.watt, s.arbeit), ({}, None))
        for name, watt in soll.get("watt", {}).items():
            self.assertAlmostEqual(s.watt[name], watt)
            self.assertAlmostEqual(s.joule[name], watt)
        self.assertEqual(s.watt.get("battery"), soll.get("batterie"))


for _maschine in MASCHINEN:
    globals()["Maschine_" + _maschine] = type("Maschine_" + _maschine, (JedeMaschine,), {"MASCHINE": _maschine})


class Referenz(Basis):
    MASCHINE = "intel_nvidia_kraken"

    def test_window_and_sum(self):
        s = self.strom()
        s.messen()
        self.assertEqual((s.watt, s.joule), ({}, {"package": 0.0, "core": 0.0}))
        self.verbrauche("0", 60)
        self.verbrauche("0:0", 45)
        self.zeit += 0.1
        s.messen()                              # too short a window
        self.assertEqual(s.watt, {})
        self.zeit += 1.9
        s.messen()
        self.assertAlmostEqual(s.watt["package"], 30)
        self.assertAlmostEqual(s.watt["core"], 22.5)
        self.assertAlmostEqual(s.fenster["package"], 60)
        self.zeit += 1
        self.verbrauche("0", 10)
        s.messen()
        self.assertAlmostEqual(s.joule["package"], 70)      # since the start, as the legacy callers expect
        self.assertAlmostEqual(s.arbeit, 45)                # the cores did not use more in the second window

    def test_wrap_and_restart(self):
        self.aendere(f"{RAPL}0/energy_uj", UEBERLAUF - 20_000_000)
        s = self.strom()
        s.messen()
        self.verbrauche("0", 50)
        self.zeit += 1
        s.messen()
        self.assertAlmostEqual(s.watt["package"], 50, places=3)
        self.zeit += 1
        self.aendere(f"{RAPL}0/energy_uj", 5)               # standby: the counter starts again
        s.messen()
        self.assertAlmostEqual(s.watt["package"], 50, places=3)
        self.assertAlmostEqual(s.joule["package"], 50, places=3)
        self.zeit += 1
        self.verbrauche("0", 12)
        s.messen()
        self.assertAlmostEqual(s.watt["package"], 12, places=3)

    def test_counter_without_a_range_never_goes_negative(self):
        self.entferne(f"{RAPL}0/max_energy_range_uj")
        s = self.strom()
        s.messen()
        self.zeit += 1
        self.aendere(f"{RAPL}0/energy_uj", 5)
        s.messen()
        self.assertNotIn("package", s.watt)


class Gesperrt(Basis):
    MASCHINE, VARIANTE = "intel_nvidia_kraken", "norapl"

    def test_present_but_locked_until_the_rule_exists(self):
        s = self.strom()
        for _ in range(2):
            s.messen()
            self.zeit += 1
        self.assertEqual((s.quelle, bool(s.zaehler), s.lesbar(), s.watt, s.arbeit), ("rapl", True, False, {}, None))
        for zone in ("intel-rapl:0", "intel-rapl:0/intel-rapl:0:0"):
            self.fehler(f"sys/devices/virtual/powercap/intel-rapl/{zone}/energy_uj", "read", None)
        self.assertTrue(s.lesbar())
        s.messen()
        self.verbrauche("0", 25)
        self.zeit += 1
        s.messen()
        self.assertAlmostEqual(s.watt["package"], 25)


class ZweiSockel(Basis):
    MASCHINE = "server_multi_gpu"

    def test_sockets_are_added(self):
        s = self.strom()
        s.messen()
        for zone, joule in (("0", 100), ("1", 80), ("0:0", 6), ("1:0", 5)):
            self.verbrauche(zone, joule)
        self.zeit += 1
        s.messen()
        self.assertAlmostEqual(s.watt["package"], 180)
        self.assertAlmostEqual(s.watt["dram"], 11)

    def test_no_half_sums(self):
        s = self.strom()
        s.messen()
        self.verbrauche("0", 100)
        self.verbrauche("1", 80)
        self.zeit += 1
        s.messen()
        self.verbrauche("0", 100)
        self.aendere(f"{RAPL}1/energy_uj", 7)       # one counter started again: 262 kJ in one second
        self.zeit += 1
        s.messen()
        self.assertAlmostEqual(s.watt["package"], 180)
        self.fehler("sys/devices/virtual/powercap/intel-rapl/intel-rapl:1/energy_uj", "read", "EACCES")
        self.zeit += 1
        s.messen()
        self.assertNotIn("package", s.watt)


class Laptop(Basis):
    MASCHINE = "laptop_igpu_dgpu"

    def test_psys_and_the_memory_mapped_copy_are_not_added(self):
        s = self.strom()
        s.messen()
        self.verbrauche("0", 20)
        self.verbrauche("1", 33)
        self.zeit += 1
        s.messen()
        self.assertAlmostEqual(s.watt["package"], 20)
        self.assertAlmostEqual(s.watt["psys"], 33)

    def test_memory_mapped_zone_alone(self):
        self.entferne("sys/class/powercap/intel-rapl:0")
        self.entferne("sys/class/powercap/intel-rapl:0:0")
        self.entferne("sys/class/powercap/intel-rapl:0:1")
        s = self.strom()
        self.assertEqual((s.quelle, list(s.zaehler), s.limit), ("rapl", ["package"], 28.0))
        self.assertIn("intel-rapl-mmio:0", s.zaehler["package"][0].pfad)

    def test_battery(self):
        bat = "sys/class/power_supply/BAT0/"
        s = self.strom()
        s.messen()
        self.assertAlmostEqual(s.watt["battery"], 11.35)
        self.entferne(bat + "power_now")
        self.aendere(bat + "current_now", -800000)
        self.zeit += 3
        s.messen()
        self.assertAlmostEqual(s.watt["battery"], 11.35)    # asked only every 5 s
        self.zeit += 3
        s.messen()
        self.assertAlmostEqual(s.watt["battery"], 0.8 * 15.48)
        self.aendere(bat + "status", "Charging")
        self.zeit += 6
        s.messen()
        self.assertNotIn("battery", s.watt)


class AmdRapl(Basis):
    MASCHINE = "amd_radeon_corsair"

    def test_idle_baseline_for_the_share_of_processes(self):
        s = self.strom()
        s.messen(50)
        for joule, last in ((90, 60), (30, 1), (25, 2), (40, 2), (75, 80)):
            self.verbrauche("0", joule)
            self.zeit += 1
            s.messen(last)
        self.assertAlmostEqual(s.leerlauf, 25)
        # 90 with an unknown baseline, 0 while it is learned, 15 above it, 50 above it
        self.assertAlmostEqual(s.arbeit, 90 + 0 + 0 + 15 + 50)
        self.assertNotIn("core", s.watt)                    # the zone counts a single core


class AmdEnergie(Basis):
    MASCHINE = "amd_1800x"

    def test_socket_counters(self):
        s = self.strom()
        s.messen()
        self.aendere("sys/class/hwmon/hwmon1/energy2_input", 900000000 + 37000000)
        self.zeit += 1
        s.messen()
        self.assertAlmostEqual(s.watt["package"], 37)


class Spannungsregler(Basis):
    MASCHINE = "amd_zenpower"

    def test_energy_is_integrated(self):
        s = self.strom()
        s.messen()
        self.assertAlmostEqual(s.watt["package"], 41)       # a power reading needs no window
        self.zeit += 2
        s.messen()
        self.assertAlmostEqual(s.joule["package"], 82)
        self.assertAlmostEqual(s.arbeit, 63)
        self.fehler("sys/devices/pci0000:00/0000:00:18.3/hwmon/hwmon0/power1_input", "read", "ENODATA")
        s.messen()
        self.assertEqual(s.watt, {})


del JedeMaschine


if __name__ == "__main__":
    unittest.main()
