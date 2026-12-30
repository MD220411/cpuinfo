"""The zipapp entry stub and the reproducible build."""

from __future__ import annotations

import ast
import hashlib
import importlib.util
import os
import py_compile
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile

from . import REPO, SRC

STUB = os.path.join(SRC, "__main__.py")
LINUX = sys.platform.startswith("linux")
REPO_ZEILE = re.compile(r'^REPO = "[^"]*"$', re.M)

# Runs the stub as __main__ with a patched sys and reports every module it asks for.
BEOBACHTER = r"""
import builtins, sys
stub, plattform, version = sys.argv[1], sys.argv[2], sys.argv[3]
sys.argv = [stub] + sys.argv[4:]
geladen = []
echt = builtins.__import__
def lauscher(name, *rest, **mehr):
    geladen.append(name)
    return echt(name, *rest, **mehr)
if plattform:
    sys.platform = plattform
if version:
    sys.version_info = tuple(int(teil) for teil in version.split(".")) + ("final", 0)
with open(stub) as datei:
    programm = compile(datei.read(), stub, "exec")
builtins.__import__ = lauscher
code = 0
try:
    exec(programm, {"__name__": "__main__", "__file__": stub})
except SystemExit as ende:
    code = ende.code
finally:
    builtins.__import__ = echt
sys.stdout.write("IMPORTS=" + ",".join(geladen) + "\n")
sys.stdout.flush()
sys.exit(code)
"""


def lade_build():
    """tools/build.py as a module (tools/ is not a package)."""
    spez = importlib.util.spec_from_file_location("cpuinfo_build_tool", os.path.join(REPO, "tools", "build.py"))
    modul = importlib.util.module_from_spec(spez)
    spez.loader.exec_module(modul)
    return modul


def lies(pfad: str) -> str:
    with open(pfad, encoding="utf-8", newline="") as datei:
        return datei.read()


def schreibe(pfad: str, text: str) -> None:
    os.makedirs(os.path.dirname(pfad), exist_ok=True)
    with open(pfad, "w", encoding="utf-8", newline="\n") as datei:
        datei.write(text)


def summe(pfad: str) -> str:
    with open(pfad, "rb") as datei:
        return hashlib.sha256(datei.read()).hexdigest()


def stub_lauf(plattform: str = "", version: str = "", pfad: str = None):
    """(exit code, stdout, stderr) of the stub under a patched platform and interpreter version."""
    umgebung = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    if pfad is not None:
        umgebung["PATH"] = pfad
    lauf = subprocess.run([sys.executable, "-c", BEOBACHTER, STUB, plattform, version, "--version"],
                          env=umgebung, cwd=REPO, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, timeout=60)
    return (lauf.returncode, lauf.stdout.decode("utf-8", "replace").replace("\r\n", "\n"),
            lauf.stderr.decode("utf-8", "replace").replace("\r\n", "\n"))


def importe(ausgabe: str) -> list:
    zeile = [z for z in ausgabe.splitlines() if z.startswith("IMPORTS=")][-1]
    return [name for name in zeile[len("IMPORTS="):].split(",") if name]


