"""cpu.py: the Monitor on every fixture machine, load, clocks, throttling, sensors that freeze or vanish."""

from __future__ import annotations

import sys
import unittest

from . import fake

LINUX = sys.platform.startswith("linux")
MASCHINEN = ("intel_nvidia_kraken", "amd_radeon_corsair", "laptop_igpu_dgpu", "server_multi_gpu", "arm_sbc", "vm_bare",
             "amd_zenpower", "amd_1800x", "amd_threadripper", "amd_prezen", "amd_dense", "intel_offline", "rpi4",
             "many_cpus")


@unittest.skipUnless(LINUX, "the package runs on Linux only")
class Basis(fake.Maschine):
    NUR = ("base", "cpu")

    def setUp(self):
        if not self.MASCHINE:
            self.skipTest("base class")
        super().setUp()
        from cpuinfo import cpu, i18n
        self.addCleanup(i18n.setze_sprache, i18n.SPRACHE)
        i18n.setze_sprache("en")
        self.cpu, self.zeit = cpu, 1000.0

    def monitor(self, cfg=None):
        return self.cpu.Monitor(cfg, uhr=lambda: self.zeit)

    def stat(self) -> list:
        with open(self.pfad("proc/stat"), encoding="ascii") as datei:
            return datei.read().splitlines()

    def last(self, prozent, sekunden=1.0):
        """Lets the clock and the counters of /proc/stat advance: this many percent user time on every CPU."""
        self.zeit += sekunden
        zeilen = []
        for zeile in self.stat():
            teile = zeile.split()
            if teile and teile[0].startswith("cpu"):
                ticks = [int(t) for t in teile[1:]]
                ticks[0] += round(prozent * sekunden)
                ticks[3] += round((100 - prozent) * sekunden)
                zeile = " ".join([teile[0]] + [str(t) for t in ticks])
            zeilen.append(zeile)
        self.aendere("proc/stat", "\n".join(zeilen))

    def temperatur(self, grad):
        """All package sensors of the reference machine."""
        self.aendere("sys/class/thermal/thermal_zone0/temp", round(grad * 1000))
        self.aendere("sys/class/hwmon/hwmon0/temp1_input", round(grad * 1000))


class JedeMaschine(Basis):
    """The facts of expect_cpu.json; one class per machine is made below."""

    def test_expected_facts(self):
        soll, m = self.erwartet("cpu"), self.monitor()
        self.last(50)
        m.messen()
        namen = {k.name: k for k in m.kerne}
        self.assertEqual(len(namen), len(m.kerne), "names are unique")
        arten = {}
        for kern in m.kerne:
            arten[kern.art] = arten.get(kern.art, 0) + 1
        ist = {
            "modell": m.modell, "hersteller": m.hersteller, "virtuell": m.virtuell, "pakete": m.pakete,
            "threads": sum(len(k.threads) for k in m.kerne), "arten": arten, "quelle": m.temp_quelle,
            "verlaesslich": m.temp_verlaesslich, "je_kern": m.temp_je_kern, "temp": m.temp,
            "paket_temp": m.paket_temp(), "regel": m.regel_temp(), "warm": m.warm, "kritisch": m.kritisch,
            "geraten": m.kritisch_geraten, "gruppen": {name: [t, len(c)] for name, t, c in m.temp_gruppen},
            "max_mhz": {n: namen[n].max_mhz for n in soll["max_mhz"]}, "mhz": {n: namen[n].mhz for n in soll["mhz"]},
            "kern_temp": {n: namen[n].temp for n in soll["kern_temp"]}}
        self.maxDiff = None
        self.assertEqual(ist, {name: soll[name] for name in ist})
        self.assertEqual(m.temp_grund, soll.get("grund"))
        self.assertEqual(m.hat_takt, any(k.mhz is not None for k in m.kerne))
        self.assertAlmostEqual(m.auslastung, 50.0, places=3)
        self.assertTrue(all(abs(k.auslastung - 50) < 0.01 for k in m.kerne), "every core has a load")
        self.assertTrue(all(isinstance(w, int) for w in (m.warm, m.kritisch)))
        self.assertIsNone(m.gebremst())
        if not m.temp_je_kern:
            self.assertTrue(all(k.temp is None and k.temp_max is None for k in m.kerne))

    def test_nothing_acts_on_the_machine(self):
        m = self.monitor()
        m.messen()
        m.gebremst()
        self.assertEqual((self.schreibfolge(), self.aktionen()), ([], []))


for _maschine in MASCHINEN:
    globals()["Maschine_" + _maschine] = type("Maschine_" + _maschine, (JedeMaschine,), {"MASCHINE": _maschine})


