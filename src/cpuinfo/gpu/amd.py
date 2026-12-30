"""AMD graphics cards with the amdgpu driver: sysfs, hwmon and the gpu_metrics table."""
# i18n: done

from __future__ import annotations

import os
import struct

from ..sysfs import lies
from .basis import SysfsGpu, verbindung
from .drm import hwmon_ordner


# Position of the fields of struct gpu_metrics_v<format>_<content> (kgd_pp_interface.h) that are used here:
# (format, content) -> (size, offset of average_gfx_power (mW, APUs only), offset of indep_throttle_status)
METRIK = {
    (1, 1): (96, None, None), (1, 2): (104, None, None), (1, 3): (120, None, 112),
    (2, 1): (120, 46, None), (2, 2): (128, 46, 120), (2, 3): (152, 46, 120), (2, 4): (164, 46, 120),
}
NICHTS_16, NICHTS_64 = 0xFFFF, 0xFFFFFFFFFFFFFFFF       # the driver fills fields it does not know with ones
# SMU_THROTTLER_*_BIT (amdgpu_smu.h): PPT and friends 0-7, TDC and EDC 16-23, temperatures 32-47
DROSSEL = ((0x00000000000000FF, "power"), (0x0000000000FF0000, "current"), (0x0000FFFF00000000, "thermal"))


def lies_metrik(roh) -> dict:
    """{'watt': W or None, 'drossel': bit mask or None} of a gpu_metrics table; {} for an unknown version."""
    if not roh or len(roh) < 4:
        return {}
    groesse, form, inhalt = struct.unpack_from("<HBB", roh)
    bekannt = METRIK.get((form, inhalt))
    if bekannt is None or groesse < bekannt[0] or len(roh) < bekannt[0]:
        return {}
    _, watt_ort, drossel_ort = bekannt
    werte = {"watt": None, "drossel": None}
    if watt_ort is not None:
        milliwatt, = struct.unpack_from("<H", roh, watt_ort)
        werte["watt"] = None if milliwatt == NICHTS_16 else milliwatt / 1000
    if drossel_ort is not None:
        maske, = struct.unpack_from("<Q", roh, drossel_ort)
        werte["drossel"] = None if maske == NICHTS_64 else maske
    return werte


