"""State of the cooling service: status.json for the other windows, and the texts of its codes."""
# i18n: done

from __future__ import annotations

import json
import os
import re

from .. import host, i18n, paths
from ..i18n import N_
from ..sysfs import ersetze_datei, lies as lies_text

VERSION = 2
ZUSTAENDE = ("ok", "error", "failsafe")
REGELDATEI = "udev/rules.d/72-cpuinfo.rules"    # below paths.ETC, written by --setup
GRUPPE = "cpuinfo"

_geschrieben = None     # (path, content) of the last write


def _zuruecksetzen():
    global _geschrieben
    _geschrieben = None


paths.bei_wechsel(_zuruecksetzen)


# ---------------------------------------------------------------- the service writes

def schreibe_wenn_neu(geraete, angewendet, zustand="ok", **weiteres) -> bool:
    """Writes status.json when its content changed or the file is gone. True when it was written.

    geraete: {device id: {"channels": {channel id: {"state": …, "code": …, "detail": …}}, "lcd": …,
    "readings": …}} (Regler.status); angewendet: config.marke() of the settings the service has acted on;
    weiteres: further top-level entries. A file that cannot be written never stops the service."""
    global _geschrieben
    inhalt = {"version": VERSION, "pid": os.getpid(), "state": zustand, "applied": list(angewendet),
              "devices": geraete}
    inhalt.update(weiteres)
    text = json.dumps(inhalt, ensure_ascii=False, sort_keys=True, default=str)
    datei = paths.status_datei()
    if _geschrieben == (datei, text) and os.path.exists(datei):
        return False
    try:
        ordner = os.path.dirname(datei)
        os.makedirs(ordner, 0o700, exist_ok=True)
        ersetze_datei(datei, text + "\n", 0o600)
    except OSError:
        return False
    _geschrieben = (datei, text)
    return True


def entferne() -> None:
    """Clean exit of the service: removes status.json, unless another process has written it since."""
    global _geschrieben
    _geschrieben = None
    datei = paths.status_datei()
    inhalt = _lade(datei)
    if inhalt is not None and inhalt.get("pid") != os.getpid():
        return
    try:
        os.unlink(datei)
    except OSError:
        pass


# ---------------------------------------------------------------- everybody else reads

def _lade(datei):
    try:
        inhalt = json.loads(lies_text(datei) or "")
    except ValueError:
        return None
    return inhalt if isinstance(inhalt, dict) else None


def lies():
    """The parsed file, None when it is missing or damaged or its writer is not running any more.

    'devices' is always a dict of dicts, 'applied' a tuple that compares with config.marke()."""
    inhalt = _lade(paths.status_datei())
    if inhalt is None:
        return None
    pid = inhalt.get("pid")
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0 or not host.lebt(pid):
        return None
    geraete = inhalt.get("devices")
    inhalt["devices"] = ({k: v for k, v in geraete.items() if isinstance(v, dict)}
                         if isinstance(geraete, dict) else {})
    angewendet = inhalt.get("applied")
    inhalt["applied"] = tuple(angewendet) if isinstance(angewendet, list) else ()
    return inhalt


def kanal(status, geraet_id, kanal_id) -> dict:
    """The entry of a channel ('lcd' for the display) in the result of lies(); {} when there is none."""
    geraet = ((status or {}).get("devices") or {}).get(geraet_id) or {}
    if kanal_id == "lcd":
        eintrag = geraet.get("lcd")
    else:
        kanaele = geraet.get("channels")
        eintrag = kanaele.get(kanal_id) if isinstance(kanaele, dict) else None
    return eintrag if isinstance(eintrag, dict) else {}


# ---------------------------------------------------------------- texts

EINRICHTEN = N_("no write access: run cpuinfo --setup")
NEU_ANMELDEN = N_("log out and back in (or reboot) to activate the new group")
TREIBER = N_("this driver does not allow control on this board")

