"""--install, --rollback and --uninstall: everything they touch lies in the user's home directory."""
# i18n: done

from __future__ import annotations

import hashlib
import importlib.util
import os
import re
import shutil
import stat
import sys
import tempfile

from .. import config, dienstctl, host, i18n, lang, paths
from ..i18n import N_, _
from ..sysfs import ersetze_datei
from . import distro, gemein, rechte, setup
from .gemein import Abbruch, ERSATZNAME, NAME, STARTER_MARKE, VERSIONSORDNER, frage, option, vergleiche, zeige

DESKTOP = "cpuinfo.desktop"
RC_MARKE = "# added by cpuinfo"
FINGERABDRUCK = (b"--einrichten", b"def dienst")       # both occur in the hand-installed script of version 1
_VERSION = re.compile(rb"^__version__\s*=\s*[\"']([0-9A-Za-z.]{1,64})[\"']\s*$", re.M)


# ---------------------------------------------------------------- source

def quelle() -> tuple:
    """('zip', path of the archive) or ('dir', directory that holds __main__.py and cpuinfo/)."""
    archiv = gemein.archiv()
    if archiv:
        return "zip", archiv
    return "dir", os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__))))


def _dateien(art, pfad) -> list:
    """[(relative name, bytes)] of the program. Raises Abbruch for an archive with members we do not expect."""
    dateien = []
    if art == "zip":
        import zipfile
        try:
            with zipfile.ZipFile(pfad) as archiv:
                for eintrag in archiv.infolist():
                    name = eintrag.filename
                    teile = name.rstrip("/").split("/")
                    if (name.startswith("/") or "\\" in name or "\0" in name or any(t in ("", ".", "..") for t in teile)
                            or stat.S_ISLNK(eintrag.external_attr >> 16)):
                        raise Abbruch(_("This file is damaged: {file}. Download it again.", file=pfad))
                    if not name.endswith("/") and (name == "__main__.py" or teile[0] == "cpuinfo"):
                        dateien.append((name, archiv.read(eintrag)))
        except (zipfile.BadZipFile, EOFError, RuntimeError):
            raise Abbruch(_("This file is damaged: {file}. Download it again.", file=pfad)) from None
    else:
        orte = [os.path.join(pfad, "__main__.py")]
        for ordner, unterordner, namen in os.walk(os.path.join(pfad, "cpuinfo")):
            unterordner[:] = sorted(u for u in unterordner if u != "__pycache__")
            orte += [os.path.join(ordner, name) for name in sorted(namen) if not name.endswith(".pyc")]
        for ort in orte:
            with open(ort, "rb") as datei:
                dateien.append((os.path.relpath(ort, pfad), datei.read()))
    if not {"__main__.py", "cpuinfo/_version.py"} <= {name for name, _daten in dateien}:
        raise Abbruch(_("This file is damaged: {file}. Download it again.", file=pfad))
    return dateien


def _version_von(dateien) -> str:
    treffer = _VERSION.search(dict(dateien)["cpuinfo/_version.py"])
    version = treffer[1].decode("ascii") if treffer else ""
    if not VERSIONSORDNER.fullmatch(version):
        raise Abbruch(_("This is not a cpuinfo release: the version number is missing."))
    return version


def _pruefsumme(art, pfad) -> str:
    if art != "zip":
        return ""
    summe = hashlib.sha256()
    with open(pfad, "rb") as datei:
        for block in iter(lambda: datei.read(1 << 16), b""):
            summe.update(block)
    return summe.hexdigest()


def _interpreter() -> str:
    """The Python for the launcher, not resolved: /usr/bin/python3 survives an update of the distribution."""
    py = sys.executable or "python3"
    if distro.erkenne().id == "nixos":
        return "python3"
    venv = sys.prefix != sys.base_prefix
    if venv or os.path.isdir(os.path.join(sys.prefix, "conda-meta")):
        py = getattr(sys, "_base_executable", None) or py
        zeige(_("Note: this Python belongs to a virtual environment. cpuinfo will run with {python}; if that is ever "
                "removed, the python3 of the system is used.", python=py))
    return py


