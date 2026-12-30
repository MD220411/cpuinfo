"""NVIDIA graphics cards read through the driver's NVML library, behind an adapter that a fixture replaces."""
# i18n: done

from __future__ import annotations

import ctypes
import os
import re

from .. import host, paths
from ..konst import LANGSAM
from ..sysfs import Takt, lies
from . import basis, drm


BIBLIOTHEK = "libnvidia-ml.so.1"

# Struct layouts and numbers are those of nvml.h (R610); symbols that an older driver lacks are None.


class NvmlSpeicher(ctypes.Structure):       # nvmlMemory_v2_t
    _fields_ = [("version", ctypes.c_uint), ("gesamt", ctypes.c_ulonglong), ("reserviert", ctypes.c_ulonglong),
                ("frei", ctypes.c_ulonglong), ("belegt", ctypes.c_ulonglong)]


class NvmlSpeicherAlt(ctypes.Structure):    # nvmlMemory_t, drivers before R510
    _fields_ = [("gesamt", ctypes.c_ulonglong), ("frei", ctypes.c_ulonglong), ("belegt", ctypes.c_ulonglong)]


class NvmlProzess(ctypes.Structure):        # nvmlProcessInfo_v2_t, also used by the _v3 functions
    _fields_ = [("pid", ctypes.c_uint), ("vram", ctypes.c_ulonglong),
                ("instanz", ctypes.c_uint), ("teil", ctypes.c_uint)]


class NvmlProbe(ctypes.Structure):          # nvmlProcessUtilizationSample_t
    _fields_ = [("pid", ctypes.c_uint), ("zeit", ctypes.c_ulonglong), ("gpu", ctypes.c_uint),
                ("speicher", ctypes.c_uint), ("encoder", ctypes.c_uint), ("decoder", ctypes.c_uint)]


class NvmlDrehzahl(ctypes.Structure):       # nvmlFanSpeedInfo_v1_t
    _fields_ = [("version", ctypes.c_uint), ("luefter", ctypes.c_uint), ("drehzahl", ctypes.c_uint)]


class NvmlTemperatur(ctypes.Structure):     # nvmlTemperature_v1_t
    _fields_ = [("version", ctypes.c_uint), ("sensor", ctypes.c_uint), ("grad", ctypes.c_int)]


class NvmlFeld(ctypes.Structure):           # nvmlFieldValue_t
    _fields_ = [("nummer", ctypes.c_uint), ("bereich", ctypes.c_uint), ("zeit", ctypes.c_longlong),
                ("dauer", ctypes.c_longlong), ("art", ctypes.c_uint), ("fehler", ctypes.c_uint),
                ("wert", ctypes.c_ulonglong)]


class NvmlLast(ctypes.Structure):           # nvmlUtilization_t
    _fields_ = [("gpu", ctypes.c_uint), ("speicher", ctypes.c_uint)]


class NvmlPci(ctypes.Structure):            # nvmlPciInfo_t
    _fields_ = [("bus_alt", ctypes.c_char * 16), ("domain", ctypes.c_uint), ("bus", ctypes.c_uint),
                ("geraet", ctypes.c_uint), ("nummer", ctypes.c_uint), ("karte", ctypes.c_uint),
                ("adresse", ctypes.c_char * 32)]


SENDEN, EMPFANGEN, WIEDERHOLT = 197, 198, 94    # NVML_FI_DEV_PCIE_COUNT_TX_BYTES, _RX_BYTES, _REPLAY_COUNTER
ZU_KLEIN = 7                                    # NVML_ERROR_INSUFFICIENT_SIZE
UNBEKANNT = 2**64 - 1                           # NVML_VALUE_NOT_AVAILABLE
ENERGIE_TAKT = LANGSAM  # seconds between two readings of the energy counter, which take 3 ms each
GERADE = 0.03           # seconds: a tick begins with counting the PCIe bytes, a second count (0.5 ms) tells nothing new

# Why the card runs slower than it could: bit of the clocks event reasons -> code (basis.DROSSEL_TEXTE)
DROSSEL = ((0x04, "power"), (0x08, "hw"), (0x20, "thermal"), (0x40, "thermal"), (0x80, "psu"))

