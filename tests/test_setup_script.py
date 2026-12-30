"""install/setup.py and rechte.py: plan, udev rules, both root scripts (run with stubs), ways to become root."""

from __future__ import annotations

import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import unittest
from unittest import mock

from . import fake
from . import test_install as basis
from .test_dienstctl import lies, schreibe
from .test_install import optionen

SHELLS = [s for s in ("sh", "dash", "bash") if shutil.which(s)]
MASCHINEN = sorted(n for n in os.listdir(fake.FIXTURES) if os.path.isdir(os.path.join(fake.FIXTURES, n)))


def entwurf_von(cfg=None):
    from cpuinfo import config
    from cpuinfo.install import distro, setup
    cfg = cfg or config.laden()
    return setup.plan(cfg, setup.suche(cfg), setup._strom(), distro.erkenne())


def pruefe_syntax(fall, text):
    for shell in SHELLS:
        lauf = subprocess.run([shell, "-n"], input=text.encode(), stderr=subprocess.PIPE)
        fall.assertEqual((lauf.returncode, lauf.stderr), (0, b""), shell)


def pruefe_regeln(fall, text):
    """The two properties that keep other devices of the same vendor closed, and the form."""
    zeilen = text.splitlines()
    fall.assertRegex(zeilen[0], r"\A# Created by cpuinfo --setup for uid \d+\. ")
    for zeile in zeilen[1:]:
        fall.assertRegex(zeile, r'\AACTION!="remove", SUBSYSTEM=="(hwmon|powercap|hidraw|usb)", ')
        fall.assertEqual("idVendor" in zeile, "idProduct" in zeile, zeile)
        if '"usb"' in zeile or '"hidraw"' in zeile:
            fall.assertIn("idProduct", zeile)
        if '"hwmon"' in zeile:
            fall.assertRegex(zeile, r'ATTR\{name\}=="[A-Za-z0-9_.]+", (KERNELS=="|ATTRS\{idV|DEVPATH=="/devices/virtual)')
        fall.assertNotIn("SUBSYSTEMS", zeile)
        fall.assertNotRegex(zeile, r'(?<!\$)\$(?!\$)|0?666|o\+')
        fall.assertEqual(zeile.count('"') % 2, 0)


@unittest.skipUnless(sys.platform.startswith("linux"), "the package runs on Linux only")
class AlleFixtures(unittest.TestCase):
    """Every machine we have: a plan, valid rules, valid scripts."""

    def test_every_machine(self):
        for maschine in MASCHINEN:
            with self.subTest(maschine):
                fall = type("Eine", (fake.Maschine,), {"MASCHINE": maschine, "runTest": lambda self: None})()
                fall.setUp()
                try:
                    from cpuinfo.install import setup
                    entwurf = entwurf_von()
                    json.dumps(entwurf)
                    text = setup.regeln(entwurf, 1000)
                    if text:
                        pruefe_regeln(self, text)
                    pruefe_syntax(self, setup.root_skript(entwurf, 1000))
                    for eintrag in entwurf["devices"]:          # everything selected: still valid
                        for kanal in eintrag["channels"]:
                            kanal["selected"] = True
                    text = setup.regeln(entwurf, 1000)
                    if text:
                        pruefe_regeln(self, text)
                    self.assertIsInstance(setup.freischaltbar(entwurf), list)
                finally:
                    fall.doCleanups()
        self.assertGreater(len(MASCHINEN), 10)