class AmdGpu(SysfsGpu):
    """Card or APU with the amdgpu driver. Per-process data comes from the fdinfo scanner.

    Not read: pcie_bw (blocks for a second)."""

    LADEN = ("gfx", "compute")

    def __init__(self, karte):
        super().__init__(karte)
        self.hat_prozesse = self.hat_fdinfo = True
        self.geteilt = karte.art == "igpu"
        self._wiederholt = None

    def _suche(self) -> dict:
        c = self.geraet
        quellen = {
            "last": f"{c}/gpu_busy_percent", "speicherlast": f"{c}/mem_busy_percent",
            "vram": f"{c}/mem_info_vram_used", "gtt": f"{c}/mem_info_gtt_used",
            "gesamt": f"{c}/mem_info_vram_total", "metrik": f"{c}/gpu_metrics",
            "wiederholt": f"{c}/pcie_replay_count",
        }
        h = hwmon_ordner(c, "amdgpu")
        if h:
            for n in range(1, 4):
                art = lies(f"{h}/temp{n}_label") or ("edge" if n == 1 else "")
                if art in ("edge", "junction", "mem"):
                    quellen[art], quellen[f"{art}_kritisch"] = f"{h}/temp{n}_input", f"{h}/temp{n}_crit"
            for name in ("power1_average", "power1_input"):     # depends on the generation; some have both
                if lies(f"{h}/{name}"):         # it may exist and only answer with an error
                    quellen["watt"] = f"{h}/{name}"
                    break
            quellen.update(takt=f"{h}/freq1_input", speichertakt=f"{h}/freq2_input", drehzahl=f"{h}/fan1_input",
                           pwm=f"{h}/pwm1", grenze=f"{h}/power1_cap")
            von, bis = lies(f"{h}/power1_cap_min"), lies(f"{h}/power1_cap_max")
            if von and bis and von.isdecimal() and bis.isdecimal() and int(bis):
                self.watt_bereich = int(von) // 1000000, int(bis) // 1000000
        stufen = [zeile.split() for zeile in (lies(f"{c}/pp_dpm_sclk") or "").splitlines()]
        takte = [int(teile[1][:-3]) for teile in stufen
                 if len(teile) > 1 and teile[1].lower().endswith("mhz") and teile[1][:-3].isdecimal()]
        self.takt_max = max(takte) if takte else None
        if self.art != "igpu":          # inside a processor the link is not a PCIe slot
            bruecke = self._bruecke()
            quellen["tempo"], quellen["breite"] = f"{bruecke}/current_link_speed", f"{bruecke}/current_link_width"
            self.pcie_max = verbindung(lies(f"{bruecke}/max_link_speed"), lies(f"{bruecke}/max_link_width"))
        return quellen

    def _bruecke(self) -> str:
        """The device whose link leads to the slot. Newer cards have a PCIe switch of their own; the function
        behind it always reports the speed of the inner link."""
        unten = self.geraet
        while True:
            oben = os.path.dirname(unten)
            if lies(f"{oben}/vendor") != "0x1002" or not (lies(f"{oben}/class") or "").startswith("0x0604"):
                return unten
            unten = oben

    def _bereit(self):
        neu = self._quellen is None or self._neu
        super()._bereit()
        if neu:
            self.heiss = self._grenze_aus("junction_kritisch", "edge_kritisch") or 100
        return True

    def _schnell(self, jetzt):
        self.auslastung, self.speicher_last = self._zahl("last"), self._zahl("speicherlast")
        self.vram = self._zahl("vram")
        if self.geteilt:
            gtt = self._zahl("gtt")
            self.vram = None if self.vram is None and gtt is None else (self.vram or 0) + (gtt or 0)
        kante, heiss = self._grad("edge"), self._grad("junction")
        self.temp, self.temp_hotspot = (kante if heiss is None else heiss), heiss
        self.temp_mem = self._grad("mem")
        self.takt, self.vram_takt = self._mhz("takt"), self._mhz("speichertakt")
        if self.geteilt:
            # hwmon reports the whole package here, processor included: that is not the power of the graphics
            self.watt = lies_metrik(self._roh("metrik")).get("watt")
        else:
            watt = self._zahl("watt")
            self.watt = None if watt is None else watt / 1e6

    def _langsam(self, jetzt):
        self.vram_gesamt = None if self.geteilt else self._zahl("gesamt")
        drehzahl, pwm = self._zahl("drehzahl"), self._zahl("pwm")
        prozent = None if pwm is None else round(pwm * 100 / 255)
        self._luefter_setzen([] if drehzahl is None and prozent is None else [(drehzahl, prozent)])
        grenze = self._zahl("grenze")
        self.watt_grenze = grenze / 1e6 if grenze else None
        self.pcie = verbindung(self._roh("tempo"), self._roh("breite"))
        stand = self._zahl("wiederholt")
        if stand is not None and self.art != "igpu":
            if self._wiederholt is not None:
                self.pcie_fehler = (self.pcie_fehler or 0) + max(0, stand - self._wiederholt)
            elif self.pcie_fehler is None:
                self.pcie_fehler = 0            # counted since the program started, as for NVIDIA cards
            self._wiederholt = stand
        maske = lies_metrik(self._roh("metrik")).get("drossel") or 0
        self.drossel_codes = [code for bits, code in DROSSEL if maske & bits]

    def fdinfo_speicher(self, regionen):
        namen = ("vram", "gtt") if self.geteilt else ("vram",)
        werte = [regionen[name] for name in namen if name in regionen]
        return sum(werte) if werte else None
