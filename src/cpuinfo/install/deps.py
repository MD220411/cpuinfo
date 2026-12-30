"""Optional packages (liquidctl, Pillow) for the cooler's display: distribution package or a private venv."""
# i18n: done

from __future__ import annotations

import glob
import json
import os
import re
import shutil
import sys

from .. import config, dienstctl, host, paths
from ..i18n import _
from ..sysfs import lies
from . import distro, gemein, rechte
from .gemein import frage, option, zeige

LIQUIDCTL = "1.16.0"            # newest version for the private venv: the display drivers were checked up to it
MINDESTENS = (1, 14)            # for devices without an entry in lcd.MODELLE

# package manager -> (liquidctl, Pillow, venv module; None: always there), install command, version query
PAKETE = {
    "apt": (("liquidctl", "python3-pil", "python3-venv"), "apt-get install -y --no-install-recommends",
            ["apt-cache", "policy"], r"Candidate:\s*(\S+)"),
    "dnf": (("liquidctl", "python3-pillow", None), "dnf install -y", ["dnf", "info"], r"(?m)^Version\s*:\s*(\S+)"),
    "pacman": (("liquidctl", "python-pillow", None), "pacman -S --needed --noconfirm", ["pacman", "-Si"],
               r"(?m)^Version\s*:\s*(\S+)"),
    "zypper": (("liquidctl", "python3-Pillow", None), "zypper --non-interactive install",
               ["zypper", "--non-interactive", "info"], r"(?m)^Version\s*:\s*(\S+)"),
    "apk": (("liquidctl", "py3-pillow", None), "apk add", ["apk", "policy"], r"(?m)^\s+(\d\S*?):?\s*$"),
    "xbps": (("liquidctl", "python3-Pillow", None), "xbps-install -y", ["xbps-query", "-R"],
             r"(?m)^pkgver:\s*liquidctl-(\S+)"),
}
ENTFERNEN = {"apt": "apt-get remove", "dnf": "dnf remove", "pacman": "pacman -R", "zypper": "zypper remove",
             "apk": "apk del", "xbps": "xbps-remove"}

# Runs in a process of its own: a package that is broken in a bad way cannot take us down, and this process
# keeps its modules. argv[1]: site-packages of the venv, which the service puts first as well.
PROBE = """\
import importlib, json, sys
sys.path[:] = ([sys.argv[1]] if sys.argv[1] else []) + [p for p in sys.path if p]
ergebnis = {}
for name, teil in (("liquidctl", "liquidctl.driver"), ("PIL", "PIL.Image")):
    try:
        paket = importlib.import_module(name)
        importlib.import_module(teil)
        ergebnis[name] = ["ok", str(getattr(paket, "__version__", "")), str(getattr(paket, "__file__", ""))]
    except ModuleNotFoundError as fehler:
        ergebnis[name] = ["missing" if fehler.name == name else "broken", "", str(fehler)]
    except Exception as fehler:
        ergebnis[name] = ["broken", "", "%s: %s" % (type(fehler).__name__, fehler)]
print(json.dumps(ergebnis))
"""


# ---------------------------------------------------------------- what is there

def venv_pfad() -> str:
    return os.path.join(paths.daten_dir(), "venv")


def _pakete_ordner() -> str:
    """site-packages of the private venv, '' without one."""
    gefunden = sorted(glob.glob(os.path.join(glob.escape(venv_pfad()), "lib", "python3.*", "site-packages")))
    return gefunden[0] if gefunden else ""


def venv_zustand() -> str:
    """'none', 'ok', or 'stale': made for another Python version than the one that runs now."""
    if not _pakete_ordner():
        return "none"
    for zeile in (lies(os.path.join(venv_pfad(), "pyvenv.cfg")) or "").splitlines():
        name, _trenner, wert = zeile.partition("=")
        if name.strip() in ("version", "version_info"):
            return "ok" if wert.strip().split(".")[:2] == [str(n) for n in sys.version_info[:2]] else "stale"
    return "ok"


