"""install/installer.py in private directories: real files, stub systemctl, a small program in place of ours."""

from __future__ import annotations

import contextlib
import io
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import types
import unittest
import zipfile
from unittest import mock

from . import REPO, SRC, fake
from .test_dienstctl import EINHEIT, lies, schreibe, verwalte

# The program that is installed in most tests: notes which version was called with what.
PROGRAMM = """import os, sys
with open(os.environ["CPUINFO_STUB_LOG"], "a") as log:
    log.write(os.path.basename(os.path.realpath(sys.path[0])) + " " + " ".join(sys.argv[1:]) + "\\n")
sys.exit(int(os.environ.get("CPUINFO_TEST_CODE", "0")))
"""
ALTES_SKRIPT = "#!/usr/bin/env python3\n# flag --einrichten\ndef dienst():\n    pass\n"


def optionen(**werte):
    return types.SimpleNamespace(**werte)


@unittest.skipUnless(sys.platform.startswith("linux"), "the package runs on Linux only")
class Umgebung(unittest.TestCase):
    """Base of the installer tests. /sys, /etc and /run are an empty temporary tree, and yet paths.FAKE is off,
    so that files are written and (stub) programs started as on a real system."""
    SYSTEMD = True
    WERKZEUGE = ()          # stubs of tools/stubs that are in PATH besides systemctl

    def setUp(self):
        from cpuinfo import dienstctl, i18n, paths
        ordner = tempfile.TemporaryDirectory(prefix="ci-test-")
        self.addCleanup(ordner.cleanup)
        self.ordner = ordner.name
        self.stub_log, self.bin = os.path.join(self.ordner, "stub.log"), os.path.join(self.ordner, "bin")
        os.makedirs(self.bin)
        for name in ("systemctl",) + tuple(self.WERKZEUGE):
            self.stub(name, lies(os.path.join(REPO, "tools", "stubs", name)))
        umgebung = {name: os.path.join(self.ordner, "home") for name in ("HOME",)}
        heim = umgebung["HOME"]
        umgebung.update(XDG_CONFIG_HOME=f"{heim}/.config", XDG_DATA_HOME=f"{heim}/.local/share",
                        XDG_STATE_HOME=f"{heim}/.local/state", XDG_CACHE_HOME=f"{heim}/.cache",
                        XDG_RUNTIME_DIR=f"{self.ordner}/run-user", CPUINFO_STUB_LOG=self.stub_log, SHELL="/bin/bash",
                        PATH=self.bin + os.pathsep + "/usr/bin:/bin", TMPDIR=self.ordner,
                        PYTHONDONTWRITEBYTECODE="1", CPUINFO_STATE_DIR=f"{heim}/.local/state/cpuinfo")
        # paths.fest_dir() ignores $HOME on purpose: without CPUINFO_STATE_DIR (which child processes inherit) and
        # the replaced passwd home, --uninstall would delete that directory of the user who runs the tests.
        for flicken in (mock.patch.dict(os.environ, umgebung), mock.patch.object(paths, "_passwd_heim", lambda: heim), mock.patch.object(tempfile, "tempdir", self.ordner),
                        mock.patch.object(dienstctl, "START_ZEIT", 0.1)):
            flicken.start()
            self.addCleanup(flicken.stop)
        for name in fake.ENTFERNT + ("CPUINFO_ROOT", "CPUINFO_UPDATE", "ZDOTDIR", "container"):
            os.environ.pop(name, None)
        os.makedirs(os.environ["XDG_RUNTIME_DIR"], 0o700)
        os.makedirs(heim, 0o700)
        self.heim, self.wurzel = heim, os.path.join(self.ordner, "root")
        self.addCleanup(paths.setze_wurzel, paths.ROOT)
        paths.setze_wurzel(self.wurzel)
        for name, wert in (("FAKE", False), ("NUR_LESEN", False)):
            flicken = mock.patch.object(paths, name, wert)
            flicken.start()
            self.addCleanup(flicken.stop)
        schreibe(paths.ETC + "/os-release", 'ID=ubuntu\nID_LIKE=debian\nPRETTY_NAME="Ubuntu 24.04"\n')
        schreibe(paths.PROC + "/sys/kernel/random/boot_id", "boot-1\n")
        if self.SYSTEMD:
            os.makedirs(paths.RUN + "/systemd/system")
            schreibe(os.path.join(os.environ["XDG_RUNTIME_DIR"], "systemd", "private"), "")
        self.addCleanup(i18n.setze_sprache, i18n.SPRACHE)
        i18n.setze_sprache("en")
        self.daten, self.starter = paths.daten_dir(), os.path.join(paths.nutzer_bin(), "cpuinfo")
        self.aus = self.fehler = ""
        self.nur_im_testordner()

    def nur_im_testordner(self):
        """Stops a test before a command could touch a file of the user who runs it."""
        from cpuinfo import paths
        for funktion in (paths.heim, paths._passwd_heim, paths.daten_dir, paths.config_dir, paths.config_alt,
                         paths.cache_dir, paths.laufzeit_dir, paths.fest_dir, paths.verlauf_datei, paths.verlauf_alt,
                         paths.nutzer_bin, paths.systemd_nutzer_dir, paths.autostart_dir, paths.anwendungen_dir):
            if not funktion().startswith(self.ordner + "/"):
                raise RuntimeError(f"{funktion.__name__}() is outside the test directory: {funktion()}")
        if not paths.ROOT.startswith(self.ordner + "/"):
            raise RuntimeError("the test would see the real /etc")

    def stub(self, name, text):
        return schreibe(os.path.join(self.bin, name), text, 0o755)

    def programm(self, version, zip_=False):
        """Source of a small program with this version: ('dir', path) or ('zip', path)."""
        ordner = os.path.join(self.ordner, "quelle-" + version)
        dateien = {"__main__.py": PROGRAMM, "cpuinfo/__init__.py": "",
                   "cpuinfo/_version.py": f'"""Version."""\n\n__version__ = "{version}"\n'}
        for name, text in dateien.items():
            schreibe(os.path.join(ordner, name), text)
        if not zip_:
            return "dir", ordner
        datei = os.path.join(self.ordner, "download.pyz")
        with zipfile.ZipFile(datei, "w") as archiv:
            for name, text in dateien.items():
                archiv.writestr(name, text)
        return "zip", datei

    def rufe(self, funktion, *argumente, antworten=None, **flaggen):
        """Calls a command function; antworten: what the user types (None: no terminal). Returns the exit code."""
        from cpuinfo.install import gemein
        self.nur_im_testordner()
        aus, fehler = io.StringIO(), io.StringIO()
        eingabe = io.StringIO("".join(a + "\n" for a in antworten or ()))
        with contextlib.redirect_stdout(aus), contextlib.redirect_stderr(fehler), \
                mock.patch.object(sys, "stdin", eingabe), \
                mock.patch.object(gemein, "terminal", return_value=antworten is not None):
            code = funktion(optionen(**flaggen), *argumente)
        self.aus, self.fehler = aus.getvalue(), fehler.getvalue()
        return code

    def installiere(self, version="2.0.0", zip_=False, erwartet=0, antworten=None, **flaggen):
        from cpuinfo.install import installer
        if antworten is None:
            flaggen.setdefault("yes", True)
        with mock.patch.object(installer, "quelle", return_value=self.programm(version, zip_)):
            code = self.rufe(installer.installieren, antworten=antworten, **flaggen)
        self.assertEqual(code, erwartet, self.aus + self.fehler)
        return self.aus

    def manifest(self):
        return json.loads(lies(os.path.join(self.daten, "install.json")))

    def protokoll(self):
        """Calls of the stubs and of the installed program, without the ones that only ask."""
        if not os.path.exists(self.stub_log):
            return []
        return [z for z in lies(self.stub_log).splitlines() if " show" not in z and " is-" not in z]

    def baum(self):
        """{relative path: content} of the home directory."""
        ergebnis = {}
        for ordner, _unter, namen in os.walk(self.heim):
            for name in namen + [u for u in _unter if os.path.islink(os.path.join(ordner, u))]:
                pfad = os.path.join(ordner, name)
                if os.path.islink(pfad):
                    ergebnis[os.path.relpath(pfad, self.heim)] = os.readlink(pfad)
                else:
                    with open(pfad, "rb") as datei:
                        ergebnis[os.path.relpath(pfad, self.heim)] = datei.read()
        return ergebnis

    def reste(self):
        """Every path below HOME with 'cpuinfo' in its name, except the settings."""
        gefunden = []
        for ordner, unter, namen in os.walk(self.heim):
            gefunden += [os.path.relpath(os.path.join(ordner, n), self.heim) for n in unter + namen if "cpuinfo" in n]
        return [p for p in gefunden if not p.startswith(".config/cpuinfo")]


