"""install/deps.py: which version is needed and found, distribution package or private venv. Nothing is downloaded."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import types
import unittest
from unittest import mock

from . import fake
from . import test_install as basis
from .test_dienstctl import schreibe

CFG = "home = /usr/bin\nversion = {}\n"
JETZT = "%d.%d.1" % sys.version_info[:2]


def kuehlung(ab=(1, 14)):
    """A machine with one display cooler that needs this liquidctl version."""
    from cpuinfo.cooling import lcd
    pid = next(p for p, m in lcd.MODELLE.items() if m.ab == ab)
    return types.SimpleNamespace(geraete=[types.SimpleNamespace(lcd=(640, 640, pid), backend="hwmon", id="x")])


class Pakete(basis.Umgebung):
    WERKZEUGE = ("udevadm",)

    def setUp(self):
        super().setUp()
        self.fremd = os.path.join(self.ordner, "fremd")     # packages of the system
        os.makedirs(self.fremd)
        os.environ["PYTHONPATH"] = self.fremd
        self.befehle, self.kandidat, self.code = [], "", {}
        from cpuinfo import host
        self.echt = host.starte
        flicken = mock.patch.object(host, "starte", self.starte)
        flicken.start()
        self.addCleanup(flicken.stop)

    def starte(self, argv, **kw):
        """Only the probe really runs. A venv and packages are created as pip and the package manager would."""
        if len(argv) > 2 and argv[1] == "-c" and "ergebnis" in argv[2]:
            return self.echt([argv[0], "-S"] + argv[1:], **kw)      # without the packages of this machine
        self.befehle.append(" ".join(argv))
        aus = b""
        name = next((n for n in self.code if n in self.befehle[-1]), None)
        if name:
            return subprocess.CompletedProcess(argv, self.code[name], aus, b"")
        if argv[0] == "apt-cache":
            aus = f"liquidctl:\n  Installed: (none)\n  Candidate: {self.kandidat}\n  Version table:\n".encode()
        elif argv[0] == "sudo":
            aus = b"CPUINFO-SETUP-START\nCPUINFO-SETUP-DONE\n"
            self.assertIn(b"apt-get install -y --no-install-recommends liquidctl python3-pil >&2\n", kw["input"])
            self.paket(self.fremd, self.kandidat.split("-")[0])
        elif "venv" in argv and "-m" in argv:
            shutil.rmtree(argv[-1], ignore_errors=True)             # --clear
            schreibe(argv[-1] + "/pyvenv.cfg", CFG.format(JETZT))
            os.makedirs(self.ort())
        elif "pip" in argv:
            self.paket(self.ort(), "1.16.0")
        return subprocess.CompletedProcess(argv, 0, aus, b"")

    def ort(self):
        return os.path.join(self.daten, "venv", "lib", "python%d.%d" % sys.version_info[:2], "site-packages")

    def paket(self, ordner, version, pillow=True):
        schreibe(ordner + "/liquidctl/__init__.py", f'__version__ = "{version}"\n')
        schreibe(ordner + "/liquidctl/driver/__init__.py", "")
        if pillow:
            schreibe(ordner + "/PIL/__init__.py", '__version__ = "10.0"\n')
            schreibe(ordner + "/PIL/Image.py", "")

    def installiere_pakete(self, ab=(1, 14), **flaggen):
        from cpuinfo.install import deps
        if flaggen.get("antworten") is None:
            flaggen.setdefault("yes", True)
        return self.rufe(deps.installieren, kuehlung(ab), **flaggen)

    def test_nothing_to_do(self):
        from cpuinfo.install import deps
        self.assertEqual(self.rufe(deps.installieren, types.SimpleNamespace(geraete=[])), 0)
        self.assertIn("No device here needs", self.aus)
        self.paket(self.fremd, "1.14.0")
        self.assertEqual(self.installiere_pakete(), 0)
        self.assertIn("liquidctl 1.14.0 and Pillow are installed", self.aus)
        self.assertEqual(self.befehle, [])

    def test_new_enough_package(self):
        self.installiere()
        self.befehle.clear()
        self.stub("sudo", "")
        self.kandidat = "1.15.0-1ubuntu1"
        self.assertEqual(self.installiere_pakete((1, 15)), 0, self.fehler)
        self.assertEqual([b.split()[0] for b in self.befehle], ["apt-cache", "sudo"])
        self.assertEqual(self.manifest()["packages"], ["liquidctl", "python3-pil"])

    def test_old_package_leads_to_the_venv(self):
        """Ubuntu 24.04 has liquidctl 1.13; an old one that is installed must not hide the one in the venv."""
        from cpuinfo.install import deps
        self.kandidat = "1.13.0-2"
        self.paket(self.fremd, "1.13.0")
        self.assertEqual(self.installiere_pakete(), 0, self.fehler)
        self.assertIn("Your distribution offers liquidctl 1.13.0, needed is liquidctl 1.14 or newer.", self.aus)
        venv = self.daten + "/venv"
        self.assertEqual(self.befehle[1:], [
            f"{sys.executable} -c import ensurepip, venv",
            f"{sys.executable} -m venv --clear --system-site-packages {venv}",
            f"{venv}/bin/python -m pip install --disable-pip-version-check --no-input liquidctl>=1.14,<=1.16.0 pillow"])
        self.assertEqual(deps.stand()["liquidctl"], ("ok", "1.16.0", self.ort() + "/liquidctl/__init__.py"))

    def test_stale_venv(self):
        from cpuinfo.install import deps
        self.paket(self.ort(), "1.16.0")
        schreibe(self.daten + "/venv/pyvenv.cfg", CFG.format("3.7.9"))
        self.assertEqual(deps.venv_zustand(), "stale")
        self.assertEqual(deps.stand()["liquidctl"][0], "missing", "its compiled modules do not load any more")
        self.assertEqual(self.installiere_pakete(), 0, self.fehler)
        self.assertEqual(deps.venv_zustand(), "ok")
        self.assertFalse(any(b.startswith("apt-cache") for b in self.befehle), "rebuilt without asking the distribution")

    def test_broken_package(self):
        from cpuinfo.install import deps
        self.paket(self.fremd, "1.16.0")
        schreibe(self.fremd + "/PIL/Image.py", "raise ImportError('libjpeg.so.8')\n")
        self.assertEqual(deps.stand()["PIL"][0], "broken")
        self.assertIn("libjpeg", deps.stand()["PIL"][2])

    def test_missing_ensurepip(self):
        self.kandidat = "(none)"
        self.code["ensurepip"] = 1
        self.assertEqual(self.installiere_pakete(), 1)
        self.assertIn("apt-get install -y --no-install-recommends python3-venv", self.fehler)
        self.assertIn("no liquidctl package", self.aus)
        self.assertFalse(os.path.exists(self.daten + "/venv"))

    def test_failed_download_leaves_no_venv(self):
        self.code["-m pip"] = 1
        self.assertEqual(self.installiere_pakete(), 1)
        self.assertIn("--install-deps", self.fehler)
        self.assertFalse(os.path.exists(self.daten + "/venv"))

    def test_declined(self):
        self.kandidat = "1.16.0-1"
        self.assertEqual(self.installiere_pakete(antworten=["n", "n"]), 1)
        self.assertEqual([b.split()[0] for b in self.befehle], ["apt-cache"])
        self.assertIn("You can do this later with", self.aus)
        self.assertEqual(self.installiere_pakete(yes=False), 1, "without a terminal nothing is installed")

    def test_read_only_image(self):
        from cpuinfo import paths
        schreibe(paths.RUN + "/ostree-booted", "")
        self.assertEqual(self.installiere_pakete(), 0, self.fehler)
        self.assertFalse(any(b.startswith(("apt-cache", "sudo")) for b in self.befehle))

    def test_never_past_the_package_manager(self):
        from cpuinfo.install import deps
        with open(deps.__file__, encoding="utf-8") as datei:
            self.assertNotIn("break-system-packages", datei.read())


class Kandidat(unittest.TestCase):
    AUSGABEN = {
        "apt": "liquidctl:\n  Installed: (none)\n  Candidate: 1.12.1-1\n",
        "dnf": "Available Packages\nName         : liquidctl\nVersion      : 1.12.1\nRelease      : 3.fc39\n",
        "pacman": "Repository      : extra\nName            : liquidctl\nVersion         : 1:1.12.1-2\n",
        "zypper": "Information for package liquidctl:\nVersion        : 1.12.1-1.2\n",
        "apk": "liquidctl policy:\n  1.12.1-r1:\n    https://dl-cdn.alpinelinux.org/alpine/edge/community\n",
        "xbps": "architecture: noarch\npkgver: liquidctl-1.12.1_1\n",
    }

    def test_outputs(self):
        """The formats as documented; checked here against samples, not against the package managers."""
        from cpuinfo import host
        from cpuinfo.install import deps
        self.assertEqual(set(self.AUSGABEN), set(deps.PAKETE))
        for paket, text in self.AUSGABEN.items():
            with self.subTest(paket), mock.patch.object(
                    host, "starte", return_value=subprocess.CompletedProcess([], 0, text.encode(), b"")) as starte:
                self.assertEqual(deps.kandidat(paket), "1.12.1")
                self.assertEqual(starte.call_args[1]["env"]["LC_ALL"], "C")
            with mock.patch.object(host, "starte", return_value=subprocess.CompletedProcess([], 1, b"", b"")):
                self.assertEqual(deps.kandidat(paket), "")
        with mock.patch.object(host, "starte", side_effect=FileNotFoundError(2, "x")):
            self.assertEqual(deps.kandidat("apt"), "")


class Bedarf(fake.Maschine):
    MASCHINE = "intel_nvidia_kraken"

    def test_minimum_of_the_cooler(self):
        from cpuinfo import config
        from cpuinfo.install import deps, setup
        self.assertEqual(deps.noetig(setup.suche(config.laden())), (1, 14))
        self.assertIsNone(deps.noetig(types.SimpleNamespace(geraete=[])))


if __name__ == "__main__":
    unittest.main()
