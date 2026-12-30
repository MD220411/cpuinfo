"""CPU topology: physical cores, sockets, core kinds, CPU model and the kind of machine."""
# i18n: done

from __future__ import annotations

import glob
import os
import re

from . import paths
from .i18n import _
from .sysfs import cpu_liste, lies, lies_zahl

# /sys/devices/<PMU>/cpus of hybrid Intel CPUs -> core kind
HYBRID = (("cpu_core", "P"), ("cpu_atom", "E"), ("cpu_lowpower", "L"))
# 'CPU part' of ARM's own cores ('CPU implementer' 0x41)
ARM_KERNE = {0xd03: "A53", 0xd04: "A35", 0xd05: "A55", 0xd07: "A57", 0xd08: "A72", 0xd09: "A73", 0xd0a: "A75",
             0xd0b: "A76", 0xd0d: "A77", 0xd41: "A78", 0xd44: "X1", 0xd46: "A510", 0xd47: "A710", 0xd48: "X2"}
HERSTELLER = {"GenuineIntel": "intel", "AuthenticAMD": "amd", "HygonGenuine": "amd"}
_GLEICH_STARK = 0.95        # cpu_capacity within 5 % is the same kind of core (binned clusters of one design)
_DICHTE_KERNE = 1.2         # ratio of the maximum clocks of classic and dense cores
_VIRTUELL = re.compile(r"(?i)qemu|kvm|vmware|virtualbox|innotek|\bxen\b|bochs|parallels|bhyve|virtual machine")
_PLATZHALTER = re.compile(r"(?i)^(|default string|system product name|to be filled by o\.?e\.?m\.?|not specified"
                          r"|none|unknown|o\.?e\.?m\.?)$")

_cpuinfo = None         # parsed PROC/cpuinfo, see _lies_cpuinfo(); read once per root


def _zuruecksetzen():
    global _cpuinfo
    _cpuinfo = None


paths.bei_wechsel(_zuruecksetzen)


class KernInfo:
    """One physical core.

    schluessel  number of its first thread, unique on the whole machine
    paket       dense index of its socket (0, 1, ...); paket_id is the kernel's own number of the socket
    kern_id     the kernel's core_id, unique only within one socket
    threads     its online CPUs, ascending
    art         'P', 'E', 'L' (low power), 'M' (middle cluster) or 'C' (all cores are alike)
    max_khz     highest clock, None without cpufreq
    l3          first CPU of the L3 cache group, None when unknown"""
    __slots__ = ("schluessel", "paket", "kern_id", "threads", "art", "max_khz", "l3", "paket_id")

    def __repr__(self):
        return f"<KernInfo {self.art}{self.schluessel} socket {self.paket} threads {self.threads}>"


def _liste(text) -> list:
    """cpu_liste() that takes anything: malformed text is an empty list."""
    try:
        return cpu_liste(text)
    except ValueError:
        return []


# ---------------------------------------------------------------- /proc/cpuinfo

def _lies_cpuinfo() -> dict:
    """{'felder': first value of every key, 'mhz': {cpu: MHz}, 'teile': [(implementer, part)]}"""
    global _cpuinfo
    if _cpuinfo is not None:
        return _cpuinfo
    felder, mhz, teile, cpu, designer = {}, {}, [], None, None
    for zeile in (lies(f"{paths.PROC}/cpuinfo") or "").splitlines():
        name, trenner, wert = zeile.partition(":")
        if not trenner:
            continue
        name, wert = name.strip(), wert.strip()
        felder.setdefault(name, wert)
        try:
            if name == "processor":
                cpu = int(wert)
            elif name == "cpu MHz" and cpu is not None:
                mhz[cpu] = round(float(wert))
            elif name == "CPU implementer":
                designer = int(wert, 16)
            elif name == "CPU part" and (designer, int(wert, 16)) not in teile:
                teile.append((designer, int(wert, 16)))
        except (ValueError, OverflowError):
            continue        # a line this program does not understand
    _cpuinfo = {"felder": felder, "mhz": mhz, "teile": teile}
    return _cpuinfo