class Kraken(fake.Maschine):
    MASCHINE = "intel_nvidia_kraken"

    def test_rules(self):
        from cpuinfo.install import setup
        self.assertNotIn("powercap", setup.regeln(entwurf_von(), 1000), "readable for everybody here")
        for name in ("", "intel-rapl:0:0/"):            # as the kernel creates them
            os.chmod(self.pfad(f"sys/devices/virtual/powercap/intel-rapl/intel-rapl:0/{name}energy_uj"), 0o400)
        text = setup.regeln(entwurf_von(), 1000)
        usb = '"1e71", ATTRS{idProduct}=="300e"'
        self.assertIn('ACTION!="remove", SUBSYSTEM=="hwmon", ATTR{name}=="kraken2023", ATTRS{idVendor}==' + usb, text)
        zeile = next(z for z in text.splitlines() if "kraken2023" in z)
        self.assertEqual(re.search(r"for f in ([^;]+);", zeile)[1].split(),
                         ["pwm1", "pwm1_enable", "temp1_auto_point*_pwm", "pwm2", "pwm2_enable",
                          "temp2_auto_point*_pwm"])
        self.assertIn('SUBSYSTEM=="hidraw", ATTRS{idVendor}==' + usb + ', TAG+="uaccess", GROUP="cpuinfo", MODE="0660"',
                      text)
        self.assertIn('SUBSYSTEM=="usb", ENV{DEVTYPE}=="usb_device", ATTR{idVendor}=="1e71", ATTR{idProduct}=="300e"',
                      text)
        self.assertIn('SUBSYSTEM=="powercap", KERNEL=="intel-rapl*"', text)
        self.assertIn("chown 1000:cpuinfo $$f && chmod 0440 $$f", text)

    def test_the_command_in_the_rule(self):
        """udev runs it with sh: a missing directory does nothing, and only the listed files change."""
        from cpuinfo.install import setup
        zeile = next(z for z in setup.regeln(entwurf_von(), 1000).splitlines() if "kraken2023" in z)
        befehl = re.search(r'RUN\+="/bin/sh -c \'(.*)\'"', zeile)[1].replace("$$", "$")
        ordner = self.pfad("test/dir")
        for name in ("pwm1", "pwm1_enable", "pwm10", "temp1_auto_point1_pwm", "temp1_auto_point2_temp", "name"):
            schreibe(os.path.join(ordner, name), "", 0o444)
        text = befehl.replace("/sys%p", ordner).replace("chown 1000:cpuinfo", "true")
        subprocess.run(["sh", "-c", text], check=True)
        offen = sorted(n for n in os.listdir(ordner) if os.stat(os.path.join(ordner, n)).st_mode & 0o200)
        self.assertEqual(offen, ["pwm1", "pwm1_enable", "temp1_auto_point1_pwm"])
        weg = subprocess.run(["sh", "-c", befehl.replace("/sys%p", ordner + "/none")], stderr=subprocess.DEVNULL)
        self.assertEqual(weg.returncode, 0)

    def test_refusals_of_the_fixture_root(self):
        from cpuinfo import i18n
        from cpuinfo.install import rechte, setup
        self.addCleanup(i18n.setze_sprache, i18n.SPRACHE)
        i18n.setze_sprache("en")
        aus = io.StringIO()
        with contextlib.redirect_stdout(aus):
            self.assertEqual(setup.einrichten(optionen(yes=True)), 0)
            self.assertEqual(rechte.ausfuehren("exit 1"), "manual")
        self.assertEqual([a for a in self.aktionen() if a[0] == "starte" and a[1] in ("sudo", "su", "/bin/sh")], [])
        self.assertIn("no packages are installed, no network is used", aus.getvalue())
        self.assertIn("cat > /etc/udev/rules.d/72-cpuinfo.rules", aus.getvalue())
        self.assertFalse(os.path.exists(self.pfad("etc/udev/rules.d/72-cpuinfo.rules")))

    def test_container(self):
        from cpuinfo.install import setup
        for pfad in ("run/.containerenv", "run/.toolboxenv", ".dockerenv"):
            with self.subTest(pfad):
                self.aendere(pfad, "")
                fehler = io.StringIO()
                with contextlib.redirect_stderr(fehler):
                    self.assertEqual(setup.einrichten(optionen(yes=True)), 1)
                self.assertIn("distrobox-host-exec", fehler.getvalue())
                self.entferne(pfad)

    def test_second_user(self):
        """Another user's rules stay; this user is only added to the group."""
        from cpuinfo.install import setup
        self.aendere("etc/udev/rules.d/72-cpuinfo.rules", "# Created by cpuinfo --setup for uid 1234. Remove with: x")
        self.assertFalse(entwurf_von()["group_only"], "that account does not exist any more")
        with open(self.pfad("fake/passwd"), "a", encoding="utf-8") as datei:
            datei.write("1234 john.doe\n")
        from cpuinfo import host
        host._zuruecksetzen()
        entwurf = entwurf_von()
        self.assertTrue(entwurf["group_only"])
        text = setup.root_skript(entwurf, 1000)
        self.assertIn('usermod -aG "$G" -- "$U"', text)
        self.assertNotIn("/etc/udev", text)
        self.assertFalse(setup.aufzuraeumen(), "and --uninstall leaves them alone")

    def test_curves_need_a_yes(self):
        """--yes accepts the recommended curves only for a cooler that has been tested."""
        from cpuinfo import config
        from cpuinfo.cooling import modell
        from cpuinfo.install import setup
        for erprobt, erwartet in (("untested", 0), ("verified", 2)):
            with self.subTest(erprobt):
                if os.path.exists(self.pfad("fake/xdg/config/cpuinfo")):
                    shutil.rmtree(self.pfad("fake/xdg/config/cpuinfo"))
                kuehlung = setup.suche(config.laden())
                for geraet in kuehlung.geraete:
                    if geraet.klasse in modell.AIO_KLASSEN:
                        geraet.erprobt = erprobt
                with contextlib.redirect_stdout(io.StringIO()):
                    setup._kurven(kuehlung, optionen(yes=True))
                self.assertEqual(len(config.verwaltet(config.laden())), erwartet)


