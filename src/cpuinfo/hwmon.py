"""One shared scan of the kernel's hwmon chips: identity, stable ids and classification."""

from __future__ import annotations

import os
import re

from . import paths
from .sysfs import lies

# klasse -> (exact hwmon names, name prefixes); checked in this order, the first match wins.
# hwmon names never contain '-', '*' or white space.
KLASSEN = (
    ("cpu", ("coretemp", "k10temp", "zenpower", "k8temp", "fam15h_power", "zenergy", "amd_energy", "via_cputemp",
             "peci_cputemp", "cpu_thermal"), ()),
    ("gpu", ("amdgpu", "radeon", "nouveau", "i915", "xe"), ()),
    ("drive", ("nvme", "drivetemp"), ()),
    ("aio", ("kraken2", "x53", "z53", "kraken2023", "kraken2023elite", "kraken2024elite", "rog_ryujin", "waterforce",
             "d5next", "aquastreamxt", "aquastreamultimate"), ()),
    ("hub", ("nzxtsmart2", "corsaircpro", "octo", "quadro", "aquaero", "arctic_fan", "leakshield"),
     ("farbwerk", "highflow")),
    ("psu", ("corsairpsu",), ()),
    ("board", ("f8000", "asusec", "asus_wmi_sensors", "gigabyte_wmi", "dell_smm", "thinkpad", "cros_ec", "acpitz",
               "pwmfan"), ("nct6", "nct7", "it8", "f71", "w836", "sch56")),
    ("ram", ("spd5118", "jc42"), ()),
    ("net", (), ("iwlwifi", "mt7")),
    ("battery", (), ("BAT",)),
)
# Rules that need more than the name are in _klasse(); the remaining values are 'fanctl' and 'other'.
ALLE_KLASSEN = ("cpu", "gpu", "drive", "aio", "hub", "psu", "board", "fanctl", "ram", "net", "battery", "other")

BUSSE = {"usb": "usb", "pci": "pci", "platform": "platform", "isa": "isa", "nvme": "nvme", "scsi": "scsi",
         "i2c": "i2c", "acpi": "acpi"}
_NETZ_SYSTEME = ("mdio_bus", "net", "ieee80211")
_KUEHLMITTEL = re.compile(r"(?i)coolant|liquid|water")
_KANAL = re.compile(r"^(temp|fan|pwm|power|energy|in|freq)([0-9]+)(?:_(input|average|label))?$")


class Chip:
    """One hwmon chip.

    pfad     the hwmon directory reached through the device, <device>/hwmon/hwmonN (never the class path)
    name     content of 'name'
    treiber  name of the bound kernel driver, None when the device has none
    geraet   device path as on a real system (the fixture root is stripped)
    bus      'usb', 'pci', 'platform', 'isa', 'nvme', 'scsi', 'i2c', 'acpi' or 'virtual'
    usb      (vendor id, product id) as integers, None when the chip is not a USB device
    ort      USB only: 8 hex digits (crc32 of the serial number) or '@<port>' (e.g. '@1-5.2') without a serial
    pci      address (BDF) of the PCI device the chip is or sits behind, else None
    klasse   one of ALLE_KLASSEN
    id       stable id '<name>@<tail>', never renumbered
    temps, fans     [(n, label or None, path of the _input file)]
    pwms     [n]
    extra    {'power': [...], 'energy': [...], 'in': [...], 'freq': [...]}, entries shaped like temps"""
    __slots__ = ("pfad", "name", "treiber", "geraet", "bus", "usb", "ort", "pci", "klasse", "id",
                 "temps", "fans", "pwms", "extra")

    def __repr__(self):
        return f"<Chip {self.id} {self.klasse} {paths.echt(self.pfad)}>"


_cache = None       # (listing of SYS/class/hwmon, [Chip])


def _zuruecksetzen():
    global _cache
    _cache = None


paths.bei_wechsel(_zuruecksetzen)


def _nummer(name) -> int:
    ziffern = name[5:]
    return int(ziffern) if ziffern.isdecimal() else 1 << 30


def _liste() -> tuple:
    try:
        namen = [n for n in os.listdir(f"{paths.SYS}/class/hwmon") if n.startswith("hwmon")]
    except OSError:
        return ()
    return tuple(sorted(namen, key=lambda n: (_nummer(n), n)))


def _verweis(pfad):
    """Base name of a symlink's target, None when there is no link."""
    try:
        return os.path.basename(os.readlink(pfad))
    except OSError:
        return None


def _vorfahren(geraet):
    """The device directory and its parents, up to the top of the device tree."""
    grenze = os.path.realpath(f"{paths.SYS}/devices")
    pfad = geraet
    while pfad.startswith(grenze + "/"):
        yield pfad
        pfad = os.path.dirname(pfad)


def _hex(text):
    try:
        return int(text, 16)
    except (TypeError, ValueError):
        return None


def _usb(geraet):
    """((vendor, product), ort) of the USB device that the chip's device is or sits behind, else (None, None)."""
    import zlib
    seriennummer = None
    for pfad in _vorfahren(geraet):
        if seriennummer is None and _verweis(f"{pfad}/subsystem") == "hid":
            for zeile in (lies(f"{pfad}/uevent") or "").splitlines():
                if zeile.startswith("HID_UNIQ="):
                    seriennummer = zeile[9:].strip() or None
        hersteller, produkt = _hex(lies(f"{pfad}/idVendor")), _hex(lies(f"{pfad}/idProduct"))
        if hersteller is None or produkt is None:
            continue
        seriennummer = seriennummer or lies(f"{pfad}/serial") or None
        if seriennummer:
            ort = f"{zlib.crc32(seriennummer.encode('utf-8', 'replace')) & 0xFFFFFFFF:08x}"
        else:
            ort = "@" + os.path.basename(pfad)
        return (hersteller, produkt), ort
    return None, None