class Messung(Basis):
    MASCHINE = "intel_nvidia_kraken"

    def test_shares_of_nice_user_and_system(self):
        m = self.monitor()
        zeilen = self.stat()
        teile = zeilen[1].split()
        self.assertEqual(teile[0], "cpu0")
        #                user nice system idle iowait irq softirq steal
        mehr = [30, 10, 5, 45, 5, 1, 2, 2]
        zeilen[1] = "cpu0 " + " ".join(str(int(a) + b) for a, b in zip(teile[1:9], mehr)) + " 0 0"
        self.aendere("proc/stat", "\n".join(zeilen))
        m.messen()
        for ist, soll in zip(m.kerne[0].anteile[0], (10, 30, 10)):
            self.assertAlmostEqual(ist, soll)
        self.assertAlmostEqual(m.kerne[0].auslastung, 25.0)     # its second thread did nothing
        self.assertAlmostEqual(m.auslastung, 2.5)
        self.assertEqual(m.ticks_belegt, sum(sum(w[:3]) for w in m._lies_stat().values()))

    def test_counters_that_run_backwards(self):
        m = self.monitor()
        self.last(40)
        m.messen()
        self.aendere("proc/stat", "cpu  1 1 1 1\ncpu0 5 0 5 50\n\ncpu1 x\ncpu2 7\ncpux 1 2 3\nintr 5")
        m.messen()
        self.assertTrue(all(0 <= anteil <= 100 for k in m.kerne for a in k.anteile.values() for anteil in a))
        self.entferne("proc/stat")
        m.messen()                      # nothing to read: the last values stay
        self.assertTrue(0 <= m.auslastung <= 100)

    def test_no_file_is_opened_while_measuring(self):
        from cpuinfo import sysfs
        m = self.monitor()
        m.messen()
        m.gebremst()
        vorher = dict(sysfs.ZAEHLER)
        for _ in range(3):
            self.zeit += 1
            m.messen(kerne=False)
        ohne = sysfs.ZAEHLER["pread"] - vorher["pread"]
        self.assertEqual(sysfs.ZAEHLER["open"], vorher["open"])
        # /proc/stat, one clock per core, the package zone, and 5 legacy values of the Kraken once it is there
        self.assertEqual(ohne, 3 * (1 + 12 + 1))
        for _ in range(3):
            m.messen(kerne=True, takt=False)
        self.assertEqual(sysfs.ZAEHLER["pread"] - vorher["pread"] - ohne, 3 * (1 + 12 + 1))

    def test_clock_of_the_busier_thread(self):
        m = self.monitor()
        self.aendere("sys/devices/system/cpu/cpufreq/policy0/scaling_cur_freq", 800000)
        self.aendere("sys/devices/system/cpu/cpufreq/policy1/scaling_cur_freq", 4900000)
        m.messen()
        self.assertEqual(m.kerne[0].mhz, 800)       # both idle: the first one
        zeilen = self.stat()
        teile = zeilen[2].split()
        zeilen[2] = " ".join([teile[0], str(int(teile[1]) + 90)] + teile[2:4] + [str(int(teile[4]) + 10)] + teile[5:])
        self.aendere("proc/stat", "\n".join(zeilen))
        m.messen()
        self.assertEqual(m.kerne[0].mhz, 4900)
        self.fehler("sys/devices/system/cpu/cpufreq/policy1/scaling_cur_freq", "read", "EBUSY")
        m.messen()
        self.assertIsNone(m.kerne[0].mhz)

    def test_extremes_and_reset(self):
        m = self.monitor()
        for grad in (50, 70, 47):
            self.temperatur(grad)
            m.messen()
        self.assertEqual((m.temp, m.temp_min, m.temp_max), (47, 47, 70))
        self.assertEqual(m.kerne[4].temp_max, 46)
        m.reset()
        self.assertEqual((m.temp_min, m.temp_max), (47, 47))

    def test_settings(self):
        m = self.monitor({"cpu": {"warn": 60, "crit": 120}})
        self.assertEqual((m.warm, m.kritisch, m.kritisch_geraten), (60, 100, False))
        m.neu_suchen({"cpu": {"warn": None, "crit": 85}})
        self.assertEqual((m.warm, m.kritisch), (80, 85))

    def test_hotplug(self):
        from cpuinfo import cpu_topo
        m = self.monitor()
        m.messen()
        alt = cpu_topo.online_text()
        for cpu in (18, 19):
            self.entferne(f"sys/devices/system/cpu/cpu{cpu}/topology")
        self.aendere("sys/devices/system/cpu/online", "0-17")
        self.assertNotEqual(cpu_topo.online_text(), alt)
        m.neu_suchen()
        self.last(30)
        m.messen()
        self.assertEqual([k.name for k in m.kerne][-2:], ["E0", "E1"])
        self.assertEqual(m.kerne[4].temp_max, 46)       # the highest values survive
        self.assertAlmostEqual(m.auslastung, 30.0, places=3)