def stand() -> dict:
    """{'liquidctl': (state, version, file or reason), 'PIL': …, 'venv': venv_zustand()}; state 'ok', 'missing',
    'broken', or 'unknown' when the test gave no answer. Looks where the service looks: in the private venv first."""
    import subprocess
    venv = venv_zustand()
    ergebnis = {"liquidctl": ("unknown", "", ""), "PIL": ("unknown", "", ""), "venv": venv}
    argv = [sys.executable or "python3", "-c", PROBE, _pakete_ordner() if venv == "ok" else ""]
    try:
        lauf = host.starte(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                           timeout=60, cwd="/")
        gelesen = json.loads(lauf.stdout.decode("utf-8", "replace").strip().splitlines()[-1])
        for name in ("liquidctl", "PIL"):
            zustand, version, datei = gelesen[name]
            ergebnis[name] = (str(zustand), str(version), str(datei))
    except (OSError, subprocess.SubprocessError, ValueError, LookupError, TypeError):
        pass
    return ergebnis


def noetig(kuehlung):
    """The lowest liquidctl version that serves every device here that needs it, None when no device does."""
    from ..cooling import lcd
    grenzen = []
    for geraet in kuehlung.geraete:
        if geraet.lcd:
            zeile = lcd.MODELLE.get(geraet.lcd[2])
            grenzen.append(zeile.ab if zeile else MINDESTENS)
        elif geraet.backend == "liquidctl":
            treffer = re.search(r"@usb-1e71:([0-9a-f]{4})", geraet.id or "")
            zeile = lcd.MODELLE.get(int(treffer[1], 16)) if treffer else None
            grenzen.append(zeile.ab if zeile else MINDESTENS)
    return max(grenzen) if grenzen else None


def _neu_genug(version, ab) -> bool:
    return gemein.versions_tupel(version)[:len(ab)] >= tuple(ab)


def _fehlt(gefunden, ab) -> list:
    """Indexes into the package names: 0 liquidctl (missing, broken or too old), 1 Pillow."""
    zustand, version, _datei = gefunden["liquidctl"]
    fehlt = [] if zustand == "ok" and _neu_genug(version, ab) else [0]
    return fehlt + ([] if gefunden["PIL"][0] == "ok" else [1])


# ---------------------------------------------------------------- package of the distribution

