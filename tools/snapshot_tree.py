#!/usr/bin/env python3
"""Captures the parts of a real machine that cpuinfo reads into fixture manifests.

    python3 tools/snapshot_tree.py --out DIR [--no-procs] [--no-gpu]

Read-only: files are only opened for reading, nothing is written outside DIR, /dev is never touched and
no process is asked anything. What could identify the machine or its owner is masked before it is written:
serial numbers, MAC and IP addresses, the host name, user and group names, command lines (only the program
name is kept) and the names of the user's own programs that are not in a short list of common ones.
hwmon, thermal zone and cooling device numbers are renumbered into the ranges of tests/fake.py.

Look through the result before you publish it: a snapshot is still a picture of somebody's machine."""

from __future__ import annotations

import argparse
import errno
import json
import os
import re
import socket
import sys
import time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "src"))

TEILE = ("base", "cpu", "gpu", "cooling", "system", "procs")
ANFANG = {"cpu": 0, "gpu": 10, "cooling": 20, "system": 30}
KLASSE_TEIL = {"cpu": "cpu", "gpu": "gpu", "aio": "cooling", "hub": "cooling", "psu": "cooling", "board": "cooling",
               "fanctl": "cooling"}
GRENZE = 256 * 1024         # no file the program reads is larger
MAC = re.compile(r"\b(?:[0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2}\b")
NUMMERIERT = re.compile(r"^(hwmon|thermal_zone|cooling_device)([0-9]+)$")
DMI = ("sys_vendor", "product_name", "product_family", "board_vendor", "board_name", "board_version",
       "bios_vendor", "bios_version", "bios_date", "chassis_type", "chassis_vendor")
PCI_DATEIEN = ("class", "vendor", "device", "subsystem_vendor", "subsystem_device", "revision", "boot_vga",
               "current_link_speed", "current_link_width", "max_link_speed", "max_link_width",
               "power/runtime_status", "power/control")
# Programs of the user whose name says nothing about the user. Everything else is called "app".
BEKANNTE_PROGRAMME = frozenset("""
    systemd (sd-pam) dbus-daemon dbus-broker dbus-broker-launch bash sh zsh fish dash sshd ssh ssh-agent sudo su login
    python python3 perl tmux screen top htop cat sleep tail less nano vim vi ls pipewire pipewire-pulse wireplumber
    Xorg Xwayland gnome-shell kwin_wayland kwin_x11 plasmashell sddm gdm xdg-desktop-portal gvfsd at-spi2-registryd
    llama-server cpuinfo
""".split())
# A made-up answer of 'GET /slots' for a llama-server that was found; the real one would show prompts.
LLM_ANTWORT = "HTTP/1.1 200 OK\nContent-Type: application/json; charset=utf-8\n\n" + json.dumps([
    {"id": 0, "id_task": 4711, "n_ctx": 16384, "is_processing": True, "n_prompt_tokens": 1830,
     "n_prompt_tokens_cache": 1536, "n_prompt_tokens_processed": 294,
     "next_token": [{"has_next_token": True, "has_new_line": False, "n_remain": -1, "n_decoded": 212}]},
    {"id": 1, "id_task": -1, "n_ctx": 16384, "is_processing": False, "n_prompt_tokens": 0,
     "n_prompt_tokens_cache": 0, "n_prompt_tokens_processed": 0,
     "next_token": [{"has_next_token": True, "has_new_line": False, "n_remain": -1, "n_decoded": 0}]},
])
WASSERZEICHEN = "# Captured by tools/snapshot_tree.py. Identifying values are masked; numbers are renumbered.\n"


def maskiere_text(text: str) -> str:
    """How a text is written into a manifest (the inverse of tests.fake.entwerte)."""
    return text.replace("\\", "\\\\").replace("\n", "\\n").replace("\r", "\\r").replace("\t", "\\t")