class Startdatei(unittest.TestCase):
    """src/__main__.py is the first thing any interpreter sees, also a far too old or a foreign one."""

    def test_compiles(self):
        with tempfile.TemporaryDirectory() as ordner:
            py_compile.compile(STUB, cfile=os.path.join(ordner, "stub.pyc"), doraise=True)

    def test_old_syntax_only(self):
        quelle = lies(STUB)
        self.assertNotIn("\r", quelle)
        self.assertTrue(all(ord(zeichen) < 128 for zeichen in quelle), "Python 2 needs a coding line for non-ASCII")
        baum = ast.parse(quelle, feature_version=(3, 4))
        neu = (ast.JoinedStr, ast.AnnAssign, ast.NamedExpr, ast.AsyncFunctionDef, ast.AsyncFor, ast.AsyncWith,
               ast.Await, ast.Starred, ast.Nonlocal, ast.YieldFrom)
        for knoten in ast.walk(baum):
            zeile = f"line {getattr(knoten, 'lineno', '?')}"
            self.assertNotIsInstance(knoten, neu, zeile)
            if isinstance(knoten, ast.FunctionDef):
                self.assertIsNone(knoten.returns, zeile)
                self.assertFalse(knoten.args.kwonlyargs, zeile)
                self.assertFalse(getattr(knoten.args, "posonlyargs", []), zeile)
                for argument in knoten.args.args:
                    self.assertIsNone(argument.annotation, zeile)
            if isinstance(knoten, ast.Call) and isinstance(knoten.func, ast.Name):
                self.assertNotEqual(knoten.func.id, "print", f"{zeile}: print is a statement in Python 2")
            if isinstance(knoten, ast.ImportFrom):
                self.assertNotEqual(knoten.module, "__future__", zeile)

    def test_no_f_string(self):
        self.assertIsNone(re.search(r"""\b[rRbB]?[fF][rR]?["']""", lies(STUB)))

    def test_really_old_interpreter_accepts_it(self):
        """Compiled by a Python 2 or an old Python 3 when the machine has one."""
        alte = [shutil.which(name) for name in ("python2.7", "python2", "python3.6", "python3.7")]
        alte = [pfad for pfad in alte if pfad]
        if not alte:
            self.skipTest("no old interpreter on this machine")
        for interpreter in alte:
            with self.subTest(interpreter=interpreter):
                lauf = subprocess.run([interpreter, "-c", "import sys; compile(open(sys.argv[1]).read(), 'stub', 'exec')",
                                       STUB], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                      stderr=subprocess.PIPE, timeout=60)
                self.assertEqual(lauf.returncode, 0, lauf.stderr.decode("utf-8", "replace"))

    def test_platform_check_is_first_statement(self):
        rumpf = [k for k in ast.parse(lies(STUB)).body if not isinstance(k, ast.Expr)]
        self.assertIsInstance(rumpf[0], ast.Import)
        self.assertEqual([a.name for a in rumpf[0].names], ["sys"])
        self.assertIsInstance(rumpf[1], ast.If)
        self.assertIn("platform", ast.dump(rumpf[1].test))

    def test_not_linux(self):
        for plattform in ("win32", "darwin"):
            with self.subTest(plattform=plattform):
                code, aus, fehler = stub_lauf(plattform=plattform)
                self.assertEqual(code, 1, fehler)
                self.assertEqual(fehler, "cpuinfo runs on Linux only (WSL2 works for monitoring).\n")
                self.assertEqual(importe(aus), ["sys"])

    def test_too_old_without_newer_python(self):
        with tempfile.TemporaryDirectory() as leer:
            code, aus, fehler = stub_lauf(plattform="linux", version="3.6.9", pfad=leer)
        self.assertEqual(code, 1, fehler)
        self.assertRegex(fehler, r"^cpuinfo needs Python 3\.8\+ \(found \S+\)\. Install a newer python3 and retry\.\n$")
        self.assertEqual(importe(aus), ["sys", "os"])

    @unittest.skipUnless(os.name == "posix", "needs executable scripts")
    def test_too_old_hands_over_to_newest(self):
        """python3.N is searched from 30 down to 8 on PATH and started with the same arguments."""
        with tempfile.TemporaryDirectory() as ordner:
            for teil, namen in (("a", ("python3.9", "python3.7", "python3.31")), ("b", ("python3.12", "python3.8"))):
                for name in namen:
                    pfad = os.path.join(ordner, teil, name)
                    schreibe(pfad, '#!/bin/sh\necho "RAN $0 $*"\nexit 7\n')
                    os.chmod(pfad, 0o755)
            schreibe(os.path.join(ordner, "a", "python3.30"), "not executable\n")
            os.mkdir(os.path.join(ordner, "b", "python3.29"))
            if not os.access(os.path.join(ordner, "b", "python3.12"), os.X_OK) or (
                    os.access(os.path.join(ordner, "a", "python3.30"), os.X_OK)):
                self.skipTest("file modes are not kept in the temp directory")
            suche = os.pathsep.join((os.path.join(ordner, "a"), os.path.join(ordner, "b")))
            code, aus, fehler = stub_lauf(plattform="linux", version="2.7.18", pfad=suche)
        self.assertEqual(code, 7, fehler)
        self.assertEqual(aus.strip(), f"RAN {os.path.join(ordner, 'b', 'python3.12')} {STUB} --version")


