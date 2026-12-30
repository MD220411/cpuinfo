"""cooling/zustand.py: what is noted before a takeover, and how it is given back, also after a crash."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import unittest

from . import REPO, fake

HWMON = "sys/class/hwmon/hwmon20"
BOARD = "/sys/devices/platform/nct6775.656"


class Zustand(fake.Maschine):
    MASCHINE = "board_manual"

    def setUp(self):
        super().setUp()
        from cpuinfo import paths
        from cpuinfo.cooling import zustand
        self.zustand, self.paths = zustand, paths
        pause, zustand.PAUSE = zustand.PAUSE, 0
        self.addCleanup(setattr, zustand, "PAUSE", pause)
        (treffer,) = [n for n in os.listdir(self.pfad("sys/devices/platform")) if n.startswith("nct")]
        self.ort = f"/sys/devices/platform/{treffer}"
        with open(self.pfad(f"{HWMON}/name"), encoding="utf-8") as datei:
            self.chip = datei.read().strip()

    def eintrag(self, nr, ziel=None, sonst=None, **mehr):
        eintrag = {"device": f"{self.chip}@{os.path.basename(self.ort)}", "backend": "hwmon", "hwmon_name": self.chip,
                   "device_path": self.ort, "nr": nr, "fremd": False, "gelesen": {"enable": 5, "pwm": 97},
                   "ziel": ziel if ziel is not None else [[f"pwm{nr}_enable", "5"]],
                   "sonst": sonst if sonst is not None else [[f"pwm{nr}", "255"]]}
        eintrag.update(mehr)
        return eintrag

    def kurz(self):
        return [(os.path.basename(p), w) for p, w in self.schreibfolge()]

    def lies(self, name):
        with open(self.pfad(f"{HWMON}/{name}"), encoding="utf-8") as datei:
            return datei.read().strip()


@unittest.skipUnless(sys.platform.startswith("linux"), "the package runs on Linux only")
class Merken(Zustand):
    def test_file(self):
        self.assertEqual(self.zustand.offen(), [])
        self.assertTrue(self.zustand.merke(self.eintrag(1)))
        datei = self.paths.fan_state_datei()
        with open(datei, encoding="utf-8") as quelle:
            inhalt = json.load(quelle)
        self.assertEqual((inhalt["version"], inhalt["boot_id"], len(inhalt["channels"])),
                         (2, "00000000-0000-4000-8000-0000000000c0", 1))
        self.assertEqual(os.stat(datei).st_mode & 0o777, 0o600)
        self.assertEqual(self.schreibfolge(), [], "noting writes nothing to the hardware")

    def test_first_record_wins(self):
        """After a crash pwm1_enable reads our own 1: only the first record knows the original."""
        self.zustand.merke(self.eintrag(1))
        self.assertTrue(self.zustand.merke(self.eintrag(1, [["pwm1_enable", "2"]])))
        self.assertEqual([e["ziel"] for e in self.zustand.offen()], [[["pwm1_enable", "5"]]])
        self.zustand.merke(self.eintrag(1, [["pwm1_enable", "2"]]), ersetzen=True)
        self.assertEqual([e["ziel"] for e in self.zustand.offen()], [[["pwm1_enable", "2"]]])

    def test_vergiss(self):
        for nr in (1, 2):
            self.zustand.merke(self.eintrag(nr))
        self.zustand.vergiss(self.ort, 1)
        self.assertEqual([e["nr"] for e in self.zustand.offen()], [2])
        self.zustand.vergiss(self.eintrag(2))
        self.assertFalse(os.path.exists(self.paths.fan_state_datei()))

    def test_other_boot_is_discarded(self):
        self.zustand.merke(self.eintrag(1))
        self.aendere("proc/sys/kernel/random/boot_id", "11111111-0000-4000-8000-000000000001")
        self.assertEqual(self.zustand.offen(), [])
        self.assertEqual(self.zustand.wiederherstellen(), [])
        self.assertEqual(self.schreibfolge(), [])
        self.zustand.merke(self.eintrag(2))
        self.assertEqual([e["nr"] for e in self.zustand.offen()], [2])

    def test_damaged_file(self):
        for inhalt in ("", "{", "[]", '{"boot_id": 3}', '{"version": 2, "channels": 7}', '\0\0'):
            os.makedirs(os.path.dirname(self.paths.fan_state_datei()), exist_ok=True)
            with open(self.paths.fan_state_datei(), "w", encoding="utf-8") as datei:
                datei.write(inhalt)
            self.assertEqual((self.zustand.offen(), self.zustand.wiederherstellen()), ([], []))
        self.assertTrue(self.zustand.merke(self.eintrag(1)))

    def test_disk_full(self):
        import cpuinfo.cooling.zustand as modul
        vorher = modul.ersetze_datei

        def voll(*_, **__):
            raise OSError(28, "No space left on device")
        modul.ersetze_datei = voll
        self.addCleanup(setattr, modul, "ersetze_datei", vorher)
        self.assertFalse(self.zustand.merke(self.eintrag(1)), "nobody may take the channel over then")


@unittest.skipUnless(sys.platform.startswith("linux"), "the package runs on Linux only")
class Zurueck(Zustand):
    def test_replay(self):
        self.aendere(f"{HWMON}/pwm1_enable", 1)
        self.zustand.merke(self.eintrag(1))
        self.assertEqual(self.zustand.wiederherstellen(), [])
        self.assertEqual((self.kurz(), self.lies("pwm1_enable")), ([("pwm1_enable", "5")], "5"))
        self.assertEqual(self.zustand.offen(), [])
        self.assertEqual(self.zustand.wiederherstellen(), [], "a second time does nothing")
        self.assertEqual(len(self.schreibfolge()), 1)

    def test_refused_mode_means_full_speed(self):
        self.fehler(f"{HWMON}/pwm1_enable", "write", "EINVAL")
        self.zustand.merke(self.eintrag(1))
        self.zustand.merke(self.eintrag(3))
        ((eintrag, text),) = self.zustand.wiederherstellen()
        self.assertEqual((eintrag["nr"], text), (1, "Invalid argument"))
        self.assertEqual(self.kurz(), [("pwm1", "255"), ("pwm3_enable", "5")], "the other channel is not held up")
        self.assertEqual([e["nr"] for e in self.zustand.offen()], [1], "tried again later")
        self.fehler(f"{HWMON}/pwm1_enable", "write", None)
        self.assertEqual(self.zustand.wiederherstellen(), [])
        self.assertEqual((self.lies("pwm1_enable"), self.zustand.offen()), ("5", []))

    def test_chip_that_silently_stays_in_manual_mode(self):
        import cpuinfo.cooling.zustand as modul
        vorher = modul.schreibe
        self.addCleanup(setattr, modul, "schreibe", vorher)
        self.aendere(f"{HWMON}/pwm1_enable", 1)
        modul.schreibe = lambda pfad, wert: None if pfad.endswith("_enable") else vorher(pfad, wert)
        self.zustand.merke(self.eintrag(1))
        self.assertEqual(len(self.zustand.wiederherstellen()), 1)
        self.assertEqual(self.lies("pwm1"), "255")

    def test_one_busy_moment_is_survived(self):
        import cpuinfo.cooling.zustand as modul
        vorher, gerufen = modul.schreibe, []

        def besetzt(pfad, wert):
            gerufen.append(pfad)
            if len(gerufen) == 1:
                raise OSError(16, "busy")
            vorher(pfad, wert)
        modul.schreibe = besetzt
        self.addCleanup(setattr, modul, "schreibe", vorher)
        self.zustand.merke(self.eintrag(1))
        self.assertEqual(self.zustand.wiederherstellen(), [])
        self.assertEqual(self.kurz(), [("pwm1_enable", "5")])

    def test_only_what_was_asked_for(self):
        for nr in (1, 2, 3):
            self.zustand.merke(self.eintrag(nr))
        self.zustand.wiederherstellen(lambda e: e["nr"] == 2)
        self.assertEqual(self.kurz(), [("pwm2_enable", "5")])
        self.assertEqual([e["nr"] for e in self.zustand.offen()], [1, 3])

    def test_renumbered_hwmon(self):
        """The driver was loaded again: another hwmon number at the same device."""
        alt = f"{self.ort}/hwmon/hwmon20"
        os.rename(self.pfad(alt), self.pfad(f"{self.ort}/hwmon/hwmon27"))
        self.zustand.merke(self.eintrag(1))
        self.assertEqual(self.zustand.wiederherstellen(), [])
        self.assertEqual(self.schreibfolge(), [(f"{self.ort}/hwmon/hwmon27/pwm1_enable", "5")])

    def test_other_chip_at_the_same_device_is_not_touched(self):
        self.aendere(f"{HWMON}/name", "nct6999")
        self.zustand.merke(self.eintrag(1))
        ((_, text),) = self.zustand.wiederherstellen()
        self.assertEqual((text, self.schreibfolge()), ("device not found", []))

    def test_missing_device_keeps_the_record(self):
        self.zustand.merke(self.eintrag(1))
        self.entferne(self.ort)
        self.assertEqual(len(self.zustand.wiederherstellen()), 1)
        self.assertEqual(len(self.zustand.offen()), 1)

    def test_nothing_else_is_ever_written(self):
        """The state file is an input: it must not become a way to write arbitrary files."""
        for ziel, ort in (([["../../../../../../etc/passwd", "1"]], None), ([["pwm1", "256"]], None),
                          ([["pwm1", "-1"]], None), ([["pwm1\n", "1"]], None), ([["name", "1"]], None),
                          ([["pwm1", "1"]], "/sys/../etc"), ([["pwm1", "1"]], "relative"), ([["pwm1"]], None),
                          ([["pwm1", "1"]], None)):
            eintrag = self.eintrag(1, ziel, [])
            if ort:
                eintrag["device_path"] = ort
            elif ziel == [["pwm1", "1"]]:
                eintrag["backend"] = "anything"
            self.zustand.merke(eintrag, ersetzen=True)
            self.assertEqual(len(self.zustand.wiederherstellen()), 1, (ziel, ort))
            self.zustand.vergiss(eintrag)
        self.assertEqual(self.schreibfolge(), [])

    def test_restore_loads_almost_nothing(self):
        """--restore-fans has to work when half of the program does not."""
        self.aendere(f"{HWMON}/pwm1_enable", 1)
        self.zustand.merke(self.eintrag(1))
        programm = ("import sys; from cpuinfo.service import restore_fans; code = restore_fans(); "
                    "print(' '.join(sorted(m for m in sys.modules if m.startswith('cpuinfo') or m in "
                    "('argparse', 'curses', 'ctypes', 'liquidctl', 'PIL', 'subprocess', 'socket')))); sys.exit(code)")
        lauf = subprocess.run([sys.executable, "-c", programm], cwd=REPO, env=fake.umgebung(self.wurzel),
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
        zeilen = lauf.stdout.decode().splitlines()
        self.assertEqual((lauf.returncode, lauf.stderr), (0, b""))
        self.assertEqual(zeilen[0], "restored 1 channels left over from an earlier run")
        self.assertEqual(zeilen[1].split(), ["cpuinfo", "cpuinfo.cooling", "cpuinfo.cooling.zustand", "cpuinfo.host",
                                             "cpuinfo.paths", "cpuinfo.service", "cpuinfo.sysfs"])
        self.assertEqual(self.lies("pwm1_enable"), "5")


@unittest.skipUnless(sys.platform.startswith("linux"), "the package runs on Linux only")
class Usb(fake.Maschine):
    """A hub: the kernel gives a HID device a new name whenever it finds it again."""
    MASCHINE = "hub_octo"
    ORT = "/sys/devices/pci0000:00/0000:00:14.0/usb1/1-8/1-8:1.0/0003:0C70:F011.0005"

    def setUp(self):
        super().setUp()
        from cpuinfo.cooling import zustand
        self.zustand = zustand
        pause, zustand.PAUSE = zustand.PAUSE, 0
        self.addCleanup(setattr, zustand, "PAUSE", pause)
        self.eintrag = {"device": "octo@x", "backend": "hwmon", "hwmon_name": "octo", "device_path": self.ORT, "nr": 1,
                        "ziel": [["pwm1", "89"]], "sonst": [["pwm1", "255"]]}

    def test_found_again_under_a_new_name(self):
        self.zustand.merke(self.eintrag)
        neu = self.ORT[:-1] + "9"
        os.rename(self.pfad(self.ORT), self.pfad(neu))
        self.assertTrue(self.zustand.merke(dict(self.eintrag, device_path=neu, ziel=[["pwm1", "40"]])))
        (eintrag,) = self.zustand.offen()
        self.assertEqual((eintrag["device_path"], eintrag["ziel"]), (neu, [["pwm1", "89"]]), "the first values count")
        self.assertEqual(self.zustand.wiederherstellen(), [])
        self.assertEqual(self.schreibfolge(), [(f"{neu}/hwmon/hwmon20/pwm1", "89")])

    def test_restore_finds_the_new_name(self):
        self.zustand.merke(self.eintrag)
        neu = self.ORT[:-1] + "A"
        os.rename(self.pfad(self.ORT), self.pfad(neu))
        self.assertEqual(self.zustand.wiederherstellen(), [])
        self.assertEqual(self.schreibfolge(), [(f"{neu}/hwmon/hwmon20/pwm1", "89")])

    def test_unplugged(self):
        """Without power it has forgotten what we wrote: no failure, no record that stays for ever."""
        self.zustand.merke(self.eintrag)
        self.entferne("/sys/devices/pci0000:00/0000:00:14.0/usb1/1-8")
        self.assertEqual((self.zustand.wiederherstellen(), self.zustand.offen()), ([], []))


@unittest.skipUnless(sys.platform.startswith("linux"), "the package runs on Linux only")
class Pacht(Zustand):
    MASCHINE = "board_nct6687d"

    def test_lease_ends_with_the_last_channel(self):
        """The lease of the nct6687d driver covers all channels: ending it early leaves the others unguarded."""
        for nr in (1, 2):
            self.zustand.merke(self.eintrag(nr, [[f"pwm{nr}_enable", "2"], ["fan_control_watchdog", "0"]]))
        self.zustand.wiederherstellen(lambda e: e["nr"] == 1)
        self.assertEqual(self.kurz(), [("pwm1_enable", "2")])
        self.zustand.wiederherstellen()
        self.assertEqual(self.kurz()[1:], [("pwm2_enable", "2"), ("fan_control_watchdog", "0")])


if __name__ == "__main__":
    unittest.main()
