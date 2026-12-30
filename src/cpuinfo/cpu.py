"""CPU cores, load, clock, temperature and throttling (Kern, Monitor)."""
# i18n: done

from __future__ import annotations

import glob
import time

from . import cpu_temp, cpu_topo, paths
from .sysfs import Takt, leser, lies

GEBREMST_ANZEIGE = 10       # seconds that one throttle event stays visible
KUEHLGERAETE_TAKT = 5       # seconds between two looks at the kernel's cooling devices
SUCHE_TAKT = 30             # seconds between two searches for a CPU temperature that is missing
STARR_NACH = 20             # seconds of clearly changed load without any reaction of the temperature
STARR_LAST = 50             # what "clearly changed" means, in percentage points
_MITTEL = 5                 # seconds after a movement of the temperature whose average load is the reference
_STAT_GRENZE = 1 << 22
_KUEHLGERAETE = ("Processor", "cpufreq-cpu", "thermal-cpufreq-", "intel_powerclamp")


class Kern:
    """One physical core.

    name         'P0', 'E3', 'C7' (German 'K7'); art: the kind letter; paket: index of the socket
    threads      its CPU numbers; schluessel: the first of them
    max_mhz, mhz None without cpufreq
    temp         value of the core's own sensor, None when there is none; temp_max: highest since the last reset
    gruppe       index into Monitor.temp_gruppen, None when no group sensor covers this core
    auslastung   percent, mean of its threads; anteile: {thread: (nice, user, system)} in percent"""
    __slots__ = ("name", "art", "paket", "threads", "max_mhz", "temp", "temp_max", "mhz", "auslastung", "anteile",
                 "gruppe", "schluessel", "_temp", "_takt")

    def __init__(self, name, info):
        self.name, self.art, self.paket, self.threads = name, info.art, info.paket, list(info.threads)
        self.schluessel = info.schluessel
        self.max_mhz = None if info.max_khz is None else info.max_khz // 1000
        self.temp = self.temp_max = self.mhz = self.gruppe = None
        self.auslastung = 0.0
        self.anteile = {t: (0.0, 0.0, 0.0) for t in self.threads}
        self._temp = None       # Leser of the core's sensor
        self._takt = ()         # Leser of scaling_cur_freq, one per thread

    def __repr__(self):
        return f"<Kern {self.name} {self.threads}>"


def lies_stat(einer) -> dict:
    """{cpu: (nice, user, kernel, total)} in clock ticks from an open /proc/stat (a Leser).

    Only the lines of the CPUs are looked at. When they do not fit into the buffer it grows for good."""
    werte = {}
    if einer is None:
        return werte
    roh = einer.roh() or b""
    while einer.n < _STAT_GRENZE and _abgeschnitten(roh, einer.n):
        einer.n *= 2
        mehr = einer.roh() or b""
        if len(mehr) <= len(roh):
            break
        roh = mehr
    if len(roh) >= einer.n:
        roh = roh[:roh.rfind(b"\n") + 1]       # still cut off: the last line may be half a line
    for zeile in roh.split(b"\n"):
        if not zeile.startswith(b"cpu"):
            if zeile:
                break
            continue
        felder = zeile.split()
        nummer = felder[0][3:]
        if not nummer:
            continue            # the line of all CPUs together
        try:
            ticks = [int(f) for f in felder[1:9]]
            if len(ticks) < 3:
                continue
            werte[int(nummer)] = (ticks[1], ticks[0], ticks[2] + sum(ticks[5:]), sum(ticks))
        except ValueError:
            continue            # a line this program does not understand
    return werte


def _abgeschnitten(roh, n) -> bool:
    """True when the reading ends before the first line that is not about a CPU."""
    if not roh or len(roh) < n and roh.endswith(b"\n"):
        return False
    letzte = roh.rfind(b"\n")
    if letzte < 0:
        return True
    rest = roh[letzte + 1:]         # the beginning of the next line, may be empty
    ganze = roh[roh.rfind(b"\n", 0, letzte) + 1:letzte]
    return ganze.startswith(b"cpu") and b"cpu".startswith(rest[:3])


