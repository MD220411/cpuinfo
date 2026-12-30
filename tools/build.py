#!/usr/bin/env python3
"""Builds the release archive dist/cpuinfo-<version>.pyz from src/; same inputs, same bytes."""

from __future__ import annotations

import argparse
import datetime
import hashlib
import io
import os
import re
import subprocess
import sys
import zipfile

WURZEL = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KOPF = b"#!/usr/bin/env python3\n"
ZEITSTEMPEL = (1980, 1, 1, 0, 0, 0)     # the earliest date a zip entry can carry
VERSIONSDATEI = "cpuinfo/_version.py"
PFLICHT = ("__main__.py", "cpuinfo/__init__.py", "cpuinfo/__main__.py", "cpuinfo/cli.py", VERSIONSDATEI)

VERSION_MUSTER = re.compile(r"^\d+(\.\d+){1,3}([.-]?[A-Za-z0-9]+)*$")
REPO_ZEILE = re.compile(r'^REPO = "([^"\\]*)"[ \t]*$', re.M)
REPO_MUSTER = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
COMMIT_MUSTER = re.compile(r"^[0-9a-f]{4,40}$")
DATUM_MUSTER = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class Baufehler(Exception):
    """The build cannot produce a correct archive; the message says why."""


def lies_version(wurzel: str = WURZEL) -> str:
    """Content of VERSION, the single source of the version number."""
    try:
        with open(os.path.join(wurzel, "VERSION"), encoding="utf-8") as datei:
            version = datei.read().strip()
    except (OSError, UnicodeDecodeError) as fehler:
        raise Baufehler(f"cannot read VERSION: {fehler}")
    if not VERSION_MUSTER.match(version):
        raise Baufehler(f"VERSION holds {version!r}, expected something like 2.0.0")
    return version


def commit(wurzel: str = WURZEL) -> str:
    """Short hash of HEAD, or 'unknown' without git, without a repository or without a commit."""
    if not os.path.exists(os.path.join(wurzel, ".git")):
        return "unknown"    # never report the commit of a repository further up
    try:
        lauf = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=wurzel, stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return "unknown"
    text = lauf.stdout.decode("ascii", "replace").strip()
    return text if lauf.returncode == 0 and COMMIT_MUSTER.match(text) else "unknown"


def baudatum(umgebung=None) -> str:
    """UTC date of SOURCE_DATE_EPOCH if set, else of today, as YYYY-MM-DD."""
    umgebung = os.environ if umgebung is None else umgebung
    roh = umgebung.get("SOURCE_DATE_EPOCH", "").strip()
    if not roh:
        return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d")
    try:
        return datetime.datetime.fromtimestamp(int(roh), datetime.timezone.utc).strftime("%Y-%m-%d")
    except (ValueError, OverflowError, OSError):
        raise Baufehler(f"SOURCE_DATE_EPOCH holds {roh!r}, expected seconds since 1970")


def versionsdatei(vorlage: str, version: str, datum: str, kennung: str) -> str:
    """The repo's _version.py with the three build values replaced; the REPO line stays as it is."""
    treffer = REPO_ZEILE.findall(vorlage)
    if len(treffer) != 1:
        raise Baufehler(f'src/{VERSIONSDATEI} needs exactly one line REPO = "owner/name" (found {len(treffer)})')
    if not REPO_MUSTER.match(treffer[0]):
        raise Baufehler(f"src/{VERSIONSDATEI}: REPO is {treffer[0]!r}, expected owner/name")
    text = vorlage
    for name, wert in (("__version__", version), ("BUILD_DATE", datum), ("COMMIT", kennung)):
        zeile = re.compile(r"^%s = .*$" % re.escape(name), re.M)
        if len(zeile.findall(text)) != 1:
            raise Baufehler(f"src/{VERSIONSDATEI} needs exactly one line that assigns {name}")
        text = zeile.sub(lambda _: f'{name} = "{wert}"', text)
    return text


