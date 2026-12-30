"""The privileged one-time setup: what to unlock, udev rules, the root script, and the check that it worked."""
# i18n: done

from __future__ import annotations

import glob
import json
import os
import re
import time

from .. import config, dienstctl, host, hwmon, paths
from ..cooling import konflikt, modell, status, treiber
from ..cpu_topo import kennung, umgebung
from ..i18n import _
from ..sysfs import ersetze_datei, lies, lies_zahl
from . import distro, gemein, rechte
from .gemein import frage, option, zeige

REGELN = "/etc/udev/rules.d/72-cpuinfo.rules"
ALTE_REGELN = ("/etc/udev/rules.d/72-cpuinfo-kraken.rules", "/etc/udev/rules.d/72-cpuinfo-strom.rules")
MODULE = "/etc/modules-load.d/cpuinfo.conf"
GRUPPE = status.GRUPPE

# Super-I/O drivers in the order of the search; the one the board vendor usually needs comes first.
SUPER_IO = ("nct6775", "it87", "nct6683", "f71882fg", "w83627ehf")
HERSTELLER_MODUL = (("micro-star", "nct6683"), ("msi", "nct6683"), ("asrock", "nct6683"), ("gigabyte", "it87"))
TRAGBAR = (8, 9, 10, 11, 14, 30, 31, 32)        # DMI chassis types
STATUS_ZEIT, STATUS_SCHRITT = 4.0, 0.1          # seconds: how long to wait for the first report of the service
OHNE_ZUGRIFF = "no_permission", "relogin_needed"
EMPFOHLEN = {"mode": "preset", "preset": "normal", "source": "liquid"}

_USB = re.compile(r"@usb-([0-9a-f]{4}):([0-9a-f]{4})")
_STELLE = re.compile(r"[~]\d+$")                 # suffix of a second chip of one device, see hwmon.scan()
_AUTO_PUNKT = re.compile(r"(temp[0-9]+_auto_point)[0-9]+_pwm")


class Ungueltig(ValueError):
    """A value that must not get into a rule or into the script."""


# ---------------------------------------------------------------- validation: everything below is for root

_MUSTER = {
    "uid": r"[0-9]{1,10}",
    "hwmon name": r"[A-Za-z0-9_.]+",
    "device name": r"[A-Za-z0-9_.:-]+",
    "USB id": r"[0-9a-f]{4}",
    "module name": r"[a-z0-9_]+",
    "file name": r"pwm[0-9]+(_enable)?|temp[0-9]+_auto_point\*_pwm|fan_control_watchdog",
}


def _geprueft(art, wert) -> str:
    text = str(wert) if isinstance(wert, (str, int)) else ""
    if not re.fullmatch(_MUSTER[art], text, re.ASCII):
        raise Ungueltig(f"{art} {text!r}")
    return text


def _dateinamen(dateien) -> list:
    """File names for a rule: the 40 points of a device curve become one pattern, nothing else is a pattern."""
    namen = []
    for datei in dateien:
        name = _AUTO_PUNKT.sub(r"\1*_pwm", os.path.basename(datei))
        if _geprueft("file name", name) not in namen:
            namen.append(name)
    return namen


# ---------------------------------------------------------------- what is there

def _dmi(name) -> str:
    return lies(f"{paths.SYS}/class/dmi/id/{name}") or ""


def _ist_tragbar() -> bool:
    if lies_zahl(f"{paths.SYS}/class/dmi/id/chassis_type") in TRAGBAR:
        return True
    return any(lies(f"{ordner}/type") == "Battery" and lies(f"{ordner}/scope") != "Device"
               for ordner in glob.glob(f"{paths.SYS}/class/power_supply/*"))


def _sata() -> bool:
    return any("/ata" in os.path.realpath(ordner) for ordner in glob.glob(f"{paths.SYS}/block/sd*"))


def _board_luefter() -> bool:
    return any(chip.klasse == "board" and chip.fans for chip in hwmon.scan())


def _geladene_module() -> list:
    """The modules that an earlier setup made permanent, as far as we know them."""
    zeilen = (lies(f"{paths.ROOT}{MODULE}") or "").splitlines()
    return [m for m in ("drivetemp",) + SUPER_IO if m in (zeile.strip() for zeile in zeilen)]


def _module(kuehlung) -> dict:
    """load: loaded and made permanent; probe: tried one after the other until one finds fans."""
    laden = ["drivetemp"] if _sata() else []
    probe = []
    if _board_luefter():
        # The driver found earlier stays: without the entry the sensors would be gone after the next start.
        laden += [m for m in _geladene_module() if m in SUPER_IO]
    elif kennung()[1] in ("intel", "amd") and _dmi("chassis_type") and not _ist_tragbar() and umgebung() is None:
        hersteller = _dmi("board_vendor").lower()
        erstes = next((m for anfang, m in HERSTELLER_MODUL if hersteller.startswith(anfang)), "nct6775")
        probe = [erstes] + [m for m in SUPER_IO if m != erstes]
    return {"load": laden, "probe": probe, "selected": True} if laden or probe else {}


