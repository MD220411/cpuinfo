"""sysfs.py: tolerant reads, kept descriptors, logged writes, injected errors, atomic replace."""

from __future__ import annotations

import errno
import os
import stat
import sys
import unittest

from . import fake

TEMP = "sys/devices/platform/coretemp.0/hwmon/hwmon0/temp1_input"


@unittest.skipUnless(sys.platform.startswith("linux"), "the package runs on Linux only")
class Lesen(fake.Maschine):
    MASCHINE = "_mini/eins"

    def test_lies(self):
        from cpuinfo import sysfs
        self.assertEqual(sysfs.lies(self.pfad(TEMP)), "41000")
        self.assertEqual(sysfs.lies_zahl(self.pfad(TEMP)), 41000)
        self.assertIsNone(sysfs.lies(self.pfad("sys/nothing")))
        self.assertEqual(sysfs.lies(self.pfad("sys/nothing"), "x"), "x")
        self.assertEqual(sysfs.lies_zahl(self.pfad("sys/nothing"), 7), 7)
        self.assertIsNone(sysfs.lies(None))
        self.assertIsNone(sysfs.lies(self.pfad("sys")), "a directory is not a value")
        self.aendere("sys/odd", b"\xff\xfe 12 \n")
        self.assertIsNone(sysfs.lies_zahl(self.pfad("sys/odd")), "bytes that are no text do not raise")
        self.aendere("sys/word", "n/a")
        self.assertEqual(sysfs.lies_zahl(self.pfad("sys/word"), -1), -1)

    def test_lies_roh_reads_to_the_end(self):
        from cpuinfo import sysfs
        self.aendere("proc/long", b"0123456789" * 10)
        self.assertEqual(sysfs.lies_roh(self.pfad("proc/long"), 7), b"0123456789" * 10)
        self.assertEqual(sysfs.lies_roh(self.pfad("proc/long")), b"0123456789" * 10)
        self.aendere("proc/empty", b"")
        self.assertEqual(sysfs.lies_roh(self.pfad("proc/empty")), b"")
        self.assertEqual(sysfs.lies_roh(self.pfad("proc/nothing")), b"")
        self.assertEqual(sysfs.lies_roh(self.pfad("proc")), b"")

    def test_cpu_liste(self):
        from cpuinfo import sysfs
        self.assertEqual(sysfs.cpu_liste("0-3,8"), [0, 1, 2, 3, 8])
        self.assertEqual(sysfs.cpu_liste(""), [])
        self.assertEqual(sysfs.cpu_liste(None), [])
        self.assertEqual(sysfs.cpu_liste("5"), [5])

    def test_injected_read_error(self):
        from cpuinfo import sysfs
        self.fehler(TEMP, "read", "EACCES")
        self.assertIsNone(sysfs.lies(self.pfad(TEMP)))
        self.assertEqual(sysfs.lies_roh(self.pfad(TEMP)), b"")
        # the class path is the same file as the device path
        self.assertIsNone(sysfs.lies(self.pfad("sys/class/hwmon/hwmon0/temp1_input")))
        self.fehler(TEMP, "read", None)
        self.assertEqual(sysfs.lies(self.pfad(TEMP)), "41000")

    def test_zaehler(self):
        from cpuinfo import paths, sysfs
        self.assertEqual(sysfs.ZAEHLER, {"pread": 0, "open": 0, "write": 0})
        sysfs.lies(self.pfad(TEMP))
        sysfs.lies_roh(self.pfad(TEMP))
        self.assertEqual(sysfs.ZAEHLER["open"], 2)
        paths.setze_wurzel(self.wurzel)
        self.assertEqual(sysfs.ZAEHLER, {"pread": 0, "open": 0, "write": 0})

    def test_takt(self):
        from cpuinfo import sysfs
        takt = sysfs.Takt(10)
        self.assertTrue(takt.faellig(100.0))
        self.assertFalse(takt.faellig(100.1))
        self.assertFalse(takt.faellig(109.9))
        self.assertTrue(takt.faellig(110.0))
        self.assertFalse(takt.faellig(115.0))
        self.assertTrue(takt.faellig(500.0))


