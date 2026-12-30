"""Enumeration, classification and names of the graphics cards, read from sysfs without waking a card."""
# i18n: done

from __future__ import annotations

import json
import os
import re

from .. import paths
from ..sysfs import ersetze_datei, lies, lies_roh


# Nothing in this module may resume a sleeping card. 'uevent', 'class', 'revision', 'boot_vga' and power/* are
# answered from memory by the kernel. The link attributes, 'config' beyond 64 bytes, 'rom' and the files of the
# graphics driver are not (they take a runtime-PM reference), so they are read only while the card is awake.

HERSTELLER = {"10de": "nvidia", "1002": "amd", "1022": "amd", "8086": "intel"}
FIRMEN = {"10de": "NVIDIA", "1002": "AMD", "1022": "AMD", "8086": "Intel", "1af4": "Virtio", "15ad": "VMware",
          "1234": "QEMU", "1b36": "Red Hat", "80ee": "VirtualBox", "1414": "Microsoft", "1ed5": "Moore Threads",
          "1d17": "Zhaoxin", "1a03": "ASPEED", "102b": "Matrox"}

# Drivers of devices that only show a picture: server management chips, boot framebuffers, USB displays.
NUR_ANZEIGE = frozenset(("simple-framebuffer", "simpledrm", "ast", "mgag200", "bochs-drm", "cirrus", "cirrus-qemu",
                         "hyperv_drm", "vkms", "vgem", "udl", "gm12u320", "evdi",
                         "dxgkrnl"))    # WSL: the door to the Windows driver, no card (basis.finde_gpus asks NVML)
ANZEIGE_FIRMEN = ("1a03", "102b")       # the same chips while no driver is bound
# Display controllers of SoCs; the graphics unit is a device of its own with a driver of its own.
SOC_ANZEIGE = ("vc4", "rockchip-drm", "sun4i-drm", "meson", "imx-drm", "exynos", "mediatek")
VIRTUELL = ("virtio", "vmwgfx", "qxl", "bochs", "vboxvideo")
VIRTUELLE_FIRMEN = ("1af4", "15ad", "80ee", "1234", "1b36", "1414", "1013")      # with or without a driver
RANG = {"dgpu": 0, "igpu": 1, "soc": 2, "virtual": 3}

_KARTE = re.compile(r"card([0-9]+)")
_CACHE_GRENZE = 64      # names kept in gpu-names.json

_namen = None           # {key: name} of gpu-names.json, read at first use


def _zuruecksetzen():
    global _namen
    _namen = None


paths.bei_wechsel(_zuruecksetzen)


class Karte:
    """One graphics device.

    id            PCI address (BDF), or the name of the platform device ('fb000000.gpu')
    geraet        its sysfs directory, readable as it is ("" when sysfs shows none, WSL)
    karte         'card0', None without a DRM device
    render_minor  minor number of its renderD node, None without one
    treiber       name of the bound kernel driver, "" without one
    vid, did, svid, sdid, rev   lower-case hex without 0x, "" when unknown
    pci_klasse    24-bit PCI class, None for a platform device
    boot_vga      the firmware used this card for the boot screen
    art           'dgpu', 'igpu', 'soc' or 'virtual'
    name          full name from the driver, the id databases or the device tree (not shortened)"""
    __slots__ = ("id", "geraet", "karte", "render_minor", "treiber", "vid", "did", "svid", "sdid",
                 "rev", "pci_klasse", "boot_vga", "art", "name")

    def __repr__(self):
        return f"<Karte {self.id} {self.treiber or '-'} {self.art} {self.name}>"

    @property
    def karten_minor(self):
        """Minor number of the cardN node, None without one."""
        treffer = _KARTE.fullmatch(self.karte or "")
        return int(treffer[1]) if treffer else None


# ---------------------------------------------------------------- enumeration

def _uevent(ordner) -> dict:
    felder = {}
    for zeile in (lies(f"{ordner}/uevent") or "").splitlines():
        name, trenner, wert = zeile.partition("=")
        if trenner:
            felder[name] = wert.strip()
    return felder


def _hex(text):
    try:
        return int(text, 16)
    except (TypeError, ValueError):
        return None


def _treiber(ordner, felder) -> str:
    if felder.get("DRIVER"):
        return felder["DRIVER"]
    try:
        return os.path.basename(os.readlink(f"{ordner}/driver"))
    except OSError:
        return ""


def ist_wach(geraet) -> bool:
    """False while the device sleeps (runtime power management). Asking does not wake it."""
    return lies(f"{geraet}/power/runtime_status") in (None, "", "active", "unsupported")


def _render_minor(geraet):
    try:
        namen = os.listdir(f"{geraet}/drm")
    except OSError:
        return None
    nummern = sorted(int(n[7:]) for n in namen if n.startswith("renderD") and n[7:].isdecimal())
    return nummern[0] if nummern else None


