"""Driver table: what each hwmon driver can do, how a channel is taken over and given back."""
# i18n: done

from __future__ import annotations

import os
from collections import namedtuple

from .. import i18n, paths
from ..i18n import N_
from ..sysfs import lies, lies_zahl


# Not typing.NamedTuple: loading typing takes 3 ms and 1 MB, also in the service.
_FELDER = {         # field -> default
    "stufen": None,             # raw pwm values the device knows; a duty is rounded up to the next one
    "regelbar": True,           # False: monitoring only unless the device config has "force": true
    "periode": 2.0,             # minimum seconds between two control cycles
    "min_schritt": 1,           # minimum change in percent points before a new duty is written
    "wachhund": None,           # 'nct6687d' | 'thinkpad'
    "hinweise": (),             # codes for the take-over dialog and --list-devices, see hinweis_text()
    "erprobt": "untested",      # 'verified' | 'untested' | 'monitor'
    "voraussetzung": None,      # 'fan_detected' (pwmN_enable must read 1) | 'fan_control' (module option)
    "freigabe_pwm": 255,        # raw pwm on release when the value at takeover could not be read
    "pwm_echt": True,           # False: pwmN reads back a host-side cache, not the device
    "alle_kanaele": False,      # one pwm write sends the values of all channels
    "pwm_einzeln": False,       # reading a pwmN is slow: at most one per measurement
    "messpause": 0.0,           # minimum seconds between two measurements
}


class Treiber(namedtuple("Treiber", ["anzeige", "art", "enable_manuell", "enable_auto", "enable_lesbar",
                                     "global_enable", *_FELDER], defaults=(True, False, *_FELDER.values()))):
    """One row. Every value was checked against the kernel source or documentation of the driver
    (nct6687d: the source of the out-of-tree module); what could not be checked is not in the table.

    anzeige         display name (msgid), may use {chip}
    art             'kurve_geraet' | 'auto_restore' | 'manual_only' | 'readonly'
    enable_manuell  written to pwmN_enable to take over; None: enable is never written
    enable_auto     written on release when no better value was read at takeover
    enable_lesbar   False: pwmN_enable is never read
    global_enable   pwm1_enable switches all fans: all pwm channels or none
    The other fields are explained in _FELDER."""
    __slots__ = ()

    @property
    def nur_gemeinsam(self) -> bool:
        """True when one channel cannot be controlled without touching the others."""
        return self.global_enable or self.alle_kanaele


HAUPTPLATINE = N_("Motherboard ({chip})")
AQUA = dict(enable_manuell=None, enable_auto=None, periode=10.0, min_schritt=5, pwm_einzeln=True,
            hinweise=("device_config",))
THINKPAD_STUFEN = (0, 36, 72, 109, 145, 182, 218, 255)      # firmware levels 0-7


def _nur_lesbar(anzeige) -> Treiber:
    return Treiber(anzeige, "readonly", None, None, regelbar=False, erprobt="monitor")


def _kraken(anzeige, erprobt="untested") -> Treiber:
    return Treiber(anzeige, "kurve_geraet", 1, 2, erprobt=erprobt)


