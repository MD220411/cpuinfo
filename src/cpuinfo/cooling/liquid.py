"""Coolers and hubs without a kernel driver, reached through liquidctl; only the service opens them."""
# i18n: done

from __future__ import annotations

import os
import re
import time
from collections import namedtuple

from .. import hwmon, paths
from ..sysfs import lies
from . import kurven
from .modell import Geraet, Kanal
from .treiber import Treiber

ABFRAGE = 2.0           # seconds between two status requests
PAUSE = 10.0            # after an error, before the device is opened again
LUEFTER_BODEN = 40      # fans that only run at what we last wrote: never slower, in case we die
FREIGABE_LUEFTER, FREIGABE_PUMPE = 60, 100      # fixed duty on release, the device has no automatic mode
PUMPE_690LC = {"quiet": 60, "normal": 80, "cool": 100}      # pump of the Asetek 690LC: a fixed duty, at least 60 %


# One driver of liquidctl. Read in the source of liquidctl 1.16.0; nothing was tested on hardware.
#   modul    liquidctl.driver.<modul>, None: never opened
#   klasse   its class
#   steuern  how it is controlled: 'kraken' | '690lc' | 'pro' | 'platinum' | 'fest', '' for monitoring only
#   pumpe    names of its pump modes for quiet, normal and cool
#   ab       first version of liquidctl that is good enough
Familie = namedtuple("Familie", "modul klasse steuern pumpe ab", defaults=("", (), (1, 16)))


KRAKEN = Familie("kraken3", "KrakenZ3", "kraken", ab=(1, 14))
HYDRO_690LC = Familie("asetek", "Hydro690Lc", "690lc")
HYDRO_PRO = Familie("asetek_pro", "HydroPro", "pro", ("quiet", "balanced", "performance"))
HYDRO_PLATINUM = Familie("hydro_platinum", "HydroPlatinum", "platinum", ("quiet", "balanced", "extreme"))
LIAN_LI = Familie("lianli_uni", "LianLiUni", "fest")
# liquidctl calls its own driver broken, and a fixed duty lands in the settings stored in the device.
COMMANDER_CORE = Familie("commander_core", "CommanderCore")
COOLIT = Familie("coolit", "Coolit")
# The EVGA CLC and the NZXT Kraken X31 to X61 share one USB id. What the driver of the one sends can block the
# other until it is without power, and nothing tells them apart: shown, never opened.
NIE_OEFFNEN = Familie(None, "")

