"""Every module of the package can be imported, alone and together."""

from __future__ import annotations

import ast
import importlib
import os
import subprocess
import sys
import unittest

from . import REPO, SRC

PAKET = os.path.join(SRC, "cpuinfo")


def module() -> list:
    """Dotted names of all modules below src/cpuinfo."""
    namen = []
    for ordner, unterordner, dateien in os.walk(PAKET):
        unterordner[:] = sorted(u for u in unterordner if u != "__pycache__")
        teile = os.path.relpath(ordner, SRC).split(os.sep)
        for datei in sorted(dateien):
            if datei == "__init__.py":
                namen.append(".".join(teile))
            elif datei.endswith(".py"):
                namen.append(".".join(teile + [datei[:-3]]))
    return namen


@unittest.skipUnless(sys.platform.startswith("linux"), "the package runs on Linux only")
class Import(unittest.TestCase):
    def test_package_is_found(self):
        self.assertIn("cpuinfo.cli", module())
        self.assertIn("cpuinfo.ui.app", module())

    def test_all_together(self):
        for name in module():
            with self.subTest(modul=name):
                importlib.import_module(name)

    def test_each_alone(self):
        """A fresh interpreter per module: finds import cycles that the order above would hide."""
        umgebung = dict(os.environ, PYTHONPATH=SRC, PYTHONDONTWRITEBYTECODE="1")
        for name in module():
            with self.subTest(modul=name):
                # runpy would execute __main__; a plain import does not.
                lauf = subprocess.run([sys.executable, "-c", f"import {name}"], env=umgebung, cwd=REPO,
                                      stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                      timeout=60)
                self.assertEqual(lauf.returncode, 0, lauf.stderr.decode("utf-8", "replace")[-2000:])

    def test_tables_need_no_curses(self):
        """The settings check reads the column table; that must not pull in the screen library."""
        programm = "import sys, cpuinfo.ui.tables; sys.exit('curses' in sys.modules or '_curses' in sys.modules)"
        lauf = subprocess.run([sys.executable, "-c", programm], env=dict(os.environ, PYTHONPATH=SRC), cwd=REPO,
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
        self.assertEqual(lauf.returncode, 0, lauf.stderr.decode("utf-8", "replace")[-2000:])


class Startdatei(unittest.TestCase):
    """src/__main__.py must stay parseable by very old interpreters, which only then can say what is wrong."""

    def test_old_syntax_only(self):
        with open(os.path.join(SRC, "__main__.py"), encoding="utf-8") as datei:
            baum = ast.parse(datei.read())
        neu = (ast.JoinedStr, ast.AnnAssign, ast.NamedExpr, ast.AsyncFunctionDef, ast.Await, ast.Starred)
        for knoten in ast.walk(baum):
            self.assertNotIsInstance(knoten, neu, f"line {getattr(knoten, 'lineno', '?')}")
            if isinstance(knoten, ast.FunctionDef):
                argumente = knoten.args
                self.assertIsNone(knoten.returns)
                for argument in argumente.args + argumente.kwonlyargs:
                    self.assertIsNone(argument.annotation)
                self.assertFalse(argumente.kwonlyargs)

    def test_platform_check_comes_first(self):
        with open(os.path.join(SRC, "__main__.py"), encoding="utf-8") as datei:
            rumpf = [k for k in ast.parse(datei.read()).body if not isinstance(k, ast.Expr)]
        self.assertIsInstance(rumpf[0], ast.Import)
        self.assertEqual([a.name for a in rumpf[0].names], ["sys"])
        self.assertIsInstance(rumpf[1], ast.If)
        self.assertIn("platform", ast.dump(rumpf[1].test))


if __name__ == "__main__":
    unittest.main()
