"""cpu_topo.py: cores, sockets and core kinds of every fixture machine, CPU model, virtual machines."""

from __future__ import annotations

import sys
import unittest

from . import fake

CPU = "sys/devices/system/cpu"
LINUX = sys.platform.startswith("linux")


@unittest.skipUnless(LINUX, "the package runs on Linux only")
class Basis(fake.Maschine):
    NUR = ("base", "cpu")

    def setUp(self):
        if not self.MASCHINE:
            self.skipTest("base class")
        super().setUp()
        from cpuinfo import cpu_topo
        self.topo = cpu_topo

    def arten(self) -> str:
        return "".join(k.art for k in self.topo.lies_topologie())


class Server(Basis):
    MASCHINE = "server_multi_gpu"

    def test_core_ids_repeat_but_cores_do_not(self):
        kerne = self.topo.lies_topologie()
        self.assertEqual(len(kerne), 32)
        self.assertEqual(len({k.schluessel for k in kerne}), 32)
        self.assertEqual([k.paket for k in kerne], [0] * 16 + [1] * 16)
        self.assertEqual([k.kern_id for k in kerne], list(range(16)) * 2)
        self.assertEqual((kerne[0].threads, kerne[16].threads), ([0, 32], [16, 48]))
        self.assertEqual(sorted(t for k in kerne for t in k.threads), list(range(64)))
        self.assertEqual({k.l3 for k in kerne}, {0, 16})

    def test_without_sibling_lists_the_socket_and_core_id_decide(self):
        for cpu in range(64):
            self.entferne(f"{CPU}/cpu{cpu}/topology/thread_siblings_list")
        kerne = self.topo.lies_topologie()
        self.assertEqual([k.threads for k in kerne], [[c, c + 32] for c in range(32)])

    def test_sparse_package_ids_become_a_dense_index(self):
        for cpu in list(range(16, 32)) + list(range(48, 64)):
            self.aendere(f"{CPU}/cpu{cpu}/topology/physical_package_id", 5)
        kerne = self.topo.lies_topologie()
        self.assertEqual({(k.paket, k.paket_id) for k in kerne}, {(0, 0), (1, 5)})

    def test_unknown_package_id(self):
        for cpu in range(64):
            self.aendere(f"{CPU}/cpu{cpu}/topology/physical_package_id", -1)
        self.assertEqual({k.paket for k in self.topo.lies_topologie()}, {0})


class Hybrid(Basis):
    MASCHINE = "intel_nvidia_kraken"

    def test_kinds_and_names(self):
        kerne = self.topo.lies_topologie()
        self.assertEqual(self.arten(), "P" * 8 + "E" * 4)
        self.assertEqual(self.topo.namen(kerne), [f"P{n}" for n in range(8)] + [f"E{n}" for n in range(4)])
        self.assertEqual((kerne[4].max_khz, kerne[8].kern_id, kerne[8].threads), (5000000, 36, [16]))

    def test_low_power_cores(self):
        self.aendere("sys/devices/cpu_atom/cpus", "16-17")
        self.aendere("sys/devices/cpu_lowpower/cpus", "18-19")
        self.assertEqual(self.arten(), "P" * 8 + "EELL")

    def test_malformed_lists_do_not_raise(self):
        self.aendere("sys/devices/cpu_atom/cpus", "16-,x")
        self.aendere(f"{CPU}/cpu3/topology/thread_siblings_list", "2-?")
        self.assertIn(3, [t for k in self.topo.lies_topologie() for t in k.threads])

    def test_model_is_read_once(self):
        from cpuinfo import sysfs
        self.assertEqual(self.topo.kennung(), ("12th Gen Intel(R) Core(TM) i7-12700KF", "intel", 6))
        vorher = sysfs.ZAEHLER["open"]
        self.topo.kennung()
        self.topo.feste_mhz()
        self.assertEqual(sysfs.ZAEHLER["open"], vorher)
        self.assertIsNone(self.topo.umgebung())