# (vendor, product) -> (family, first part of the id, name, number of fans). A device that has a kernel driver
# is not looked up here.
NUR_LIQUIDCTL = {
    (0x1E71, 0x3008): (KRAKEN, "krakenz", "NZXT Kraken Z", 1),
    (0x1E71, 0x300E): (KRAKEN, "kraken2023", "NZXT Kraken 2023", 1),
    (0x1E71, 0x300C): (KRAKEN, "kraken2023elite", "NZXT Kraken 2023 Elite", 1),
    (0x1E71, 0x3012): (KRAKEN._replace(ab=(1, 15)), "kraken2024elite", "NZXT Kraken 2024 Elite", 1),
    (0x1E71, 0x3014): (KRAKEN._replace(ab=(1, 16)), "kraken2024plus", "NZXT Kraken 2024 Plus", 1),
    (0x1B1C, 0x0C02): (HYDRO_690LC, "hydro690lc", "Corsair Hydro H80i GT", 1),
    (0x1B1C, 0x0C03): (HYDRO_690LC, "hydro690lc", "Corsair Hydro H100i GTX", 1),
    (0x1B1C, 0x0C07): (HYDRO_690LC, "hydro690lc", "Corsair Hydro H110i GTX", 1),
    (0x1B1C, 0x0C08): (HYDRO_690LC, "hydro690lc", "Corsair Hydro H80i v2", 1),
    (0x1B1C, 0x0C09): (HYDRO_690LC, "hydro690lc", "Corsair Hydro H100i v2", 1),
    (0x1B1C, 0x0C0A): (HYDRO_690LC, "hydro690lc", "Corsair Hydro H115i", 1),
    (0x1B1C, 0x0C12): (HYDRO_PRO, "hydropro", "Corsair Hydro H150i Pro", 3),
    (0x1B1C, 0x0C13): (HYDRO_PRO, "hydropro", "Corsair Hydro H115i Pro", 2),
    (0x1B1C, 0x0C15): (HYDRO_PRO, "hydropro", "Corsair Hydro H100i Pro", 2),
    (0x1B1C, 0x0C17): (HYDRO_PLATINUM, "hydroplatinum", "Corsair Hydro H115i Platinum", 2),
    (0x1B1C, 0x0C18): (HYDRO_PLATINUM, "hydroplatinum", "Corsair Hydro H100i Platinum", 2),
    (0x1B1C, 0x0C19): (HYDRO_PLATINUM, "hydroplatinum", "Corsair Hydro H100i Platinum SE", 2),
    (0x1B1C, 0x0C20): (HYDRO_PLATINUM, "hydroplatinum", "Corsair Hydro H100i Pro XT", 2),
    (0x1B1C, 0x0C21): (HYDRO_PLATINUM, "hydroplatinum", "Corsair Hydro H115i Pro XT", 2),
    (0x1B1C, 0x0C22): (HYDRO_PLATINUM, "hydroplatinum", "Corsair Hydro H150i Pro XT", 3),
    (0x1B1C, 0x0C29): (HYDRO_PLATINUM, "hydroplatinum", "Corsair Hydro H60i Pro XT", 2),
    (0x1B1C, 0x0C35): (HYDRO_PLATINUM, "hydroplatinum", "Corsair iCUE H100i Elite RGB", 2),
    (0x1B1C, 0x0C36): (HYDRO_PLATINUM, "hydroplatinum", "Corsair iCUE H115i Elite RGB", 2),
    (0x1B1C, 0x0C37): (HYDRO_PLATINUM, "hydroplatinum", "Corsair iCUE H150i Elite RGB", 3),
    (0x1B1C, 0x0C40): (HYDRO_PLATINUM, "hydroplatinum", "Corsair iCUE H100i Elite RGB", 2),
    (0x1B1C, 0x0C41): (HYDRO_PLATINUM, "hydroplatinum", "Corsair iCUE H150i Elite RGB", 3),
    (0x0CF2, 0x7750): (LIAN_LI, "lianliuni", "Lian Li Uni SL", 4),
    (0x0CF2, 0xA100): (LIAN_LI, "lianliuni", "Lian Li Uni SL", 4),
    (0x0CF2, 0xA101): (LIAN_LI, "lianliuni", "Lian Li Uni AL", 4),
    (0x0CF2, 0xA102): (LIAN_LI, "lianliuni", "Lian Li Uni SL-Infinity", 4),
    (0x0CF2, 0xA103): (LIAN_LI, "lianliuni", "Lian Li Uni SL V2", 4),
    (0x0CF2, 0xA104): (LIAN_LI, "lianliuni", "Lian Li Uni AL V2", 4),
    (0x0CF2, 0xA105): (LIAN_LI, "lianliuni", "Lian Li Uni SL V2", 4),
    (0x1B1C, 0x0C1C): (COMMANDER_CORE, "commandercore", "Corsair Commander Core", 0),
    (0x1B1C, 0x0C2A): (COMMANDER_CORE, "commandercore", "Corsair Commander Core XT", 0),
    (0x1B1C, 0x0C32): (COMMANDER_CORE, "commandercore", "Corsair Commander ST", 0),
    (0x1B1C, 0x0C04): (COOLIT, "coolit", "Corsair Hydro H110i", 0),
    (0x2433, 0xB200): (NIE_OEFFNEN, "asetek690lc", "Asetek 690LC", 0),
}
LCD = {0x3008: (320, 320), 0x300E: (240, 240), 0x300C: (640, 640), 0x3012: (640, 640), 0x3014: (240, 240)}
_ID = re.compile(r"@usb-([0-9a-f]{4}):([0-9a-f]{4})")
_LUEFTER = re.compile(r"fan\s*([0-9]*)", re.I)


def _lcd_modul():
    from . import lcd           # also the way to liquidctl: private venv, error codes, no real device in a fixture
    return lcd


def _fehler(code, detail=""):
    return _lcd_modul().LcdFehler(code, detail)


def _hat_kernel_treiber(usb) -> bool:
    return any(chip.usb == usb for chip in hwmon.scan())


def _usb_geraete() -> list:
    """[((vendor, product), port, serial number or None)] of the devices in NUR_LIQUIDCTL that are plugged in."""
    basis = f"{paths.SYS}/bus/usb/devices"
    try:
        namen = sorted(n for n in os.listdir(basis) if ":" not in n)
    except OSError:
        return []
    gefunden = []
    for name in namen:
        try:
            usb = int(lies(f"{basis}/{name}/idVendor", ""), 16), int(lies(f"{basis}/{name}/idProduct", ""), 16)
        except ValueError:
            continue
        if usb in NUR_LIQUIDCTL:
            gefunden.append((usb, name, lies(f"{basis}/{name}/serial") or None))
    return gefunden


