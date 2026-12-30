"""Path roots (redirectable for tests) and the per-user file locations."""

from __future__ import annotations

import os
import stat
import sys


def _wurzel(text):
    text = (text or "").rstrip("/")
    return os.path.abspath(text) if text else ""


def _unter_sudo():
    return os.geteuid() == 0 and any(os.environ.get(n) for n in ("SUDO_UID", "PKEXEC_UID", "DOAS_USER"))


ROOT = _wurzel(os.environ.get("CPUINFO_ROOT"))      # "" = the real system
SYS, PROC, ETC, USR, DEV, RUN = (ROOT + ordner for ordner in ("/sys", "/proc", "/etc", "/usr", "/dev", "/run"))
FAKE = bool(ROOT)
NUR_LESEN = _unter_sudo()       # started through sudo/pkexec/doas: no file is created or written

_rueckrufe = []


def setze_wurzel(root: str) -> None:
    """Points every root at another tree ("" = the real system) and resets all registered caches."""
    global ROOT, SYS, PROC, ETC, USR, DEV, RUN, FAKE
    ROOT = _wurzel(root)
    SYS, PROC, ETC, USR, DEV, RUN = (ROOT + ordner for ordner in ("/sys", "/proc", "/etc", "/usr", "/dev", "/run"))
    FAKE = bool(ROOT)
    for funktion in list(_rueckrufe):
        funktion()


def bei_wechsel(funktion) -> None:
    """Registers a cache-reset callback; setze_wurzel calls them in registration order."""
    if funktion not in _rueckrufe:
        _rueckrufe.append(funktion)


def echt(pfad: str) -> str:
    """The path as it is called on a real system (ROOT stripped): for display and for stored ids."""
    if ROOT and (pfad == ROOT or pfad.startswith(ROOT + "/")):
        return pfad[len(ROOT):] or "/"
    return pfad


def fake(*teile) -> str:
    """A path below ROOT/fake: inputs and logs of a fixture that are not files on a real system."""
    return "/".join((ROOT + "/fake",) + tuple(str(teil) for teil in teile))


# ---------------------------------------------------------------- user and home

def _passwd(schluessel):
    """passwd entry for a uid (int) or a user name (str), None when there is none."""
    try:
        import pwd
        return pwd.getpwuid(schluessel) if isinstance(schluessel, int) else pwd.getpwnam(schluessel)
    except (ImportError, KeyError, OverflowError, OSError):
        return None


def _aufrufer():
    """passwd entry of the user who called sudo/pkexec/doas, None when it cannot be found."""
    for name in ("SUDO_UID", "PKEXEC_UID"):
        wert = os.environ.get(name, "")
        if wert.isdecimal():
            eintrag = _passwd(int(wert))
            if eintrag is not None:
                return eintrag
    name = os.environ.get("DOAS_USER")
    return _passwd(name) if name else None


def _uid() -> int:
    """The uid whose files are meant: the invoking user's under sudo, else the real uid."""
    if NUR_LESEN:
        eintrag = _aufrufer()
        if eintrag is not None:
            return eintrag.pw_uid
    return os.getuid()


def _passwd_heim() -> str:
    """Home from the passwd database, independent of $HOME; falls back to heim()."""
    eintrag = _passwd(_uid())
    return eintrag.pw_dir if eintrag is not None and eintrag.pw_dir else heim()


def heim() -> str:
    """$HOME, else the passwd entry; under sudo the invoking user's home."""
    if NUR_LESEN:
        eintrag = _aufrufer()
        if eintrag is not None and eintrag.pw_dir:
            return eintrag.pw_dir
    pfad = os.path.expanduser("~")
    return pfad if os.path.isabs(pfad) else "/"     # no $HOME and no passwd entry (arbitrary uid in a container)


def _xdg(variable: str, *standard) -> str:
    """Value of an XDG base variable; unset, empty, relative or (under sudo) root's own: the default."""
    wert = os.environ.get(variable, "")
    if wert and os.path.isabs(wert) and not NUR_LESEN:
        return wert
    return os.path.join(heim(), *standard)