class Versionsdatei(unittest.TestCase):
    def test_repo_file_is_four_plain_assignments(self):
        """Tools read it with a regex: one assignment per line, no imports, development defaults."""
        baum = ast.parse(lies(os.path.join(SRC, "cpuinfo", "_version.py")))
        rumpf = [k for k in baum.body if not isinstance(k, ast.Expr)]
        werte = {}
        for knoten in rumpf:
            self.assertIsInstance(knoten, ast.Assign)
            self.assertIsInstance(knoten.value, ast.Constant)
            werte[knoten.targets[0].id] = knoten.value.value
        self.assertEqual(list(werte), ["__version__", "BUILD_DATE", "COMMIT", "REPO"])
        self.assertEqual((werte["__version__"], werte["BUILD_DATE"], werte["COMMIT"]), ("0.0.0.dev0", "", ""))
        self.assertRegex(werte["REPO"], r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
        self.assertEqual(len(REPO_ZEILE.findall(lies(os.path.join(SRC, "cpuinfo", "_version.py")))), 1)

    @unittest.skipUnless(LINUX, "the package runs on Linux only")
    def test_version_from_source_tree(self):
        lauf = subprocess.run([sys.executable, "-c", "import sys; sys.argv = ['cpuinfo', '--version']\n"
                               "from cpuinfo.__main__ import main\ncode = main()\n"
                               "print(sorted(m for m in sys.modules if m.startswith('cpuinfo')))\nsys.exit(code)"],
                              env=dict(os.environ, PYTHONPATH=SRC, PYTHONDONTWRITEBYTECODE="1"), cwd=REPO,
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
        self.assertEqual(lauf.returncode, 0, lauf.stderr.decode("utf-8", "replace"))
        zeile, lizenz, module = lauf.stdout.decode("utf-8").splitlines()
        self.assertRegex(lizenz, r"^MIT License, no warranty, https://github\.com/[\w-]+/[\w-]+$")
        self.assertRegex(zeile, r"^cpuinfo 0\.0\.0\.dev0 \(not a release build\) python \d+\.\d+\.\d+ \[source: .+\]$")
        self.assertEqual(module, "['cpuinfo', 'cpuinfo.__main__', 'cpuinfo._version', 'cpuinfo.paths']")


class Bau(unittest.TestCase):
    """Builds the real tree once, into a temp directory (dist/ is left alone)."""

    @classmethod
    def setUpClass(cls):
        cls.build = lade_build()
        cls.ordner = tempfile.mkdtemp(prefix="cpuinfo-build-")
        cls.umgebung = {"SOURCE_DATE_EPOCH": "1798329600"}     # 2026-12-27 UTC
        cls.version = lies(os.path.join(REPO, "VERSION")).strip()
        cls.pyz, cls.groesse, cls.sha = cls.build.baue(os.path.join(cls.ordner, "eins.pyz"), umgebung=cls.umgebung)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.ordner, ignore_errors=True)

    def test_reported_size_and_hash(self):
        self.assertEqual(self.pyz, os.path.join(self.ordner, "eins.pyz"))
        self.assertEqual(os.path.getsize(self.pyz), self.groesse)
        self.assertEqual(summe(self.pyz), self.sha)

    def test_two_builds_are_identical(self):
        zweite = self.build.baue(os.path.join(self.ordner, "zwei.pyz"), umgebung=self.umgebung)
        self.assertEqual(zweite[1:], (self.groesse, self.sha))
        self.assertEqual(summe(zweite[0]), self.sha)

    def test_date_is_part_of_the_build(self):
        andere = self.build.baue(os.path.join(self.ordner, "drei.pyz"), umgebung={"SOURCE_DATE_EPOCH": "86400"})
        self.assertNotEqual(andere[2], self.sha)
        with zipfile.ZipFile(andere[0]) as archiv:
            self.assertIn('BUILD_DATE = "1970-01-02"', archiv.read("cpuinfo/_version.py").decode("utf-8"))
        with self.assertRaises(self.build.Baufehler):
            self.build.baudatum({"SOURCE_DATE_EPOCH": "yesterday"})
        self.assertRegex(self.build.baudatum({}), r"^\d{4}-\d{2}-\d{2}$")

    def test_shebang_and_mode(self):
        with open(self.pyz, "rb") as datei:
            self.assertEqual(datei.readline(), b"#!/usr/bin/env python3\n")
        if os.name == "posix":
            self.assertEqual(os.stat(self.pyz).st_mode & 0o777, 0o755)

    def test_archive_content(self):
        with zipfile.ZipFile(self.pyz) as archiv:
            self.assertIsNone(archiv.testzip())
            eintraege = archiv.infolist()
            namen = [eintrag.filename for eintrag in eintraege]
            stub = archiv.read("__main__.py")
        self.assertEqual(namen, sorted(namen))
        self.assertEqual(len(namen), len(set(namen)))
        for pflicht in ("__main__.py", "cpuinfo/__init__.py", "cpuinfo/__main__.py", "cpuinfo/cli.py",
                        "cpuinfo/_version.py", "cpuinfo/ui/app.py"):
            self.assertIn(pflicht, namen)
        with open(STUB, "rb") as datei:
            self.assertEqual(stub, datei.read())
        for eintrag in eintraege:
            name = eintrag.filename
            self.assertFalse(name.endswith((".pyc", ".pyo", "/")), name)
            self.assertNotIn("__pycache__", name)
            self.assertNotIn("\\", name)
            self.assertEqual(eintrag.date_time, (1980, 1, 1, 0, 0, 0), name)
            self.assertEqual(eintrag.external_attr >> 16, 0o100644, name)
            self.assertEqual(eintrag.compress_type, zipfile.ZIP_DEFLATED, name)
            self.assertEqual(eintrag.create_system, 3, name)

    def test_archive_holds_every_source_file(self):
        erwartet = []
        for ordner, unterordner, dateien in os.walk(SRC):
            unterordner[:] = [u for u in unterordner if u != "__pycache__" and not u.startswith(".")]
            erwartet += [os.path.relpath(os.path.join(ordner, d), SRC).replace(os.sep, "/")
                         for d in dateien if d.endswith(".py")]
        with zipfile.ZipFile(self.pyz) as archiv:
            self.assertEqual(sorted(n for n in archiv.namelist() if n.endswith(".py")), sorted(erwartet))

    def test_version_file_of_the_build(self):
        vorlage = lies(os.path.join(SRC, "cpuinfo", "_version.py"))
        with zipfile.ZipFile(self.pyz) as archiv:
            gebaut = archiv.read("cpuinfo/_version.py").decode("utf-8")
        self.assertIn(f'\n__version__ = "{self.version}"\n', gebaut)
        self.assertIn('\nBUILD_DATE = "2026-12-27"\n', gebaut)
        self.assertRegex(gebaut, r'\nCOMMIT = "([0-9a-f]{4,40}|unknown)"\n')
        self.assertEqual(REPO_ZEILE.findall(gebaut), REPO_ZEILE.findall(vorlage))
        self.assertEqual(len(REPO_ZEILE.findall(gebaut)), 1)
        self.assertEqual(len(gebaut.splitlines()), len(vorlage.splitlines()))
        self.assertNotIn("import", gebaut.split('"""')[2])
        self.assertIn('__version__ = "0.0.0.dev0"', vorlage, "the build must not touch the repo's file")

    @unittest.skipUnless(LINUX, "the package runs on Linux only")
    def test_pyz_version(self):
        lauf = subprocess.run([sys.executable, self.pyz, "--version"], cwd=self.ordner, stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
        self.assertEqual(lauf.returncode, 0, lauf.stderr.decode("utf-8", "replace"))
        self.assertEqual(lauf.stderr, b"")
        self.assertRegex(lauf.stdout.decode("utf-8"),
                         r"^cpuinfo %s \(2026-12-27, ([0-9a-f]{4,40}|unknown)\) python \d+\.\d+\.\d+ "
                         r"\[archive: %s sha256 %s\]\nMIT License, [^\n]+\n$" % (re.escape(self.version),
                                                           re.escape(os.path.realpath(self.pyz)), self.sha))

    @unittest.skipUnless(LINUX, "the package runs on Linux only")
    def test_pyz_runs_directly_and_through_a_link(self):
        """The shebang line starts it; the stub resolves the link before the package is imported."""
        with tempfile.TemporaryDirectory() as ordner:       # the system temp dir keeps modes and links
            kopie = os.path.join(ordner, "cpuinfo.pyz")
            shutil.copy(self.pyz, kopie)
            os.chmod(kopie, 0o755)
            verweis = os.path.join(ordner, "kurz")
            os.symlink(kopie, verweis)
            for befehl in (kopie, verweis):
                with self.subTest(befehl=befehl):
                    try:
                        lauf = subprocess.run([befehl, "--version"], cwd=ordner, stdin=subprocess.DEVNULL,
                                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
                    except PermissionError:
                        self.skipTest("temp directory is mounted noexec")
                    self.assertEqual(lauf.returncode, 0, lauf.stderr.decode("utf-8", "replace"))
                    self.assertIn(f"[archive: {os.path.realpath(kopie)} sha256 {self.sha}]", lauf.stdout.decode("utf-8"))

    def test_pyz_on_another_system(self):
        """The built archive, not only the source stub, refuses politely before it imports anything."""
        programm = ("import runpy, sys\nsys.platform = 'win32'\nvorher = set(sys.modules)\n"
                    "try:\n    runpy.run_path(sys.argv[1], run_name='__main__')\n"
                    "except SystemExit as ende:\n"
                    "    neu = sorted(m for m in set(sys.modules) - vorher if m.startswith('cpuinfo'))\n"
                    "    sys.stdout.write(repr(neu))\n    sys.exit(ende.code)\n")
        lauf = subprocess.run([sys.executable, "-c", programm, self.pyz], cwd=self.ordner, stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
        self.assertEqual(lauf.returncode, 1)
        self.assertEqual(lauf.stderr.decode("utf-8").replace("\r\n", "\n"),
                         "cpuinfo runs on Linux only (WSL2 works for monitoring).\n")
        self.assertEqual(lauf.stdout, b"[]")

    def test_default_name(self):
        """Without --out the file is dist/cpuinfo-<version>.pyz below the root."""
        with tempfile.TemporaryDirectory() as wurzel:
            mini_baum(wurzel)
            pfad, _groesse, _summe = self.build.baue(wurzel=wurzel, umgebung=self.umgebung)
            self.assertEqual(pfad, os.path.join(os.path.abspath(wurzel), "dist", "cpuinfo-9.8.7.pyz"))
            self.assertEqual(os.listdir(os.path.join(wurzel, "dist")), ["cpuinfo-9.8.7.pyz"])


MINI_VERSION = '"""Version."""\n\n__version__ = "0.0.0.dev0"\nBUILD_DATE = ""\nCOMMIT = ""\nREPO = "some-one/a_tool.x"\n'


def mini_baum(wurzel: str, versionsdatei: str = MINI_VERSION, version: str = "9.8.7\n") -> None:
    """The smallest tree the build accepts."""
    schreibe(os.path.join(wurzel, "VERSION"), version)
    schreibe(os.path.join(wurzel, "src", "__main__.py"), "import sys\n")
    schreibe(os.path.join(wurzel, "src", "cpuinfo", "__init__.py"), "__all__ = []\n")
    schreibe(os.path.join(wurzel, "src", "cpuinfo", "__main__.py"), "")
    schreibe(os.path.join(wurzel, "src", "cpuinfo", "cli.py"), "def main():\n    return 0\n")
    schreibe(os.path.join(wurzel, "src", "cpuinfo", "_version.py"), versionsdatei)


class Baufehler(unittest.TestCase):
    """What must stop a build, on a miniature tree."""

    @classmethod
    def setUpClass(cls):
        cls.build = lade_build()

    def setUp(self):
        self.wurzel = tempfile.mkdtemp(prefix="cpuinfo-mini-")
        self.addCleanup(shutil.rmtree, self.wurzel, True)
        self.ziel = os.path.join(self.wurzel, "aus", "x.pyz")

    def baue(self):
        return self.build.baue(self.ziel, wurzel=self.wurzel, umgebung={"SOURCE_DATE_EPOCH": "0"})

    def scheitert(self, muster: str):
        with self.assertRaisesRegex(self.build.Baufehler, muster):
            self.baue()
        self.assertFalse(os.path.exists(self.ziel), "a failed build leaves no archive")
        if os.path.isdir(os.path.dirname(self.ziel)):
            self.assertEqual(os.listdir(os.path.dirname(self.ziel)), [])

    def test_mini_tree_builds(self):
        mini_baum(self.wurzel)
        schreibe(os.path.join(self.wurzel, "src", "cpuinfo", "__pycache__", "cli.cpython-312.pyc"), "x")
        schreibe(os.path.join(self.wurzel, "src", "cpuinfo", "alt.pyc"), "x")
        schreibe(os.path.join(self.wurzel, "src", "cpuinfo", ".versteckt"), "x")
        pfad, _groesse, _summe = self.baue()
        with zipfile.ZipFile(pfad) as archiv:
            self.assertEqual(archiv.namelist(), ["__main__.py", "cpuinfo/__init__.py", "cpuinfo/__main__.py",
                                                 "cpuinfo/_version.py", "cpuinfo/cli.py"])
            self.assertEqual(archiv.read("cpuinfo/_version.py").decode("utf-8"),
                             '"""Version."""\n\n__version__ = "9.8.7"\nBUILD_DATE = "1970-01-01"\n'
                             'COMMIT = "unknown"\nREPO = "some-one/a_tool.x"\n')
        self.assertEqual(lies(os.path.join(self.wurzel, "src", "cpuinfo", "_version.py")), MINI_VERSION)

    def test_repo_line_missing(self):
        mini_baum(self.wurzel, MINI_VERSION.replace('REPO = "some-one/a_tool.x"\n', ""))
        self.scheitert("REPO")

    def test_repo_line_invalid(self):
        for wert in ("", "nur-ein-name", "a/b/c", "https://github.com/a/b", "a b/c", "a/b?x"):
            with self.subTest(wert=wert):
                mini_baum(self.wurzel, MINI_VERSION.replace("some-one/a_tool.x", wert))
                self.scheitert("REPO")

    def test_repo_line_not_plain(self):
        for zeile in ("REPO = 'a/b'", 'REPO="a/b"', '    REPO = "a/b"', 'REPO = "a/b"\nREPO = "c/d"'):
            with self.subTest(zeile=zeile):
                mini_baum(self.wurzel, MINI_VERSION.replace('REPO = "some-one/a_tool.x"', zeile))
                self.scheitert("REPO|compile")

    def test_build_value_missing(self):
        for name in ("__version__", "BUILD_DATE", "COMMIT"):
            with self.subTest(name=name):
                zeilen = [z for z in MINI_VERSION.splitlines(True) if not z.startswith(name)]
                mini_baum(self.wurzel, "".join(zeilen))
                self.scheitert(name)

    def test_version_file_invalid(self):
        for inhalt in ("", "2.0\n3.0\n", "zwei\n", "2.0.0 beta\n", '2.0"\n'):
            with self.subTest(inhalt=inhalt):
                mini_baum(self.wurzel, version=inhalt)
                self.scheitert("VERSION")
        mini_baum(self.wurzel)
        os.unlink(os.path.join(self.wurzel, "VERSION"))
        self.scheitert("VERSION")

    def test_required_file_missing(self):
        mini_baum(self.wurzel)
        os.unlink(os.path.join(self.wurzel, "src", "__main__.py"))
        self.scheitert("__main__")

    def test_syntax_error_and_cr(self):
        mini_baum(self.wurzel)
        schreibe(os.path.join(self.wurzel, "src", "cpuinfo", "kaputt.py"), "def (:\n")
        self.scheitert("kaputt")
        with open(os.path.join(self.wurzel, "src", "cpuinfo", "kaputt.py"), "wb") as datei:
            datei.write(b"x = 1\r\n")
        self.scheitert("CR line endings")

    def test_command_line(self):
        """main() prints path, size and hash, or one line on stderr and exit code 1."""
        programm = os.path.join(REPO, "tools", "build.py")
        umgebung = dict(os.environ, SOURCE_DATE_EPOCH="1798329600", PYTHONDONTWRITEBYTECODE="1")
        with tempfile.TemporaryDirectory() as ordner:
            ziel = os.path.join(ordner, "neu", "c.pyz")
            lauf = subprocess.run([sys.executable, programm, "--out", ziel], env=umgebung, cwd=ordner,
                                  stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120)
            self.assertEqual(lauf.returncode, 0, lauf.stderr.decode("utf-8", "replace"))
            zeilen = lauf.stdout.decode("utf-8").splitlines()
            self.assertEqual(zeilen, [ziel, f"{os.path.getsize(ziel)} bytes", f"sha256 {summe(ziel)}"])
            lauf = subprocess.run([sys.executable, programm, "--out", ziel], env=dict(umgebung, SOURCE_DATE_EPOCH="x"),
                                  cwd=ordner, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                  timeout=120)
            self.assertEqual(lauf.returncode, 1)
            self.assertEqual(lauf.stdout, b"")
            self.assertRegex(lauf.stderr.decode("utf-8"), r"^build\.py: SOURCE_DATE_EPOCH .+\n$")


if __name__ == "__main__":
    unittest.main()
