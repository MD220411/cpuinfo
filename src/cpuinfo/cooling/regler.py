"""Fan and pump control: takeover, curves, fail-safes and release of every channel the user opted in to."""
# i18n: done

from __future__ import annotations

import errno
import os
import time
from collections import deque

from .. import config, host, hwmon, paths
from ..sysfs import leser, lies_zahl, schreibe
from . import konflikt, kurven, liquid, treiber, zustand
from .kurven import VOLL_AB

KURVE_TAKT = 10.0           # seconds between two looks whether a cooler still follows its own curve
PAUSE = 10.0                # after an error, before the next takeover
SUCHE, SUCHE_KURZ = 10.0, 2.0       # looking for a missing device; more often in the first minute
KONFLIKT_TAKT = 60.0        # looking for other programs that control fans
VERLOREN = 2                # so many cycles without a temperature are bridged
MITTEL = 4                  # samples in the mean
HYSTERESE, FALLEN = 3.0, 5  # degrees below the last change before a fan slows down, and percent points per cycle
FREMD_ZYKLEN = 3            # cycles with a foreign pwm value before the channel is let go
MEHRFACH, MEHRFACH_ZEIT = 3, 60.0   # more takeovers than this in this time are a conflict
STEHT, STOSS = 10.0, 30.0   # seconds without speed that make a stall, and seconds at full speed against it
ANLAUF, ANLAUF_DUTY = 2.0, 40       # kick when a stopped fan starts again
REAKTION = 10               # percent points of duty (and percent of speed) that prove which tach belongs to a pwm
PACHT = 30                  # seconds after which the nct6687d driver takes over when we die
MIN_FREIGABE = 51           # a lower pwm (20 %) read at takeover is never written back: full speed instead
IDENTIFY = 3.0              # seconds at full speed to find the tach of a channel
TOLERANZ, TOLERANZ_FREMD = 6, 20    # pwm steps that a driver may round by (known row, unknown driver)
NACHSCHREIBEN = 30.0        # a liquidctl device does not say what it was told: repeat it from time to time
EPS = 0.05


class Fehler(Exception):
    """A state with a code of cooling/status.py."""

    def __init__(self, code, detail=""):
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code, self.detail = code, detail


def fehlercode(fehler) -> tuple:
    """(code, detail) of an exception from a driver, from liquidctl or from this package."""
    code = getattr(fehler, "code", None)
    if isinstance(code, str):
        return code, getattr(fehler, "detail", "") or ""
    nummer = getattr(fehler, "errno", None)
    if nummer in (errno.EACCES, errno.EPERM):
        return "no_permission", ""
    if nummer in (errno.ENOENT, errno.ENODEV, errno.ENXIO, errno.ENOTDIR):
        return "not_found", ""
    return "write_failed", getattr(fehler, "strerror", None) or str(fehler) or type(fehler).__name__


# ---------------------------------------------------------------- temperatures

class Quellen:
    """The temperatures that curves follow.

    baue_cpu(neu) returns a cpu_temp.CpuTemp; it is called when a CPU temperature is needed for the first time,
    and again (neu=True) when the sensor stopped answering."""

    def __init__(self, kuehlung, baue_cpu=None, uhr=time.monotonic):
        self._kuehlung, self._baue_cpu, self._uhr = kuehlung, baue_cpu, uhr
        self._cpu, self._stumm, self._gebaut = None, 0, None
        self._karten, self._karten_ab = None, 0.0
        self._primaer = None        # the device whose liquid counts for channels without a liquid sensor

    @property
    def cpu(self):
        """The CpuTemp in use, None when there is no way to get one."""
        if self._cpu is None and self._baue_cpu is not None and self._gebaut is None:
            self._cpu, self._gebaut = self._baue_cpu(False), self._uhr()
        return self._cpu

    @cpu.setter
    def cpu(self, wert):
        self._cpu, self._gebaut = wert, self._uhr()

    def vergiss_cpu(self) -> None:
        """Looks for the sensor again at the next use (settings changed, resume)."""
        if self._baue_cpu is not None:
            self._cpu = self._gebaut = None
        self._stumm = 0
        self._karten = None

    def _cpu_wert(self, lesen):
        cpu = self.cpu
        wert = None if cpu is None else lesen(cpu)
        if wert is not None:
            self._stumm = 0
            return wert
        self._stumm += 1
        jetzt = self._uhr()
        if self._baue_cpu is not None and self._stumm >= 3 and jetzt - (self._gebaut or 0) >= 30:
            self._gebaut, self._stumm = jetzt, 0
            self._cpu = self._baue_cpu(True)
        return None

    def cpu_schnell(self):
        """The hottest package sensor, None without one: for the override, also from a doubtful source."""
        return self._cpu_wert(lambda cpu: cpu.schnell_temp())

    def wert(self, name, geraet) -> tuple:
        """(temperature or None, 'ok' | 'asleep' | 'lost')"""
        if name == "liquid":
            wert = self._fluessig(geraet)
        elif name == "gpu":
            return self._gpu()
        else:
            cpu = self.cpu
            wert = self._cpu_wert(lambda c: c.regel_temp()) if cpu is not None and cpu.verlaesslich else None
            if name == "max" and wert is not None:
                gpu, art = self._gpu()
                if art == "lost" and self._karten:
                    return None, "lost"
                wert = wert if gpu is None else max(wert, gpu)
        return (None, "lost") if wert is None else (wert, "ok")

    # ------------------------------------------------------------ liquid

    @staticmethod
    def _fluessig_von(geraet):
        if geraet.backend != "hwmon":
            return geraet.fluessig_temp
        einer = leser(geraet.fluessig) if geraet.pfad and geraet.fluessig else None
        return einer.milli() if einer is not None else None

    def _fluessig(self, geraet):
        if geraet.fluessig or geraet.backend != "hwmon" and geraet.klasse == "aio":
            return self._fluessig_von(geraet)
        if self._primaer is None:           # chosen once: a cooler that fails must not be replaced silently
            for anderes in sorted(self._kuehlung.geraete, key=lambda g: g.klasse != "aio"):
                if self._fluessig_von(anderes) is not None:
                    self._primaer = anderes
                    break
            else:
                return None
        return self._fluessig_von(self._primaer)

    # ------------------------------------------------------------ graphics cards

    def _gpu(self) -> tuple:
        from ..gpu import drm
        jetzt = self._uhr()
        if self._karten is None or jetzt >= self._karten_ab:
            self._karten = [k for k in drm.finde_karten() if k.art != "virtual"]
            self._karten_ab = jetzt + 60
        werte, schlaeft = [], False
        for karte in self._karten:
            if karte.geraet and not drm.ist_wach(karte.geraet):
                schlaeft = True
                continue
            wert = self._karten_temp(karte)
            if wert is not None:
                werte.append(wert)
            elif karte.art == "dgpu":
                return None, "lost"         # a card that is at work and does not say how hot it is
        if werte:
            return max(werte), "ok"
        return None, "asleep" if schlaeft else "lost"

    @staticmethod
    def _karten_temp(karte):
        if karte.treiber == "nvidia":
            from ..gpu import nvidia        # loads the library; only when a curve follows such a card
            bibliothek = nvidia.nvml()
            einer = bibliothek.geraet(karte.id) if bibliothek is not None else None
            return einer.temperatur() if einer is not None else None
        from ..gpu import drm
        ordner = drm.hwmon_ordner(karte.geraet) if karte.geraet else None
        if ordner is None:
            return None
        for n in (1, 2, 3):
            einer = leser(f"{ordner}/temp{n}_input")
            wert = einer.milli() if einer is not None else None
            if wert is not None:
                return wert
        return None