def _hat_hidraw(usb) -> list:
    """Names of the hidraw nodes of a USB device."""
    kennung_hid = f":{usb[0]}:{usb[1]}.".upper()
    return [os.path.basename(p) for p in sorted(glob.glob(f"{paths.SYS}/class/hidraw/hidraw*"))
            if kennung_hid in os.path.realpath(p).upper()]


def _erlaubt(geraet, kanal, eigene) -> list:
    """The files of a channel that a rule may open. An attribute without any write bit stays as it is: the driver
    refuses the write, and a changed mode would only hide that."""
    if not kanal.treiber_schreibt or kanal.rolle == "flow" or not (geraet.regelbar or eigene):
        return []
    return [pfad for pfad in geraet.schreibdateien(kanal) if treiber.modus(pfad) & 0o222]


def _geraet(geraet, cfg):
    """The entry of one cooling device, None when there is nothing to unlock."""
    treffer = _USB.search(geraet.id or "")
    usb = [treffer[1], treffer[2]] if treffer else None
    einst = config.geraet(cfg, geraet.id)
    ganz = geraet.klasse in modell.AIO_KLASSEN + ("hub",)
    kanaele = []
    for kanal in geraet.kanaele if geraet.backend == "hwmon" else ():
        verwaltet = (einst["channels"].get(kanal.id) or {}).get("mode") in config.VERWALTET
        dateien = _erlaubt(geraet, kanal, einst["force"] or verwaltet)
        if dateien:
            schon = status.regel_vorhanden(geraet, kanal)
            kanaele.append({"id": kanal.id, "title": kanal.anzeige(), "rpm": kanal.rpm, "covered": schon,
                            "files": [os.path.basename(p) for p in dateien], "selected": ganz or verwaltet or schon})
    anzeige = bool(geraet.lcd)
    direkt = usb is not None and (anzeige or geraet.backend == "liquidctl")
    if not kanaele and not direkt:
        return None
    hidraw = direkt and (anzeige or bool(_hat_hidraw(usb)))
    return {"id": geraet.id, "name": geraet.name, "title": geraet.anzeige(), "whole": ganz or not kanaele,
            "selected": True, "usb": usb, "channels": kanaele, "display": anzeige,
            "parent": None if usb else _STELLE.sub("", (geraet.id or "").partition("@")[2]),
            # liquidctl talks to HID devices through hidraw; pictures, and coolers that are no HID device at all,
            # need the USB device itself
            "hidraw": hidraw, "usb_node": direkt and (anzeige or not hidraw)}


def _regel_besitzer():
    """The uid the present rules belong to, None without rules of ours."""
    treffer = re.search(r"for uid (\d+)\.", (lies(f"{paths.ROOT}{REGELN}") or "").partition("\n")[0])
    return int(treffer[1]) if treffer else None


def _konto_da(uid) -> bool:
    return host.nutzername(uid) != str(uid)


def plan(cfg, kuehlung, strom, distro) -> dict:
    """What setup would do here, with the default selection; plain data, nothing is changed.

    'devices' [{id, name, title, whole, selected, usb, parent, channels, display, hidraw, usb_node}], 'rapl' and
    'modules' ({} when there is nothing to do), 'owner' (uid the files will belong to), 'group_only' (another user of
    this machine did the setup already), 'programs' (running fan control), 'skipped' (devices with impossible names)."""
    uid = host.uid()
    ergebnis = {"version": 1, "distro": distro.id, "owner": uid, "group_only": False, "devices": [], "rapl": {},
                "modules": _module(kuehlung), "hdd": _sata(), "skipped": [],
                "programs": sorted({name for _pid, name in konflikt.fremde()})}
    besitzer = _regel_besitzer()
    if besitzer not in (None, 0, uid) and _konto_da(besitzer):
        ergebnis.update(owner=besitzer, group_only=True)
    for geraet in kuehlung.geraete:
        eintrag = _geraet(geraet, cfg)
        if eintrag is None:
            continue
        try:
            _geraete_regeln(eintrag, uid)
        except Ungueltig as problem:
            ergebnis["skipped"].append(str(problem))
            continue
        ergebnis["devices"].append(eintrag)
    if strom is not None and strom.quelle == "rapl":
        dateien = [z.pfad for liste in strom.zaehler.values() for z in liste]
        if any(not treiber.modus(p) & 0o004 for p in dateien):
            ergebnis["rapl"] = {"files": [paths.echt(p) for p in dateien], "selected": True}
    return ergebnis