class Hauptplatine(fake.Maschine):
    MASCHINE = "amd_radeon_corsair"

    def board(self, entwurf):
        return next(e for e in entwurf["devices"] if not e["whole"])

    def test_only_selected_channels(self):
        from cpuinfo import config
        from cpuinfo.install import setup
        entwurf = entwurf_von()
        self.assertFalse(any(k["selected"] for k in self.board(entwurf)["channels"]), "board headers are off by default")
        self.assertNotIn("nct6798", setup.regeln(entwurf, 1000))

        def eintragen(cfg):
            config.eintrag(cfg, "nct6798@nct6775.656", "fan2").update(mode="fixed", duty=60)
        entwurf = entwurf_von(config.aendern(eintragen))
        zeile = next(z for z in setup.regeln(entwurf, 1000).splitlines() if "nct6798" in z)
        self.assertIn('ATTR{name}=="nct6798", KERNELS=="nct6775.656"', zeile)
        self.assertEqual(re.search(r"for f in ([^;]+);", zeile)[1].split(), ["pwm2", "pwm2_enable"])

    def test_hub_has_every_channel(self):
        from cpuinfo.install import setup
        zeile = next(z for z in setup.regeln(entwurf_von(), 1000).splitlines() if "corsaircpro" in z)
        self.assertIn('ATTRS{idVendor}=="1b1c", ATTRS{idProduct}=="0c10"', zeile)
        self.assertEqual(re.search(r"for f in ([^;]+);", zeile)[1].split(), ["pwm1", "pwm2", "pwm3"])

    def test_hostile_names(self):
        from cpuinfo.install import setup
        entwurf = entwurf_von()
        for feld, werte in (("name", ['x", RUN+="/bin/sh -c id', "a b", "x'y", "x\n", "$(id)", "é", ""]),
                            ("parent", ['x"y', "a/../b", "x y", "*", "", None]),
                            ("usb", [["1e71", "*"], ["1e71", ""], ["1E71", "300e"]])):
            for wert in werte:
                with self.subTest(feld=feld, wert=wert):
                    eintrag = dict(self.board(entwurf), usb=None, selected=True)
                    eintrag["channels"] = [dict(k, selected=True) for k in eintrag["channels"]]
                    eintrag[feld] = wert
                    for funktion in (setup.regeln, setup.root_skript):
                        with self.assertRaises(setup.Ungueltig):
                            funktion(dict(entwurf, devices=[eintrag]), 1000)
        for uid in ("0; id", "", -1, "1000\n", "１"):
            with self.assertRaises(setup.Ungueltig):
                setup.root_skript(entwurf, uid)
        boese = dict(entwurf, modules={"load": ["a;id"], "probe": [], "selected": True})
        with self.assertRaises(setup.Ungueltig):
            setup.root_skript(boese, 1000)

    def test_hostile_chip_is_left_out(self):
        """A chip whose driver reports a strange name does not stop the setup of the others."""
        for name in os.listdir(self.pfad("sys/class/hwmon")):
            if lies(self.pfad(f"sys/class/hwmon/{name}/name")).strip() == "nct6798":
                self.aendere(f"sys/class/hwmon/{name}/name", "nct'6798")
        from cpuinfo.install import setup
        text = setup.regeln(entwurf_von(), 1000)
        self.assertNotIn("nct'", text)
        self.assertIn("corsaircpro", text)

    def test_read_only_attributes_get_no_rule(self):
        from cpuinfo.install import setup
        for ordner, _u, namen in os.walk(self.pfad("sys/devices")):
            for name in namen:
                if re.fullmatch(r"pwm\d+", name):
                    os.chmod(os.path.join(ordner, name), 0o444)
        entwurf = entwurf_von()
        self.assertEqual([e["name"] for e in entwurf["devices"]], [])
        self.assertNotIn('"hwmon"', setup.regeln(entwurf, 1000))

    def test_no_probing_with_a_working_chip(self):
        modul = entwurf_von()["modules"]
        self.assertEqual((modul["load"], modul["probe"]), (["drivetemp"], []))