class Drosselung(Basis):
    MASCHINE = "intel_nvidia_kraken"

    def test_counters(self):
        m = self.monitor()
        self.assertIsNone(m.gebremst())
        self.aendere("sys/devices/system/cpu/cpu8/thermal_throttle/core_throttle_count", 3)
        self.assertEqual(m.gebremst(), "thermal")
        self.zeit += 9.5
        self.assertEqual(m.gebremst(), "thermal")
        self.zeit += 1
        self.assertIsNone(m.gebremst())
        self.aendere("sys/devices/system/cpu/cpu0/thermal_throttle/package_throttle_count", 1)
        self.assertEqual(m.gebremst(), "thermal")

    def test_cooling_devices_are_asked_every_five_seconds(self):
        m = self.monitor()
        self.assertIsNone(m.gebremst())         # the PCIe link device has state 4, that is not the CPU
        self.aendere("sys/class/thermal/cooling_device3/cur_state", 2)
        self.zeit += 4
        self.assertIsNone(m.gebremst())
        self.zeit += 1.5
        self.assertEqual(m.gebremst(), "thermal")
        self.aendere("sys/class/thermal/cooling_device3/cur_state", 0)
        self.zeit += 5
        self.assertIsNone(m.gebremst())

    def test_at_the_limit_under_load(self):
        m = self.monitor()
        self.temperatur(99.5)
        self.last(10)
        m.messen()
        self.assertIsNone(m.gebremst())
        self.last(90)
        m.messen()
        self.assertEqual(m.gebremst(), "limit")


class ArmDrosselung(Basis):
    MASCHINE = "arm_sbc"

    def test_no_counters_but_cpufreq_cooling(self):
        m = self.monitor()
        self.assertEqual((m._drossel, m.gebremst()), ([], None))
        self.aendere("sys/class/thermal/cooling_device1/cur_state", 1)
        self.zeit += 6
        self.assertEqual(m.gebremst(), "thermal")

    def test_cores_share_the_clock_of_their_policy(self):
        m = self.monitor()
        self.aendere("sys/devices/system/cpu/cpufreq/policy0/scaling_cur_freq", 1416000)
        m.messen()
        self.assertEqual([k.mhz for k in m.kerne], [1416] * 4 + [1200] * 2 + [2400] * 2)


class Reaktion(Basis):
    """A sensor is only suspicious when it ignores a clear change of load."""
    MASCHINE = "intel_nvidia_kraken"

    def laufen(self, m, prozent, sekunden, grad=None):
        for _ in range(sekunden):
            self.last(prozent)
            if grad is not None:
                self.temperatur(grad)
            m.messen()

    def test_constant_at_idle_is_healthy(self):
        m = self.monitor()
        self.laufen(m, 2, 600)
        self.assertTrue(m.temp_verlaesslich)

    def test_constant_at_full_load_since_the_start_is_healthy(self):
        m = self.monitor()
        self.laufen(m, 100, 120)
        self.assertTrue(m.temp_verlaesslich)

    def test_no_reaction_to_load(self):
        m = self.monitor()
        self.laufen(m, 2, 30)
        self.laufen(m, 100, 20)
        self.assertTrue(m.temp_verlaesslich)
        self.laufen(m, 100, 2)
        self.assertFalse(m.temp_verlaesslich)
        self.assertEqual(m.temp_quelle, "coretemp")
        self.laufen(m, 100, 1, 45.9)                # noise below one degree
        self.assertFalse(m.temp_verlaesslich)
        self.laufen(m, 100, 1, 46.0)
        self.assertTrue(m.temp_verlaesslich)

    def test_no_reaction_to_the_end_of_load(self):
        m = self.monitor()
        self.laufen(m, 95, 30)
        self.laufen(m, 3, 22)
        self.assertFalse(m.temp_verlaesslich)

    def test_the_value_falls_at_once_and_stays_there(self):
        m = self.monitor()
        self.laufen(m, 100, 60, 60)
        self.laufen(m, 2, 300, 45)                  # a big cooler: idle temperature within one second
        self.assertTrue(m.temp_verlaesslich)
        self.laufen(m, 100, 22)                     # and now it hangs
        self.assertFalse(m.temp_verlaesslich)

    def test_a_working_sensor_and_short_spikes(self):
        m = self.monitor()
        self.laufen(m, 2, 30, 45)
        self.laufen(m, 100, 40, 60)
        self.assertTrue(m.temp_verlaesslich)
        self.laufen(m, 2, 40, 45)
        for _ in range(5):                          # one second of load moves the value, then it rests
            self.laufen(m, 100, 1, 46)
            self.laufen(m, 2, 45, 46)
            self.assertTrue(m.temp_verlaesslich)
            self.laufen(m, 2, 1, 45)


