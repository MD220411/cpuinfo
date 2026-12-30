"""Model of the cooling devices: what is there, what it measures, what may be controlled."""
# i18n: done

from __future__ import annotations

import os
import re
import time

from .. import config, host, hwmon, i18n, paths
from ..sysfs import Takt, leser, lies
from . import treiber


KLASSEN = ("aio", "hub", "psu", "board", "fanctl")      # chips of these classes are cooling devices
AIO_KLASSEN = ("aio",)
PUMPE_BODEN, LUEFTER_BODEN, KRAKEN_BODEN = 50, 20, 20   # lowest duty in percent by role
NAH = 0.05                          # two speeds closer than this belong to the same pump
PUMPE_AB, PUMPE_DAUER = 1800, 60    # RPM and seconds of steady running that make a pump likely
RECHTE_TAKT = 10.0                  # seconds between two looks at the file permissions
SUCH_TAKT = 5.0                     # seconds between two searches for a device that stopped answering

# USB product id (vendor NZXT) -> LCD size. The Kraken 2024 Plus (0x3014) has no kernel driver.
NZXT = 0x1E71
LCD = {0x3008: (320, 320), 0x300E: (240, 240), 0x300C: (640, 640), 0x3012: (640, 640)}

_ANDERES = re.compile(r"\[|flow|pressure|quality|volume", re.I)     # fanN_input that is no fan at all
_PUMPE = re.compile(r"pump|pumpe|aio|w_pump", re.I)
_KUEHLMITTEL = re.compile(r"coolant|liquid|water", re.I)
_EINHEIT = re.compile(r"\[([^\]]*)\]")


class Kanal:
    """One fan or pump connector.

    id       'pump', 'fan' (Kraken family) or 'fan<N>'
    nr       N of pwmN and of the driver's label
    rolle    'pump', 'fan', 'unknown' or 'flow' (a flow, pressure or level sensor behind a fanN_input)
    rolle_sicher    the role comes from a driver label or was confirmed by the user
    label    the driver's label, None when it has none; eigenname: the label the user gave, or None
    tach     number of the fanK_input that measures what pwmN drives
    rpm, duty, enable   last measured values, None when there is none
    hat_pwm  a pwmN exists; treiber_schreibt: it has a write bit (the driver supports control on this board)
    schreibbar      this process may write every file a takeover needs
    art      'kurve_geraet', 'auto_restore', 'manual_only' or 'readonly'
    gesehen  it turned at some time in this session, or the settings say so
    min_duty        lowest duty in percent while it runs; darf_stehen: it may be stopped altogether
    pumpe_vermutet  a hint for the question what is connected, never a decision
    pumpentacho     a board connector that only repeats the speed of a pump shown elsewhere"""
    __slots__ = ("id", "nr", "rolle", "rolle_sicher", "label", "tach", "rpm", "duty", "hat_pwm",
                 "treiber_schreibt", "schreibbar", "art", "enable", "gesehen", "min_duty", "pumpe_vermutet",
                 "_rpm", "_pwm", "_en",
                 "eigenname", "darf_stehen", "pumpentacho", "_ruhig")

    def __init__(self, nr, label=None):
        self.id, self.nr, self.label, self.tach = f"fan{nr}", nr, label, nr
        self.rolle, self.rolle_sicher = "unknown", False
        self.rpm = self.duty = self.enable = self.eigenname = None
        self.hat_pwm = self.treiber_schreibt = self.schreibbar = False
        self.gesehen = self.pumpe_vermutet = self.darf_stehen = self.pumpentacho = False
        self.art, self.min_duty = "readonly", PUMPE_BODEN
        self._rpm = self._pwm = self._en = None         # paths of the attribute files, None: no such file
        self._ruhig = None                              # (since, lowest, highest) RPM of a steady phase

    def __repr__(self):
        return f"<Kanal {self.id} {self.rolle} {self.art} {self.rpm} RPM {self.duty}>"

    @property
    def einheit(self):
        """Unit of a 'flow' channel as the driver writes it ('dL/h', '%'), None when it names none."""
        treffer = _EINHEIT.search(self.label or "")
        return treffer[1] if treffer else None

    def anzeige(self) -> str:
        """Name for the user: their own label, else pump/fan, else the driver's label, else the number."""
        if self.eigenname:
            return self.eigenname
        if self.id == "pump":
            return i18n._("Pump")
        if self.id == "fan":
            return i18n._("Fan")
        return self.label or i18n._("Fan {n}", n=self.nr)