# ---------------------------------------------------------------- one channel

class _Lauf:
    """Everything the controller remembers about one channel that the settings mention."""

    def __init__(self, geraet, kanal, einst, flaggen):
        self.geraet, self.kanal = geraet, kanal
        self.aktiv = False              # in our hands: taken over and not yet given back
        self.pfad = None                # hwmon directory at takeover
        self.geschrieben = None         # last raw pwm value, None: unknown
        self.geschrieben_um = 0.0
        self.auffrischen = 0.0          # seconds after which an unchanged value is written again
        self.gelernt = 0                # floor learned from a stall
        self.meldung = None             # last journal line
        self.status = {"state": "ok"}
        self.befund = ("ok",)           # state that belongs to the duty of this cycle
        self.uebernahmen = deque()      # times of unexpected takeovers
        self.neu_einstellen(einst, flaggen)

    def neu_einstellen(self, einst, flaggen) -> None:
        """New settings: earlier errors and locks are forgotten, a channel in our hands stays there."""
        self.einst, self.flaggen = einst, flaggen
        self.modus = einst["mode"]
        eigene = "liquid" if self.geraet.fluessig or self.geraet.klasse == "aio" else "cpu"
        self.quelle = einst.get("source") or eigene
        self.sperre = None              # 'conflict' (let go) or 'stall' (kept at full speed)
        self.wieder_ab = 0.0
        self.stillstaende = 0
        self.hochgeladen = False        # device curve: the device has the current settings
        self.fertig = False             # identify: done
        self.bis, self.vorher = None, {}
        self.uebernahmen.clear()
        self.beginne_neu()

    def beginne_neu(self) -> None:
        """The next cycle starts from the current temperature, as after a takeover."""
        self.duty = None                # percent, before rounding to the steps of the device
        self.proben = deque(maxlen=MITTEL)
        self.verloren = 0
        self.temp_stand, self.faellt = None, False
        self.fremd = 0
        self.steht_seit = None
        self.stoss_bis = self.anlauf_bis = 0.0
        self.probe = None               # (until, RPM before, direction) of a duty change that is being watched
        self.reagiert = False

    @property
    def geraetekurve(self) -> bool:
        return self.kanal.art == "kurve_geraet"

    @property
    def schluessel(self) -> tuple:
        return self.geraet.id, self.kanal.id

    def ist_meiner(self, eintrag) -> bool:
        """True for the record of this channel in the state file, also after the device moved."""
        if self.geraet.backend == "hwmon":
            return (eintrag.get("backend") == "hwmon" and eintrag.get("device") == self.geraet.id
                    and eintrag.get("nr") == self.kanal.nr)
        return (eintrag.get("backend") == "liquidctl" and eintrag.get("device") == self.geraet.id
                and eintrag.get("kanal") == self.kanal.id)

    def ohne_gelerntes(self) -> dict:
        return {k: v for k, v in self.einst.items() if k not in ("min_duty", "seen", "label")}


# ---------------------------------------------------------------- the controller