# (driver links or None = any, also an unreadable one; hwmon names, 'x*' = every name starting with x; row).
# The first match counts, so rows that need a certain driver stand before those that do not.
TABELLE = (
    # nzxt-kraken3: pwm1 = pump, pwm2 = fan, tempK_auto_point1-40_pwm for 20-59 degrees liquid, enable 2 = curve
    (None, ("kraken2023",), _kraken("NZXT Kraken 2023", "verified")),
    (None, ("kraken2023elite",), _kraken("NZXT Kraken 2023 Elite")),
    (None, ("kraken2024elite",), _kraken("NZXT Kraken 2024 Elite")),
    (None, ("z53",), _kraken("NZXT Kraken Z")),
    (None, ("x53",), _kraken("NZXT Kraken X")),             # pump only

    # no pwm at all, or pwm attributes that nobody may write
    (None, ("kraken2",), _nur_lesbar("NZXT Kraken X (2017)")),
    (None, ("waterforce",), _nur_lesbar("Gigabyte AORUS Waterforce")),
    (None, ("corsairpsu",), _nur_lesbar(N_("Power supply (Corsair)"))),
    (None, ("asusec", "asus_wmi_sensors", "gigabyte_wmi"), _nur_lesbar(N_("Motherboard sensors ({chip})"))),
    (None, ("aquastreamxt", "aquastreamultimate", "leakshield", "highflownext", "highflow", "farbwerk",
            "farbwerk360"), _nur_lesbar("Aquacomputer {chip}")),

    # pwm1_enable exists on the Ryujin III only (2 = follow the board header); without it: manual_only
    (None, ("rog_ryujin",), Treiber("ASUS ROG Ryujin", "auto_restore", 1, 2)),

    # pwmN_enable tells whether a fan was detected (1) or not (0). The file mode is 0644, but the driver
    # rejects every change: it is read, never written.
    (None, ("nzxtsmart2",), Treiber("NZXT Smart Device V2 / RGB & Fan Controller", "manual_only", None, None,
                                    voraussetzung="fan_detected")),
    # pwmN can be read only after it was written; until then the hub runs its own curve
    (None, ("corsaircpro",), Treiber("Corsair Commander Pro", "manual_only", None, None, hinweise=("hub_mode",))),
    # every pwm access transfers the control report of the whole device; writes land in its stored settings
    (None, ("d5next",), Treiber("Aquacomputer D5 Next", "manual_only", **AQUA)),
    (None, ("octo",), Treiber("Aquacomputer Octo", "manual_only", **AQUA)),
    (None, ("quadro",), Treiber("Aquacomputer Quadro", "manual_only", **AQUA)),
    # ... and on the aquaero also re-points the control source of the fan and sets its power limits
    (None, ("aquaero",), Treiber("Aquacomputer Aquaero", "manual_only",
                                 **dict(AQUA, hinweise=("device_config", "aquaero"), regelbar=False))),
    # pwmN is a cache of the driver that starts at 102; every write sends all ten channels
    (None, ("arctic_fan",), Treiber("ARCTIC Fan Controller", "manual_only", None, None, freigabe_pwm=102,
                                    pwm_echt=False, alle_kanaele=True)),

    # nct6775-i2c (chips behind a BMC) drops every write except the bank selection
    (("nct6775-i2c",), ("nct6*",), _nur_lesbar(HAUPTPLATINE)),
    (("nct6775",), ("nct6*",), Treiber(HAUPTPLATINE, "auto_restore", 1, 5)),
    # out-of-tree nct6687d and mainline nct6683 register the same names: the driver link decides
    (("nct6687",), ("nct6687", "nct6686", "nct6683"), Treiber(HAUPTPLATINE, "auto_restore", 1, 2,
                                                              wachhund="nct6687d")),
    (None, ("nct6683", "nct6686", "nct6687"), Treiber(HAUPTPLATINE, "auto_restore", 1, 2)),
    (("it87",), ("it8*",), Treiber(HAUPTPLATINE, "auto_restore", 1, 2)),
    (("f71882fg",), ("f71*", "f81*", "f8000"), Treiber(HAUPTPLATINE, "auto_restore", 1, 2)),

    # pwm1_enable only selects what happens to the regulator at pwm 0: never written
    (None, ("pwmfan",), Treiber(N_("Fan (pwm-fan)"), "manual_only", None, None)),
    # firmware calls are slow and stop the CPU for a moment: measured and controlled every 5 s only
    (None, ("dell_smm",), Treiber(N_("Laptop fan (Dell)"), "auto_restore", 1, 2, enable_lesbar=False,
                                  global_enable=True, stufen=(0, 128, 255), regelbar=False, periode=5.0,
                                  hinweise=("smm",), messpause=5.0)),
    (None, ("thinkpad",), Treiber(N_("Laptop fan (ThinkPad)"), "auto_restore", 1, 2, stufen=THINKPAD_STUFEN,
                                  regelbar=False, periode=5.0, wachhund="thinkpad", voraussetzung="fan_control")),
    (None, ("cros_ec",), Treiber(N_("Laptop fan (Chromebook)"), "auto_restore", 1, 2, regelbar=False)),
)

# Everything else that has a pwmN: only with "force", and only the value read at takeover is written back.
UNBEKANNT = Treiber("{name}", "auto_restore", 1, None, regelbar=False)


