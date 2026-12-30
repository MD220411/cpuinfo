"""system.py: tolerant parsers, sensor snapshot with an interval per driver, names, limits, file systems, network."""

from __future__ import annotations

import os
import sys
import unittest
from unittest import mock

from . import fake

MASCHINEN = ("intel_nvidia_kraken", "amd_radeon_corsair", "laptop_igpu_dgpu", "server_multi_gpu", "arm_sbc", "vm_bare")
NUR = ("base", "system")


def heisseste(system):
    """°C of the hottest drive, 0 when no drive reports a temperature."""
    from cpuinfo.system import LAUFWERKE
    return max((s.wert for s in system.sensoren if s.rolle in LAUFWERKE and s.wert is not None), default=0)


class Uhr:
    """A clock that only the test moves."""

    def __init__(self, jetzt=1000.0):
        self.jetzt = jetzt

    def __call__(self):
        return self.jetzt

    def weiter(self, sekunden):
        self.jetzt += sekunden


class Lesungen:
    """Counts what is read, by path: kept descriptors, one-off reads and openings of sensor files."""

    def __init__(self, test):
        from cpuinfo import paths, sysfs
        self.pfade = []
        roh, wurzel = sysfs.Leser.roh, paths.ROOT

        def gezaehlt(leser):
            self.pfade.append(leser.pfad[len(wurzel):])
            return roh(leser)
        sysfs.Leser.roh = gezaehlt
        test.addCleanup(setattr, sysfs.Leser, "roh", roh)

    def von(self, teil) -> int:
        return sum(teil in pfad for pfad in self.pfade)


@unittest.skipUnless(sys.platform.startswith("linux"), "the package runs on Linux only")
class Basis(fake.Maschine):
    NUR = NUR

    def setUp(self):
        super().setUp()
        from cpuinfo import i18n
        vorher = i18n.SPRACHE
        i18n.setze_sprache("en")
        self.addCleanup(i18n.setze_sprache, vorher)
        self.uhr = Uhr()

    def system(self):
        from cpuinfo.system import System
        return System(uhr=self.uhr)

    def chip(self, nr, name, dateien, unter="platform/test"):
        """Adds a hwmon chip to the tree."""
        geraet = f"sys/devices/{unter}.{nr}"
        ordner = f"{geraet}/hwmon/hwmon{nr}"
        self.verknuepfe(f"sys/class/hwmon/hwmon{nr}", f"../../devices/{unter}.{nr}/hwmon/hwmon{nr}")
        self.aendere(f"{ordner}/name", name)
        self.verknuepfe(f"{ordner}/device", f"../../../{os.path.basename(geraet)}")
        for datei, wert in dateien.items():
            self.aendere(f"{ordner}/{datei}", wert)
        return ordner


class JedeMaschine(unittest.TestCase):
    """expect_system.json of all six machines."""

    def test_all(self):
        for maschine in MASCHINEN:
            with self.subTest(maschine=maschine):
                # A class per machine would hide which file is wrong; run the shared body with another fixture.
                fall = Einzeln("pruefe")
                fall.MASCHINE = maschine
                ergebnis = fall.run()
                for _fall, text in ergebnis.errors + ergebnis.failures:
                    self.fail(text)
                if ergebnis.skipped:
                    self.skipTest(ergebnis.skipped[0][1])


class Einzeln(Basis):
    MASCHINE = MASCHINEN[0]

    def pruefe(self):
        self.maxDiff = None
        system = self.system()
        system.messen({"sensoren", "hdd"})
        soll = self.erwartet("system")
        self.assertEqual(sorted(system.platten), soll["platten"])
        self.assertEqual(sorted(system.netze), soll["netze"])
        self.assertEqual(system.netz_info, soll["netz_info"])
        self.assertEqual([list(d) for d in system.dateisysteme], soll["dateisysteme"])
        self.assertEqual({k: getattr(system, k if k.startswith("swap") else f"ram_{k}") for k in soll["ram"]}, soll["ram"])
        self.assertEqual(system.engpass, soll["engpass"])
        self.assertEqual([[s.id, s.rolle, s.name, s.wert, s.warm, s.kritisch, s.takt, s.laufwerk]
                          for s in system.sensoren], soll["sensoren"])
        self.assertGreater(system.laufzeit, 0)
        self.assertTrue(all(rate.stand for rate in list(system.platten.values()) + list(system.netze.values())))
        self.assertEqual(self.schreibfolge() + self.aktionen(), [], "measuring only reads")