def freischaltbar(entwurf) -> list:
    """Sentences: what setup would unlock that does not work yet. For the summary of --install and --doctor."""
    texte = []
    for eintrag in entwurf["devices"]:
        geraet = eintrag["title"]
        if eintrag["whole"] and not all(k["covered"] for k in eintrag["channels"]):
            texte.append(_("control of {device}", device=geraet))
        elif not eintrag["whole"] and not any(k["covered"] for k in eintrag["channels"]):
            texte.append(_("control of the fans on {device}", device=geraet))
        knoten = _hat_hidraw(eintrag["usb"]) if eintrag["display"] else []
        if eintrag["display"] and not (knoten and all(host.darf_schreiben(f"{paths.DEV}/{k}") for k in knoten)):
            texte.append(_("the display of {device}", device=geraet))
    if entwurf["rapl"] and not all(os.access(paths.ROOT + p, os.R_OK) for p in entwurf["rapl"]["files"]):
        texte.append(_("the power consumption of the CPU"))
    if entwurf["modules"].get("probe"):
        texte.append(_("the fan sensors of the motherboard"))
    return texte


# ---------------------------------------------------------------- rules

def _gewaehlt(eintrag) -> list:
    """The channels of a device that get write access."""
    if eintrag["whole"]:
        return eintrag["channels"] if eintrag["selected"] else []
    return [kanal for kanal in eintrag["channels"] if kanal["selected"]]


def _befehl(namen, uid, modus) -> str:
    """RUN command of a rule. $$ is udev's way to write $. Without its directory it does nothing."""
    return (f"RUN+=\"/bin/sh -c 'cd /sys%p || exit 0; for f in {' '.join(namen)}; do [ -e $$f ] && "
            f"chown {uid}:{GRUPPE} $$f && chmod {modus} $$f; done; :'\"")


def _geraete_regeln(eintrag, uid) -> list:
    """The rules of one device. Every rule names a subsystem, and a USB vendor never without the product."""
    uid = _geprueft("uid", uid)
    zeilen = []
    kanaele = _gewaehlt(eintrag)
    usb = [_geprueft("USB id", teil) for teil in eintrag["usb"]] if eintrag["usb"] else None
    if kanaele:
        name = _geprueft("hwmon name", eintrag["name"])
        if usb:
            ort = f'ATTRS{{idVendor}}=="{usb[0]}", ATTRS{{idProduct}}=="{usb[1]}"'
        elif eintrag["parent"] == "virtual":
            ort = 'DEVPATH=="/devices/virtual/hwmon/*"'
        else:
            ort = f'KERNELS=="{_geprueft("device name", eintrag["parent"])}"'
        namen = _dateinamen([datei for kanal in kanaele for datei in kanal["files"]])
        zeilen.append(f'ACTION!="remove", SUBSYSTEM=="hwmon", ATTR{{name}}=="{name}", {ort}, '
                      + _befehl(namen, uid, "ug+w"))
    zugriff = f'TAG+="uaccess", GROUP="{GRUPPE}", MODE="0660"'
    if usb and eintrag["selected"]:
        if eintrag["hidraw"]:
            zeilen.append(f'ACTION!="remove", SUBSYSTEM=="hidraw", ATTRS{{idVendor}}=="{usb[0]}", '
                          f'ATTRS{{idProduct}}=="{usb[1]}", {zugriff}')
        if eintrag["usb_node"]:
            zeilen.append(f'ACTION!="remove", SUBSYSTEM=="usb", ENV{{DEVTYPE}}=="usb_device", '
                          f'ATTR{{idVendor}}=="{usb[0]}", ATTR{{idProduct}}=="{usb[1]}", {zugriff}')
    return zeilen


def regeln(plan, uid) -> str:
    """Content of 72-cpuinfo.rules, '' when no file is needed. Raises Ungueltig."""
    zeilen = []
    for eintrag in plan["devices"]:
        zeilen += [zeile for zeile in _geraete_regeln(eintrag, uid) if zeile not in zeilen]
    if plan["rapl"].get("selected"):
        zeilen.append('ACTION!="remove", SUBSYSTEM=="powercap", KERNEL=="intel-rapl*", '
                      + _befehl(["energy_uj"], _geprueft("uid", uid), "0440"))
    if not zeilen:
        return ""
    return "\n".join([f"# Created by cpuinfo --setup for uid {_geprueft('uid', uid)}. "
                      "Remove with: cpuinfo --uninstall"] + zeilen) + "\n"


# ---------------------------------------------------------------- the scripts for root