TEXTE = {
    "not_found": N_("device not found"),
    "no_permission": EINRICHTEN,
    "relogin_needed": NEU_ANMELDEN,
    "write_failed": N_("the device did not accept the value"),
    "not_controllable": N_("this device is only monitored"),
    "needs_all": N_("this device switches all fans at once: set every fan of it, or none"),
    "already_manual": N_("already in manual mode (BIOS setting or another program): confirm the takeover first"),
    "legacy_unit": N_("run cpuinfo --install to update the service"),
    "conflict": N_("another program keeps changing this channel, cpuinfo has let go of it"),
    "sensor_lost": N_("temperature sensor lost: running at 100 %"),
    "overtemp": N_("CPU too hot: all controlled fans run at 100 %"),
    "fan_stalled": N_("the fan stands still although it should turn: running at 100 %"),
    "liquidctl_missing": N_("liquidctl is missing: run cpuinfo --install-deps"),
    "liquidctl_old": N_("this device needs a newer liquidctl: run cpuinfo --install-deps"),
    "deps_stale": N_("run cpuinfo --install-deps"),
    "lcd_unreachable": N_("the display does not answer"),
    "no_image": N_("no image chosen for the display"),
    "pillow_missing": N_("Pillow is missing: run cpuinfo --install-deps"),
    "no_font": N_("no usable font for the display: install DejaVu Sans"),
}
# not_controllable: detail is a result of modell.Geraet.sperre()
GRUENDE = {
    "no_write_bit": TREIBER,
    "no_fan": N_("the hub detects no fan on this connector"),
    "fan_control": N_("the module thinkpad_acpi must be loaded with fan_control=1"),
    "kernel_thermal": N_("the kernel already controls this fan by temperature"),
}


def text(code, detail="", geraet=None, kanal=None) -> str:
    """Translated sentence for a code of the status file.

    geraet and kanal (modell.Geraet, modell.Kanal) let no_permission name the actual obstacle."""
    detail = str(detail or "").strip()
    if code == "no_permission" and geraet is not None and kanal is not None:
        return i18n.uebersetze(schreibrecht(geraet, kanal))
    if code == "not_controllable" and detail in GRUENDE:
        return i18n.uebersetze(GRUENDE[detail])
    if code == "conflict" and detail:
        return i18n._("{program} is running and controls fans too", program=detail)
    if code == "write_failed" and detail:
        return i18n._("the device did not accept the value ({detail})", detail=detail)
    vorlage = TEXTE.get(code)
    if vorlage is None:                 # written by a newer service
        return f"{code}: {detail}" if detail else str(code)
    return i18n.uebersetze(vorlage)


def schreibrecht(geraet, kanal) -> str:
    """Why this process cannot write a channel: the msgid EINRICHTEN, NEU_ANMELDEN or TREIBER.

    Without any write bit the driver itself refuses, and no rule of --setup can change that."""
    if not kanal.treiber_schreibt:
        return TREIBER
    if not regel_vorhanden(geraet, kanal):
        return EINRICHTEN
    eigene, namen = host.gruppen()
    gruppe = namen.get(GRUPPE)
    if gruppe is not None and gruppe not in eigene:
        for pfad in geraet.schreibdateien(kanal):
            if not host.darf_schreiben(pfad):
                try:
                    if os.stat(pfad).st_uid != host.uid():
                        return NEU_ANMELDEN
                except OSError:
                    continue
    return EINRICHTEN                   # the rule is there but did not take effect: --setup applies it again


def regel_vorhanden(geraet, kanal) -> bool:
    """True when the rules file of --setup names this channel of this device."""
    inhalt = lies_text(f"{paths.ETC}/{REGELDATEI}")
    if not inhalt:
        return False
    treffer = re.search(r"@usb-([0-9a-f]{4}):([0-9a-f]{4})", geraet.id)
    stelle = re.sub(r"[~]\d+$", "", geraet.id.partition("@")[2])       # the suffix of a second chip of one device
    datei = re.compile(rf"(?<![\w*])pwm{kanal.nr}(?![\w*])")
    for zeile in inhalt.replace("\\\n", " ").splitlines():
        if zeile.lstrip().startswith("#") or f'ATTR{{name}}=="{geraet.name}"' not in zeile:
            continue
        if treffer:
            passt = (f'ATTRS{{idVendor}}=="{treffer[1]}"' in zeile
                     and f'ATTRS{{idProduct}}=="{treffer[2]}"' in zeile)
        else:
            passt = "KERNELS==" not in zeile or f'KERNELS=="{stelle}"' in zeile
        if passt and datei.search(zeile):
            return True
    return False
