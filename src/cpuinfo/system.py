"""Memory, disks, network and the board and drive sensors, measured once per tick."""
# i18n: done

from __future__ import annotations

import os
import re
import time

from . import host, hwmon, paths, sysfs
from .fmt import zahl
from .host import netz_adresse
from .i18n import N_, uebersetze
from .sysfs import Takt, lies, lies_roh, lies_zahl

# Seconds between two readings of one sensor, by hwmon name. drivetemp sends an ATA command per
# reading, nvme a SMART command; everything else is read with every second tick.
TAKTE = {"drivetemp": 30.0, "nvme": 10.0}
TAKT = 2.0
# Some motherboard chips are read register by register over a slow bus (nct6687: 5-6 ms of CPU time, whichever value
# is asked for). Such a chip is read less often while no page shows its values in detail.
TEUER = 0.002           # seconds of CPU time for one reading
TAKT_TEUER = 6.0
SUCHE = 30.0            # drives, network cards and hwmon chips are looked for again after this time
BELEGUNG = 10.0         # fill level of the file systems, link speed and addresses
DRUCK = 5.0             # pressure stall information

# rolle -> (warm, kritisch) in °C when the drive reports no limits of its own
GRENZEN = {"nvme": (70.0, 80.0), "ssd": (70.0, 80.0), "hdd": (50.0, 60.0)}
LAUFWERKE = frozenset(GRENZEN)

# hwmon classes whose temperatures are shown here; cpu, gpu, aio, hub and psu have their own places
_KLASSEN = frozenset(("drive", "board", "fanctl", "ram", "net", "battery", "other"))
_MIT_LUEFTERN = frozenset(("board", "fanctl"))

# Labels of board chips. What measures the CPU or GPU once more, less exactly, is left out.
_DOPPELT = re.compile(r"PECI|Diode|CPU|GPU|TSI|SMBUSMASTER|Tctl|Tdie|Video")
_LABEL = (
    (re.compile(r"DIMM"), "ram", N_("RAM")),
    (re.compile(r"PCH|[Cc]hipset"), "chipset", N_("Chipset")),
    (re.compile(r"VRM"), "vrm", N_("VRM")),
    (re.compile(r"Water|Coolant"), "liquid", N_("Liquid")),
    (re.compile(r"Battery"), "battery", N_("Battery")),
)
# hwmon names of ARM thermal zones that the CPU and GPU pages show
_ZONE_DOPPELT = re.compile(r"(cpu|big|little|gpu).*_thermal$")
_ACPI_PLATZHALTER = (27800, 16800)      # constants that many boards report instead of a measurement

# No drive for the user: floppy controllers of virtual machines, boot and RPMB partitions of eMMC chips
_KEINE_PLATTE = re.compile(r"fd\d+$|mmcblk\d+(boot\d+|rpmb|gp\d+)$")
# Read-only images are always full and never a problem
_ABBILDER = frozenset(("squashfs", "iso9660", "erofs", "cramfs", "romfs"))


class Rate:
    """Turns two growing counters (read/written or received/sent) into bytes per second."""

    def __init__(self):
        self.stand, self.zeit, self.pro_s, self.aktiv, self.aktiv_ms = None, None, (0.0, 0.0), 0.0, 0

    def neu(self, stand, aktiv_ms=0, jetzt=None):
        if jetzt is None:
            jetzt = time.monotonic()
        if self.stand is not None:
            if jetzt <= self.zeit:
                return              # no time has passed: keep the older sample as the base
            dauer = jetzt - self.zeit
            self.pro_s = tuple(max(0.0, (n - a) / dauer) for n, a in zip(stand, self.stand))
            self.aktiv = min(100.0, max(0.0, (aktiv_ms - self.aktiv_ms) / dauer / 10))
        self.stand, self.zeit, self.aktiv_ms = stand, jetzt, aktiv_ms