class Aufnahme:
    def __init__(self):
        self.eintraege = {teil: [] for teil in TEILE}       # teil -> [(kind, path, value)]
        self.gesehen = set()
        self.warnungen = []
        self.nummern = {"hwmon": {}, "thermal_zone": {}, "cooling_device": {}}     # kind -> {old: teil}
        self.pids = []
        self.seriennummern = 0
        self.macs = {}
        try:
            import pwd
            self.nutzer = pwd.getpwuid(os.getuid()).pw_name
            self.heim = pwd.getpwuid(os.getuid()).pw_dir
        except (ImportError, KeyError):
            self.nutzer, self.heim = "", ""
        self.rechner = socket.gethostname()

    # ------------------------------------------------------------ masking

    def unkenntlich(self, text: str) -> str:
        def mac(treffer):
            if treffer[0] in ("00:00:00:00:00:00", "ff:ff:ff:ff:ff:ff"):
                return treffer[0]
            nummer = self.macs.setdefault(treffer[0].lower(), len(self.macs) + 1)
            return f"02:00:00:00:00:{nummer:02x}"
        text = MAC.sub(mac, text)
        if self.heim and len(self.heim) > 3:
            text = text.replace(self.heim, "/home/user")
        for geheim, ersatz in ((self.nutzer, "user"), (self.rechner, "host")):
            if len(geheim) >= 3:
                text = re.sub(rf"(?<![A-Za-z0-9]){re.escape(geheim)}(?![A-Za-z0-9])", ersatz, text)
        return text

    def seriennummer(self) -> str:
        self.seriennummern += 1
        return f"SERIAL{self.seriennummern:04d}"

    # ------------------------------------------------------------ emitting

    @staticmethod
    def rel(pfad: str) -> str:
        return pfad.lstrip("/")

    def dazu(self, teil, art, pfad, wert=None) -> bool:
        pfad = self.rel(pfad)
        if art != "e" and art != "m":
            if pfad in self.gesehen:
                return False
            self.gesehen.add(pfad)
        self.eintraege[teil].append((art, pfad, wert))
        return True

    def ordner(self, teil, pfad):
        self.dazu(teil, "d", pfad)

    def text(self, teil, pfad, inhalt: str, roh=False):
        if not roh:
            inhalt = self.unkenntlich(inhalt)
        if inhalt.endswith("\n"):
            self.dazu(teil, "f", pfad, maskiere_text(inhalt[:-1]))
        else:
            self.dazu(teil, "f!", pfad, maskiere_text(inhalt))

    def lies(self, pfad):
        """(bytes or None, errno name or None)"""
        try:
            fd = os.open(pfad, os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
        except OSError as fehler:
            return None, errno.errorcode.get(fehler.errno, "EIO")
        try:
            teile = []
            while sum(map(len, teile)) < GRENZE:
                teil = os.read(fd, 65536)
                if not teil:
                    break
                teile.append(teil)
            return b"".join(teile), None
        except OSError as fehler:
            return None, errno.errorcode.get(fehler.errno, "EIO")
        finally:
            os.close(fd)

    def datei(self, teil, pfad, ziel=None, ersatz=None, nur_lesbar=False) -> bool:
        """Copies one file. An unreadable one becomes an empty file with an injected error."""
        ziel = self.rel(ziel or pfad)
        if ziel in self.gesehen or not os.path.isfile(pfad):
            return False
        daten, fehler = self.lies(pfad)
        if daten is None:
            if nur_lesbar or fehler == "ENOENT":
                return False
            self.dazu(teil, "f!", ziel, "")
            self.dazu(teil, "e", ziel, ("read", fehler))
            return True
        if ersatz is not None:
            daten = ersatz(daten)
        try:
            inhalt = daten.decode("utf-8")
            if "\0" in inhalt:
                raise ValueError
        except ValueError:
            self.dazu(teil, "x", ziel, daten.hex())
            return True
        self.text(teil, ziel, inhalt)
        return True

    def verweis(self, teil, pfad, ordner_anlegen=True) -> bool:
        """Copies a symlink; the directory a relative one points to is created empty."""
        try:
            wohin = os.readlink(pfad)
        except OSError:
            return False
        if not self.dazu(teil, "l", pfad, wohin):
            return False
        if ordner_anlegen and not os.path.isabs(wohin):
            ziel = os.path.normpath(os.path.join(os.path.dirname(pfad), wohin))
            if os.path.isdir(ziel) and self.rel(ziel) not in self.gesehen:
                self.eintraege[teil].append(("d", self.rel(ziel), None))    # not "seen": files may follow
        return True

    def dateien(self, teil, ordner, namen=None, auslassen=(), modus=False):
        """Copies the plain files of one directory (not its subdirectories)."""
        try:
            vorhanden = sorted(os.listdir(ordner))
        except OSError:
            return
        for name in vorhanden:
            pfad = f"{ordner}/{name}"
            if name in auslassen or (namen is not None and name not in namen):
                continue
            if os.path.islink(pfad) or not os.path.isfile(pfad):
                continue
            if self.datei(teil, pfad) and modus:
                try:
                    rechte = os.stat(pfad).st_mode
                except OSError:
                    continue
                if not rechte & 0o222 and re.match(r"pwm|fan[0-9]+_target|temp[0-9]+_auto_point", name):
                    self.dazu(teil, "m", pfad, "0444")

    # ------------------------------------------------------------ devices

    def geraetekette(self, teil, geraet):
        """The device directory and its parents: bus links and what identifies a USB or PCI device."""
        pfad = geraet
        while pfad.startswith("/sys/devices/") and pfad.count("/") > 3:
            self.verweis(teil, f"{pfad}/subsystem")
            self.verweis(teil, f"{pfad}/driver")
            if os.path.isfile(f"{pfad}/idVendor"):
                for name in ("idVendor", "idProduct", "manufacturer", "product", "bcdDevice"):
                    self.datei(teil, f"{pfad}/{name}", nur_lesbar=True)
                if os.path.isfile(f"{pfad}/serial"):
                    self.text(teil, f"{pfad}/serial", self.seriennummer() + "\n")
            system = os.path.basename(os.readlink(f"{pfad}/subsystem")) if os.path.islink(f"{pfad}/subsystem") else ""
            if system == "hid":
                def ohne_seriennummer(daten):
                    zeilen = daten.decode("utf-8", "replace").splitlines()
                    return "".join((f"HID_UNIQ={self.seriennummer()}" if z.startswith("HID_UNIQ=") and z[9:] else z)
                                   + "\n" for z in zeilen).encode()
                self.datei(teil, f"{pfad}/uevent", ersatz=ohne_seriennummer, nur_lesbar=True)
            elif system == "pci":
                for name in PCI_DATEIEN:
                    self.datei(teil, f"{pfad}/{name}", nur_lesbar=True)
            elif system == "nvme":
                for name in ("model", "firmware_rev", "state", "transport"):
                    self.datei(teil, f"{pfad}/{name}", nur_lesbar=True)
            elif system == "scsi":
                for name in ("model", "vendor", "rev", "type"):
                    self.datei(teil, f"{pfad}/{name}", nur_lesbar=True)
            elif system == "i2c":
                self.datei(teil, f"{pfad}/name", nur_lesbar=True)
            pfad = os.path.dirname(pfad)

    def hwmon(self):
        try:
            from cpuinfo import hwmon
            chips = {os.path.basename(c.pfad): c for c in hwmon.scan()}
        except Exception as fehler:     # noqa: the tool must still work with a broken tree
            self.warnungen.append(f"hwmon classification unavailable: {fehler}")
            chips = {}
        for name in sorted(os.listdir("/sys/class/hwmon")) if os.path.isdir("/sys/class/hwmon") else []:
            klasse = f"/sys/class/hwmon/{name}"
            echt = os.path.realpath(klasse)
            chip = chips.get(name)
            teil = KLASSE_TEIL.get(chip.klasse if chip else "", "system")
            zone = re.search(r"/thermal_zone([0-9]+)/", echt + "/")
            if zone:
                teil = self.zonen_teil(f"/sys/class/thermal/thermal_zone{zone[1]}")
            self.nummern["hwmon"][int(name[5:])] = teil
            self.verweis(teil, klasse, ordner_anlegen=False)
            self.dateien(teil, echt, auslassen=("uevent",), modus=True)
            self.verweis(teil, f"{echt}/subsystem")
            if os.path.islink(f"{echt}/device"):
                self.verweis(teil, f"{echt}/device")
                self.geraetekette(teil, os.path.realpath(f"{echt}/device"))

    @staticmethod
    def zonen_teil(zone) -> str:
        try:
            with open(f"{zone}/type") as datei:
                art = datei.read().strip()
        except OSError:
            art = ""
        return "cpu" if re.search(r"(?i)pkg_temp|cpu|core|soc|TCPU|B0D4", art) else (
            "gpu" if re.search(r"(?i)gpu", art) else "system")

    def thermal(self):
        ordner, anzahl = "/sys/class/thermal", {}
        for name in sorted(os.listdir(ordner), key=natuerlich) if os.path.isdir(ordner) else []:
            klasse, echt = f"{ordner}/{name}", os.path.realpath(f"{ordner}/{name}")
            treffer = NUMMERIERT.match(name)
            if not treffer:
                continue
            if treffer[1] == "thermal_zone":
                teil = self.zonen_teil(klasse)
            else:
                art, _ = self.lies(f"{klasse}/type")
                art = (art or b"").decode("utf-8", "replace")
                teil = "cooling" if re.search(r"(?i)fan", art) else "gpu" if re.search(r"(?i)gpu|lcd", art) else "cpu"
                anzahl[art] = anzahl.get(art, 0) + 1
                if anzahl[art] > 4:
                    continue        # one "Processor" device per CPU thread says nothing new
            self.nummern[treffer[1]][int(treffer[2])] = teil
            self.verweis(teil, klasse, ordner_anlegen=False)
            for datei in sorted(os.listdir(echt)):
                if re.fullmatch(r"type|temp|mode|policy|trip_point_[0-9]+_(temp|type|hyst)|cur_state|max_state", datei):
                    self.datei(teil, f"{echt}/{datei}")
            self.verweis(teil, f"{echt}/subsystem")

    def cpu(self):
        basis = "/sys/devices/system/cpu"
        self.dateien("base", basis, namen=("online", "possible", "present", "kernel_max", "offline"))
        self.dateien("cpu", f"{basis}/smt")
        self.dateien("cpu", f"{basis}/intel_pstate")
        self.dateien("cpu", f"{basis}/cpufreq", namen=("boost",))
        for name in sorted(os.listdir(basis)):
            pfad = f"{basis}/{name}"
            if re.fullmatch(r"cpu[0-9]+", name):
                self.dateien("cpu", pfad, namen=("online", "cpu_capacity"))
                for unter in ("topology", "thermal_throttle", "acpi_cppc"):
                    self.dateien("cpu", f"{pfad}/{unter}")
                if os.path.islink(f"{pfad}/cpufreq"):
                    self.verweis("cpu", f"{pfad}/cpufreq")
                else:
                    self.dateien("cpu", f"{pfad}/cpufreq")
        for name in sorted(os.listdir(f"{basis}/cpufreq")) if os.path.isdir(f"{basis}/cpufreq") else []:
            if name.startswith("policy"):
                self.dateien("cpu", f"{basis}/cpufreq/{name}", auslassen=("scaling_setspeed",))
        for name in ("cpu", "cpu_core", "cpu_atom"):
            self.dateien("cpu", f"/sys/devices/{name}", namen=("cpus", "type"))
        for datei in ("/proc/stat",):
            self.datei("cpu", datei)
        ordner = "/sys/class/powercap"
        for name in sorted(os.listdir(ordner)) if os.path.isdir(ordner) else []:
            klasse, echt = f"{ordner}/{name}", os.path.realpath(f"{ordner}/{name}")
            if os.path.islink(klasse):
                self.verweis("cpu", klasse, ordner_anlegen=False)
                self.dateien("cpu", echt, auslassen=("uevent",))

    def basis(self):
        echt = os.path.realpath("/sys/class/dmi/id")
        if os.path.isdir(echt):
            self.verweis("base", "/sys/class/dmi/id", ordner_anlegen=False)
            self.dateien("base", echt, namen=DMI)
        for datei in ("/etc/os-release", "/proc/cpuinfo", "/proc/uptime", "/proc/loadavg", "/proc/version",
                      "/proc/sys/kernel/osrelease", "/proc/sys/kernel/ostype", "/proc/sys/kernel/pid_max"):
            if os.path.islink(datei):       # os-release usually links to ../usr/lib/os-release
                datei_echt = os.path.realpath(datei)
                daten, _ = self.lies(datei_echt)
                if daten is not None:
                    self.text("base", datei, daten.decode("utf-8", "replace"))
            else:
                self.datei("base", datei, nur_lesbar=True)
        self.text("base", "/proc/sys/kernel/random/boot_id", "00000000-0000-4000-8000-000000000001\n", roh=True)
        self.text("base", "/etc/hostname", "host\n", roh=True)
        self.text("base", "/fake/uid", f"{os.getuid()}\n", roh=True)
        self.text("base", "/fake/now", f"{time.time():.3f}\n", roh=True)
        namen = {}
        try:
            import grp
            for gid in sorted(set(os.getgroups()) | {os.getegid()}):
                try:
                    namen[gid] = grp.getgrgid(gid).gr_name
                except KeyError:
                    namen[gid] = str(gid)
        except ImportError:
            pass
        self.text("base", "/fake/groups", "".join(f"{name} {gid} member\n" for gid, name in namen.items()))

    def system(self):
        for datei in ("/proc/meminfo", "/proc/pressure/cpu", "/proc/pressure/memory", "/proc/pressure/io",
                      "/proc/diskstats", "/proc/net/dev", "/proc/swaps"):
            self.datei("system", datei, nur_lesbar=True)
        daten, _ = self.lies("/proc/self/mounts")
        zeilen, platz, bekannt = [], [], set()
        for zeile in (daten or b"").decode("utf-8", "replace").splitlines():
            felder = zeile.split()
            if len(felder) < 2 or not felder[0].startswith("/dev/") or felder[0].startswith("/dev/loop"):
                continue
            zeilen.append(self.unkenntlich(zeile))
            ordner = re.sub(r"\\([0-7]{3})", lambda t: chr(int(t[1], 8)), felder[1])
            if felder[0] in bekannt:
                continue
            bekannt.add(felder[0])
            try:
                fs = os.statvfs(ordner)
            except OSError:
                continue
            frei = fs.f_bavail * fs.f_frsize
            platz.append(f"{self.unkenntlich(ordner)} {(fs.f_blocks - fs.f_bfree) * fs.f_frsize + frei} {frei}")
        self.text("system", "/proc/self/mounts", "".join(z + "\n" for z in zeilen), roh=True)
        self.text("base", "/fake/statvfs", "".join(z + "\n" for z in platz), roh=True)

        for name in sorted(os.listdir("/sys/block")) if os.path.isdir("/sys/block") else []:
            klasse = f"/sys/block/{name}"
            if not os.path.exists(f"{klasse}/device"):
                continue
            echt = os.path.realpath(klasse)
            self.verweis("system", klasse, ordner_anlegen=False)
            self.dateien("system", echt, namen=("size", "removable", "stat", "ro"))
            self.dateien("system", f"{echt}/queue", namen=("rotational", "logical_block_size"))
            self.verweis("system", f"{echt}/device")
            self.verweis("system", f"{echt}/subsystem")
            self.geraetekette("system", os.path.realpath(f"{echt}/device"))

        nummer = 0
        for name in sorted(os.listdir("/sys/class/net")) if os.path.isdir("/sys/class/net") else []:
            klasse = f"/sys/class/net/{name}"
            if not os.path.exists(f"{klasse}/device"):
                continue
            if re.search(r"[0-9a-f]{12}", name):
                self.warnungen.append(f"network interface {name} skipped: its name contains a hardware address")
                continue
            echt = os.path.realpath(klasse)
            self.verweis("system", klasse, ordner_anlegen=False)
            self.dateien("system", echt, namen=("operstate", "speed", "address", "mtu", "type", "carrier", "duplex",
                                               "uevent"))
            self.dateien("system", f"{echt}/statistics",
                         namen=("rx_bytes", "tx_bytes", "rx_packets", "tx_packets", "rx_errors", "tx_errors",
                                "rx_dropped", "tx_dropped"))
            if os.path.isdir(f"{echt}/wireless"):
                self.ordner("system", f"{echt}/wireless")
            self.verweis("system", f"{echt}/device")
            self.verweis("system", f"{echt}/subsystem")
            self.geraetekette("system", os.path.realpath(f"{echt}/device"))
            try:
                from cpuinfo import host
                adresse = host.netz_adresse(name)
            except Exception:       # noqa: optional
                adresse = None
            if adresse:
                nummer += 1
                self.text("base", f"/fake/addr/{name}", f"192.0.2.{nummer}\n", roh=True)

    def gpu(self, mit_nvml=True):
        ordner = "/sys/class/drm"
        for name in sorted(os.listdir(ordner)) if os.path.isdir(ordner) else []:
            klasse = f"{ordner}/{name}"
            if not re.fullmatch(r"card[0-9]+|renderD[0-9]+", name) or not os.path.islink(klasse):
                continue
            echt = os.path.realpath(klasse)
            self.verweis("gpu", klasse, ordner_anlegen=False)
            self.dateien("gpu", echt, namen=("dev",))
            self.verweis("gpu", f"{echt}/device")
            self.verweis("gpu", f"{echt}/subsystem")
            if os.path.exists(f"{echt}/device"):
                geraet = os.path.realpath(f"{echt}/device")
                self.datei("gpu", f"{geraet}/uevent", nur_lesbar=True)
                self.geraetekette("gpu", geraet)
        self.datei("gpu", "/proc/driver/nvidia/version", nur_lesbar=True)
        return self.nvml() if mit_nvml else None

    def nvml(self):
        """What the NVIDIA library says, in the format of cpuinfo/gpu/nvml_fake.py; None without a card."""
        try:
            from cpuinfo.gpu.basis import finde_gpus
            gpus = finde_gpus()
        except Exception as fehler:     # noqa: optional
            self.warnungen.append(f"NVML not read: {fehler}")
            return None
        if not gpus:
            return None
        karten = []
        for g in gpus:
            karte = {"name": g.name}

            def setze(schluessel, wert, karte=karte):
                if wert is not None and not (isinstance(wert, (list, tuple)) and None in wert):
                    karte[schluessel] = list(wert) if isinstance(wert, tuple) else wert
            setze("bdf", g.id)
            setze("clock", (g.takt, g.vram_takt))
            setze("clock_max", (g.takt_max, g.vram_takt_max))
            setze("temp", g.temp)
            setze("temp_threshold", g.heiss)
            setze("util", (g.auslastung, g.speicher_last))
            setze("memory", (g.vram, g.vram_gesamt) if g.vram_gesamt else None)
            setze("power_mw", None if g.watt is None else round(g.watt * 1000))
            setze("power_limit_mw", None if g.watt_grenze is None else round(g.watt_grenze * 1000))
            setze("power_range_mw", None if not g.watt_bereich else [w * 1000 for w in g.watt_bereich])
            setze("power_default_mw", g.watt_standard * 1000 if g.watt_standard else None)
            setze("pstate", g.stufe)
            setze("fan_pct", g.luefter)
            setze("fan_rpm", g.drehzahl)
            setze("pcie", g.pcie)
            setze("pcie_max", g.pcie_max)
            if g.pcie_genau and g._pcie_stand:
                karte["pcie_fields"] = {"197": g._pcie_stand[0], "198": g._pcie_stand[1], "94": g._pcie_stand[2]}
            karte["pcie_throughput"] = [0, 0]
            setze("encoder", g.encoder)
            setze("decoder", g.decoder)
            karte["throttle"] = 0
            energie = g.energie()
            setze("energy_mj", None if energie is None else round(energie * 1000))
            karte["processes"] = [{"pid": pid, "vram": vram, "type": art or "G", "util": round(prozent)}
                                  for pid, (prozent, vram, art) in sorted(g.prozesse.items())]
            karten.append(karte)
        ergebnis = {"gpus": karten}
        if gpus[0].treiber_version:
            ergebnis["driver"] = gpus[0].treiber_version
        if gpus[0].cuda:
            gross, _, klein = gpus[0].cuda.partition(".")
            ergebnis["cuda"] = int(gross) * 1000 + int(klein or 0) * 10
        return ergebnis

    # ------------------------------------------------------------ processes

    def prozesse(self):
        eigene_uid = os.getuid()
        uids = {}
        for name in sorted((n for n in os.listdir("/proc") if n.isdecimal()), key=int):
            pfad, pid = f"/proc/{name}", int(name)
            stat, _ = self.lies(f"{pfad}/stat")
            status, _ = self.lies(f"{pfad}/status")
            if not stat or not status or b")" not in stat:
                continue        # gone in the meantime
            try:
                uid = int(next(z for z in status.split(b"\n") if z.startswith(b"Uid:")).split()[1])
            except (StopIteration, IndexError, ValueError):
                continue
            comm = stat[stat.index(b"(") + 1:stat.rindex(b")")].decode("utf-8", "replace")
            rest = stat[stat.rindex(b")"):].decode("ascii", "replace")
            kernel = bool(int(rest.split()[7]) & 0x00200000)
            anonym = uid == eigene_uid and comm not in BEKANNTE_PROGRAMME and not kernel
            if pid == os.getpid():
                comm, anonym = "python3", False
            if anonym:
                comm = "app"
            self.pids.append(pid)
            uids[uid] = None
            self.text("procs", f"{pfad}/stat", f"{pid} ({comm}{rest}", roh=True)
            self.text("procs", f"{pfad}/comm", comm + "\n", roh=True)
            self.datei("procs", f"{pfad}/statm", nur_lesbar=True)
            zeilen = status.decode("utf-8", "replace").splitlines()
            zeilen = [f"Name:\t{comm}" if z.startswith("Name:") else z for z in zeilen
                      if not z.startswith(("Cpus_allowed", "Mems_allowed", "Sig", "Shd", "Cap", "Seccomp", "Speculation",
                                           "NoNewPrivs", "untag_mask", "THP_enabled", "x86_", "Kthread", "CoreDumping",
                                           "NStgid", "NSpid", "NSpgid", "NSsid", "FDSize", "TracerPid", "Ngid"))]
            self.text("procs", f"{pfad}/status", "".join(z + "\n" for z in zeilen))
            befehl, _ = self.lies(f"{pfad}/cmdline")
            teile = (befehl or b"").rstrip(b"\0").split(b"\0")
            if kernel or not teile or not teile[0]:
                neu = b""
            elif anonym:
                neu = b"/usr/bin/app\0"
            elif comm == "llama-server":
                neu = b"\0".join((b"/usr/local/bin/llama-server", b"--model", b"/models/example-model-q4.gguf",
                                  b"--alias", b"example", b"--port", b"8080")) + b"\0"
            else:
                erstes = teile[0].decode("utf-8", "replace").split(" ")[0]
                if not erstes.startswith(("/usr/", "/bin/", "/sbin/", "/lib", "/opt/", "/snap/")):
                    erstes = os.path.basename(erstes) or comm
                neu = self.unkenntlich(erstes).encode() + b"\0"
            self.dazu("procs", "x", f"{pfad}/cmdline", neu.hex())
            if comm == "llama-server" and uid == eigene_uid:
                self.text("base", "/fake/llm/8080.http", LLM_ANTWORT, roh=True)
            self.datei("procs", f"{pfad}/io", nur_lesbar=True)
            self.datei("procs", f"{pfad}/cgroup", nur_lesbar=True,
                       ersatz=lambda daten: re.sub(rb"app-[^/\n]*\.(scope|service)", rb"app-example.\1", daten))
            if uid == eigene_uid and not kernel:
                try:
                    tids = sorted(int(t) for t in os.listdir(f"{pfad}/task") if t.isdecimal())
                except OSError:
                    tids = []
                if 1 < len(tids) <= 12:
                    for tid in tids:
                        roh, _ = self.lies(f"{pfad}/task/{tid}/stat")
                        if roh and b")" in roh:
                            ende = roh[roh.rindex(b")"):].decode("ascii", "replace")
                            self.text("procs", f"{pfad}/task/{tid}/stat", f"{tid} ({comm}{ende}", roh=True)
        namen = []
        for uid in sorted(uids):
            name = str(uid)
            try:
                import pwd
                name = pwd.getpwuid(uid).pw_name
            except (ImportError, KeyError):
                pass
            namen.append(f"{uid} {'user' if uid == eigene_uid else name}")
        self.text("base", "/fake/passwd", "".join(z + "\n" for z in namen), roh=True)

    # ------------------------------------------------------------ output

    def umnummern(self):
        """{kind: {old: new}} with the numbers of every concern packed into its range."""
        plan = {}
        for art, zuordnung in self.nummern.items():
            plan[art], zaehler = {}, dict(ANFANG)
            for alt in sorted(zuordnung):
                teil = zuordnung[alt]
                neu = zaehler[teil]
                zaehler[teil] += 1
                if neu >= ANFANG[teil] + 10:
                    self.warnungen.append(f"{art}{alt} dropped: more than ten in '{teil}'")
                    plan[art][alt] = None
                else:
                    plan[art][alt] = neu
        return plan

    def schreibe(self, ziel):
        plan = self.umnummern()

        def neu(pfad):
            """The path with renumbered components; None when one of them was dropped."""
            teile = []
            for teil in pfad.split("/"):
                treffer = NUMMERIERT.match(teil)
                if treffer:
                    nummer = plan[treffer[1]].get(int(treffer[2]), int(treffer[2]))
                    if nummer is None:
                        return None
                    teil = f"{treffer[1]}{nummer}"
                teile.append(teil)
            return "/".join(teile)

        os.makedirs(ziel, exist_ok=True)
        ordner_da = set()
        for teil in TEILE:
            zeilen = []
            for art, pfad, wert in self.eintraege[teil]:
                pfad = neu(pfad)
                if pfad is None:
                    continue
                if art == "d":
                    if pfad not in ordner_da:
                        ordner_da.add(pfad)
                        zeilen.append((pfad, 0, f"d {pfad}"))
                elif art == "l":
                    wohin = neu(wert)
                    if wohin is not None:
                        zeilen.append((pfad, 1, f"l {pfad} -> {wohin}"))
                elif art == "m":
                    zeilen.append((pfad, 2, f"m {pfad} {wert}"))
                elif art == "e":
                    zeilen.append((pfad, 3, f"e {pfad} {wert[0]} {wert[1]}"))
                else:
                    zeilen.append((pfad, 1, f"{art} {pfad} = {wert}" if wert else f"{art} {pfad} ="))
            if not zeilen:
                continue
            zeilen.sort(key=lambda z: (natuerlich(z[0]), z[1]))
            with open(os.path.join(ziel, f"{teil}.tree"), "w", encoding="utf-8", newline="\n") as datei:
                datei.write(WASSERZEICHEN)
                datei.write("".join(zeile + "\n" for _, _, zeile in zeilen))
        if self.pids:
            with open(os.path.join(ziel, "pids.txt"), "w", encoding="utf-8", newline="\n") as datei:
                datei.write("".join(f"{pid}\n" for pid in self.pids))


def natuerlich(pfad):
    return [int(teil) if teil.isdecimal() else teil for teil in re.split(r"([0-9]+)", pfad)]


def main(argumente=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--out", required=True, metavar="DIR", help="directory for the manifests (created)")
    parser.add_argument("--no-procs", action="store_true", help="leave the process list out")
    parser.add_argument("--no-gpu", action="store_true", help="do not ask the NVIDIA library")
    optionen = parser.parse_args(argumente)
    if not sys.platform.startswith("linux"):
        print("snapshot_tree: Linux only", file=sys.stderr)
        return 2
    aufnahme = Aufnahme()
    aufnahme.basis()
    aufnahme.cpu()
    aufnahme.thermal()
    aufnahme.hwmon()
    nvml = aufnahme.gpu(not optionen.no_gpu)
    aufnahme.system()
    if not optionen.no_procs:
        aufnahme.prozesse()
    aufnahme.schreibe(optionen.out)
    if nvml:
        bekannt = set(aufnahme.pids)
        for karte in nvml["gpus"]:
            karte["processes"] = [p for p in karte["processes"] if p["pid"] in bekannt or optionen.no_procs]
        with open(os.path.join(optionen.out, "nvml.json"), "w", encoding="utf-8", newline="\n") as datei:
            json.dump(nvml, datei, indent=1, sort_keys=True)
            datei.write("\n")
    for warnung in aufnahme.warnungen:
        print(f"snapshot_tree: {warnung}", file=sys.stderr)
    print(f"snapshot_tree: wrote {', '.join(sorted(os.listdir(optionen.out)))} to {optionen.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
