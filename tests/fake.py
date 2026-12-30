"""Fixture machines: builds a fake /sys, /proc, … tree from text manifests and points the program at it.

tests/fixtures/<machine>/ holds one manifest per concern (base.tree, cpu.tree, gpu.tree, cooling.tree,
system.tree, procs.tree), pids.txt, expect_<concern>.json and optionally nvml.json.

Manifest lines ('#' starts a comment line; paths are relative to the root, e.g. sys/class/hwmon/hwmon0/name):

    d <path>                      directory
    f <path> = <text>             file with text + "\\n"
    f! <path> = <text>            file without the trailing newline
    x <path> = <hex>              binary file
    l <path> -> <target>          symlink (relative targets resolve inside the tree, absolute ones are kept)
    m <path> <octal mode>         file mode (0444 = attribute the driver lets nobody write)
    e <path> <read|write> <ERRNO> error injected through fake/errno (EACCES, ENODATA, EBUSY, EINVAL, …)
    - <path>                      variants only: remove what the standard manifests created

In <text> the escapes \\n, \\r, \\t and \\\\ stand for newline, carriage return, tab and a backslash.

Two manifests of one machine must not define the same path, and numbered directories stay in the range
of their concern: hwmonN, thermal_zoneN and cooling_deviceN are 0-9 in cpu.tree, 10-19 in gpu.tree, 20-29
in cooling.tree and 30-39 in system.tree. Both are checked by baue().

A variant is a set of manifests named <concern>.<variant>.tree. They are applied after the standard ones,
only with baue(..., variante="<variant>"), and may replace or remove ('-') paths."""

from __future__ import annotations

import errno
import glob
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest

from . import REPO, SRC

FIXTURES = os.path.join(REPO, "tests", "fixtures")
BEREICHE = {"cpu": range(0, 10), "gpu": range(10, 20), "cooling": range(20, 30), "system": range(30, 40)}
NUMMERIERT = re.compile(r"(?:^|/)(hwmon|thermal_zone|cooling_device)([0-9]+)(?:/|$)")
ESCAPES = {"n": "\n", "r": "\r", "t": "\t", "\\": "\\"}
# environment variable -> directory below <root>/fake of one fixture
UMGEBUNG = {
    "HOME": "home", "XDG_CONFIG_HOME": "xdg/config", "XDG_DATA_HOME": "xdg/data", "XDG_STATE_HOME": "xdg/state",
    "XDG_CACHE_HOME": "xdg/cache", "XDG_RUNTIME_DIR": "xdg/run", "CPUINFO_STATE_DIR": "state",
}
ENTFERNT = ("DBUS_SESSION_BUS_ADDRESS", "CPUINFO_ALLOW_LEGACY", "CPUINFO_LANG", "CPUINFO_PERF", "NOTIFY_SOCKET",
            "SUDO_UID", "PKEXEC_UID", "DOAS_USER", "LANGUAGE", "LC_MESSAGES")


def entwerte(text: str) -> str:
    """Resolves the escapes of a manifest text."""
    if "\\" not in text:
        return text
    return re.sub(r"\\(.)", lambda t: ESCAPES.get(t[1], t[0]), text)


def maskiere(text: str) -> str:
    """The inverse of entwerte(): how a text is written into a manifest."""
    return text.replace("\\", "\\\\").replace("\n", "\\n").replace("\r", "\\r").replace("\t", "\\t")


def lies_manifest(datei: str) -> list:
    """Entries of one manifest: (line number, kind, path, value)."""
    eintraege = []
    with open(datei, encoding="utf-8", newline="") as quelle:
        zeilen = quelle.read().split("\n")
    for nummer, zeile in enumerate(zeilen, 1):
        zeile = zeile.rstrip("\r")
        if not zeile.strip() or zeile.lstrip().startswith("#"):
            continue
        art, _, rest = zeile.partition(" ")
        ort = f"{datei}:{nummer}"
        if art in ("f", "f!", "x"):
            pfad, trenner, wert = rest.partition(" =")
            if not trenner or (wert and not wert.startswith(" ")):
                raise ValueError(f"{ort}: expected '{art} <path> = <value>'")
            wert = wert[1:]
        elif art == "l":
            pfad, trenner, wert = rest.partition(" -> ")
            if not trenner or not wert:
                raise ValueError(f"{ort}: expected 'l <path> -> <target>'")
        elif art == "m":
            pfad, _, wert = rest.rpartition(" ")
            if not pfad or not re.fullmatch(r"[0-7]{3,4}", wert):
                raise ValueError(f"{ort}: expected 'm <path> <octal mode>'")
        elif art == "e":
            teile = rest.rsplit(" ", 2)
            if len(teile) != 3 or teile[1] not in ("read", "write") or not isinstance(
                    getattr(errno, teile[2], None), int):
                raise ValueError(f"{ort}: expected 'e <path> <read|write> <ERRNO>'")
            pfad, wert = teile[0], (teile[1], teile[2])
        elif art in ("d", "-"):
            pfad, wert = rest, None
        else:
            raise ValueError(f"{ort}: unknown line kind '{art}'")
        pfad = pfad.strip()
        if not pfad or pfad.startswith("/") or ".." in pfad.split("/"):
            raise ValueError(f"{ort}: path must be relative and stay inside the root: '{pfad}'")
        eintraege.append((nummer, art, pfad.rstrip("/"), wert))
    return eintraege