class Sensor:
    """One temperature or fan of the board, a drive, a RAM module or a network card.

    id        '<id of the hwmon chip>/temp1' or '/fan2'; survives renumbering
    chip      id of the hwmon chip (hwmon.Chip.id, the same as Geraet.id of the cooling model)
    art       'temp' or 'fan'
    rolle     'nvme', 'ssd', 'hdd', 'ram', 'wifi', 'ethernet', 'chipset', 'vrm', 'liquid', 'battery', 'acpi',
              'board', 'other', for fans 'fan'. Compare this, never the name.
    name      what to call it, in the active language
    wert      °C as float or RPM as int; None: no value (asleep, not asked for, a placeholder, gone)
    warm      °C from which a drive is too warm, kritisch: the drive's limit; both None for everything else
    takt      seconds between two readings
    laufwerk  block device of a drive ('sda', 'nvme0n1'), else None
    platine   True for a value of the motherboard chip"""
    __slots__ = ("id", "chip", "art", "rolle", "wert", "warm", "kritisch", "takt", "laufwerk", "pfad", "platine",
                 "_titel", "_nummer", "_acpi", "_leser", "_gelesen", "gestoert")

    def __init__(self, kennung, chip, art, rolle, titel, pfad, nummer=None):
        self.id, self.chip, self.art, self.rolle, self.pfad = kennung, chip.id, art, rolle, pfad
        self._titel, self._nummer = titel, nummer
        self._acpi, self.platine = chip.name == "acpitz", chip.klasse == "board"
        self.takt = TAKTE.get(chip.name, TAKT)
        self.wert = self.warm = self.kritisch = self.laufwerk = None
        self._leser, self._gelesen, self.gestoert = None, None, False

    def __repr__(self):
        return f"<Sensor {self.id} {self.rolle} {self.wert}>"

    @property
    def name(self) -> str:
        if self._nummer is None:
            return uebersetze(self._titel)
        return uebersetze(self._titel, n=self._nummer)

    def faellig(self, jetzt) -> bool:
        alt = self._gelesen
        # A tick that comes a little early must not turn 2 s into 3 s; 10 and 30 s are kept exactly.
        return alt is None or jetzt - alt >= (self.takt if self.takt > TAKT else self.takt - 0.1)

    def messen(self, jetzt, gefragt) -> None:
        """Reads the value when it is wanted and older than the interval."""
        if not self.faellig(jetzt):
            return
        if not gefragt:
            self.wert = None        # nobody looks: better no value than an old one
            return
        self._gelesen = jetzt
        if self._leser is None:
            self._leser = sysfs.leser(self.pfad)
        roh = None if self._leser is None else self._leser.zahl()
        # ENODATA leaves the descriptor open: the sensor is there, it only has no value now
        self.gestoert = roh is None and (self._leser is None or self._leser.fd < 0)
        if roh is None or self.art == "fan":
            self.wert = roh
        else:
            self.wert = self._grad(roh)

    def _grad(self, milli):
        """°C, or None for what chips report when nothing is connected (0, -273, 127, 255)."""
        if not 0 < milli < 127000 or self._acpi and milli in _ACPI_PLATZHALTER:
            return None
        return milli / 1000

    def uebernimm(self, neu) -> None:
        """Takes over what a new search found out about this sensor. Value and time of the last reading stay, so
        that a search causes no reading."""
        if neu.pfad != self.pfad:
            self.schliessen()
        for name in ("pfad", "rolle", "_titel", "warm", "kritisch", "laufwerk"):
            setattr(self, name, getattr(neu, name))

    def schliessen(self) -> None:
        if self._leser is not None:
            self._leser.schliessen()
            self._leser = None


# ---------------------------------------------------------------- which sensors there are

def _laufwerk(chip):
    """Block device behind a drivetemp or nvme chip, None when it cannot be found."""
    geraet = f"{chip.pfad}/device"
    try:
        if chip.name == "drivetemp":
            return min(os.listdir(f"{geraet}/block"), default=None)
        for name in sorted(os.listdir(geraet)):
            treffer = re.match(r"nvme(\d+)(?:c\d+)?n(\d+)$", name)      # nvme0c0n1: a path of nvme0n1
            if treffer:
                return f"nvme{treffer[1]}n{treffer[2]}"
    except OSError:
        pass
    return None