class Takte(Basis):
    """How often a sensor file is read."""
    MASCHINE = "intel_nvidia_kraken"
    SSD = "/temp1_input"

    def test_ssd_at_most_once_in_30_seconds(self):
        lesungen = Lesungen(self)
        system = self.system()
        (ssd,) = [s for s in system.sensoren if s.rolle == "ssd"]
        datei = ssd.pfad[len(self.wurzel):]
        self.assertEqual(lesungen.von(datei), 1)
        zeiten = [self.uhr.jetzt]
        for _ in range(600):                    # five minutes at two ticks per second
            self.uhr.weiter(0.5)
            vorher = lesungen.von(datei)
            system.messen({"sensoren", "hdd"})
            if lesungen.von(datei) > vorher:
                zeiten.append(self.uhr.jetzt)
        self.assertEqual(len(zeiten), 11)
        self.assertTrue(all(b - a >= 30 for a, b in zip(zeiten, zeiten[1:])), zeiten)
        self.assertEqual(ssd.id, "drivetemp@3:0:0:0/temp1")
        self.assertEqual(ssd.wert, 28.0, "the value stays between two readings")

    def test_ssd_is_read_for_the_warning_on_every_page(self):
        lesungen = Lesungen(self)
        system = self.system()
        for _ in range(31):
            self.uhr.weiter(1)
            system.messen(set())
        self.assertEqual(lesungen.von("hwmon31/temp1_input"), 2)
        self.assertEqual(heisseste(system), 28.0)

    def test_search_does_not_read_again(self):
        """The search every 30 s and a new chip keep value and time of the last reading."""
        lesungen = Lesungen(self)
        system = self.system()
        vorher = list(system.sensoren)
        self.uhr.weiter(5)
        self.chip(39, "jc42", {"temp1_input": 30000})
        system._sensor_takt.naechstes = None        # force a search now
        system.messen()
        self.assertEqual([s.rolle for s in system.sensoren], ["acpi", "ssd", "ram"])
        self.assertTrue(all(a is b for a, b in zip(vorher, system.sensoren)), "the same objects")
        self.assertEqual(lesungen.von("hwmon31/temp1_input"), 1)
        self.assertEqual(heisseste(system), 28.0)

    def test_board_sensor_every_second_tick(self):
        self.chip(30, "nct6798", {"temp1_input": 31000, "temp1_label": "SYSTIN"})
        lesungen = Lesungen(self)
        system = self.system()
        for _ in range(20):
            self.uhr.weiter(0.99)               # a tick may come a little early
            system.messen()
        self.assertEqual(lesungen.von("hwmon30/temp1_input"), 11)

    def test_slow_board_chip(self):
        """A chip that costs much time is read every 6 s, on the page with its values every 2 s."""
        self.chip(30, "nct6687", {"temp1_input": 31000, "temp2_input": 32000})
        lesungen = Lesungen(self)
        cpu = [0.0]

        def zeit():
            cpu[0] += self.kosten
            return cpu[0]
        for kosten, bedarf, soll in ((0.0001, {"sensoren"}, 12), (0.005, {"sensoren"}, 3),
                                     (0.005, {"sensoren", "platine"}, 12), (0.005, None, 12)):
            with self.subTest(kosten=kosten, bedarf=bedarf):
                self.kosten = kosten
                with mock.patch("time.thread_time", zeit):
                    system = self.system()
                    system.messen(bedarf)
                    lesungen.pfade.clear()
                    gelesen = 0
                    for _ in range(24):
                        self.uhr.weiter(0.99)       # so the first tick after 6 s is the seventh
                        system.messen(bedarf)
                        gelesen += system.platine_gelesen
                self.assertEqual(lesungen.von("hwmon30/temp1_input"), soll)
                self.assertEqual(lesungen.von("hwmon30/temp2_input"), soll, "all values at the same time")
                self.assertEqual(gelesen, soll)
                self.assertEqual([s.wert for s in system.sensoren if s.platine], [31.0, 32.0], "no value is lost")

    def test_no_reading_while_drawing(self):
        lesungen = Lesungen(self)
        system = self.system()
        anzahl = len(lesungen.pfade)
        from cpuinfo import sysfs
        geoeffnet = dict(sysfs.ZAEHLER)
        system.temperaturen()
        [s.name for s in system.sensoren]
        self.assertEqual(len(lesungen.pfade), anzahl)
        self.assertEqual(sysfs.ZAEHLER, geoeffnet)

    def test_kept_descriptors(self):
        """A quiet tick opens nothing but /proc/loadavg."""
        from cpuinfo import sysfs
        system = self.system()
        self.uhr.weiter(1)
        system.messen()
        vorher = dict(sysfs.ZAEHLER)
        self.uhr.weiter(1)
        system.messen()
        self.assertEqual(sysfs.ZAEHLER["open"] - vorher["open"], 1)

    def test_not_asked_for(self):
        self.chip(30, "nct6798", {"temp1_input": 31000, "temp1_label": "SYSTIN"})
        system = self.system()
        (brett,) = [s for s in system.sensoren if s.rolle == "board"]
        self.assertEqual(brett.wert, 31.0)
        self.uhr.weiter(2)
        system.messen(set())
        self.assertIsNone(brett.wert, "nobody looks: no old value stays behind")
        self.uhr.weiter(1)
        system.messen({"sensoren"})
        self.assertEqual(brett.wert, 31.0)