_GRUPPE_SH = """\
if ! { getent group "$G" || grep -q "^$G:" /etc/group; } >/dev/null 2>&1; then
  if command -v groupadd >/dev/null 2>&1; then groupadd -r "$G"; else addgroup -S "$G"; fi
fi
if [ "$N" != 0 ]; then
  if command -v usermod >/dev/null 2>&1; then
    usermod -aG "$G" -- "$U" || echo "note: could not add $U to group $G"
  else
    addgroup "$U" "$G" || echo "note: could not add $U to group $G"
  fi
fi
"""

# A module that finds no fans is unloaded again; one that was loaded before is left alone.
_MODULE_SH = """\
C={datei}
L=
for m in {laden}; do
  if modprobe "$m"; then L="$L $m"; else echo "note: the module $m is not available here"; fi
done
found() {{
  for f in /sys/bus/platform/drivers/"$1"/*/hwmon/hwmon*/fan*_input; do
    if [ -e "$f" ]; then return 0; fi
  done
  return 1
}}
for m in {probe}; do
  if [ -d /sys/module/"$m" ]; then continue; fi
  modprobe "$m" 2>/dev/null || continue
  sleep 1
  if found "$m"; then L="$L $m"; break; fi
  modprobe -r "$m" || :
done
if [ -n "$L" ]; then
  mkdir -p /etc/modules-load.d
  {{ echo "# Created by cpuinfo --setup"; for m in $L; do echo "$m"; done; }} > "$C"
  chmod 0644 "$C"
  echo "sensor modules:$L"
else
  rm -f "$C"
fi
"""

_AUSLOESEN_SH = """\
udevadm trigger --action=change --subsystem-match=hwmon --subsystem-match=powercap --subsystem-match=hidraw || :
"""


def root_skript(plan, uid) -> str:
    """The script that --setup runs as root with the uid as its argument. Raises Ungueltig."""
    uid = _geprueft("uid", uid)
    teile = ["""case "${1:-}" in ''|*[!0-9]*) echo "usage: sh setup.sh <uid>" >&2; exit 2;; esac\n""",
             f'N="$1"; G={GRUPPE}\nU="$(id -nu "$N")"\n']
    inhalt = "" if plan["group_only"] else regeln(plan, plan["owner"])
    if plan["group_only"] or inhalt:
        teile.append(_GRUPPE_SH)
    if not plan["group_only"]:
        if inhalt:
            teile.append(f"mkdir -p /etc/udev/rules.d\ncat > {REGELN} <<'CPUINFO_RULES'\n{inhalt}CPUINFO_RULES\n"
                         f"chmod 0644 {REGELN}\n")
        else:
            teile.append(f"rm -f {REGELN}\n")
        teile.append(f"rm -f {' '.join(ALTE_REGELN)}\n")
        module = plan["modules"]
        if module:
            gewaehlt = module["selected"]
            laden, probe = ([_geprueft("module name", m) for m in module[name]] if gewaehlt else []
                            for name in ("load", "probe"))
            teile.append(_MODULE_SH.format(datei=MODULE, laden=" ".join(laden), probe=" ".join(probe)))
        teile.append(f"if command -v restorecon >/dev/null 2>&1; then\n  restorecon -F {REGELN} {MODULE} "
                     ">/dev/null 2>&1 || :\nfi\nudevadm control --reload\n" + _AUSLOESEN_SH)
        if inhalt:
            for hersteller in sorted({e["usb"][0] for e in plan["devices"]
                                      if e["usb"] and e["usb_node"] and e["selected"]}):
                teile.append("udevadm trigger --action=change --subsystem-match=usb --attr-match=idVendor="
                             f"{_geprueft('USB id', hersteller)} || :\n")
        teile.append("udevadm settle || :\n")
    return rechte.skript("cpuinfo setup script. Run as root: sh setup.sh <uid>", "".join(teile))


# The rules in place say themselves what was opened: they are turned round, applied once and removed. Nothing in
# this script depends on the machine or the user.
_AUFRAEUMEN = """\
R=%s; G=%s
if [ -f "$R" ] && command -v udevadm >/dev/null 2>&1; then
  T="$(sed -e 's/chown [0-9][0-9]*:cpuinfo/chown root:root/' -e 's/chmod ug+w/chmod g-w/' \\
    -e 's/chmod 0440/chmod 0400/' -e 's/TAG+="uaccess", //' -e 's/GROUP="cpuinfo"/GROUP="root"/' \\
    -e '/SUBSYSTEM=="hidraw"/s/MODE="0660"/MODE="0600"/' -e '/SUBSYSTEM=="usb"/s/MODE="0660"/MODE="0664"/' "$R")"
  printf '%%s\\n' "$T" > "$R"
  udevadm control --reload
  %s  for v in $(sed -n 's/.*SUBSYSTEM=="usb".*ATTR{idVendor}=="\\([0-9a-f]\\{4\\}\\)".*/\\1/p' "$R" | sort -u); do
    udevadm trigger --action=change --subsystem-match=usb --attr-match=idVendor="$v" || :
  done
  udevadm settle || :
fi
rm -f "$R" %s %s
if command -v udevadm >/dev/null 2>&1; then udevadm control --reload || :; fi
if { getent group "$G" || grep -q "^$G:" /etc/group; } >/dev/null 2>&1; then
  if command -v groupdel >/dev/null 2>&1; then groupdel "$G" || echo "note: the group $G is still there"
  else delgroup "$G" || echo "note: the group $G is still there"; fi
fi
""" % (REGELN, GRUPPE, _AUSLOESEN_SH, " ".join(ALTE_REGELN), MODULE)