def ordner_von(maschine: str) -> str:
    ordner = os.path.join(FIXTURES, *maschine.split("/"))
    if not os.path.isdir(ordner):
        raise ValueError(f"no fixture machine '{maschine}' in {FIXTURES}")
    return ordner


def manifeste(maschine: str, nur=None, variante=None) -> list:
    """[(concern, file)] of a machine: the standard manifests in a fixed order, then those of the variant."""
    ordner = ordner_von(maschine)
    normal, zusatz = [], []
    for datei in sorted(glob.glob(os.path.join(ordner, "*.tree"))):
        teile = os.path.basename(datei)[:-len(".tree")].split(".")
        if nur is not None and teile[0] not in nur:
            continue
        if len(teile) == 1:
            normal.append((teile[0], datei))
        elif len(teile) == 2 and variante is not None and teile[1] == variante:
            zusatz.append((teile[0], datei))
    normal.sort(key=lambda paar: (paar[0] != "base", paar[0]))
    return normal + zusatz


def _pruefe_bereich(teil, pfad, ort):
    bereich = BEREICHE.get(teil)
    for treffer in NUMMERIERT.finditer(pfad):
        if bereich is not None and int(treffer[2]) not in bereich:
            raise ValueError(f"{ort}: {treffer[1]}{treffer[2]} is outside the range of {teil}.tree "
                             f"({bereich.start}-{bereich.stop - 1})")


def _anlegen(wurzel, art, pfad, wert):
    ziel = os.path.join(wurzel, pfad)
    if art == "d":
        os.makedirs(ziel, exist_ok=True)
        return
    os.makedirs(os.path.dirname(ziel), exist_ok=True)
    if os.path.lexists(ziel):
        _entfernen(ziel)
    if art == "l":
        os.symlink(wert, ziel)
        return
    if art == "x":
        daten = bytes.fromhex(wert)
    else:
        daten = (entwerte(wert) + ("\n" if art == "f" else "")).encode("utf-8")
    with open(ziel, "wb") as datei:
        datei.write(daten)


def _entfernen(ziel):
    if os.path.isdir(ziel) and not os.path.islink(ziel):
        shutil.rmtree(ziel)
    elif os.path.lexists(ziel):
        os.unlink(ziel)