# ---------------------------------------------------------------- XDG locations (evaluated on every call)

def config_dir() -> str:
    return os.path.join(_xdg("XDG_CONFIG_HOME", ".config"), "cpuinfo")


def config_datei() -> str:
    return os.path.join(config_dir(), "config.json")


def config_alt() -> str:
    """The v1 settings file; only ever read."""
    return os.path.join(_xdg("XDG_CONFIG_HOME", ".config"), "cpuinfo.json")


def daten_dir() -> str:
    return os.path.join(_xdg("XDG_DATA_HOME", ".local", "share"), "cpuinfo")


def cache_dir() -> str:
    return os.path.join(_xdg("XDG_CACHE_HOME", ".cache"), "cpuinfo")


def _eigener_ordner(pfad: str, uid: int, anlegen: bool) -> bool:
    """True when pfad is a real directory of this uid that nobody else can enter (created 0700 if wanted)."""
    if anlegen:
        try:
            os.makedirs(pfad, 0o700, exist_ok=True)
        except OSError:
            pass
    try:
        zustand = os.lstat(pfad)
    except OSError:
        return False
    return stat.S_ISDIR(zustand.st_mode) and zustand.st_uid == uid and not zustand.st_mode & 0o077


def _zustands_ordner(pfad: str, uid: int) -> bool:
    """True when pfad is (now) a writable directory of this uid; a looser mode is tightened to 0700."""
    try:
        os.makedirs(pfad, 0o700, exist_ok=True)
        zustand = os.lstat(pfad)
        if not stat.S_ISDIR(zustand.st_mode) or zustand.st_uid != uid:
            return False
        if zustand.st_mode & 0o077:
            os.chmod(pfad, 0o700)
    except OSError:
        return False
    return os.access(pfad, os.W_OK | os.X_OK)


def _laufzeit():
    """(parent directory, private): where runtime files go and whether the fallback is in use.

    private=False: the parent is the shared per-user runtime directory, our files live in <parent>/cpuinfo
    and the history next to it. private=True: the parent itself is our own 0700 directory."""
    wert = os.environ.get("XDG_RUNTIME_DIR", "")
    if wert and os.path.isabs(wert) and not NUR_LESEN:
        return wert, False
    uid = _uid()
    basis = f"{RUN}/user/{uid}"
    try:
        zustand = os.stat(basis)
        if stat.S_ISDIR(zustand.st_mode) and zustand.st_uid == uid:
            return basis, False
    except OSError:
        pass
    ersatz = f"{ROOT}/tmp/cpuinfo-{uid}"
    if _eigener_ordner(ersatz, uid, not NUR_LESEN):
        return ersatz, True
    ersatz = os.path.join(cache_dir(), "run")
    _eigener_ordner(ersatz, uid, not NUR_LESEN)
    return ersatz, True


def laufzeit_dir() -> str:
    """$XDG_RUNTIME_DIR/cpuinfo, else /run/user/<uid>/cpuinfo, else a private directory in /tmp or the cache."""
    ordner, privat = _laufzeit()
    return ordner if privat else os.path.join(ordner, "cpuinfo")


def status_datei() -> str:
    return os.path.join(laufzeit_dir(), "status.json")


def verlauf_datei() -> str:
    """History file. Outside laufzeit_dir() on purpose: the old unit's RuntimeDirectory is deleted at every stop."""
    ordner, privat = _laufzeit()
    return os.path.join(ordner, "history-v2.json" if privat else "cpuinfo-history-v2.json")


def verlauf_alt() -> str:
    """The v1 history file; read once, never written."""
    wert = os.environ.get("XDG_RUNTIME_DIR", "")
    if not (wert and not NUR_LESEN):
        wert = f"{RUN}/user/{_uid()}"
    return os.path.join(wert, "cpuinfo-verlauf.json")


