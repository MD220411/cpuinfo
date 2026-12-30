"""install/doctor.py: complete, English, without personal data, and without network access."""

from __future__ import annotations

import contextlib
import fcntl
import io
import json
import os
import re
import socket
import unittest
from unittest import mock

from . import fake
from .test_dienstctl import schreibe
from .test_install import optionen

MASCHINEN = sorted(n for n in os.listdir(fake.FIXTURES) if os.path.isdir(os.path.join(fake.FIXTURES, n)))


def bericht():
    from cpuinfo.install import doctor
    with mock.patch.object(socket, "socket", side_effect=AssertionError("network")):
        return doctor.bericht()


class AlleFixtures(unittest.TestCase):
    def test_every_machine(self):
        for maschine in MASCHINEN:
            with self.subTest(maschine):
                fall = type("Eine", (fake.Maschine,), {"MASCHINE": maschine, "runTest": lambda self: None})()
                fall.setUp()
                try:
                    text = bericht()
                    self.assertNotIn("ERROR", text)
                    self.assertNotIn(fall.wurzel, text)
                    for titel in ("Program", "CPU", "GPU", "Cooling", "Fan state", "Setup", "Service"):
                        self.assertIn(f"== {titel} ==\n", text)
                finally:
                    fall.doCleanups()


class Kraken(fake.Maschine):
    MASCHINE = "intel_nvidia_kraken"

    def test_nothing_personal(self):
        from cpuinfo import host, i18n
        self.addCleanup(i18n.setze_sprache, i18n.SPRACHE)
        i18n.setze_sprache("de")
        self.aendere("etc/hostname", "zaphod-pc")
        with open(self.pfad("fake/passwd"), "w", encoding="utf-8") as datei:
            datei.write("1000 trillian\n")
        host._zuruecksetzen()
        heim = self.pfad("home/trillian")
        for name in ("HOME",):
            os.environ[name] = heim
        os.environ["PATH"] = heim + "/.local/bin"
        schreibe(heim + "/.local/bin/cpuinfo", "#!/usr/bin/python3\n", 0o755)
        from cpuinfo import config
        config.aendern(lambda cfg: config.eintrag(cfg, "x@usb-1e71:300e#deadbeef", "fan1").update(mode="fixed", duty=50))
        text = bericht()
        for wort in ("trillian", "zaphod", "deadbeef", "#d"):
            self.assertNotIn(wort, text)
        self.assertNotRegex(text, r"(?i)\b[0-9a-f]{2}(:[0-9a-f]{2}){5}\b")
        self.assertIn("cpuinfo: ~/.local/bin/cpuinfo (FOREIGN program or old script)", text)
        self.assertNotRegex(text, "[äöüß]")
        self.assertEqual(i18n.SPRACHE, "de", "restored")

    def test_masks(self):
        from cpuinfo.install import doctor
        self.assertEqual(doctor._anonym("a /home/eve/x b '/home/bob' 00:1a:2B:3c:4d:5e pci 0000:01:00.0"),
                         "a /home/<user>/x b '/home/<user>' <mac> pci 0000:01:00.0")

    def test_leftover_fan_state(self):
        from cpuinfo import host, paths
        eintrag = {"boot_id": host.boot_id(), "channels": [{"device": "nct6798@nct6775.656", "nr": 2}]}
        self.assertIn("recorded in fan-state.json: nothing", bericht())
        schreibe(paths.fan_state_datei(), json.dumps(eintrag))
        self.assertIn("nct6798@nct6775.656 2  LEFTOVER of an earlier run", bericht())
        self.aendere("proc/7000/cmdline", b"python3\0/x/current\0--service\0")
        fd = os.open(paths.dienst_sperre(), os.O_RDWR | os.O_CREAT, 0o600)
        self.addCleanup(os.close, fd)
        fcntl.flock(fd, fcntl.LOCK_EX)
        os.write(fd, b"7000")
        text = bericht()
        self.assertNotIn("LEFTOVER", text)
        self.assertIn("service lock: held by a running service", text)

    def test_conflicts(self):
        from cpuinfo.cooling import konflikt
        with mock.patch.object(konflikt, "fremde", return_value=[(4242, "coolercontrold")]):
            self.assertIn("other fan control: coolercontrold (pid 4242) is RUNNING", bericht())

    def test_rules(self):
        from cpuinfo import config
        from cpuinfo.install import distro, setup
        cfg = config.laden()
        self.assertIn("72-cpuinfo.rules: missing", bericht())
        self.aendere("etc/udev/rules.d/72-cpuinfo.rules",
                     setup.regeln(setup.plan(cfg, setup.suche(cfg), None, distro.erkenne()), 1000).rstrip("\n"))
        self.aendere("etc/udev/rules.d/72-cpuinfo-strom.rules", "x")
        text = bericht()
        self.assertRegex(text, r"72-cpuinfo\.rules: present, sha256 [0-9a-f]{16}\n  covers kraken2023: pwm1 pwm1_enable ")
        self.assertIn("  covers USB device 1e71:300e\n", text)
        self.assertIn("72-cpuinfo-strom.rules: legacy rules (working)", text)

    def test_one_broken_part(self):
        from cpuinfo.install import doctor
        teile = (("Bad", lambda: 1 / 0), ("Good", lambda: ["fine"]))
        with mock.patch.object(doctor, "TEILE", teile):
            self.assertEqual(doctor.bericht(), "== Bad ==\nERROR ZeroDivisionError: division by zero\n\n== Good ==\nfine\n")

    def test_command(self):
        from cpuinfo._version import REPO
        from cpuinfo.install import doctor
        aus = io.StringIO()
        vorher = sorted(os.listdir(self.pfad("fake/home")))
        with contextlib.redirect_stdout(aus):
            self.assertEqual(doctor.doctor(optionen()), 0)
        self.assertTrue(re.search(f"updates from: https://github.com/{REPO}/releases \\(not contacted\\)", aus.getvalue()))
        self.assertEqual(sorted(os.listdir(self.pfad("fake/home"))), vorher)


if __name__ == "__main__":
    unittest.main()
