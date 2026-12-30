"""Aggregation of all measurements and the warnings derived from them."""
# i18n: done

from __future__ import annotations

import time

from . import config, cpu_topo, host
from .cooling import modell, status
from .cooling.konflikt import fremde
from .fmt import grad, groesse
from .gpu.basis import finde_gpus
from .gpu.fdinfo import FdinfoScanner
from .history import Verlauf, migriere_gpu
from .i18n import _, n_
from .konst import KUEHLUNG_TAKT, LANGSAM, PCIE_TAKT
from .power import Strom
from .procs import Energie, Prozesse
from .sysfs import Takt
from .system import System

BLEIBT = 10             # seconds that a warning stays, otherwise the line flickers
PUMPE_STEHT = 5         # seconds without a turn after which a pump counts as standing
GPUS_IM_VERLAUF = 4     # cards with a history of their own
TOPOLOGIE_TAKT = 5.0    # seconds between two looks at which CPUs are online
WASSER = "wasser"       # name of the series "liquid" in version 1
# Ranks of the warnings; the smallest one is the most urgent and comes first
GEFAHR, FEHLER, HITZE, KNAPP, HINWEIS = range(5)
FREMDE_TAKT = 10.0      # seconds between two searches for other programs that control the fans
# Codes of the service that mean: a fan is not driven the way the user wants it
_NOTFALL = frozenset(("overtemp", "fan_stalled", "sensor_lost"))