def _kanaele(chip):
    try:
        dateien = os.listdir(chip.pfad)
    except OSError:
        dateien = []
    gefunden = {}       # (kind, n) -> set of suffixes
    for datei in dateien:
        treffer = _KANAL.match(datei)
        if treffer:
            gefunden.setdefault((treffer[1], int(treffer[2])), set()).add(treffer[3])
    chip.temps, chip.fans, chip.pwms = [], [], []
    chip.extra = {"power": [], "energy": [], "in": [], "freq": []}
    for (art, n), endungen in sorted(gefunden.items()):
        if art == "pwm":
            if None in endungen:
                chip.pwms.append(n)
            continue
        endung = "input" if "input" in endungen else "average" if art == "power" and "average" in endungen else None
        if endung is None:
            continue
        label = lies(f"{chip.pfad}/{art}{n}_label") or None if "label" in endungen else None
        eintrag = (n, label, f"{chip.pfad}/{art}{n}_{endung}")
        if art == "temp":
            chip.temps.append(eintrag)
        elif art == "fan":
            chip.fans.append(eintrag)
        else:
            chip.extra[art].append(eintrag)


def klasse_nach_name(name):
    """Class that the name alone decides, None when the name is in no table."""
    for klasse, namen, anfaenge in KLASSEN:
        if name in namen or any(name.startswith(a) for a in anfaenge):
            return klasse
    return None


def _klasse(chip, pci_klasse, systeme) -> str:
    nach_name = klasse_nach_name(chip.name)
    if nach_name in ("cpu", "gpu"):
        return nach_name
    if pci_klasse is not None and pci_klasse >> 16 == 0x03:
        return "gpu"
    if nach_name in ("drive", "aio", "hub", "psu"):
        return nach_name
    if chip.usb and any(label and _KUEHLMITTEL.search(label) for _, label, _ in chip.temps):
        return "aio"
    if nach_name == "board":
        return "board"
    if chip.bus in ("platform", "isa") and (chip.fans or chip.pwms):
        return "board"
    if nach_name is None and any(s in _NETZ_SYSTEME for s in systeme):
        return "net"
    if nach_name is None and chip.fans:
        return "fanctl"
    return nach_name or "other"


def _chip(klassenpfad):
    chip = Chip()
    chip.pfad = os.path.realpath(klassenpfad)
    chip.name = lies(f"{chip.pfad}/name") or ""
    if not chip.name:
        return None         # vanished while we looked, or not a hwmon directory at all
    hat_geraet = os.path.isdir(f"{chip.pfad}/device")
    geraet = os.path.realpath(f"{chip.pfad}/device") if hat_geraet else chip.pfad
    chip.geraet = paths.echt(geraet)
    chip.treiber = _verweis(f"{geraet}/driver") if hat_geraet else None
    systeme = [_verweis(f"{pfad}/subsystem") for pfad in _vorfahren(geraet)] if hat_geraet else []
    chip.usb, chip.ort = _usb(geraet) if hat_geraet else (None, None)
    chip.bus = "usb" if chip.usb else next((BUSSE[s] for s in systeme if s in BUSSE), "virtual")
    chip.pci, pci_klasse = None, None
    if hat_geraet:
        for pfad, system in zip(_vorfahren(geraet), systeme):
            if system == "pci":
                chip.pci, pci_klasse = os.path.basename(pfad), _hex(lies(f"{pfad}/class"))
                break
    _kanaele(chip)
    chip.klasse = _klasse(chip, pci_klasse, systeme)
    if chip.usb:
        ende = f"usb-{chip.usb[0]:04x}:{chip.usb[1]:04x}" + (chip.ort if chip.ort.startswith("@") else "#" + chip.ort)
    elif chip.bus == "pci" and chip.pci:
        ende = chip.pci
    elif hat_geraet:
        ende = os.path.basename(geraet)
    else:
        ende = "virtual"
    chip.id = f"{chip.name}@{ende}"
    return chip


def scan(neu=False) -> list:
    """All chips, in hwmon order. Cached; rebuilt when asked or when the list of hwmon directories changed."""
    global _cache
    liste = _liste()
    if not neu and _cache is not None and _cache[0] == liste:
        return _cache[1]
    chips, vergeben = [], {}
    for name in liste:
        chip = _chip(f"{paths.SYS}/class/hwmon/{name}")
        if chip is None:
            continue
        anzahl = vergeben[chip.id] = vergeben.get(chip.id, 0) + 1
        if anzahl > 1:          # two chips of one device, or two devices without any address: keep them apart
            chip.id = f"{chip.id}~{anzahl}"
        chips.append(chip)
    _cache = (liste, chips)
    return chips


def pruefe(chip) -> bool:
    """True while chip.pfad still is the chip it was (hwmon numbers are reused by the kernel)."""
    if lies(f"{chip.pfad}/name") != chip.name:
        return False
    geraet = f"{chip.pfad}/device"
    return paths.echt(os.path.realpath(geraet) if os.path.isdir(geraet) else chip.pfad) == chip.geraet


def finde(chip_id):
    """The chip with this id as it is now, None when it is not there. Re-resolves after renumbering."""
    for versuch in (False, True):
        for chip in scan(versuch):
            if chip.id == chip_id:
                if pruefe(chip):
                    return chip
                break
    return None
