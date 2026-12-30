"""Entry point of 'python3 -m cpuinfo' and of the zipapp stub; answers --version without loading the program."""

from __future__ import annotations

import os
import sys


def _herkunft() -> str:
    """Where this copy runs from: a release archive (with its hash), an installed directory or the source tree."""
    archiv = getattr(globals().get("__loader__"), "archive", None)
    if archiv:
        archiv = os.path.realpath(archiv)
        try:
            import hashlib
            summe = hashlib.sha256()
            with open(archiv, "rb") as datei:
                for block in iter(lambda: datei.read(1 << 16), b""):
                    summe.update(block)
            return "archive: %s sha256 %s" % (archiv, summe.hexdigest())
        except OSError:
            return "archive: %s sha256 unreadable" % archiv
    from . import paths
    ordner = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
    return "%s: %s" % ("installed" if paths.installiert() else "source", ordner)


def versionszeile() -> str:
    """The text of --version: 'cpuinfo 2.0.0 (2026-12-27, abc1234) python 3.12.3 [archive: <path> sha256 <hash>]' and
    a line with the license."""
    from ._version import BUILD_DATE, COMMIT, REPO, __version__
    stand = ", ".join(teil for teil in (BUILD_DATE, COMMIT) if teil) or "not a release build"
    return ("cpuinfo %s (%s) python %d.%d.%d [%s]\nMIT License, no warranty, https://github.com/%s"
            % ((__version__, stand) + tuple(sys.version_info[:3]) + (_herkunft(), REPO)))


def main() -> int:
    """Exit code of the program. --version is matched on sys.argv before anything else is imported."""
    if sys.argv[1:] == ["--version"]:
        try:
            sys.stdout.write(versionszeile() + "\n")
            sys.stdout.flush()
        except OSError:
            return 1    # closed pipe
        return 0
    from .cli import main as haupt
    return haupt() or 0


if __name__ == "__main__":
    sys.exit(main())