class Geraet:
    """One cooling device.

    name     hwmon name of the chip (product name for a liquidctl device); see anzeige()
    backend  'hwmon' or 'liquidctl'; pfad: its hwmon directory, None when it is not there now
    fluessig        path of the liquid sensor, None without one; fluessig_temp: its last value
    lcd      (width, height, USB product id) or None
    regelbar False: monitoring only unless the settings say "force"; also False without any control
    erprobt  'verified', 'untested' or 'monitor' (nothing to control)
    hinweise codes of the driver row (treiber.hinweis_text); zeile: that row"""
    __slots__ = ("id", "name", "klasse", "backend", "treiber", "pfad", "kanaele", "fluessig", "fluessig_temp",
                 "lcd", "regelbar", "erprobt", "hinweise", "zeile",
                 "eigenname", "antwortet", "_chip", "_eigene", "_rechte", "_pause", "_reihe", "_dateien")

    def __init__(self, chip=None):
        self.id = self.name = self.klasse = self.treiber = self.pfad = self.eigenname = None
        self.backend = "hwmon"
        self.kanaele, self.fluessig, self.fluessig_temp, self.lcd = [], None, None, None
        self.regelbar, self.erprobt, self.hinweise, self.zeile = False, "monitor", (), treiber.UNBEKANNT
        self.antwortet = False      # the last measurement got at least one value
        self._chip, self._eigene = None, {}     # hwmon.Chip and the entry of the settings
        self._rechte, self._pause, self._reihe, self._dateien = Takt(RECHTE_TAKT), None, 0, {}
        if chip is not None:
            self.binde(chip)

    def __repr__(self):
        return f"<Geraet {self.id} {self.kanaele}>"

    # ------------------------------------------------------------ discovery

    def binde(self, chip) -> None:
        """Takes over the paths and abilities of the chip; settings and what was seen of its channels are kept."""
        self._chip, self.pfad = chip, chip.pfad
        self.id, self.name, self.klasse, self.treiber = chip.id, chip.name, chip.klasse, chip.treiber
        self.zeile = treiber.zeile(chip)
        self.hinweise = self.zeile.hinweise
        self._pause = Takt(self.zeile.messpause) if self.zeile.messpause else None
        self._rechte = Takt(RECHTE_TAKT)
        self._dateien = {}
        try:
            vorhanden = set(os.listdir(chip.pfad))
        except OSError:
            vorhanden = set()
        labels = {n: label for n, label, _ in chip.fans}
        eingaenge = {n: pfad for n, _, pfad in chip.fans}
        bekannt = {kanal.nr: kanal for kanal in self.kanaele}
        self.kanaele = []
        for nr in sorted(set(eingaenge) | set(chip.pwms)):
            kanal = bekannt.get(nr) or Kanal(nr)
            kanal.label = labels.get(nr)
            self._binde_kanal(kanal, nr in chip.pwms, vorhanden)
            self.kanaele.append(kanal)
        if self.zeile.art == "kurve_geraet" or self.name == "kraken2":
            self._kraken_ids()
        steuerbar = any(kanal.art != "readonly" for kanal in self.kanaele)
        self.regelbar = self.zeile.regelbar and steuerbar
        self.erprobt = self.zeile.erprobt if steuerbar else "monitor"
        self.fluessig = None
        if self.klasse in ("aio", "hub"):
            self.fluessig = next((pfad for _, label, pfad in chip.temps
                                  if label and _KUEHLMITTEL.search(label)), None)
        self.lcd = None
        if chip.usb and chip.usb[0] == NZXT and chip.usb[1] in LCD:
            self.lcd = LCD[chip.usb[1]] + (chip.usb[1],)
        self._anwenden()

    def _binde_kanal(self, kanal, hat_pwm, vorhanden) -> None:
        zeile, nr = self.zeile, kanal.nr
        kanal.hat_pwm = hat_pwm
        kanal._pwm = f"{self.pfad}/pwm{nr}" if hat_pwm else None
        schalter = f"pwm{1 if zeile.global_enable else nr}_enable"
        kanal._en = f"{self.pfad}/{schalter}" if hat_pwm and schalter in vorhanden else None
        kanal.treiber_schreibt = hat_pwm and bool(treiber.modus(kanal._pwm) & 0o222)
        kanal.art = "readonly"
        if kanal.treiber_schreibt:
            kanal.art = zeile.art
            if zeile.art == "auto_restore" and kanal._en is None:
                kanal.art = "manual_only"       # no switch for the automatic mode on this connector
            elif zeile.art == "kurve_geraet" and (kanal._en is None or f"temp{nr}_auto_point1_pwm" not in vorhanden):
                kanal.art = "readonly"
        self._dateien[nr] = self._schreibdateien(kanal, vorhanden)

    def _schreibdateien(self, kanal, vorhanden) -> list:
        zeile, nr = self.zeile, kanal.nr
        if kanal.art == "readonly":
            return []
        if zeile.alle_kanaele:
            namen = [f"pwm{n}" for n in self._chip.pwms]
        else:
            namen = [f"pwm{nr}"]
        if zeile.enable_manuell is not None and kanal._en is not None:
            namen.append(os.path.basename(kanal._en))
        if kanal.art == "kurve_geraet":
            namen += [f"temp{nr}_auto_point{stelle}_pwm" for stelle in range(1, 41)]
        if zeile.wachhund == "nct6687d" and "fan_control_watchdog" in vorhanden:
            namen.append("fan_control_watchdog")
        return [f"{self.pfad}/{name}" for name in namen]

    def _kraken_ids(self) -> None:
        """Pump and fan of a Kraken are called by what they are: which number is which depends on the model."""
        vergeben = set()
        for kanal in self.kanaele:
            name = "pump" if _PUMPE.search(kanal.label or "") else "fan" if kanal.label else None
            kanal.id = name if name and name not in vergeben else f"fan{kanal.nr}"
            vergeben.add(kanal.id)

    # ------------------------------------------------------------ settings

    def einstellen(self, cfg) -> None:
        """Applies the user's settings: name, labels, roles, floors, tach numbers. None: no settings."""
        self._eigene = config.geraet(cfg, self.id) if cfg is not None else {}
        self._anwenden()

    def _anwenden(self) -> None:
        self.eigenname = self._eigene.get("name")
        for kanal in self.kanaele:
            self._einstellen(kanal, (self._eigene.get("channels") or {}).get(kanal.id) or {})

    def _rolle(self, kanal, einst) -> tuple:
        """(role, certain). A label of the driver counts when it says what is connected. On boards and hubs it
        names the connector ('CPU Fan', 'fan1 4pin', 'FAN 1'), and a pump may be plugged in there."""
        label = kanal.label or ""
        if _ANDERES.search(label):
            return "flow", True
        if _PUMPE.search(label):
            return "pump", True
        gewaehlt = einst.get("role") if einst.get("role_confirmed") is True else None
        if label and self.klasse in ("aio", "psu"):
            # The user may only make it stricter, for example a pump on the fan connector of the cooler.
            return (gewaehlt, True) if gewaehlt in ("pump", "unknown") else ("fan", True)
        if gewaehlt in ("fan", "pump"):
            return gewaehlt, True
        return "unknown", gewaehlt == "unknown"

    def _einstellen(self, kanal, einst) -> None:
        kanal.rolle, kanal.rolle_sicher = self._rolle(kanal, einst)
        kanal.eigenname = einst.get("label") or None
        kanal.gesehen = kanal.gesehen or einst.get("seen") is True
        kraken = self.zeile.art == "kurve_geraet"
        boden = LUEFTER_BODEN if kanal.rolle == "fan" else KRAKEN_BODEN if kraken else PUMPE_BODEN
        kanal.min_duty = min(100, max(boden, einst.get("min_duty") or 0))
        kanal.darf_stehen = kanal.rolle == "fan" and kanal.rolle_sicher and einst.get("allow_stop") is True
        eingaenge = {n: pfad for n, _, pfad in self._chip.fans} if self._chip else {}
        tach = einst.get("tach")
        kanal.tach = tach if tach in eingaenge else kanal.nr
        kanal._rpm = eingaenge.get(kanal.tach)

    # ------------------------------------------------------------ measuring

    def messen(self, jetzt=None) -> None:
        """Reads speed, duty, mode and liquid temperature. A value that is missing right now becomes None."""
        if self._chip is None:
            return
        jetzt = time.monotonic() if jetzt is None else jetzt
        if self._rechte.faellig(jetzt):
            for kanal in self.kanaele:
                dateien = self._dateien.get(kanal.nr)
                kanal.schreibbar = bool(dateien) and all(host.darf_schreiben(pfad) for pfad in dateien)
        if self._pause is not None and not self._pause.faellig(jetzt):
            return
        erhalten = False
        mit_pwm = [kanal for kanal in self.kanaele if kanal._pwm]
        if self.zeile.pwm_einzeln and mit_pwm:
            self._reihe = (self._reihe + 1) % len(mit_pwm)
            mit_pwm = [mit_pwm[self._reihe - 1]]
        for kanal in self.kanaele:
            kanal.rpm = self._lies(kanal._rpm)
            if kanal.rpm:
                kanal.gesehen = True
            if kanal in mit_pwm:
                pwm = self._lies(kanal._pwm)
                erhalten = erhalten or pwm is not None
                if not self.zeile.pwm_echt and pwm == self.zeile.freigabe_pwm:
                    pwm = None      # the start value of the driver's cache says nothing about the device
                kanal.duty = None if pwm is None else pwm * 100 / 255
            if kanal._en and self.zeile.enable_lesbar:
                kanal.enable = self._lies(kanal._en)
                erhalten = erhalten or kanal.enable is not None
            erhalten = erhalten or kanal.rpm is not None
        self.fluessig_temp = None
        if self.fluessig:
            milli = self._lies(self.fluessig)
            self.fluessig_temp = None if milli is None else milli / 1000
            erhalten = erhalten or milli is not None
        self.antwortet = erhalten

    @staticmethod
    def _lies(pfad):
        einer = leser(pfad) if pfad else None
        return einer.zahl() if einer is not None else None

    def leeren(self) -> None:
        """The device does not answer: no old value may be taken for a current one."""
        self.fluessig_temp, self.antwortet = None, False
        for kanal in self.kanaele:
            kanal.rpm = kanal.duty = kanal.enable = None
            kanal.schreibbar = False

    def aufloesen(self) -> bool:
        """Finds the device again after a read or write error (hwmon numbers change). False: it is gone.

        A device that is still where it was keeps everything; one that has no value right now is not gone."""
        if self.id is None or self.backend != "hwmon":
            return False
        if self.pfad is not None and hwmon.pruefe(self._chip):
            return True
        chip = hwmon.finde(self.id)
        if chip is None:
            self.leeren()
            self.pfad = None
            return False
        self.binde(chip)
        return True

    # ------------------------------------------------------------ questions before a takeover

    def kanal(self, kanal_id):
        return next((kanal for kanal in self.kanaele if kanal.id == kanal_id), None)

    def schreibdateien(self, kanal) -> list:
        """Every file that taking over, driving and releasing this channel writes; empty when it is read-only."""
        return list(self._dateien.get(kanal.nr) or ())

    def sperre(self, kanal) -> str:
        """Why the channel cannot be controlled, whatever the settings say; '' when nothing is in the way.

        'no_pwm', 'monitor_only', 'no_write_bit', 'no_fan' (the hub detected none), 'fan_control' (option of
        thinkpad_acpi), 'kernel_thermal'. Whether the device needs "force" is regelbar, not this."""
        if not kanal.hat_pwm:
            return "no_pwm"
        if self.zeile.art == "readonly" and kanal.treiber_schreibt:
            return "monitor_only"
        if not kanal.treiber_schreibt:
            return "no_write_bit"
        if kanal.art == "readonly":
            return "monitor_only"
        if self.zeile.voraussetzung == "fan_detected" and kanal.enable != 1:
            return "no_fan"
        if self.zeile.voraussetzung == "fan_control":
            erlaubt = lies(f"{paths.SYS}/module/thinkpad_acpi/parameters/fan_control", "")
            if erlaubt not in ("Y", "y", "1"):
                return "fan_control"
        if "kernel_thermal" in self.hinweise:
            return "kernel_thermal"
        return ""

    def bedenken(self, kanal) -> list:
        """Codes of everything the user should read before taking over this channel (treiber.hinweis_text)."""
        codes = ["manual_only"] if kanal.art == "manual_only" else []
        codes += [code for code in self.hinweise if code != "hub_mode" or kanal.duty is None]
        if (kanal.art == "auto_restore" and self.zeile.enable_lesbar and kanal.enable is not None
                and kanal.enable == self.zeile.enable_manuell):
            codes.append("already_manual")
        if self.zeile.voraussetzung == "fan_control" and self.sperre(kanal) == "fan_control":
            codes.append("fan_control")
        if self.erprobt != "verified":
            codes.append("untested")
        return codes

    def anzeige(self) -> str:
        """Name for the user: their own, else the translated name of the driver row."""
        if self.eigenname:
            return self.eigenname
        return self.name if self.backend != "hwmon" else treiber.anzeigename(self.zeile, self.name)