class Installieren(Umgebung):
    def test_fresh(self):
        self.installiere()
        self.assertEqual(os.readlink(self.daten + "/current"), "2.0.0")
        self.assertEqual(lies(self.starter), "#!/bin/sh\n# generated by cpuinfo --install\n"
                         f'py="{sys.executable}"\n[ -x "$py" ] || py=python3\n'
                         f'exec "$py" "{self.daten}/current" "$@"\n')
        self.assertEqual(stat.S_IMODE(os.stat(self.starter).st_mode), 0o755)
        self.assertEqual(stat.S_IMODE(os.stat(self.daten + "/2.0.0").st_mode), 0o755)
        manifest = self.manifest()
        self.assertEqual((manifest["version"], manifest["previous"], manifest["launcher"], manifest["python"]),
                         ("2.0.0", "", "cpuinfo", sys.executable))
        self.assertIn("Installing 2.0.0\n", self.aus)
        self.assertTrue(self.aus.endswith(f"Open a new terminal, or run it now with: {self.starter}\n"), self.aus)
        self.assertEqual(subprocess.run([self.starter, "--x", "a b"]).returncode, 0)
        self.assertEqual(self.protokoll(), ["2.0.0 --x a b"], "no service without anything to control")
        self.assertFalse([n for n in os.listdir(self.daten) if n.startswith((".tmp", ".old", "current."))])

    def test_desktop_entry(self):
        self.installiere()
        text = lies(self.heim + "/.local/share/applications/cpuinfo.desktop")
        for zeile in ("Type=Application", "GenericName=System Monitor", "GenericName[de]=Systemmonitor",
                      f"Exec={self.starter}", f"TryExec={self.starter}", "Terminal=true",
                      "Categories=System;Monitor;ConsoleOnly;", "Comment[de]=Anzeige von CPU, GPU, Lüftern und "
                      "Wasserkühlung im Terminal"):
            self.assertIn(zeile + "\n", text)
        if shutil.which("desktop-file-validate"):
            subprocess.run(["desktop-file-validate", self.heim + "/.local/share/applications/cpuinfo.desktop"],
                           check=True)

    def test_second_run_is_idempotent(self):
        self.installiere()
        vorher = self.baum()
        self.installiere()
        self.assertIn("*** Already installed: 2.0.0. This file is not newer; reinstalling the same version.", self.aus)
        nachher = self.baum()
        ohne_zeit = [{k: re.sub(rb'"time": \d+', b"", v) if isinstance(v, bytes) else v for k, v in b.items()
                      if not k.endswith(".pyc")} for b in (vorher, nachher)]
        self.assertEqual(*ohne_zeit)
        self.assertEqual(set(vorher), set(nachher))

    def test_upgrade_keeps_the_previous_version_only(self):
        for version in ("1.9.0", "2.0.0", "2.0.1"):
            self.installiere(version)
        self.assertIn("Upgrading 2.0.0 → 2.0.1\n", self.aus)
        self.assertIn(f"Get later versions with: {self.starter} --update\n", self.aus)
        for name in ("legacy", "venv", "setup", ".update-x"):
            os.makedirs(os.path.join(self.daten, name))
        self.installiere("2.1.0")
        self.assertEqual(sorted(os.listdir(self.daten)), [".lock", ".update-x", "2.0.1", "2.1.0", "current",
                                                          "install.json", "legacy", "setup", "venv"])
        self.assertEqual(self.manifest()["previous"], "2.0.1")
        self.installiere("2.1.0")
        self.assertEqual(self.manifest()["previous"], "2.0.1", "the same version again is no upgrade")

    def test_lower_version(self):
        self.installiere("2.10.0")
        vorher = self.baum()
        self.installiere("2.9.0", erwartet=1)
        self.assertIn("--force", self.fehler)
        self.assertEqual(self.baum(), vorher)
        self.installiere("2.9.0", force=True)
        self.assertEqual(self.manifest()["version"], "2.9.0")

    def test_bytecode_names_the_final_place(self):
        self.installiere()
        import marshal
        ordner = self.daten + "/2.0.0/cpuinfo/__pycache__"
        name = next(n for n in os.listdir(ordner) if n.startswith("_version"))
        with open(os.path.join(ordner, name), "rb") as datei:
            code = marshal.loads(datei.read()[16:])
        self.assertEqual(code.co_filename, self.daten + "/2.0.0/cpuinfo/_version.py")

    def test_dry_run_changes_nothing(self):
        verwalte()
        vorher = self.baum()
        self.installiere(dry_run=True)
        self.assertEqual(self.baum(), vorher)
        for text in (self.starter, "cpuinfo.desktop", "systemctl --user enable --now cpuinfo.service", ".bashrc"):
            self.assertIn(text, self.aus)

    def test_flags(self):
        verwalte()
        self.installiere(no_desktop=True, no_service=True)
        self.assertFalse(os.path.exists(self.heim + "/.local/share/applications"))
        self.assertEqual(self.protokoll(), [])

    def test_sudo_is_refused(self):
        from cpuinfo import paths
        from cpuinfo.install import deps, installer, setup, update
        with mock.patch.object(paths, "NUR_LESEN", True):
            for funktion in (installer.installieren, installer.deinstallieren, installer.zurueckrollen,
                             setup.einrichten, deps.installieren, update.aktualisieren):
                self.assertEqual(self.rufe(funktion, yes=True), 2)
                self.assertIn("without sudo", self.fehler)
        self.assertEqual(self.baum(), {})

    def test_container(self):
        from cpuinfo import paths
        schreibe(paths.RUN + "/.containerenv", "")
        self.installiere(antworten=["n"], erwartet=1)
        self.assertIn("distrobox-host-exec", self.aus)
        self.assertEqual(self.baum(), {})
        self.installiere()

    def test_what_is_a_container(self):
        from cpuinfo import paths
        from cpuinfo.install import gemein
        self.assertFalse(gemein.container())
        for name, erwartet in (("wsl", False), ("podman", True), ("lxc", True)):
            schreibe(paths.RUN + "/systemd/container", name + "\n")
            self.assertIs(gemein.container(), erwartet, name)
        os.unlink(paths.RUN + "/systemd/container")
        for name, erwartet in (("wsl", False), ("oci", True), ("", False)):
            with mock.patch.dict(os.environ, container=name):
                self.assertIs(gemein.container(), erwartet, name)

    def test_second_installer_is_running(self):
        import fcntl
        os.makedirs(self.daten)
        fd = os.open(self.daten + "/.lock", os.O_RDWR | os.O_CREAT)
        self.addCleanup(os.close, fd)
        fcntl.flock(fd, fcntl.LOCK_EX)
        self.installiere(erwartet=1)
        self.assertIn("Another installation of cpuinfo is running", self.fehler)
        self.assertEqual(os.listdir(self.daten), [".lock"])

    def test_archive(self):
        self.installiere(zip_=True, antworten=["", "n"])
        self.assertRegex(self.manifest()["pyz_sha256"], r"\A[0-9a-f]{64}\Z")
        self.assertTrue(os.path.exists(self.ordner + "/download.pyz"))
        self.installiere(zip_=True, antworten=["y"])
        self.assertFalse(os.path.exists(self.ordner + "/download.pyz"))
        self.installiere(zip_=True)
        self.assertTrue(os.path.exists(self.ordner + "/download.pyz"), "--yes does not delete it")
        with mock.patch.dict(os.environ, CPUINFO_UPDATE="1"):
            self.assertNotIn("Delete", self.installiere(zip_=True, antworten=[]))

    def test_hostile_archives(self):
        from cpuinfo.install import installer
        art, pfad = self.programm("2.0.0", True)
        for name in ("../x.py", "/x.py", "cpuinfo/../../x.py", "cpuinfo//x.py", "cpuinfo/link"):
            with self.subTest(name):
                ziel = os.path.join(self.ordner, "boese.pyz")
                shutil.copy(pfad, ziel)
                eintrag = zipfile.ZipInfo(name)
                if name.endswith("link"):
                    eintrag.external_attr = (stat.S_IFLNK | 0o777) << 16
                with zipfile.ZipFile(ziel, "a") as archiv:
                    archiv.writestr(eintrag, "/etc/passwd")
                with mock.patch.object(installer, "quelle", return_value=("zip", ziel)):
                    self.assertEqual(self.rufe(installer.installieren, yes=True), 1)
                self.assertIn("This file is damaged", self.fehler)
        schreibe(self.ordner + "/kurz.pyz", "PK")
        with mock.patch.object(installer, "quelle", return_value=("zip", self.ordner + "/kurz.pyz")):
            self.assertEqual(self.rufe(installer.installieren, yes=True), 1)
        self.assertEqual(self.baum(), {})

    def test_disk_full(self):
        from cpuinfo.install import installer
        self.installiere("2.0.0")
        vorher = self.baum()
        with mock.patch.object(installer, "_umschalten", side_effect=OSError(28, "No space left on device")):
            self.installiere("2.0.0", erwartet=1)
            self.installiere("2.1.0", erwartet=1)
        self.assertIn("no space left on the disk", self.fehler)
        self.assertEqual(self.baum(), vorher)

    def test_german(self):
        from cpuinfo import i18n
        i18n.setze_sprache("de")
        self.installiere(antworten=["j"])
        self.assertIn("2.0.0 wird installiert", self.aus)
        self.assertEqual(len(self.manifest()["rc_edits"]), 1)