@unittest.skipUnless(sys.platform.startswith("linux"), "the package runs on Linux only")
class KeptDescriptors(fake.Maschine):
    MASCHINE = "_mini/eins"

    def test_pread_on_a_kept_descriptor(self):
        from cpuinfo import sysfs
        einer = sysfs.leser(self.pfad(TEMP))
        self.assertEqual((sysfs.ZAEHLER["open"], sysfs.ZAEHLER["pread"]), (1, 0))
        self.assertEqual(einer.roh(), b"41000\n")
        self.assertEqual(einer.zahl(), 41000)
        self.assertEqual(einer.milli(), 41.0)
        fd = einer.fd
        self.aendere(TEMP, 43500)                   # the driver has a new value: same file, same descriptor
        self.assertEqual(einer.milli(), 43.5)
        self.assertEqual(einer.fd, fd)
        self.assertEqual((sysfs.ZAEHLER["open"], sysfs.ZAEHLER["pread"]), (1, 4))

    def test_pool(self):
        from cpuinfo import paths, sysfs
        einer = sysfs.leser(self.pfad(TEMP))
        self.assertIs(sysfs.leser(self.pfad(TEMP)), einer)
        self.assertIsNone(sysfs.leser(self.pfad("sys/nothing")))
        self.assertEqual(sysfs.ZAEHLER["open"], 2, "one open for the file, one failed try")
        self.assertGreaterEqual(einer.fd, 0)
        paths.setze_wurzel(self.wurzel)
        self.assertEqual(einer.fd, -1)
        self.assertIsNot(sysfs.leser(self.pfad(TEMP)), einer)
        self.assertEqual(einer.zahl(), 41000, "a Leser somebody kept opens again by itself")

    def test_pool_limit(self):
        from cpuinfo import sysfs
        for nummer in range(sysfs._POOL_GRENZE + 2):
            self.aendere(f"tmp/many/{nummer}", nummer)
        alle = [sysfs.leser(self.pfad(f"tmp/many/{nummer}")) for nummer in range(sysfs._POOL_GRENZE + 2)]
        self.assertEqual(len(sysfs._pool), sysfs._POOL_GRENZE)
        ueber = alle[-1]
        self.assertNotIn(ueber.pfad, sysfs._pool)
        self.assertEqual(ueber.zahl(), sysfs._POOL_GRENZE + 1)
        self.assertEqual(ueber.fd, -1, "beyond the limit nothing stays open")
        self.assertEqual(ueber.zahl(), sysfs._POOL_GRENZE + 1)
        self.assertEqual(alle[0].zahl(), 0)
        self.assertGreaterEqual(alle[0].fd, 0)
        self.assertIsNone(sysfs.leser(self.pfad("tmp/many/nothing")))

    def test_reopen_after_unlink_and_recreate(self):
        from cpuinfo import sysfs
        einer = sysfs.leser(self.pfad(TEMP))
        self.assertEqual(einer.zahl(), 41000)
        self.entferne(TEMP)                         # device unplugged
        self.assertIsNone(einer.zahl())
        self.assertEqual(einer.fd, -1)
        self.assertIsNone(einer.zahl(), "still gone: one more failed open, no exception")
        self.aendere(TEMP, 39000)                   # plugged in again: a new file under the old name
        self.assertEqual(einer.zahl(), 39000)
        self.assertGreaterEqual(einer.fd, 0)

    def test_descriptor_closed_behind_our_back(self):
        from cpuinfo import sysfs
        einer = sysfs.leser(self.pfad(TEMP))
        os.close(einer.fd)
        self.assertEqual(einer.zahl(), 41000, "EBADF: reopened once")

    def test_no_value_right_now(self):
        """ENODATA and EAGAIN mean 'no value at the moment': None, descriptor kept, no reopen."""
        from cpuinfo import sysfs
        einer = sysfs.leser(self.pfad(TEMP))
        self.assertEqual(einer.zahl(), 41000)
        fd, geoeffnet = einer.fd, sysfs.ZAEHLER["open"]
        for name in ("ENODATA", "EAGAIN"):
            self.fehler(TEMP, "read", name)
            self.assertIsNone(einer.roh())
            self.assertIsNone(einer.zahl())
            self.assertIsNone(einer.milli())
            self.assertEqual(einer.fd, fd)
        self.assertEqual(sysfs.ZAEHLER["open"], geoeffnet)
        self.fehler(TEMP, "read", None)
        self.assertEqual(einer.zahl(), 41000)
        self.assertEqual(einer.fd, fd)

    def test_real_enodata_keeps_the_descriptor(self):
        """The same through the real code path: pread itself raises ENODATA."""
        from cpuinfo import paths, sysfs
        einer = sysfs.leser(self.pfad(TEMP))
        fd = einer.fd
        paths.FAKE = False                          # skip the fixture's error table
        self.addCleanup(setattr, paths, "FAKE", True)
        echt = os.pread

        def kein_wert(*_):
            raise OSError(errno.ENODATA, "No data available")
        os.pread = kein_wert
        try:
            self.assertIsNone(einer.zahl())
        finally:
            os.pread = echt
        self.assertEqual(einer.fd, fd)
        self.assertEqual(einer.zahl(), 41000)

    def test_unreadable(self):
        from cpuinfo import sysfs
        self.fehler(TEMP, "read", "EACCES")
        einer = sysfs.leser(self.pfad(TEMP))
        self.assertIsNotNone(einer, "the file exists")
        self.assertIsNone(einer.zahl())
        self.fehler(TEMP, "read", None)
        self.assertEqual(einer.zahl(), 41000)

    def test_malformed_content(self):
        from cpuinfo import sysfs
        self.aendere("sys/odd", "N/A")
        einer = sysfs.leser(self.pfad("sys/odd"))
        self.assertEqual(einer.roh(), b"N/A\n")
        self.assertIsNone(einer.zahl())
        self.assertIsNone(einer.milli())
        self.aendere("sys/odd", b"")
        self.assertIsNone(einer.zahl())


