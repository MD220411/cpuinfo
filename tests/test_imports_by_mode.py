"""Every mode loads only what it needs: start-up time, memory of the service, and no network code."""

from __future__ import annotations

import os
import subprocess
import sys
import unittest

from . import REPO, SRC, fake
from .tui import Tui

LINUX = sys.platform.startswith("linux")
NETZ = "urllib.request", "http.client", "ssl"
SCHIRM = "curses", "_curses", "cpuinfo.ui"
SCHWER = "typing", "ast", "inspect", "dataclasses"      # 3 ms and 1 MB, for good in what keeps running


@unittest.skipUnless(LINUX, "the package runs on Linux only")
class Module(unittest.TestCase):
    def setUp(self):
        self.wurzel = None

    def baue(self, maschine):
        self.wurzel = fake.baue(maschine)
        self.addCleanup(fake.loesche, self.wurzel)

    def lade(self, *args, maschine="intel_nvidia_kraken", codes=(0,), env=None) -> set:
        """Modules that were loaded at the end of 'cpuinfo ARGS'."""
        if self.wurzel is None:
            self.baue(maschine)
        ziel = os.path.join(self.wurzel, "module.txt")
        code, ausgabe, fehler = fake.starte(self.wurzel, *args, env={"CPUINFO_DUMP_MODULES": ziel, **(env or {})})
        self.assertIn(code, codes, ausgabe + fehler)
        self.assertNotIn("Traceback", fehler)
        with open(ziel, encoding="utf-8") as datei:
            return set(datei.read().split())

    def ohne(self, module, *verboten):
        """Neither the modules nor anything below them. 'argparse' and so on are exact names."""
        funde = sorted(m for m in module for v in verboten if m == v or m.startswith(v + "."))
        self.assertEqual(funde, [])

    @staticmethod
    def nach(code) -> set:
        """Modules that are loaded after the Python code."""
        lauf = subprocess.run([sys.executable, "-c", code + "\nimport sys\nprint(); print(*sys.modules)"], cwd=REPO,
                              env=dict(os.environ, PYTHONPATH=SRC, PYTHONDONTWRITEBYTECODE="1"), timeout=60,
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, universal_newlines=True, check=True)
        return set(lauf.stdout.splitlines()[-1].split())

    def test_version(self):
        """Answered before cli.main(), which writes the list for the other modes."""
        module = self.nach("import sys; sys.argv = ['cpuinfo', '--version']\nfrom cpuinfo.__main__ import main; main()")
        self.assertIn("cpuinfo._version", module)
        self.ohne(module, "json", "argparse", "ctypes", "cpuinfo.i18n", "cpuinfo.lang", "cpuinfo.config", *SCHIRM, *NETZ)

    def test_update(self):
        """The only modes with network code. They are not run here: that would ask the real server."""
        self.ohne(self.nach("import cpuinfo.cli, cpuinfo.install.update"), "ctypes", "cpuinfo.hwmon", "cpuinfo.cooling",
                  "cpuinfo.gpu", "cpuinfo.install.installer", *SCHIRM)

    def test_restore_fans(self):
        module = self.lade("--restore-fans", codes=(0, 1))
        self.ohne(module, "argparse", "ctypes", "cpuinfo.config", "cpuinfo.hwmon", "cpuinfo.cooling.modell",
                  "cpuinfo.cooling.liquid", "cpuinfo.lang", "liquidctl", "PIL", *SCHIRM, *NETZ)

    def test_service(self):
        """Nothing is controlled: the supervised service ends at once."""
        module = self.lade("--service", "--supervised", maschine="amd_radeon_corsair", codes=(0, 1, 2, 3))
        self.assertIn("cpuinfo.service", module)
        self.ohne(module, "argparse", "ctypes", "socket", "cpuinfo.procs", "cpuinfo.llm", "cpuinfo.history",
                  "cpuinfo.werte", "cpuinfo.cpu", "cpuinfo.lang", "cpuinfo.gpu.nvidia", "PIL", "liquidctl",
                  *SCHWER, *SCHIRM, *NETZ)

    def test_service_ctl(self):
        module = self.lade("--service-ctl", "status", codes=(3,))
        self.ohne(module, "ctypes", "cpuinfo.cooling", "cpuinfo.cpu", "cpuinfo.gpu", *SCHIRM, *NETZ)

    def test_installer_modes(self):
        for args, codes in ((["--install", "--dry-run", "--yes"], (0, 1, 2)), (["--setup", "--dry-run", "--yes"],
                            (0, 1, 2)), (["--doctor"], (0, 1))):
            with self.subTest(args=args):
                self.wurzel = None
                self.ohne(self.lade(*args, codes=codes), "ctypes", "_curses", "cpuinfo.ui", "cpuinfo.install.update",
                          *NETZ)

    def test_help(self):
        self.ohne(self.lade("--help"), "ctypes", "cpuinfo.hwmon", "cpuinfo.config", "cpuinfo.cooling", *SCHIRM, *NETZ)

    def test_once(self):
        self.ohne(self.lade("--once", maschine="amd_radeon_corsair"), "ctypes", "cpuinfo.llm", "cpuinfo.install",
                  *SCHIRM, *NETZ)

    def test_once_with_nvidia_and_llm(self):
        module = self.lade("--once")
        self.assertLessEqual({"cpuinfo.gpu.nvidia", "cpuinfo.llm"}, module)
        self.ohne(module, "cpuinfo.install", *SCHIRM, *NETZ)

    def lebendig(self, maschine) -> set:
        self.baue(maschine)
        ziel = os.path.join(self.wurzel, "module.txt")
        with Tui(100, 30, umgebung={"CPUINFO_ROOT": self.wurzel, "CPUINFO_DUMP_MODULES": ziel}) as tui:
            self.assertTrue(tui.warte_auf_bild(), tui.ausgabe[-2000:])
            tui.tasten(["1", "2", "5", "6", "0", "q"], 0.1)
            self.assertEqual(tui.ende(), 0, tui.ausgabe[-2000:])
        with open(ziel, encoding="utf-8") as datei:
            return set(datei.read().split())

    def test_live_view(self):
        self.ohne(self.lebendig("amd_radeon_corsair"), "ctypes", "cpuinfo.gpu.nvidia", "cpuinfo.llm", "cpuinfo.install",
                  "argparse", "PIL", "liquidctl", *SCHWER, *NETZ)

    def test_live_view_with_nvidia(self):
        module = self.lebendig("intel_nvidia_kraken")
        self.assertIn("cpuinfo.gpu.nvidia", module)
        self.ohne(module, "cpuinfo.install", "argparse", "PIL", "liquidctl", *SCHWER, *NETZ)


if __name__ == "__main__":
    unittest.main()