def _grenzen(pfad, rolle):
    """(warm, kritisch) of a drive: what it reports itself where that is plausible, else the usual values."""
    stamm = pfad[:-len("_input")]
    warm, kritisch = (wert / 1000 if wert is not None and 30000 <= wert <= 120000 else None
                      for wert in (lies_zahl(f"{stamm}_max"), lies_zahl(f"{stamm}_crit")))
    if warm is None and kritisch is None:
        return GRENZEN[rolle]
    abstand = GRENZEN[rolle][1] - GRENZEN[rolle][0]
    if warm is None:
        warm = kritisch - abstand
    if kritisch is None:
        kritisch = warm + abstand
    return min(warm, kritisch), kritisch


def _laufwerkssensoren(chip) -> list:
    if chip.name == "nvme":
        # The sensors besides "Composite" sit in different places in every model
        temps, rolle, titel = [t for t in chip.temps if t[1] in (None, "Composite")], "nvme", N_("NVMe")
        platte = _laufwerk(chip)
    else:
        platte = _laufwerk(chip)
        temps, rolle, titel = chip.temps, "hdd", N_("HDD")
        # When it is unknown whether the drive has a motor, it is left alone like one that has
        if platte and lies(f"{paths.SYS}/block/{platte}/queue/rotational") == "0":
            rolle, titel = "ssd", N_("SSD")
    sensoren = []
    for n, _label, pfad in temps:
        sensor = Sensor(f"{chip.id}/temp{n}", chip, "temp", rolle, titel, pfad)
        sensor.warm, sensor.kritisch = _grenzen(pfad, rolle)
        sensor.laufwerk = platte
        sensoren.append(sensor)
    return sensoren


def _einordnen(chip, label, mit_systin):
    """(rolle, msgid) of a temperature that is not a drive's, None when it is shown elsewhere or means nothing."""
    if chip.klasse == "ram":
        return "ram", N_("RAM")
    if chip.klasse == "battery":
        return "battery", N_("Battery")
    if chip.klasse == "net":
        if "/ieee80211/" in chip.geraet or chip.name.startswith(("iwlwifi", "mt7", "ath", "rtw")):
            return "wifi", N_("Wi-Fi")
        return "ethernet", N_("Ethernet")
    if chip.name == "acpitz":
        return "acpi", N_("System (ACPI)")
    if chip.klasse == "board":
        label = label or ""
        if _DOPPELT.search(label) or mit_systin and label.startswith("AUXTIN"):
            return None     # AUXTIN inputs are open on most boards and then report anything
        for muster, rolle, titel in _LABEL:
            if muster.search(label):
                return rolle, titel
        return "board", N_("Motherboard")
    if chip.name.endswith("_thermal"):
        if _ZONE_DOPPELT.match(chip.name):
            return None
        kurz = chip.name[:-len("_thermal")].replace("_", " ")
        return "other", kurz.upper() if len(kurz) <= 3 else kurz
    return "other", chip.name


def finde_sensoren(neu=False) -> list:
    """All sensors that belong on the system pages; everything except CPU, GPU, coolers, hubs and power supplies."""
    sensoren = []
    for chip in hwmon.scan(neu):
        if chip.klasse not in _KLASSEN:
            continue
        if chip.klasse == "drive":
            sensoren += _laufwerkssensoren(chip)
            continue
        if chip.klasse in _MIT_LUEFTERN:
            sensoren += [Sensor(f"{chip.id}/fan{n}", chip, "fan", "fan", N_("Board fan {n}"), pfad, n)
                         for n, _label, pfad in chip.fans]
        mit_systin = any(label == "SYSTIN" for _n, label, _pfad in chip.temps)
        for n, label, pfad in chip.temps:
            platz = _einordnen(chip, label, mit_systin)
            if platz:
                sensoren.append(Sensor(f"{chip.id}/temp{n}", chip, "temp", *platz, pfad))
    return sensoren


