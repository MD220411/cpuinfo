"""The common interface of all graphics cards, the guard for sleeping cards, and finde_gpus()."""
# i18n: done

from __future__ import annotations

import os
import time

from .. import paths
from ..i18n import N_
from ..sysfs import leser, lies
from . import drm


RUHE_NACH = 10.0        # seconds of idling after which a dGPU with runtime power management is left alone …
RUHE_TAKT = 15.0        # … and then only asked this often, so that its autosuspend timer can expire
RUHE_WATT = 15.0
SUCHE_TAKT = 60.0       # seconds between two searches for files that stopped answering
FDINFO_FRISCH = 7.0     # seconds a value from the fdinfo scanner stays valid (three scans)

HEISS = {"nvidia": 90, "amd": 100, "intel": 100, "other": 95}
WACH = (None, b"", b"active", b"unsupported")

# code of Gpu.hinweis -> msgid of the line in the GPU box and in --once (translate with i18n.uebersetze)
HINWEISE = {
    "nouveau": N_("Install the NVIDIA driver for full telemetry"),
    "nvml_missing": N_("NVIDIA telemetry needs the NVML library (libnvidia-ml); cpuinfo --doctor names the package"),
    "nvml_failed": N_("The NVIDIA library does not answer; after a driver update a reboot usually helps"),
}
# code in Gpu.drossel_codes -> msgid
DROSSEL_TEXTE = {
    "power": N_("Power limit"),
    "thermal": N_("Temperature"),
    "current": N_("Current limit"),
    "hw": N_("Hardware"),
    "psu": N_("Power supply"),
}

# Everything messen() fills. None = the card does not tell, or it sleeps.
DYNAMISCH = ("auslastung", "speicher_last", "vram", "vram_gesamt", "temp", "temp_hotspot", "temp_mem", "watt",
             "watt_grenze", "takt", "vram_takt", "stufe", "luefter", "drehzahl", "pcie", "empfangen", "gesendet",
             "encoder", "decoder")


def uhr() -> float:
    """The clock of all rates and intervals of this package; tests replace it."""
    return time.monotonic()


