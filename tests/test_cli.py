"""Command line: which mode runs, which combinations are refused, exit codes, and the settings that --set & co. write."""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import sys
import unittest
from unittest import mock

from . import fake
from .tui import Tui

LINUX = sys.platform.startswith("linux")
KRAKEN = "kraken2023@usb-1e71:300e#e0e3901d"
MOTHERBOARD = "nct6798@nct6775.656"


@unittest.skipUnless(LINUX, "the package runs on Linux only")
class Aufrufe(unittest.TestCase):
    """Runs of the whole program on fixture machines."""
    MASCHINE = "amd_radeon_corsair"

    def setUp(self):
        self.wurzel = fake.baue(self.MASCHINE)
        self.addCleanup(fake.loesche, self.wurzel)
        self.cfg = os.path.join(self.wurzel, "fake", "xdg", "config", "cpuinfo", "config.json")

    def lauf(self, *args, **mehr):
        """(exit code, stdout, stderr); nothing may end in a traceback or write to the hardware."""
        code, ausgabe, fehler = fake.starte(self.wurzel, *args, **mehr)
        self.assertNotIn("Traceback", fehler)
        self.assertEqual(fake.schreibfolge(self.wurzel), [], "only the service writes to the hardware")
        return code, ausgabe, fehler

    def kanaele(self, geraet) -> dict:
        with open(self.cfg, encoding="utf-8") as datei:
            return json.load(datei)["cooling"]["devices"][geraet]["channels"]


class Optionen(Aufrufe):
    def test_help_in_both_languages(self):
        code, englisch, fehler = self.lauf("--help")
        self.assertEqual((code, fehler), (0, ""))
        code, deutsch, _ = self.lauf("--lang", "de", "-h", lang=None)
        self.assertEqual(code, 0)
        self.assertIn("show this help", englisch)
        self.assertIn("diese Hilfe zeigen", deutsch)
        for flagge in ("--once", "--limit", "--list-devices", "--set", "--install", "--service-ctl", "--restore-fans"):
            self.assertIn(flagge, englisch)
            self.assertIn(flagge, deutsch)
        for versteckt in "--einmal", "--dienst", "--einrichten", "--pumpe", "--supervised", "--service ":
            self.assertNotIn(versteckt, englisch)

    def test_language_order(self):
        """--lang, then CPUINFO_LANG, then the settings."""
        os.makedirs(os.path.dirname(self.cfg), exist_ok=True)
        with open(self.cfg, "w", encoding="utf-8") as datei:
            json.dump({"version": 2, "language": "de"}, datei)
        self.assertIn("diese Hilfe", self.lauf("-h", lang=None)[1])
        self.assertIn("show this", self.lauf("-h", lang="en")[1])
        self.assertIn("diese Hilfe", self.lauf("-h", "--lang=de", lang="en")[1])

    def test_refused_combinations(self):
        for args in (["--once", "--doctor"], ["--install", "--uninstall"], ["--once", "--pump", "quiet"], ["--role", "fan"],
                     ["--purge"], ["--limit", "20"], ["--limit", "x"], ["--interval", "0.1"], ["--interval", "nan"],
                     ["--theme", "pink"], ["--onc"], ["--service-ctl", "x"], ["--set", "nonsense"], ["file"]):
            with self.subTest(args=args):
                code, ausgabe, fehler = self.lauf(*args)
                self.assertEqual((code, ausgabe), (2, ""))
                self.assertIn("cpuinfo: ", fehler)

    def test_without_a_terminal_the_values_once(self):
        code, ausgabe, fehler = self.lauf()
        self.assertEqual((code, fehler), (0, ""))
        self.assertIn("Ryzen 7 5800X", ausgabe)

    def test_service_status(self):
        code, ausgabe, _ = self.lauf("--service-ctl", "status")
        self.assertEqual(code, 3)
        self.assertIn("The cooling service is not running.", ausgabe)

    def test_restore_fans_with_nothing_to_do(self):
        self.assertEqual(self.lauf("--restore-fans"), (0, "", ""))