class RotierendesLaufwerk(Basis):
    MASCHINE = "amd_radeon_corsair"
    DATEI = "hwmon31/temp1_input"

    def test_never_read_without_hdd(self):
        lesungen = Lesungen(self)
        system = self.system()
        for bedarf in (None, set(), {"sensoren"}, {"kerne", "sensoren", "io"}):
            for _ in range(40):
                self.uhr.weiter(1)
                system.messen(bedarf)
        self.assertEqual(lesungen.von(self.DATEI), 0)
        from cpuinfo import sysfs
        self.assertFalse([p for p in sysfs._pool if p.endswith(self.DATEI)], "not even opened")
        (hdd,) = [s for s in system.sensoren if s.rolle == "hdd"]
        self.assertIsNone(hdd.wert)
        self.assertEqual(heisseste(system), 41.85)
        self.assertNotIn("HDD", system.temperaturen())

    def test_read_on_request_and_forgotten_afterwards(self):
        lesungen = Lesungen(self)
        system = self.system()
        (hdd,) = [s for s in system.sensoren if s.rolle == "hdd"]
        for _ in range(29):
            self.uhr.weiter(1)
            system.messen({"hdd"})
        self.assertEqual((lesungen.von(self.DATEI), hdd.wert), (1, 34.0))
        system.messen(set())
        self.assertEqual(hdd.wert, 34.0, "still fresh")
        self.uhr.weiter(30)
        system.messen(set())
        self.assertIsNone(hdd.wert)
        self.assertEqual(lesungen.von(self.DATEI), 1)

    def test_unknown_kind_is_treated_like_rotating(self):
        self.entferne("sys/block/sda")
        lesungen = Lesungen(self)
        system = self.system()
        self.assertEqual([s.rolle for s in system.sensoren if s.takt == 30.0], ["hdd"])
        self.assertEqual(lesungen.von(self.DATEI), 0)