class Befehlsname(Umgebung):
    def test_hand_installed_script(self):
        schreibe(self.starter, ALTES_SKRIPT, 0o755)
        os.utime(self.starter, (1700000000, 1700000000))
        self.installiere()
        ziel = self.daten + "/legacy/cpuinfo-1700000000.py"
        self.assertEqual(lies(ziel), ALTES_SKRIPT)
        self.assertEqual(self.manifest()["legacy_script"], ziel)
        self.assertIn("generated by cpuinfo --install", lies(self.starter))

    def test_hand_installed_link(self):
        quelle = schreibe(self.heim + "/src/tool.py", ALTES_SKRIPT)
        os.makedirs(os.path.dirname(self.starter))
        os.symlink(quelle, self.starter)
        self.installiere()
        self.assertEqual(lies(quelle), ALTES_SKRIPT, "the file behind the link stays")
        self.assertEqual(lies(self.manifest()["legacy_script"]), ALTES_SKRIPT)

    def test_foreign_program(self):
        from cpuinfo import dienstctl, paths
        fremd = "#!/usr/bin/python3\nfrom cpuinfo import main\n"
        schreibe(self.starter, fremd, 0o755)
        self.installiere(antworten=["n"], erwartet=1)
        self.assertEqual(self.baum(), {".local/bin/cpuinfo": fremd.encode()})
        verwalte()
        self.installiere()
        ersatz = os.path.join(paths.nutzer_bin(), "cpuinfo-monitor")
        self.assertEqual(lies(self.starter), fremd)
        self.assertIn("generated by cpuinfo", lies(ersatz))
        self.assertEqual(self.manifest()["launcher"], "cpuinfo-monitor")
        self.assertIn(f"ExecStart={ersatz} --service\n", lies(dienstctl.einheit_pfad()))
        self.assertIn(f"Exec={ersatz}\n", lies(self.heim + "/.local/share/applications/cpuinfo.desktop"))
        self.installiere("2.1.0", antworten=[])
        self.assertEqual(self.manifest()["launcher"], "cpuinfo-monitor", "not asked again")

    def test_both_names_taken(self):
        for name in ("cpuinfo", "cpuinfo-monitor"):
            schreibe(os.path.join(os.path.dirname(self.starter), name), "foreign", 0o755)
        self.installiere(erwartet=1)
        self.assertIn("cpuinfo-monitor", self.fehler)
        self.assertFalse(os.path.exists(self.daten))

    def test_foreign_desktop_entry(self):
        pfad = schreibe(self.heim + "/.local/share/applications/cpuinfo.desktop", "[Desktop Entry]\nName=other\n")
        self.installiere()
        self.assertEqual(lies(pfad), "[Desktop Entry]\nName=other\n")
        self.assertNotIn(pfad, self.manifest()["files"])


