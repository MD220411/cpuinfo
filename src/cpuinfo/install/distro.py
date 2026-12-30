"""What kind of system this is: distribution, package manager, init system, tools for root rights."""
# i18n: done

from __future__ import annotations

import os
import shutil

from .. import paths
from ..sysfs import lies

WERKZEUGE = ("sudo", "doas", "run0", "pkexec", "su")        # in the order in which they are tried

# ID or ID_LIKE of os-release -> package manager
_PAKETE = (("apt", ("debian", "ubuntu")), ("dnf", ("fedora", "rhel", "centos")), ("pacman", ("arch",)),
           ("zypper", ("suse", "opensuse", "sles")), ("apk", ("alpine",)), ("xbps", ("void",)),
           ("emerge", ("gentoo",)), ("nix", ("nixos",)))
_PROGRAMME = {"apt": "apt-get", "xbps": "xbps-install", "nix": "nix-env"}


class Distro:
    """id, aehnlich (ID_LIKE), name; paket: 'apt', 'dnf', 'pacman', 'zypper', 'apk', 'xbps', 'emerge', 'nix' or None;
    fest: the system image is read-only (rpm-ostree, SteamOS); init: 'systemd', 'openrc', 'runit' or 'other'."""
    __slots__ = ("id", "aehnlich", "name", "paket", "fest", "init")

    def __init__(self, kennung="", aehnlich=(), name="", paket=None, fest=False, init="other"):
        self.id, self.aehnlich, self.name = kennung, tuple(aehnlich), name
        self.paket, self.fest, self.init = paket, fest, init


def _os_release() -> dict:
    felder = {}
    text = lies(f"{paths.ETC}/os-release") or lies(f"{paths.USR}/lib/os-release") or ""
    for zeile in text.splitlines():
        name, trenner, wert = zeile.strip().partition("=")
        if trenner and not name.startswith("#"):
            felder[name] = wert.strip().strip("\"'")
    return felder


def _paket(kennungen):
    for paket, namen in _PAKETE:
        if any(k == name or k.startswith(name + "-") for k in kennungen for name in namen):
            return paket
    return next((paket for paket, _namen in _PAKETE if shutil.which(_PROGRAMME.get(paket, paket))), None)


def _init() -> str:
    if os.path.isdir(f"{paths.RUN}/systemd/system"):
        return "systemd"
    if os.path.isdir(f"{paths.RUN}/openrc"):
        return "openrc"
    return "runit" if os.path.isdir(f"{paths.RUN}/runit") else "other"


def erkenne() -> Distro:
    felder = _os_release()
    kennung = felder.get("ID", "").lower()
    aehnlich = felder.get("ID_LIKE", "").lower().split()
    fest = os.path.exists(f"{paths.RUN}/ostree-booted") or kennung == "steamos"
    return Distro(kennung, aehnlich, felder.get("PRETTY_NAME") or felder.get("NAME") or kennung,
                  _paket([kennung] + aehnlich), fest, _init())


def werkzeuge() -> list:
    """The tools of WERKZEUGE that exist here."""
    return [name for name in WERKZEUGE if shutil.which(name)]


def hat_udev() -> bool:
    """True when udev manages the devices here. The control socket exists while its daemon runs."""
    return ((paths.FAKE or shutil.which("udevadm", path=f"{os.environ.get('PATH', '')}:/usr/sbin:/sbin") is not None)
            and (os.path.exists(f"{paths.RUN}/udev/control") or paths.FAKE))