def sammle(quelle: str) -> dict:
    """Archive name -> bytes of every file below src/, without byte code and hidden files."""
    dateien = {}
    for ordner, unterordner, namen in os.walk(quelle):
        unterordner[:] = sorted(u for u in unterordner if u != "__pycache__" and not u.startswith("."))
        for name in sorted(namen):
            if name.startswith(".") or name.endswith((".pyc", ".pyo", "~")):
                continue
            pfad = os.path.join(ordner, name)
            if not os.path.isfile(pfad):
                continue
            with open(pfad, "rb") as datei:
                dateien[os.path.relpath(pfad, quelle).replace(os.sep, "/")] = datei.read()
    return dateien


def stufe(wurzel: str, version: str, datum: str, kennung: str) -> dict:
    """What goes into the archive: src/ as it is, with the version file of this build. The repo is not touched."""
    quelle = os.path.join(wurzel, "src")
    try:
        dateien = sammle(quelle)
    except OSError as fehler:
        raise Baufehler(f"cannot read {quelle}: {fehler}")
    fehlend = [name for name in PFLICHT if name not in dateien]
    if fehlend:
        raise Baufehler(f"missing below {quelle}: {', '.join(fehlend)}")
    for name in sorted(dateien):
        if not name.endswith(".py"):
            continue
        if b"\r" in dateien[name]:
            raise Baufehler(f"src/{name}: CR line endings (files must use LF, or the archive differs per checkout)")
        try:
            compile(dateien[name], name, "exec", dont_inherit=True)
        except (SyntaxError, ValueError) as fehler:
            raise Baufehler(f"src/{name} does not compile: {fehler}")
    try:
        vorlage = dateien[VERSIONSDATEI].decode("utf-8")
    except UnicodeDecodeError as fehler:
        raise Baufehler(f"src/{VERSIONSDATEI}: {fehler}")
    dateien[VERSIONSDATEI] = versionsdatei(vorlage, version, datum, kennung).encode("utf-8")
    return dateien


def archiv(dateien: dict) -> bytes:
    """Shebang line plus a zip whose bytes depend on names and contents only."""
    puffer = io.BytesIO()
    puffer.write(KOPF)
    with zipfile.ZipFile(puffer, "w", zipfile.ZIP_DEFLATED) as zip_datei:
        for name in sorted(dateien):
            eintrag = zipfile.ZipInfo(name, ZEITSTEMPEL)
            eintrag.compress_type = zipfile.ZIP_DEFLATED
            eintrag.create_system = 3                   # Unix, whatever system builds
            eintrag.external_attr = 0o100644 << 16      # regular file, mode 0644
            zip_datei.writestr(eintrag, dateien[name], zipfile.ZIP_DEFLATED, 9)
    return puffer.getvalue()


def baue(aus=None, wurzel: str = WURZEL, umgebung=None) -> tuple:
    """Writes the archive and returns (path, size in bytes, SHA256). Raises Baufehler."""
    version = lies_version(wurzel)
    daten = archiv(stufe(wurzel, version, baudatum(umgebung), commit(wurzel)))
    ziel = os.path.abspath(aus or os.path.join(wurzel, "dist", f"cpuinfo-{version}.pyz"))
    vorlaeufig = f"{ziel}.tmp{os.getpid()}"
    try:
        os.makedirs(os.path.dirname(ziel), exist_ok=True)
        try:
            with open(vorlaeufig, "wb") as datei:
                datei.write(daten)
            os.chmod(vorlaeufig, 0o755)
            os.replace(vorlaeufig, ziel)
        finally:
            if os.path.exists(vorlaeufig):
                os.unlink(vorlaeufig)
    except OSError as fehler:
        raise Baufehler(f"cannot write {ziel}: {fehler}")
    return ziel, len(daten), hashlib.sha256(daten).hexdigest()


def main(argumente=None) -> int:
    parser = argparse.ArgumentParser(prog="build.py", description="Build the cpuinfo release archive (a zipapp).")
    parser.add_argument("--out", metavar="FILE", help="where to write it (default: dist/cpuinfo-<version>.pyz)")
    optionen = parser.parse_args(argumente)
    try:
        ziel, groesse, summe = baue(optionen.out)
    except Baufehler as fehler:
        print(f"build.py: {fehler}", file=sys.stderr)
        return 1
    print(f"{ziel}\n{groesse} bytes\nsha256 {summe}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