class Pfad(Umgebung):
    ZEILE = 'export PATH="$HOME/.local/bin:$PATH"  # added by cpuinfo'

    def test_line_is_added_once(self):
        rc = schreibe(self.heim + "/.bashrc", "alias a=b")
        self.installiere()
        self.assertEqual(lies(rc), f"alias a=b\n{self.ZEILE}\n")
        self.assertEqual(self.manifest()["rc_edits"], [{"file": rc, "line": self.ZEILE, "created": False}])
        self.installiere("2.0.1")
        self.assertEqual(lies(rc).count("added by cpuinfo"), 1)
        self.assertEqual(len(self.manifest()["rc_edits"]), 1)

    def test_other_shells(self):
        for shell, datei, zeile in (("zsh", ".zshrc", self.ZEILE),
                                    ("fish", ".config/fish/config.fish",
                                     "fish_add_path -U ~/.local/bin  # added by cpuinfo")):
            with self.subTest(shell), mock.patch.dict(os.environ, SHELL="/usr/bin/" + shell):
                self.installiere()
                self.assertEqual(lies(os.path.join(self.heim, datei)), zeile + "\n")
        vorher = set(self.baum())
        with mock.patch.dict(os.environ, SHELL="/bin/tcsh"):
            self.installiere()
        self.assertIn('  export PATH="$HOME/.local/bin:$PATH"\n', self.aus)
        self.assertEqual(set(self.baum()), vorher)

    def test_declined_or_no_terminal(self):
        self.installiere(antworten=["n"])
        self.assertIn("Add this line to the start-up file", self.aus)
        self.installiere(antworten=None, yes=False)
        self.assertFalse(os.path.exists(self.heim + "/.bashrc"))

    def test_already_in_path(self):
        os.environ["PATH"] += os.pathsep + os.path.dirname(self.starter)
        self.installiere()
        self.assertFalse(os.path.exists(self.heim + "/.bashrc"))
        self.assertNotIn("***", self.aus)

    def test_shadowed(self):
        fremd = self.stub("cpuinfo", "#!/bin/sh\n")
        os.environ["PATH"] += os.pathsep + os.path.dirname(self.starter)
        self.installiere()
        self.assertIn(f"*** Typing cpuinfo starts another program: {fremd}. Start this one with its full path: "
                      f"{self.starter}\n", self.aus)