def _pci_ordner(geraet, felder):
    """The PCI function of class 03 that the DRM device is or sits behind, with its uevent; else (None, {})."""
    grenze = os.path.realpath(f"{paths.SYS}/devices")
    for _ in range(4):          # virtio devices and auxiliary devices sit one or two levels below the function
        if "PCI_SLOT_NAME" in felder:
            klasse = _hex(felder.get("PCI_CLASS"))
            return (geraet, felder) if klasse is not None and klasse >> 16 == 0x03 else (None, {})
        geraet = os.path.dirname(geraet)
        if not geraet.startswith(grenze + "/"):
            break
        felder = _uevent(geraet)
    return None, {}


def _paar(text) -> tuple:
    """'10DE:2504' -> ('10de', '2504')"""
    links, trenner, rechts = (text or "").lower().partition(":")
    return (links.zfill(4), rechts.zfill(4)) if trenner else ("", "")


def _lies_karte(geraet, name, felder):
    """The Karte of a device directory; None when it only shows a picture."""
    k = Karte()
    k.geraet, k.karte = geraet, name
    pci, pci_felder = _pci_ordner(geraet, felder)
    treiber = _treiber(geraet, felder)
    if pci is not None:
        k.id = pci_felder["PCI_SLOT_NAME"].lower()
        k.pci_klasse = _hex(pci_felder.get("PCI_CLASS"))
        k.vid, k.did = _paar(pci_felder.get("PCI_ID"))
        k.svid, k.sdid = _paar(pci_felder.get("PCI_SUBSYS_ID"))
        k.rev = (lies(f"{pci}/revision") or "").lower()
        k.rev = k.rev[2:] if k.rev.startswith("0x") else k.rev
        k.boot_vga = lies(f"{pci}/boot_vga") == "1"
        treiber = treiber or _treiber(pci, pci_felder)
        k.geraet = pci
        k.render_minor = _render_minor(geraet)
        if k.render_minor is None:
            k.render_minor = _render_minor(pci)
    else:
        k.id = os.path.basename(geraet)
        k.pci_klasse, k.boot_vga = None, False
        k.vid = k.did = k.svid = k.sdid = k.rev = ""
        k.render_minor = _render_minor(geraet)
    k.treiber = treiber
    if treiber in NUR_ANZEIGE or (not treiber and k.vid in ANZEIGE_FIRMEN):
        return None
    k.art = _art(k)
    return k


def _art(k) -> str:
    if k.treiber.startswith(VIRTUELL) or k.vid in VIRTUELLE_FIRMEN:
        return "virtual"
    if k.pci_klasse is None:
        return "soc"
    if k.vid == "8086":
        return "igpu" if k.id == "0000:00:02.0" else "dgpu"
    if k.vid in ("1002", "1022") and _ist_apu(k.geraet):
        return "igpu"
    return "dgpu"


def _ist_apu(geraet) -> bool:
    """AMD graphics inside a processor: it has the voltage input in1 (vddnb) or an APU table in gpu_metrics."""
    chip = hwmon_ordner(geraet)
    if chip and os.path.exists(f"{chip}/in1_input"):        # looked up, not read: safe while the card sleeps
        return True
    if not ist_wach(geraet):
        return False
    kopf = lies_roh(f"{geraet}/gpu_metrics")[:4]
    return len(kopf) == 4 and kopf[2] in (2, 3)


def hwmon_ordner(geraet, name=None):
    """The hwmon directory of a device, None without one. name: prefer the chip with exactly this name."""
    try:
        namen = [n for n in os.listdir(f"{geraet}/hwmon") if n.startswith("hwmon")]
    except OSError:
        return None
    namen.sort(key=lambda n: (len(n), n))
    ordner = [f"{geraet}/hwmon/{n}" for n in namen]
    if name is not None and len(ordner) > 1:
        for einer in ordner:
            if lies(f"{einer}/name") == name:
                return einer
    return ordner[0] if ordner else None