class Sensoren(Basis):
    MASCHINE = "vm_bare"

    def eintraege(self, system=None):
        return [(s.rolle, s.name, s.wert) for s in (system or self.system()).sensoren]

    def test_board_labels(self):
        self.chip(30, "nct6798", {
            "fan1_input": 900, "fan2_input": 0, "temp1_input": 31000, "temp1_label": "SYSTIN", "temp2_input": 45000,
            "temp2_label": "CPUTIN", "temp3_input": 96000, "temp3_label": "AUXTIN0", "temp4_input": 47000,
            "temp4_label": "PECI Agent 0", "temp5_input": 52000, "temp5_label": "PCH_CHIP_TEMP", "temp6_input": 0,
            "temp6_label": "PCH_CPU_TEMP", "temp7_input": 46000, "temp7_label": "TSI0_TEMP"})
        self.assertEqual(self.eintraege(), [("fan", "Board fan 1", 900), ("fan", "Board fan 2", 0),
                                            ("board", "Motherboard", 31.0), ("chipset", "Chipset", 52.0)])

    def test_labels_of_other_board_drivers(self):
        self.chip(30, "asusec", {"temp1_input": 50000, "temp1_label": "Chipset", "temp2_input": 48000,
                                 "temp2_label": "CPU", "temp3_input": 33000, "temp3_label": "Motherboard",
                                 "temp4_input": 60000, "temp4_label": "VRM", "temp5_input": -40000,
                                 "temp5_label": "T_Sensor", "temp6_input": 28000, "temp6_label": "Water_In"})
        self.chip(31, "it8688", {"temp1_input": 34000, "temp2_input": 127000, "temp3_input": -55000})
        self.chip(32, "nct6687", {"temp1_input": 40000, "temp1_label": "DIMM 0"})
        self.assertEqual(self.eintraege(), [
            ("chipset", "Chipset", 50.0), ("board", "Motherboard", 33.0), ("vrm", "VRM", 60.0),
            ("board", "Motherboard", None), ("liquid", "Liquid", 28.0), ("board", "Motherboard", 34.0),
            ("board", "Motherboard", None), ("board", "Motherboard", None), ("ram", "RAM", 40.0)])

    def test_placeholders(self):
        """0, -273, 127 and 255 °C are never values, 27.8 and 16.8 °C only from the ACPI zone."""
        for nr, wert, erwartet in ((30, 0, None), (31, -273150, None), (32, 127000, None), (33, 255000, None),
                                   (34, 126500, 126.5), (35, 27800, 27.8), (36, 1000, 1.0)):
            self.chip(nr, "jc42", {"temp1_input": wert})
            with self.subTest(wert=wert):
                self.assertEqual(self.eintraege()[-1], ("ram", "RAM", erwartet))
        for nr, wert, erwartet in ((37, 27800, None), (38, 16800, None), (39, 27900, 27.9)):
            self.chip(nr, "acpitz", {"temp1_input": wert})
            with self.subTest(acpitz=wert):
                self.assertEqual(self.eintraege()[-1], ("acpi", "System (ACPI)", erwartet))

    def test_classes_shown_elsewhere(self):
        for nr, name in enumerate(("coretemp", "k10temp", "amdgpu", "kraken2023", "corsaircpro", "corsairpsu",
                                   "cpu_thermal", "bigcore0_thermal", "gpu_thermal"), 30):
            self.chip(nr, name, {"temp1_input": 40000, "fan1_input": 1000})
        self.assertEqual([e for e in self.eintraege() if e[0] != "fan"], [])

    def test_wifi_and_other_names(self):
        self.chip(30, "iwlwifi_1", {"temp1_input": 41000})
        self.chip(31, "mt7921_phy0", {"temp1_input": 42000})
        self.chip(32, "ath11k_hwmon", {"temp1_input": 43000}, "platform/wifi/ieee80211/phy")
        self.verknuepfe("sys/devices/platform/wifi/ieee80211/phy.32/subsystem", "../../../../../class/ieee80211")
        self.chip(33, "soc_thermal", {"temp1_input": 44000}, "virtual/thermal/thermal_zone")
        self.chip(34, "center_thermal", {"temp1_input": 45000}, "virtual/thermal/thermal_zone")
        self.chip(35, "somechip", {"temp1_input": 46000}, "virtual/thing")
        self.assertEqual(self.eintraege(), [
            ("wifi", "Wi-Fi", 41.0), ("wifi", "Wi-Fi", 42.0), ("wifi", "Wi-Fi", 43.0), ("other", "SOC", 44.0),
            ("other", "center", 45.0), ("other", "somechip", 46.0)])

    def test_german_names(self):
        from cpuinfo import i18n
        self.chip(30, "nct6798", {"fan3_input": 900, "temp1_input": 31000, "temp1_label": "SYSTIN"})
        self.chip(31, "iwlwifi_1", {"temp1_input": 41000})
        system = self.system()
        i18n.setze_sprache("de")
        self.assertEqual([e[1] for e in self.eintraege(system)], ["Board-Lüfter 3", "Mainboard", "WLAN"])

    def test_drive_limits(self):
        for nr, dateien, erwartet in (
                (30, {}, (70.0, 80.0)), (31, {"temp1_max": 81850, "temp1_crit": 84850}, (81.85, 84.85)),
                (32, {"temp1_max": 65261850, "temp1_crit": 84850}, (74.85, 84.85)),
                (33, {"temp1_max": 65000}, (65.0, 75.0)), (34, {"temp1_max": 0, "temp1_crit": 0}, (70.0, 80.0)),
                (35, {"temp1_max": 90000, "temp1_crit": 85000}, (85.0, 85.0))):
            self.chip(nr, "nvme", dict(dateien, temp1_input=40000, temp1_label="Composite"))
            with self.subTest(dateien=dateien):
                sensor = self.system().sensoren[-1]
                self.assertEqual((sensor.warm, sensor.kritisch), erwartet)

    def test_sensors_with_the_same_name(self):
        self.chip(30, "nct6798", {"fan1_input": 2948, "fan2_input": 800, "temp1_input": 31000, "temp2_input": 38500})
        system = self.system()
        self.assertEqual(system.temperaturen(), {"Motherboard": (31, 38)})

    def test_sensor_errors(self):
        """No value right now, unreadable, unplugged and back under another hwmon number: never an exception."""
        from cpuinfo import hwmon
        ordner = self.chip(30, "iwlwifi_1", {"temp1_input": 41000})
        system = self.system()
        suchen = []
        scan = hwmon.scan
        self.addCleanup(setattr, hwmon, "scan", scan)
        hwmon.scan = lambda neu=False: suchen.append(neu) or scan(neu)
        self.fehler(f"{ordner}/temp1_input", "read", "ENODATA")

        def tick(anzahl=1):
            for _ in range(anzahl):
                self.uhr.weiter(2)
                system.messen()
            return [s.wert for s in system.sensoren]
        self.assertEqual(tick(3), [None])
        self.assertEqual(suchen, [], "Wi-Fi switched off is no reason to search")
        self.fehler(f"{ordner}/temp1_input", "read", "EIO")
        self.assertEqual(tick(4), [None])
        self.assertEqual(suchen, [True], "one search after an error, not one per tick")
        self.fehler(f"{ordner}/temp1_input", "read", None)
        self.assertEqual(tick(), [41.0])
        # the chip comes back with another number
        self.entferne("sys/class/hwmon/hwmon30")
        self.entferne("sys/devices/platform/test.30")
        self.chip(31, "iwlwifi_1", {"temp1_input": 43000})
        self.assertEqual(tick(2), [43.0])
        self.entferne("sys/class/hwmon/hwmon31")
        self.entferne("sys/devices/platform/test.31")
        self.assertEqual(tick(2), [])