class Dienst(Umgebung):
    def test_unit(self):
        from cpuinfo import dienstctl
        verwalte()
        self.installiere()
        self.assertEqual(lies(dienstctl.einheit_pfad()), EINHEIT.format(starter=self.starter))
        self.assertEqual(self.protokoll(), ["systemctl --user daemon-reload",
                                            "systemctl --user reset-failed cpuinfo.service",
                                            "systemctl --user enable --now cpuinfo.service"])
        self.assertIn(dienstctl.einheit_pfad(), self.manifest()["files"])

    def test_version_1_is_migrated(self):
        from cpuinfo import config, dienstctl
        alt = lies(os.path.join(REPO, "tests", "version1", "cpuinfo.service"))
        schreibe(dienstctl.einheit_pfad(), alt)
        schreibe(self.starter, ALTES_SKRIPT, 0o755)
        self.installiere()
        self.assertEqual(config.laden().herkunft, "v2")
        self.assertTrue(config.dienst_noetig(config.laden()), "the Kraken stays managed")
        self.assertEqual(lies(self.daten + "/legacy/cpuinfo.service"), alt)
        self.assertEqual(lies(dienstctl.einheit_pfad()), EINHEIT.format(starter=self.starter))
        from cpuinfo.install import installer
        self.assertEqual(self.rufe(installer.zurueckrollen, yes=True), 0, self.fehler)
        self.assertEqual(lies(dienstctl.einheit_pfad()), alt)
        self.assertEqual(lies(self.starter), ALTES_SKRIPT)
        self.assertTrue(os.access(self.starter, os.X_OK))
        self.assertEqual(self.protokoll()[-4:], [
            "systemctl --user disable --now cpuinfo.service", "2.0.0 --restore-fans",
            "systemctl --user daemon-reload", "systemctl --user enable --now cpuinfo.service"])

    def test_running_service_is_stopped_before_the_switch(self):
        from cpuinfo import dienstctl
        self.installiere("2.0.0")
        reihe = []
        with mock.patch.object(dienstctl, "dienst_pid", return_value=77), \
                mock.patch.object(dienstctl, "stoppen", side_effect=lambda: reihe.append(
                    ("stop", os.readlink(self.daten + "/current"))) or (True, "")), \
                mock.patch.object(dienstctl, "neustarten", side_effect=lambda: reihe.append(
                    ("start", os.readlink(self.daten + "/current"))) or (True, "")), \
                mock.patch.object(dienstctl, "zustand", return_value={
                    "art": "systemd", "installiert": True, "aktiv": True, "pid": 77, "fehlgeschlagen": False,
                    "alt": False}):
            self.installiere("2.1.0")
        self.assertEqual(reihe, [("stop", "2.0.0"), ("start", "2.1.0")])

    def test_rollback_order(self):
        from cpuinfo.install import installer
        verwalte()
        self.installiere("2.0.0")
        self.assertEqual(self.rufe(installer.zurueckrollen, yes=True), 1)
        self.assertIn("no earlier version", self.fehler)
        self.installiere("2.1.0")
        os.unlink(self.stub_log)
        self.assertEqual(self.rufe(installer.zurueckrollen, yes=True), 0, self.fehler)
        self.assertEqual(self.protokoll(), ["systemctl --user disable --now cpuinfo.service", "2.1.0 --restore-fans",
                                            "2.0.0 --service-ctl start"])
        self.assertEqual((self.manifest()["version"], self.manifest()["previous"]), ("2.0.0", "2.1.0"))
        self.assertEqual(self.rufe(installer.zurueckrollen, yes=True), 0, "and forward again")
        self.assertEqual(os.readlink(self.daten + "/current"), "2.1.0")

    def test_fans_that_stay_taken(self):
        """Nothing is switched or removed while fans are still recorded as controlled."""
        from cpuinfo import paths
        from cpuinfo.install import installer
        self.installiere("2.0.0")
        self.installiere("2.1.0")
        schreibe(paths.fan_state_datei(), json.dumps({"boot_id": "boot-1", "channels": [
            {"device": "nct6798@nct6775.656", "nr": 2}]}))
        for funktion in (installer.zurueckrollen, installer.deinstallieren):
            self.assertEqual(self.rufe(funktion, yes=True), 1)
            self.assertIn("nct6798@nct6775.656 2", self.fehler)
        self.assertEqual(os.readlink(self.daten + "/current"), "2.1.0")
        schreibe(paths.PROC + "/sys/kernel/random/boot_id", "boot-2\n")
        self.assertEqual(self.rufe(installer.zurueckrollen, yes=True), 0, "after a restart the record means nothing")


