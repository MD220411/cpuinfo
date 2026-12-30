"""Restore state: how every channel that is in our hands is given back, also after a crash."""
# i18n: done

from __future__ import annotations

import errno
import json
import os
import re
import time

from .. import host, paths
from ..sysfs import ersetze_datei, lies, lies_zahl, schreibe

VERSION = 2
VERSUCHE = 3            # attempts to write one record back before it counts as failed
PAUSE = 0.05            # seconds between them; only after an error
MANUELL = 1             # pwmN_enable of a channel that nobody regulates, the same for every driver
WACHHUND = "fan_control_watchdog"       # nct6687d: one lease for all channels of the chip
# The state file decides which attributes are written: nothing but these names and small numbers is accepted.
_DATEI = re.compile(r"(pwm[0-9]{1,2}(_enable)?|temp[0-9]{1,2}_auto_point[0-9]{1,2}_pwm|fan_control_watchdog)\Z")
_WERT = re.compile(r"[0-9]{1,3}\Z")
_HID = re.compile(r"([0-9A-Fa-f]{4}:[0-9A-Fa-f]{4}:[0-9A-Fa-f]{4})\.[0-9A-Fa-f]{4}\Z")


class Fort(Exception):
    """The device of a record is unplugged: without power it has forgotten what we told it."""


def schluessel(eintrag) -> tuple:
    """What a record is about. Two records with the same key never exist at the same time."""
    art = eintrag.get("backend")
    if art == "lcd":
        return art, eintrag.get("usb"), eintrag.get("ort")
    if art == "liquidctl":
        return art, eintrag.get("usb"), eintrag.get("ort"), eintrag.get("kanal")
    return "hwmon", eintrag.get("device_path"), eintrag.get("nr")


def _laden() -> list:
    """Records of this boot. After a reboot the firmware is in control again and old records mean nothing."""
    try:
        inhalt = json.loads(lies(paths.fan_state_datei()) or "")
    except ValueError:
        return []
    if not isinstance(inhalt, dict) or inhalt.get("boot_id") != host.boot_id():
        return []
    kanaele = inhalt.get("channels")
    return [e for e in kanaele if isinstance(e, dict)] if isinstance(kanaele, list) else []


def _sichern(eintraege) -> bool:
    datei = paths.fan_state_datei()
    if paths.NUR_LESEN:
        return False
    try:
        if not eintraege:
            try:
                os.unlink(datei)
            except FileNotFoundError:
                pass
            return True
        os.makedirs(os.path.dirname(datei), 0o700, exist_ok=True)
        text = json.dumps({"version": VERSION, "boot_id": host.boot_id(), "channels": eintraege}, indent=1)
        ersetze_datei(datei, text + "\n", 0o600, sync=True)
    except OSError:
        return False
    return True


def offen() -> list:
    """Records of this boot: everything that has not been given back yet."""
    return _laden()


def merke(eintrag, ersetzen=False) -> bool:
    """Notes how to give something back, before it is touched. True when that is safely on disk.

    A record that exists is not replaced: after a crash the device shows our own values, and only the first
    record knows the original ones. A device that came back under another path keeps its record. ersetzen is for
    records that say what we want ourselves (the curve of a Kraken while it is being uploaded)."""
    eintraege = _laden()
    neu = schluessel(eintrag)
    for stelle, alt in enumerate(eintraege):
        if schluessel(alt) == neu:
            if not ersetzen or alt == eintrag:
                return True
            eintraege[stelle] = eintrag
            return _sichern(eintraege)
        if (neu[0] == "hwmon" and alt.get("backend") == "hwmon" and alt.get("device") == eintrag.get("device")
                and alt.get("nr") == eintrag.get("nr") and not os.path.isdir(f"{paths.ROOT}{alt.get('device_path')}")):
            alt["device_path"] = eintrag.get("device_path")
            return _sichern(eintraege)
    return _sichern(eintraege + [eintrag])


def vergiss(eintrag, nr=None) -> None:
    """Removes the record of a hwmon channel (device_path, nr), or the one with the key of this record."""
    weg = schluessel(eintrag) if isinstance(eintrag, dict) else ("hwmon", eintrag, nr)
    eintraege = _laden()
    rest = [e for e in eintraege if schluessel(e) != weg]
    if len(rest) != len(eintraege):
        _sichern(rest)


# ---------------------------------------------------------------- giving back