class Kuehlung(Aufrufe):
    def test_list_devices(self):
        code, ausgabe, fehler = self.lauf("--list-devices")
        self.assertEqual((code, fehler), (0, ""))
        self.assertIn("0  Corsair Commander Pro", ausgabe)
        self.assertIn(MOTHERBOARD, ausgabe)
        self.assertRegex(ausgabe, r"fan1 +Fan 1 +unknown +auto +1121 RPM +42 % +can be controlled")

    def test_unknown_role_is_asked_for(self):
        """Without an answer nothing is taken over: a pump on a fan header would stop."""
        code, _, fehler = self.lauf("--set", "1:fan1=60", "--yes")
        self.assertEqual(code, 2)
        self.assertIn("--role", fehler)
        self.assertFalse(os.path.exists(self.cfg))

    def test_nobody_confirms(self):
        code, _, fehler = self.lauf("--set", "1:fan1=60", "--role", "fan")
        self.assertEqual(code, 2)
        self.assertIn("--yes", fehler)
        self.assertFalse(os.path.exists(self.cfg))

    def test_set(self):
        code, ausgabe, fehler = self.lauf("--set", f"{MOTHERBOARD}:fan1=60%@gpu", "--role", "fan", "--yes")
        self.assertIn("Saved: Motherboard (NCT6798), Fan 1: 60 %", ausgabe)
        self.assertEqual(code, 1, "saved, but no service can run from a source tree")
        self.assertIn("The cooling service is not running", fehler)
        kanal = self.kanaele(MOTHERBOARD)["fan1"]
        self.assertEqual({name: kanal[name] for name in ("mode", "duty", "source", "role", "role_confirmed")},
                         {"mode": "fixed", "duty": 60, "source": "gpu", "role": "fan", "role_confirmed": True})
        # what was confirmed once is not asked again
        self.lauf("--set", "1:fan1=kühl")
        kanal = self.kanaele(MOTHERBOARD)["fan1"]
        self.assertEqual((kanal["mode"], kanal["preset"], kanal["source"]), ("preset", "cool", "gpu"))
        self.assertEqual(self.lauf("--set", "1:fan1=auto")[0], 0, "nothing is controlled any more")
        self.assertEqual(self.kanaele(MOTHERBOARD)["fan1"]["mode"], "auto")

    def test_all_or_nothing(self):
        code, _, fehler = self.lauf("--set", "1:fan1=60", "--set", "1:fan77=60", "--role", "fan", "--yes")
        self.assertEqual(code, 1)
        self.assertIn("has no channel fan77", fehler)
        self.assertFalse(os.path.exists(self.cfg))

    def test_wrong_targets(self):
        for angabe, code, text in (("7:fan1=60", 1, "There is no device 7"), ("1:fan1=10", 2, "not possible here"),
                                   ("1:fan1=101", 2, "not possible here"), ("1:fan1=-30", 2, "not possible here"),
                                   ("1:fan1=60@moon", 2, "not possible here"), ("1:fan1=", 2, "DEV:CHANNEL=VALUE")):
            with self.subTest(angabe=angabe):
                ist, _, fehler = self.lauf("--set", angabe, "--role", "fan", "--yes")
                self.assertEqual(ist, code)
                self.assertIn(text, fehler)
        self.assertFalse(os.path.exists(self.cfg))

    def test_no_liquid_cooler(self):
        for args in ["--pump", "quiet"], ["--fan", "quiet"], ["--display", "cpu"]:
            self.assertEqual(self.lauf(*args)[0], 1)

    def test_foreign_settings_are_not_overwritten(self):
        os.makedirs(os.path.dirname(self.cfg), exist_ok=True)
        inhalt = '{"version": 99, "x": 1}'
        with open(self.cfg, "w", encoding="utf-8") as datei:
            datei.write(inhalt)
        code, _, fehler = self.lauf("--set", "1:fan1=60", "--role", "fan", "--yes")
        self.assertEqual(code, 1)
        self.assertIn("newer version", fehler)
        with open(self.cfg, encoding="utf-8") as datei:
            self.assertEqual(datei.read(), inhalt)

    def test_questions_in_a_terminal(self):
        """Role and take-over are asked for; the default is no."""
        for antworten, gespeichert in ((["1", "\r", "\r"], False), (["1", "\r", "y", "\r"], True)):
            with Tui(100, 30, ["--set", "1:fan1=normal"], {"CPUINFO_ROOT": self.wurzel, "CPUINFO_LANG": "en",
                                                           "XDG_CONFIG_HOME": os.path.dirname(os.path.dirname(self.cfg))}) as tui:
                self.assertTrue(tui.warte_auf(r"What is connected to Fan 1"), tui.ausgabe)
                tui.tasten(antworten)
                self.assertEqual(tui.ende(), 1, tui.ausgabe)
            self.assertEqual(os.path.exists(self.cfg), gespeichert)
        self.assertEqual(self.kanaele(MOTHERBOARD)["fan1"]["role"], "fan")


class Wasserkuehlung(Aufrufe):
    MASCHINE = "intel_nvidia_kraken"

    def test_old_flags(self):
        """--pumpe, --lüfter and --display with the German values of version 1."""
        _, ausgabe, _ = self.lauf("--pumpe", "leise", "--lüfter", "80", "--display", "wasser", "--yes")
        self.assertEqual(ausgabe.count("Saved: "), 3, ausgabe)
        self.assertIn("until it loses power", ausgabe)
        self.assertNotIn("Automatic control is restored", ausgabe, "the curve stays in the cooler")
        with open(self.cfg, encoding="utf-8") as datei:
            geraet = json.load(datei)["cooling"]["devices"][KRAKEN]
        self.assertEqual(geraet["channels"]["pump"]["preset"], "quiet")
        self.assertEqual((geraet["channels"]["fan"]["mode"], geraet["channels"]["fan"]["duty"]), ("fixed", 80))
        self.assertEqual(geraet["lcd"]["mode"], "liquid")

    def test_channel_that_cannot_be_controlled(self):
        code, _, fehler = self.lauf("--set", "1:fan1=60", "--role", "fan", "--yes")
        self.assertEqual(code, 1)
        self.assertIn("Fan 1", fehler)
        self.assertFalse(os.path.exists(self.cfg))

    def test_not_an_image(self):
        self.assertNotEqual(self.lauf("--display", "/no/such/file.png")[0], 0)
        self.assertFalse(os.path.exists(self.cfg))


