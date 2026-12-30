"""Intel graphics: i915 and xe, utilisation from fdinfo or idle residency, power from counters."""

from __future__ import annotations

import unittest

from .test_gpu_drm import Basis

IRIS = "sys/devices/pci0000:00/0000:00:02.0/drm/card1"
ARC = "sys/devices/pci0000:00/0000:00:01.0/0000:03:00.0"


class Iris(Basis):
    MASCHINE = "laptop_igpu_dgpu"

    def iris(self, **benannte):
        return self.gpus(**benannte)[1]

    def test_expected_values(self):
        self.vergleiche(self.gpus())

    def test_active_time_from_the_idle_counter(self):
        gpu = self.iris()
        self.assertEqual((gpu.auslastung, gpu.auslastung_art), (None, "active"), "no difference yet")
        self.aendere(f"{IRIS}/gt/gt0/rc6_residency_ms", 6480000 + 750)
        self.takt(gpu)
        self.assertEqual((gpu.auslastung, gpu.auslastung_art), (25, "active"))
        self.aendere(f"{IRIS}/gt/gt0/rc6_residency_ms", 6480000 + 3000)     # more idle than time has passed
        self.takt(gpu)
        self.assertEqual(gpu.auslastung, 0)
        self.aendere(f"{IRIS}/gt/gt0/rc6_residency_ms", 10)                 # counter started again
        self.takt(gpu)
        self.assertIsNone(gpu.auslastung)

    def test_fdinfo_wins_while_it_is_fresh(self):
        gpu = self.iris()
        gpu.fdinfo_setzen({1500: (30.0, 1000, "G")}, 30, 5, 0, 4096)
        self.takt(gpu)
        self.assertEqual((gpu.auslastung, gpu.decoder, gpu.encoder, gpu.vram), (30, 5, 0, 4096))
        self.assertEqual(gpu.auslastung_art, "own", "the fixture's user is not root")
        self.takt(gpu, 10.0)
        self.assertEqual((gpu.auslastung_art, gpu.decoder), ("active", None))

    def test_root_sees_the_whole_load(self):
        self.aendere("fake/uid", 0)
        gpu = self.iris()
        gpu.fdinfo_setzen({}, 30, 0, 0, 0)
        self.assertEqual(gpu.auslastung_art, "load")

    def test_power_of_the_processor_domain(self):
        gefragt = []

        def cpu_watt(name):
            gefragt.append(name)
            return 3.5
        self.assertEqual(self.iris(cpu_watt=cpu_watt).watt, 3.5)
        self.assertEqual(set(gefragt), {"uncore"})
        self.assertIsNone(self.iris(cpu_watt=lambda name: None).watt)

    def test_files_of_older_kernels(self):
        self.entferne(f"{IRIS}/gt")
        gpu = self.iris()
        self.assertEqual((gpu.takt, gpu.takt_max), (650, 1400))
        self.aendere(f"{IRIS}/power/rc6_residency_ms", 6480000 + 500)
        self.takt(gpu)
        self.assertEqual(gpu.auslastung, 50)

    def test_without_any_of_the_files(self):
        self.entferne(f"{IRIS}/gt")
        for name in ("gt_act_freq_mhz", "gt_RP0_freq_mhz", "power"):
            self.entferne(f"{IRIS}/{name}")
        gpu = self.iris()
        self.takt(gpu, langsam=True)
        self.assertEqual((gpu.takt, gpu.takt_max, gpu.auslastung, gpu.watt), (None, None, None, None))


class Arc(Basis):
    MASCHINE = "intel_arc_xe"

    def test_expected_values(self):
        self.vergleiche([self.gpu()])

    def test_power_from_the_energy_counter(self):
        gpu = self.gpu()
        self.assertIsNone(gpu.watt, "no difference yet")
        self.aendere(f"{ARC}/hwmon/hwmon10/energy1_input", 500000000 + 2 * 145500000)
        self.takt(gpu, 2.0)
        self.assertAlmostEqual(gpu.watt, 145.5)
        self.aendere(f"{ARC}/hwmon/hwmon10/energy1_input", 1000)
        self.takt(gpu)
        self.assertIsNone(gpu.watt, "the counter started again")

    def test_only_the_package_has_a_counter(self):
        for name in ("energy1_input", "power1_max"):
            self.entferne(f"{ARC}/hwmon/hwmon10/{name}")
        gpu = self.gpu()
        self.assertIsNone(gpu.watt_grenze, "0 means that no limit is set")
        self.aendere(f"{ARC}/hwmon/hwmon10/energy2_input", 400000000 + 99000000)
        self.takt(gpu)
        self.assertAlmostEqual(gpu.watt, 99.0)

    def test_active_time(self):
        gpu = self.gpu()
        self.aendere(f"{ARC}/tile0/gt0/gtidle/idle_residency_ms", 900000 + 900)
        self.takt(gpu)
        self.assertEqual((gpu.auslastung, gpu.auslastung_art), (10, "active"))


if __name__ == "__main__":
    unittest.main()
