"""CPU temperature: which sensor to believe, what it measures and where 'warm' and 'critical' begin."""
# i18n: done

from __future__ import annotations

import glob
import re

from . import cpu_topo, hwmon, paths
from .sysfs import leser, lies, lies_zahl

ACPI_ATTRAPPEN = (27.8, 16.8)       # values that acpitz reports on boards where nobody filled it in
HOECHSTENS = 105                    # upper bound of cpu.crit when the driver reports no critical value
_ZONE = re.compile(r"(?i)^(cpu|soc|bigcore|littlecore|cpuss|mtktscpu)|cpu")
_KEINE_ZONE = re.compile(r"(?i)gpu|npu|ddr|wifi|iwlwifi|battery|pch")
_NCT = ("nct6", "nct7")
# (hwmon names, name prefixes, labels in order of preference, believable)
_BRETT = (
    ((), _NCT, ("PECI Agent 0", "TSI0_TEMP"), True),
    (("asusec", "asus_wmi_sensors", "thinkpad", "dell_smm"), (), ("CPU", "CPU Package", "CPU Temperature"), True),
    ((), _NCT, ("CPUTIN",), False),     # a thermistor input that floats or never changes on many boards
)
# Highest operating temperature of Zen CPUs; no driver reports it. First match on the model name wins.
_ZEN = (
    (re.compile(r"Threadripper (1|2)\d{3}"), 68),
    (re.compile(r"\b5[6-9]\d\dX"), 90),
    (re.compile(r"\b7\d\d\d(X|HX)3D"), 89),
    (re.compile(r"\d{3}(U|H|HS|HX)\b|\bHX \d{3}"), 100),
)
ZEN_NORMAL = 95


def plausibel(wert, attrappen=()) -> bool:
    """False for what drivers report instead of a temperature: nothing, 0 and below, 128 and above."""
    return wert is not None and 0 < wert < 128 and wert not in attrappen


class Gruppe:
    """A part of the CPU with its own sensor: an AMD core complex or a thermal zone.

    cpus: the CPUs it covers, empty when that is unknown. temp: last value read by lies()."""
    __slots__ = ("label", "leser", "cpus", "temp")

    def __init__(self, label, einer, cpus=()):
        self.label, self.leser, self.cpus, self.temp = label, einer, list(cpus), None

    def lies(self):
        wert = self.leser.milli()
        self.temp = wert if plausibel(wert) else None
        return self.temp


class CpuTemp:
    """The chosen source.

    quelle            'coretemp', 'zenpower', 'k10temp', 'k8temp', 'via_cputemp', 'zone', 'board', 'acpitz' or None
    verlaesslich      False without a source and for placeholder sources; the load guard then runs blind
    paket             package-level sensors; the highest one counts
    schnell           x86_pkg_temp zones: the same values without coretemp's 1 s cache
    kerne             {KernInfo.schluessel: Leser} (coretemp and via_cputemp only)
    gruppen           [Gruppe]
    regel             control temperature for fan curves: Tctl on AMD, else the first package sensor
    warm, kritisch    whole degrees, always set; kritisch_geraten: not reported by the driver
    betriebspunkt     True when the CPU is designed to run at 'kritisch' under full load
    fehlend           number of package sensors without a value at the last schnell_temp()"""

    def __init__(self):
        self.quelle, self.verlaesslich = None, False
        self.paket, self.schnell, self.kerne, self.gruppen, self.regel = [], [], {}, [], None
        self.warm, self.kritisch, self.kritisch_geraten, self.betriebspunkt = 80, 95, True, False
        self.fehlend = 0
        self.attrappen = ()

    def _hoechste(self, sensoren) -> tuple:
        """(highest value or None, number of sensors without a value)"""
        hoechste, fehlend = None, 0
        for einer in sensoren:
            wert = einer.milli()
            if not plausibel(wert, self.attrappen):
                fehlend += 1
            elif hoechste is None or wert > hoechste:
                hoechste = wert
        return hoechste, fehlend

    def schnell_temp(self):
        """Hottest package sensor right now, None when none answers. Cheap; for the load guard and the service."""
        wert, self.fehlend = self._hoechste(self.schnell)
        if self.fehlend or not self.schnell:        # one socket without its fast sensor: ask the package sensors too
            langsam, self.fehlend = self._hoechste(self.paket)
            if wert is None or langsam is not None and langsam > wert:
                wert = langsam
        return wert

    def regel_temp(self):
        """The temperature fan curves should follow: 'regel', or a package sensor that is even hotter."""
        if self.regel is None:
            return None
        return self._hoechste([self.regel] + [einer for einer in self.paket if einer is not self.regel])[0]

    def alle(self) -> list:
        """Every Leser of this source."""
        return self.paket + self.schnell + list(self.kerne.values()) + [g.leser for g in self.gruppen]