class Arm(Basis):
    MASCHINE = "arm_sbc"

    def test_three_capacity_groups(self):
        self.assertEqual(self.arten(), "EEEEMMPP")
        self.assertEqual(self.topo.namen(self.topo.lies_topologie()), ["E0", "E1", "E2", "E3", "M0", "M1", "P0", "P1"])

    def test_binned_clusters_of_the_same_core_are_one_kind(self):
        for cpu in (4, 5):
            self.aendere(f"{CPU}/cpu{cpu}/cpu_capacity", 1003)
        self.assertEqual(self.arten(), "EEEEPPPP")

    def test_equal_capacity_is_no_difference(self):
        for cpu in range(8):
            self.aendere(f"{CPU}/cpu{cpu}/cpu_capacity", 1024)
        self.assertEqual(self.arten(), "C" * 8)

    def test_model_name_fallbacks(self):
        self.assertEqual(self.topo.kennung(), ("Radxa ROCK 5B", "arm", None))
        self.entferne("sys/firmware/devicetree/base/model")
        self.neu()
        self.assertEqual(self.topo.kennung()[0], "ARM Cortex-A76 + A55")
        self.aendere("sys/class/dmi/id/product_name", "Example Server 1")
        self.neu()
        self.assertEqual(self.topo.kennung()[0], "Example Server 1")
        self.aendere("sys/class/dmi/id/product_name", "To Be Filled By O.E.M.")
        self.aendere("proc/cpuinfo", "processor : 0\nCPU implementer : 0x99\nCPU part : 0x123")
        self.neu()
        from cpuinfo import i18n
        self.addCleanup(i18n.setze_sprache, i18n.SPRACHE)
        for sprache, name in (("en", "Unknown CPU"), ("de", "Unbekannte CPU")):
            i18n.setze_sprache(sprache)
            self.assertEqual(self.topo.kennung(), (name, "arm", None))

    def neu(self):
        from cpuinfo import paths
        paths.setze_wurzel(self.wurzel)

    def test_policies(self):
        self.assertEqual([cpus for _, cpus in self.topo.cpufreq_regler()], [[0, 1, 2, 3], [4, 5], [6, 7]])


class DichteKerne(Basis):
    MASCHINE = "amd_dense"

    def test_two_clusters_with_their_own_cache(self):
        self.assertEqual(self.arten(), "PPPP" + "E" * 8)

    def test_shared_cache_proves_nothing(self):
        for cpu in range(24):
            self.aendere(f"{CPU}/cpu{cpu}/cache/index3/shared_cpu_list", "0-23")
        self.assertEqual(self.arten(), "C" * 12)

    def test_small_or_many_steps_are_preferred_cores(self):
        for cpu in range(24):
            self.aendere(f"{CPU}/cpufreq/policy{cpu}/cpuinfo_max_freq", 4500000 + 50000 * (cpu % 12))
        self.assertEqual(self.arten(), "C" * 12)

    def test_three_clusters_are_not_two(self):
        for cpu in (3, 15):
            self.aendere(f"{CPU}/cpufreq/policy{cpu}/cpuinfo_max_freq", 2000000)
        self.assertEqual(self.arten(), "C" * 12)


class Virtuell(Basis):
    MASCHINE = "vm_bare"

    def test_a_socket_per_cpu_is_one_flat_list(self):
        self.assertEqual(self.topo.umgebung(), "vm")
        kerne = self.topo.lies_topologie()
        self.assertEqual([(k.paket, k.threads) for k in kerne], [(0, [n]) for n in range(4)])

    def test_real_sockets_stay(self):
        self.aendere("proc/cpuinfo", "processor : 0\nvendor_id : GenuineIntel\nmodel name : Old Xeon\nflags : fpu")
        for name in ("sys_vendor", "product_name", "chassis_vendor"):
            self.aendere(f"sys/devices/virtual/dmi/id/{name}", "Example")
        self.assertIsNone(self.topo.umgebung())
        self.assertEqual([k.paket for k in self.topo.lies_topologie()], [0, 1, 2, 3])

    def test_container_and_wsl(self):
        self.aendere("run/.containerenv", "")
        self.assertEqual(self.topo.umgebung(), "container")
        self.entferne("run/.containerenv")
        self.aendere("proc/cpuinfo", "processor : 0")
        for name in ("sys_vendor", "product_name"):
            self.entferne(f"sys/devices/virtual/dmi/id/{name}")
        from cpuinfo import paths
        paths.setze_wurzel(self.wurzel)
        self.assertIsNone(self.topo.umgebung())
        self.aendere("proc/sys/kernel/osrelease", "6.6.87.2-microsoft-standard-WSL2")
        self.assertEqual(self.topo.umgebung(), "vm")

    def test_no_sysfs_at_all(self):
        self.entferne("sys/devices/system/cpu")
        self.assertEqual([k.threads for k in self.topo.lies_topologie()], [[0], [1], [2], [3]])
        self.entferne("proc/stat")
        self.assertEqual([k.threads for k in self.topo.lies_topologie()], [[0]])
        self.assertEqual(self.topo.online_text(), "")


class Verschwunden(Basis):
    MASCHINE = "intel_offline"

    def test_cpu_without_topology_is_skipped(self):
        self.assertEqual(self.topo.online_text(), "0-3")
        self.assertEqual([k.threads for k in self.topo.lies_topologie()], [[0, 2], [1]])


class Namen(Basis):
    MASCHINE = "many_cpus"

    def test_names_stay_short_in_both_languages(self):
        from cpuinfo import i18n
        self.addCleanup(i18n.setze_sprache, i18n.SPRACHE)
        kerne = self.topo.lies_topologie()
        self.assertEqual(len(kerne), 128)
        for sprache, erster, letzter in (("en", "C0", "C127"), ("de", "K0", "K127")):
            i18n.setze_sprache(sprache)
            namen = self.topo.namen(kerne)
            self.assertEqual((namen[0], namen[-1]), (erster, letzter))
            self.assertLessEqual(max(map(len, namen)), 4)


if __name__ == "__main__":
    unittest.main()