class Deinstallieren(Umgebung):
    def test_everything_goes(self):
        from cpuinfo import paths
        from cpuinfo.install import installer
        rc = schreibe(self.heim + "/.bashrc", "alias a=b\n")
        schreibe(self.starter, ALTES_SKRIPT, 0o755)
        verwalte()
        self.installiere("2.0.0")
        self.installiere("2.1.0")
        for pfad in (paths.cache_dir() + "/terminal.json", paths.laufzeit_dir() + "/status.json",
                     paths.fest_dir() + "/fan-state.json", paths.verlauf_datei(), paths.verlauf_alt()):
            schreibe(pfad, "{}")
        os.unlink(self.stub_log)
        self.assertEqual(self.rufe(installer.deinstallieren, yes=True), 0, self.fehler)
        self.assertEqual(self.reste(), [])
        self.assertEqual(os.listdir(paths.config_dir()), ["config.json"])
        self.assertEqual(lies(rc), "alias a=b\n")
        self.assertEqual(self.protokoll(), ["systemctl --user disable --now cpuinfo.service", "2.1.0 --restore-fans",
                                            "systemctl --user daemon-reload",
                                            "systemctl --user reset-failed cpuinfo.service"])
        self.assertIn("Your settings were kept", self.aus)
        self.assertFalse(os.path.exists(paths.laufzeit_dir()))

    def test_purge(self):
        from cpuinfo import paths
        from cpuinfo.install import installer
        self.installiere()
        schreibe(paths.config_alt(), "{}")
        self.assertEqual(self.rufe(installer.deinstallieren, yes=True, purge=True), 0)
        self.assertEqual([p for p in self.baum() if "cpuinfo" in p], [])
        self.assertFalse(os.path.exists(self.heim + "/.bashrc"), "it was created by --install")

    def test_questions(self):
        from cpuinfo.install import installer
        self.assertEqual(self.rufe(installer.deinstallieren, yes=True), 1)
        self.assertIn("not installed", self.fehler)
        schreibe(self.starter, ALTES_SKRIPT, 0o755)
        self.installiere()
        vorher = self.baum()
        self.assertEqual(self.rufe(installer.deinstallieren), 2)
        self.assertEqual(self.rufe(installer.deinstallieren, antworten=[""]), 1)
        self.assertEqual(self.rufe(installer.deinstallieren, dry_run=True), 0)
        self.assertEqual(self.baum(), vorher)
        self.assertEqual(self.rufe(installer.deinstallieren, antworten=["y", "y"]), 0, self.fehler)
        self.assertEqual(lies(self.starter), ALTES_SKRIPT, "put back on request")

    def test_foreign_files_stay(self):
        """install.json is only a hint: a path in it that is not ours is not deleted."""
        from cpuinfo.install import gemein, installer
        self.installiere()
        wichtig = schreibe(self.heim + "/notes.txt", "x")
        rc = schreibe(self.heim + "/.profile", "important\n")
        fremd = schreibe(os.path.dirname(self.starter) + "/tool", "x")
        manifest = self.manifest()
        manifest["files"] += [wichtig, fremd]
        manifest["rc_edits"].append({"file": rc, "line": "important"})
        gemein.schreibe_manifest(manifest)
        self.assertEqual(self.rufe(installer.deinstallieren, yes=True), 0)
        self.assertEqual((lies(wichtig), lies(rc), lies(fremd)), ("x", "important\n", "x"))

    def test_root_cleanup(self):
        from cpuinfo import paths
        from cpuinfo.install import installer, setup
        self.installiere()
        schreibe(paths.ROOT + setup.REGELN, f"# Created by cpuinfo --setup for uid {os.getuid()}. Remove with: x\n")
        self.assertEqual(self.rufe(installer.deinstallieren, yes=True, no_root=True), 0)
        treffer = re.search(r"run this as root: sh (\S+/cleanup\.sh) \d+", self.aus)
        self.assertTrue(treffer, self.aus)
        self.assertEqual(lies(treffer[1]), setup.aufraeum_skript())
        self.assertFalse(treffer[1].startswith(self.heim))