_U = ctypes.POINTER(ctypes.c_uint)
_LL = ctypes.POINTER(ctypes.c_ulonglong)
_GRIFF = ctypes.c_void_p

# function -> argument types; everything returns nvmlReturn_t
SYMBOLE = {
    "nvmlInit_v2": (),
    "nvmlShutdown": (),
    "nvmlSystemGetDriverVersion": (ctypes.c_char_p, ctypes.c_uint),
    "nvmlSystemGetCudaDriverVersion_v2": (ctypes.POINTER(ctypes.c_int),),
    "nvmlDeviceGetCount_v2": (_U,),
    "nvmlDeviceGetHandleByIndex_v2": (ctypes.c_uint, ctypes.POINTER(_GRIFF)),
    "nvmlDeviceGetHandleByPciBusId_v2": (ctypes.c_char_p, ctypes.POINTER(_GRIFF)),
    "nvmlDeviceGetPciInfo_v3": (_GRIFF, ctypes.POINTER(NvmlPci)),
    "nvmlDeviceGetName": (_GRIFF, ctypes.c_char_p, ctypes.c_uint),
    "nvmlDeviceGetUtilizationRates": (_GRIFF, ctypes.POINTER(NvmlLast)),
    "nvmlDeviceGetMemoryInfo_v2": (_GRIFF, ctypes.POINTER(NvmlSpeicher)),
    "nvmlDeviceGetMemoryInfo": (_GRIFF, ctypes.POINTER(NvmlSpeicherAlt)),
    "nvmlDeviceGetTemperatureV": (_GRIFF, ctypes.POINTER(NvmlTemperatur)),
    "nvmlDeviceGetTemperature": (_GRIFF, ctypes.c_uint, _U),
    "nvmlDeviceGetTemperatureThreshold": (_GRIFF, ctypes.c_uint, _U),
    "nvmlDeviceGetPowerUsage": (_GRIFF, _U),
    "nvmlDeviceGetEnforcedPowerLimit": (_GRIFF, _U),
    "nvmlDeviceGetPowerManagementLimitConstraints": (_GRIFF, _U, _U),
    "nvmlDeviceGetPowerManagementDefaultLimit": (_GRIFF, _U),
    "nvmlDeviceGetTotalEnergyConsumption": (_GRIFF, _LL),
    "nvmlDeviceGetClockInfo": (_GRIFF, ctypes.c_uint, _U),
    "nvmlDeviceGetMaxClockInfo": (_GRIFF, ctypes.c_uint, _U),
    "nvmlDeviceGetPerformanceState": (_GRIFF, _U),
    "nvmlDeviceGetNumFans": (_GRIFF, _U),
    "nvmlDeviceGetFanSpeed": (_GRIFF, _U),
    "nvmlDeviceGetFanSpeed_v2": (_GRIFF, ctypes.c_uint, _U),
    "nvmlDeviceGetFanSpeedRPM": (_GRIFF, ctypes.POINTER(NvmlDrehzahl)),
    "nvmlDeviceGetCurrPcieLinkGeneration": (_GRIFF, _U),
    "nvmlDeviceGetCurrPcieLinkWidth": (_GRIFF, _U),
    "nvmlDeviceGetMaxPcieLinkGeneration": (_GRIFF, _U),
    "nvmlDeviceGetMaxPcieLinkWidth": (_GRIFF, _U),
    "nvmlDeviceGetFieldValues": (_GRIFF, ctypes.c_int, ctypes.POINTER(NvmlFeld)),
    "nvmlDeviceGetPcieThroughput": (_GRIFF, ctypes.c_uint, _U),
    "nvmlDeviceGetCurrentClocksEventReasons": (_GRIFF, _LL),
    "nvmlDeviceGetCurrentClocksThrottleReasons": (_GRIFF, _LL),
    "nvmlDeviceGetEncoderUtilization": (_GRIFF, _U, _U),
    "nvmlDeviceGetDecoderUtilization": (_GRIFF, _U, _U),
    "nvmlDeviceGetComputeRunningProcesses_v3": (_GRIFF, _U, ctypes.POINTER(NvmlProzess)),
    "nvmlDeviceGetComputeRunningProcesses_v2": (_GRIFF, _U, ctypes.POINTER(NvmlProzess)),
    "nvmlDeviceGetGraphicsRunningProcesses_v3": (_GRIFF, _U, ctypes.POINTER(NvmlProzess)),
    "nvmlDeviceGetGraphicsRunningProcesses_v2": (_GRIFF, _U, ctypes.POINTER(NvmlProzess)),
    "nvmlDeviceGetProcessUtilization": (_GRIFF, ctypes.POINTER(NvmlProbe), _U, ctypes.c_ulonglong),
}