class Gpu:
    """One graphics card. Backends override the hooks at the end of the class.

    Static: id (BDF or platform device), index (position in finde_gpus()), name, kurz ('GPU', or 'GPU0', 'GPU1', …),
    hersteller ('nvidia', 'amd', 'intel', 'other'), treiber (kernel driver, "" without one), treiber_version, cuda,
    art ('dgpu', 'igpu', 'soc', 'virtual'), primaer, geraet (sysfs directory, readable as it is), heiss,
    geteilt (uses system memory), hat_prozesse, braucht_fdinfo (utilisation comes from the fdinfo scanner),
    minoren (its DRM minor numbers), hat_fdinfo (the kernel driver reports clients through fdinfo).
    Every dynamic value is None when it is not available."""

    pcie_probe = True           # False: no view shows PCIe rates, so a slow sample of them is not worth its time
    LADEN = None                # names of the fdinfo engines that count as load; None: any engine
    FD_DECODER, FD_ENCODER = (), ()
    COMPUTE = ("compute", "ccs")

    def __init__(self, karte):
        self.id, self.geraet, self.karte = karte.id, karte.geraet, karte.karte
        self.name, self.kurz, self.index = karte.name, "GPU", 0
        self.hersteller = drm.HERSTELLER.get(karte.vid, "other")
        self.treiber, self.art, self.primaer = karte.treiber, karte.art, karte.boot_vga
        self.minoren = tuple(m for m in (karte.karten_minor, karte.render_minor) if m is not None)
        self.treiber_version = self.cuda = None
        self.heiss = HEISS[self.hersteller]
        self.geteilt = karte.art in ("igpu", "soc")
        self.hat_prozesse = self.braucht_fdinfo = self.hat_fdinfo = False
        self.schlaeft = False
        self.hinweis = None
        self.takt_max = self.pcie_max = self.watt_bereich = self.watt_max = self.pcie_fehler = None
        self.pcie_genau, self._pcie_aktiv = False, True
        self.auslastung_art = "load"
        self._leeren()
        self._neu = True            # the next measurement reads everything (start, wake-up)
        self._autosuspend = False
        self._ruhig_seit = self._naechste = self._gemessen = None
        self._ws, self._ws_zeit = None, None        # watt seconds integrated since the program started
        self._fd_zeit = None

    def __repr__(self):
        return f"<{type(self).__name__} {self.id} {self.name}>"

    def _leeren(self):
        for name in DYNAMISCH:
            setattr(self, name, None)
        self.luefter_liste, self.drossel_codes, self.prozesse = [], [], {}

    # ------------------------------------------------------------ interface

    @property
    def pcie_aktiv(self) -> bool:
        """True while a view shows PCIe rates; set by Werte. Only then bytes are counted exactly."""
        return self._pcie_aktiv

    @pcie_aktiv.setter
    def pcie_aktiv(self, an):
        an = bool(an)
        if an != self._pcie_aktiv:
            self._pcie_aktiv = an
            self._pcie_neu()

    def wach(self) -> bool:
        """False while the card sleeps; then all values are cleared. The question itself never wakes a card."""
        if self.geraet:
            status = leser(f"{self.geraet}/power/runtime_status")
            text = None if status is None else status.roh()
            if (text if text is None else text.strip()) not in WACH:
                if not self.schlaeft:
                    self._einschlafen()
                return False
        self.schlaeft = False
        return True

    def messen(self, langsam=False) -> None:
        """Fast values on every call, slow ones when langsam is True and after waking up. The process list is read
        by prozesse_messen()."""
        if not self.wach():
            return
        jetzt = uhr()
        if self._ausgelassen(jetzt) or not self._bereit():
            return
        langsam = langsam or self._neu
        self._neu = False
        self._gemessen = jetzt
        self._schnell(jetzt)
        if langsam:
            if self.geraet and self.art == "dgpu":
                self._autosuspend = lies(f"{self.geraet}/power/control") == "auto" and not self._zeigt_bild()
            self._langsam(jetzt)
        if self.watt is not None:
            self.watt_max = max(self.watt, self.watt_max or 0)
            if self._ws_zeit is not None:
                self._ws = (self._ws or 0.0) + self.watt * (jetzt - self._ws_zeit)
        self._ws_zeit = jetzt if self.watt is not None else None
        self._ruhe_pruefen(jetzt)

    def prozesse_messen(self) -> None:
        """Reads the process list of the driver library (NVIDIA). For other cards the fdinfo scanner fills it."""

    def pcie_zaehlen(self) -> bool:
        """Counts the bytes over PCIe; call at least every 0.15 s while pcie_genau and pcie_aktiv."""
        return False

    def energie(self):
        """Watt seconds since the driver was loaded where the card counts them, else since this program started."""
        return self._ws

    def schliessen(self) -> None:
        """Releases what the card holds."""

    # ------------------------------------------------------------ sleeping and idle cards

    def _einschlafen(self):
        self.schlaeft = True
        self._leeren()
        self._neu, self._ws_zeit, self._ruhig_seit, self._naechste, self._fd_zeit = True, None, None, None, None
        self._pcie_neu()

    def im_ruhetakt(self) -> bool:
        """True while an idle dGPU is only asked every 15 s, so that it can fall asleep."""
        return self._naechste is not None

    def _zeigt_bild(self) -> bool:
        """True while a monitor is lit by this card: then it cannot fall asleep anyway. Answered from memory."""
        ordner = f"{self.geraet}/drm/{self.karte}"
        try:
            namen = os.listdir(ordner) if self.karte else []
        except OSError:
            return False
        return any(n.startswith(f"{self.karte}-") and lies(f"{ordner}/{n}/enabled") == "enabled" for n in namen)

    def _ausgelassen(self, jetzt) -> bool:
        return self._naechste is not None and jetzt < self._naechste

    def _beschaeftigt(self) -> bool:
        """True when a process does something on the card. A desktop keeps every card open without using it."""
        return any(prozent for prozent, _, _ in self.prozesse.values())

    def _ruhe_pruefen(self, jetzt):
        """After 10 s without load, processes and notable power a dGPU that may suspend gets its peace."""
        if (not self._autosuspend or self.auslastung or self._beschaeftigt()
                or (self.watt is not None and self.watt >= RUHE_WATT)):
            self._ruhig_seit = self._naechste = None
            return
        if self._ruhig_seit is None:
            self._ruhig_seit = jetzt
        if jetzt - self._ruhig_seit >= RUHE_NACH:
            self._naechste = jetzt + RUHE_TAKT
            self._pcie_neu()

    def wecke_takt(self) -> None:
        """Ends the 15 s cadence: a process opened the card."""
        self._ruhig_seit = self._naechste = None

    def fdinfo_erlaubt(self) -> bool:
        """False while reading fdinfo of the card's clients would wake it or keep it awake (xe resumes for it)."""
        if self.schlaeft:
            return False
        return self._naechste is None or self._gemessen is None or uhr() - self._gemessen <= 2.0

    # ------------------------------------------------------------ data of the fdinfo scanner

    def fdinfo_setzen(self, prozesse, laden, decoder, encoder, vram) -> None:
        """Takes the result of one scan: {pid: (percent, bytes, kind)} and the sums over all clients seen."""
        self.prozesse = prozesse
        if not self.braucht_fdinfo:
            return
        if vram is not None:
            self.vram = vram
        if laden is not None:
            self._fd_zeit = uhr()
            self.auslastung, self.decoder, self.encoder = laden, decoder, encoder
            self.auslastung_art = self._fdinfo_art()

    @staticmethod
    def _fdinfo_art() -> str:
        from .. import host
        return "load" if host.uid() == 0 else "own"         # other users' clients cannot be read

    def _fdinfo_frisch(self, jetzt) -> bool:
        return self._fd_zeit is not None and jetzt - self._fd_zeit <= FDINFO_FRISCH

    def fdinfo_speicher(self, regionen):
        """Bytes one client holds on this card: regionen maps region -> resident bytes. None: not reported."""
        werte = [wert for name, wert in regionen.items() if name.startswith(("vram", "local"))]
        return sum(werte) if werte else None

    # ------------------------------------------------------------ hooks of the backends

    def _bereit(self) -> bool:
        """Opens what the measurements need, on the first call while the card is awake. False: nothing to read."""
        return True

    def _schnell(self, jetzt) -> None:
        """Utilisation, memory, temperature, power, clock."""

    def _langsam(self, jetzt) -> None:
        """Fans, limits, link, throttle reasons, encoder and decoder."""

    def _pcie_neu(self) -> None:
        """Forgets the last counter values: too much time has passed for a 32-bit counter."""