def finde_karten() -> list:
    """All graphics devices of the machine: dGPUs, iGPUs, SoC and virtual ones, each kind by address.

    basis.finde_gpus() moves dGPUs with more video memory to the front as soon as the backends know it."""
    karten, gesehen = [], set()
    klasse = f"{paths.SYS}/class/drm"
    try:
        namen = [n for n in os.listdir(klasse) if _KARTE.fullmatch(n)]
    except OSError:
        namen = []
    for name in sorted(namen, key=lambda n: int(n[4:])):
        verweis = f"{klasse}/{name}/device"
        if not os.path.isdir(verweis):
            continue            # vkms and vgem of newer kernels have no parent device
        geraet = os.path.realpath(verweis)
        felder = _uevent(geraet)
        karte = _lies_karte(geraet, name, felder)
        if karte is None:       # remember the slot, or the PCI pass below would bring the chip back
            pci, pci_felder = _pci_ordner(geraet, felder)
            if pci is not None:
                gesehen.add(pci_felder["PCI_SLOT_NAME"].lower())
        elif karte.id not in gesehen:
            gesehen.add(karte.id)
            karten.append(karte)
    bus = f"{paths.SYS}/bus/pci/devices"
    try:
        adressen = sorted(os.listdir(bus))
    except OSError:
        adressen = []
    for adresse in adressen:
        if adresse.lower() in gesehen or not (lies(f"{bus}/{adresse}/class") or "").startswith("0x03"):
            continue
        geraet = os.path.realpath(f"{bus}/{adresse}")
        felder = _uevent(geraet)
        felder.setdefault("PCI_SLOT_NAME", adresse)
        felder.setdefault("PCI_CLASS", (lies(f"{geraet}/class") or "")[2:])
        if "PCI_ID" not in felder:
            felder["PCI_ID"] = ":".join((lies(f"{geraet}/{n}") or "0x0000")[2:] for n in ("vendor", "device"))
        karte = _lies_karte(geraet, None, felder)
        if karte is not None:
            karten.append(karte)
    if any(not k.treiber.startswith(SOC_ANZEIGE) and k.art != "virtual" for k in karten):
        karten = [k for k in karten if not k.treiber.startswith(SOC_ANZEIGE)]
    for karte in karten:
        karte.name = _name(karte)
    karten.sort(key=rang)
    return karten


def rang(karte) -> tuple:
    """Sort key: kind, then address."""
    return RANG[karte.art], len(karte.id), karte.id


# ---------------------------------------------------------------- names

def _name(k) -> str:
    if k.vid == "10de":
        for zeile in (lies(f"{paths.PROC}/driver/nvidia/gpus/{k.id}/information") or "").splitlines():
            if zeile.startswith("Model:"):
                name = zeile[6:].strip()
                if name and name != "Unknown":
                    return name
    if k.vid:
        return name_aus_ids(k.vid, k.did, k.svid, k.sdid, k.rev) or f"{FIRMEN.get(k.vid, 'PCI')} GPU ({k.vid}:{k.did})"
    return _name_aus_baum(_uevent(k.geraet)) or (f"{k.treiber} GPU" if k.treiber else "GPU")


def _name_aus_baum(felder):
    """Name from the 'compatible' strings of the device tree, the most telling one first."""
    namen = [felder[f"OF_COMPATIBLE_{n}"] for n in range(8) if felder.get(f"OF_COMPATIBLE_{n}")]
    for name in namen:                                  # arm,mali-g610 · qcom,adreno-618.0
        treffer = re.search(r"\b(mali|adreno)-([a-z]?[0-9]{2,4})", name)
        if treffer:
            return f"Mali-{treffer[2].upper()}" if treffer[1] == "mali" else f"Adreno {treffer[2]}"
    for name in namen:                                  # rockchip,rk3588-mali
        treffer = re.fullmatch(r"[^,]*,([a-z0-9]+)-mali", name)
        if treffer:
            return f"Mali ({treffer[1].upper()})"
    for name in namen:                                  # brcm,2711-v3d
        if name.endswith("-v3d"):
            return "VideoCore (V3D)"
    if namen:
        return namen[0].partition(",")[2] or namen[0]
    return None


def _datenbanken() -> tuple:
    """(amdgpu.ids or None, pci.ids or None): the files that exist."""
    amd = f"{paths.USR}/share/libdrm/amdgpu.ids"
    pci = None
    for name in ("hwdata/pci.ids", "misc/pci.ids", "pci.ids"):
        for endung in ("", ".gz"):
            if pci is None and os.path.isfile(f"{paths.USR}/share/{name}{endung}"):
                pci = f"{paths.USR}/share/{name}{endung}"
    return amd if os.path.isfile(amd) else None, pci


def _stempel(datei) -> str:
    try:
        return str(int(os.stat(datei).st_mtime)) if datei else "-"
    except OSError:
        return "-"


def _cache_datei() -> str:
    return os.path.join(paths.cache_dir(), "gpu-names.json")


def _cache() -> dict:
    global _namen
    if _namen is None:
        try:
            inhalt = json.loads(lies(_cache_datei()) or "{}")
        except ValueError:
            inhalt = {}
        _namen = {k: v for k, v in inhalt.items() if isinstance(k, str) and isinstance(v, str)} if isinstance(
            inhalt, dict) else {}
    return _namen