@unittest.skipUnless(LINUX, "the package runs on Linux only")
class Verdrahtung(unittest.TestCase):
    """Inside this process, with the functions behind the modes replaced: nothing here acts."""

    def setUp(self):
        from cpuinfo import cli, i18n
        self.cli = cli
        self.addCleanup(i18n.setze_sprache, i18n.SPRACHE)
        flicken = mock.patch.dict(os.environ, {"CPUINFO_LANG": "en"})
        flicken.start()
        self.addCleanup(flicken.stop)
        os.environ.pop("CPUINFO_ALLOW_LEGACY", None)

    def rufe(self, *args):
        """(exit code, stdout + stderr)"""
        aus = io.StringIO()
        with contextlib.redirect_stdout(aus), contextlib.redirect_stderr(aus):
            code = self.cli.main(list(args))
        return code, aus.getvalue()

    def test_installer_modes_get_the_options(self):
        for flagge, ziel in (("--install", "installer.installieren"), ("--uninstall", "installer.deinstallieren"),
                             ("--rollback", "installer.zurueckrollen"), ("--setup", "setup.einrichten"),
                             ("--einrichten", "setup.einrichten"), ("--install-deps", "deps.installieren"),
                             ("--update", "update.aktualisieren"), ("--check-update", "update.pruefen"),
                             ("--doctor", "doctor.doctor")):
            with self.subTest(flagge=flagge), mock.patch.object(self.cli, "_gesperrt", return_value=False), \
                    mock.patch(f"cpuinfo.install.{ziel}", return_value=7) as funktion:
                self.assertEqual(self.rufe(flagge, "--yes", "--dry-run", "--no-root", "--no-service", "--no-desktop",
                                           "--force")[0], 7)
                (optionen,), _ = funktion.call_args
                self.assertIsInstance(optionen, argparse.Namespace)
                for name in "yes", "dry_run", "no_root", "no_service", "no_desktop", "force":
                    self.assertIs(getattr(optionen, name), True)
                self.assertIs(optionen.purge, False)

    def test_service_flags(self):
        for args, erwartet in ((["--service"], (False, False)), (["--service", "--supervised"], (True, False)),
                               (["--supervised", "--service"], (True, False)), (["--dienst"], (False, True))):
            with self.subTest(args=args), mock.patch.object(self.cli, "_gesperrt", return_value=False), \
                    mock.patch("cpuinfo.service.dienst", return_value=5) as dienst:
                self.assertEqual(self.rufe(*args)[0], 5)
                (ueberwacht,), mehr = dienst.call_args
                self.assertEqual((ueberwacht, mehr["alt"]), erwartet)

    def test_restore_fans(self):
        with mock.patch("cpuinfo.service.restore_fans", return_value=4) as zurueck, \
                mock.patch.object(self.cli, "_parser", side_effect=AssertionError("no argparse")):
            self.assertEqual(self.rufe("--restore-fans")[0], 4)
        zurueck.assert_called_once_with()

    def test_source_tree_is_locked(self):
        """What changes the system or the fans never runs from a source tree on a real machine."""
        ziele = ("service.dienst", "install.setup.einrichten", "install.installer.installieren",
                 "install.installer.deinstallieren", "install.installer.zurueckrollen", "install.deps.installieren")
        with contextlib.ExitStack() as stapel:
            for ziel in ziele:
                stapel.enter_context(mock.patch("cpuinfo." + ziel, side_effect=AssertionError("must not run")))
            stapel.enter_context(mock.patch.object(self.cli.paths, "FAKE", False))
            for flagge in "--service", "--dienst", "--setup", "--install", "--uninstall", "--rollback", "--install-deps":
                with self.subTest(flagge=flagge):
                    code, text = self.rufe(flagge)
                    self.assertEqual(code, 2)
                    self.assertIn("disabled in development tree", text)

    def test_service_ctl(self):
        for wort, name in ("start", "starten"), ("stop", "stoppen"), ("restart", "neustarten"):
            for gut in True, False:
                with mock.patch(f"cpuinfo.dienstctl.{name}", return_value=(gut, "said")):
                    self.assertEqual(self.rufe("--service-ctl", wort), (0 if gut else 1, "said\n"))

    def test_ctrl_c(self):
        with mock.patch.object(self.cli, "_haupt", side_effect=KeyboardInterrupt):
            self.assertEqual(self.cli.main([]), 130)


if __name__ == "__main__":
    unittest.main()
