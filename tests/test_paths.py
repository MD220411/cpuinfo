"""paths.py: root switching with reset callbacks, XDG locations, runtime and state directory rules."""

from __future__ import annotations

import os
import stat
import sys
import unittest

from . import fake


@unittest.skipUnless(sys.platform.startswith("linux"), "the package runs on Linux only")
class Wurzelwechsel(fake.Maschine):
    MASCHINE = "_mini/eins"

    def test_two_fixtures_in_one_process(self):
        from cpuinfo import host, hwmon, paths, sysfs
        chips = hwmon.scan()
        self.assertEqual([c.name for c in chips], ["coretemp"])
        self.assertEqual(host.uid(), 1001)
        erster = sysfs.leser(chips[0].temps[0][2])
        self.assertEqual(erster.zahl(), 41000)
        self.assertEqual(host.last(), (0.1, 0.2, 0.3))

        zweite = fake.baue("_mini/zwei")
        self.addCleanup(fake.loesche, zweite)
        paths.setze_wurzel(zweite)
        self.assertEqual(erster.fd, -1, "the pool is closed when the root changes")
        self.assertTrue(paths.SYS.startswith(zweite) and paths.PROC == zweite + "/proc")
        chips = hwmon.scan()
        self.assertEqual([c.name for c in chips], ["coretemp", "k10temp"])
        self.assertTrue(all(c.pfad.startswith(zweite + "/sys/devices/") for c in chips))
        self.assertEqual(host.uid(), 1002)
        self.assertEqual(host.nutzername(1002), "zwei")
        self.assertEqual(host.last(), (1.5, 2.5, 3.5))
        zweiter = sysfs.leser(chips[0].temps[0][2])
        self.assertIsNot(zweiter, erster)
        self.assertEqual(zweiter.zahl(), 52000)
        self.assertEqual(sysfs.lies_zahl(f"{paths.SYS}/class/hwmon/hwmon0/temp1_input"), 52000)

        paths.setze_wurzel(self.wurzel)         # and back
        self.assertEqual(host.uid(), 1001)
        self.assertEqual([c.name for c in hwmon.scan()], ["coretemp"])
        self.assertEqual(sysfs.leser(hwmon.scan()[0].temps[0][2]).zahl(), 41000)

    def test_callbacks_run_in_registration_order(self):
        from cpuinfo import paths
        folge = []

        def erster():
            folge.append(("a", paths.ROOT))

        def zweiter():
            folge.append(("b", paths.ROOT))
        vorher = list(paths._rueckrufe)
        self.addCleanup(lambda: paths._rueckrufe.__setitem__(slice(None), vorher))
        paths.bei_wechsel(erster)
        paths.bei_wechsel(zweiter)
        paths.bei_wechsel(erster)               # registered once only
        paths.setze_wurzel(self.wurzel + "/")
        self.assertEqual(folge, [("a", self.wurzel), ("b", self.wurzel)])
        self.assertEqual(paths._rueckrufe.index(erster) + 1, paths._rueckrufe.index(zweiter))

    def test_roots_and_helpers(self):
        from cpuinfo import paths
        self.assertTrue(paths.FAKE)
        for name in ("SYS", "PROC", "ETC", "USR", "DEV", "RUN"):
            self.assertEqual(getattr(paths, name), f"{self.wurzel}/{name.lower()}")
        self.assertEqual(paths.echt(f"{paths.SYS}/class/hwmon"), "/sys/class/hwmon")
        self.assertEqual(paths.echt(self.wurzel), "/")
        self.assertEqual(paths.echt("/somewhere/else"), "/somewhere/else")
        self.assertEqual(paths.echt(self.wurzel + "x/sys"), self.wurzel + "x/sys")
        self.assertEqual(paths.fake("addr", "eth0"), f"{self.wurzel}/fake/addr/eth0")
        paths.setze_wurzel("")
        self.assertFalse(paths.FAKE)
        self.assertEqual((paths.SYS, paths.PROC, paths.RUN), ("/sys", "/proc", "/run"))
        self.assertEqual(paths.echt("/sys/class"), "/sys/class")

    def test_xdg_locations_follow_the_environment(self):
        from cpuinfo import paths
        basis = os.path.join(self.wurzel, "fake", "xdg")
        self.assertEqual(paths.config_dir(), f"{basis}/config/cpuinfo")
        self.assertEqual(paths.config_datei(), f"{basis}/config/cpuinfo/config.json")
        self.assertEqual(paths.config_alt(), f"{basis}/config/cpuinfo.json")
        self.assertEqual(paths.daten_dir(), f"{basis}/data/cpuinfo")
        self.assertEqual(paths.cache_dir(), f"{basis}/cache/cpuinfo")
        self.assertEqual(paths.systemd_nutzer_dir(), f"{basis}/config/systemd/user")
        self.assertEqual(paths.autostart_dir(), f"{basis}/config/autostart")
        self.assertEqual(paths.anwendungen_dir(), f"{basis}/data/applications")
        heim = os.environ["HOME"]
        self.assertEqual(paths.heim(), heim)
        self.assertEqual(paths.nutzer_bin(), f"{heim}/.local/bin")
        for name in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME"):
            del os.environ[name]
        self.assertEqual(paths.config_dir(), f"{heim}/.config/cpuinfo")
        self.assertEqual(paths.daten_dir(), f"{heim}/.local/share/cpuinfo")
        self.assertEqual(paths.cache_dir(), f"{heim}/.cache/cpuinfo")
        os.environ["XDG_CONFIG_HOME"] = "relative/path"         # not absolute: ignored, as the XDG rules say
        self.assertEqual(paths.config_dir(), f"{heim}/.config/cpuinfo")

    def test_runtime_dir_from_the_environment(self):
        from cpuinfo import paths
        lauf = os.environ["XDG_RUNTIME_DIR"]
        self.assertEqual(paths.laufzeit_dir(), f"{lauf}/cpuinfo")
        self.assertEqual(paths.status_datei(), f"{lauf}/cpuinfo/status.json")
        # The history stays outside the directory that systemd removes with the old unit.
        self.assertEqual(paths.verlauf_datei(), f"{lauf}/cpuinfo-history-v2.json")
        self.assertEqual(paths.verlauf_alt(), f"{lauf}/cpuinfo-verlauf.json")
        self.assertFalse(os.path.exists(paths.laufzeit_dir()), "asking for a path creates nothing here")

    def test_runtime_dir_without_the_variable(self):
        from cpuinfo import paths
        del os.environ["XDG_RUNTIME_DIR"]
        uid = os.getuid()
        # 1. /run/user/<uid> exists and is ours
        lauf = f"{self.wurzel}/run/user/{uid}"
        os.makedirs(lauf)
        self.assertEqual(paths.laufzeit_dir(), f"{lauf}/cpuinfo")
        self.assertEqual(paths.verlauf_datei(), f"{lauf}/cpuinfo-history-v2.json")
        self.assertEqual(paths.verlauf_alt(), f"{lauf}/cpuinfo-verlauf.json")
        # 2. no such directory: a private one in /tmp, created 0700
        os.rmdir(lauf)
        ersatz = f"{self.wurzel}/tmp/cpuinfo-{uid}"
        self.assertEqual(paths.laufzeit_dir(), ersatz)
        zustand = os.lstat(ersatz)
        self.assertTrue(stat.S_ISDIR(zustand.st_mode))
        self.assertEqual(stat.S_IMODE(zustand.st_mode), 0o700)
        self.assertEqual(paths.status_datei(), f"{ersatz}/status.json")
        self.assertEqual(paths.verlauf_datei(), f"{ersatz}/history-v2.json")
        # 3. somebody else can enter that directory: not trusted, the cache takes over
        os.chmod(ersatz, 0o755)
        self.assertEqual(paths.laufzeit_dir(), os.path.join(paths.cache_dir(), "run"))
        self.assertEqual(stat.S_IMODE(os.lstat(paths.laufzeit_dir()).st_mode), 0o700)
        # 4. a symlink in its place is not followed
        os.chmod(ersatz, 0o700)
        os.rmdir(ersatz)
        os.symlink(self.wurzel, ersatz)
        self.assertEqual(paths.laufzeit_dir(), os.path.join(paths.cache_dir(), "run"))

    def test_state_dir(self):
        from cpuinfo import paths
        fest = os.environ["CPUINFO_STATE_DIR"]
        self.assertEqual(paths.fest_dir(), fest)
        self.assertEqual(paths.fan_state_datei(), f"{fest}/fan-state.json")
        self.assertEqual(paths.dienst_sperre(), f"{fest}/service.lock")
        del os.environ["CPUINFO_STATE_DIR"]
        os.environ["XDG_STATE_HOME"] = "/nowhere/state"         # ignored on purpose
        self.assertEqual(paths.fest_dir(), f"{self.wurzel}/fake/state")

    def test_how_the_program_is_called(self):
        """In hints: the installed launcher, else the downloaded file, else the source tree."""
        import shlex
        from unittest import mock
        from cpuinfo import paths
        self.assertIsNone(paths.starter())
        self.assertEqual(paths.programm(), "python3 -m cpuinfo")
        self.assertEqual(paths.aufruf()[1:], ["-m", "cpuinfo"])
        self.assertFalse(paths.installiert())
        with mock.patch.object(paths, "archiv", return_value="/home/a b/cpuinfo.pyz"):
            self.assertEqual(paths.programm(), "python3 '/home/a b/cpuinfo.pyz'")
            self.assertEqual(paths.aufruf()[1:], ["/home/a b/cpuinfo.pyz"])
        os.makedirs(paths.nutzer_bin(), exist_ok=True)
        starter = os.path.join(paths.nutzer_bin(), "cpuinfo")
        for inhalt, gefunden in (b"#!/bin/sh\nsomebody else's program\n", None), (
                b"#!/bin/sh\n" + paths.STARTER_MARKE + b"\n", starter):
            with open(starter, "wb") as datei:
                datei.write(inhalt)
            os.chmod(starter, 0o755)
            self.assertEqual(paths.starter(), gefunden)
        self.assertEqual(paths.programm(), shlex.quote(starter), "sudo does not search ~/.local/bin")
        with mock.patch.dict(os.environ, {"PATH": "/usr/bin"}):
            self.assertEqual(paths.programm(kurz=True), shlex.quote(starter))
        with mock.patch.dict(os.environ, {"PATH": paths.nutzer_bin()}):
            self.assertEqual(paths.programm(kurz=True), "cpuinfo")

    def test_state_dir_on_a_real_system_comes_from_the_passwd_home(self):
        from cpuinfo import paths
        del os.environ["CPUINFO_STATE_DIR"]
        os.environ["HOME"] = "/nowhere/home"                    # ignored on purpose
        os.environ["XDG_STATE_HOME"] = "/nowhere/state"
        heim = os.path.join(self.wurzel, "fake", "passwd-home")
        os.makedirs(heim)
        echt = paths._passwd_heim
        self.addCleanup(setattr, paths, "_passwd_heim", echt)
        paths._passwd_heim = lambda: heim
        paths.setze_wurzel("")
        ordner = paths.fest_dir()
        self.assertEqual(ordner, f"{heim}/.local/state/cpuinfo")
        self.assertEqual(stat.S_IMODE(os.lstat(ordner).st_mode), 0o700)
        os.chmod(ordner, 0o755)                                 # a looser mode is tightened
        self.assertEqual(paths.fest_dir(), ordner)
        self.assertEqual(stat.S_IMODE(os.lstat(ordner).st_mode), 0o700)


if __name__ == "__main__":
    unittest.main()