class Kuehlung:
    """All cooling devices. Devices that vanish leave the list and come back as the same objects."""

    def __init__(self, cfg=None, zusatz=(), uhr=time.monotonic):
        self.geraete = []
        self._cfg, self._uhr, self._zusatz = cfg, uhr, list(zusatz)
        self._bekannt = {}          # id -> Geraet, also the ones that are gone
        self._chips = None          # the list of hwmon.scan() that geraete was built from
        self._suche = Takt(SUCH_TAKT)
        self._abgleichen(hwmon.scan())

    def _abgleichen(self, chips) -> None:
        self._chips = chips
        liste = []
        for chip in chips:
            if chip.klasse not in KLASSEN or not (chip.fans or chip.pwms or chip.klasse in AIO_KLASSEN):
                continue
            geraet = self._bekannt.get(chip.id)
            if geraet is None:
                geraet = self._bekannt[chip.id] = Geraet(chip)
                geraet.einstellen(self._cfg)
            elif geraet._chip is not chip or geraet.pfad is None:
                geraet.binde(chip)
            liste.append(geraet)
        for geraet in self._bekannt.values():
            if geraet not in liste:
                geraet.leeren()
                geraet.pfad = None
        self.geraete = liste + self._zusatz

    def einstellen(self, cfg) -> None:
        """Applies changed settings to the devices that are there."""
        self._cfg = cfg
        for geraet in self._bekannt.values():
            geraet.einstellen(cfg)
        for geraet in self._zusatz:
            geraet.einstellen(cfg)

    def messen(self, platine=True) -> None:
        """Measures every device; call it every 1-2 s. Notices devices that were added, removed or renumbered.

        platine=False leaves out the motherboard, unless a pump runs on it."""
        jetzt = self._uhr()
        chips = hwmon.scan()
        if chips is not self._chips:
            self._abgleichen(chips)
        stumm = False
        for geraet in self.geraete:
            if not platine and geraet.klasse == "board" and not any(
                    kanal.rolle == "pump" and kanal.gesehen for kanal in geraet.kanaele):
                continue
            geraet.messen(jetzt)
            if geraet.backend == "hwmon" and not geraet.antwortet and not hwmon.pruefe(geraet._chip):
                geraet.leeren()
                stumm = True
        if stumm and self._suche.faellig(jetzt):    # same hwmon numbers, other device (after standby)
            self._abgleichen(hwmon.scan(neu=True))
            for geraet in self.geraete:
                if not geraet.antwortet:
                    geraet.messen(jetzt)
        self._pumpen_suchen(jetzt)

    def _pumpen_suchen(self, jetzt) -> None:
        """Sets pumpentacho and pumpe_vermutet from the measured speeds."""
        pumpen = [(geraet, kanal.rpm) for geraet, kanal in self.pumpen() if geraet.klasse == "aio" and kanal.rpm]
        for geraet in self.geraete:
            for kanal in geraet.kanaele:
                rpm = kanal.rpm
                if kanal.rolle != "unknown":
                    kanal.pumpentacho = kanal.pumpe_vermutet = False
                    kanal._ruhig = None
                    continue
                nah = bool(rpm) and any(anderes is not geraet and abs(rpm - wert) < NAH * wert
                                        for anderes, wert in pumpen)
                kanal.pumpentacho = (nah and geraet.klasse == "board" and not kanal.label and not kanal.eigenname
                                     and not kanal.rolle_sicher)
                kanal.pumpe_vermutet = self._ruhig(kanal, jetzt) or nah

    @staticmethod
    def _ruhig(kanal, jetzt) -> bool:
        rpm = kanal.rpm
        if not rpm or rpm < PUMPE_AB:
            kanal._ruhig = None
            return False
        seit, tief, hoch = kanal._ruhig or (jetzt, rpm, rpm)
        tief, hoch = min(tief, rpm), max(hoch, rpm)
        if hoch - tief >= NAH * hoch:
            seit, tief, hoch = jetzt, rpm, rpm
        kanal._ruhig = (seit, tief, hoch)
        return jetzt - seit >= PUMPE_DAUER

    def fluessig(self):
        """Temperature of the primary liquid: the first AIO that has one, else any other sensor in a loop."""
        werte = [(geraet.klasse not in AIO_KLASSEN, geraet.fluessig_temp) for geraet in self.geraete
                 if geraet.fluessig_temp is not None]
        return min(werte, key=lambda paar: paar[0])[1] if werte else None

    def pumpen(self) -> list:
        """[(Geraet, Kanal)] of the pumps."""
        return [(g, k) for g in self.geraete for k in g.kanaele if k.rolle == "pump"]

    def luefter(self, nur_gesehen=True) -> list:
        """[(Geraet, Kanal)] of everything that is or may be a fan; without connectors that never turned and
        without board connectors that only repeat the speed of a pump. A device that measures no speed at
        all keeps its channels in the list: nothing says that they are unused."""
        liste = []
        for geraet in self.geraete:
            ohne_tacho = not any(kanal._rpm for kanal in geraet.kanaele)
            liste += [(geraet, kanal) for kanal in geraet.kanaele if kanal.rolle in ("fan", "unknown", "other")
                      and not kanal.pumpentacho and (kanal.gesehen or ohne_tacho or not nur_gesehen)]
        return liste

    def geraet(self, id_oder_index):
        """A device by its id or its position in geraete, None when there is none."""
        if isinstance(id_oder_index, int):
            return self.geraete[id_oder_index] if 0 <= id_oder_index < len(self.geraete) else None
        return next((geraet for geraet in self.geraete if geraet.id == id_oder_index), None)


def finde(cfg=None, mit_liquidctl=False) -> Kuehlung:
    """The cooling devices of this machine. cfg supplies names, roles, labels, tach numbers and learned floors.

    mit_liquidctl adds the devices without a kernel driver (cooling/liquid.py: geraete(cfg))."""
    zusatz = []
    if mit_liquidctl:
        from . import liquid
        zusatz = liquid.geraete(cfg)
    return Kuehlung(cfg, zusatz)


def hauptplatine() -> str:
    """'<vendor> <board>' from the firmware tables, '' when there are none."""
    basis = f"{paths.SYS}/class/dmi/id"
    return " ".join(teil for teil in (lies(f"{basis}/board_vendor"), lies(f"{basis}/board_name")) if teil)