# ---------------------------------------------------------------- the source chain

def _natuerlich(text) -> list:
    """Sort key: 'coretemp.10' after 'coretemp.9'."""
    return [int(teil) if teil.isdecimal() else teil for teil in re.split(r"(\d+)", text)]


def _kanaele(chip) -> list:
    """[(n, label or '', Leser)] of the temperature channels that can be opened."""
    offen = [(n, label or "", leser(pfad)) for n, label, pfad in chip.temps]
    return [kanal for kanal in offen if kanal[2] is not None]


def _kernnummer(label):
    teil = label[5:].strip()
    return int(teil) if label.startswith("Core ") and teil.isdecimal() else None


def _grenzwerte(chip, n) -> tuple:
    """(max, crit) of one channel in whole degrees, None where the driver reports nothing usable."""
    werte = []
    for name in ("max", "crit"):
        milli = lies_zahl(f"{chip.pfad}/temp{n}_{name}")
        werte.append(milli // 1000 if milli is not None and 30000 <= milli <= 150000 else None)
    return tuple(werte)


def _kerne_zuordnen(ct, topo, paket_id, kernsensoren):
    """Hangs the 'Core N' sensors of one socket onto the cores with that core id."""
    for kern in topo:
        if kern.paket_id == paket_id and kern.kern_id in kernsensoren:
            ct.kerne.setdefault(kern.schluessel, kernsensoren[kern.kern_id])


def _coretemp(ct, chips, topo):
    gefunden = sorted((c for c in chips if c.name == "coretemp"), key=lambda c: _natuerlich(c.geraet))
    paket_ids = sorted({kern.paket_id for kern in topo})
    grenzen, je_sockel = [], 0
    for stelle, chip in enumerate(gefunden):
        paket_id, paket, kerne = None, None, {}
        for n, label, einer in _kanaele(chip):
            if label.startswith("Package id") and paket is None:
                paket = einer
                nummer = label[len("Package id"):].strip()
                paket_id = int(nummer) if nummer.isdecimal() else None
                grenzen.append(_grenzwerte(chip, n))
            elif _kernnummer(label) is not None:
                kerne[_kernnummer(label)] = einer
        if paket_id is None:        # before Sandy Bridge there is no package sensor: one chip per socket, in order
            paket_id = paket_ids[stelle] if stelle < len(paket_ids) else stelle
        if paket is None:
            grenzen += [_grenzwerte(chip, n) for n, label, _ in chip.temps if label and _kernnummer(label) is not None]
        je_sockel += paket is not None
        ct.paket += [paket] if paket is not None else list(kerne.values())
        _kerne_zuordnen(ct, topo, paket_id, kerne)
    if not ct.paket:
        return None
    zonen = [leser(f"{ordner}/temp") for ordner, art in _zonen() if art == "x86_pkg_temp"]
    # coretemp renews its values once a second, these zones measure at once. Only a complete set is of use.
    if je_sockel == len(gefunden) and len(zonen) >= je_sockel and all(zone is not None for zone in zonen):
        ct.schnell = zonen
    ct.quelle, ct.regel = "coretemp", ct.paket[0]
    return grenzen


def _zenpower(ct, chips, topo):
    return _zen(ct, chips, topo, "zenpower")


def _k10temp(ct, chips, topo):
    return _zen(ct, chips, topo, "k10temp")


def _zen(ct, chips, topo, name):
    """zenpower and k10temp: Tdie is the real temperature, Tctl the one that fan control is meant to follow."""
    gefunden = sorted((c for c in chips if c.name == name), key=lambda c: (c.pci or "", _natuerlich(c.geraet)))
    pakete = max((kern.paket for kern in topo), default=0) + 1
    grenzen = []
    for stelle, chip in enumerate(gefunden):
        kanaele = _kanaele(chip)
        nach_label = {label: (n, einer) for n, label, einer in kanaele if label}
        haupt = nach_label.get("Tdie") or nach_label.get("Tctl")
        if haupt is None and kanaele and not kanaele[0][1]:
            haupt = (kanaele[0][0], kanaele[0][2])      # before Zen: one channel without a label
        if haupt is None:
            continue
        ct.paket.append(haupt[1])
        grenzen.append(_grenzwerte(chip, haupt[0]))
        if ct.regel is None:
            ct.regel = nach_label.get("Tctl", haupt)[1]
        ccds = [(int(label[4:]), einer) for _, label, einer in kanaele
                if label.startswith("Tccd") and label[4:].isdecimal()]
        # First generation Threadripper and EPYC have one chip per die, then chip and socket do not match.
        l3 = sorted({kern.l3 for kern in topo if kern.paket == stelle and kern.l3 is not None})
        passt = len(gefunden) == pakete and len(ccds) == len(l3)
        for (nummer, einer), gruppe in zip(sorted(ccds, key=lambda c: c[0]), l3 if passt else [None] * len(ccds)):
            cpus = [t for kern in topo if gruppe is not None and kern.paket == stelle and kern.l3 == gruppe
                    for t in kern.threads]
            vorn = f"CPU{stelle} " if len(gefunden) > 1 else ""
            ct.gruppen.append(Gruppe(f"{vorn}CCD{nummer}", einer, sorted(cpus)))
    if not ct.paket:
        return None
    ct.quelle = name
    return grenzen


def _alte(ct, chips, topo):
    """k8temp and via_cputemp: every channel belongs to the CPU, some are labelled per core."""
    for name in ("k8temp", "via_cputemp"):
        kerne, grenzen = {}, []
        for chip in chips:
            if chip.name != name:
                continue
            for n, label, einer in _kanaele(chip):
                ct.paket.append(einer)
                grenzen.append(_grenzwerte(chip, n))
                if _kernnummer(label) is not None:
                    kerne.setdefault(_kernnummer(label), einer)
        if ct.paket:
            for paket_id in {kern.paket_id for kern in topo}:
                _kerne_zuordnen(ct, topo, paket_id, kerne)
            ct.quelle, ct.regel = name, ct.paket[0]
            return grenzen
    return None


def _zonen() -> list:
    """[(directory, type)] of the enabled thermal zones in numerical order."""
    ordner = sorted(glob.glob(f"{paths.SYS}/class/thermal/thermal_zone*"), key=_natuerlich)
    return [(o, lies(f"{o}/type") or "") for o in ordner if lies(f"{o}/mode") != "disabled"]


def _ausloeser(ordner) -> dict:
    """{trip type: lowest plausible trip temperature in whole degrees} of a thermal zone."""
    punkte = {}
    for datei in glob.glob(f"{ordner}/trip_point_*_type"):
        art, milli = lies(datei), lies_zahl(datei[:-len("type")] + "temp")
        if art and milli is not None and 30000 <= milli <= 150000:
            punkte[art] = min(milli // 1000, punkte.get(art, 1000))
    return punkte


def _aus_zonen(ct, chips, topo):
    alle = _zonen()
    # Without the coretemp module the package zone of an Intel CPU is still the best there is.
    passend = [z for z in alle if z[1] == "x86_pkg_temp"] or [
        z for z in alle if _ZONE.search(z[1]) and not _KEINE_ZONE.search(z[1])]
    grenzen = []
    for ordner, art in passend:
        einer = leser(f"{ordner}/temp")
        if einer is None or not plausibel(einer.milli()):
            continue
        ct.paket.append(einer)
        if art == "x86_pkg_temp":       # its trip points are free for user space and say nothing about the CPU
            continue
        name = re.sub(r"(?i)[-_]?thermal$", "", art) or art
        ct.gruppen.append(Gruppe(name, einer))
        punkte = _ausloeser(ordner)
        grenzen.append((min((punkte[a] for a in ("passive", "hot") if a in punkte), default=None),
                        punkte.get("critical")))
    if not ct.paket:
        return None
    ct.quelle, ct.regel = "zone", ct.paket[0]
    return grenzen


def _brett(ct, chips, topo):
    """Board and laptop controllers with a channel that is labelled as the CPU."""
    for namen, anfaenge, labels, glaubhaft in _BRETT:
        for gesucht in labels:
            for chip in chips:
                if chip.name not in namen and not (anfaenge and chip.name.startswith(anfaenge)):
                    continue
                for _, label, einer in _kanaele(chip):
                    if label == gesucht and plausibel(einer.milli()):
                        ct.paket, ct.regel, ct.quelle, ct.verlaesslich = [einer], einer, "board", glaubhaft
                        return []
    return None


def _acpitz(ct, chips, topo):
    sensoren = [leser(f"{ordner}/temp") for ordner, art in _zonen() if art == "acpitz"]
    sensoren += [einer for chip in chips if chip.name == "acpitz" for _, _, einer in _kanaele(chip)]
    for einer in sensoren:
        if einer is not None and plausibel(einer.milli(), ACPI_ATTRAPPEN):
            ct.paket, ct.regel, ct.quelle, ct.verlaesslich = [einer], einer, "acpitz", False
            ct.attrappen = ACPI_ATTRAPPEN
            return []
    return None


_KETTE = ((_coretemp, True), (_zenpower, True), (_k10temp, True), (_alte, True), (_aus_zonen, True),
          (_brett, None), (_acpitz, None))      # None: the function decides about 'verlaesslich' itself


# ---------------------------------------------------------------- thresholds

def zen_grenze(modell) -> int:
    """Highest operating temperature of a Zen CPU by its model name (AMD's product data, no driver reports it)."""
    for muster, grad in _ZEN:
        if muster.search(modell):
            return grad
    return ZEN_NORMAL


def _kleinster(werte):
    return min((w for w in werte if w is not None), default=None)


def _schwellen(ct, grenzen, modell, familie, cfg) -> None:
    maximum = _kleinster(g[0] for g in grenzen)
    gemeldet = _kleinster(g[1] for g in grenzen)
    intel = "intel" in modell.lower() or cpu_topo.kennung()[1] == "intel"
    amd = ct.quelle in ("k10temp", "zenpower", "k8temp") or re.search(r"\bAMD\b|Hygon", modell) is not None
    zen = amd and (familie or 0) >= 23
    warm = None
    if zen:
        gemeldet = None         # what a driver might say about Zen is not the CPU's limit
        kritisch = zen_grenze(modell)
        if ct.quelle in ("board", "acpitz", None):
            kritisch = min(kritisch, 95)
        warm = kritisch - 10
    elif ct.quelle in ("k10temp", "zenpower", "k8temp"):
        kritisch = gemeldet or 70
        warm = kritisch - 10
    elif ct.quelle == "zone" and ct.gruppen:
        kritisch = gemeldet or 85
        warm = maximum or 70
    elif ct.quelle in ("coretemp", "zone"):
        kritisch = gemeldet or 100
        warm = maximum if maximum is not None and kritisch - 30 <= maximum <= kritisch - 3 else kritisch - 15
    else:
        gemeldet = None
        kritisch = 100 if intel else 95
        warm = kritisch - 15
    ct.kritisch_geraten = gemeldet is None
    ct.betriebspunkt = (zen and kritisch == ZEN_NORMAL and ct.quelle in ("k10temp", "zenpower")
                        or ct.quelle == "coretemp" and gemeldet is not None and gemeldet >= 100)
    einstellung = (cfg or {}).get("cpu") or {}
    wunsch_warm, wunsch_kritisch = einstellung.get("warn"), einstellung.get("crit")
    if wunsch_kritisch is not None:
        neu = min(int(wunsch_kritisch), HOECHSTENS if gemeldet is None else gemeldet)
        ct.betriebspunkt = ct.betriebspunkt and neu == kritisch
        kritisch = neu
    if wunsch_warm is not None:
        warm = int(wunsch_warm)
    ct.kritisch, ct.warm = kritisch, min(warm, kritisch - 3)


def finde(topo, modell, familie, cfg, neu=False) -> CpuTemp:
    """Looks for the best CPU temperature source of this machine; never fails, quelle is None when there is none.

    topo: cpu_topo.lies_topologie(). modell, familie: from cpu_topo.kennung(). cfg: the settings (cpu.warn, cpu.crit).
    neu=True scans the hwmon chips again (after read errors)."""
    ct = CpuTemp()
    chips = hwmon.scan(neu)
    grenzen = []
    for suche, glaubhaft in _KETTE:
        ergebnis = suche(ct, chips, topo)
        if ergebnis is not None:
            grenzen = ergebnis
            if glaubhaft is not None:
                ct.verlaesslich = glaubhaft
            break
    _schwellen(ct, grenzen, modell, familie, cfg)
    return ct


def grund() -> str:
    """Why a machine has no CPU temperature: 'container', 'vm' or 'no_driver'."""
    return cpu_topo.umgebung() or "no_driver"