def _cache_sichern(namen) -> None:
    datei = _cache_datei()
    if paths.FAKE and not datei.startswith(paths.ROOT + "/"):
        return                  # a fixture must not leave its names in the user's cache
    try:
        ersetze_datei(datei, json.dumps(namen, sort_keys=True, indent=1) + "\n")
    except OSError:
        pass                    # read-only home, or started with sudo: search again next time


def name_aus_ids(vid, did, svid, sdid, rev):
    """Full name of a card from amdgpu.ids or pci.ids, None when neither knows it. Kept in gpu-names.json."""
    amd, pci = _datenbanken()
    if amd is None and pci is None:
        return None
    schluessel = f"{vid}:{did}:{svid}:{sdid}:{rev}@{_stempel(pci)},{_stempel(amd)}"
    namen = _cache()
    if schluessel in namen:
        return namen[schluessel] or None
    name = None
    if amd and vid == "1002":
        name = _aus_amdgpu_ids(amd, did, rev)
    if name is None and pci:
        name = _aus_pci_ids(pci, vid, did, svid, sdid)
    if len(namen) >= _CACHE_GRENZE:
        namen.clear()
    namen[schluessel] = name or ""      # "" = looked up and not found
    _cache_sichern(namen)
    return name


def _aus_amdgpu_ids(datei, did, rev):
    for zeile in lies_roh(datei).decode("utf-8", "replace").splitlines():
        teile = zeile.split(",", 2)
        if len(teile) == 3 and teile[0].strip().lower() == did and _hex(teile[1]) == _hex(rev):
            return teile[2].strip() or None
    return None


def _aus_pci_ids(datei, vid, did, svid, sdid):
    """Streamed search: stops after the device, at the latest where the device classes begin."""
    if datei.endswith(".gz"):
        import gzip
        oeffnen = gzip.open
    else:
        oeffnen = open
    firma, geraet, baureihe = vid.encode() + b"  ", did.encode() + b"  ", None
    karte = f"{svid} {sdid}  ".encode()
    im_abschnitt = False
    try:
        with oeffnen(datei, "rb") as quelle:
            for zeile in quelle:
                if zeile[:1] in (b"#", b"\n"):
                    continue
                if zeile[:1] != b"\t":
                    if im_abschnitt or zeile.startswith(b"C "):
                        break
                    im_abschnitt = zeile.startswith(firma)
                elif not im_abschnitt:
                    continue
                elif zeile[1:2] != b"\t":
                    if baureihe is not None:
                        break
                    if zeile[1:].startswith(geraet):
                        baureihe = zeile[7:].decode("utf-8", "replace").strip()
                elif baureihe is not None and "/" in baureihe and zeile[2:].startswith(karte):
                    # One id for several models ("RX 6800/6800 XT / 6900 XT"): the board's entry says which.
                    treffer = re.search(r"\b(?:Radeon |GeForce )?(?:RTX|GTX|GT|RX|HD) [0-9].*",
                                        zeile[13:].decode("utf-8", "replace"))
                    if treffer:
                        return treffer[0].strip()
    except (OSError, EOFError):
        return None
    if not baureihe:
        return None
    klammern = re.findall(r"\[([^\[\]]+)\]", baureihe)
    return klammern[-1].strip() if klammern else baureihe


_WEG = re.compile(r"\b(?:NVIDIA|GeForce|AMD|Advanced Micro Devices(?:, Inc\.)?|Intel(?:\(R\))?|Corporation)(?=[ ,]|$)|"
                  r"\((?:R|TM)\)")


def _gekuerzt(name, graphics) -> str:
    if " GPU (" in name:
        return name             # made from the ids: the vendor is all there is
    text = _WEG.sub("", name)
    if graphics:
        text = re.sub(r"\bGraphics\b", "", text)
    text = " ".join(text.replace(",", " , ").split()).replace(" ,", ",").strip(" ,")
    # "Graphics" or "630" alone says less than the full name
    return text if re.search(r"[A-Za-z]", text) and text not in ("Graphics", "GPU") else ""


def kurznamen(namen) -> list:
    """Short display names, in the order given: vendor words are dropped as long as different cards keep
    different names; cards with the same name get ' #1', ' #2' in the order of the list."""
    stufen = [[_gekuerzt(n, True) or n for n in namen], [_gekuerzt(n, False) or n for n in namen], list(namen)]
    kurz = []
    for stelle, name in enumerate(namen):
        for stufe in stufen:
            if all(namen[i] == name for i, anderer in enumerate(stufe) if anderer == stufe[stelle]):
                break
        kurz.append(stufe[stelle])
    fertig, gezaehlt = [], {}
    for name in kurz:
        if kurz.count(name) > 1:
            gezaehlt[name] = gezaehlt.get(name, 0) + 1
            name = f"{name} #{gezaehlt[name]}"
        fertig.append(name)
    return fertig