class Speicher(Basis):
    MASCHINE = "arm_sbc"

    def test_every_line_from_one_read(self):
        lesungen = Lesungen(self)
        system = self.system()
        self.assertEqual(lesungen.von("/proc/meminfo"), 1)
        with open(self.pfad("proc/meminfo"), encoding="utf-8") as datei:
            zeilen = datei.read().splitlines()
        self.assertEqual(set(system.speicher), {zeile.split(":")[0] for zeile in zeilen})
        self.assertEqual(system.speicher["MemTotal"], 8042496 * 1024)
        self.assertEqual(system.speicher["Hugepagesize"], 2048 * 1024)
        self.assertEqual(system.speicher["HugePages_Total"], 4, "a count, not kilobytes")

    def test_strange_content(self):
        for text in ("", "MemTotal:\nMemFree: many kB\n\x00\x00\nnonsense", "MemTotal: 0 kB"):
            self.aendere("proc/meminfo", text)
            with self.subTest(text=text):
                system = self.system()
                self.assertGreaterEqual(system.ram_gesamt, 1)
                self.assertEqual((system.ram_belegt >= 0, system.ram_puffer, system.swap_gesamt), (True, 0, 0))

    def test_more_shared_than_cached(self):
        self.aendere("proc/meminfo", "MemTotal: 1000 kB\nMemFree: 100 kB\nCached: 200 kB\nShmem: 300 kB\n"
                                     "SwapTotal: 10 kB\nSwapFree: 20 kB")
        system = self.system()
        self.assertEqual((system.ram_puffer, system.ram_belegt, system.swap_belegt), (0, 900 * 1024, 0))

    def test_everything_missing(self):
        """No /proc files, no block devices, no network: empty, not broken."""
        for pfad in ("proc/meminfo", "proc/diskstats", "proc/net", "proc/self", "proc/uptime", "proc/loadavg",
                     "sys/class", "sys/block"):
            self.entferne(pfad)
        system = self.system()
        for _ in range(35):
            self.uhr.weiter(1)
            system.messen({"sensoren", "hdd"})
        self.assertEqual((system.platten, system.netze, system.netz_info, system.dateisysteme, system.sensoren,
                          system.engpass, system.speicher), ({}, {}, {}, [], [], {}, {}))
        self.assertEqual((system.laufzeit, system.last), (0.0, (0.0, 0.0, 0.0)))