def baue(maschine: str, *, nur=None, variante=None, ziel=None) -> str:
    """Materialises the manifests of a machine in a new temporary directory and returns that root.

    nur: only these concerns ("base", "cpu", …). variante: also apply <concern>.<variante>.tree.
    Raises ValueError for a broken fixture and unittest.SkipTest where the file system cannot hold the tree."""
    dateien = manifeste(maschine, nur, variante)
    if variante is not None and not any(os.path.basename(d).count(".") == 2 for _, d in dateien):
        raise ValueError(f"fixture '{maschine}' has no variant '{variante}'")
    plan, herkunft, fehler, modi = [], {}, [], []
    for teil, datei in dateien:
        ist_variante = os.path.basename(datei).count(".") == 2
        for nummer, art, pfad, wert in lies_manifest(datei):
            ort = f"{os.path.relpath(datei, FIXTURES)}:{nummer}"
            _pruefe_bereich(teil, pfad, ort)
            if art == "e":
                fehler.append(f"/{pfad} {wert[0]} {wert[1]}")
            elif art == "m":
                modi.append((pfad, int(wert, 8)))
            elif art == "-":
                if not ist_variante:
                    raise ValueError(f"{ort}: '-' is for variants only")
                plan.append((art, pfad, wert))
                for bekannt in [p for p in herkunft if p == pfad or p.startswith(pfad + "/")]:
                    del herkunft[bekannt]
            elif art == "d":
                plan.append((art, pfad, wert))
            else:
                if pfad in herkunft and not ist_variante:
                    raise ValueError(f"{ort}: '{pfad}' is already defined in {herkunft[pfad]}")
                herkunft[pfad] = ort
                plan.append((art, pfad, wert))
    wurzel = ziel or tempfile.mkdtemp(prefix="cpuinfo-fix-")
    try:
        for ordner in ("sys", "proc", "etc", "usr", "dev", "run", "tmp", "fake/state"):
            os.makedirs(os.path.join(wurzel, ordner), exist_ok=True)
        for art, pfad, wert in plan:
            if art == "-":
                _entfernen(os.path.join(wurzel, pfad))
            else:
                _anlegen(wurzel, art, pfad, wert)
        for pfad, modus in modi:
            os.chmod(os.path.join(wurzel, pfad), modus)
        if fehler:
            with open(os.path.join(wurzel, "fake", "errno"), "a", encoding="utf-8") as datei:
                datei.write("\n".join(fehler) + "\n")
        nvml = os.path.join(ordner_von(maschine), "nvml.json")
        if os.path.isfile(nvml) and (nur is None or "gpu" in nur):
            shutil.copyfile(nvml, os.path.join(wurzel, "fake", "nvml.json"))
    except OSError as problem:
        loesche(wurzel)
        kann_nicht = (errno.EINVAL, errno.EPERM, errno.ENOTSUP, errno.EPROTO, errno.ENAMETOOLONG)
        if sys.platform != "linux" or problem.errno in kann_nicht:
            raise unittest.SkipTest(f"this file system cannot hold a fixture tree: {problem}") from None
        raise
    except BaseException:
        loesche(wurzel)
        raise
    return wurzel


def loesche(wurzel):
    """Removes a built tree, read-only directories included."""
    for ordner, unterordner, _ in os.walk(wurzel):
        for name in [ordner] + [os.path.join(ordner, u) for u in unterordner]:
            if not os.path.islink(name) and not os.access(name, os.W_OK | os.X_OK):
                try:
                    os.chmod(name, 0o700)
                except OSError:
                    pass
    shutil.rmtree(wurzel, ignore_errors=True)


def umgebung(wurzel: str, lang="en", env=None) -> dict:
    """Environment for a program that runs on the fixture: private home and XDG directories, no user bus."""
    werte = {name: wert for name, wert in os.environ.items() if name not in ENTFERNT}
    for name, unterordner in UMGEBUNG.items():
        pfad = os.path.join(wurzel, "fake", *unterordner.split("/"))
        os.makedirs(pfad, 0o700, exist_ok=True)
        werte[name] = pfad
    werte.update(CPUINFO_ROOT=wurzel, LANG="C.UTF-8", LC_ALL="C.UTF-8", PYTHONDONTWRITEBYTECODE="1", TZ="UTC")
    if lang:
        werte["CPUINFO_LANG"] = lang    # the locale stays C.UTF-8: de_DE is not installed everywhere
    werte["PYTHONPATH"] = os.pathsep.join(filter(None, (SRC, os.environ.get("PYTHONPATH"))))
    for name, wert in (env or {}).items():
        if wert is None:
            werte.pop(name, None)
        else:
            werte[name] = str(wert)
    return werte


def protokoll(wurzel: str, name: str) -> list:
    """Lines of fake/<name> as lists of words."""
    try:
        with open(os.path.join(wurzel, "fake", name), encoding="utf-8") as datei:
            return [zeile.split() for zeile in datei.read().splitlines() if zeile.strip()]
    except OSError:
        return []


def schreibfolge(wurzel: str) -> list:
    """fake/writes.log as [(path, value)] in the order of the writes."""
    folge = []
    try:
        with open(os.path.join(wurzel, "fake", "writes.log"), encoding="utf-8") as datei:
            zeilen = datei.read().splitlines()
    except OSError:
        return folge
    for zeile in zeilen:
        teile = zeile.split(" ", 2)
        if len(teile) == 3:
            folge.append((teile[1], teile[2]))
    return folge


def aktionen(wurzel: str) -> list:
    """fake/actions.log as [(function, argument, …)]."""
    return [tuple(zeile) for zeile in protokoll(wurzel, "actions.log")]