def kandidat(paket) -> str:
    """Version of liquidctl that the package manager would install, '' when it has none or cannot tell."""
    import subprocess
    _namen, _befehl, abfrage, muster = PAKETE[paket]
    try:
        lauf = host.starte(abfrage + ["liquidctl"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                           stderr=subprocess.DEVNULL, timeout=120, env=dict(os.environ, LC_ALL="C"))
    except (OSError, subprocess.SubprocessError):
        return ""
    treffer = re.search(muster, lauf.stdout.decode("utf-8", "replace"))
    version = re.sub(r"^\d+:", "", treffer[1]) if treffer else ""       # without the epoch
    zahlen = re.match(r"\d+(\.\d+)*", version)
    return zahlen[0] if zahlen else ""


def _distro_paket(system, fehlt, ab, opt) -> bool:
    if system.fest or system.paket not in PAKETE:
        return False
    if 0 in fehlt:
        version = kandidat(system.paket)
        if not version or not _neu_genug(version, ab):
            zeige(_("Your distribution offers {found}, needed is liquidctl {needed} or newer.",
                    found=f"liquidctl {version}" if version else _("no liquidctl package"),
                    needed=".".join(map(str, ab))))
            return False
    namen, befehl, _abfrage, _muster = PAKETE[system.paket]
    pakete = [namen[i] for i in fehlt]
    zeile = f"{befehl} {' '.join(pakete)}"
    if not frage(_("Install these packages of your distribution: {packages}?", packages=" ".join(pakete)), True, opt,
                 ohne=False):
        return False
    # Messages of the package manager go to stderr and are therefore seen while it works.
    ergebnis = rechte.ausfuehren(rechte.skript("cpuinfo: packages of the distribution", f"{zeile} >&2\n"), opt)
    if ergebnis != "done":
        if ergebnis == "manual":
            zeige(_("Run this as root: {line}", line=zeile))
        return False
    manifest = gemein.lies_manifest()
    manifest["packages"] = manifest["packages"] + [p for p in pakete if p not in manifest["packages"]]
    if manifest["version"]:
        gemein.schreibe_manifest(manifest)
    return True


# ---------------------------------------------------------------- private venv

def _python() -> str:
    """The interpreter of the service: the one the launcher uses."""
    aufgezeichnet = gemein.lies_manifest()["python"]
    if aufgezeichnet and os.access(aufgezeichnet, os.X_OK):
        return aufgezeichnet
    return sys.executable or "python3"


def _venv_bauen(system, opt, ab=MINDESTENS) -> bool:
    """A range instead of one version: liquidctl 1.16 needs Python 3.10, 1.15 needs 3.9; pip takes what fits."""
    import subprocess
    ziel, py = venv_pfad(), _python()
    if not frage(_("Install liquidctl and Pillow only for cpuinfo, into {dir}? They are downloaded from pypi.org.",
                   dir=ziel), True, opt, ohne=False):
        return False
    try:
        code = host.starte([py, "-c", "import ensurepip, venv"], stderr=subprocess.DEVNULL).returncode
    except OSError:
        code = 1
    if code != 0:
        name = PAKETE[system.paket][0][2] if system.paket in PAKETE else None
        if name:
            gemein.fehler(_("Python's venv module is missing. Install it as root with: {line} Then run: {command} "
                            "--install-deps", line=f"{PAKETE[system.paket][1]} {name}", command=gemein.programm()))
        else:
            gemein.fehler(_("Python's venv module is missing. Install it with your package manager, then run: "
                            "{command} --install-deps", command=gemein.programm()))
        return False
    os.makedirs(os.path.dirname(ziel), exist_ok=True)
    schritte = ([py, "-m", "venv", "--clear", "--system-site-packages", ziel],
                [os.path.join(ziel, "bin", "python"), "-m", "pip", "install", "--disable-pip-version-check",
                 "--no-input", f"liquidctl>={'.'.join(map(str, ab))},<={LIQUIDCTL}", "pillow"])
    fertig = False
    try:
        for argv in schritte:
            zeige("  " + " ".join(argv))
            if host.starte(argv).returncode != 0:
                gemein.fehler(_("This step failed, see the messages above. Without it only the cooler's display does "
                                "not work. Try again with: {command} --install-deps", command=gemein.programm()))
                return False
        fertig = True
        return True
    finally:
        if not fertig:          # half a venv would only hide packages of the system
            shutil.rmtree(ziel, ignore_errors=True)


# ---------------------------------------------------------------- the command

@gemein.befehl
def installieren(opt=None, kuehlung=None) -> int:
    """--install-deps; --setup calls it as well"""
    if kuehlung is None:
        from ..cooling import modell
        kuehlung = modell.finde(config.laden(), mit_liquidctl=True)
    ab = noetig(kuehlung)
    if ab is None:
        if not option(opt, "force"):
            zeige(_("No device here needs additional packages."))
            return 0
        ab = MINDESTENS
    gefunden = stand()
    fehlt = _fehlt(gefunden, ab)
    if not fehlt and gefunden["venv"] != "stale":
        zeige(_("liquidctl {version} and Pillow are installed.", version=gefunden["liquidctl"][1]))
        return 0
    zeige(_("The cooler needs the additional Python packages liquidctl ({needed} or newer) and Pillow.",
            needed=".".join(map(str, ab))))
    system = distro.erkenne()
    if option(opt, "dry_run") or paths.FAKE:
        zeige(_("They would be installed as packages of the distribution or into {dir}.", dir=venv_pfad()))
        return 0
    if gefunden["venv"] != "stale" and _distro_paket(system, fehlt, ab, opt):
        fehlt = _fehlt(stand(), ab)
    if fehlt or gefunden["venv"] == "stale":
        if not _venv_bauen(system, opt, ab):
            zeige(_("Skipped. You can do this later with: {command} --install-deps", command=gemein.programm()))
            return 1
        fehlt = _fehlt(stand(), ab)
    if fehlt:
        gemein.fehler(_("The packages were installed but do not work. {command} --doctor shows the reason.",
                        command=gemein.programm()))
        return 1
    zeige(_("The additional packages are ready."))
    if dienstctl.dienst_pid() is not None:
        gut, meldung = dienstctl.neustarten()       # it remembers for minutes that they were missing
        if not gut:
            gemein.fehler(meldung)
    return 0