# ---------------------------------------------------------------- network and file systems

def netz_tempo(name):
    mbit = lies_zahl(f"{paths.SYS}/class/net/{name}/speed", 0)  # Wi-Fi has no fixed value, virtio says -1
    return "" if mbit <= 0 else f"{zahl(mbit / 1000, 0 if mbit % 1000 == 0 else 1)} Gbit/s" if mbit >= 1000 else (
        f"{mbit} Mbit/s")


def _ipv6(name):
    """A global IPv6 address of an interface, None when it has none. Stable public addresses come first."""
    beste = None
    for zeile in (lies(f"{paths.PROC}/net/if_inet6") or "").splitlines():
        teile = zeile.split()
        if len(teile) != 6 or teile[5] != name:
            continue
        try:
            adresse, bereich, marken = bytes.fromhex(teile[0]), int(teile[3], 16), int(teile[4], 16)
        except ValueError:
            continue
        if len(adresse) != 16 or bereich != 0 or marken & 0x68:     # link-local; failed, deprecated, tentative
            continue
        rang = ((adresse[0] & 0xFE) == 0xFC, bool(marken & 0x01))   # unique local; temporary
        if beste is None or rang < beste[0]:
            beste = (rang, adresse)
    if beste is None:
        return None
    import socket
    return socket.inet_ntop(socket.AF_INET6, beste[1])


def _dateisysteme(mounts) -> list:
    """(mount point, used, size) of every mounted disk file system, the largest first; each device counts once."""
    ordner_von = {}
    for zeile in mounts.splitlines():
        felder = zeile.split()
        if len(felder) < 3 or felder[2] in _ABBILDER:
            continue
        geraet, ordner = felder[:2]
        if not geraet.startswith("/dev/") or geraet.startswith(("/dev/loop", "/dev/fuse")):
            continue
        # /dev/mapper/x and /dev/dm-0 are the same device. Of several mount points the shortest is the main one.
        geraet = os.path.realpath(paths.DEV + geraet[4:])
        ordner = re.sub(r"\\([0-7]{3})", lambda t: chr(int(t[1], 8)), ordner)
        if geraet not in ordner_von or len(ordner) < len(ordner_von[geraet]):
            ordner_von[geraet] = ordner
    gefunden = []
    for ordner in ordner_von.values():
        platz = host.statvfs(ordner)
        if platz is not None:
            gesamt, frei = platz
            gefunden.append((ordner, gesamt - frei, gesamt))
    gefunden.sort(key=lambda d: -d[2])
    return gefunden