def fest_dir() -> str:
    """Directory of the service lock and the fan restore state: the same for every process of one user.

    $CPUINFO_STATE_DIR; in a fixture fake("state"); else <passwd home>/.local/state/cpuinfo (0700), and when
    that cannot be created /run/user/<uid>/cpuinfo-state, then /tmp/cpuinfo-<uid>/state. Ignores $HOME and
    XDG_STATE_HOME on purpose."""
    wert = os.environ.get("CPUINFO_STATE_DIR", "")
    if wert and os.path.isabs(wert):
        return wert
    if FAKE:
        return fake("state")
    uid = _uid()
    erster = os.path.join(_passwd_heim(), ".local", "state", "cpuinfo")
    if NUR_LESEN:
        return erster
    for ordner in (erster, f"{RUN}/user/{uid}/cpuinfo-state", f"/tmp/cpuinfo-{uid}/state"):
        if ordner.startswith("/tmp/") and not _eigener_ordner(os.path.dirname(ordner), uid, True):
            continue
        if _zustands_ordner(ordner, uid):
            return ordner
    return erster


def fan_state_datei() -> str:
    return os.path.join(fest_dir(), "fan-state.json")


def dienst_sperre() -> str:
    return os.path.join(fest_dir(), "service.lock")


def nutzer_bin() -> str:
    return os.path.join(heim(), ".local", "bin")


def systemd_nutzer_dir() -> str:
    return os.path.join(_xdg("XDG_CONFIG_HOME", ".config"), "systemd", "user")


def autostart_dir() -> str:
    return os.path.join(_xdg("XDG_CONFIG_HOME", ".config"), "autostart")


def anwendungen_dir() -> str:
    return os.path.join(_xdg("XDG_DATA_HOME", ".local", "share"), "applications")


STARTER_MARKE = b"# generated by cpuinfo --install"     # one of the first three lines of the launcher


def starter():
    """Path of the launcher that --install has written, None when cpuinfo is not installed."""
    namen = []
    try:
        import json
        with open(os.path.join(daten_dir(), "install.json"), encoding="utf-8") as datei:
            name = json.load(datei).get("launcher")
        if isinstance(name, str) and name and os.path.basename(name) == name:
            namen.append(name)
    except (OSError, ValueError, AttributeError):
        pass
    for name in namen + ["cpuinfo"]:
        pfad = os.path.join(nutzer_bin(), name)
        try:
            with open(pfad, "rb") as datei:
                if STARTER_MARKE in datei.read(4096).splitlines()[:3]:
                    return pfad
        except OSError:
            continue
    return None


def archiv():
    """The zip file this program runs from, None when it runs from a directory."""
    pfad = getattr(globals().get("__loader__"), "archive", None)
    return os.path.realpath(pfad) if pfad else None


def installiert() -> bool:
    """True when this very copy is the installed one: it runs from the data directory."""
    if archiv():
        return False
    ordner = os.path.dirname(os.path.realpath(__file__))
    return ordner.startswith(os.path.join(os.path.realpath(daten_dir()), ""))


def programm(kurz=False) -> str:
    """How to call this program in a hint, ready for a shell: the absolute path of the installed launcher (sudo does
    not search ~/.local/bin), else 'python3 <archive>', else 'python3 -m cpuinfo'.

    kurz: just the name of the launcher when the shell of the user finds it."""
    import shlex
    pfad = starter()
    if pfad is not None:
        if kurz:
            import shutil
            if shutil.which(os.path.basename(pfad)) == pfad:
                return os.path.basename(pfad)
        return shlex.quote(pfad)
    pfad = archiv()
    return f"python3 {shlex.quote(pfad)}" if pfad else "python3 -m cpuinfo"


def aufruf() -> list:
    """argv prefix that starts exactly this copy again; the child needs umgebung_kind()."""
    pfad = archiv()
    return [sys.executable or "python3"] + ([pfad] if pfad else ["-m", "cpuinfo"])


def umgebung_kind() -> dict:
    """Environment for aufruf(): a child that runs '-m cpuinfo' finds this copy first."""
    umgebung = dict(os.environ)
    if not archiv():
        ordner = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
        umgebung["PYTHONPATH"] = os.pathsep.join(filter(None, (ordner, umgebung.get("PYTHONPATH"))))
    return umgebung