class Druck(Basis):
    MASCHINE = "server_multi_gpu"

    def test_every_five_seconds(self):
        lesungen = Lesungen(self)
        system = self.system()
        for _ in range(10):
            self.uhr.weiter(1)
            system.messen()
        self.assertEqual(lesungen.von("/proc/pressure/io"), 3)
        self.aendere("proc/pressure/io", "some avg10=55.10 avg60=0.00 avg300=0.00 total=1")
        self.aendere("proc/pressure/cpu", "some avg10=.. nothing")
        self.uhr.weiter(5)
        system.messen()
        self.assertEqual(system.engpass, {"memory": 0.0, "io": 55.1})

    def test_kernel_without_it_is_asked_once(self):
        self.entferne("proc/pressure")
        system = self.system()
        self.assertEqual((system.engpass, system._druck), ({}, {}))


class Platten(Basis):
    MASCHINE = "amd_radeon_corsair"

    def zeile(self, name, lesen, schreiben, aktiv):
        return f"   8       0 {name} 1 0 {lesen} 9 1 0 {schreiben} 9 0 {aktiv} 24 0 0 0 0 0 0"

    def test_rates(self):
        system = self.system()
        self.assertEqual(system.platten["sda"].pro_s, (0.0, 0.0))
        self.aendere("proc/diskstats", self.zeile("nvme0n1", 48000000 + 4096, 91000000, 512000) + "\n"
                     + self.zeile("sda", 2100000, 880000 + 2048, 41000 + 500) + "\n   8 1 sda1 broken\n junk")
        self.uhr.weiter(2)
        system.messen()
        self.assertEqual(system.platten["nvme0n1"].pro_s, (4096 * 512 / 2, 0.0))
        self.assertEqual(system.platten["sda"].pro_s, (0.0, 2048 * 512 / 2))
        self.assertEqual(system.platten["sda"].aktiv, 25.0)

    def test_counter_reset_and_broken_line(self):
        system = self.system()
        self.aendere("proc/diskstats", self.zeile("sda", 5, 5, 5) + "\n" + self.zeile("nvme0n1", "x", 5, 5))
        self.uhr.weiter(1)
        system.messen()
        self.assertEqual((system.platten["sda"].pro_s, system.platten["sda"].aktiv), ((0.0, 0.0), 0.0))

    def test_new_drive_appears_at_once(self):
        system = self.system()
        rate = system.platten["sda"]
        self.aendere("sys/block/sdb/size", 1000)
        os.mkdir(self.pfad("sys/block/sdb/device"))
        with open(self.pfad("proc/diskstats"), encoding="utf-8") as datei:
            alt = datei.read()
        self.aendere("proc/diskstats", alt.rstrip("\n") + "\n" + self.zeile("sdb", 1, 1, 1))
        self.uhr.weiter(1)
        system.messen()
        self.assertEqual(list(system.platten), ["nvme0n1", "sda", "sdb"])
        self.assertIs(system.platten["sda"], rate, "known drives keep their counters")

    def test_same_time_twice(self):
        from cpuinfo.system import Rate
        rate = Rate()
        rate.neu((0, 0), 0, 1.0)
        rate.neu((50, 50), 0, 1.0)
        rate.neu((100, 200), 0, 2.0)
        self.assertEqual(rate.pro_s, (100.0, 200.0))