class Nvml:
    """The library, initialised. Raises OSError when the driver does not answer."""

    def __init__(self, bibliothek):
        self.funktionen = {}
        for name, argumente in SYMBOLE.items():
            funktion = getattr(bibliothek, name, None)      # looked up once; None: this driver does not have it
            if funktion is not None:
                funktion.argtypes, funktion.restype = argumente, ctypes.c_int
            self.funktionen[name] = funktion
        start = self.funktionen["nvmlInit_v2"]
        fehler = start() if start is not None else -1
        if fehler:
            raise OSError(f"nvmlInit_v2 returned {fehler}")
        puffer, cuda = ctypes.create_string_buffer(96), ctypes.c_int()
        ok = self.rufe("nvmlSystemGetDriverVersion", puffer, 96)
        self.treiber = puffer.value.decode("ascii", "replace") if ok else None
        ok = self.rufe("nvmlSystemGetCudaDriverVersion_v2", ctypes.byref(cuda))
        self.cuda = f"{cuda.value // 1000}.{cuda.value % 1000 // 10}" if ok else None

    def rufe(self, name, *argumente) -> bool:
        """True when the library has the function and it succeeded."""
        funktion = self.funktionen.get(name)
        return funktion is not None and funktion(*argumente) == 0

    def geraet(self, bdf):
        """The card at a PCI address, None when the library does not know it."""
        griff = _GRIFF()
        ok = self.rufe("nvmlDeviceGetHandleByPciBusId_v2", bdf.encode("ascii", "replace"), ctypes.byref(griff))
        return NvmlGeraet(self, griff) if ok else None

    def geraete(self) -> list:
        """All cards by index, for machines whose PCI bus shows none (WSL)."""
        anzahl, karten = ctypes.c_uint(), []
        if self.rufe("nvmlDeviceGetCount_v2", ctypes.byref(anzahl)):
            for nummer in range(anzahl.value):
                griff = _GRIFF()
                if self.rufe("nvmlDeviceGetHandleByIndex_v2", nummer, ctypes.byref(griff)):
                    karten.append(NvmlGeraet(self, griff))
        return karten


