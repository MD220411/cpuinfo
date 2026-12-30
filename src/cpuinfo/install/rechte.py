"""Runs a generated script as root through sudo, doas, run0, pkexec or su; the user has confirmed it before."""
# i18n: done

from __future__ import annotations

import os
import re
import tempfile

from .. import host, paths
from ..i18n import _
from ..sysfs import ersetze_datei
from . import distro, gemein
from .gemein import frage, zeige

START, FERTIG = "CPUINFO-SETUP-START", "CPUINFO-SETUP-DONE"     # printed by every script as root
SHELL = "/bin/sh"

# Every script begins like this. The fixed PATH matters with su, which passes on the user's PATH: without it
# root could run programs from the user's own directories, or miss the ones in /usr/sbin. The commands are the
# body of a function, so that a script that arrives incomplete does nothing at all.
KOPF = f"""#!/bin/sh
# {{titel}}
set -eu
PATH=/usr/sbin:/usr/bin:/sbin:/bin
export PATH
umask 022
main() {{{{
[ "$(id -u)" = 0 ] || {{{{ echo "This script has to run as root." >&2; exit 3; }}}}
echo {START}
"""
FUSS = f"""echo {FERTIG}
}}
main "$@" </dev/null
"""


def skript(titel, rumpf) -> str:
    return KOPF.format(titel=titel) + rumpf + FUSS


def ablegen(text, name="setup.sh", bleibt=True) -> str:
    """Writes the script for root to read; returns its path, which needs no quoting in any shell.

    bleibt=False: not below the data directory, because that is about to be removed."""
    ordner = os.path.join(paths.daten_dir(), "setup")
    if bleibt and re.fullmatch(r"[A-Za-z0-9_./-]+", ordner):
        os.makedirs(ordner, 0o700, exist_ok=True)
        os.chmod(ordner, 0o700)
    else:
        ordner = tempfile.mkdtemp(prefix="cpuinfo-")
        if not re.fullmatch(r"[A-Za-z0-9_./-]+", ordner):       # a strange $TMPDIR
            os.rmdir(ordner)
            ordner = tempfile.mkdtemp(prefix="cpuinfo-", dir="/tmp")
    pfad = os.path.join(ordner, name)
    ersetze_datei(pfad, text, modus=0o600)
    return pfad


def _wegwerfen(pfad) -> None:
    """Removes a script after use, and the private directory it was alone in."""
    try:
        os.unlink(pfad)
        if os.path.basename(os.path.dirname(pfad)) != "setup":
            os.rmdir(os.path.dirname(pfad))
    except OSError:
        pass


def _lauf(argv, eingabe=None):
    """(exit code, output). Error messages of the tool and of the script go straight to the terminal."""
    import subprocess
    kw = {} if eingabe is None else {"input": eingabe.encode("utf-8")}
    try:
        lauf = host.starte(argv, stdout=subprocess.PIPE, **kw)
    except OSError as problem:
        gemein.fehler(str(problem))
        return 127, ""
    return lauf.returncode, (lauf.stdout or b"").decode("utf-8", "replace")


def _mit(werkzeug, text, uid):
    if werkzeug != "su":
        zeige(_("Asking for administrator rights with {tool}.", tool=werkzeug))
        return _lauf([werkzeug, SHELL, "-s", "--", str(uid)], text)
    zeige(_("Asking for administrator rights with su: enter the password of the root account."))
    pfad = ablegen(text)
    try:
        return _lauf(["su", "root", "-c", f"{SHELL} {pfad} {uid}"])     # su reads the password from stdin
    finally:
        _wegwerfen(pfad)


def _zeigen(ausgabe) -> None:
    for zeile in ausgabe.splitlines():
        if zeile.strip() and zeile.strip() not in (START, FERTIG):
            zeige("  " + zeile)


def ausfuehren(text, opt=None) -> str:
    """'done', 'failed' (the script ran and stopped with an error) or 'manual' (nobody could become root).

    A tool that did not get as far as the first line of the script has not changed anything: the next is offered."""
    uid = int(host.uid())
    if paths.FAKE:
        zeige("fixture root: nothing is run as root")
        return "manual"
    if uid == 0:
        reihe = [""]
    else:
        reihe = [] if gemein.option(opt, "no_root") else distro.werkzeuge()
    for stelle, werkzeug in enumerate(reihe):
        if stelle and not frage(_("{failed} did not work. Try it with {tool}?", failed=reihe[stelle - 1],
                                  tool=werkzeug), True, opt):
            break
        code, ausgabe = _mit(werkzeug, text, uid) if werkzeug else _lauf([SHELL, "-s", "--", "0"], text)
        if START not in ausgabe.split():
            continue
        _zeigen(ausgabe)
        return "done" if code == 0 and FERTIG in ausgabe.split() else "failed"
    return "manual"


def anleitung(text, name="setup.sh", bleibt=True) -> str:
    """Stores the script for a user who becomes root in another way; returns the command for root."""
    pfad = ablegen(text, name, bleibt)
    return f"sh {pfad} {int(host.uid())}"