def _dmi(name) -> str:
    return lies(f"{paths.SYS}/class/dmi/id/{name}") or ""


def _modellname(info) -> str:
    felder = info["felder"]
    for name in ("model name", "Model", "Hardware"):
        if felder.get(name):
            return felder[name]
    for text in (lies(f"{paths.SYS}/firmware/devicetree/base/model") or "", _dmi("product_name")):
        text = text.strip("\0 \t\n")
        if not _PLATZHALTER.match(text):
            return text
    kerne = [ARM_KERNE[teil] for designer, teil in info["teile"] if designer == 0x41 and teil in ARM_KERNE]
    if kerne:
        return "ARM Cortex-" + " + ".join(reversed(kerne))      # the big cores come last in /proc/cpuinfo
    return _("Unknown CPU")


def kennung() -> tuple:
    """(model, 'intel' | 'amd' | 'arm' | 'other', family or None)"""
    info = _lies_cpuinfo()
    felder = info["felder"]
    hersteller = HERSTELLER.get(felder.get("vendor_id", ""))
    if hersteller is None:
        hersteller = "arm" if "CPU implementer" in felder else "other"
    try:
        familie = int(felder.get("cpu family", ""))
    except ValueError:
        familie = None
    return _modellname(info), hersteller, familie


def feste_mhz() -> dict:
    """{cpu: MHz} of 'cpu MHz' as it was at the start; the only clock of a machine without cpufreq."""
    return _lies_cpuinfo()["mhz"]


def umgebung():
    """'container', 'vm' or None for real hardware."""
    if (os.path.exists(f"{paths.RUN}/.containerenv") or os.path.exists(f"{paths.ROOT}/.dockerenv")
            or (lies(f"{paths.RUN}/systemd/container") or "").strip() not in ("", "wsl")):
        return "container"
    if "hypervisor" in _lies_cpuinfo()["felder"].get("flags", "").split():
        return "vm"
    if "microsoft" in (lies(f"{paths.PROC}/sys/kernel/osrelease") or "").lower():
        return "vm"         # WSL
    return "vm" if _VIRTUELL.search(f"{_dmi('sys_vendor')} {_dmi('product_name')}") else None


# ---------------------------------------------------------------- topology

def online_text() -> str:
    """The list of online CPUs as text; a change means that CPUs came or went."""
    return lies(f"{paths.SYS}/devices/system/cpu/online") or ""


def _online() -> list:
    cpus = _liste(online_text())
    if not cpus:            # no sysfs (some containers): take what /proc/cpuinfo or /proc/stat list
        for zeile in (lies(f"{paths.PROC}/stat") or "").splitlines():
            if zeile.startswith("cpu") and zeile[3:4].isdecimal():
                ziffern = zeile[3:].split()[0]
                if ziffern.isdecimal():
                    cpus.append(int(ziffern))
    return sorted(set(cpus)) or [0]