def kennt(geraet_id) -> bool:
    """True when a device id is one of a device in the table."""
    treffer = _ID.search(geraet_id or "")
    return treffer is not None and (int(treffer[1], 16), int(treffer[2], 16)) in NUR_LIQUIDCTL


def geraete(cfg=None) -> list:
    """The devices that are plugged in and have no kernel driver. Opens nothing and does not load liquidctl."""
    liste, vergeben = [], set()
    for usb, port, seriennummer in _usb_geraete():
        if _hat_kernel_treiber(usb):
            continue
        kurz = _lcd_modul()._kurz(seriennummer)
        ort = kurz if kurz and (usb, kurz) not in vergeben else "@" + port
        vergeben.add((usb, ort))
        geraet = LiquidGeraet(usb, ort)
        geraet.einstellen(cfg)
        liste.append(geraet)
    return liste


def _objekt(usb, ort, familie):
    """The connected driver object of liquidctl. Raises LcdFehler or anything that liquidctl raises."""
    lcd = _lcd_modul()
    if _hat_kernel_treiber(usb):
        raise _fehler("not_controllable", "a kernel driver has taken over this device")
    if familie.modul is None:
        raise _fehler("not_controllable")
    if not any(gefunden[0] == usb for gefunden in _usb_geraete()):
        raise _fehler("not_found")
    modul, _version = lcd.lade_liquidctl(familie.modul, familie.ab)
    gefunden = list(getattr(modul, familie.klasse).find_supported_devices())
    passend = [g for g in gefunden if (g.vendor_id, g.product_id) == usb]
    genau = [g for g in passend if _passt(g, ort)]
    geraet = genau[0] if genau else passend[0] if len(passend) == 1 else None
    for anderes in gefunden:
        if anderes is not geraet:
            lcd._schliesse(anderes)
    if geraet is None:
        raise _fehler("not_found", "several identical devices" if passend else "not found by liquidctl")
    try:
        geraet.connect()
    except BaseException:
        lcd._schliesse(geraet)
        raise
    return geraet


def _passt(geraet, ort) -> bool:
    if ort.startswith("@"):
        adresse = str(getattr(geraet, "address", "") or "")
        pfad = os.path.realpath(f"{paths.SYS}/class/hidraw/{os.path.basename(adresse)}/device")
        return ort[1:] in pfad.split("/") or adresse.split(":")[0] == ort[1:]
    return _lcd_modul()._kurz(getattr(geraet, "serial_number", None)) == ort


# ---------------------------------------------------------------- the device

