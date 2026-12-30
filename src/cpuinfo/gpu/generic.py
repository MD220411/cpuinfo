"""Any other graphics device: nouveau, radeon, the units of ARM boards, virtual cards, unknown drivers."""
# i18n: done

from __future__ import annotations

import os
import re

from .. import paths
from ..sysfs import lies
from .basis import SysfsGpu
from .drm import hwmon_ordner


_KANAL = re.compile(r"(temp|fan|power|energy|freq)([0-9]+)_(input|average)")


class GenericDrmGpu(SysfsGpu):
    """Shows what the standard interfaces offer: hwmon, devfreq, the thermal zone of the GPU, fdinfo."""

    def __init__(self, karte):
        super().__init__(karte)
        # Render drivers of SoCs (panfrost, panthor, msm, v3d, …) count time and memory per client.
        self.hat_fdinfo = self.braucht_fdinfo = karte.art == "soc"
        self._luefter = []
        if karte.treiber == "nouveau":
            self.hinweis = "nouveau"

    def _suche(self) -> dict:
        self._luefter = []
        if not self.geraet or self.art == "virtual":
            return {}
        quellen = {}
        h = hwmon_ordner(self.geraet)
        if h:
            try:
                dateien = os.listdir(h)
            except OSError:
                dateien = []
            kanaele = sorted((t[1], int(t[2]), t[3] != "input", t[0]) for t in map(_KANAL.fullmatch, dateien) if t)
            for art, nummer, _, datei in kanaele:
                if art == "fan":
                    self._luefter.append(nummer)
                    quellen[f"fan{nummer}"], quellen[f"pwm{nummer}"] = f"{h}/{datei}", f"{h}/pwm{nummer}"
                else:
                    quellen.setdefault(art, f"{h}/{datei}")
            if not self._luefter and os.path.exists(f"{h}/pwm1"):
                self._luefter, quellen["pwm1"] = [1], f"{h}/pwm1"
            quellen["kritisch"], quellen["grenze"] = f"{h}/temp1_crit", f"{h}/power1_cap"
        if self.art == "soc":
            quellen.update(self._devfreq())
            if "temp" not in quellen:
                quellen["temp"] = self._zone()
        return quellen

    def _devfreq(self) -> dict:
        """Clock files of the devfreq device that belongs to this GPU."""
        basis = f"{paths.SYS}/class/devfreq"
        try:
            namen = sorted(os.listdir(basis))
        except OSError:
            return {}
        for name in namen:
            geraet = f"{basis}/{name}/device"
            if name == self.id or (os.path.isdir(geraet) and os.path.realpath(geraet) == self.geraet):
                return {"freq": f"{basis}/{name}/cur_freq", "freq_max": f"{basis}/{name}/max_freq"}
        return {}

    @staticmethod
    def _zone():
        """The temperature file of the first thermal zone whose type starts with 'gpu'."""
        basis = f"{paths.SYS}/class/thermal"
        try:
            namen = [n for n in os.listdir(basis) if n.startswith("thermal_zone")]
        except OSError:
            return None
        for name in sorted(namen, key=lambda n: (len(n), n)):
            if (lies(f"{basis}/{name}/type") or "").startswith("gpu"):
                return f"{basis}/{name}/temp"
        return None

    def _bereit(self):
        neu = self._quellen is None or self._neu
        super()._bereit()
        if neu:
            self.heiss = self._grenze_aus("kritisch") or self.heiss
            self.takt_max = self._mhz("freq_max")
        return True

    def _schnell(self, jetzt):
        self.temp, self.takt = self._grad("temp"), self._mhz("freq")
        if "power" in self._quellen:
            watt = self._zahl("power")
            self.watt = None if watt is None else watt / 1e6
        elif "energy" in self._quellen:
            self.watt = self._zaehler_watt("energy", jetzt)
        if self.braucht_fdinfo and not self._fdinfo_frisch(jetzt):
            self.auslastung = None

    def _langsam(self, jetzt):
        voll = 100 if self.treiber == "nouveau" else 255        # nouveau reports percent
        liste = []
        for nummer in self._luefter:
            drehzahl, pwm = self._zahl(f"fan{nummer}"), self._zahl(f"pwm{nummer}")
            if drehzahl is not None or pwm is not None:
                liste.append((drehzahl, None if pwm is None else min(100, round(pwm * 100 / voll))))
        self._luefter_setzen(liste)
        grenze = self._zahl("grenze")
        self.watt_grenze = grenze / 1e6 if grenze else None

    def fdinfo_setzen(self, prozesse, laden, decoder, encoder, vram):
        super().fdinfo_setzen(prozesse, laden, decoder, encoder, vram)
        if prozesse:
            self.hat_prozesse = True        # only now it is known that this kernel driver reports clients

    def fdinfo_speicher(self, regionen):
        if "memory" in regionen:
            return regionen["memory"]
        return super().fdinfo_speicher(regionen)