class Werte:
    """All measurements together, with history and highest values.

    monitor     cpu.Monitor, measured by takt() or by the caller
    cfg         the settings; einstellen(cfg) replaces them
    kuehlung    modell.Kuehlung: every cooler, fan and pump the kernel knows
    dienst      parsed status file of the cooling service, None when none runs
    bedarf      what the screen shows, None: everything. Set with setze_bedarf():
                'kerne' (temperature of every core), 'takt' (clocks), 'gpu' (a GPU box), 'gpu_detail', 'pcie',
                'gpu_prozesse' (GPU columns), 'prozesse' (a process list), 'io', 'shr' (those columns for all
                processes), 'io_sichtbar' (for the rows on screen), 'sensoren', 'platine' (those of the motherboard
                and its fans in detail), 'hdd' (rotating drives too)
    stand       grows with every new column of the history
    laden       False: leave the history file alone (--once)"""

    def __init__(self, monitor, cfg=None, laden=True):
        self.monitor, self.cfg = monitor, config.laden() if cfg is None else cfg
        self.strom = Strom()
        self.strom.messen()         # an Intel iGPU asks for its share of the power while it is searched
        self.gpus = finde_gpus(cpu_watt=lambda name: self.strom.watt.get(name))
        self.fdinfo, self._fdinfo_lief = FdinfoScanner(self.gpus), False
        self.system, self.prozesse = System(), Prozesse()
        self.kuehlung = modell.finde(self.cfg)
        self.dienst = None
        self.llm = {}               # pid -> LlmServer
        self.bedarf, self.stand = None, 0
        self.verlauf = Verlauf(laden=laden)
        self._reihen_umbenennen()
        self.spitze = None          # highest CPU temperature since the last entry of the history
        self._hinweise = {}         # key -> (rank, text, visible until)
        self._sofort = {}           # key -> the same, for warnings that come from outside (warne())
        self._pumpe_steht = {}      # (device id, channel id) -> since when
        self._gebremst = None
        self._vorn = True
        self._naechstes_pcie = 0.0
        self._gpu_takt, self._topologie_takt = Takt(LANGSAM), Takt(TOPOLOGIE_TAKT)
        self._kuehl_takt = Takt(KUEHLUNG_TAKT - 0.1)    # a tick that comes a little early counts
        self._fremde, self._fremde_takt = [], Takt(FREMDE_TAKT)
        self._online = cpu_topo.online_text()
        self._bedarf_anwenden()
        self._kuehlung_messen(time.monotonic(), True)
        self.reset()

    def _reihen_umbenennen(self):
        """Series of files that older versions wrote."""
        migriere_gpu(self.verlauf.reihen)
        for serien in self.verlauf.reihen.values():
            if WASSER in serien:
                serien.setdefault("liquid", serien.pop(WASSER))

    def einstellen(self, cfg) -> None:
        """New settings: names and roles of the fans, thresholds of the CPU."""
        alt, self.cfg = self.cfg, cfg
        self.kuehlung.einstellen(cfg)
        if alt.get("cpu") != cfg.get("cpu"):
            self.monitor.neu_suchen(cfg)
        self._bedarf_anwenden()

    def reset(self):
        self.monitor.reset()
        self.cpu_watt_max, self.summe_max = self.cpu_watt, self.summe
        self.wattsekunden = self.messdauer = 0.0
        self._zeit = None
        for gpu in self.gpus:
            gpu.watt_max = gpu.watt

    # ------------------------------------------------------------ what is needed

    def setze_bedarf(self, bedarf, vorn=True) -> None:
        """Called before each tick with the needs of the page; None: everything. vorn: the window has the keyboard."""
        if (bedarf, vorn) != (self.bedarf, self._vorn):
            self.bedarf, self._vorn = None if bedarf is None else set(bedarf), vorn
            self._bedarf_anwenden()

    def braucht(self, name) -> bool:
        return self.bedarf is None or name in self.bedarf

    def _bedarf_anwenden(self):
        """Exact counting of the PCIe bytes needs a wake-up every 0.15 s: only for a window that is in use. Sampling
        them blocks for 40 ms every few seconds. Neither happens while no view shows the rates."""
        zeigt = self.braucht("pcie")
        genau = zeigt and self._vorn and self._ui("pcie_exact", True)
        for gpu in self.gpus:
            gpu.pcie_probe, gpu.pcie_aktiv = zeigt, genau

    def _ui(self, name, sonst):
        return (self.cfg.get("ui") or {}).get(name, sonst)

    @property
    def pcie_zaehlt(self) -> bool:
        """True while some card counts its PCIe bytes and zwischendurch() has to run every PCIE_TAKT seconds."""
        return any(g.pcie_genau and g.pcie_aktiv and not g.schlaeft and not g.im_ruhetakt() for g in self.gpus)

    # ------------------------------------------------------------ power

    @property
    def cpu_watt(self):
        return self.strom.watt.get("package")

    @property
    def gpu_watt(self):
        """Watts of all cards that tell, None when none does."""
        teile = [g.watt for g in self.gpus if g.watt is not None]
        return sum(teile) if teile else None

    def _summanden(self) -> list:
        """[(name, watts)] of the total. The CPU package already contains the graphics unit in the processor."""
        cpu = self.cpu_watt
        karten = [g.watt for g in self.gpus if g.watt is not None and not (g.geteilt and cpu is not None)]
        return ([("CPU", cpu)] if cpu is not None else []) + ([("GPU", sum(karten))] if karten else [])

    @property
    def summe(self):
        """Watts of CPU and GPU as far as they can be measured"""
        teile = self._summanden()
        return sum(watt for _name, watt in teile) if teile else None

    def summe_name(self):
        return "+".join(name for name, _watt in self._summanden())

    def _strom_messen(self):
        self.strom.messen()
        if self.cpu_watt is not None:
            self.cpu_watt_max = max(self.cpu_watt, self.cpu_watt_max or 0)

    def _energie(self):
        """What the process list needs for its watts. The idle baseline is subtracted there, and only there."""
        joule = self.strom.joule
        quelle = "core" if "core" in joule else "package"
        if quelle not in joule:
            return None
        ticks = self.monitor._lies_stat().values()
        return Energie(joule[quelle], sum(w[0] + w[1] + w[2] for w in ticks), sum(w[3] for w in ticks), quelle)

    # ------------------------------------------------------------ measuring

    def cpu_gebremst(self) -> bool:
        """True while the CPU slows itself down because of heat."""
        return self._gebremst == "thermal"

    def zwischendurch(self):
        """What must not wait for the next tick; runs at every wake-up of the screen."""
        jetzt = time.monotonic()
        if jetzt >= self._naechstes_pcie:
            self._naechstes_pcie = jetzt + PCIE_TAKT / 2
            for gpu in self.gpus:
                if gpu.pcie_genau:
                    gpu.pcie_zaehlen()
        for server in self.llm.values():
            server.abholen()

    def prozesse_messen(self, mit_threads, sichtbar=None):
        """One process scan. sichtbar: pids on screen; only those get shared memory and disk rates (None: all)."""
        self._strom_messen()
        for gpu in self.gpus:
            if self.braucht("gpu_prozesse") or self.braucht("gpu_detail") or gpu.art == "dgpu":
                gpu.prozesse_messen()       # a dGPU always: its process list decides whether it may fall asleep
        fdinfo = self.fdinfo.noetig({"gpu", "gpu_prozesse", "gpu_detail"} if self.bedarf is None else self.bedarf)
        if fdinfo:
            self.fdinfo.messen()
        self.prozesse.messen(mit_threads, self.gpus, self._energie(), sichtbar)
        if fdinfo:                          # who opens a card now is measured from the next scan on
            self.fdinfo.entdecken((p.pid, p.start, p.uid) for p in self.prozesse.alle.values()
                                  if not p.kernel and not p.ist_thread())
            if not self._fdinfo_lief:       # a load needs two readings: --once has no third scan
                self._fdinfo_lief = True
                self.fdinfo.messen()
        self._llm_suchen()

    def _llm_suchen(self):
        if (self.cfg.get("llm") or {}).get("enabled") is False:
            laufend = {}
        else:
            # Only the user's own servers. Z are ended ones that their parent has not collected yet.
            laufend = {p.pid: p for p in self.prozesse.alle.values() if p.name == b"llama-server"
                       and not p.ist_thread() and p.status != "Z" and host.uid() in (0, p.uid)}
        for pid in list(self.llm):
            if pid not in laufend or laufend[pid].start != self.llm[pid].start:
                self.llm.pop(pid).trennen()
        if laufend:
            from .llm import LlmServer
            for pid, p in laufend.items():
                if pid not in self.llm:
                    # The next measurement reads the log: a long one would hold up the first picture
                    self.llm[pid] = LlmServer(p, lesen=False)
                    self.llm[pid].abfragen()

    def temperatur_merken(self, temp=None):
        """Keeps the peak for the history; the guard passes what it saw between two ticks."""
        temp = self.monitor.temp if temp is None else temp
        if temp is not None:
            self.spitze = max(temp, self.spitze or 0)

    def takt(self, abstand=1.0):
        """One tick of the screen, everything except the processes. abstand: seconds between two ticks."""
        self.monitor.messen(self.braucht("kerne"), self.braucht("takt"))
        self.temperatur_merken()
        self.messen(abstand)

    def _kuehlung_messen(self, jetzt, sofort=False):
        # The fans of the motherboard come with its other sensors: then the driver has fresh values of all of them
        platine = sofort or self.system.platine_gelesen
        if not (self._kuehl_takt.faellig(jetzt) or platine):
            return
        self.kuehlung.messen(platine or not self.system.platine_teuer)
        if self.kuehlung.geraete or config.dienst_noetig(self.cfg):
            self.dienst = status.lies()
        for geraet, kanal in self.kuehlung.pumpen():
            schluessel = geraet.id, kanal.id
            if kanal.rpm == 0 and kanal.gesehen:
                self._pumpe_steht.setdefault(schluessel, jetzt)
            else:
                self._pumpe_steht.pop(schluessel, None)

    def messen(self, abstand=1.0):
        """Everything except cores and processes."""
        jetzt = time.monotonic()
        if self._topologie_takt.faellig(jetzt):
            online = cpu_topo.online_text()
            if online != self._online:      # CPUs were switched on or off
                self._online = online
                self.monitor.neu_suchen()
        self._gebremst = self.monitor.gebremst()
        self._strom_messen()
        langsam = self._gpu_takt.faellig(jetzt)
        for gpu in self.gpus:
            gpu.messen(langsam)
        self.system.messen(self.bedarf)
        self._kuehlung_messen(jetzt)
        for server in self.llm.values():
            server.abholen()                # first the reply to the last question, then the next question
            server.abfragen()
            if server.protokoll:
                server.protokoll.lesen()
        self._pruefen(jetzt)
        summe = self.summe
        if summe is not None:
            self.summe_max = max(summe, self.summe_max or 0)
            if self._zeit is not None:
                self.wattsekunden += summe * (jetzt - self._zeit)
                self.messdauer += jetzt - self._zeit
        self._zeit = jetzt
        self.verlauf.neu(self._verlaufswerte(), abstand)
        self.stand += 1

    def _verlaufswerte(self) -> dict:
        werte = {"cpu": self.monitor.auslastung, "temp": self.spitze, "liquid": self.kuehlung.fluessig(),
                 "ram": self.system.ram_belegt / 2**30,
                 "platte": sum(sum(rate.pro_s) for rate in self.system.platten.values()),
                 "netz": sum(sum(rate.pro_s) for rate in self.system.netze.values())}
        self.spitze = None
        if self.llm:
            werte.update({name: sum(server.summe(tempo) for server in self.llm.values())
                          for name, tempo in (("token", "schreibtempo"), ("lesen", "lesetempo"))})
        if self.messdauer:      # at the first time the CPU is still missing
            werte.update({"cpuwatt": self.cpu_watt, "gpuwatt": self.gpu_watt})
        for i, gpu in enumerate(self.gpus[:GPUS_IM_VERLAUF]):
            werte.update({f"gpu{i}": gpu.auslastung, f"gputemp{i}": gpu.temp,
                          f"vram{i}": None if gpu.vram is None else gpu.vram / 2**30})
        return werte

    def trennen(self) -> None:
        """Closes the connections to the llama-servers."""
        for server in self.llm.values():
            server.trennen()

    # ------------------------------------------------------------ warnings

    def warne(self, schluessel, rang, text, sekunden) -> None:
        """A warning from outside, shown for that long. text '' takes it back."""
        if text:
            self._sofort[schluessel] = rang, text, time.monotonic() + sekunden
        else:
            self._sofort.pop(schluessel, None)

    def hinweise(self) -> list:
        """What needs attention now, the most urgent first: [(rank, key, text)]"""
        jetzt = time.monotonic()
        self._sofort = {name: eintrag for name, eintrag in self._sofort.items() if eintrag[2] > jetzt}
        alle = {**self._hinweise, **self._sofort}
        return sorted(((rang, name, text) for name, (rang, text, _bis) in alle.items()), key=lambda h: h[0])

    def _pruefen(self, jetzt):
        """Looks for problems. Each warning stays for at least 10 s."""
        # rang, key, applies, text (built only when it applies)
        faelle = [*self._faelle_cpu(), *self._faelle_kuehlung(jetzt), *self._faelle_gpu(), *self._faelle_system()]
        for rang, name, zutreffend, text in faelle:
            if zutreffend:
                self._hinweise[name] = rang, text(), jetzt + BLEIBT
        bekannt = {name for _rang, name, _zutreffend, _text in faelle}
        self._hinweise = {name: eintrag for name, eintrag in self._hinweise.items()
                          if name in bekannt and eintrag[2] > jetzt}

    def _faelle_cpu(self):
        m = self.monitor
        temp = f"{grad(m.temp).strip()} °C"
        yield HITZE, "bremse", self.cpu_gebremst(), lambda: _("CPU slows down because of heat")
        yield (HITZE, "cpu", m.temp is not None and m.temp_verlaesslich and m.temp >= m.kritisch - 5,
               lambda: _("CPU {temp}, at its thermal limit", temp=temp) if self._gebremst == "limit" else f"CPU {temp}")

    def _faelle_kuehlung(self, jetzt):
        for geraet, kanal in self.kuehlung.pumpen():
            seit = self._pumpe_steht.get((geraet.id, kanal.id))
            yield (GEFAHR, f"pumpe {geraet.id} {kanal.id}", seit is not None and jetzt - seit >= PUMPE_STEHT,
                   lambda g=geraet, k=kanal: _("{device}: the pump reports 0 RPM", device=self._name(g, k)))
        noetig = config.dienst_noetig(self.cfg)
        yield (FEHLER, "dienst", noetig and self.dienst is None, lambda: self._ohne_dienst(jetzt))
        if self.dienst is None or not noetig:
            return
        for geraet_id, werte in self.dienst["devices"].items():
            geraet = self.kuehlung.geraet(geraet_id)
            kanaele = werte.get("channels") if isinstance(werte.get("channels"), dict) else {}
            for kanal_id, eintrag in [*kanaele.items(), ("lcd", werte.get("lcd")), ("", werte.get("error"))]:
                if not isinstance(eintrag, dict) or eintrag.get("state") in (None, "ok"):
                    continue
                kanal = geraet.kanal(kanal_id) if geraet is not None else None
                rang = GEFAHR if eintrag.get("code") in _NOTFALL else FEHLER if kanal_id != "lcd" else HINWEIS
                name = self._name(geraet, kanal) if geraet is not None else geraet_id.partition("@")[0]
                titel = _("Display") if kanal_id == "lcd" else name
                yield (rang, f"dienst {geraet_id} {kanal_id}", True,
                       lambda t=titel, e=eintrag, g=geraet, k=kanal: f"{t}: " + status.text(
                           e.get("code"), e.get("detail"), g, k))

    @staticmethod
    def _name(geraet, kanal):
        """The connector when that says enough, with the device for a generic name."""
        return geraet.anzeige() if kanal is None or kanal.rolle == "pump" and not kanal.eigenname else kanal.anzeige()

    def _ohne_dienst(self, jetzt):
        """Asked with every tick while the service is missing; the search reads a file of every process."""
        if self._fremde_takt.faellig(jetzt):
            self._fremde = fremde()
        if self._fremde:
            return _("Cooling service is not running, {program} controls fans", program=self._fremde[0][1])
        return _("Cooling service is not running, see page 5")

    def _faelle_gpu(self):
        for i, g in enumerate(self.gpus):
            yield (HITZE, f"gpu{i}", g.temp is not None and g.heiss is not None and g.temp >= g.heiss,
                   lambda g=g: f"{g.kurz} {grad(g.temp).strip()} °C")
            # An integrated card uses system memory, which has a warning of its own.
            yield (KNAPP, f"vram{i}", not g.geteilt and g.vram is not None and bool(g.vram_gesamt)
                   and g.vram > 0.985 * g.vram_gesamt, lambda g=g: _("{gpu}: VRAM full", gpu=g.kurz))
            yield (HINWEIS, f"pcie{i}", (g.pcie_fehler or 0) >= 10,
                   lambda g=g: n_("{gpu}: {n} transfer error on PCIe", "{gpu}: {n} transfer errors on PCIe",
                                  g.pcie_fehler, gpu=g.kurz))

    def _faelle_system(self):
        s = self.system
        frei = s.speicher.get("MemAvailable", s.ram_gesamt)
        yield (KNAPP, "ram", frei < 0.05 * s.ram_gesamt,
               lambda: _("RAM almost full, only {size} left", size=groesse(frei)))
        yield KNAPP, "mangel", s.engpass.get("memory", 0) >= 10, lambda: _("Programs are waiting for RAM")
        for sensor in s.sensoren:
            if sensor.laufwerk and sensor.art == "temp":
                yield (HITZE, f"platte {sensor.id}", sensor.wert is not None and sensor.warm is not None
                       and sensor.wert >= sensor.warm,
                       lambda sensor=sensor: f"{sensor.name} {sensor.laufwerk} {sensor.wert:.0f} °C")
        for ordner, belegt, gesamt in s.dateisysteme:
            rest = gesamt - belegt
            yield (KNAPP, f"voll {ordner}", belegt > 0.97 * gesamt or gesamt > 50 * 2**30 and rest < 5 * 2**30,
                   lambda ordner=ordner, rest=rest: _("{folder} almost full, only {size} left", folder=ordner,
                                                      size=groesse(rest)))