def aufraeum_skript(plan=None) -> str:
    """The script that --uninstall runs as root. It is the same everywhere; plan is not needed."""
    return rechte.skript("cpuinfo cleanup script. Run as root: sh cleanup.sh", _AUFRAEUMEN)


def aufzuraeumen() -> bool:
    """True when --setup has left something in /etc that belongs to this user (or to nobody any more)."""
    besitzer = _regel_besitzer()
    if besitzer not in (None, host.uid()) and _konto_da(besitzer):
        return False
    return any(os.path.exists(paths.ROOT + p) for p in (REGELN, MODULE) + ALTE_REGELN)


# ---------------------------------------------------------------- selection

def _eintraege(entwurf) -> list:
    """[(text, dict with 'selected')] of the checklist; a key 'children' holds what is behind 'more headers'."""
    liste = []
    for eintrag in entwurf["devices"]:
        geraet = eintrag["title"]
        if eintrag["whole"]:
            teile = [k["title"] for k in eintrag["channels"]] + ([_("Display")] if eintrag["display"] else [])
            liste.append((f"{geraet}: {', '.join(teile)}" if teile else geraet, eintrag))
            continue
        offen = eintrag.get("open")
        weitere = [k for k in eintrag["channels"] if not (k["selected"] or offen)]
        liste += [(f"{geraet}: {_kanal_text(k)}", k) for k in eintrag["channels"] if k not in weitere]
        if weitere:
            liste.append((_("more headers of {chip}…", chip=geraet), {"selected": False, "children": eintrag}))
    if entwurf["rapl"]:
        liste.append((_("CPU power consumption (its counters become readable for you and the group {group})",
                        group=GRUPPE), entwurf["rapl"]))
    if entwurf["modules"]:
        texte = []
        if "drivetemp" in entwurf["modules"]["load"]:
            texte.append(_("drive temperatures"))
        if entwurf["modules"]["probe"] or any(m in SUPER_IO for m in entwurf["modules"]["load"]):
            texte.append(_("motherboard fans"))
        liste.append((_("sensor modules: {list}", list=", ".join(texte)), entwurf["modules"]))
    return liste


def _kanal_text(kanal) -> str:
    return kanal["title"] if kanal["rpm"] is None else f"{kanal['title']} ({kanal['rpm']} {_('RPM')})"


def _auswaehlen(entwurf, opt) -> None:
    """The checklist. Without a terminal, or with --yes, the defaults stand."""
    fragen = gemein.terminal() and not option(opt, "yes")
    while True:
        liste = _eintraege(entwurf)
        zeige()
        zeige(_("This can be unlocked:"))
        for nummer, (text, eintrag) in enumerate(liste, 1):
            zeige(f" {nummer:2} [{'x' if eintrag['selected'] else ' '}] {text}")
        if not fragen:
            return
        antwort = gemein.eingabe(_("Numbers switch an entry on or off, Enter continues, Q cancels:") + " ")
        if antwort is None or antwort == "q":
            raise gemein.Abbruch(_("Cancelled. Nothing was changed."))
        if not antwort:
            return
        for wort in re.findall(r"\d+", antwort):
            if 1 <= int(wort) <= len(liste):
                eintrag = liste[int(wort) - 1][1]
                if "children" in eintrag:
                    eintrag["children"]["open"] = True
                else:
                    eintrag["selected"] = not eintrag["selected"]


def _leer(entwurf) -> bool:
    return not (entwurf["group_only"] or regeln(entwurf, entwurf["owner"])
                or entwurf["modules"].get("selected"))