class SysfsGpu(Gpu):
    """A card whose values are files. _suche() names them once; they are read through kept descriptors."""

    def __init__(self, karte):
        super().__init__(karte)
        self._quellen = None        # {name: Leser} of the files that existed when they were searched
        self._gesucht, self._verloren = 0.0, False
        self._energie_stand = None  # (seconds, µJ) of the last reading of an energy counter

    def _suche(self) -> dict:
        """{name: path} of the files this card has; also fills the static fields that need the card awake."""
        return {}

    def _bereit(self) -> bool:
        jetzt = uhr()
        if self._neu:
            self._energie_stand = None
        if self._quellen is None or self._neu or (self._verloren and jetzt - self._gesucht >= SUCHE_TAKT):
            self._gesucht, self._verloren = jetzt, False
            self._quellen = {name: leser(pfad, 512) for name, pfad in self._suche().items()
                             if pfad and os.path.exists(pfad)}
        return True

    def _roh(self, name):
        einer = self._quellen.get(name)
        if einer is None:
            return None
        roh = einer.roh()
        if roh is None and einer.fd < 0:
            self._verloren = True       # the file is gone: driver reloaded, or hwmon numbered anew
        return roh

    def _zahl(self, name):
        try:
            return int(self._roh(name))
        except (TypeError, ValueError):
            return None

    def _grad(self, name):
        wert = self._zahl(name)
        return None if wert is None or not -40000 <= wert <= 200000 else wert / 1000

    def _mhz(self, name):
        """A frequency given in Hz as whole MHz."""
        wert = self._zahl(name)
        return None if wert is None else round(wert / 1e6)

    def _zaehler_watt(self, name, jetzt):
        """Mean power between two readings of a µJ counter; None at the first one."""
        stand, alt = self._zahl(name), self._energie_stand
        if stand is not None and alt is not None and jetzt <= alt[0]:
            return self.watt                # twice in the same moment
        self._energie_stand = None if stand is None else (jetzt, stand)
        if stand is None or alt is None or stand < alt[1]:
            return None
        return (stand - alt[1]) / 1e6 / (jetzt - alt[0])

    def _luefter_setzen(self, liste):
        self.luefter_liste = liste
        self.drehzahl, self.luefter = liste[0] if liste else (None, None)

    def _grenze_aus(self, *namen):
        """The first critical temperature that makes sense, in °C."""
        for name in namen:
            wert = self._grad(name)
            if wert is not None and 50 <= wert <= 130:
                return round(wert)
        return None