class System:
    """What the machine around CPU and GPU does. messen() reads, everything else only hands out what was read."""

    def __init__(self, uhr=time.monotonic):
        self._uhr = uhr
        self.speicher = {}          # every line of /proc/meminfo, in bytes (counts without a unit as they are)
        self.platten, self.netze = {}, {}   # name -> Rate
        self.netz_info = {}         # name -> speed and address
        self.dateisysteme = []      # (mount point, used, size)
        self.engpass = {}           # percentage of time that processes wait for cpu, memory, io
        self.sensoren = []          # [Sensor]
        self._karten = {}           # network card -> Leser of its operstate
        self._plattennamen = self._netznamen = None     # what /proc listed last time
        self._lang = set()          # /proc lists that do not fit into one read
        self._gestoert = frozenset()
        self._sensoren_neu = False
        self.platine_teuer = False      # reading the motherboard chip takes long
        self.platine_gelesen = False    # it was read by the last messen(): its driver has fresh values for others
        self._platten_takt, self._karten_takt, self._sensor_takt = Takt(SUCHE), Takt(SUCHE), Takt(SUCHE)
        self._info_takt, self._ordner_takt, self._druck_takt = Takt(BELEGUNG), Takt(BELEGUNG), Takt(DRUCK)
        # Kernels without pressure information are asked once only
        self._druck = {art: leser for art, leser in ((art, sysfs.leser(f"{paths.PROC}/pressure/{art}", 256))
                                                     for art in ("cpu", "memory", "io")) if leser is not None}
        self.messen()

    # ------------------------------------------------------------ reading

    def messen(self, bedarf=None):
        """One tick. bedarf: what the screen shows ('sensoren': all sensors; 'platine': those of the motherboard in
        detail; 'hdd': rotating drives too).

        Without bedarf everything is measured except rotating drives, which a reading can wake up. Drives without
        a motor are always read, because a hot drive is a warning on every page."""
        jetzt = self._uhr()
        self._messe_speicher()
        self.last = host.last()
        try:
            self.laufzeit = float(self._liste("uptime").split()[0])
        except (IndexError, ValueError):
            self.laufzeit = 0.0
        if self._druck and self._druck_takt.faellig(jetzt):
            self._messe_druck()
        self._messe_platten(jetzt)
        self._messe_netze(jetzt)
        if self._ordner_takt.faellig(jetzt):
            self.dateisysteme = _dateisysteme(self._liste("self/mounts"))
        self._messe_sensoren(jetzt, bedarf)

    def _liste(self, name) -> str:
        """Content of a /proc file that is read again and again.

        The kernel hands out longer lists in pieces of about a page. A first piece below 3 KB is therefore the
        whole list; a file that was longer once is read piece by piece from then on."""
        pfad = f"{paths.PROC}/{name}"
        if name not in self._lang:
            leser = sysfs.leser(pfad, 65536)
            roh = leser.roh() if leser is not None else None
            if roh is None:
                return ""
            if len(roh) < 3072:
                return roh.decode("utf-8", "replace")
            self._lang.add(name)
        return lies_roh(pfad).decode("utf-8", "replace")

    def _messe_speicher(self):
        speicher = {}
        for zeile in self._liste("meminfo").splitlines():
            name, _trenner, rest = zeile.partition(":")
            teile = rest.split()
            try:
                speicher[name] = int(teile[0]) * (1024 if len(teile) > 1 else 1)
            except (IndexError, ValueError):
                continue    # a line this program does not understand
        self.speicher = speicher
        s = speicher.get
        self.ram_gesamt = s("MemTotal") or 1
        self.ram_puffer = max(0, s("Buffers", 0) + s("Cached", 0) + s("SReclaimable", 0) - s("Shmem", 0))
        self.ram_belegt = max(0, self.ram_gesamt - s("MemFree", 0) - self.ram_puffer)
        self.swap_gesamt = s("SwapTotal", 0)
        self.swap_belegt = max(0, self.swap_gesamt - s("SwapFree", 0))

    def _messe_druck(self):
        for art, leser in self._druck.items():
            treffer = re.search(rb"some avg10=(\d+(?:\.\d+)?)", leser.roh() or b"")
            if treffer:
                self.engpass[art] = float(treffer[1])
            else:
                self.engpass.pop(art, None)

    def _messe_platten(self, jetzt):
        zeilen = []
        for zeile in self._liste("diskstats").splitlines():
            teile = zeile.split(None, 3)
            if len(teile) == 4:
                zeilen.append((teile[2], teile[3]))
        namen = [name for name, _rest in zeilen]
        if self._platten_takt.faellig(jetzt) or namen != self._plattennamen:
            self._plattennamen = namen
            self._suche_platten()
        for name, rest in zeilen:
            rate = self.platten.get(name)
            if rate is None:
                continue
            f = rest.split()
            try:
                rate.neu((int(f[2]) * 512, int(f[6]) * 512), int(f[9]), jetzt)
            except (IndexError, ValueError):
                continue

    def _suche_platten(self):
        try:
            namen = sorted(os.listdir(f"{paths.SYS}/block"))
        except OSError:
            namen = []
        self.platten = {n: self.platten.get(n) or Rate() for n in namen
                        if os.path.exists(f"{paths.SYS}/block/{n}/device") and not _KEINE_PLATTE.match(n)
                        and lies_zahl(f"{paths.SYS}/block/{n}/size")}

    def _messe_netze(self, jetzt):
        zaehler = {}
        for zeile in self._liste("net/dev").splitlines()[2:]:
            name, trenner, rest = zeile.partition(":")
            if trenner:
                zaehler[name.strip()] = rest
        namen = list(zaehler)
        if self._karten_takt.faellig(jetzt) or namen != self._netznamen:
            self._netznamen = namen
            self._suche_karten()
        # "unknown": the driver cannot tell (virtio, USB tethering); a card that is switched off says "down"
        an = [name for name, leser in self._karten.items() if (leser.roh() or b"").strip() in (b"up", b"unknown")]
        anders = an != list(self.netze)
        if anders:
            self.netze = {name: self.netze.get(name) or Rate() for name in an}
        for name, rate in self.netze.items():
            f = zaehler.get(name, "").split()
            try:
                rate.neu((int(f[0]), int(f[8])), 0, jetzt)
            except (IndexError, ValueError):
                continue
        if self._info_takt.faellig(jetzt) or anders:
            self.netz_info = {name: "  ".join(filter(None, (netz_tempo(name), netz_adresse(name) or _ipv6(name))))
                              for name in self.netze}

    def _suche_karten(self):
        """Network cards; bridges, tunnels and other virtual interfaces have no device behind them."""
        ordner = f"{paths.SYS}/class/net"
        try:
            namen = sorted(os.listdir(ordner))
        except OSError:
            namen = []
        karten = {}
        for name in namen:
            if os.path.exists(f"{ordner}/{name}/device"):
                leser = sysfs.leser(f"{ordner}/{name}/operstate", 32)
                if leser is not None:
                    karten[name] = leser
        self._karten = karten

    def _messe_sensoren(self, jetzt, bedarf):
        if self._sensor_takt.faellig(jetzt) or self._sensoren_neu:
            self._suche_sensoren()
        alle = bedarf is None or "sensoren" in bedarf
        hdd = bedarf is not None and "hdd" in bedarf
        for sensor in self.sensoren:
            rolle = sensor.rolle
            if not sensor.platine:
                sensor.messen(jetzt, hdd if rolle == "hdd" else alle or rolle in LAUFWERKE)
        self._messe_platine(jetzt, alle, bedarf is None or "platine" in bedarf)
        # A sensor that cannot be read may have moved (hwmon numbers change after a resume): look for it once.
        gestoert = frozenset(sensor.id for sensor in self.sensoren if sensor.gestoert)
        self._sensoren_neu = bool(gestoert - self._gestoert)
        self._gestoert = gestoert

    def _messe_platine(self, jetzt, gefragt, genau):
        """The motherboard chip: all its values at the same time, because its driver reads them together."""
        sensoren = [sensor for sensor in self.sensoren if sensor.platine]
        takt = TAKT_TEUER if self.platine_teuer and not genau else TAKT
        for sensor in sensoren:
            sensor.takt = takt
        self.platine_gelesen = gefragt and any(sensor.faellig(jetzt) for sensor in sensoren)
        beginn = time.thread_time()
        for sensor in sensoren:
            sensor.messen(jetzt, gefragt)
        if self.platine_gelesen:
            self.platine_teuer = time.thread_time() - beginn >= TEUER

    def _suche_sensoren(self):
        """Looks for sensors again. A sensor that is still there stays the same object."""
        alt = {sensor.id: sensor for sensor in self.sensoren}
        gefunden = finde_sensoren(self._sensoren_neu)
        for stelle, sensor in enumerate(gefunden):
            vorher = alt.pop(sensor.id, None)
            if vorher is not None:
                vorher.uebernimm(sensor)
                gefunden[stelle] = vorher
        for sensor in alt.values():
            sensor.schliessen()
        self.sensoren = gefunden

    # ------------------------------------------------------------ summary

    def temperaturen(self) -> dict:
        """name -> (lowest, highest) of all sensors with this name"""
        werte = {}
        for sensor in self.sensoren:
            if sensor.art == "temp" and sensor.wert is not None:
                werte.setdefault(sensor.name, []).append(round(sensor.wert))
        return {name: (min(alle), max(alle)) for name, alle in werte.items()}