class Monitor:
    """Everything about the CPU in one place.

    modell, hersteller ('intel', 'amd', 'arm', 'other'), virtuell (VM or container), kerne [Kern], pakete
    temp, temp_min, temp_max    hottest CPU temperature, None without a sensor
    warm, kritisch              whole degrees, always set; kritisch_geraten: no driver reported it
    betriebspunkt               True when the CPU is designed to run at 'kritisch' under full load
    temp_quelle, temp_verlaesslich, temp_je_kern, temp_grund (why there is no temperature, a code)
    temp_gruppen                [(label, temperature, cpus)]
    hat_takt, auslastung        percent of all threads; ticks_belegt: busy clock ticks of all CPUs since boot
    cfg: the settings (cpu.warn, cpu.crit); without them the driver's thresholds apply."""

    def __init__(self, cfg=None, uhr=time.monotonic):
        self._cfg, self._uhr = cfg or {}, uhr
        self.modell, self.hersteller, self._familie = cpu_topo.kennung()
        self.virtuell = cpu_topo.umgebung() is not None
        self.temp = self.temp_min = self.temp_max = None
        self.auslastung, self.ticks_belegt = 0.0, 0
        self._fuehler = None
        self._stat_leser = None
        self._gebremst_bis = None
        self._kuehlt = False
        self._aufbauen(False)
        self._stat = self._lies_stat()
        self.reset()

    # ------------------------------------------------------------ discovery

    def _aufbauen(self, neu):
        topo = cpu_topo.lies_topologie()
        maxima = {kern.schluessel: kern.temp_max for kern in getattr(self, "kerne", ())}
        self.kerne = [Kern(name, info) for name, info in zip(cpu_topo.namen(topo), topo)]
        for kern in self.kerne:
            kern.temp_max = maxima.get(kern.schluessel)
        self.pakete = len({kern.paket for kern in self.kerne})
        faeden = sum(len(kern.threads) for kern in self.kerne)
        self._stat_leser = leser(f"{paths.PROC}/stat", max(16384, 128 * (faeden + 2)))
        self._takt_suchen()
        self._topo = topo
        self._uebernehmen(self._finde_sensoren(neu))
        self._drossel_suchen()

    def _takt_suchen(self):
        self._regler = []       # [(Leser, [Kern])]: clocks that several cores share
        fest = cpu_topo.feste_mhz()
        if self.hersteller in ("intel", "amd"):
            for kern in self.kerne:
                pfade = [f"{paths.SYS}/devices/system/cpu/cpu{t}/cpufreq/scaling_cur_freq" for t in kern.threads]
                kern._takt = tuple(filter(None, (leser(pfad) for pfad in pfade)))
        else:
            for ordner, cpus in cpu_topo.cpufreq_regler():
                betroffen = [kern for kern in self.kerne if kern.schluessel in cpus]
                einer = leser(f"{ordner}/scaling_cur_freq") if betroffen else None
                if einer is not None:
                    self._regler.append((einer, betroffen))
        mit_takt = {kern.schluessel for _, gruppe in self._regler for kern in gruppe}
        for kern in self.kerne:
            if not kern._takt and kern.schluessel not in mit_takt:
                kern.mhz = fest.get(kern.schluessel)
        self.hat_takt = bool(mit_takt) or any(kern._takt or kern.mhz is not None for kern in self.kerne)

    def _finde_sensoren(self, neu):
        self._suche_ab = self._uhr() + SUCHE_TAKT
        return cpu_temp.finde(self._topo, self.modell, self._familie, self._cfg, neu)

    def _uebernehmen(self, f):
        self._fuehler = f
        self.temp_quelle, self.temp_je_kern = f.quelle, bool(f.kerne)
        self.warm, self.kritisch, self.kritisch_geraten = f.warm, f.kritisch, f.kritisch_geraten
        self.betriebspunkt = f.betriebspunkt
        self.temp_grund = None if f.quelle else cpu_temp.grund()
        self.temp_gruppen = [(g.label, g.temp, g.cpus) for g in f.gruppen]
        gruppe_von = {cpu: i for i, g in enumerate(f.gruppen) for cpu in g.cpus}
        for kern in self.kerne:
            kern._temp = f.kerne.get(kern.schluessel)
            kern.gruppe = gruppe_von.get(kern.schluessel)
            if kern._temp is None:
                kern.temp = kern.temp_max = None
        # judging whether the source reacts to load at all, see _reaktion_pruefen()
        self._starr, self._starr_wert, self._starr_seit, self._starr_last = False, None, None, None
        self._mittel, self._mittel_dauer, self._reaktion_zeit = 0.0, 0.0, None

    def _drossel_suchen(self):
        basis = f"{paths.SYS}/devices/system/cpu"
        pfade = [f"{basis}/cpu{kern.schluessel}/thermal_throttle/core_throttle_count" for kern in self.kerne]
        erste = {}
        for kern in self.kerne:
            erste.setdefault(kern.paket, kern.schluessel)
        pfade += [f"{basis}/cpu{cpu}/thermal_throttle/package_throttle_count" for cpu in erste.values()]
        self._drossel = [[einer, einer.zahl()] for einer in map(leser, pfade) if einer is not None]
        geraete = [ordner for ordner in glob.glob(f"{paths.SYS}/class/thermal/cooling_device*")
                   if (lies(f"{ordner}/type") or "").startswith(_KUEHLGERAETE)]
        self._kuehlgeraete = [einer for einer in (leser(f"{ordner}/cur_state") for ordner in geraete) if einer]
        self._kuehl_takt = Takt(KUEHLGERAETE_TAKT)

    def neu_suchen(self, cfg=None) -> None:
        """Rebuilds the cores and sensors: CPUs came or went, a sensor stopped answering, or new settings (cfg)."""
        if cfg is not None:
            self._cfg = cfg
        alte = self._leser()
        self._aufbauen(True)
        jetzt = {id(einer) for einer in self._leser()}
        for einer in alte:
            if id(einer) not in jetzt:
                einer.schliessen()      # it opens again by itself if anybody still uses it

    def _leser(self) -> list:
        alle = [einer for kern in self.kerne for einer in kern._takt] + [einer for einer, _ in self._regler]
        return alle + [einer for einer, _ in self._drossel] + self._kuehlgeraete + self._fuehler.alle()

    # ------------------------------------------------------------ measuring

    @property
    def temp_verlaesslich(self) -> bool:
        """False without a sensor, for placeholder sources, and while the value does not react to the load."""
        return self._fuehler.verlaesslich and not self._starr

    @property
    def temp_fehlend(self) -> int:
        """How many package sensors gave no value at the last paket_temp()."""
        return self._fuehler.fehlend

    def paket_temp(self):
        """Hottest package sensor right now, read without the detour over single cores; None when none answers."""
        return self._fuehler.schnell_temp()

    def regel_temp(self):
        """The control temperature for fan curves (Tctl on AMD) right now."""
        return self._fuehler.regel_temp()

    def _lies_stat(self) -> dict:
        return lies_stat(self._stat_leser)

    def reset(self) -> None:
        """Highest and lowest values start again from the current ones."""
        self.temp_min = self.temp_max = self.temp
        for kern in self.kerne:
            kern.temp_max = kern.temp

    def messen(self, kerne=True, takt=True) -> None:
        """One measuring tick. kerne=False skips the sensors of the single cores, takt=False the clocks."""
        jetzt = self._uhr()
        self._last_messen()
        if takt:
            self._takt_messen()
        temp = paket = self.paket_temp()
        if kerne and self.temp_je_kern:
            for kern in self.kerne:
                wert = kern._temp.milli() if kern._temp is not None else None
                kern.temp = wert = wert if cpu_temp.plausibel(wert) else None
                if wert is not None:
                    if kern.temp_max is None or wert > kern.temp_max:
                        kern.temp_max = wert
                    if temp is None or wert > temp:
                        temp = wert
        if self._fuehler.gruppen:
            self.temp_gruppen = [(g.label, g.lies(), g.cpus) for g in self._fuehler.gruppen]
            for _, wert, _ in self.temp_gruppen:
                if wert is not None and (temp is None or wert > temp):
                    temp = wert
        self.temp = temp            # the hottest spot counts, for the display and for the cut-off
        if temp is not None:
            self.temp_min = temp if self.temp_min is None else min(temp, self.temp_min)
            self.temp_max = temp if self.temp_max is None else max(temp, self.temp_max)
        self._reaktion_pruefen(jetzt, paket)
        if paket is not None and self._fuehler.verlaesslich:
            self._suche_ab = jetzt + SUCHE_TAKT
        elif jetzt >= self._suche_ab:           # a driver was loaded later, or the device came back elsewhere
            gefunden = self._finde_sensoren(paket is None and self.temp_quelle is not None)
            if paket is None or gefunden.quelle != self.temp_quelle:
                self._uebernehmen(gefunden)

    def _last_messen(self):
        neu, alt = self._lies_stat(), self._stat
        if not neu:
            return
        gesamt_last, faeden = 0.0, 0
        for kern in self.kerne:
            anteile, last = kern.anteile, 0.0
            for t in kern.threads:
                n, v = neu.get(t), alt.get(t)
                if n is not None and v is not None and n[3] > v[3]:
                    f = 100.0 / (n[3] - v[3])
                    a, b, c = (n[0] - v[0]) * f, (n[1] - v[1]) * f, (n[2] - v[2]) * f
                    # single counters may run backwards a little, their sum does not
                    anteile[t] = (min(100.0, max(0.0, a)), min(100.0, max(0.0, b)), min(100.0, max(0.0, c)))
                a, b, c = anteile[t]
                last += a + b + c
            kern.auslastung = last / len(kern.threads)
            gesamt_last += last
            faeden += len(kern.threads)
        self._stat = neu
        self.auslastung = gesamt_last / max(1, faeden)
        self.ticks_belegt = sum(w[0] + w[1] + w[2] for w in neu.values())

    def _takt_messen(self):
        for kern in self.kerne:
            anzahl = len(kern._takt)
            if anzahl == 0:
                continue
            einer = kern._takt[0]
            if anzahl > 1 and anzahl == len(kern.threads):
                # Threads of a core share its clock, but the kernel's sample of an idle thread is old:
                # one read, from the thread that worked most.
                meiste = -1.0
                for t, kandidat in zip(kern.threads, kern._takt):
                    last = sum(kern.anteile[t])
                    if last > meiste:
                        meiste, einer = last, kandidat
            khz = einer.zahl()
            kern.mhz = khz // 1000 if khz is not None and khz > 0 else None
        for einer, gruppe in self._regler:
            khz = einer.zahl()
            for kern in gruppe:
                kern.mhz = khz // 1000 if khz is not None and khz > 0 else None

    def _reaktion_pruefen(self, jetzt, temp):
        """Notices a sensor that shows the same value whatever the CPU does.

        A value that merely stays constant at a constant load is healthy, many sensors report whole degrees.
        Suspicious is one that does not move by even 1 °C although the load has been more than 50 points
        away for 20 s from its average just after the last movement. The time before that movement does not
        count: a value that fell at once when the load ended has reacted, however constant it is afterwards."""
        dauer = 0.0 if self._reaktion_zeit is None else max(0.0, jetzt - self._reaktion_zeit)
        self._reaktion_zeit = jetzt
        if temp is None:
            self._starr_seit = None
            return
        if self._starr_wert is None or abs(temp - self._starr_wert) >= 1:
            self._starr, self._starr_wert, self._starr_seit, self._starr_last = False, temp, None, None
            self._mittel = self._mittel_dauer = 0.0
            return
        if self._starr_last is None:
            self._mittel += self.auslastung * dauer
            self._mittel_dauer += dauer
            if self._mittel_dauer >= _MITTEL:
                self._starr_last = self._mittel / self._mittel_dauer
            return
        if abs(self.auslastung - self._starr_last) <= STARR_LAST:
            self._starr_seit = None
        elif self._starr_seit is None:
            self._starr_seit = jetzt
        elif jetzt - self._starr_seit >= STARR_NACH:
            self._starr = True

    def gebremst(self):
        """'thermal' while the CPU slows itself down because of heat, 'limit' at its limit under load, else None.

        Meant to be asked about once a second. An event of the counters stays visible for 10 s."""
        jetzt = self._uhr()
        for eintrag in self._drossel:
            stand = eintrag[0].zahl()
            if stand is not None:
                if eintrag[1] is not None and stand > eintrag[1]:
                    self._gebremst_bis = jetzt + GEBREMST_ANZEIGE
                eintrag[1] = stand
        if self._kuehl_takt.faellig(jetzt):
            self._kuehlt = any((einer.zahl() or 0) > 0 for einer in self._kuehlgeraete)
        if self._kuehlt or self._gebremst_bis is not None and jetzt < self._gebremst_bis:
            return "thermal"
        if self.temp is not None and self.temp_verlaesslich and self.temp >= self.kritisch - 1 and self.auslastung > 50:
            return "limit"
        return None