class LiquidGeraet(Geraet):
    """A cooling device behind liquidctl. It is opened by messen() and the setters only after freischalten().

    A curve lands in the device, which then follows it on its own. Only the Lian Li hubs know nothing but fixed
    speeds: their channels are driven by the software curves of regler.py and have a record in the state file."""

    def __init__(self, usb, ort):
        super().__init__()
        self.usb, self.ort = usb, ort
        self.familie, kurzname, self.name, luefter = NUR_LIQUIDCTL[usb]
        self.id = f"{kurzname}@usb-{usb[0]:04x}:{usb[1]:04x}" + (ort if ort.startswith("@") else "#" + ort)
        self.backend, self.treiber = "liquidctl", "liquidctl"
        steuern = self.familie.steuern
        self.klasse = "hub" if self.familie in (LIAN_LI, COMMANDER_CORE) else "aio"
        art = "readonly" if not steuern else "manual_only" if steuern == "fest" else "kurve_geraet"
        self.zeile = Treiber(self.name, art, None, None, regelbar=bool(steuern), global_enable=steuern == "platinum",
                             pwm_echt=False, erprobt="untested" if steuern else "monitor")
        self.regelbar, self.erprobt = self.zeile.regelbar, self.zeile.erprobt
        if self.klasse == "aio" and luefter:
            self._kanal(0, "pump", "Pump")
        for nr in range(1, luefter + 1):
            if luefter == 1:
                self._kanal(nr, "fan", "Fan")
            else:       # a pump can be plugged into a hub: no label that says otherwise
                self._kanal(nr, f"fan{nr}", f"Fan {nr}" if self.klasse == "aio" else None)
        if usb[0] == 0x1E71 and usb[1] in LCD:
            self.lcd = LCD[usb[1]] + (usb[1],)
        self.fehler = None              # (code, detail) of the last attempt to talk to it
        self._frei = False              # the user selected this device: it may be opened
        self._objekt = None
        self._bereit = False            # initialize() has run on this connection
        self._modus = None              # pump mode that was set last
        self._gesetzt = set()           # channel ids that were written on this connection
        self._abfrage_ab = self._pause_bis = 0.0
        self._andere = {}               # read-only devices: channel name -> {"rpm", "duty"}
        self._anwenden()

    def _kanal(self, nr, kanal_id, label) -> None:
        kanal = Kanal(nr, label)
        kanal.id, kanal.tach = kanal_id, nr
        kanal.hat_pwm = kanal.treiber_schreibt = kanal.schreibbar = True
        kanal.art = self.zeile.art
        kanal.gesehen = False
        self.kanaele.append(kanal)

    def freischalten(self, ja) -> None:
        """Allows or forbids opening the device."""
        self._frei = bool(ja)
        if not ja:
            self.trennen()
            self.fehler = None

    def aufloesen(self) -> bool:
        return any(usb == self.usb for usb, _, _ in _usb_geraete())

    def sperre(self, kanal) -> str:
        return "" if self.familie.steuern else "monitor_only"

    def bedenken(self, kanal) -> list:
        return (["manual_only"] if kanal.art == "manual_only" else []) + ["untested"]

    # ------------------------------------------------------------ connection

    def _verbinden(self):
        if self._objekt is None:
            if not self._frei:
                raise _fehler("not_controllable", "not selected")
            self._objekt = _objekt(self.usb, self.ort, self.familie)
            self._bereit, self._modus = False, None
            self._gesetzt.clear()
        return self._objekt

    def _zum_schreiben(self):
        """The connection, ready for control. initialize() is never called for a device that is only monitored."""
        geraet = self._verbinden()
        if _hat_kernel_treiber(self.usb):
            self.trennen()
            raise _fehler("not_controllable", "a kernel driver has taken over this device")
        if not self._bereit:
            if self.familie.steuern in ("kraken", "690lc"):
                geraet.initialize()
            elif self.familie.steuern == "platinum":        # needs the pump mode before it knows any fan
                self._pumpenmodus(self._einstellung("pump"))
            self._bereit = True         # HydroPro: initialize() is nothing but the pump mode; Lian Li: it would
        return geraet                   # hand all fans to the motherboard

    def trennen(self) -> None:
        """Closes the connection. After resume or a re-plug the next access opens it again."""
        geraet, self._objekt = self._objekt, None
        self._bereit, self._modus, self._pause_bis, self._abfrage_ab = False, None, 0.0, 0.0
        self._gesetzt.clear()
        self.leeren()
        if geraet is not None:
            _lcd_modul()._schliesse(geraet)

    def neu_verbunden(self, kanal) -> bool:
        """True when the device may have forgotten this channel since it was written."""
        return kanal.id not in self._gesetzt

    def _gescheitert(self, problem) -> None:
        lcd = _lcd_modul()
        self.trennen()
        if isinstance(problem, lcd.LcdFehler):
            self.fehler = problem.code, problem.detail
        elif lcd._ohne_rechte(problem):
            self.fehler = "no_permission", ""
        else:
            self.fehler = "write_failed", str(problem) or type(problem).__name__

    # ------------------------------------------------------------ measuring

    def leeren(self) -> None:
        self.fluessig_temp, self.antwortet, self._andere = None, False, {}
        for kanal in self.kanaele:
            kanal.rpm = kanal.duty = kanal.enable = None

    def messen(self, jetzt=None) -> None:
        jetzt = time.monotonic() if jetzt is None else jetzt
        if not self._frei or jetzt < self._abfrage_ab or jetzt < self._pause_bis:
            return
        self._abfrage_ab = jetzt + ABFRAGE - 0.05
        try:
            status = self._verbinden().get_status()
        except Exception as problem:        # liquidctl, hidapi and PyUSB raise very different errors
            self._gescheitert(problem)
            self._pause_bis = jetzt + PAUSE
            return
        self.leeren()
        self.fehler = None
        for name, wert, einheit in status or ():
            self._lies_wert(str(name).lower(), wert, str(einheit))

    def _lies_wert(self, name, wert, einheit) -> None:
        if not isinstance(wert, (int, float)) or isinstance(wert, bool):
            return
        self.antwortet = True
        if "liquid" in name or "coolant" in name or "water" in name:
            if einheit.startswith("°"):
                self.fluessig_temp = float(wert)
            return
        groesse = "rpm" if einheit.lower() == "rpm" else "duty" if einheit == "%" else None
        treffer = _LUEFTER.search(name)
        if groesse is None or not treffer and "pump" not in name:
            return
        kanal_id = f"fan{treffer[1]}" if treffer else "pump"
        kanal = self.kanal(kanal_id)
        if kanal is None:
            self._andere.setdefault(kanal_id, {})[groesse] = wert
        elif groesse == "rpm":
            kanal.rpm = int(wert)
            kanal.gesehen = kanal.gesehen or wert > 0
        else:
            kanal.duty = float(wert)

    def werte(self):
        """Entry 'readings' of status.json, None without a connection."""
        if not self.antwortet:
            return None
        kanaele = dict(self._andere)
        kanaele.update((k.id, {"rpm": k.rpm, "duty": k.duty}) for k in self.kanaele
                       if k.rpm is not None or k.duty is not None)
        return {"liquid": None if self.fluessig_temp is None else round(self.fluessig_temp, 1), "channels": kanaele}

    # ------------------------------------------------------------ control

    def _einstellung(self, kanal_id) -> dict:
        return (self._eigene.get("channels") or {}).get(kanal_id) or {}

    def _pumpenmodus(self, einst) -> None:
        """Sets the pump mode: the only thing these pumps know."""
        if einst.get("mode") == "fixed":
            stelle = 0 if einst["duty"] < 65 else 1 if einst["duty"] < 85 else 2
        else:
            stelle = {"quiet": 0, "cool": 2}.get(einst.get("preset"), 1)
        modus = self.familie.pumpe[stelle]
        if modus != self._modus:
            self._objekt.initialize(pump_mode=modus)
            self._modus = modus

    def setze_kurve(self, kanal, einst) -> None:
        """Hands a preset or a fixed duty to the device, which then regulates on its own liquid sensor."""
        geraet = self._zum_schreiben()
        steuern = self.familie.steuern
        try:
            if steuern == "kraken":
                geraet.set_speed_profile(kanal.id, list(zip(kurven.KRAKEN_GRAD, kurven.kurve_kraken(kanal.rolle, einst))))
            elif kanal.id != "pump":
                geraet.set_speed_profile(kanal.id, profil(kanal, einst))
            elif steuern == "690lc":
                fest = einst["duty"] if einst.get("mode") == "fixed" else PUMPE_690LC[einst["preset"]]
                geraet.set_fixed_speed("pump", max(60, min(100, fest)))
            else:
                self._pumpenmodus(einst)
        except Exception:
            self.trennen()
            raise
        self._gesetzt.add(kanal.id)

    def setze_duty(self, kanal, prozent) -> None:
        """Fixed speed from a software curve."""
        geraet = self._zum_schreiben()
        try:
            geraet.set_fixed_speed(kanal.id, max(LUEFTER_BODEN, min(100, int(prozent))))
        except Exception:
            self.trennen()
            raise
        self._gesetzt.add(kanal.id)

    def eintrag(self, kanal) -> dict:
        """Record for the state file."""
        fest = FREIGABE_LUEFTER if kanal.rolle == "fan" else FREIGABE_PUMPE
        return {"backend": "liquidctl", "device": self.id, "usb": f"{self.usb[0]:04x}:{self.usb[1]:04x}",
                "ort": self.ort, "kanal": kanal.id, "ziel": {"fest": fest}}


