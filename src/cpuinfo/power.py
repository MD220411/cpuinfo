"""CPU power draw: RAPL energy counters, the hwmon drivers of AMD CPUs, and the battery."""
# i18n: done

from __future__ import annotations

import glob
import re
import time

from . import cpu_topo, hwmon, paths
from .sysfs import Leser, Takt, leser, lies, lies_zahl

FENSTER = 0.2               # seconds; a shorter window would measure chance
HOECHSTENS = 2000           # W per counter: more than that is a counter that started again (standby), not power
UNBEGRENZT = 1000           # W; boards that lift the power limit write some huge number
LEERLAUF_LAST = 3           # percent; below this load the package power is the idle baseline
BATTERIE_TAKT = 5           # seconds; on many laptops every read is a slow question to the controller


class Zaehler:
    """One energy counter in µJ that wraps at 'ueberlauf' (0: never)."""
    __slots__ = ("pfad", "ueberlauf", "leser", "alt")

    def __init__(self, pfad, ueberlauf=0):
        self.pfad, self.ueberlauf, self.alt = pfad, ueberlauf, None
        self.leser = leser(pfad) or Leser(pfad)     # unreadable now, maybe readable after 'cpuinfo --setup'

    def stand(self):
        return self.leser.zahl()

    def verbraucht(self, stand, dauer):
        """Joules since the last reading, None when there is no believable difference."""
        alt, self.alt = self.alt, stand
        if alt is None or stand is None:
            return None
        differenz = stand - alt
        if differenz < 0:
            differenz += self.ueberlauf
        joule = differenz / 1e6
        return joule if 0 <= joule < HOECHSTENS * dauer else None


def _zahl_aus(pfad):
    """W from a file in µW, None when it is missing or 0."""
    wert = lies_zahl(pfad)
    return wert / 1e6 if wert is not None and wert > 0 else None


def _summe(werte):
    """Sum of all values, None when one is missing: half a sum is not a limit."""
    werte = list(werte)
    return sum(werte) if werte and None not in werte else None