class Module(fake.Maschine):
    MASCHINE = "amd_radeon_corsair"

    def setUp(self):
        super().setUp()
        for name in os.listdir(self.pfad("sys/class/hwmon")):
            if lies(self.pfad(f"sys/class/hwmon/{name}/name")).strip() == "nct6798":
                self.entferne(f"sys/class/hwmon/{name}")
        from cpuinfo import hwmon
        hwmon.scan(neu=True)

    def test_order(self):
        for hersteller, erstes in (("ASUSTeK COMPUTER INC.", "nct6775"), ("Gigabyte Technology Co., Ltd.", "it87"),
                                   ("Micro-Star International Co., Ltd.", "nct6683"), ("ASRock", "nct6683")):
            with self.subTest(hersteller):
                self.aendere("sys/class/dmi/id/board_vendor", hersteller)
                probe = entwurf_von()["modules"]["probe"]
                self.assertEqual(probe[0], erstes)
                self.assertEqual(sorted(probe), ["f71882fg", "it87", "nct6683", "nct6775", "w83627ehf"])

    def test_not_on_portable_machines(self):
        self.assertTrue(entwurf_von()["modules"]["probe"])
        self.aendere("sys/class/power_supply/BAT0/type", "Battery")
        self.assertEqual(entwurf_von()["modules"]["probe"], [])
        self.entferne("sys/class/power_supply/BAT0")
        for art in (8, 9, 10, 11, 14, 30, 31, 32):
            self.aendere("sys/class/dmi/id/chassis_type", str(art))
            self.assertEqual(entwurf_von()["modules"]["probe"], [], art)


class Laptop(fake.Maschine):
    MASCHINE = "laptop_igpu_dgpu"

    def test_no_probing(self):
        self.assertEqual(entwurf_von()["modules"].get("probe", []), [])


