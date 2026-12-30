"""Entry point of the zipapp; must stay valid syntax for Python 2.7 and 3.6."""
import sys

if not sys.platform.startswith("linux"):
    sys.stderr.write("cpuinfo runs on Linux only (WSL2 works for monitoring).\n")
    sys.exit(1)

import os

if sys.version_info < (3, 8):
    # Too old to run the program: hand over to the newest python3.N on PATH, with the same arguments.
    for _minor in range(30, 7, -1):
        for _ordner in os.environ.get("PATH", "").split(os.pathsep):
            _kandidat = os.path.join(_ordner or ".", "python3.%d" % _minor)
            if os.path.isfile(_kandidat) and os.access(_kandidat, os.X_OK):
                try:
                    os.execv(_kandidat, [_kandidat] + sys.argv)
                except OSError:
                    pass    # a broken link or a foreign binary: try the next one
    sys.stderr.write("cpuinfo needs Python 3.8+ (found %s). Install a newer python3 and retry.\n"
                     % sys.version.split()[0])
    sys.exit(1)

sys.path[0] = os.path.realpath(sys.path[0])
from cpuinfo.__main__ import main

sys.exit(main())