class OhneSystemd(Umgebung):
    SYSTEMD = False

    def test_autostart_entry_is_recorded_and_removed(self):
        from cpuinfo import dienstctl
        from cpuinfo.install import installer
        verwalte()
        self.installiere()                      # the small program ends at once: the service does not start
        self.assertIn("did not start", self.fehler)
        self.assertTrue(os.path.exists(dienstctl.autostart_pfad()))
        self.assertEqual(self.rufe(installer.deinstallieren, yes=True), 0)
        self.assertEqual(self.reste(), [])


class Echte(Umgebung):
    def test_our_own_program(self):
        """The checkout itself: installed, started through the launcher, removed."""
        from cpuinfo.install import gemein, installer
        from cpuinfo import dienstctl
        os.environ["CPUINFO_ROOT"] = self.wurzel        # for the child processes, which are the real program
        self.assertEqual(gemein.STARTER_MARKE, dienstctl.STARTER_MARKE)
        self.assertEqual(installer.quelle(), ("dir", os.path.realpath(SRC)))
        self.assertEqual(self.rufe(installer.installieren, yes=True), 0, self.fehler)
        aus = subprocess.run([self.starter, "--version"], stdout=subprocess.PIPE, check=True).stdout.decode()
        self.assertRegex(aus, r"\Acpuinfo 0\.0\.0\.dev0 ")
        self.assertIn(self.daten, aus)
        # Removed by the installed copy itself: from then on it cannot load any module of its own.
        schreibe(self.wurzel + "/etc/udev/rules.d/72-cpuinfo.rules", "x")
        lauf = subprocess.run([self.starter, "--uninstall", "--purge", "--yes"], stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.assertEqual((lauf.returncode, lauf.stderr), (0, b""), lauf.stdout.decode())
        self.assertIn("72-cpuinfo.rules", lauf.stdout.decode())
        self.assertIn("cpuinfo has been removed", lauf.stdout.decode())
        self.assertEqual(self.reste(), [])

    def test_from_the_release_archive(self):
        """The archive of tools/build.py in a process of its own, as a user starts it (the flags come with cli.py)."""
        datei = os.path.join(self.ordner, "cpuinfo(1).pyz")
        subprocess.run([sys.executable, os.path.join(REPO, "tools", "build.py"), "--out", datei],
                       stdout=subprocess.DEVNULL, check=True)
        text = ("import types\nfrom cpuinfo.install import installer\n"
                "raise SystemExit(installer.installieren(types.SimpleNamespace(yes=True, no_service=True)))")
        lauf = subprocess.run([sys.executable, "-c", text], cwd=self.ordner, stdin=subprocess.DEVNULL,
                              env=dict(os.environ, PYTHONPATH=datei, CPUINFO_LANG="en", CPUINFO_ROOT=self.wurzel),
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.assertEqual((lauf.returncode, lauf.stderr), (0, b""), lauf.stdout.decode())
        self.assertRegex(self.manifest()["pyz_sha256"], r"\A[0-9a-f]{64}\Z")
        self.assertTrue(os.path.exists(datei))
        aus = subprocess.run([self.starter, "--version"], stdout=subprocess.PIPE, check=True).stdout.decode()
        self.assertIn(self.daten, aus)


class Import(unittest.TestCase):
    def test_budget(self):
        """What the commands may load."""
        verboten = {"installer": r"curses|_curses|ctypes|urllib\.request|http\.client|ssl",
                    "setup": r"curses|_curses|ctypes|urllib\.request|http\.client|ssl",
                    "doctor": r"curses|_curses|ctypes|urllib\.request|http\.client|ssl",
                    "deps": r"curses|_curses|ctypes|urllib\.request|http\.client|ssl",
                    "update": r"curses|urllib\.request|http\.client|ssl|cpuinfo\.(hwmon|config|cooling.*|gpu.*|ui.*"
                              r"|install\.installer)"}
        for name, muster in verboten.items():
            with self.subTest(name):
                aus = subprocess.run([sys.executable, "-c", f"import sys, cpuinfo.install.{name}; print(*sys.modules)"],
                                     env=dict(os.environ, PYTHONPATH=SRC, PYTHONDONTWRITEBYTECODE="1"),
                                     stdout=subprocess.PIPE, check=True).stdout.decode().split()
                self.assertEqual([m for m in aus if re.fullmatch(muster, m)], [])


if __name__ == "__main__":
    unittest.main()