def _plan_text(entwurf) -> list:
    """The plan in plain language."""
    if entwurf["group_only"]:
        return [_("{user} has set up cpuinfo on this machine already. You will be added to the group {group}, which has "
                  "the same access.", user=host.nutzername(entwurf["owner"]), group=GRUPPE)]
    zeilen = []
    if regeln(entwurf, entwurf["owner"]):
        zeilen.append(_("create the system group {group} and add you to it", group=GRUPPE))
        zeilen.append(_("write {file}, which gives you and this group access to:", file=REGELN))
        for eintrag in entwurf["devices"]:
            teile = [k["title"] for k in _gewaehlt(eintrag)]
            if eintrag["selected"] and (eintrag["hidraw"] or eintrag["usb_node"]):
                teile.append(_("Display") if eintrag["display"] else _("USB connection"))
            if teile:
                zeilen.append(f"    {eintrag['title']}: {', '.join(teile)}")
        if entwurf["rapl"].get("selected"):
            zeilen.append("    " + _("CPU power counters (read only)"))
    if any(os.path.exists(paths.ROOT + p) for p in ALTE_REGELN):
        zeilen.append(_("remove the rules of the old version ({files})",
                        files=", ".join(os.path.basename(p) for p in ALTE_REGELN)))
    module = entwurf["modules"]
    if module.get("selected"):
        if module["load"]:
            zeilen.append(_("load these kernel modules now and at every start: {modules}",
                            modules=", ".join(module["load"])))
        if module["probe"]:
            zeilen.append(_("look for the fan sensors of the motherboard: try the modules {modules} one after the other "
                            "and keep the first that finds fans, now and at every start",
                            modules=", ".join(module["probe"])))
    zeilen.append(_("make udev read its rules again"))
    return zeilen


def _hinweise(entwurf) -> list:
    texte = []
    if entwurf["hdd"] and entwurf["modules"].get("selected"):
        texte.append(_("temperatures of spinning hard disks are only read on request, so that disks can stay asleep"))
    if entwurf["programs"]:
        texte.append(_("{programs} is running and controls fans. cpuinfo does not take over a fan while it runs.",
                       programs=", ".join(entwurf["programs"])))
    if entwurf["modules"].get("selected") and "nct6683" in (entwurf["modules"]["load"] + entwurf["modules"]["probe"]):
        texte.append(_("the module nct6683 only reads the fans of most boards. While it is loaded at every start, the "
                       "separate driver nct6687d, which can control them, does not get the chip."))
    if nct6687_nur_lesbar():
        texte.append(_("the fans of this motherboard can be read but not controlled with the driver of the kernel "
                       "(nct6683). The separate driver nct6687d can control them; cpuinfo does not install it."))
    for name in entwurf["skipped"]:
        texte.append(_("left out because of an unusual name: {name}", name=name))
    return texte


def nct6687_nur_lesbar() -> bool:
    """An NCT6687 that the in-kernel driver nct6683 handles without write access."""
    return any(chip.treiber == "nct6683" and chip.name in ("nct6686", "nct6687")
               and not any(treiber.modus(f"{chip.pfad}/pwm{n}") & 0o222 for n in chip.pwms) for chip in hwmon.scan())


# ---------------------------------------------------------------- the check afterwards

def _offen_nach(pruefung) -> bool:
    """udev may still be busy for a moment: looks up to two seconds."""
    for versuch in range(1 if paths.FAKE else 20):
        if versuch:
            time.sleep(0.1)
        if pruefung():
            return True
    return False


def _gehoert(pfad, uid) -> bool:
    try:
        zustand = os.stat(pfad)
    except OSError:
        return False
    return zustand.st_uid == uid or zustand.st_gid == host.gruppen()[1].get(GRUPPE)


def pruefe(entwurf, kuehlung) -> list:
    """[(what, works)] after the script has run: its effect counts, not its exit code."""
    uid = entwurf["owner"]
    ergebnis = [(REGELN, (lies(f"{paths.ROOT}{REGELN}") or "").strip() == regeln(entwurf, uid).strip())]
    for eintrag in entwurf["devices"]:
        geraet = kuehlung.geraet(eintrag["id"])
        for kanal in _gewaehlt(eintrag):
            def beschreibbar(kanal=kanal, geraet=geraet):
                if geraet is None or not geraet.aufloesen():
                    return False
                return all(_gehoert(p, uid) and host.darf_schreiben(p)
                           for p in (f"{geraet.pfad}/{name}" for name in kanal["files"]))
            ergebnis.append((f"{eintrag['title']}: {kanal['title']}", _offen_nach(beschreibbar)))
        if eintrag["selected"] and eintrag["hidraw"]:
            knoten = [f"{paths.DEV}/{name}" for name in _hat_hidraw(eintrag["usb"])]
            if knoten:
                ergebnis.append((f"{eintrag['title']}: " + _("USB connection"),
                                 _offen_nach(lambda k=knoten: all(host.darf_schreiben(p) for p in k))))
    if entwurf["rapl"].get("selected"):
        dateien = [paths.ROOT + p for p in entwurf["rapl"]["files"]]
        ergebnis.append((_("CPU power counters (read only)"),
                         _offen_nach(lambda: all(lies(p) is not None for p in dateien))))
    return ergebnis