class Strom:
    """CPU power.

    quelle     'rapl', 'zenergy', 'amd_energy', 'zenpower', 'fam15h' or None
    zaehler    {key: (Zaehler, ...)}: not empty when counters exist, even if nobody but root may read them
    watt       'package' (all sockets together), and where the machine has them 'core', 'uncore', 'dram', 'psys'
               (whole system, already contains the package) and 'battery' (while discharging)
    joule      same keys: energy since the start; fenster: energy of the window that the last messen() closed
    arbeit     energy since the start to share out among processes: the cores, or the package without its
               idle baseline 'leerlauf' (W); None without an energy source
    grenze     power limit in W as the hardware states it (some boards state thousands), None when unknown
    limit      the same, None when it is no real limit; nennwert: rated power in W or None"""

    def __init__(self, uhr=time.monotonic):
        self._uhr = uhr
        self.quelle, self.zaehler, self._leistung = None, {}, {}
        self.grenze = self.nennwert = None
        self.watt, self.joule, self.fenster = {}, {}, {}
        self.arbeit, self.leerlauf = None, 0.0
        self._leerlauf_gesehen = False
        self._zeit = {}             # key -> time of its last reading
        if not self._finde_rapl():
            self._finde_amd()
        self._batterien = sorted(glob.glob(f"{paths.SYS}/class/power_supply/BAT*"))
        self._batterie_takt = Takt(BATTERIE_TAKT)

    # ------------------------------------------------------------ discovery

    def _finde_rapl(self) -> bool:
        """The package zones of the CPU's own counters; the memory-mapped copy only when there are no others."""
        ist_amd = cpu_topo.kennung()[1] == "amd"
        for art in ("intel-rapl", "intel-rapl-mmio"):
            gefunden, pakete = {}, []
            zonen = glob.glob(f"{paths.SYS}/class/powercap/{art}:*")
            for zone in sorted(zonen, key=lambda z: [int(n) for n in re.findall(r"\d+", z.rpartition("/")[2])]):
                name = (lies(f"{zone}/name") or "").partition("-")[0]
                oben = zone.rpartition("/")[2].count(":") == 1
                if name == "package" and oben:
                    pakete.append(zone)
                elif name == "psys" and oben:
                    pass
                elif name in ("core", "uncore", "dram"):
                    if name == "core" and ist_amd:
                        continue        # AMD counts this per core; the zone would show one core as all of them
                else:
                    continue
                gefunden.setdefault(name, []).append(
                    Zaehler(f"{zone}/energy_uj", lies_zahl(f"{zone}/max_energy_range_uj", 0)))
            if pakete:
                self.quelle = "rapl"
                self.zaehler = {name: tuple(liste) for name, liste in gefunden.items()}
                self.grenze = _summe(_zahl_aus(f"{z}/constraint_0_power_limit_uw") for z in pakete)
                self.nennwert = _summe(_zahl_aus(f"{z}/constraint_0_max_power_uw") for z in pakete)
                return True
        return False

    def _finde_amd(self):
        """hwmon drivers of AMD CPUs, for kernels without RAPL support."""
        chips = hwmon.scan()
        for name in ("zenergy", "amd_energy"):
            sockel = [Zaehler(pfad) for chip in chips if chip.name == name
                      for _, label, pfad in chip.extra["energy"] if (label or "").startswith("Esocket")]
            if sockel:
                self.quelle, self.zaehler = name, {"package": tuple(sockel)}
                return
        kerne, rest = [], []
        for chip in chips:
            if chip.name == "zenpower":
                for _, label, pfad in chip.extra["power"]:
                    if label in ("SVI2_P_Core", "SVI2_P_SoC"):
                        (kerne if label == "SVI2_P_Core" else rest).append(leser(pfad) or Leser(pfad))
        if kerne:
            self.quelle, self._leistung = "zenpower", {"package": kerne + rest, "core": kerne}
            return
        for chip in chips:
            if chip.name == "fam15h_power":
                for n, _, pfad in chip.extra["power"]:
                    if n == 1:
                        self._leistung.setdefault("package", []).append(leser(pfad) or Leser(pfad))
        if self._leistung:
            self.quelle = "fam15h"

    @property
    def limit(self):
        return self.grenze if self.grenze is not None and self.grenze < UNBEGRENZT else None

    def lesbar(self) -> bool:
        """True when at least one energy counter can be read by this user."""
        return any(z.stand() is not None for liste in self.zaehler.values() for z in liste)

    # ------------------------------------------------------------ measuring

    def messen(self, auslastung=None) -> None:
        """Reads all sources. auslastung (CPU load in percent) lets it learn the idle baseline."""
        for name, liste in self.zaehler.items():
            self._zaehler_messen(name, liste)
        for name, liste in self._leistung.items():
            self._leistung_messen(name, liste)
        self._batterie_messen()
        self._arbeit_messen(auslastung)

    def _zaehler_messen(self, name, liste):
        self.fenster.pop(name, None)
        jetzt = self._uhr()
        dauer = None if name not in self._zeit else jetzt - self._zeit[name]
        if dauer is not None and dauer < FENSTER:
            return
        staende = [z.stand() for z in liste]
        if None in staende:         # not allowed to read, or gone: half a sum would look like low power
            self.watt.pop(name, None)
            self._zeit.pop(name, None)
            for z in liste:
                z.alt = None
            return
        self._zeit[name] = jetzt
        self.joule.setdefault(name, 0.0)
        teile = [z.verbraucht(stand, dauer or 0.0) for z, stand in zip(liste, staende)]
        if dauer is None or None in teile:
            return                  # first reading, or a counter that started again: keep the last value
        self._merken(name, sum(teile) / dauer, dauer)

    def _leistung_messen(self, name, liste):
        """Sources that report watts directly: energy is power times time."""
        self.fenster.pop(name, None)
        jetzt = self._uhr()
        werte = [einer.zahl() for einer in liste]
        if None in werte or not 0 <= sum(werte) / 1e6 < HOECHSTENS * len(werte):
            self.watt.pop(name, None)
            self._zeit.pop(name, None)
            return
        dauer = jetzt - self._zeit.get(name, jetzt)
        self._zeit[name] = jetzt
        self.joule.setdefault(name, 0.0)
        self._merken(name, sum(werte) / 1e6, dauer)

    def _merken(self, name, watt, dauer):
        self.watt[name], self.fenster[name] = watt, watt * dauer
        self.joule[name] += watt * dauer

    def _batterie_messen(self):
        if not self._batterien or not self._batterie_takt.faellig(self._uhr()):
            return
        summe = None
        for ordner in self._batterien:
            if lies(f"{ordner}/status") != "Discharging":
                continue
            mikrowatt = lies_zahl(f"{ordner}/power_now")
            if mikrowatt is None:
                strom, spannung = lies_zahl(f"{ordner}/current_now"), lies_zahl(f"{ordner}/voltage_now")
                mikrowatt = None if strom is None or spannung is None else strom * spannung / 1e6
            if mikrowatt:           # some drivers count discharging as negative
                summe = (summe or 0.0) + abs(mikrowatt) / 1e6
        if summe is None:
            self.watt.pop("battery", None)
        else:
            self.watt["battery"] = summe

    def _arbeit_messen(self, auslastung):
        paket = self.watt.get("package")
        if auslastung is not None and paket is not None and auslastung < LEERLAUF_LAST and "package" in self.fenster:
            if not self._leerlauf_gesehen or paket < self.leerlauf:
                self.leerlauf, self._leerlauf_gesehen = paket, True
        if "core" in self.joule:
            zuwachs = self.fenster.get("core", 0.0)
        elif "package" in self.joule:
            zuwachs = self.fenster.get("package", 0.0)
            if zuwachs > 0:
                zuwachs *= max(0.0, 1 - self.leerlauf / paket)
        else:
            return
        self.arbeit = (self.arbeit or 0.0) + zuwachs