@unittest.skipUnless(sys.platform.startswith("linux"), "the package runs on Linux only")
class Schreiben(fake.Maschine):
    MASCHINE = "_mini/chips"
    NUR = ("base", "cooling")
    NCT = "sys/devices/platform/nct6775.656/hwmon/hwmon24"

    def test_writes_are_logged_in_order(self):
        from cpuinfo import sysfs
        sysfs.schreibe(self.pfad(f"{self.NCT}/pwm2_enable"), 1)
        sysfs.schreibe(self.pfad(f"{self.NCT}/pwm1"), 200)
        sysfs.schreibe(self.pfad("sys/class/hwmon/hwmon24/pwm1"), "64")
        self.assertEqual(self.schreibfolge(), [(f"/{self.NCT}/pwm2_enable", "1"), (f"/{self.NCT}/pwm1", "200"),
                                               ("/sys/class/hwmon/hwmon24/pwm1", "64")])
        self.assertEqual(sysfs.lies(self.pfad(f"{self.NCT}/pwm1")), "64")
        self.assertEqual(sysfs.ZAEHLER["write"], 3)
        with open(self.pfad("fake/writes.log"), encoding="utf-8") as datei:
            zeiten = [int(zeile.split()[0]) for zeile in datei]
        self.assertEqual(zeiten, sorted(zeiten))

    def test_a_vanished_attribute_is_not_created(self):
        from cpuinfo import sysfs
        with self.assertRaises(FileNotFoundError):
            sysfs.schreibe(self.pfad(f"{self.NCT}/pwm9"), 1)
        self.assertFalse(os.path.exists(self.pfad(f"{self.NCT}/pwm9")))
        self.assertEqual(self.schreibfolge(), [])

    def test_read_only_attribute(self):
        """Mode 0444 stands for an attribute the driver lets nobody write, also when the tests run as root."""
        from cpuinfo import sysfs
        with self.assertRaises(PermissionError):
            sysfs.schreibe(self.pfad(f"{self.NCT}/pwm2"), 0)
        self.assertEqual(sysfs.lies(self.pfad(f"{self.NCT}/pwm2")), "255")
        self.assertEqual(self.schreibfolge(), [], "what does not reach the hardware is not in the log")

    def test_injected_write_error(self):
        from cpuinfo import sysfs
        with self.assertRaises(OSError) as gefangen:
            sysfs.schreibe(self.pfad(f"{self.NCT}/pwm1_enable"), 1)
        self.assertEqual(gefangen.exception.errno, errno.EBUSY)
        self.assertEqual(sysfs.lies(self.pfad(f"{self.NCT}/pwm1_enable")), "5")
        self.assertEqual(self.schreibfolge(), [])
        self.fehler(f"{self.NCT}/pwm1_enable", "write", None)
        sysfs.schreibe(self.pfad(f"{self.NCT}/pwm1_enable"), 1)
        self.assertEqual(self.schreibfolge(), [(f"/{self.NCT}/pwm1_enable", "1")])

    def test_enodata_from_the_manifest(self):
        from cpuinfo import sysfs
        pfad = self.pfad("sys/class/hwmon/hwmon21/pwm1")
        self.assertIsNone(sysfs.lies(pfad))
        einer = sysfs.leser(pfad)
        self.assertIsNone(einer.zahl())
        self.assertGreaterEqual(einer.fd, 0)