# ---------------------------------------------------------------- systems without a root step

def _nix_text(entwurf) -> str:
    """The same as a part of configuration.nix."""
    module = " ".join(f'"{m}"' for m in entwurf["modules"].get("load", ()))
    zeilen = [f"users.groups.{GRUPPE} = {{ }};",
              "services.udev.extraRules = ''"]
    zeilen += ["  " + z.replace("''", "'''") for z in regeln(entwurf, entwurf["owner"]).splitlines()]
    zeilen.append("'';")
    if module:
        zeilen.append(f"boot.kernelModules = [ {module} ];")
    return "\n".join(zeilen)


# ---------------------------------------------------------------- curves

def _kurven(kuehlung, opt) -> None:
    """Offers the recommended curves for coolers that regulate themselves and have no settings yet."""
    cfg = config.laden()
    for geraet in kuehlung.geraete:
        kanaele = [k for k in geraet.kanaele if k.art == "kurve_geraet" and not geraet.sperre(k)]
        if (geraet.klasse not in modell.AIO_KLASSEN or geraet.zeile.art != "kurve_geraet" or not kanaele
                or not geraet.regelbar or config.geraet(cfg, geraet.id)["channels"]):
            continue
        name = geraet.anzeige()
        andere = konflikt.fremde(geraet)
        if andere:
            zeige(_("{device} is left alone: {program} is running and controls fans.", device=name,
                    program=andere[0][1]))
            continue
        zeige()
        if geraet.erprobt == "verified":
            ja = frage(_("Apply the recommended curves to {device}?", device=name), True, opt, ohne=False)
        else:
            ja = frage(_("Control of {device} has not been tested. Apply the recommended curves anyway?", device=name),
                       False, opt, ja=False)
        if ja:
            def eintragen(neu, geraet=geraet, kanaele=kanaele):
                for kanal in kanaele:
                    config.eintrag(neu, geraet.id, kanal.id).update(EMPFOHLEN)
            cfg = config.aendern(eintragen)


def _ohne_zugriff(meldung) -> bool:
    """True while the service reports missing rights. Right after the script that can be its report from before."""
    return any(status.kanal(meldung, geraet_id, kanal_id).get("code") in OHNE_ZUGRIFF
               for geraet_id, werte in meldung["devices"].items()
               for kanal_id in [*(werte.get("channels") or ()), *(["lcd"] if "lcd" in werte else [])])


def _dienst_melden(kuehlung) -> None:
    """Starts or wakes the service and prints what it reports."""
    zeige()
    ergebnis = dienstctl.anwenden()
    if ergebnis == "not needed":
        zeige(_("Nothing is controlled yet. Choose fans on the cooling page of {command}.", command=gemein.programm()))
        return
    if ergebnis.startswith("failed: "):
        gemein.fehler(ergebnis[len("failed: "):])
        zeige(_("Start the service later with: {command} --service-ctl start", command=gemein.programm()))
        return
    marke, meldung = config.marke(), None
    ende = time.monotonic() + (0 if paths.FAKE else STATUS_ZEIT)
    while True:
        meldung = status.lies()
        if (meldung is not None and meldung["applied"] == marke and not _ohne_zugriff(meldung)
                or time.monotonic() >= ende):
            break
        time.sleep(STATUS_SCHRITT)
    if meldung is None:
        zeige(_("The service has not reported yet. Look again with: {command} --service-ctl status",
                command=gemein.programm()))
        return
    for geraet_id, werte in meldung["devices"].items():
        geraet = kuehlung.geraet(geraet_id)
        name = geraet.anzeige() if geraet else geraet_id
        kanaele = werte.get("channels") if isinstance(werte.get("channels"), dict) else {}
        for kanal_id in list(kanaele) + (["lcd"] if "lcd" in werte else []):
            eintrag = status.kanal(meldung, geraet_id, kanal_id)
            kanal = geraet.kanal(kanal_id) if geraet else None
            titel = _("Display") if kanal_id == "lcd" else kanal.anzeige() if kanal else kanal_id
            text = "ok" if eintrag.get("state") == "ok" else status.text(eintrag.get("code"), eintrag.get("detail"),
                                                                        geraet, kanal)
            zeige(f"  {name}: {titel}: {text}")


# ---------------------------------------------------------------- the command

def suche(cfg):
    """The cooling devices, with the ones that only liquidctl knows; measured once."""
    kuehlung = modell.finde(cfg, mit_liquidctl=True)
    kuehlung.messen()
    return kuehlung


def _strom():
    from ..power import Strom
    return Strom()