class NvmlGeraet:
    """One card. Every method returns plain Python values, None for what the card or the driver cannot tell."""

    def __init__(self, nvml, griff):
        self._nvml, self._griff = nvml, griff
        self._eins, self._zwei = ctypes.c_uint(), ctypes.c_uint()
        self._lang = ctypes.c_ulonglong()
        self._last = NvmlLast()
        self._speicher = NvmlSpeicher(version=ctypes.sizeof(NvmlSpeicher) | 2 << 24)
        self._temperatur = NvmlTemperatur(version=ctypes.sizeof(NvmlTemperatur) | 1 << 24)
        self._laufende = (NvmlProzess * 64)()       # grow when the driver asks for more, never shrink
        self._proben = (NvmlProbe * 64)()

    def _hole(self, name, *argumente) -> bool:
        funktion = self._nvml.funktionen.get(name)
        return funktion is not None and funktion(self._griff, *argumente) == 0

    def _wert(self, name, *argumente):
        return self._eins.value if self._hole(name, *argumente, ctypes.byref(self._eins)) else None

    def _paar(self, generation, breite):
        eins, zwei = self._wert(generation), self._wert(breite)
        return (eins, zwei) if eins and zwei else None

    def name(self):
        puffer = ctypes.create_string_buffer(96)
        ok = self._hole("nvmlDeviceGetName", puffer, 96)
        return puffer.value.decode("utf-8", "replace") or None if ok else None

    def bdf(self):
        """PCI address in the notation of sysfs."""
        info = NvmlPci()
        if not self._hole("nvmlDeviceGetPciInfo_v3", ctypes.byref(info)):
            return None
        return f"{info.domain:04x}:{info.bus:02x}:{info.geraet:02x}.0"

    def auslastung(self):
        """(GPU %, memory controller %)"""
        return (self._last.gpu, self._last.speicher) if self._hole(
            "nvmlDeviceGetUtilizationRates", ctypes.byref(self._last)) else None

    def speicher(self):
        """(used, total) in bytes"""
        neu = self._speicher
        if self._hole("nvmlDeviceGetMemoryInfo_v2", ctypes.byref(neu)):
            return neu.belegt, neu.gesamt
        alt = NvmlSpeicherAlt()
        return (alt.belegt, alt.gesamt) if self._hole("nvmlDeviceGetMemoryInfo", ctypes.byref(alt)) else None

    def temperatur(self):
        if self._hole("nvmlDeviceGetTemperatureV", ctypes.byref(self._temperatur)):
            return self._temperatur.grad
        return self._wert("nvmlDeviceGetTemperature", 0)    # older drivers

    def schwelle(self):
        """Temperature above which the card slows down (NVML_TEMPERATURE_THRESHOLD_GPU_MAX, else _SLOWDOWN)."""
        return self._wert("nvmlDeviceGetTemperatureThreshold", 3) or self._wert(
            "nvmlDeviceGetTemperatureThreshold", 1)

    def watt(self):
        wert = self._wert("nvmlDeviceGetPowerUsage")
        return None if wert is None else wert / 1000

    def watt_grenze(self):
        wert = self._wert("nvmlDeviceGetEnforcedPowerLimit")
        return None if wert is None else wert / 1000

    def watt_bereich(self):
        ok = self._hole("nvmlDeviceGetPowerManagementLimitConstraints", ctypes.byref(self._eins),
                        ctypes.byref(self._zwei))
        return (self._eins.value // 1000, self._zwei.value // 1000) if ok else None

    def watt_standard(self):
        wert = self._wert("nvmlDeviceGetPowerManagementDefaultLimit")
        return None if wert is None else wert // 1000

    def takt(self):
        """(GPU, memory) in MHz; either may be None"""
        return self._wert("nvmlDeviceGetClockInfo", 0), self._wert("nvmlDeviceGetClockInfo", 2)

    def takt_max(self):
        return self._wert("nvmlDeviceGetMaxClockInfo", 0), self._wert("nvmlDeviceGetMaxClockInfo", 2)

    def stufe(self):
        wert = self._wert("nvmlDeviceGetPerformanceState")
        return wert if wert is not None and wert <= 15 else None        # 32: unknown

    def luefter(self) -> list:
        """[(rpm or None, percent or None)] of every fan; [] for a card without one"""
        anzahl = self._wert("nvmlDeviceGetNumFans")
        if anzahl is None:              # driver without the function: one fan, if it answers
            prozent = self._wert("nvmlDeviceGetFanSpeed")
            return [] if prozent is None else [(self._drehzahl(0), prozent)]
        liste = []
        for nummer in range(min(anzahl, 16)):
            prozent = self._wert("nvmlDeviceGetFanSpeed_v2", nummer)
            if prozent is None and nummer == 0:
                prozent = self._wert("nvmlDeviceGetFanSpeed")
            drehzahl = self._drehzahl(nummer)
            if prozent is not None or drehzahl is not None:
                liste.append((drehzahl, prozent))
        return liste

    def _drehzahl(self, nummer):
        angabe = NvmlDrehzahl(version=ctypes.sizeof(NvmlDrehzahl) | 1 << 24, luefter=nummer)
        return angabe.drehzahl if self._hole("nvmlDeviceGetFanSpeedRPM", ctypes.byref(angabe)) else None

    def pcie(self):
        return self._paar("nvmlDeviceGetCurrPcieLinkGeneration", "nvmlDeviceGetCurrPcieLinkWidth")

    def pcie_max(self):
        return self._paar("nvmlDeviceGetMaxPcieLinkGeneration", "nvmlDeviceGetMaxPcieLinkWidth")

    def pcie_felder(self, nummern=(SENDEN, EMPFANGEN, WIEDERHOLT)) -> dict:
        """{field number: value} of the counters the card has"""
        felder = (NvmlFeld * len(nummern))(*(NvmlFeld(nummer=n) for n in nummern))
        if not self._hole("nvmlDeviceGetFieldValues", len(nummern), felder):
            return {}
        return {feld.nummer: feld.wert & 0xFFFFFFFF for feld in felder if not feld.fehler}

    def pcie_durchsatz(self):
        """(received, sent) in bytes per second, from two samples of 20 ms each"""
        empfangen = self._wert("nvmlDeviceGetPcieThroughput", 1)
        gesendet = self._wert("nvmlDeviceGetPcieThroughput", 0)
        return None if empfangen is None or gesendet is None else (empfangen * 1024, gesendet * 1024)

    def drossel(self):
        """Bit mask of the reasons for a low clock"""
        ziel = ctypes.byref(self._lang)
        ok = self._hole("nvmlDeviceGetCurrentClocksEventReasons", ziel) or self._hole(
            "nvmlDeviceGetCurrentClocksThrottleReasons", ziel)
        return self._lang.value if ok else None

    def video(self):
        """(encoder %, decoder %); either may be None"""
        ziele = ctypes.byref(self._eins), ctypes.byref(self._zwei)
        encoder = self._eins.value if self._hole("nvmlDeviceGetEncoderUtilization", *ziele) else None
        decoder = self._eins.value if self._hole("nvmlDeviceGetDecoderUtilization", *ziele) else None
        return encoder, decoder

    def energie(self):
        """Watt seconds since the driver was loaded"""
        ok = self._hole("nvmlDeviceGetTotalEnergyConsumption", ctypes.byref(self._lang))
        return self._lang.value / 1000 if ok else None

    def _liste(self, namen, feld, aufruf):
        """Fills the buffer self.<feld>, enlarging it once when the driver says it is too small. -> entries"""
        for name in namen:
            funktion = self._nvml.funktionen.get(name)
            if funktion is None:
                continue
            for _ in range(2):
                puffer = getattr(self, feld)
                self._eins.value = len(puffer)
                fehler = aufruf(funktion, puffer, ctypes.byref(self._eins))
                if fehler == 0:
                    return puffer[:min(self._eins.value, len(puffer))]
                if fehler != ZU_KLEIN or not len(puffer) < self._eins.value <= 65536:
                    break
                setattr(self, feld, (type(puffer[0]) * (self._eins.value + 16))())
            return []           # the driver has this version and says no: the older one would not know more
        return []

    def prozesse(self) -> dict:
        """{pid: (GPU % of the last two seconds, bytes or None, 'C', 'G' or 'C+G')}"""
        vram, arten = {}, {}
        for art, kurz in (("Compute", "C"), ("Graphics", "G")):
            namen = [f"nvmlDeviceGet{art}RunningProcesses{version}" for version in ("_v3", "_v2")]
            for eintrag in self._liste(namen, "_laufende", lambda f, puffer, n: f(self._griff, n, puffer)):
                groesse = None if eintrag.vram == UNBEKANNT else eintrag.vram
                vram[eintrag.pid] = max(groesse or 0, vram.get(eintrag.pid) or 0) or None
                arten[eintrag.pid] = "+".join(filter(None, (arten.get(eintrag.pid), kurz)))
        seit = ctypes.c_ulonglong(int((host.uhrzeit() - 2) * 1e6))
        proben = {}
        for probe in self._liste(("nvmlDeviceGetProcessUtilization",), "_proben",
                                 lambda f, puffer, n: f(self._griff, puffer, n, seit)):
            if probe.pid and probe.gpu <= 100:
                proben.setdefault(probe.pid, []).append(probe.gpu)
        return {pid: (sum(proben[pid]) / len(proben[pid]) if pid in proben else 0.0, vram.get(pid),
                      arten.get(pid, "")) for pid in vram.keys() | proben.keys()}


# ---------------------------------------------------------------- the one library of this process

_nvml = None            # Nvml or NvmlFake once it was needed; False after a failed attempt
_grund = None           # code of the hint after a failed attempt


def _zuruecksetzen():
    global _nvml, _grund
    _nvml = _grund = None


paths.bei_wechsel(_zuruecksetzen)


def nvml():
    """The library, loaded at the first call; None without it. Call this only while an NVIDIA card is awake:
    loading it opens the devices. A fixture never loads the real library but reads fake/nvml.json."""
    global _nvml, _grund
    if _nvml is None:
        _nvml, _grund = False, "nvml_missing"
        bibliothek = host.lade_bibliothek(BIBLIOTHEK)       # fixture: noted in actions.log, returns None
        if paths.FAKE:
            if os.path.isfile(paths.fake("nvml.json")):
                from .nvml_fake import NvmlFake
                _nvml = NvmlFake(paths.fake("nvml.json"))
        elif bibliothek is not None:
            try:
                _nvml = Nvml(bibliothek)
            except (OSError, AttributeError, ValueError, ctypes.ArgumentError):
                _grund = "nvml_failed"
    return _nvml or None


def geladen() -> bool:
    """True when the library is in use (diagnostics and tests)."""
    return bool(_nvml)


def _version_ohne_nvml():
    """Driver version from the kernel module, for a card that must not be woken."""
    treffer = re.search(r"\b([0-9]{3}\.[0-9]+(?:\.[0-9]+)?)\b", lies(f"{paths.PROC}/driver/nvidia/version") or "")
    return treffer[1] if treffer else None


# ---------------------------------------------------------------- the card

class Gpu(basis.Gpu):
    """A card behind the nvidia driver, read through NVML."""

    def __init__(self, karte):
        super().__init__(karte)
        self.hersteller, self.heiss = "nvidia", basis.HEISS["nvidia"]
        self.hat_prozesse = True
        self.treiber_version = _version_ohne_nvml()
        self.vram_takt_max = self.watt_standard = None
        self._nv = None                 # NvmlGeraet, bound the first time the card is awake
        self._ws_treiber, self._ws_takt = None, Takt(ENERGIE_TAKT)
        self._wiederholt = None         # last value of the replay counter
        self._pcie_stand = None         # [sent, received, replays] of the last count
        self._pcie_byte, self._pcie_zeit = [0, 0], basis.uhr()
        self._pcie_gezaehlt = self._pcie_zeit       # time of the last count

    def _bereit(self) -> bool:
        if self._nv is None:
            bibliothek = nvml()
            self._nv = bibliothek.geraet(self.id) if bibliothek is not None else None
            if self._nv is None:
                self.hinweis = _grund if bibliothek is None else "nvml_failed"
                return False
            self.hinweis = None
            self._festes(bibliothek)
        return True

    def _festes(self, bibliothek):
        """What does not change while the driver is loaded."""
        nv = self._nv
        self.treiber_version = bibliothek.treiber or self.treiber_version
        self.cuda = bibliothek.cuda
        self.takt_max, self.vram_takt_max = nv.takt_max()
        self.heiss = nv.schwelle() or basis.HEISS["nvidia"]
        self.pcie_max = nv.pcie_max()
        self.watt_bereich, self.watt_standard = nv.watt_bereich(), nv.watt_standard()
        stand = nv.pcie_felder()
        self.pcie_genau = SENDEN in stand and EMPFANGEN in stand
        self._wiederholt = stand.get(WIEDERHOLT)
        if self._wiederholt is not None and self.pcie_fehler is None:
            self.pcie_fehler = 0        # counted since the program started

    def _schnell(self, jetzt):
        nv = self._nv
        self.auslastung, self.speicher_last = nv.auslastung() or (None, None)
        self.vram, self.vram_gesamt = nv.speicher() or (None, None)
        self.temp, self.watt = nv.temperatur(), nv.watt()
        self.takt, self.vram_takt = nv.takt()
        if self.pcie_genau and self.pcie_aktiv:
            anfang = self._pcie_stand is None
            if (anfang or jetzt - self._pcie_gezaehlt >= GERADE) and not self.pcie_zaehlen():
                self.gesendet = self.empfangen = None
            elif anfang:                # no complete interval yet: the last known rates stay
                if self.empfangen is None:
                    self.gesendet = self.empfangen = 0.0
            else:
                dauer = max(0.001, self._pcie_gezaehlt - self._pcie_zeit)
                self.gesendet, self.empfangen = (byte / dauer for byte in self._pcie_byte)
            self._pcie_byte, self._pcie_zeit = [0, 0], self._pcie_gezaehlt

    def _langsam(self, jetzt):
        nv = self._nv
        self.watt_grenze, self.stufe, self.pcie = nv.watt_grenze(), nv.stufe(), nv.pcie()
        self.luefter_liste = nv.luefter()
        self.drehzahl, self.luefter = self.luefter_liste[0] if self.luefter_liste else (None, None)
        self.encoder, self.decoder = nv.video()
        maske = nv.drossel() or 0
        self.drossel_codes = []
        for bit, code in DROSSEL:
            if maske & bit and code not in self.drossel_codes:
                self.drossel_codes.append(code)
        stand = nv.pcie_felder((WIEDERHOLT,)).get(WIEDERHOLT)
        if stand is not None:
            if self._wiederholt is not None:
                self.pcie_fehler = (self.pcie_fehler or 0) + max(0, stand - self._wiederholt)
            self._wiederholt = stand
        # Two samples, which block for 40 ms together. While no view shows the rates the last ones stay.
        if self.pcie_probe and not (self.pcie_genau and self.pcie_aktiv):
            self.empfangen, self.gesendet = nv.pcie_durchsatz() or (None, None)

    def _pcie_neu(self):
        self._pcie_stand = None
        self._pcie_byte, self._pcie_zeit = [0, 0], basis.uhr()
        self._pcie_gezaehlt = self._pcie_zeit

    def pcie_zaehlen(self) -> bool:
        """Adds up the bytes over PCIe. The counters have 32 bits and wrap after 4 GB, hence every 0.15 s."""
        if self._nv is None or self.schlaeft or not (self.pcie_genau and self.pcie_aktiv) or self._ausgelassen(
                basis.uhr()):
            return False
        felder = self._nv.pcie_felder((SENDEN, EMPFANGEN))
        if len(felder) < 2:
            self._pcie_stand = None
            return False
        stand = [felder[SENDEN], felder[EMPFANGEN], self._wiederholt or 0]
        if self._pcie_stand is not None:
            for i in (0, 1):
                self._pcie_byte[i] += (stand[i] - self._pcie_stand[i]) & 0xFFFFFFFF
        self._pcie_stand, self._pcie_gezaehlt = stand, basis.uhr()
        return True

    def prozesse_messen(self):
        if self._nv is None or self.schlaeft or self._ausgelassen(basis.uhr()):
            return
        self.prozesse = self._nv.prozesse()

    def _beschaeftigt(self) -> bool:
        """The X server keeps a few MB on a card it does not use; everything else counts as use."""
        return any(prozent or "C" in art or vram is None or vram > 32 * 2**20
                   for prozent, vram, art in self.prozesse.values())

    def energie(self):
        """Watt seconds since the driver was loaded; None while the card sleeps."""
        if self._nv is None or self.schlaeft:
            return None
        jetzt = basis.uhr()
        if not self._ausgelassen(jetzt) and self._ws_takt.faellig(jetzt):
            self._ws_treiber = self._nv.energie()
        return self._ws_treiber


def baue(karte):
    """The backend for a card with the driver 'nvidia'. Without a usable library it is the generic one with a hint;
    for a sleeping card the library stays unloaded until the card is awake."""
    gpu = Gpu(karte)
    if not gpu.wach():
        return gpu
    if gpu._bereit():
        gpu.name = gpu._nv.name() or gpu.name
        return gpu
    from .generic import GenericDrmGpu
    ersatz = GenericDrmGpu(karte)
    ersatz.hinweis, ersatz.treiber_version = gpu.hinweis, gpu.treiber_version
    return ersatz


def karten_ohne_pci() -> list:
    """The cards the library knows, as Karte objects without a sysfs directory (WSL)."""
    bibliothek, karten = nvml(), []
    for nummer, geraet in enumerate(bibliothek.geraete() if bibliothek is not None else []):
        k = drm.Karte()
        k.id = geraet.bdf() or f"nvidia{nummer}"
        k.geraet, k.karte, k.render_minor, k.treiber = "", None, None, "nvidia"
        k.vid, k.did, k.svid, k.sdid, k.rev, k.pci_klasse, k.boot_vga = "10de", "", "", "", "", 0x030000, False
        k.art, k.name = "dgpu", geraet.name() or "NVIDIA GPU"
        karten.append(k)
    return karten
