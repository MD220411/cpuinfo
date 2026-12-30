"""Intel graphics with the i915 or xe driver: frequency, idle residency, hwmon and fdinfo."""
# i18n: done

from __future__ import annotations

import os

from .. import paths
from .basis import SysfsGpu
from .drm import hwmon_ordner


class IntelGpu(SysfsGpu):
    """Integrated or discrete Intel graphics.

    The kernel has no simple file for the utilisation. It comes from the fdinfo of the clients that may be read
    (auslastung_art 'own', as root 'load'), or, while none is seen, from the time outside the idle state
    ('active': how long the graphics unit was awake, more than how busy it was)."""

    def __init__(self, karte, cpu_watt=None):
        super().__init__(karte)
        self.hat_prozesse = self.hat_fdinfo = self.braucht_fdinfo = True
        self._xe = karte.treiber == "xe"
        self._cpu_watt = cpu_watt
        self._ruhe_stand = None         # (seconds, ms spent idle)
        if self._xe:
            self.LADEN, self.FD_DECODER, self.FD_ENCODER = ("rcs", "ccs"), ("vcs",), ("vecs",)
        else:
            self.LADEN, self.FD_DECODER, self.FD_ENCODER = ("render", "compute"), ("video",), ("video-enhance",)

    def _suche(self) -> dict:
        c = self.geraet
        quellen = {}
        if self._xe:
            gt = f"{c}/tile0/gt0"
            quellen.update(takt=f"{gt}/freq0/act_freq", takt_max=f"{gt}/freq0/rp0_freq",
                           ruhe=f"{gt}/gtidle/idle_residency_ms")
        elif self.karte:
            karte = os.path.realpath(f"{paths.SYS}/class/drm/{self.karte}")
            gt = f"{karte}/gt/gt0"
            if os.path.exists(f"{gt}/rps_act_freq_mhz"):
                quellen.update(takt=f"{gt}/rps_act_freq_mhz", takt_max=f"{gt}/rps_RP0_freq_mhz")
            else:                       # kernels before 5.19
                quellen.update(takt=f"{karte}/gt_act_freq_mhz", takt_max=f"{karte}/gt_RP0_freq_mhz")
            quellen["ruhe"] = f"{gt}/rc6_residency_ms"
            if not os.path.exists(quellen["ruhe"]):
                quellen["ruhe"] = f"{karte}/power/rc6_residency_ms"
        h = hwmon_ordner(c, self.treiber) if self.art == "dgpu" else None
        if h:
            if self._xe:                # channel 1 is the card, 2 the package; temp3 the video memory
                energie = "energy1_input" if os.path.exists(f"{h}/energy1_input") else "energy2_input"
                grenze = "power1_max" if os.path.exists(f"{h}/power1_max") else "power2_max"
                quellen.update(temp=f"{h}/temp2_input", temp_mem=f"{h}/temp3_input", kritisch=f"{h}/temp2_crit",
                               energie=f"{h}/{energie}", grenze=f"{h}/{grenze}")
            else:
                quellen.update(temp=f"{h}/temp1_input", energie=f"{h}/energy1_input", grenze=f"{h}/power1_max")
            for n in range(1, 4):
                quellen[f"luefter{n}"] = f"{h}/fan{n}_input"
        return quellen

    def _bereit(self):
        neu = self._quellen is None or self._neu
        super()._bereit()
        if neu:
            self.heiss = self._grenze_aus("kritisch") or 100
            self.takt_max = self._zahl("takt_max") or None
            self._ruhe_stand = None
        return True

    def _schnell(self, jetzt):
        self.takt = self._zahl("takt")
        self.temp, self.temp_mem = self._grad("temp"), self._grad("temp_mem")
        if self.art == "dgpu":
            self.watt = self._zaehler_watt("energie", jetzt)
        elif self._cpu_watt is not None:
            self.watt = self._cpu_watt("uncore")
        aktiv = self._aktiv(jetzt)
        if not self._fdinfo_frisch(jetzt):
            self.auslastung, self.auslastung_art = aktiv, "active"
            self.encoder = self.decoder = None

    def _aktiv(self, jetzt):
        """Percent of the time since the last reading that the unit was not in its idle state (rc6)."""
        stand, alt = self._zahl("ruhe"), self._ruhe_stand
        if stand is not None and alt is not None and jetzt <= alt[0]:
            return self.auslastung
        self._ruhe_stand = None if stand is None else (jetzt, stand)
        if stand is None or alt is None or stand < alt[1]:
            return None
        return max(0, min(100, round(100 - (stand - alt[1]) / 10 / (jetzt - alt[0]))))

    def _langsam(self, jetzt):
        luefter = [self._zahl(f"luefter{n}") for n in range(1, 4)]
        self._luefter_setzen([(drehzahl, None) for drehzahl in luefter if drehzahl is not None])
        grenze = self._zahl("grenze")
        self.watt_grenze = grenze / 1e6 if grenze else None         # 0: no limit set

    def _einschlafen(self):
        super()._einschlafen()
        self._ruhe_stand = None

    def fdinfo_speicher(self, regionen):
        if self.geteilt:
            namen = ("system", "gtt") if self._xe else ("system0",)
        else:
            namen = tuple(n for n in regionen if n.startswith("vram" if self._xe else "local"))
        werte = [regionen[name] for name in namen if name in regionen]
        return sum(werte) if werte else None