class Netz(Basis):
    MASCHINE = "server_multi_gpu"

    def test_long_list(self):
        """More than one page of interfaces: the kernel hands the list out in pieces."""
        from cpuinfo import system as modul
        self.assertGreater(os.path.getsize(self.pfad("proc/net/dev")), 4096)
        roh = modul.sysfs.Leser.roh
        # like the kernel: one read returns at most one page
        modul.sysfs.Leser.roh = lambda leser: (roh(leser) or b"")[:4000] or None
        self.addCleanup(setattr, modul.sysfs.Leser, "roh", roh)
        with open(self.pfad("proc/net/dev"), encoding="utf-8") as datei:
            zeilen = datei.read().splitlines()
        eno2 = next(z for z in zeilen if "eno2" in z)
        zeilen.remove(eno2)
        self.aendere("proc/net/dev", "\n".join(zeilen + [eno2]))
        system = self.system()
        self.assertEqual(system.netze["eno2"].stand, (9120000000, 310000000))

    def test_cable_unplugged_and_back(self):
        system = self.system()
        rate = system.netze["eno1"]
        zustand = "sys/class/net/eno2/operstate"
        self.aendere(zustand, "down")
        self.uhr.weiter(1)
        system.messen()
        self.assertEqual((list(system.netze), list(system.netz_info)), (["eno1"], ["eno1"]))
        self.aendere(zustand, "up")
        self.uhr.weiter(1)
        system.messen()
        self.assertEqual(list(system.netz_info), ["eno1", "eno2"])
        self.assertIs(system.netze["eno1"], rate)

    def test_one_read_for_all_interfaces(self):
        lesungen = Lesungen(self)
        self.system()
        self.assertEqual(lesungen.von("statistics"), 0)
        self.assertEqual(lesungen.von("/proc/net/dev"), 1)

    def test_ipv6_without_ipv4(self):
        """Global before unique local, permanent before temporary, never a link-local or a deprecated address."""
        self.entferne("fake/addr/eno1")
        self.entferne("fake/addr/eno2")
        self.aendere("proc/net/if_inet6", "\n".join((
            "fe800000000000000000000000000001 02 40 20 80     eno1", "fd000000000000000000000000000001 02 40 00 80     eno1",
            "20010db8000000000000000000000002 02 40 00 01     eno1", "20010db8000000000000000000000003 02 40 00 20     eno1",
            "20010db8000000000000000000000004 02 40 00 80     eno1", "fe800000000000000000000000000002 03 40 20 80     eno2",
            "broken line", "zz 03 40 00 80 eno2", "20 03 40 00 80 eno2")))
        self.assertEqual(self.system().netz_info, {"eno1": "10 Gbit/s  2001:db8::4", "eno2": "10 Gbit/s"})


class Dateisysteme(Basis):
    MASCHINE = "server_multi_gpu"

    def test_escapes_and_unknown(self):
        self.aendere("proc/self/mounts", "/dev/sdc1 /mnt/my\\040disk ext4 rw 0 0\n/dev/sdd1 /mnt/gone ext4 rw 0 0\n"
                                         "short\ntmpfs /tmp tmpfs rw 0 0\nserver:/x /mnt/nfs nfs4 rw 0 0\n"
                                         "/dev/fuse /run/doc fuse rw 0 0\n/dev/sr0 /media/cd iso9660 ro 0 0")
        self.aendere("fake/statvfs", "/mnt/my disk 1000 400\n/run/doc 1000 0\n/media/cd 1000 0\n/mnt/nfs 1000 0")
        self.assertEqual(self.system().dateisysteme, [("/mnt/my disk", 600, 1000)])

    def test_measured_every_ten_seconds(self):
        system = self.system()
        self.aendere("fake/statvfs", "/ 1000 400")
        self.uhr.weiter(9)
        system.messen()
        self.assertEqual(len(system.dateisysteme), 4)
        self.uhr.weiter(1)
        system.messen()
        self.assertEqual(system.dateisysteme, [("/", 600, 1000)])


if __name__ == "__main__":
    unittest.main()