@unittest.skipUnless(sys.platform.startswith("linux"), "the package runs on Linux only")
class Skripte(basis.Umgebung):
    """Both scripts, really run by sh as the user of the tests: /etc and /sys replaced, every command a stub."""

    def setUp(self):
        super().setUp()
        self.namen = {"id": 'if [ "$1" = -u ]; then echo ${TEST_UID:-0}; else echo john.doe; fi',
                      "getent": "exit 2", "sleep": "", "restorecon": ""}
        for name in ("groupadd", "usermod", "groupdel", "udevadm"):
            self.namen[name] = ""
        # A module makes its driver directory appear; only nct6683 has fans.
        self.namen["modprobe"] = ('[ "$1" = -r ] && { rm -rf "$S/module/$2"; exit 0; }\n[ "$1" = it87 ] && exit 1\n'
                                  'mkdir -p "$S/module/$1"\n[ "$1" = nct6683 ] || exit 0\n'
                                  'd="$S/bus/platform/drivers/nct6683/x/hwmon/hwmon9"; mkdir -p "$d"; : > "$d/fan1_input"')
        for name, rumpf in self.namen.items():
            self.stub(name, f'#!/bin/sh\nS="{self.wurzel}/sys"\necho "{name} $*" >> "$CPUINFO_STUB_LOG"\n{rumpf}\n')
        os.makedirs(self.wurzel + "/sys/module")

    def lauf(self, text, *argumente, shell="sh", **umgebung):
        text = (text.replace("/etc/", self.wurzel + "/etc/").replace("/sys/", self.wurzel + "/sys/")
                .replace("PATH=/usr/sbin:/usr/bin:/sbin:/bin", f"PATH={self.bin}:/usr/bin:/bin"))
        self.assertIn(self.bin, text)
        self.assertNotRegex(text, r"(?<![\w/-])/(etc|sys)/")
        lauf = subprocess.run([shell, "-s", "--"] + list(argumente), input=text.encode(), stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, env=dict(os.environ, **umgebung))
        return lauf.returncode, lauf.stdout.decode().splitlines(), lauf.stderr.decode()

    def entwurf(self, **weiteres):
        geraet = {"id": "nct6798@nct6775.656", "name": "nct6798", "title": "Board", "whole": False, "selected": True,
                  "usb": None, "parent": "nct6775.656", "display": False, "hidraw": False, "usb_node": False,
                  "channels": [{"id": "fan2", "title": "Fan 2", "rpm": 900, "covered": False,
                                "files": ["pwm2", "pwm2_enable"], "selected": True}]}
        kraken = {"id": "kraken2023@usb-1e71:300e", "name": "kraken2023", "title": "Kraken", "whole": True,
                  "selected": True, "usb": ["1e71", "300e"], "parent": None, "display": True, "hidraw": True,
                  "usb_node": True, "channels": []}
        return dict({"version": 1, "distro": "ubuntu", "owner": 1000, "group_only": False, "devices": [geraet, kraken],
                     "rapl": {"files": [], "selected": True}, "hdd": True, "skipped": [], "programs": [],
                     "modules": {"load": ["drivetemp"], "probe": ["nct6775", "it87", "nct6683"], "selected": True}},
                    **weiteres)

    def test_setup_and_cleanup(self):
        from cpuinfo.install import setup
        for alt in setup.ALTE_REGELN:
            schreibe(self.wurzel + alt, "old\n")
        entwurf = self.entwurf()
        for shell in SHELLS:
            with self.subTest(shell):
                if os.path.exists(self.stub_log):
                    os.unlink(self.stub_log)
                shutil.rmtree(self.wurzel + "/sys/module")
                os.makedirs(self.wurzel + "/sys/module")
                shutil.rmtree(self.wurzel + "/sys/bus", ignore_errors=True)
                code, aus, fehler = self.lauf(setup.root_skript(entwurf, 1000), "1000", shell=shell)
                self.assertEqual((code, fehler), (0, ""))
                self.assertEqual((aus[0], aus[-1]), ("CPUINFO-SETUP-START", "CPUINFO-SETUP-DONE"))
                self.assertEqual(lies(self.wurzel + setup.REGELN), setup.regeln(entwurf, 1000))
                self.assertEqual(lies(self.wurzel + setup.MODULE),
                                 "# Created by cpuinfo --setup\ndrivetemp\nnct6683\n")
                self.assertEqual(sorted(os.listdir(self.wurzel + "/etc/udev/rules.d")), ["72-cpuinfo.rules"])
                protokoll = lies(self.stub_log)
                self.assertIn("groupadd -r cpuinfo\n", protokoll)
                self.assertIn("usermod -aG cpuinfo -- john.doe\n", protokoll)
                self.assertIn("modprobe -r nct6775\n", protokoll, "it found no fans")
                self.assertIn("udevadm trigger --action=change --subsystem-match=usb --attr-match=idVendor=1e71\n",
                              protokoll)
                self.assertLess(protokoll.index("control --reload"), protokoll.index("trigger"))
                self.assertTrue(protokoll.endswith("udevadm settle\n"))
        # The cleanup: the rules are turned round while udev replays the events, then everything goes.
        self.stub("udevadm", f'#!/bin/sh\necho "udevadm $*" >> "$CPUINFO_STUB_LOG"\n[ "$1" = settle ] && '
                             f'cp "{self.wurzel}{setup.REGELN}" "{self.ordner}/gedreht"\nexit 0\n')
        self.stub("getent", "#!/bin/sh\nexit 0\n")
        code, aus, fehler = self.lauf(setup.aufraeum_skript(entwurf), "1000")
        self.assertEqual((code, fehler, aus[-1]), (0, "", "CPUINFO-SETUP-DONE"))
        gedreht = lies(self.ordner + "/gedreht")
        for zeile in gedreht.splitlines()[1:]:
            self.assertNotIn("cpuinfo", zeile)
            self.assertNotRegex(zeile, r"uaccess|ug\+w|0440|1000")
        self.assertIn("chown root:root $$f && chmod g-w $$f", gedreht)
        self.assertIn("chmod 0400 $$f", gedreht)
        self.assertIn('GROUP="root", MODE="0600"', gedreht)
        for pfad in (setup.REGELN, setup.MODULE):
            self.assertFalse(os.path.exists(self.wurzel + pfad))
        self.assertIn("groupdel cpuinfo\n", lies(self.stub_log))
        self.assertIn("--attr-match=idVendor=1e71", lies(self.stub_log).rpartition("control --reload\n")[0])
        code, aus, fehler = self.lauf(setup.aufraeum_skript(), "1000")
        self.assertEqual((code, fehler, aus[-1]), (0, "", "CPUINFO-SETUP-DONE"), "a second time")

    def test_alpine_tools(self):
        """busybox has addgroup and delgroup only; the real programs in /usr/sbin are hidden by the stubs' PATH."""
        from cpuinfo.install import setup
        text = setup.root_skript(self.entwurf(), 1000).replace("command -v groupadd", "command -v no-such-program") \
            .replace("command -v usermod", "command -v no-such-program")
        self.stub("addgroup", '#!/bin/sh\necho "addgroup $*" >> "$CPUINFO_STUB_LOG"\n')
        self.assertEqual(self.lauf(text, "1000")[0], 0)
        self.assertIn("addgroup -S cpuinfo\naddgroup john.doe cpuinfo\n", re.sub("(?m)^(id|getent) .*\n", "",
                                                                                 lies(self.stub_log)))

    def test_refusals(self):
        from cpuinfo.install import setup
        text = setup.root_skript(self.entwurf(), 1000)
        for argumente, umgebung, erwartet in ((["1000"], {"TEST_UID": "1000"}, 3), ([], {}, 2), (["1; id"], {}, 2)):
            code, _aus, fehler = self.lauf(text, *argumente, **umgebung)
            self.assertEqual(code, erwartet, fehler)
        half = text[:len(text) * 2 // 3]
        self.assertNotIn("CPUINFO-SETUP-START", self.lauf(half, "1000")[1], "a script cut short does nothing")
        self.assertFalse(os.path.exists(self.wurzel + "/etc/udev"))

    def test_nothing_selected_removes_the_rules(self):
        from cpuinfo.install import setup
        entwurf = self.entwurf(devices=[], rapl={}, modules={"load": ["drivetemp"], "probe": [], "selected": False})
        for pfad in (setup.REGELN, setup.MODULE):
            schreibe(self.wurzel + pfad, "x\n")
        code, _aus, fehler = self.lauf(setup.root_skript(entwurf, 1000), "1000")
        self.assertEqual((code, fehler), (0, ""))
        for pfad in (setup.REGELN, setup.MODULE):
            self.assertFalse(os.path.exists(self.wurzel + pfad))


class Rootrechte(basis.Umgebung):
    """The ways to become root. No stub runs the script, except where a test makes one do so."""
    TEXT = "#!/bin/sh\necho CPUINFO-SETUP-START\necho \"uid $1\"\necho CPUINFO-SETUP-DONE\n"
    LAEUFT = '#!/bin/sh\necho "{0} $*" >> "$CPUINFO_STUB_LOG"\nshift; exec sh "$@"\n'

    def setUp(self):
        super().setUp()
        os.environ["PATH"] = self.bin       # not the real sudo of this machine
        self.stub("sh", "#!/bin/sh\nexec /bin/sh \"$@\"\n")
        from cpuinfo import host
        flicken = mock.patch.object(host, "uid", return_value=1000)
        flicken.start()
        self.addCleanup(flicken.stop)

    def mache(self, **flaggen):
        from cpuinfo.install import rechte
        return self.rufe(lambda opt: rechte.ausfuehren(self.TEXT, opt), **dict({"yes": True}, **flaggen))

    def test_script_on_stdin(self):
        for name in ("sudo", "doas", "run0", "pkexec"):
            with self.subTest(name):
                self.stub(name, self.LAEUFT.format(name))
                self.assertEqual(self.mache(), "done")
                self.assertEqual(self.protokoll()[-1], f"{name} /bin/sh -s -- 1000")
                self.assertIn("  uid 1000\n", self.aus)
                self.assertNotIn("CPUINFO-SETUP", self.aus)
                os.unlink(os.path.join(self.bin, name))
        self.assertFalse(os.path.exists(self.daten + "/setup"), "nothing on disk")

    def test_falls_through_to_the_next_tool(self):
        for name in ("sudo", "doas"):
            self.stub(name, f'#!/bin/sh\necho "{name}" >> "$CPUINFO_STUB_LOG"\necho "not allowed" >&2; exit 1\n')
        self.stub("pkexec", self.LAEUFT.format("pkexec"))
        self.assertEqual(self.mache(), "done")
        self.assertEqual(self.protokoll(), ["sudo", "doas", "pkexec /bin/sh -s -- 1000"])
        os.unlink(self.stub_log)
        self.assertEqual(self.mache(yes=False, antworten=["n"]), "manual")
        self.assertEqual(self.protokoll(), ["sudo"])

    def test_su_uses_a_private_file(self):
        self.stub("su", '#!/bin/sh\necho "su $*" >> "$CPUINFO_STUB_LOG"\nset -- $3\n'
                        '/usr/bin/stat -c "%a" "$2" "${2%/*}" >> "$CPUINFO_STUB_LOG"\nexec /bin/sh "$2" "$3"\n')
        self.assertEqual(self.mache(), "done")
        self.assertEqual(self.protokoll(), [f"su root -c /bin/sh {self.daten}/setup/setup.sh 1000", "600", "700"])
        self.assertEqual(os.listdir(self.daten + "/setup"), [])
        with mock.patch.dict(os.environ, XDG_DATA_HOME=self.heim + "/a b"):
            self.assertEqual(self.mache(), "done")
            self.assertNotIn("a b", self.protokoll()[-3])
        self.assertEqual([n for n in os.listdir(self.ordner) if n.startswith("cpuinfo-")], [])

    def test_script_fails(self):
        self.stub("sudo", self.LAEUFT.format("sudo"))
        self.stub("pkexec", self.LAEUFT.format("pkexec"))
        self.TEXT = "echo CPUINFO-SETUP-START\necho progress\nexit 7\n"
        self.assertEqual(self.mache(), "failed")
        self.assertIn("progress", self.aus)
        self.assertEqual(len(self.protokoll()), 1, "no second attempt")

    def test_nobody_can(self):
        from cpuinfo.install import rechte
        self.assertEqual(self.mache(), "manual")
        self.stub("sudo", self.LAEUFT.format("sudo"))
        self.assertEqual(self.mache(no_root=True), "manual")
        self.assertEqual(self.protokoll(), [])
        zeile = rechte.anleitung(self.TEXT)
        self.assertEqual(zeile, f"sh {self.daten}/setup/setup.sh 1000")
        self.assertEqual(lies(self.daten + "/setup/setup.sh"), self.TEXT)


class Ablauf(basis.Umgebung):
    """--setup from the plan to the check, on a small tree of our own, with stubs for root."""

    def setUp(self):
        super().setUp()
        from cpuinfo import hwmon
        geraet = self.wurzel + "/sys/devices/platform/nct6775.656"
        for name, text in (("name", "nct6798"), ("fan2_input", "900"), ("pwm2", "120"), ("pwm2_enable", "5")):
            schreibe(f"{geraet}/hwmon/hwmon3/{name}", text + "\n")
        os.symlink("../../../nct6775.656", geraet + "/hwmon/hwmon3/device")
        os.makedirs(self.wurzel + "/sys/bus/platform/drivers/nct6775")
        os.symlink("../../../bus/platform/drivers/nct6775", geraet + "/driver")
        os.makedirs(self.wurzel + "/sys/class/hwmon")
        os.symlink("../../devices/platform/nct6775.656/hwmon/hwmon3", self.wurzel + "/sys/class/hwmon/hwmon3")
        schreibe(self.wurzel + "/run/udev/control", "")
        self.stub("udevadm", "#!/bin/sh\n")
        hwmon.scan(neu=True)
        self.addCleanup(hwmon.scan, neu=True)

    def test_checklist_and_manual_way(self):
        from cpuinfo.install import setup
        code = self.rufe(setup.einrichten, antworten=["1", "1", "", "y"], no_root=True)
        self.assertEqual(code, 1, self.aus + self.fehler)
        self.assertIn("more headers of", self.aus)
        self.assertIn("(900 RPM)", self.aus)
        treffer = re.search(r"Run this as root, then start cpuinfo --setup again to check the result: sh (\S+) \d+",
                            self.aus)
        self.assertTrue(treffer, self.aus)
        self.assertIn("for f in pwm2 pwm2_enable;", lies(treffer[1]))
        self.assertEqual(json.loads(lies(self.daten + "/setup/plan.json"))["devices"][0]["name"], "nct6798")

    def test_success_is_the_effect_not_the_exit_code(self):
        from cpuinfo.install import rechte, setup
        with mock.patch.object(rechte, "ausfuehren", return_value="done"):
            code = self.rufe(setup.einrichten, antworten=["1", "1", "", "y"])
        self.assertEqual(code, 1)
        self.assertIn(f"  FAILED  {setup.REGELN}\n", self.aus)
        self.assertIn("Not everything works yet", self.fehler)

    def test_cancel(self):
        from cpuinfo.install import setup
        for antworten in (["q"], ["1", "1", "", "n"], ["1", "1", "", ""]):
            self.assertEqual(self.rufe(setup.einrichten, antworten=antworten), 1)
            self.assertIn("Nothing was changed", self.fehler)
        self.assertFalse(os.path.exists(self.daten))

    def test_no_udev(self):
        from cpuinfo.install import setup
        os.unlink(self.wurzel + "/run/udev/control")
        self.rufe(setup.einrichten, yes=True, dry_run=True)
        self.assertIn("does not use udev", self.aus)

    def test_nixos(self):
        from cpuinfo.install import setup
        schreibe(self.wurzel + "/etc/os-release", "ID=nixos\n")
        self.assertEqual(self.rufe(setup.einrichten, antworten=["1", "1", ""]), 0)
        self.assertIn("services.udev.extraRules = ''", self.aus)
        self.assertIn("users.groups.cpuinfo", self.aus)
        self.assertNotIn("The complete script", self.aus)


if __name__ == "__main__":
    unittest.main()