@unittest.skipUnless(sys.platform.startswith("linux"), "the package runs on Linux only")
class Ersetzen(fake.Maschine):
    MASCHINE = "_mini/eins"

    def ziel(self):
        return os.path.join(self.wurzel, "fake", "home", "sub", "file.json")

    def test_replace(self):
        from cpuinfo import sysfs
        ziel = self.ziel()
        sysfs.ersetze_datei(ziel, "eins\n")         # creates the directory
        with open(ziel, encoding="utf-8") as datei:
            self.assertEqual(datei.read(), "eins\n")
        erster = os.stat(ziel).st_ino
        sysfs.ersetze_datei(ziel, "zwei ä\n")
        with open(ziel, encoding="utf-8") as datei:
            self.assertEqual(datei.read(), "zwei ä\n")
        self.assertNotEqual(os.stat(ziel).st_ino, erster, "a new file took the place, the old one was never cut")
        self.assertEqual(os.listdir(os.path.dirname(ziel)), ["file.json"])
        sysfs.ersetze_datei(ziel, b"\x00\x01")
        with open(ziel, "rb") as datei:
            self.assertEqual(datei.read(), b"\x00\x01")

    def test_mode(self):
        from cpuinfo import sysfs
        alt = os.umask(0o022)
        self.addCleanup(os.umask, alt)
        sysfs.ersetze_datei(self.ziel(), "x")
        self.assertEqual(stat.S_IMODE(os.stat(self.ziel()).st_mode), 0o644)
        sysfs.ersetze_datei(self.ziel(), "x", modus=0o600)
        self.assertEqual(stat.S_IMODE(os.stat(self.ziel()).st_mode), 0o600)

    def test_stale_temporary_file(self):
        from cpuinfo import sysfs
        ziel = self.ziel()
        os.makedirs(os.path.dirname(ziel))
        rest = f"{ziel}.{os.getpid()}.tmp"
        with open(rest, "w") as datei:
            datei.write("left over by a killed run")
        sysfs.ersetze_datei(ziel, "neu", sync=True)
        with open(ziel) as datei:
            self.assertEqual(datei.read(), "neu")
        self.assertFalse(os.path.exists(rest))

    def test_temporary_symlink_is_not_followed(self):
        from cpuinfo import sysfs
        ziel = self.ziel()
        os.makedirs(os.path.dirname(ziel))
        opfer = os.path.join(self.wurzel, "fake", "victim")
        with open(opfer, "w") as datei:
            datei.write("keep")
        os.symlink(opfer, f"{ziel}.{os.getpid()}.tmp")
        sysfs.ersetze_datei(ziel, "neu")
        with open(opfer) as datei:
            self.assertEqual(datei.read(), "keep")

    def test_failure_leaves_the_old_file(self):
        from cpuinfo import sysfs
        ziel = self.ziel()
        sysfs.ersetze_datei(ziel, "alt")
        echt = os.replace

        def kaputt(*_):
            raise OSError(errno.EIO, "injected")
        os.replace = kaputt
        try:
            with self.assertRaises(OSError):
                sysfs.ersetze_datei(ziel, "neu")
        finally:
            os.replace = echt
        with open(ziel) as datei:
            self.assertEqual(datei.read(), "alt")
        self.assertEqual(os.listdir(os.path.dirname(ziel)), ["file.json"])

    def test_nothing_is_written_under_sudo(self):
        from cpuinfo import paths, sysfs
        paths.NUR_LESEN = True
        self.addCleanup(setattr, paths, "NUR_LESEN", False)
        with self.assertRaises(PermissionError):
            sysfs.ersetze_datei(self.ziel(), "x")
        self.assertFalse(os.path.exists(os.path.dirname(self.ziel())))


if __name__ == "__main__":
    unittest.main()