# ---------------------------------------------------------------- PCIe link

GENERATION = {"2.5": 1, "5.0": 2, "5": 2, "8.0": 3, "8": 3, "16.0": 4, "16": 4, "32.0": 5, "32": 5, "64.0": 6, "64": 6}


def verbindung(tempo, breite):
    """(generation, lanes) of '16.0 GT/s PCIe' and '16', None when either is unknown."""
    if isinstance(tempo, bytes):
        tempo = tempo.decode("ascii", "replace")
    generation = GENERATION.get((tempo or "").split(" ")[0].strip())
    try:
        breite = int(breite)
    except (TypeError, ValueError):
        return None
    return (generation, breite) if generation and 0 < breite <= 32 else None


# ---------------------------------------------------------------- all cards

def _ist_wsl() -> bool:
    return "microsoft" in (lies(f"{paths.PROC}/sys/kernel/osrelease") or "").lower()


def _baue(karte, cpu_watt):
    """The backend for one card. Raises when it cannot work with it."""
    if karte.vid == "10de" and karte.treiber == "nvidia":
        from . import nvidia
        return nvidia.baue(karte)
    if karte.treiber == "amdgpu":
        from .amd import AmdGpu
        return AmdGpu(karte)
    if karte.treiber in ("i915", "xe"):
        from .intel import IntelGpu
        return IntelGpu(karte, cpu_watt)
    from .generic import GenericDrmGpu
    return GenericDrmGpu(karte)


def _messbar(karte, cpu_watt):
    """The Gpu of a card with its first values; the generic backend when its own one fails, None when both do."""
    from .generic import GenericDrmGpu
    for baue in (lambda: _baue(karte, cpu_watt), lambda: GenericDrmGpu(karte)):
        try:
            gpu = baue()
            gpu.messen(True)
            gpu.prozesse_messen()
            return gpu
        except Exception:       # noqa: one odd card must not cost the others
            continue
    return None


def finde_gpus(cpu_watt=None) -> list:
    """All graphics cards with their first values. Never raises.

    Order: dGPUs (most video memory first, then by address), iGPUs, SoC, virtual. cpu_watt(name) gives the power of
    a RAPL domain (Strom.watt.get); the Intel iGPU asks it for 'uncore'."""
    try:
        karten = drm.finde_karten()
    except Exception:           # noqa: enumeration of unknown hardware
        karten = []
    if not karten and _ist_wsl():       # WSL shows no PCI device, but the library of the Windows driver works
        try:
            from . import nvidia
            karten = nvidia.karten_ohne_pci()
        except Exception:       # noqa: same
            karten = []
    paare = [(karte, _messbar(karte, cpu_watt)) for karte in karten]
    paare = [(karte, gpu) for karte, gpu in paare if gpu is not None]
    paare.sort(key=lambda p: (drm.RANG[p[0].art], -(p[1].vram_gesamt or 0) if p[0].art == "dgpu" else 0, drm.rang(p[0])))
    gpus = [gpu for _, gpu in paare]
    for index, (gpu, name) in enumerate(zip(gpus, drm.kurznamen([g.name for g in gpus]))):
        gpu.index, gpu.name = index, name
        gpu.kurz = "GPU" if len(gpus) == 1 else f"GPU{index}"
    if gpus and not any(g.primaer for g in gpus):
        gpus[0].primaer = True
    return gpus