HINWEISE = {
    "manual_only": N_("This device has no automatic mode. When cpuinfo stops, the channel returns to the speed it "
                      "has now, or to full speed."),
    "device_config": N_("This overwrites the fan configuration stored in the device (as set with aquasuite). It is "
                        "not reverted."),
    "hub_mode": N_("The hub currently runs its own fan curve. After cpuinfo that curve is gone until the hub is "
                   "power-cycled."),
    "smm": N_("Laptop fan control through the BIOS interface can cause short freezes, switches all fans at once and "
              "knows only a few speed steps."),
    "already_manual": N_("This channel is already in manual mode (BIOS setting or another program). When cpuinfo "
                         "stops it will be switched to the chip's automatic mode."),
    "untested": N_("Control of this device has not been tested by the developers."),
    "aquaero": N_("The Aquaero assigns its fans to controllers of its own. Writing a speed replaces that "
                  "assignment."),
    "kernel_thermal": N_("The kernel already controls this fan by temperature."),
    "fan_control": N_("Fan control is switched off in the thinkpad_acpi module. It needs the module option "
                      "fan_control=1."),
}


def hinweis_text(code) -> str:
    """Translated sentence of a code of Treiber.hinweise or Geraet.bedenken(); '' for an unknown code."""
    text = HINWEISE.get(code)
    return i18n.uebersetze(text) if text else ""


def anzeigename(zeile, chip_name) -> str:
    """Translated display name of a device with this row."""
    return i18n.uebersetze(zeile.anzeige, chip=chip_name.upper(), name=chip_name)


def _passt(name, muster) -> bool:
    return name.startswith(muster[:-1]) if muster.endswith("*") else name == muster


def nach_name(verweis, name) -> Treiber:
    """The row for a driver link (None: unreadable) and a hwmon name, before the device itself is looked at."""
    for verweise, namen, zeile in TABELLE:
        if (verweise is None or verweis in verweise) and any(_passt(name, muster) for muster in namen):
            return zeile
    return UNBEKANNT


# ---------------------------------------------------------------- what only the present device can tell

def modus(pfad) -> int:
    """Permission bits of a file, 0 when it is not there."""
    try:
        return os.stat(pfad).st_mode & 0o777
    except OSError:
        return 0


def _kuehlgeraete():
    """(type, directory) of the kernel's thermal cooling devices."""
    basis = f"{paths.SYS}/class/thermal"
    try:
        namen = os.listdir(basis)
    except OSError:
        return
    for name in sorted(namen):
        if name.startswith("cooling_device"):
            yield lies(f"{basis}/{name}/type", ""), f"{basis}/{name}"


def _dell(chip, zeile) -> Treiber:
    """The number of speed steps, and which of the driver's two ways of switching the mode is present."""
    hoechste = next((lies_zahl(f"{pfad}/max_state", 0) for art, pfad in _kuehlgeraete()
                     if art.startswith("dell-smm-fan")), 0)
    if 1 <= hoechste <= 255:
        schritt = -(-255 // hoechste)
        zeile = zeile._replace(stufen=tuple(min(255, i * schritt) for i in range(hoechste + 1)))
    if any(modus(f"{chip.pfad}/pwm{n}_enable") & 0o444 for n in chip.pwms):
        zeile = zeile._replace(enable_lesbar=True, global_enable=False)     # one readable switch per fan
    return zeile


def _kernel_regelt(chip) -> bool:
    """True when a pwm-fan serves (or may serve) as a cooling device of the kernel's thermal framework."""
    return (any(art == "pwm-fan" for art, _ in _kuehlgeraete())
            or os.path.exists(f"{chip.pfad}/device/of_node/cooling-levels"))


def zeile(chip) -> Treiber:
    """The row that applies to a present chip (hwmon.Chip)."""
    ergebnis = nach_name(chip.treiber, chip.name)
    if chip.name == "dell_smm":
        ergebnis = _dell(chip, ergebnis)
    elif chip.name == "pwmfan" and _kernel_regelt(chip):
        ergebnis = ergebnis._replace(regelbar=False, hinweise=ergebnis.hinweise + ("kernel_thermal",))
    if ergebnis.art != "readonly" and not any(modus(f"{chip.pfad}/pwm{n}") & 0o222 for n in chip.pwms):
        ergebnis = ergebnis._replace(art="readonly", regelbar=False, erprobt="monitor")
    return ergebnis


# ---------------------------------------------------------------- duty and raw value

def roh(zeile, prozent) -> int:
    """Raw pwm value (0-255) for a duty in percent; rounded up to the next step the device knows."""
    wert = max(0, min(255, round(prozent * 255 / 100)))
    if zeile.stufen:
        wert = next((stufe for stufe in zeile.stufen if stufe >= wert), zeile.stufen[-1])
    return wert