# ---------------------------------------------------------------- the files

def _anfuehren(text) -> str:
    """text inside double quotes of a shell script."""
    return '"' + re.sub(r'([\\"$`])', r"\\\1", text) + '"'


def starter_text(py) -> str:
    return (f"#!/bin/sh\n{STARTER_MARKE}\npy={_anfuehren(py) if '/' in py else py}\n"
            '[ -x "$py" ] || py=python3\n'
            f'exec "$py" {_anfuehren(os.path.join(paths.daten_dir(), "current"))} "$@"\n')


def desktop_text(starter) -> str:
    """The menu entry. It names both languages, whichever one is active now."""
    allgemein, beschreibung = N_("System Monitor"), N_("CPU, GPU, fan and AIO monitor for the terminal")
    deutsch = lang.lade("de")[0]
    return f"""{STARTER_MARKE}
[Desktop Entry]
Type=Application
Name=cpuinfo
GenericName={allgemein}
GenericName[de]={deutsch.get(allgemein, allgemein)}
Comment={beschreibung}
Comment[de]={deutsch.get(beschreibung, beschreibung)}
Exec={dienstctl._desktop_wort(starter)}
TryExec={starter.replace(chr(92), chr(92) * 2)}
Icon=utilities-system-monitor
Terminal=true
Categories=System;Monitor;ConsoleOnly;
Keywords=cpu;gpu;temperature;fan;sensors;htop;
"""


def _art(pfad) -> str:
    """What is at the place of the launcher: 'free', 'ours', 'legacy' (version 1) or 'foreign'."""
    if not os.path.lexists(pfad):
        return "free"
    if gemein.ist_starter(pfad):
        return "ours"
    try:
        if stat.S_ISREG(os.stat(pfad).st_mode):
            with open(pfad, "rb") as datei:
                inhalt = datei.read(1 << 20)
            if all(merkmal in inhalt for merkmal in FINGERABDRUCK):
                return "legacy"
    except OSError:
        pass
    return "foreign"


def _startername(manifest, opt) -> str:
    """Name of the launcher. A program of somebody else is never overwritten."""
    bisher = manifest["launcher"] or NAME
    if _art(os.path.join(paths.nutzer_bin(), bisher)) != "foreign":
        return bisher
    fremd = os.path.join(paths.nutzer_bin(), bisher)
    zeige(_("{file} belongs to another program (for example the Python package py-cpuinfo) and is not touched.",
            file=fremd))
    ziel = os.path.join(paths.nutzer_bin(), ERSATZNAME)
    if bisher == ERSATZNAME or _art(ziel) == "foreign":
        raise Abbruch(_("{file} is in the way as well. Rename or remove it and try again.", file=ziel))
    if not frage(_("Install the command as {name} instead?", name=ERSATZNAME), True, opt):
        raise Abbruch(_("Cancelled. Nothing was changed."))
    return ERSATZNAME


def _altes_skript_sichern(pfad) -> str:
    """Moves the script of version 1 to legacy/; returns its new path."""
    ordner = os.path.join(paths.daten_dir(), "legacy")
    os.makedirs(ordner, exist_ok=True)
    ziel = os.path.join(ordner, f"cpuinfo-{int(os.stat(pfad).st_mtime)}.py")
    if os.path.islink(pfad):            # a link into the user's own directory: keep what it points to
        shutil.copy2(pfad, ziel)
        os.unlink(pfad)
    else:
        shutil.move(pfad, ziel)
    return ziel