def _ordner(eintrag):
    """The hwmon directory of a record as it is now, None when the device is not there."""
    pfad = eintrag.get("device_path")
    if not isinstance(pfad, str) or not pfad.startswith("/") or ".." in pfad.split("/"):
        return None
    geraet = paths.ROOT + pfad
    if not geraet.startswith(paths.SYS + "/"):
        return None
    name = eintrag.get("hwmon_name")
    if not os.path.isdir(geraet):
        # The kernel counts up the last part of a HID device whenever it finds the device again.
        treffer = _HID.match(os.path.basename(geraet))
        eltern = os.path.dirname(geraet)
        try:
            nachbarn = [n for n in os.listdir(eltern) if treffer and n.startswith(treffer[1] + ".")]
        except OSError:
            nachbarn = []
        if len(nachbarn) != 1:
            return None
        geraet = f"{eltern}/{nachbarn[0]}"
    if lies(f"{geraet}/name") == name and os.path.basename(geraet).startswith("hwmon"):
        return geraet           # a chip without a parent device
    try:
        namen = sorted(n for n in os.listdir(f"{geraet}/hwmon") if n.startswith("hwmon"))
    except OSError:
        return None
    namen.sort(key=lambda n: n != eintrag.get("hwmon"))
    return next((f"{geraet}/hwmon/{n}" for n in namen if lies(f"{geraet}/hwmon/{n}/name") == name), None)


def _ausgesteckt(eintrag) -> bool:
    """True when the USB device behind a record has left the bus altogether."""
    pfad = eintrag.get("device_path")
    if not isinstance(pfad, str) or not _HID.match(os.path.basename(pfad)):
        return False
    return not os.path.isdir(os.path.dirname(os.path.dirname(paths.ROOT + pfad)))


def _paare(liste) -> list:
    """[(file name, value)] of 'ziel' or 'sonst'. Raises ValueError for anything that we would never write."""
    ergebnis = []
    for paar in liste or ():
        name, wert = paar
        name, wert = str(name), str(wert)
        if not _DATEI.match(name) or not _WERT.match(wert) or int(wert) > 255:
            raise ValueError(f"{name}={wert}")
        ergebnis.append((name, wert))
    return ergebnis


def _schreibe_alle(ordner, paare) -> None:
    """Writes in order. A chip that silently stays in manual mode is an error too."""
    for name, wert in paare:
        schreibe(f"{ordner}/{name}", wert)
        if name.endswith("_enable") and int(wert) != MANUELL and lies_zahl(f"{ordner}/{name}") == MANUELL:
            raise OSError(errno.EIO, f"{name} stays in manual mode")


def _hwmon_zurueck(eintrag, geteilt) -> None:
    """Raises Fort, OSError or ValueError. After a failure the channel runs at full speed if that is possible.

    geteilt: other channels of the chip are still controlled. Then its watchdog stays armed for them."""
    ziel, sonst = _paare(eintrag.get("ziel")), _paare(eintrag.get("sonst"))
    if geteilt:
        ziel = [paar for paar in ziel if paar[0] != WACHHUND]
    ordner = _ordner(eintrag)
    if ordner is None:
        if _ausgesteckt(eintrag):
            raise Fort
        raise OSError(errno.ENODEV, "device not found")
    fehler = None
    for versuch in range(VERSUCHE):
        if versuch:
            time.sleep(PAUSE)
        try:
            _schreibe_alle(ordner, ziel)
            return
        except OSError as einer:
            fehler = einer
    try:
        _schreibe_alle(ordner, sonst)
    except OSError:
        pass
    raise fehler


def _zurueck(eintrag, geteilt) -> None:
    art = eintrag.get("backend")
    if art == "hwmon":
        _hwmon_zurueck(eintrag, geteilt)
    elif art == "liquidctl":
        from . import liquid
        liquid.zuruecksetzen(eintrag)
    elif art == "lcd":
        from . import lcd
        lcd.zuruecksetzen(eintrag)
    else:
        raise ValueError(f"unknown backend {art}")


def wiederherstellen(nur=None) -> list:
    """Gives everything back that has a record and forgets what succeeded.

    nur: a function that is asked for every record. Returns the failures as [(record, text)]; their records stay
    for the next attempt. Fans come before displays."""
    eintraege = _laden()
    betroffen = [e for e in eintraege if nur is None or nur(e)]
    reihenfolge = {"hwmon": 0, "liquidctl": 1}
    betroffen.sort(key=lambda e: reihenfolge.get(e.get("backend"), 2))
    fehler = []
    for eintrag in betroffen:
        geteilt = any(e is not eintrag and e.get("device_path") == eintrag.get("device_path") for e in eintraege)
        try:
            _zurueck(eintrag, geteilt)
        except Fort:
            pass
        except Exception as problem:        # one odd device must not keep the others from being given back
            text = getattr(problem, "strerror", None) or str(problem) or type(problem).__name__
            fehler.append((eintrag, text))
            continue
        eintraege = [e for e in eintraege if e is not eintrag]
        _sichern(eintraege)                 # at once: the next device may hang
    return fehler


def name(eintrag) -> str:
    """How a record is called in messages: '<device id> pwm2'."""
    art = eintrag.get("backend")
    if art == "hwmon":
        return f"{eintrag.get('device')} pwm{eintrag.get('nr')}"
    return f"{eintrag.get('device') or eintrag.get('usb')} {eintrag.get('kanal') or 'display'}"