def lies_topologie() -> list:
    """The physical cores of all online CPUs, sorted by their first thread."""
    cpus = _online()
    basis = f"{paths.SYS}/devices/system/cpu"
    mit = [cpu for cpu in cpus if os.path.isdir(f"{basis}/cpu{cpu}/topology")]
    gruppen, daten = {}, {}
    for cpu in mit or cpus:             # a CPU without topology/ is on its way out; if none has it, count CPUs
        ordner = f"{basis}/cpu{cpu}/topology"
        paket_id = max(0, lies_zahl(f"{ordner}/physical_package_id", 0))
        kern_id = lies_zahl(f"{ordner}/core_id")
        geschwister = _liste(lies(f"{ordner}/thread_siblings_list"))
        if cpu in geschwister:
            schluessel = ("cpu", min(geschwister))
        elif kern_id is not None and kern_id >= 0:
            schluessel = ("id", paket_id, kern_id)
        else:
            schluessel = ("cpu", cpu)
        gruppen.setdefault(schluessel, []).append(cpu)
        daten.setdefault(schluessel, (paket_id, cpu if kern_id is None else kern_id))
    paket_ids = sorted({paket_id for paket_id, _kern in daten.values()})
    # Hypervisors often give every virtual CPU a socket of its own; that is one flat list, not N sockets.
    flach = len(paket_ids) > 1 and len(paket_ids) == len(mit or cpus) and umgebung() is not None
    kerne = []
    for schluessel, threads in gruppen.items():
        kern = KernInfo()
        kern.threads = sorted(threads)
        kern.schluessel = kern.threads[0]
        kern.paket_id, kern.kern_id = daten[schluessel]
        kern.paket = 0 if flach else paket_ids.index(kern.paket_id)
        takte = [lies_zahl(f"{basis}/cpu{t}/cpufreq/cpuinfo_max_freq") for t in kern.threads]
        kern.max_khz = max((t for t in takte if t and t > 0), default=None)
        l3 = _liste(lies(f"{basis}/cpu{kern.schluessel}/cache/index3/shared_cpu_list"))
        kern.l3 = min(l3) if l3 else None
        kern.art = "C"
        kerne.append(kern)
    kerne.sort(key=lambda k: k.schluessel)
    _setze_arten(kerne)
    return kerne


def _setze_arten(kerne) -> None:
    """Fills in the core kinds; the first rule that applies decides.

    Neither CPPC highest_perf nor the preferred-core ranking is used: they rank single cores, not kinds."""
    hybrid = {}
    for name, art in HYBRID:
        for cpu in _liste(lies(f"{paths.SYS}/devices/{name}/cpus")):
            hybrid[cpu] = art
    if hybrid:
        for kern in kerne:
            kern.art = hybrid.get(kern.schluessel, "P")
        return
    basis = f"{paths.SYS}/devices/system/cpu"
    staerke = {k.schluessel: lies_zahl(f"{basis}/cpu{k.schluessel}/cpu_capacity") for k in kerne}
    werte = [w for w in staerke.values() if w and w > 0]
    if werte and len(werte) == len(kerne) and min(werte) < _GLEICH_STARK * max(werte):
        for kern in kerne:
            wert = staerke[kern.schluessel]
            kern.art = ("P" if wert >= _GLEICH_STARK * max(werte) else
                        "E" if wert * _GLEICH_STARK <= min(werte) else "M")
        return
    grenze = _dichte_kerne(kerne)
    if grenze:
        for kern in kerne:
            kern.art = "P" if kern.max_khz >= grenze else "E"


def _dichte_kerne(kerne):
    """Lowest maximum clock of the fast cluster when there are exactly two, each made of whole L3 groups."""
    if not kerne or any(k.max_khz is None or k.l3 is None for k in kerne):
        return None
    takte = sorted({k.max_khz for k in kerne})
    spruenge = [oben for unten, oben in zip(takte, takte[1:]) if oben >= _DICHTE_KERNE * unten]
    if len(spruenge) != 1:
        return None
    grenze, seiten = spruenge[0], {}
    for kern in kerne:
        seiten.setdefault((kern.paket, kern.l3), set()).add(kern.max_khz >= grenze)
    return grenze if all(len(seite) == 1 for seite in seiten.values()) else None


def namen(kerne) -> list:
    """Display name of every core: kind and running number per kind ('P0', 'E3'); uniform cores 'C0', German 'K0'."""
    zaehler, ergebnis = {}, []
    for kern in kerne:
        n = zaehler.get(kern.art, 0)
        zaehler[kern.art] = n + 1
        ergebnis.append(_("C{n}", n=n) if kern.art == "C" else f"{kern.art}{n}")
    return ergebnis


def cpufreq_regler() -> list:
    """[(directory, [cpus])] of the cpufreq policies; cores of one policy share one clock."""
    regler = []
    for ordner in glob.glob(f"{paths.SYS}/devices/system/cpu/cpufreq/policy*"):
        cpus = _liste((lies(f"{ordner}/related_cpus") or "").replace(" ", ","))
        if cpus:
            regler.append((ordner, cpus))
    regler.sort(key=lambda r: r[1][0])
    return regler