def _root_schritt(entwurf, kuehlung, opt) -> bool:
    """Shows the script, asks, runs it and checks the result. False: setup is not complete."""
    text = root_skript(entwurf, host.uid())
    zeige()
    zeige(_("This will be done with administrator rights:"))
    for zeile in _plan_text(entwurf):
        zeige(("" if zeile.startswith("    ") else "  - ") + zeile)
    zeige(_("Nothing else is changed, no packages are installed, no network is used."))
    for hinweis in _hinweise(entwurf):
        zeige(_("Note: {hint}", hint=hinweis))
    zeige()
    zeige(_("The complete script:"))
    zeige()
    zeige(text)
    if option(opt, "dry_run") or paths.FAKE:
        return True
    if not frage(_("Run this script as root?"), False, opt):
        raise gemein.Abbruch(_("Cancelled. Nothing was changed."))
    cfg = config.laden()
    if cfg.herkunft in ("v1", "legacy") and not cfg.nur_lesen:
        config.speichern(cfg)           # the old rule, which stands for the user's consent, is about to go (B.3)
    ordner = os.path.join(paths.daten_dir(), "setup")
    os.makedirs(ordner, 0o700, exist_ok=True)
    ersetze_datei(os.path.join(ordner, "plan.json"), json.dumps(entwurf, ensure_ascii=False, indent=2) + "\n", 0o600)
    ergebnis = rechte.ausfuehren(text, opt)
    if ergebnis == "manual":
        zeige()
        zeige(_("Run this as root, then start cpuinfo --setup again to check the result: {line}",
                line=rechte.anleitung(text)))
        return False
    if ergebnis == "failed":
        gemein.fehler(_("The setup script stopped with an error, see the messages above. It can be run again at any "
                        "time."))
        return False
    _neu_lesen()
    if entwurf["group_only"]:
        zeige(_("Log out and back in (or reboot) once to activate the new group."))
        return True
    if not regeln(entwurf, entwurf["owner"]):
        zeige(_("Setup is complete."))
        return True
    zeige()
    gut = True
    for name, geht in pruefe(entwurf, kuehlung):
        zeige(f"  {_('done') if geht else _('FAILED')}  {name}")
        gut = gut and geht
    if gut:
        zeige(_("Setup is complete."))
    else:
        gemein.fehler(_("Not everything works yet. Restart the computer and look again with: {command} --doctor",
                        command=gemein.programm()))
    return gut


def _neue_geraete(entwurf, kuehlung, system) -> None:
    """The rules name each device, so a chip that a new module has just made visible needs a second run."""
    bekannt = {eintrag["id"] for eintrag in entwurf["devices"]}
    for eintrag in plan(config.laden(), kuehlung, None, system)["devices"]:
        if eintrag["id"] not in bekannt:
            zeige(_("New: the fans on {device} are visible now. To control them as well, start {command} --setup once "
                    "more and choose them.", device=eintrag["title"], command=gemein.programm()))


def _neu_lesen() -> None:
    """Forgets what was read before the script ran: groups, and chips that a new module has added."""
    host._zuruecksetzen()
    hwmon.scan(neu=True)


@gemein.befehl
def einrichten(opt=None) -> int:
    """--setup"""
    trocken = option(opt, "dry_run")
    if gemein.container():
        raise gemein.Abbruch(gemein.container_text())
    system = distro.erkenne()
    kuehlung = suche(config.laden())
    entwurf = plan(config.laden(), kuehlung, _strom(), system)
    if entwurf["group_only"]:
        nichts = False
    else:
        nichts = not (entwurf["devices"] or entwurf["rapl"] or entwurf["modules"])
    vollstaendig = True
    if nichts:
        zeige(_("There is nothing to set up: this machine shows no cooling device, power counter or sensor that needs "
                "special rights."))
    elif not distro.hat_udev():
        zeige(_("This system does not use udev, which hands out the access rights. cpuinfo can monitor here, but not "
                "control fans."))
    else:
        if not entwurf["group_only"]:
            _auswaehlen(entwurf, opt)
        if system.id == "nixos":
            zeige()
            zeige(_("On NixOS the system configuration decides. Add this to configuration.nix and rebuild:"))
            zeige()
            zeige(_nix_text(entwurf))
            return 0
        if _leer(entwurf) and not any(os.path.exists(paths.ROOT + p) for p in (REGELN, MODULE) + ALTE_REGELN):
            zeige(_("Nothing is selected."))
        else:
            vollstaendig = _root_schritt(entwurf, kuehlung, opt)
    if trocken or paths.FAKE:
        return 0
    if vollstaendig and not nichts:
        kuehlung = suche(config.laden())        # a new module may have added a chip
        _neue_geraete(entwurf, kuehlung, system)
        from . import deps
        if deps.noetig(kuehlung) is not None:
            zeige()
            deps.installieren(opt, kuehlung)
        _kurven(kuehlung, opt)
        _dienst_melden(kuehlung)
    return 0 if vollstaendig else 1