class Regler:
    """Applies the settings to the devices. schritt() is one cycle and returns the seconds until the next one.

    alt: started by the unit of version 1, which neither restores nor watches: only coolers that follow their own
    curve are served. melde: receives one English line per change of state.
    status: {device id: {"channels": {channel id: {"state", "code", "detail"}}, "readings": …, "error": …}}
    identify: result of the last "which tach is it" request, or None."""

    def __init__(self, kuehlung, cfg, quellen, uhr=time.monotonic, alt=False, melde=None):
        self.kuehlung, self.quellen = kuehlung, quellen
        self._uhr, self._alt, self._melde = uhr, alt, melde or (lambda zeile: None)
        self.status, self.identify = {}, None
        self.ueberhitzt = False         # the CPU override is active
        self._heiss = 0                 # cycles in a row with a CPU at its limit
        self._cpu_ab = 0.0
        self._laeufe = {}               # (device id, channel id) -> _Lauf
        self._geraete = {}              # device id -> Geraet, also the ones that are gone
        self._fehlend = {}              # (config key, channel id) -> code of what is configured and not there
        self._ab = {}                   # device id -> time of its next cycle
        self._fremde = {}               # device id -> (time of the scan, [(pid, name)])
        self._beobachtet = set()        # ids of liquidctl devices that are only read
        self._suche_ab, self._eilig_bis = 0.0, uhr() + 60
        self._nachholen_ab = 0.0
        self._offen_melden = {}         # what could not be given back: record name -> text
        for eintrag in zustand.offen():
            if eintrag.get("backend") != "lcd":     # what the start of the service could not give back
                self._offen_melden[zustand.name(eintrag)] = ""
        self._cfg = None
        self.neu_laden(cfg)

    # ------------------------------------------------------------ settings

    def neu_laden(self, cfg) -> None:
        """Takes over changed settings; what is no longer managed is given back at once."""
        cpu_vorher = (self._cfg or {}).get("cpu")
        self._cfg = cfg
        if cpu_vorher is not None and cpu_vorher != cfg.get("cpu"):
            self.quellen.vergiss_cpu()
        self._intervall = float((cfg.get("cooling") or {}).get("interval") or 2.0)
        self.kuehlung.einstellen(cfg)
        self._suche_ab = 0.0
        self._planen()

    def _planen(self) -> None:
        """Compares the settings with what is running."""
        for geraet in self.kuehlung.geraete:
            self._geraete[geraet.id] = geraet
        gewollt, benutzt = {}, set()
        self._fehlend, self._beobachtet = {}, set()
        for geraet in self._geraete.values():
            schluessel = config._schluessel(self._cfg, geraet.id)[1]
            if schluessel is None:
                continue
            benutzt.add(schluessel)
            eigene = config.geraet(self._cfg, geraet.id)
            if geraet.backend != "hwmon" and eigene.get("monitor") is True:
                self._beobachtet.add(geraet.id)
            flaggen = {name: eigene.get(name) is True for name in ("force", "ignore_conflict")}
            for kanal_id in eigene["channels"]:
                einst = config.kanal(self._cfg, geraet.id, kanal_id)
                if einst["mode"] == "auto":
                    continue
                kanal = geraet.kanal(kanal_id)
                if kanal is None:
                    self._fehlend[geraet.id, kanal_id] = "not_found"
                    continue
                gewollt[geraet.id, kanal_id] = (geraet, kanal, einst, flaggen)
        for schluessel, werte in ((self._cfg.get("cooling") or {}).get("devices") or {}).items():
            if schluessel not in benutzt:
                for kanal_id, einst in (werte.get("channels") or {}).items():
                    if einst.get("mode") in config.VERWALTET:
                        self._fehlend[schluessel, kanal_id] = "not_found"
                if werte.get("monitor") is True or (werte.get("lcd") or {}).get("mode"):
                    self._fehlend.setdefault((schluessel, None), "not_found")

        for geraet_id, geraet in self._geraete.items():
            if geraet.backend != "hwmon" and geraet_id in self._beobachtet | {g for g, _ in gewollt}:
                geraet.freischalten(True)
        weg = [lauf for schluessel, lauf in self._laeufe.items() if schluessel not in gewollt]
        for lauf in weg:
            del self._laeufe[lauf.schluessel]
        self._loslassen(weg)
        for geraet_id, geraet in self._geraete.items():     # after giving back: that needs the connection
            if geraet.backend != "hwmon" and geraet_id not in self._beobachtet | {g for g, _ in gewollt}:
                geraet.freischalten(False)
        for schluessel, (geraet, kanal, einst, flaggen) in gewollt.items():
            lauf = self._laeufe.get(schluessel)
            if lauf is None:
                self._laeufe[schluessel] = _Lauf(geraet, kanal, einst, flaggen)
                self._ab[geraet.id] = 0.0
                continue
            vorher = lauf.ohne_gelerntes(), lauf.flaggen
            if einst.get("min_duty") != lauf.einst.get("min_duty"):
                lauf.gelernt = 0            # what counts now stands in the settings
            lauf.kanal, lauf.einst = kanal, einst
            if (lauf.ohne_gelerntes(), flaggen) != vorher:
                lauf.neu_einstellen(einst, flaggen)
                self._ab[geraet.id] = 0.0
            elif lauf.wieder_ab:            # the change may have removed the reason, e.g. 'needs_all'
                lauf.wieder_ab = self._ab[geraet.id] = 0.0
        self._status_bauen()

    def software(self) -> bool:
        """True when a channel is regulated from here (and not by the device itself)."""
        return any(not lauf.geraetekurve for lauf in self._laeufe.values())

    def nach_standby(self) -> None:
        """The machine slept: devices may have lost everything or be registered under new numbers."""
        self.quellen.vergiss_cpu()
        self.kuehlung._abgleichen(hwmon.scan(neu=True))
        jetzt = self._uhr()
        self._heiss, self._cpu_ab = 0, 0.0
        self._suche_ab, self._eilig_bis = 0.0, jetzt + 60
        self._fremde.clear()
        for geraet in self._geraete.values():
            if geraet.backend != "hwmon":
                geraet.trennen()
        for lauf in self._laeufe.values():
            lauf.aktiv = False              # its record stays, so the next takeover keeps the original values
            lauf.hochgeladen = False
            lauf.geschrieben = None
            lauf.uebernahmen.clear()
            lauf.beginne_neu()
            lauf.wieder_ab = 0.0
            self._ab[lauf.geraet.id] = 0.0
        self._planen()

    # ------------------------------------------------------------ one cycle

    def schritt(self) -> float:
        jetzt = self._uhr()
        if any(lauf.modus == "identify" and not lauf.bis
               and config.kanal(self._cfg, lauf.geraet.id, lauf.kanal.id)["mode"] != "identify"
               for lauf in self._laeufe.values()):
            self._planen()                  # the request is too old
        self._suchen(jetzt)
        self._nachholen(jetzt)
        if self._cpu_noetig() and jetzt >= self._cpu_ab - EPS:
            self._cpu_ab = jetzt + self._intervall
            self._cpu_pruefen(jetzt)
        gruppen = {geraet_id: [] for geraet_id in self._beobachtet}
        for lauf in self._laeufe.values():
            gruppen.setdefault(lauf.geraet.id, []).append(lauf)
        for geraet_id, laeufe in gruppen.items():
            if jetzt >= self._ab.get(geraet_id, 0.0) - EPS:
                self._ab[geraet_id] = jetzt + self._takt(self._geraete[geraet_id], laeufe, jetzt)
        self._status_bauen()
        termine = [self._ab.get(geraet_id, jetzt) for geraet_id in gruppen]
        if self._cpu_noetig():
            termine.append(self._cpu_ab)
        if self._fehlend or any(self._fehlt(self._geraete[g]) for g in gruppen):
            termine.append(self._suche_ab)
        return max(EPS, min(termine) - self._uhr()) if termine else SUCHE

    def _cpu_noetig(self) -> bool:
        return self.ueberhitzt or any(lauf.aktiv and not lauf.geraetekurve for lauf in self._laeufe.values())

    @staticmethod
    def _fehlt(geraet) -> bool:
        return geraet.backend == "hwmon" and geraet.pfad is None

    def _suchen(self, jetzt) -> None:
        """Looks for configured devices that are not there. One listdir, as long as nothing was plugged."""
        betroffen = {lauf.geraet.id for lauf in self._laeufe.values()}
        if not self._fehlend and not any(self._fehlt(self._geraete[g]) for g in betroffen):
            return
        if jetzt < self._suche_ab - EPS:
            return
        self._suche_ab = jetzt + (SUCHE_KURZ if jetzt < self._eilig_bis else SUCHE)
        vorher = {g.id for g in self.kuehlung.geraete}
        chips = hwmon.scan()
        if chips is not self.kuehlung._chips:
            self.kuehlung._abgleichen(chips)
        if any(liquid.kennt(schluessel) for schluessel, _ in self._fehlend):
            self.kuehlung._zusatz += [g for g in liquid.geraete(self._cfg) if g.id not in self._geraete]
            self.kuehlung._abgleichen(self.kuehlung._chips)
        if {g.id for g in self.kuehlung.geraete} != vorher:
            for lauf in self._laeufe.values():
                self._ab[lauf.geraet.id] = 0.0
            self._planen()

    def _nachholen(self, jetzt) -> None:
        """Tries again to give back what failed before and is not in our hands any more."""
        if not self._offen_melden or jetzt < self._nachholen_ab - EPS:
            return
        self._nachholen_ab = jetzt + PAUSE
        eigene = [lauf for lauf in self._laeufe.values() if lauf.aktiv]
        self._zurueckgeben(lambda e: e.get("backend") != "lcd" and not any(lauf.ist_meiner(e) for lauf in eigene))

    def _cpu_pruefen(self, jetzt) -> None:
        """The override: whatever the curves follow, a CPU at its limit makes every fan and pump run at 100 %."""
        temp, cpu = self.quellen.cpu_schnell(), self.quellen.cpu
        if temp is None or cpu is None:
            return                          # an active override stays until a temperature says that it may end
        if self.ueberhitzt:
            if temp < cpu.warm:
                self.ueberhitzt, self._heiss = False, 0
                self._melde(f"CPU {temp:.0f} degrees: back to the curves")
            return
        self._heiss = self._heiss + 1 if temp >= cpu.kritisch - 5 else 0
        if self._heiss >= 2:
            self.ueberhitzt = True
            self._melde(f"CPU {temp:.0f} degrees: all controlled channels at 100 %")
            for lauf in self._laeufe.values():
                if lauf.aktiv and not lauf.geraetekurve:    # at once, but not faster than the device can take
                    frueh = lauf.geschrieben_um + lauf.geraet.zeile.periode
                    self._ab[lauf.geraet.id] = min(self._ab.get(lauf.geraet.id, 0.0), max(jetzt, frueh))

    def _takt(self, geraet, laeufe, jetzt) -> float:
        """One cycle of one device; returns the seconds until its next one."""
        if not self._messen(geraet, laeufe, jetzt):
            for lauf in laeufe:
                lauf.aktiv = False
                self._setze(lauf, "error", "not_found")
            return SUCHE_KURZ if jetzt < self._eilig_bis else SUCHE
        periode = max(self._intervall, geraet.zeile.periode)
        wartezeit = KURVE_TAKT
        if any(lauf.aktiv for lauf in laeufe):
            self._konflikt_pruefen(geraet, laeufe, jetzt)
        if geraet.backend == "hwmon":
            self._pacht(geraet, laeufe)
        for lauf in laeufe:
            if lauf.geraetekurve:
                self._sicher(lauf, jetzt, self._geraetekurve)
        eigene = [lauf for lauf in laeufe if not lauf.geraetekurve]
        for lauf in eigene:
            if lauf.modus == "identify":
                self._sicher(lauf, jetzt, self._identify)
            elif lauf.aktiv:
                self._sicher(lauf, jetzt, self._regeln)
        neue = [lauf for lauf in eigene if not lauf.aktiv and lauf.modus != "identify" and lauf.sperre != "conflict"
                and jetzt >= lauf.wieder_ab - EPS]
        if geraet.zeile.nur_gemeinsam:
            if neue:
                self._gruppe_uebernehmen(geraet, eigene, neue, jetzt)
        else:
            for lauf in neue:
                self._sicher(lauf, jetzt, self._uebernehmen)
        if geraet.id in self._beobachtet:
            wartezeit = min(wartezeit, 2.0)
        for lauf in laeufe:
            if lauf.aktiv and not lauf.geraetekurve:
                wartezeit = min(wartezeit, periode)
            for termin in (lauf.anlauf_bis, lauf.bis or 0.0, lauf.wieder_ab):
                if termin > jetzt:
                    wartezeit = min(wartezeit, termin - jetzt)
            if lauf.aktiv and lauf.auffrischen:
                wartezeit = min(wartezeit, lauf.auffrischen)
        return wartezeit

    def _messen(self, geraet, laeufe, jetzt) -> bool:
        """Reads the device; False when it is not there."""
        if geraet.backend != "hwmon":
            geraet.messen(jetzt)            # reports its own errors when something is written
            return True
        if geraet.pfad is None and not geraet.aufloesen():
            return False
        for versuch in (1, 2):
            for kanal in geraet.kanaele:
                kanal.duty = None           # only a value that is read now may be compared with what we wrote
            pause = geraet._pause.naechstes if geraet._pause is not None else None
            geraet.messen(jetzt)
            gemessen = pause is None or jetzt >= pause
            if geraet.antwortet or not gemessen:
                break
            pfad = geraet.pfad
            if not geraet.aufloesen():
                return False
            if geraet.pfad == pfad:
                break                       # still there, it just has no value right now
        for lauf in laeufe:
            lauf.kanal = geraet.kanal(lauf.kanal.id) or lauf.kanal
            if lauf.aktiv and lauf.pfad != geraet.pfad:
                lauf.aktiv, lauf.geschrieben = False, None      # plugged in again: it starts from scratch
                lauf.beginne_neu()
        return True

    def _sicher(self, lauf, jetzt, funktion) -> None:
        """Runs one step of a channel; whatever goes wrong gives the channel back."""
        try:
            funktion(lauf, jetzt)
        except Fehler as fehler:            # a check said no
            if lauf.aktiv and not lauf.geraetekurve:
                self._loslassen([lauf])
            lauf.wieder_ab = jetzt + (KONFLIKT_TAKT if fehler.code == "conflict" else PAUSE)
            self._setze(lauf, "error", fehler.code, fehler.detail)
        except Exception as fehler:         # OSError of a driver, anything from liquidctl
            code, detail = fehlercode(fehler)
            if not lauf.geraetekurve:       # an interrupted upload is repeated; its record covers the time until then
                self._loslassen([lauf])
            lauf.hochgeladen = False
            lauf.wieder_ab = jetzt + PAUSE
            self._setze(lauf, "error", code, detail)

    # ------------------------------------------------------------ checks

    def _scan(self, geraet, jetzt, hoechstens) -> list:
        stand = self._fremde.get(geraet.id)
        if stand is None or jetzt - stand[0] >= hoechstens - EPS:
            stand = self._fremde[geraet.id] = (jetzt, konflikt.fremde(geraet))
        return stand[1]

    def _konflikt_pruefen(self, geraet, laeufe, jetzt) -> None:
        """Another program was started while we control the device: it wins, two controllers help nobody."""
        betroffen = [lauf for lauf in laeufe if lauf.aktiv and not lauf.flaggen["ignore_conflict"]]
        fremde = self._scan(geraet, jetzt, KONFLIKT_TAKT) if betroffen else []
        if fremde:
            self._loslassen(betroffen)
            for lauf in betroffen:
                lauf.hochgeladen = False
                lauf.wieder_ab = jetzt + KONFLIKT_TAKT
                self._setze(lauf, "error", "conflict", fremde[0][1])

    def _darf(self, lauf, jetzt) -> None:
        """The checks before a takeover in their fixed order. Raises Fehler; writes nothing."""
        geraet, kanal, zeile = lauf.geraet, lauf.kanal, lauf.geraet.zeile
        if not (geraet.regelbar or lauf.flaggen["force"]):
            raise Fehler("not_controllable", geraet.sperre(kanal))
        grund = geraet.sperre(kanal)
        if grund:
            raise Fehler("not_controllable", grund)
        if zeile.nur_gemeinsam:
            for anderer in geraet.kanaele:
                einst = self._laeufe.get((geraet.id, anderer.id))
                # With alle_kanaele the values of empty connectors are sent as well; that moves nothing.
                betroffen = anderer.hat_pwm and (zeile.global_enable or anderer.gesehen)
                if betroffen and (einst is None or einst.modus not in config.VERWALTET):
                    raise Fehler("needs_all")
        if geraet.backend == "hwmon" and kanal.art == "auto_restore" and zeile.enable_lesbar:
            stand = lies_zahl(kanal._en)
            if stand is None:
                raise Fehler("write_failed", f"{os.path.basename(kanal._en)} cannot be read")
            if (stand == zeile.enable_manuell and lauf.einst.get("accept_manual") is not True
                    and not any(lauf.ist_meiner(e) for e in zustand.offen())):
                raise Fehler("already_manual")
        if self._alt and not lauf.geraetekurve:
            raise Fehler("legacy_unit")
        if not lauf.flaggen["ignore_conflict"]:
            fremde = self._scan(geraet, jetzt, 1.0)
            if fremde:
                raise Fehler("conflict", fremde[0][1])
        if geraet.backend == "hwmon" and not all(host.darf_schreiben(p) for p in geraet.schreibdateien(kanal)):
            raise Fehler("no_permission")

    # ------------------------------------------------------------ takeover and release

    def _eintrag(self, lauf) -> dict:
        """How to give this channel back, from what the device says now."""
        geraet, kanal, zeile = lauf.geraet, lauf.kanal, lauf.geraet.zeile
        if geraet.backend != "hwmon":
            return geraet.eintrag(kanal)
        nr = kanal.nr
        pwm = lies_zahl(kanal._pwm)
        enable = lies_zahl(kanal._en) if kanal._en and zeile.enable_lesbar else None
        voll = [f"pwm{nr}", "255"]
        fremd, sonst = False, [voll]
        if kanal.art == "auto_restore":
            schalter = os.path.basename(kanal._en)
            fremd = enable is not None and enable == zeile.enable_manuell
            if enable is not None and not fremd:
                ziel = [[schalter, str(enable)]]
            elif zeile.enable_auto is not None:
                ziel = [[schalter, str(zeile.enable_auto)]]
            else:
                ziel, sonst = [voll], []    # unknown driver that was in manual mode already
        elif zeile.freigabe_pwm != 255:
            ziel = [[f"pwm{nr}", str(zeile.freigabe_pwm)]]
        elif geraet.name == "pwmfan" or pwm is None or pwm < MIN_FREIGABE:
            ziel, sonst = [voll], []
        else:
            ziel = [[f"pwm{nr}", str(min(pwm, 255))]]
        if zeile.wachhund == "nct6687d" and self._pachtdatei(geraet):
            ziel.append([zustand.WACHHUND, "0"])
        return {"device": geraet.id, "backend": "hwmon", "hwmon_name": geraet.name,
                "device_path": geraet._chip.geraet, "hwmon": os.path.basename(geraet.pfad), "nr": nr, "fremd": fremd,
                "gelesen": {"enable": enable, "pwm": pwm}, "ziel": ziel, "sonst": sonst}

    @staticmethod
    def _pachtdatei(geraet):
        pfad = f"{geraet.pfad}/{zustand.WACHHUND}"
        return pfad if geraet.zeile.wachhund == "nct6687d" and os.path.exists(pfad) else None

    def _pacht(self, geraet, laeufe) -> None:
        """Renews the lease of the nct6687d driver."""
        aktive = [lauf for lauf in laeufe if lauf.aktiv]
        datei = self._pachtdatei(geraet) if aktive else None
        if datei:
            try:
                schreibe(datei, PACHT)
            except OSError as fehler:
                code, detail = fehlercode(fehler)
                self._loslassen(aktive)
                for lauf in aktive:
                    lauf.wieder_ab = self._uhr() + PAUSE
                    self._setze(lauf, "error", code, detail)

    def _uebernehmen(self, lauf, jetzt) -> None:
        self._darf(lauf, jetzt)
        self._anfangen([lauf], jetzt)
        if lauf.aktiv:
            self._setze(lauf, *lauf.befund)

    def _gruppe_uebernehmen(self, geraet, laeufe, neue, jetzt) -> None:
        """A device whose one switch turns the automatic of all fans off: all channels or none."""
        try:
            for lauf in laeufe:
                if lauf.sperre == "conflict" or jetzt < lauf.wieder_ab - EPS:
                    return
                self._darf(lauf, jetzt)
            self._anfangen(laeufe, jetzt)
            for lauf in laeufe:
                if lauf.aktiv:
                    self._setze(lauf, *lauf.befund)
        except Fehler as fehler:
            if any(lauf.aktiv for lauf in laeufe):
                self._loslassen(laeufe)
            for lauf in neue:
                lauf.wieder_ab = jetzt + (KONFLIKT_TAKT if fehler.code == "conflict" else PAUSE)
                self._setze(lauf, "error", fehler.code, fehler.detail)
        except Exception as fehler:
            code, detail = fehlercode(fehler)
            self._loslassen(laeufe)
            for lauf in laeufe:
                lauf.wieder_ab = jetzt + PAUSE
                self._setze(lauf, "error", code, detail)

    def _anfangen(self, laeufe, jetzt) -> None:
        """Takes the channels over: record, watchdog, manual mode, first duty."""
        geraet, zeile = laeufe[0].geraet, laeufe[0].geraet.zeile
        werte = []
        for lauf in laeufe:
            lauf.befund = ("ok",)
            werte.append((lauf, 100 if lauf.modus == "identify" else self._bestimme(lauf, jetzt)))
        for lauf in laeufe:
            if not zustand.merke(self._eintrag(lauf)):
                raise Fehler("write_failed", "the state file cannot be written")
        for lauf in laeufe:
            lauf.aktiv, lauf.pfad = True, geraet.pfad
        if geraet.backend != "hwmon":
            for lauf, duty in werte:
                lauf.auffrischen, lauf.geschrieben = NACHSCHREIBEN, None
                self._setze_duty(lauf, duty, jetzt)
            return
        datei = self._pachtdatei(geraet)
        if datei:
            schreibe(datei, PACHT)
        if zeile.enable_manuell is not None:
            for schalter in dict.fromkeys(lauf.kanal._en for lauf in laeufe if lauf.kanal.art == "auto_restore"):
                schreibe(schalter, zeile.enable_manuell)
        if zeile.alle_kanaele:
            eigene = {lauf.kanal.nr for lauf in laeufe}
            for kanal in geraet.kanaele:        # the device gets all values at once anyway: as the driver has them
                if kanal.hat_pwm and kanal.nr not in eigene:
                    anderer = self._laeufe.get((geraet.id, kanal.id))
                    if anderer is None or not anderer.aktiv:
                        schreibe(kanal._pwm, lies_zahl(kanal._pwm, zeile.freigabe_pwm))
        for lauf, duty in werte:
            if not lauf.aktiv:
                return                      # another channel of the group was refused too often
            lauf.auffrischen = self._thinkpad_frist(zeile)
            lauf.geschrieben = None
            self._setze_duty(lauf, duty, jetzt)

    @staticmethod
    def _thinkpad_frist(zeile) -> float:
        if zeile.wachhund != "thinkpad":
            return 0.0
        frist = lies_zahl(f"{paths.SYS}/bus/platform/drivers/thinkpad_hwmon/fan_watchdog", 0)
        return max(0.5, frist / 2) if frist > 0 else 0.0

    def _loslassen(self, laeufe) -> None:
        """Gives channels back. Whatever cannot be given back now is tried again every few seconds."""
        laeufe = list(laeufe)
        for lauf in list(laeufe):
            if lauf.geraet.zeile.nur_gemeinsam and not lauf.geraetekurve:
                laeufe += [anderer for anderer in self._laeufe.values()
                           if anderer.geraet is lauf.geraet and anderer not in laeufe]
        if not laeufe:
            return
        for lauf in laeufe:
            if lauf.aktiv and lauf.geraet.backend != "hwmon" and not lauf.geraetekurve:
                lauf.geraet.trennen()       # the record is replayed over a connection of its own
            lauf.aktiv, lauf.geschrieben = False, None
            lauf.beginne_neu()
        self._zurueckgeben(lambda e: any(lauf.ist_meiner(e) for lauf in laeufe))

    def _heiss_loslassen(self, nur) -> None:
        """A device without an automatic mode does not get its old slow speed back while the CPU is too hot."""
        for eintrag in zustand.offen():
            geraet = self._geraete.get(eintrag.get("device"))
            if geraet is None or geraet.backend != "hwmon" or not geraet.pfad or not nur(eintrag):
                continue
            for kanal in geraet.kanaele:
                if kanal.nr == eintrag.get("nr") and kanal.art == "manual_only" and kanal._pwm:
                    try:
                        schreibe(kanal._pwm, 255)
                    except OSError:
                        continue            # the record is still there and is tried next
                    zustand.vergiss(eintrag)

    def _zurueckgeben(self, nur) -> list:
        if self.ueberhitzt:
            self._heiss_loslassen(nur)
        fehler = zustand.wiederherstellen(nur)
        offen = {zustand.name(eintrag): text for eintrag, text in fehler}
        for name, text in offen.items():
            if self._offen_melden.get(name) != text:
                self._melde(f"{name}: could not be given back: {text}")
        noch = {zustand.name(eintrag) for eintrag in zustand.offen()} if self._offen_melden else ()
        for name in [n for n in self._offen_melden if n not in noch]:
            del self._offen_melden[name]
        if offen and not self._offen_melden:
            self._nachholen_ab = self._uhr() + PAUSE
        self._offen_melden.update(offen)
        return fehler

    def freigeben(self, nur=None) -> list:
        """Gives back every channel, or one: (device id, channel id). May be called again; returns what failed."""
        if nur is not None:
            lauf = self._laeufe.get(tuple(nur))
            if lauf is not None:
                self._loslassen([lauf])
            return []
        self._loslassen(self._laeufe.values())
        fehler = self._zurueckgeben(lambda e: e.get("backend") != "lcd")
        for geraet in self._geraete.values():
            if geraet.backend != "hwmon":
                geraet.trennen()
        return fehler

    # ------------------------------------------------------------ curves inside the device

    def _geraetekurve(self, lauf, jetzt) -> None:
        kanal = lauf.kanal
        if lauf.modus == "identify":
            if not lauf.fertig:             # the driver says itself which speed belongs to which channel
                self.identify = {"channel": kanal.id, "device": lauf.geraet.id, "tach": kanal.tach,
                                 "before": kanal.rpm, "after": kanal.rpm}
                lauf.fertig = True
            return
        if jetzt < lauf.wieder_ab - EPS:
            return
        if lauf.geraet.backend != "hwmon":
            if lauf.hochgeladen and not lauf.geraet.neu_verbunden(kanal):
                return
            if lauf.geraet.fehler and lauf.geraet.fehler[0] != "write_failed":
                raise Fehler(*lauf.geraet.fehler)
            self._darf(lauf, jetzt)
            lauf.geraet.setze_kurve(kanal, lauf.einst)
        else:
            stand = lies_zahl(kanal._en) if kanal._en else None
            if lauf.hochgeladen and lauf.pfad == lauf.geraet.pfad and stand in (2, None):
                return
            self._darf(lauf, jetzt)
            self._lade_hoch(lauf, stand)
        lauf.hochgeladen, lauf.aktiv, lauf.pfad = True, True, lauf.geraet.pfad
        self._setze(lauf, "ok")

    def _lade_hoch(self, lauf, stand) -> None:
        """Loads a curve into a Kraken, which follows it on its own from then on, also when the PC hangs.

        A record with the complete curve exists while this runs: killed in the middle, the cooler would stay at a
        fixed speed. It goes away with the last write, because then there is nothing to give back."""
        geraet, nr = lauf.geraet, lauf.kanal.nr
        pfad = geraet.pfad
        pwm = [round(p * 255 / 100) for p in kurven.kurve_kraken(lauf.kanal.rolle, lauf.einst)]
        punkte = [(f"temp{nr}_auto_point{stelle}_pwm", punkt) for stelle, punkt in enumerate(pwm, 1)]
        eintrag = {"device": geraet.id, "backend": "hwmon", "hwmon_name": geraet.name,
                   "device_path": geraet._chip.geraet, "hwmon": os.path.basename(pfad), "nr": nr, "fremd": False,
                   "gelesen": {"enable": stand, "pwm": None},
                   "ziel": [[name, str(punkt)] for name, punkt in punkte] + [[f"pwm{nr}_enable", "2"]],
                   "sonst": [[f"pwm{nr}", "255"]]}
        zustand.merke(eintrag, ersetzen=True)       # without it the upload is still better than no curve
        if stand == 2:
            # While a curve is active the driver sends every single point, which can be too much for the device:
            # a fixed value for that time.
            schreibe(f"{pfad}/pwm{nr}", max(pwm[:VOLL_AB - 20]))
            schreibe(f"{pfad}/pwm{nr}_enable", 1)
        for name, punkt in punkte:
            schreibe(f"{pfad}/{name}", punkt)
        schreibe(f"{pfad}/pwm{nr}_enable", 2)
        zustand.vergiss(eintrag)

    # ------------------------------------------------------------ curves from here

    def _regeln(self, lauf, jetzt) -> None:
        """One cycle of a channel in our hands."""
        kanal, zeile = lauf.kanal, lauf.geraet.zeile
        if kanal.art == "auto_restore" and zeile.enable_lesbar and lauf.geraet.backend == "hwmon":
            if kanal.enable is not None and kanal.enable != zeile.enable_manuell:
                self._noch_einmal(lauf, jetzt)      # the firmware or another program took it back
                return
        if lauf.geraet.backend != "hwmon" and lauf.geraet.neu_verbunden(kanal):
            lauf.geschrieben = None         # it may have been without power
        if self._fremder_wert(lauf):
            self._konflikt(lauf)
            return
        self._stillstand(lauf, jetzt)
        duty, fremd = self._bestimme(lauf, jetzt), lauf.fremd
        if lauf.befund[0] != "ok" and lauf.geschrieben == 255 and zeile.pwm_echt and lauf.geraet.backend == "hwmon":
            # In an emergency a foreign value is not left alone until it counts as a conflict.
            if lies_zahl(kanal._pwm, 255) < 255 - TOLERANZ:
                lauf.geschrieben = None
        self._setze_duty(lauf, duty, jetzt)
        lauf.fremd = fremd if lauf.befund[0] != "ok" else lauf.fremd
        if lauf.aktiv:                      # not let go in the middle of it
            self._setze(lauf, *lauf.befund)

    def _konflikt(self, lauf) -> None:
        laeufe = [lauf]
        if lauf.geraet.zeile.nur_gemeinsam:
            laeufe = [einer for einer in self._laeufe.values() if einer.geraet is lauf.geraet]
        self._loslassen(laeufe)
        for einer in laeufe:
            einer.sperre = "conflict"
            self._setze(einer, "error", "conflict")

    def _noch_einmal(self, lauf, jetzt) -> None:
        """Takes a channel over again that somebody has taken from us; gives up when that happens too often."""
        lauf.uebernahmen.append(jetzt)
        while lauf.uebernahmen and jetzt - lauf.uebernahmen[0] > MEHRFACH_ZEIT:
            lauf.uebernahmen.popleft()
        if len(lauf.uebernahmen) > MEHRFACH:
            self._konflikt(lauf)
            return
        lauf.geschrieben = None
        gruppe = [lauf]
        if lauf.geraet.zeile.nur_gemeinsam:
            gruppe = [einer for einer in self._laeufe.values() if einer.geraet is lauf.geraet]
        for einer in gruppe:
            self._darf(einer, jetzt)
        self._anfangen(gruppe, jetzt)

    def _fremder_wert(self, lauf) -> bool:
        """True when the device shows another duty than ours for the third cycle in a row."""
        zeile, duty = lauf.geraet.zeile, lauf.kanal.duty
        if duty is None or lauf.geschrieben is None or not zeile.pwm_echt or lauf.geraet.backend != "hwmon":
            return False
        toleranz = TOLERANZ_FREMD if zeile.anzeige == treiber.UNBEKANNT.anzeige else TOLERANZ
        if abs(duty * 255 / 100 - lauf.geschrieben) <= toleranz:
            lauf.fremd = 0
            return False
        lauf.fremd += 1
        return lauf.fremd >= FREMD_ZYKLEN

    def _stillstand(self, lauf, jetzt) -> None:
        """Watches the speed: a fan that should turn and does not gets full speed, and a higher floor afterwards."""
        kanal, rpm = lauf.kanal, lauf.kanal.rpm
        if lauf.probe is not None and rpm is not None:
            bis, vorher, richtung = lauf.probe
            if (rpm - vorher) * richtung >= max(50, vorher * REAKTION / 100):
                lauf.reagiert = True
            if lauf.reagiert or jetzt > bis:
                lauf.probe = None
        if rpm is None or rpm > 0 or not lauf.geschrieben:
            lauf.steht_seit = None
            return
        if lauf.steht_seit is None:
            lauf.steht_seit = jetzt
        # On a board, pwmN need not belong to fanN: without proof a header nobody uses would raise the alarm.
        sicher = lauf.geraet.klasse != "board" or lauf.einst.get("tach") is not None or lauf.reagiert
        if not kanal.gesehen or not sicher or lauf.sperre or jetzt < lauf.stoss_bis - EPS:
            return
        if jetzt - lauf.steht_seit <= STEHT:
            return
        duty = round(lauf.geschrieben * 100 / 255)
        lauf.stillstaende += 1
        lauf.steht_seit = jetzt
        if lauf.stillstaende > 1 and duty > 60:
            lauf.sperre = "stall"
            return
        lauf.stoss_bis = jetzt + STOSS
        if duty <= 60:                      # a fan that stands at more than that is not helped by a higher floor
            lauf.gelernt = max(lauf.gelernt, duty + 10)
            self._lerne(lauf)

    def _lerne(self, lauf) -> None:
        def merke(cfg):
            if config.kanal(cfg, lauf.geraet.id, lauf.kanal.id)["mode"] != "auto":
                eintrag = config.eintrag(cfg, lauf.geraet.id, lauf.kanal.id)
                eintrag["min_duty"] = max(lauf.gelernt, eintrag.get("min_duty") or 0)
                eintrag["seen"] = True
        try:
            config.aendern(merke)
        except OSError:
            pass                            # it is still known until the service ends

    def _bestimme(self, lauf, jetzt) -> int:
        """Duty in percent for this cycle; notes the state that goes with it in lauf.befund."""
        soll, notlauf = self._soll(lauf)
        if self.ueberhitzt:
            soll, notlauf = 100, ("failsafe", "overtemp")
        elif lauf.sperre == "stall":
            soll, notlauf = 100, ("error", "fan_stalled")
        elif jetzt < lauf.stoss_bis - EPS:
            soll, notlauf = 100, ("failsafe", "fan_stalled")
        if notlauf:
            lauf.duty, lauf.temp_stand, lauf.befund = 100, None, notlauf
            return 100
        lauf.befund = ("ok",)
        alt = lauf.duty
        mittel = sum(lauf.proben) / len(lauf.proben) if lauf.proben else None
        if alt is None or soll >= alt:
            if soll != alt:
                lauf.temp_stand = mittel
            if alt == 0 and soll > 0:
                lauf.anlauf_bis = jetzt + ANLAUF
            lauf.faellt, neu = False, soll
        else:
            lauf.faellt = (lauf.faellt or mittel is None or lauf.temp_stand is None
                           or mittel <= lauf.temp_stand - HYSTERESE)
            neu = alt
            if lauf.faellt:
                neu = max(soll, alt - FALLEN)
                if 0 < neu < self._boden(lauf):
                    neu = soll              # between the floor and standing still there is nothing
                if neu == soll:
                    lauf.faellt, lauf.temp_stand = False, mittel
        lauf.duty = neu
        if jetzt < lauf.anlauf_bis - EPS:
            return max(neu, ANLAUF_DUTY)
        return neu

    @staticmethod
    def _boden(lauf) -> int:
        return max(lauf.kanal.min_duty, lauf.gelernt)

    def _soll(self, lauf) -> tuple:
        """(percent that the curve asks for now, None or (state, code))"""
        punkte = kurven.punkte(lauf.kanal.rolle, lauf.quelle, lauf.einst)
        boden = self._boden(lauf)
        temp, art = self.quellen.wert(lauf.quelle, lauf.geraet)
        if art == "ok" and not (temp is not None and 1 <= temp <= 120):
            art = "lost"
        if art == "lost":
            lauf.verloren += 1
            if lauf.verloren > VERLOREN or not lauf.proben or lauf.duty is None:
                lauf.proben.clear()
                return 100, ("failsafe", "sensor_lost")
            return lauf.duty, None
        lauf.verloren = 0
        if art == "asleep":
            lauf.proben.clear()
            return max(boden, round(punkte[0][1])), None
        lauf.proben.append(temp)
        mittel = sum(lauf.proben) / len(lauf.proben)
        cpu = self.quellen.cpu if lauf.quelle in ("cpu", "max") else None
        if max(temp, mittel) >= kurven.voll_ab(lauf.quelle, None if cpu is None else cpu.kritisch):
            return 100, None
        if lauf.kanal.darf_stehen and lauf.modus == "preset" and mittel < punkte[0][0]:
            return 0, None
        return max(boden, min(100, kurven.duty(punkte, mittel))), None

    def _setze_duty(self, lauf, duty, jetzt) -> None:
        """Writes the duty when that changes something. Raises OSError or whatever liquidctl raises."""
        geraet, kanal, zeile = lauf.geraet, lauf.kanal, lauf.geraet.zeile
        wert, alt = treiber.roh(zeile, duty), lauf.geschrieben
        if alt is not None:
            schritt = abs(wert - alt)
            genug = schritt >= 2 and schritt * 100 / 255 >= zeile.min_schritt - 0.3
            faellig = lauf.auffrischen and jetzt - lauf.geschrieben_um >= lauf.auffrischen - EPS
            if not faellig and (not schritt or not genug and wert not in (0, 255)):
                return
        if geraet.backend != "hwmon":
            geraet.setze_duty(kanal, duty)
        else:
            try:
                schreibe(kanal._pwm, wert)
            except OSError as fehler:
                if fehler.errno != errno.EBUSY or lauf.modus == "identify":
                    raise
                lauf.geschrieben = None     # not in manual mode any more (nct6775, it87, nct6683)
                if not lauf.uebernahmen or lauf.uebernahmen[-1] != jetzt:
                    self._noch_einmal(lauf, jetzt)
                return                      # refused twice in one cycle: again in the next one
        if alt is not None and kanal.rpm is not None and abs(wert - alt) * 100 / 255 >= REAKTION:
            lauf.probe = (jetzt + STEHT, kanal.rpm, 1 if wert > alt else -1)
        lauf.geschrieben, lauf.geschrieben_um, lauf.fremd = wert, jetzt, 0

    # ------------------------------------------------------------ which tach belongs to this channel?

    @staticmethod
    def _drehzahlen(geraet) -> dict:
        """{K: RPM of fanK_input}, whatever tach numbers the settings name."""
        if geraet.backend != "hwmon":
            return {k.nr: k.rpm for k in geraet.kanaele}
        keine = {k.nr for k in geraet.kanaele if k.rolle == "flow"}
        return {nr: lies_zahl(pfad) for nr, _, pfad in geraet._chip.fans if nr not in keine}

    def _identify(self, lauf, jetzt) -> None:
        if lauf.fertig or jetzt < lauf.wieder_ab - EPS:
            return
        geraet, kanal = lauf.geraet, lauf.kanal
        if lauf.bis is None:
            lauf.vorher = self._drehzahlen(geraet)
            self.identify = None
            if not lauf.aktiv:
                self._uebernehmen(lauf, jetzt)
            else:
                self._setze_duty(lauf, 100, jetzt)
            lauf.bis = jetzt + max(IDENTIFY, geraet.zeile.messpause, geraet.zeile.periode)
            self._setze(lauf, "ok")
            return
        if jetzt < lauf.bis - EPS:
            return
        bester, zuwachs, nachher = None, 0, self._drehzahlen(geraet)
        for nr, vorher in lauf.vorher.items():
            if vorher is not None and nachher.get(nr) is not None:
                mehr = nachher[nr] - vorher
                if mehr >= max(60, vorher * REAKTION / 100) and mehr > zuwachs:
                    bester, zuwachs = nr, mehr
        self.identify = {"channel": kanal.id, "device": geraet.id, "tach": bester,
                         "before": lauf.vorher.get(bester), "after": nachher.get(bester)}
        lauf.fertig, lauf.bis = True, None
        self._loslassen([lauf])

    # ------------------------------------------------------------ state for the other windows

    def _setze(self, lauf, zustand_, code=None, detail="") -> None:
        neu = {"state": zustand_}
        if code:
            neu.update(code=code, detail=detail or "")
        lauf.status = neu
        text = " ".join(str(teil) for teil in (zustand_, code, detail) if teil)
        if lauf.meldung != text:
            if lauf.meldung is not None or zustand_ != "ok":
                self._melde(f"{lauf.geraet.id} {lauf.kanal.id}: {text}")
            lauf.meldung = text

    def _status_bauen(self) -> None:
        geraete = {}
        for (geraet_id, kanal_id), lauf in self._laeufe.items():
            geraete.setdefault(geraet_id, {}).setdefault("channels", {})[kanal_id] = lauf.status
        for (schluessel, kanal_id), code in self._fehlend.items():
            eintrag = geraete.setdefault(schluessel, {})
            if kanal_id is not None:
                eintrag.setdefault("channels", {})[kanal_id] = {"state": "error", "code": code, "detail": ""}
            else:
                eintrag["error"] = {"state": "error", "code": code, "detail": ""}
        for geraet_id, geraet in self._geraete.items():
            if geraet.backend != "hwmon" and (geraet_id in geraete or geraet_id in self._beobachtet):
                eintrag = geraete.setdefault(geraet_id, {})
                eintrag["readings"] = geraet.werte()
                if geraet.fehler:
                    eintrag["error"] = {"state": "error", "code": geraet.fehler[0], "detail": geraet.fehler[1]}
        self.status = geraete

    def zustand(self) -> str:
        """'ok', 'failsafe' or 'error': the worst state of all channels."""
        arten = {k["state"] for g in self.status.values() for k in g.get("channels", {}).values()}
        return "error" if "error" in arten else "failsafe" if "failsafe" in arten else "ok"