class Maschine(unittest.TestCase):
    """Base class of the tests that run inside the test process on a fixture.

    MASCHINE names the fixture, NUR restricts the concerns, VARIANTE selects a variant. setUp builds the tree,
    points the program's roots and HOME, XDG_* and CPUINFO_STATE_DIR at it; tearDown undoes all of that."""

    MASCHINE = ""
    NUR = None
    VARIANTE = None

    def setUp(self):
        from cpuinfo import paths
        self.wurzel = baue(self.MASCHINE, nur=self.NUR, variante=self.VARIANTE)
        self.addCleanup(loesche, self.wurzel)
        vorher_umgebung = dict(os.environ)
        vorher_wurzel = paths.ROOT

        def zurueck():
            os.environ.clear()
            os.environ.update(vorher_umgebung)
            paths.setze_wurzel(vorher_wurzel)
        self.addCleanup(zurueck)
        neu = umgebung(self.wurzel)
        for name in ENTFERNT:
            os.environ.pop(name, None)
        for name in list(UMGEBUNG) + ["CPUINFO_ROOT"]:
            os.environ[name] = neu[name]
        paths.setze_wurzel(self.wurzel)

    # ------------------------------------------------------------ the tree

    def pfad(self, pfad: str) -> str:
        """Absolute path of a file of the fixture ('sys/class/…' or '/sys/class/…')."""
        return os.path.join(self.wurzel, pfad.lstrip("/"))

    def aendere(self, pfad, text):
        """Gives a file new content (text + newline) in place, as a driver changes an attribute."""
        ziel = self.pfad(pfad)
        os.makedirs(os.path.dirname(ziel), exist_ok=True)
        daten = text if isinstance(text, bytes) else (str(text) + "\n").encode("utf-8")
        modus = None
        if os.path.exists(ziel) and not os.access(ziel, os.W_OK):
            modus = stat.S_IMODE(os.stat(ziel).st_mode)
            os.chmod(ziel, modus | 0o200)
        with open(ziel, "r+b" if os.path.exists(ziel) else "wb") as datei:
            datei.write(daten)
            datei.truncate()
        if modus is not None:
            os.chmod(ziel, modus)

    def entferne(self, pfad):
        _entfernen(self.pfad(pfad))

    def verknuepfe(self, pfad, ziel):
        """Creates or replaces a symlink."""
        _anlegen(self.wurzel, "l", pfad.lstrip("/"), ziel)

    def fehler(self, pfad, art, name):
        """Injects an error for reading or writing a file; name=None takes it away again."""
        datei = os.path.join(self.wurzel, "fake", "errno")
        pfad = "/" + pfad.lstrip("/")
        try:
            with open(datei, encoding="utf-8") as quelle:
                zeilen = quelle.read().splitlines()
        except OSError:
            zeilen = []
        zeilen = [z for z in zeilen if z.split()[:2] != [pfad, art]]
        if name:
            zeilen.append(f"{pfad} {art} {name}")
        with open(datei + ".neu", "w", encoding="utf-8") as ziel:
            ziel.write("".join(zeile + "\n" for zeile in zeilen))
        os.replace(datei + ".neu", datei)      # a new inode: the program notices the change at once

    def erwartet(self, teil) -> dict:
        with open(os.path.join(ordner_von(self.MASCHINE), f"expect_{teil}.json"), encoding="utf-8") as datei:
            return json.load(datei)

    # ------------------------------------------------------------ what the program did

    def schreibfolge(self) -> list:
        return schreibfolge(self.wurzel)

    def aktionen(self) -> list:
        return aktionen(self.wurzel)


def starte(maschine, *args, lang="en", env=None, variante=None, zeitlimit=120):
    """Runs 'python3 -m cpuinfo ARGS' on a fixture and returns (exit code, stdout, stderr).

    maschine is a fixture name, or the absolute path of a tree that was built already (then it is kept)."""
    eigene = not os.path.isabs(maschine)
    wurzel = baue(maschine, variante=variante) if eigene else maschine
    try:
        lauf = subprocess.run([sys.executable, "-m", "cpuinfo"] + [str(a) for a in args], cwd=REPO,
                              env=umgebung(wurzel, lang, env), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, timeout=zeitlimit)
    finally:
        if eigene:
            loesche(wurzel)
    return lauf.returncode, lauf.stdout.decode("utf-8", "replace"), lauf.stderr.decode("utf-8", "replace")