class Ausfall(Basis):
    MASCHINE = "intel_nvidia_kraken"

    def test_vanished_driver_comes_back_under_another_number(self):
        m = self.monitor()
        m.messen()
        self.entferne("sys/class/thermal/thermal_zone0")
        self.entferne("sys/class/hwmon/hwmon0")
        alt = "sys/devices/platform/coretemp.0/hwmon/hwmon0"
        import os
        os.rename(self.pfad(alt), self.pfad(alt[:-1] + "7"))
        self.last(5)
        m.messen()
        self.assertEqual((m.temp, m.temp_quelle, m.paket_temp()), (None, "coretemp", None))
        self.verknuepfe("sys/class/hwmon/hwmon7", "../../devices/platform/coretemp.0/hwmon/hwmon7")
        self.last(5, 25)
        m.messen()
        self.assertIsNone(m.temp)
        self.last(5, 10)
        m.messen()                                  # 30 s are over: search again
        self.last(5)
        m.messen()
        self.assertEqual((m.temp_quelle, m.temp, m.kerne[4].temp), ("coretemp", 48.0, 46.0))
        self.assertTrue(m.temp_verlaesslich)


class SpaeterTreiber(Basis):
    MASCHINE = "vm_bare"

    def test_a_driver_that_is_loaded_later(self):
        m = self.monitor()
        m.messen()
        self.assertEqual((m.temp, m.temp_quelle, m.temp_grund), (None, None, "vm"))
        self.aendere("sys/class/thermal/thermal_zone0/type", "acpitz")
        self.aendere("sys/class/thermal/thermal_zone0/temp", 41000)
        self.zeit += 31
        m.messen()
        m.messen()
        self.assertEqual((m.temp, m.temp_quelle, m.temp_verlaesslich, m.temp_grund), (41.0, "acpitz", False, None))
        self.aendere("sys/class/thermal/thermal_zone1/type", "x86_pkg_temp")
        self.aendere("sys/class/thermal/thermal_zone1/temp", 52000)
        self.zeit += 31
        m.messen()                                  # something better than a placeholder
        m.messen()
        self.assertEqual((m.temp, m.temp_quelle, m.temp_verlaesslich), (52.0, "zone", True))


class VieleCpus(Basis):
    MASCHINE = "many_cpus"

    def test_all_256_have_a_load(self):
        import os
        self.assertGreater(os.path.getsize(self.pfad("proc/stat")), 16384)
        m = self.monitor()
        self.last(70)
        m.messen()
        anteile = [sum(a) for k in m.kerne for a in k.anteile.values()]
        self.assertEqual(len(anteile), 256)
        self.assertTrue(all(abs(a - 70) < 0.01 for a in anteile))
        self.assertAlmostEqual(m.auslastung, 70, places=3)

    def test_the_buffer_grows(self):
        from cpuinfo import paths, sysfs
        for n in (10, 64, 700, 16384):
            einer = sysfs.Leser(f"{paths.PROC}/stat", n)
            self.assertEqual(sorted(self.cpu.lies_stat(einer)), list(range(256)), n)
            einer.schliessen()

    def test_buffer_ends_exactly_between_two_lines(self):
        from cpuinfo import sysfs
        roh = "\n".join(self.stat()).encode()
        einer = sysfs.Leser(self.pfad("proc/stat"), roh.index(b"cpu100 "))
        self.assertEqual(len(self.cpu.lies_stat(einer)), 256)
        einer.schliessen()
        einer = sysfs.Leser(self.pfad("proc/stat"), roh.index(b"intr") + 5)
        self.assertEqual(len(self.cpu.lies_stat(einer)), 256)
        self.assertEqual(einer.n, roh.index(b"intr") + 5, "the CPU lines were complete, no reason to grow")
        einer.schliessen()

    def test_only_cpu_lines_and_no_newline_at_the_end(self):
        from cpuinfo import sysfs
        with open(self.pfad("proc/stat"), "wb") as datei:
            datei.write(b"cpu  9 9 9 9\ncpu0 1 2 3 4\ncpu1 5 6 7 8")
        einer = sysfs.Leser(self.pfad("proc/stat"), 4096)
        self.assertEqual(self.cpu.lies_stat(einer), {0: (2, 1, 3, 10), 1: (6, 5, 7, 26)})
        einer.schliessen()
        self.assertEqual(self.cpu.lies_stat(None), {})


del JedeMaschine        # a base class, not a test


if __name__ == "__main__":
    unittest.main()