def _sperren():
    """The lock of all installer commands; released when the process ends or the descriptor is closed."""
    import fcntl
    os.makedirs(paths.daten_dir(), exist_ok=True)
    fd = os.open(os.path.join(paths.daten_dir(), ".lock"), os.O_RDWR | os.O_CREAT | os.O_CLOEXEC | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        os.close(fd)
        raise Abbruch(_("Another installation of cpuinfo is running. Wait until it has finished.")) from None
    except OSError:
        pass                            # a file system without locks
    return fd


def _auspacken(dateien, version) -> str:
    """Writes and compiles the program in a temporary directory next to its final place."""
    import compileall
    ziel = tempfile.mkdtemp(dir=paths.daten_dir(), prefix=".tmp-")
    try:
        for name, inhalt in dateien:
            pfad = os.path.join(ziel, name)
            os.makedirs(os.path.dirname(pfad), exist_ok=True)
            with open(pfad, "wb") as datei:
                datei.write(inhalt)
        os.chmod(ziel, 0o755)
        # ddir: tracebacks and the byte code name the final place, not the temporary one
        compileall.compile_dir(ziel, ddir=os.path.join(paths.daten_dir(), version), quiet=1)
    except BaseException:
        shutil.rmtree(ziel, ignore_errors=True)
        raise
    return ziel


def _umschalten(version) -> None:
    neu = os.path.join(paths.daten_dir(), "current.new")
    if os.path.lexists(neu):
        os.unlink(neu)
    os.symlink(version, neu)
    os.replace(neu, os.path.join(paths.daten_dir(), "current"))


def _einsetzen(tmp, version) -> None:
    """Puts the unpacked directory in its place and makes it the current version."""
    daten = paths.daten_dir()
    ziel, alt = os.path.join(daten, version), os.path.join(daten, f".old-{os.getpid()}")
    if os.path.lexists(ziel):
        os.rename(ziel, alt)
    try:
        os.rename(tmp, ziel)
        _umschalten(version)
    except OSError:
        shutil.rmtree(ziel, ignore_errors=True)
        if os.path.isdir(alt):
            os.rename(alt, ziel)
        raise
    shutil.rmtree(alt, ignore_errors=True)


def _aufraeumen(behalten) -> None:
    """Removes other versions and leftovers of interrupted installations; never anything else in the directory."""
    daten = paths.daten_dir()
    for name in os.listdir(daten):
        pfad = os.path.join(daten, name)
        veraltet = VERSIONSORDNER.fullmatch(name) and name not in behalten
        if (veraltet or name.startswith((".tmp-", ".old-"))) and os.path.isdir(pfad) and not os.path.islink(pfad):
            shutil.rmtree(pfad, ignore_errors=True)


# ---------------------------------------------------------------- PATH

def _im_pfad() -> bool:
    bin_dir = os.path.realpath(paths.nutzer_bin())
    return any(os.path.realpath(teil) == bin_dir for teil in os.environ.get("PATH", "").split(os.pathsep) if teil)


def _rc_datei() -> tuple:
    """(start-up file of the user's shell, line that puts nutzer_bin() in PATH); ('', line) for an unknown shell."""
    shell = os.path.basename(os.environ.get("SHELL", ""))
    zeile = f'export PATH="$HOME/.local/bin:$PATH"  {RC_MARKE}'
    if shell == "bash":
        return os.path.join(paths.heim(), ".bashrc"), zeile
    if shell == "zsh":
        ordner = os.environ.get("ZDOTDIR", "")
        return os.path.join(ordner if os.path.isabs(ordner) else paths.heim(), ".zshrc"), zeile
    if shell == "fish":
        return (os.path.join(os.path.dirname(paths.config_dir()), "fish", "config.fish"),
                f"fish_add_path -U ~/.local/bin  {RC_MARKE}")
    return "", 'export PATH="$HOME/.local/bin:$PATH"'


def _rc_zeilen(datei) -> list:
    """The file as a list of lines with their ends, [] when there is none."""
    try:
        with open(datei, "rb") as quelle_:
            return quelle_.read().splitlines(True)
    except FileNotFoundError:
        return []


def _pfad_eintragen(manifest, opt) -> bool:
    """Offers the PATH line. True: new terminals will find the launcher."""
    datei, zeile = _rc_datei()
    if datei:
        if any(z.strip() == zeile.encode() for z in _rc_zeilen(datei)):
            return True
        if frage(_("The directory {dir} is not in your PATH. Add a line to {file}, so that new terminals find the "
                   "command?", dir=paths.nutzer_bin(), file=datei), True, opt, ohne=False):
            neu = not os.path.exists(datei)
            try:
                vorher = _rc_zeilen(datei)
                os.makedirs(os.path.dirname(datei), exist_ok=True)
                with open(datei, "ab") as ziel:
                    ziel.write((b"\n" if vorher and not vorher[-1].endswith(b"\n") else b"") + zeile.encode() + b"\n")
            except OSError as problem:
                gemein.fehler(gemein.fehlertext(problem))
            else:
                manifest["rc_edits"].append({"file": datei, "line": zeile, "created": neu})
                return True
    zeige(_("Add this line to the start-up file of your shell, so that new terminals find the command:"))
    zeige("  " + zeile.partition("  " + RC_MARKE)[0])
    return False


def _rc_zuruecknehmen(manifest) -> list:
    """Removes exactly the recorded lines; returns the files changed."""
    geaendert = []
    for eintrag in manifest["rc_edits"]:
        datei, zeile = eintrag.get("file"), eintrag.get("line")
        if not (isinstance(datei, str) and isinstance(zeile, str) and os.path.isabs(datei) and zeile.endswith(RC_MARKE)):
            continue
        try:
            vorher = _rc_zeilen(datei)
            nachher = [z for z in vorher if z.strip() != zeile.encode()]
            if nachher == vorher:
                continue
            if not nachher and eintrag.get("created") is True:
                os.unlink(datei)
            else:
                with open(datei, "r+b") as ziel:        # in place: it may be a link into a dotfiles directory
                    ziel.write(b"".join(nachher))
                    ziel.truncate()
        except OSError as problem:
            gemein.fehler(gemein.fehlertext(problem))
            continue
        geaendert.append(datei)
        if "fish_add_path" in zeile:
            zeige(_("fish remembers the directory. To make it forget, run in fish: {line}",
                    line="set -U fish_user_paths (string match -v -- ~/.local/bin $fish_user_paths)"))
    return geaendert


def verdeckt(name, starter, eingetragen=False):
    """Path of another program that the shell finds under this name before our launcher, else None."""
    suche = os.environ.get("PATH", "")
    if eingetragen and not _im_pfad():
        suche = paths.nutzer_bin() + os.pathsep + suche
    gefunden = shutil.which(name, path=suche)
    if gefunden is None or os.path.realpath(gefunden) == os.path.realpath(starter):
        return None
    return gefunden


# ---------------------------------------------------------------- --install

def _ansage(alt, neu, opt) -> None:
    if gemein.root_konto():
        zeige(_("Installing for the root account."))
    if not alt:
        zeige(_("Installing {version}", version=neu))
    elif alt == neu or vergleiche(neu, alt) == 0:
        zeige()
        zeige("*** " + _("Already installed: {version}. This file is not newer; reinstalling the same version.",
                         version=neu))
        zeige()
    elif vergleiche(neu, alt) < 0 and not option(opt, "force"):
        raise Abbruch(_("Version {old} is installed, this file is the older version {new}. Use --force to install it "
                        "anyway.", old=alt, new=neu))
    else:
        zeige(_("Upgrading {old} → {new}", old=alt, new=neu))


def _trockenlauf(version, name, opt) -> None:
    daten, starter = paths.daten_dir(), os.path.join(paths.nutzer_bin(), name)
    zeige(_("This would be done (nothing is changed now):"))
    zeilen = [_("write {file}", file=f"{daten}/{version}/"), f"{daten}/current -> {version}"]
    if _art(starter) == "legacy":
        zeilen.append(_("move the old script {file} to {dir}", file=starter, dir=f"{daten}/legacy/"))
    zeilen.append(_("write {file}", file=starter))
    if not option(opt, "no_desktop"):
        zeilen.append(_("write {file}", file=os.path.join(paths.anwendungen_dir(), DESKTOP)))
    zeilen.append(_("write {file}", file=gemein.manifest_pfad()))
    zustand = dienstctl.zustand()
    cfg = config.laden()
    if not option(opt, "no_service"):
        if cfg.herkunft != "v2":
            zeilen.append(_("write {file}", file=paths.config_datei()))
        if zustand["installiert"] or zustand["aktiv"] or config.dienst_noetig(cfg):
            if dienstctl.systemd_nutzbar():
                zeilen += [_("write {file}", file=dienstctl.einheit_pfad()), "systemctl --user daemon-reload",
                           f"systemctl --user enable --now {dienstctl.EINHEIT}"]
            else:
                zeilen += [_("write {file}", file=dienstctl.autostart_pfad()), f"{starter} --service --supervised"]
    if not _im_pfad():
        datei, zeile = _rc_datei()
        if datei:
            zeilen.append(_("add to {file}: {line}", file=datei, line=zeile))
    for zeile in zeilen:
        zeige("  " + zeile)


def _desktop_schreiben(starter) -> str:
    """Writes the menu entry; '' when a file of somebody else has that name."""
    pfad = os.path.join(paths.anwendungen_dir(), DESKTOP)
    if os.path.lexists(pfad) and not gemein.ist_starter(pfad):
        zeige(_("{file} belongs to another program and is not touched.", file=pfad))
        return ""
    ersetze_datei(pfad, desktop_text(starter))
    return pfad


def _dienst_einrichten(vorher, manifest) -> None:
    """Migrates the settings, then writes the unit and starts the service where there is something to control."""
    cfg = config.laden()
    if cfg.beiseite:
        zeige(_("The settings file was damaged and has been set aside as {file}.", file=cfg.beiseite))
    if cfg.herkunft != "v2" and not cfg.nur_lesen:
        config.speichern(cfg)       # before the old unit disappears: it stands for the user's consent (B.3)
    if not (vorher["installiert"] or vorher["aktiv"] or config.dienst_noetig(cfg)):
        return
    gut, meldung = dienstctl.neustarten()
    for pfad in (dienstctl.einheit_pfad(), dienstctl.autostart_pfad()):
        if os.path.exists(pfad) and pfad not in manifest["files"]:
            manifest["files"].append(pfad)
    if gut:
        zeige(meldung)
    else:
        gemein.fehler(meldung)
        zeige(_("Start the service later with: {command} --service-ctl start", command=gemein.programm()))


def _zusammenfassung(manifest, starter, alt, art, pfad, opt) -> None:
    befehl = gemein.programm()
    zeige()
    zeige(_("cpuinfo {version} is installed: {file}", version=manifest["version"], file=starter))
    if importlib.util.find_spec("_curses") is None:
        if distro.erkenne().paket == "zypper":
            zeige(_("The Python module curses is missing, the live view needs it. Install it as root with: {line}",
                    line="zypper install python3-curses"))
        else:
            zeige(_("The Python module curses is missing, the live view needs it. Install the curses package for Python "
                    "of your distribution."))
    try:
        cfg = config.laden()
        entwurf = setup.plan(cfg, setup.suche(cfg), setup._strom(), distro.erkenne())
        texte = setup.freischaltbar(entwurf)
    except Exception as problem:        # noqa: a hint must never spoil an installation that has succeeded
        gemein.fehler(f"{type(problem).__name__}: {problem}")
        texte = []
    if texte and not gemein.container():
        zeige(_("Optional: {command} --setup unlocks on this machine:", command=befehl))
        for text in texte:
            zeige("  - " + text)
    if alt:
        zeige(_("Get later versions with: {command} --update", command=starter))
        if manifest["previous"]:
            zeige(_("Previous version kept; undo with: {command} --rollback", command=befehl))
    if (art == "zip" and pfad.endswith(".pyz") and os.environ.get("CPUINFO_UPDATE") != "1" and gemein.terminal()
            and frage(_("The downloaded file is no longer needed. Delete {file}?", file=pfad), False, opt, ja=False)):
        try:
            os.unlink(pfad)
        except OSError as problem:
            gemein.fehler(gemein.fehlertext(problem))
    zeige(_("Open a new terminal, or run it now with: {launcher}", launcher=starter))


@gemein.befehl
def installieren(opt=None) -> int:
    """--install"""
    if gemein.container():
        zeige(gemein.container_text())
        if not frage(_("Install inside this container anyway?"), False, opt):
            return 1
    manifest = gemein.lies_manifest()
    alt = manifest["version"]
    art, pfad = quelle()
    dateien = _dateien(art, pfad)
    version = _version_von(dateien)
    _ansage(alt, version, opt)
    name = _startername(manifest, opt)
    if option(opt, "dry_run"):
        _trockenlauf(version, name, opt)
        return 0
    sperre = _sperren()
    try:
        starter = os.path.join(paths.nutzer_bin(), name)
        tmp = _auspacken(dateien, version)
        vorher, gestoppt = dienstctl.zustand(), False
        try:
            if not option(opt, "no_service") and dienstctl.dienst_pid() is not None:
                gestoppt = True
                gut, meldung = dienstctl.stoppen()      # gives the fans back
                if not gut:
                    raise Abbruch(meldung)
            _einsetzen(tmp, version)
        except BaseException:
            shutil.rmtree(tmp, ignore_errors=True)
            if gestoppt:
                dienstctl.starten()
            raise
        if _art(starter) == "legacy":
            manifest["legacy_script"] = _altes_skript_sichern(starter)
            zeige(_("The old script was moved to {file}.", file=manifest["legacy_script"]))
        manifest.update(version=version, python=_interpreter(), launcher=name, time=int(host.uhrzeit()),
                        pyz_sha256=_pruefsumme(art, pfad))
        if alt and alt != version:
            manifest["previous"] = alt
        if not os.path.isdir(os.path.join(paths.daten_dir(), manifest["previous"] or "-")):
            manifest["previous"] = ""
        ersetze_datei(starter, starter_text(manifest["python"]), modus=0o755)
        erzeugt = [starter]
        if not option(opt, "no_desktop"):
            erzeugt.append(_desktop_schreiben(starter))
        manifest["files"] += [p for p in erzeugt if p and p not in manifest["files"]]
        gemein.schreibe_manifest(manifest)
        if not option(opt, "no_service"):
            _dienst_einrichten(vorher, manifest)
        elif vorher["alt"]:
            zeige(_("run cpuinfo --install to update the service"))
        _aufraeumen((version, manifest["previous"]))
        eingetragen = _im_pfad() or _pfad_eintragen(manifest, opt)
        gemein.schreibe_manifest(manifest)
        fremd = verdeckt(name, starter, eingetragen)
        if fremd:
            zeige()
            zeige("*** " + _("Typing {name} starts another program: {other}. Start this one with its full path: "
                             "{launcher}", name=name, other=fremd, launcher=starter))
        _zusammenfassung(manifest, starter, alt if alt != version else "", art, pfad, opt)
    finally:
        os.close(sperre)
    return 0


# ---------------------------------------------------------------- --rollback

def _luefter_zurueck(opt) -> None:
    """Stops the service and gives the fans back; without that nothing is removed or switched."""
    gut, meldung = dienstctl.stoppen()
    if not gut and not option(opt, "force"):
        raise Abbruch(meldung)
    offen = gemein.luefter_freigeben()
    if offen and not option(opt, "force"):
        raise Abbruch(_("These fans could not be returned to automatic control: {list}. Restart the computer, that "
                        "resets them, and try again (--force ignores this).", list=", ".join(offen)))


def _alte_einheit_zurueck() -> None:
    """Restores the unit of version 1 from legacy/ and starts it."""
    sicherung = os.path.join(paths.daten_dir(), "legacy", dienstctl.EINHEIT)
    try:
        with open(sicherung, "rb") as datei:
            inhalt = datei.read()
    except OSError:                     # there was none: the unit of the newer version must not stay behind
        if os.path.exists(dienstctl.einheit_pfad()):
            os.unlink(dienstctl.einheit_pfad())
            dienstctl._systemctl("daemon-reload")
        return
    ersetze_datei(dienstctl.einheit_pfad(), inhalt)
    dienstctl._systemctl("daemon-reload")
    code, _aus, fehler = dienstctl._systemctl("enable", "--now", dienstctl.EINHEIT)
    if code != 0:
        gemein.fehler(_("The service of the old version did not start: {detail}", detail=fehler))


@gemein.befehl
def zurueckrollen(opt=None) -> int:
    """--rollback"""
    import subprocess
    manifest = gemein.lies_manifest()
    alt, neu = manifest["version"], manifest["previous"]
    skript = manifest["legacy_script"]
    if neu and not os.path.isdir(os.path.join(paths.daten_dir(), neu)):
        neu = ""
    if not alt or not (neu or skript and os.path.isfile(skript)):
        raise Abbruch(_("There is no earlier version to go back to."))
    ziel = neu or _("the old script")
    zeige(_("Going back: {old} → {new}", old=alt, new=ziel))
    if option(opt, "dry_run"):
        return 0
    if not frage(_("Continue?"), True, opt):
        return 1
    sperre = _sperren()
    try:
        vorher = dienstctl.zustand()
        _luefter_zurueck(opt)
        starter = os.path.join(paths.nutzer_bin(), manifest["launcher"] or NAME)
        if neu:
            _umschalten(neu)
            manifest.update(version=neu, previous=alt, pyz_sha256="", time=int(host.uhrzeit()))
            gemein.schreibe_manifest(manifest)
            if vorher["installiert"] or vorher["aktiv"]:
                # the version that is installed now writes the unit it understands
                code = host.starte([starter, "--service-ctl", "start"], stdin=subprocess.DEVNULL).returncode
                if code != 0:
                    gemein.fehler(_("The service did not start. See: {command} --doctor", command=gemein.programm()))
        else:
            os.unlink(starter)
            shutil.move(skript, os.path.join(paths.nutzer_bin(), NAME))
            os.chmod(os.path.join(paths.nutzer_bin(), NAME), 0o755)
            manifest.update(version="", previous="", launcher="", legacy_script="")
            gemein.schreibe_manifest(manifest)
            _alte_einheit_zurueck()
    finally:
        os.close(sperre)
    zeige(_("Now installed: {version}", version=ziel))
    return 0


# ---------------------------------------------------------------- --uninstall

def _eigene_dateien(manifest) -> list:
    """The recorded files that are really ours: in the directories we write to, with our mark or our names."""
    dienst = {dienstctl.einheit_pfad(), dienstctl.autostart_pfad()}
    ordner = {paths.nutzer_bin(), paths.anwendungen_dir()}
    kandidaten = set(manifest["files"]) | dienst
    return sorted(p for p in kandidaten if os.path.lexists(p)
                  and (p in dienst or os.path.dirname(p) in ordner and gemein.ist_starter(p)))


def _loesche(pfad, entfernt) -> None:
    if not os.path.lexists(pfad):
        return
    try:
        if os.path.isdir(pfad) and not os.path.islink(pfad):
            shutil.rmtree(pfad)
        else:
            os.unlink(pfad)
    except OSError as problem:
        gemein.fehler(gemein.fehlertext(problem))
    else:
        entfernt.append(pfad)


def _zustand_loeschen(entfernt) -> None:
    ordner = paths.fest_dir()
    if os.path.basename(ordner).startswith("cpuinfo"):
        _loesche(ordner, entfernt)
        return
    for datei in (paths.fan_state_datei(), paths.dienst_sperre()):      # $CPUINFO_STATE_DIR: may hold other things
        _loesche(datei, entfernt)


def _systemreste(opt) -> bool:
    """Offers the root script that takes back what --setup did. True: nothing is left."""
    if not setup.aufzuraeumen():
        return True
    text = setup.aufraeum_skript()
    zeige()
    zeige(_("--setup has changed files below /etc. This script removes them again and has to run as root:"))
    zeige()
    zeige(text)
    if paths.FAKE or option(opt, "dry_run"):
        return False
    if frage(_("Run this script as root?"), False, opt):
        ergebnis = rechte.ausfuehren(text, opt)
        if ergebnis == "done":
            return True
        if ergebnis == "failed":
            gemein.fehler(_("The cleanup stopped with an error, see the messages above."))
    zeige(_("The access rights and sensor modules of --setup remain. To remove them, run this as root: {line}",
            line=rechte.anleitung(text, "cleanup.sh", bleibt=False)))
    return False


@gemein.befehl
def deinstallieren(opt=None) -> int:
    """--uninstall [--purge]"""
    # What the later steps need is loaded before anything is deleted, our own modules too: their files are gone then.
    import subprocess       # noqa: F401
    from .deps import ENTFERNEN
    i18n.uebersetze("")
    manifest = gemein.lies_manifest()
    daten = paths.daten_dir()
    if not manifest["version"] and not os.path.isdir(daten):
        raise Abbruch(_("cpuinfo is not installed."))
    ganz = option(opt, "purge")
    einstellungen = [p for p in (paths.config_dir(), paths.config_alt()) if os.path.lexists(p)]
    dateien = _eigene_dateien(manifest)
    laufzeit = [paths.config_datei() + ".lock", paths.cache_dir(), paths.laufzeit_dir(), paths.verlauf_datei(),
                paths.verlauf_datei()[:-len("-v2.json")] + ".lock", paths.verlauf_alt()]
    zeige(_("This removes cpuinfo:"))
    for pfad in dateien + [daten] + (einstellungen if ganz else []):
        zeige("  " + pfad)
    if option(opt, "dry_run"):
        _systemreste(opt)
        return 0
    if not gemein.terminal() and not option(opt, "yes"):
        zeige(_("Nothing was changed: nobody can answer here. Use --yes to confirm."))
        return 2
    if not frage(_("Remove cpuinfo?"), False, opt):
        raise Abbruch(_("Cancelled. Nothing was changed."))
    entfernt, skript = [], manifest["legacy_script"]
    sperre = _sperren()
    try:
        _luefter_zurueck(opt)
        for pfad in dateien:
            _loesche(pfad, entfernt)
        if dienstctl.systemd_nutzbar():
            dienstctl._systemctl("daemon-reload")
            dienstctl._systemctl("reset-failed", dienstctl.EINHEIT)
        _rc_zuruecknehmen(manifest)
        alter_ort = os.path.join(paths.nutzer_bin(), NAME)
        if (skript and os.path.isfile(skript) and not os.path.lexists(alter_ort)
                and frage(_("Put the old script back to {file}? Otherwise it is deleted.", file=alter_ort), False, opt,
                          ja=False)):
            shutil.move(skript, alter_ort)
        for pfad in [daten] + laufzeit:
            _loesche(pfad, entfernt)
        _zustand_loeschen(entfernt)
        if ganz:
            for pfad in einstellungen:
                _loesche(pfad, entfernt)
    finally:
        os.close(sperre)
    zeige()
    zeige(_("Removed:"))
    for pfad in entfernt:
        zeige("  " + pfad)
    _systemreste(opt)
    uebrig = [] if ganz else [p for p in einstellungen if os.path.lexists(p)]
    if uebrig:
        zeige(_("Your settings were kept: {files}", files=", ".join(uebrig)))
    if manifest["packages"]:
        entferner = ENTFERNEN.get(distro.erkenne().paket or "", "")
        zeige(_("These packages were installed for cpuinfo and remain: {packages}. To remove them, run as root: {line}",
                packages=" ".join(manifest["packages"]), line=f"{entferner} {' '.join(manifest['packages'])}".strip()))
    zeige(_("cpuinfo has been removed."))
    return 0
