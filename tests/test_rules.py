"""Source rules, checked by grep and AST over src/cpuinfo."""

from __future__ import annotations

import ast
import os
import re
import sys
import unittest

from . import REPO, SRC

PAKET = os.path.join(SRC, "cpuinfo")
sys.path.insert(0, os.path.join(REPO, "tools"))

# pattern -> files (relative to src/cpuinfo) that may contain it
VERBOTEN = {
    # everything below the roots is addressed through paths.SYS / paths.PROC at call time
    r"""["']/sys""": ("paths.py",),
    r"""["']/proc""": ("paths.py",),
    # only paths.heim() expands the home directory
    r"expanduser": ("paths.py",),
    r"""["']~""": ("paths.py",),
    # what acts on the host goes through host.py; own children may be forked and killed directly
    r"\bos\.kill\b": ("host.py", "stress.py", "service.py"),
    r"\bos\.fork\b": ("host.py", "stress.py", "service.py"),
    r"\bos\.setpriority\b": ("host.py",),
    r"\bsched_setaffinity\b": ("host.py",),
    r"\bcreate_connection\b": ("host.py",),
    r"\bCDLL\(": ("host.py",),
    # reads that a file tree cannot fake
    r"\bos\.getpriority\b": ("host.py",),
    r"\bsched_getaffinity\b": ("host.py",),
    r"\bgetloadavg\b": ("host.py",),
    r"\bos\.statvfs\b": ("host.py",),
    r"\bCLOCK_BOOTTIME\b": ("host.py",),
    r"\bos\.get(e)?uid\b": ("host.py", "paths.py"),
    r"\bgetpw(uid|nam)\b": ("host.py", "paths.py"),
    r"\bSC_(CLK_TCK|PAGE_SIZE)\b": ("host.py",),
    r"\bsubprocess\.(run|Popen|call|check_call|check_output)\b": ("host.py",),
    # the six import-time constants of the single file are gone; their names live on in paths.py only
    r"\bpaths\.(CPU_DIR|HWMON|RAPL|EINSTELLUNGEN|STATUS|VERLAUF)\b": ("paths.py",),
}


def quellen() -> list:
    """(path relative to src/cpuinfo, text) of every module of the package."""
    dateien = []
    for ordner, unterordner, namen in os.walk(PAKET):
        unterordner[:] = sorted(u for u in unterordner if u != "__pycache__")
        for name in sorted(namen):
            if name.endswith(".py"):
                pfad = os.path.join(ordner, name)
                with open(pfad, encoding="utf-8", newline="") as datei:
                    dateien.append((os.path.relpath(pfad, PAKET).replace(os.sep, "/"), datei.read()))
    return dateien


class Quellregeln(unittest.TestCase):
    def test_package_is_found(self):
        namen = [name for name, _ in quellen()]
        for erwartet in ("paths.py", "host.py", "sysfs.py", "hwmon.py", "ui/app.py"):
            self.assertIn(erwartet, namen)

    def test_forbidden_patterns(self):
        funde = []
        for name, text in quellen():
            for muster, erlaubt in VERBOTEN.items():
                if name in erlaubt:
                    continue
                for nummer, zeile in enumerate(text.split("\n"), 1):
                    if re.search(muster, zeile):
                        funde.append(f"{name}:{nummer}: {muster}   {zeile.strip()[:90]}")
        self.assertEqual(funde, [], "\n" + "\n".join(funde))

    def test_no_path_work_at_import_time(self):
        """No module computes a path or asks the host while it is imported (tests must be able to redirect)."""
        funde = []
        for name, text in quellen():
            if name in ("paths.py",):
                continue
            baum = ast.parse(text)
            rumpf = [k for k in baum.body if not isinstance(k, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))]
            for teil in rumpf:
                for knoten in ast.walk(teil):
                    if isinstance(knoten, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                        break
                    if not isinstance(knoten, ast.Attribute) or not isinstance(knoten.value, ast.Name):
                        continue
                    ziel = f"{knoten.value.id}.{knoten.attr}"
                    if knoten.value.id in ("paths", "host") and ziel != "paths.bei_wechsel":
                        funde.append(f"{name}:{knoten.lineno}: {ziel} at module level")
                    elif ziel in ("os.environ", "os.sysconf", "os.getcwd"):
                        funde.append(f"{name}:{knoten.lineno}: {ziel} at module level")
        self.assertEqual(funde, [], "\n" + "\n".join(funde))

    def test_no_from_paths_import_of_roots(self):
        """'from .paths import SYS' would freeze the root at import time."""
        funde = []
        for name, text in quellen():
            for knoten in ast.walk(ast.parse(text)):
                if isinstance(knoten, ast.ImportFrom) and (knoten.module or "").split(".")[-1] == "paths":
                    funde.append(f"{name}:{knoten.lineno}: from paths import {', '.join(a.name for a in knoten.names)}")
        self.assertEqual(funde, [], "\n" + "\n".join(funde))

    def test_docstring_and_future_import(self):
        for name, text in quellen():
            with self.subTest(datei=name):
                baum = ast.parse(text)
                self.assertTrue(ast.get_docstring(baum), "module docstring missing")
                self.assertNotIn("\n", ast.get_docstring(baum).strip(), "the module docstring is one line")
                hat_code = any(isinstance(k, (ast.FunctionDef, ast.ClassDef, ast.Import, ast.ImportFrom))
                               for k in baum.body)
                hat_future = any(isinstance(k, ast.ImportFrom) and k.module == "__future__" for k in baum.body)
                if hat_code:
                    self.assertTrue(hat_future, "'from __future__ import annotations' missing")

    def test_cache_owners_register_a_reset(self):
        """Modules with a module-level cache reset it when the root changes."""
        texte = dict(quellen())
        for name in ("sysfs.py", "host.py", "hwmon.py"):
            self.assertIn("paths.bei_wechsel(", texte[name], name)

    def test_lf_and_utf8(self):
        for ordner in ("src", "tests", "tools"):
            for basis, unterordner, namen in os.walk(os.path.join(REPO, ordner)):
                unterordner[:] = [u for u in unterordner if u != "__pycache__"]
                for name in namen:
                    if not name.endswith((".py", ".sh", ".tree", ".txt", ".json")):
                        continue
                    pfad = os.path.join(basis, name)
                    with open(pfad, "rb") as datei:
                        daten = datei.read()
                    self.assertNotIn(b"\r", daten, f"{pfad}: CR line ending")
                    daten.decode("utf-8")

    def test_python_38(self):
        """tools/check_names.py: every name resolved, syntax and library of Python 3.8 only."""
        import check_names
        funde = []
        ziele = [os.path.join(REPO, ordner) for ordner in ("src", "tests", "tools")]
        for pfad in check_names.dateien(ziele):
            funde += [f"{os.path.relpath(pfad, REPO)}:{zeile}: {text}" for zeile, text in check_names.pruefe(pfad)]
        self.assertEqual(funde, [], "\n" + "\n".join(funde))


if __name__ == "__main__":
    unittest.main()