def profil(kanal, einst) -> list:
    """At most six points (temperature of the liquid, percent) with 100 % from VOLL_AB on."""
    punkte = kurven.punkte(kanal.rolle, "liquid", einst)
    boden = kanal.min_duty
    if len(punkte) == 1:
        punkte = punkte + [(kurven.VOLL_AB - 1, punkte[0][1])]
    return ([(grad, max(boden, wert)) for grad, wert in punkte if grad < kurven.VOLL_AB]
            + [(kurven.VOLL_AB, 100)])


def zuruecksetzen(eintrag) -> None:
    """Gives a channel back from its record alone (zustand.wiederherstellen). Raises when that failed."""
    from .zustand import Fort
    usb = tuple(int(teil, 16) for teil in str(eintrag["usb"]).split(":"))
    kanal, fest = str(eintrag["kanal"]), int(eintrag["ziel"]["fest"])
    familie = NUR_LIQUIDCTL[usb][0]
    if familie.steuern != "fest" or not re.fullmatch(r"fan[1-9]", kanal) or not LUEFTER_BODEN <= fest <= 100:
        raise ValueError(f"invalid record: {kanal}={fest}")
    if not any(gefunden[0] == usb for gefunden in _usb_geraete()):
        raise Fort
    geraet = _objekt(usb, str(eintrag["ort"]), familie)
    try:
        geraet.set_fixed_speed(kanal, fest)
    finally:
        _lcd_modul()._schliesse(geraet)
