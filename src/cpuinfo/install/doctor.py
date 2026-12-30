"""--doctor: a report to paste into a bug report. English in every language, without names and serial numbers."""
# i18n: done

from __future__ import annotations

import glob
import hashlib
import importlib.util
import json
import locale
import os
import platform
import re
import shutil
import stat
import sys

from .. import _version, config, cpu_temp, cpu_topo, dienstctl, host, i18n, paths
from ..cooling import konflikt, status
from ..sysfs import lies, lies_roh
from . import deps, distro, gemein, setup

HEIM = "\x7e"               # how the home directory is shown


# ---------------------------------------------------------------- nothing personal

def _anonym(text) -> str:
    """Home directory, user name, host name, serial numbers and MAC addresses are taken out."""
    heim = paths.heim()
    if len(heim) > 1:
        text = text.replace(heim, HEIM)
    if paths.ROOT:
        text = text.replace(paths.ROOT, "")
    text = re.sub(r"(/home/|/Users/)[^/\s'\":,;]+", r"\1<user>", text)
    text = re.sub(r"(?i)(?<![0-9a-f:])[0-9a-f]{2}(:[0-9a-f]{2}){5}(?![0-9a-f:])", "<mac>", text)
    text = re.sub(r"(@usb-[0-9a-f]{4}:[0-9a-f]{4})#[0-9a-f]{8}", r"\1#<serial>", text)
    namen = {host.nutzername(host.uid()): "<user>"}
    for name in ((lies(f"{paths.ETC}/hostname") or ""), platform.node()):
        namen[name.strip()] = namen[name.strip().partition(".")[0]] = "<host>"
    for name, ersatz in namen.items():
        # Ordinary words are user names too ("max"): short of a path, an address or a quotation they stay.
        if name and name not in ("root", "localhost") and not name.isdecimal():
            text = re.sub(rf"(?<=[/@'\"]){re.escape(name)}(?![\w-])", ersatz, text)
    return text


# ---------------------------------------------------------------- the sections: each returns lines

def _programm() -> list:
    ort = gemein.archiv() or os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
    manifest = gemein.lies_manifest()
    system = distro.erkenne()
    zeilen = [f"cpuinfo {_version.__version__} ({_version.BUILD_DATE or '-'}, {_version.COMMIT or '-'}), runs from {ort}",
              f"python {platform.python_version()} ({sys.executable})",
              f"system: {system.name or 'unknown'} (id {system.id or '?'}), init {system.init}, packages "
              f"{system.paket or 'unknown'}{', read-only image' if system.fest else ''}",
              f"kernel: {lies(f'{paths.PROC}/sys/kernel/osrelease') or platform.release()} {platform.machine()}",
              f"container: {'yes' if gemein.container() else 'no'}, environment: {cpu_topo.umgebung() or 'real hardware'}",
              f"locale: {locale.getpreferredencoding(False)}, LANG={os.environ.get('LANG', '')}, "
              f"TERM={os.environ.get('TERM', '')}",
              f"curses: {'importable' if importlib.util.find_spec('_curses') else 'MISSING'}"]
    if manifest["version"]:
        zeilen.append(f"installed: {manifest['version']}, previous {manifest['previous'] or 'none'}, launcher "
                      f"{gemein.starter() or 'MISSING'}, python {manifest['python']}")
        if manifest["legacy_script"]:
            zeilen.append(f"replaced script: {manifest['legacy_script']}")
    else:
        zeilen.append("installed: no")
    zeilen.append(f"updates from: https://github.com/{_version.REPO}/releases (not contacted)")
    return zeilen


def _befehle() -> list:
    zeilen = []
    starter = gemein.starter()
    for name in sorted({gemein.NAME, os.path.basename(starter or gemein.NAME)}):
        erster = shutil.which(name)
        if erster is None:
            zeilen.append(f"{name}: not in PATH")
        else:
            unser = gemein.ist_starter(erster)
            zeilen.append(f"{name}: {erster} ({'this program' if unser else 'FOREIGN program or old script'})")
    return zeilen


def _cpu() -> list:
    from ..power import Strom
    name, hersteller, familie = cpu_topo.kennung()
    ct = cpu_temp.finde(cpu_topo.lies_topologie(), name, familie, config.laden())
    wert = ct.schnell_temp()
    zeilen = [f"{name} ({hersteller}, family {familie})",
              f"temperature: {'none' if wert is None else f'{wert:.0f} C'}, source {ct.quelle or cpu_temp.grund()}, "
              f"{'reliable' if ct.verlaesslich else 'NOT reliable'}, warm {ct.warm}, critical {ct.kritisch}"
              f"{' (estimated)' if ct.kritisch_geraten else ''}"]
    strom = Strom()
    lesbar = "readable" if strom.lesbar() else "not readable (cpuinfo --setup)" if strom.zaehler else "none"
    zeilen.append(f"power: source {strom.quelle or 'none'}, {lesbar}")
    return zeilen


def _nvml_da() -> bool:
    """The library is looked for as a file; it is not loaded here."""
    muster = ("lib*/libnvidia-ml.so*", "lib*/*/libnvidia-ml.so*", "lib/wsl/lib/libnvidia-ml.so*")
    return any(glob.glob(f"{paths.USR}/{m}") for m in muster)


def _gpus() -> list:
    from ..gpu import basis, drm
    zeilen = []
    for karte in drm.finde_karten():
        zeile = f"{karte.name} [{karte.vid}:{karte.did}] {karte.id}, {karte.art}, driver {karte.treiber or 'NONE'}"
        if karte.geraet and not drm.ist_wach(karte.geraet):
            zeile += ", asleep"
        if karte.treiber == "nvidia" and not _nvml_da():
            zeile += ", nvml_missing (libnvidia-ml.so was not found in the usual directories)"
        zeilen.append(zeile)
    if not zeilen and basis._ist_wsl():     # no PCI device there; the program asks the library of the Windows driver
        zeilen.append(f"through the Windows driver (WSL), NVIDIA library: {'found' if _nvml_da() else 'missing'}")
    return zeilen or ["none"]


def _rechte(pfad) -> str:
    try:
        zustand = os.stat(pfad)
    except OSError:
        return "missing"
    uid = zustand.st_uid
    besitzer = "root" if uid == 0 else "you" if uid == host.uid() else "another user"
    gruppe = next((name for name, gid in host.gruppen()[1].items() if gid == zustand.st_gid), str(zustand.st_gid))
    if gruppe not in ("root", status.GRUPPE, "plugdev"):
        gruppe = "other"
    return f"{besitzer}:{gruppe} {stat.S_IMODE(zustand.st_mode):04o}"


def _kuehlung() -> list:
    cfg = config.laden()
    zeilen = []
    for geraet in setup.suche(cfg).geraete:
        zeilen.append(f"{geraet.name} {geraet.id} ({geraet.klasse}, {geraet.backend}, driver {geraet.treiber or '-'}): "
                      f"{geraet.anzeige()}, {geraet.zeile.art}, {geraet.erprobt}, "
                      f"{'controllable' if geraet.regelbar else 'monitoring only'}"
                      f"{', notes ' + ' '.join(geraet.hinweise) if geraet.hinweise else ''}")
        if geraet.lcd:
            zeilen.append(f"  display {geraet.lcd[0]}x{geraet.lcd[1]}")
        for kanal in geraet.kanaele:
            einst = config.kanal(cfg, geraet.id, kanal.id)
            werte = [f"  {kanal.id}: role {kanal.rolle}{'' if kanal.rolle_sicher else ' (not confirmed)'}",
                     f"mode {einst['mode']}", f"tach fan{kanal.tach} {'-' if kanal.rpm is None else kanal.rpm} RPM"]
            if kanal.hat_pwm:
                werte.append(f"pwm{kanal.nr} {_rechte(f'{geraet.pfad}/pwm{kanal.nr}')}")
                schalter = f"{geraet.pfad}/pwm{kanal.nr}_enable"
                if os.path.exists(schalter):
                    werte.append(f"enable {'-' if kanal.enable is None else kanal.enable} {_rechte(schalter)}")
                werte.append("writable" if kanal.schreibbar else "not writable")
            grund = geraet.sperre(kanal) if geraet.backend == "hwmon" else ""
            if grund:
                werte.append(f"blocked: {grund}")
            zeilen.append(", ".join(werte))
    zeilen = zeilen or ["no cooling device"]
    fremde = konflikt.fremde()
    zeilen.append("other fan control: " + (", ".join(f"{name} (pid {pid}) is RUNNING" for pid, name in fremde) or "none"))
    if setup.nct6687_nur_lesbar():
        zeilen.append("NCT6687 handled by the in-kernel nct6683 driver: its fans can be read but not controlled; "
                      "the out-of-tree driver nct6687d can control them, but gets the chip only while nct6683 is not loaded")
    return zeilen


def _luefterzustand() -> list:
    offen = gemein.offene_kanaele()
    pid = dienstctl.dienst_pid()
    zeile = "recorded in fan-state.json: " + (", ".join(offen) or "nothing")
    if offen and pid is None:
        zeile += "  LEFTOVER of an earlier run, run: cpuinfo --restore-fans"
    return [zeile, f"service lock: {'held by a running service' if pid is not None else 'free'}"]


def _setup() -> list:
    eigene, namen = host.gruppen()
    gid = namen.get(status.GRUPPE)
    zeilen = [f"group {status.GRUPPE}: " + ("does not exist" if gid is None else "exists, this process is "
                                            + ("a member" if gid in eigene else "not a member"))]
    datei = paths.ROOT + setup.REGELN
    if os.path.exists(datei):
        inhalt = lies_roh(datei)
        zeilen.append(f"{setup.REGELN}: present, sha256 {hashlib.sha256(inhalt).hexdigest()[:16]}")
        for zeile in inhalt.decode("utf-8", "replace").splitlines():
            treffer = re.search(r'ATTR\{name\}=="([^"]+)".*; for f in ([^;]+);', zeile)
            if treffer:
                zeilen.append(f"  covers {treffer[1]}: {treffer[2]}")
            elif "powercap" in zeile:
                zeilen.append("  covers the CPU power counters")
            elif 'SUBSYSTEM=="hidraw"' in zeile or 'SUBSYSTEM=="usb"' in zeile:
                zeilen.append("  covers USB device " + ":".join(re.findall(r'id(?:Vendor|Product)\}=="([0-9a-f]{4})"',
                                                                            zeile)))
    else:
        zeilen.append(f"{setup.REGELN}: missing")
    for alt in setup.ALTE_REGELN:
        if os.path.exists(paths.ROOT + alt):
            zeilen.append(f"{alt}: legacy rules (working)")
    module = [z for z in (lies(paths.ROOT + setup.MODULE) or "").split("\n") if z and not z.startswith("#")]
    zeilen.append(f"{setup.MODULE}: {' '.join(module) or 'missing'}")
    cfg = config.laden()
    entwurf = setup.plan(cfg, setup.suche(cfg), setup._strom(), distro.erkenne())
    texte = setup.freischaltbar(entwurf)
    zeilen.append("cpuinfo --setup would unlock: " + ("; ".join(texte) or "nothing more"))
    return zeilen


def _pakete() -> list:
    gefunden = deps.stand()
    zeilen = [f"{'Pillow' if name == 'PIL' else name}: {gefunden[name][0]} {gefunden[name][1]} {gefunden[name][2]}".strip()
              for name in ("liquidctl", "PIL")]
    venv = gefunden["venv"]
    return zeilen + [f"private venv: {venv}" + (" (deps_stale: run cpuinfo --install-deps)" if venv == "stale" else "")]


def _dienst() -> list:
    zustand = dienstctl.zustand()
    art = "legacy unit: run cpuinfo --install to update the service" if zustand["alt"] else {
        "systemd": "2.x systemd unit", "supervised": "supervised (no systemd user manager)"}.get(zustand["art"], "none")
    lage = "running" if zustand["aktiv"] else "FAILED" if zustand["fehlgeschlagen"] else "not running"
    zeilen = [f"service: {art}, {lage}"]
    if not zustand["aktiv"] and config.dienst_noetig(config.laden()):
        zeilen.append("  the settings need it, start it with: cpuinfo --service-ctl start")
    meldung = status.lies()
    if meldung is None:
        return zeilen + ["last status: none"]
    zeilen.append(f"last status: {meldung.get('state')}")
    for geraet, werte in meldung["devices"].items():
        zeilen.append(f"  {geraet}: " + json.dumps({k: werte.get(k) for k in ("channels", "lcd") if werte.get(k)}))
    return zeilen


def _einstellungen() -> list:
    cfg = config.laden()
    zeilen = [f"settings: {cfg.herkunft}{', read-only: ' + cfg.nur_lesen if cfg.nur_lesen else ''}"]
    return zeilen + [f"  managed: {geraet} {kanal}" for geraet, kanal in config.verwaltet(cfg)]


TEILE = (("Program", _programm), ("Commands", _befehle), ("Settings", _einstellungen), ("CPU", _cpu), ("GPU", _gpus),
         ("Cooling", _kuehlung), ("Fan state", _luefterzustand), ("Setup", _setup), ("Service", _dienst),
         ("Optional packages", _pakete))


def bericht() -> str:
    """The whole report. A part that fails says so and does not stop the others."""
    sprache = i18n.SPRACHE
    i18n.setze_sprache("en")
    try:
        absaetze = []
        for titel, funktion in TEILE:
            try:
                zeilen = funktion()
            except Exception as problem:        # noqa: this command exists for machines on which something is broken
                zeilen = [f"ERROR {type(problem).__name__}: {problem}"]
            absaetze.append("\n".join([f"== {titel} =="] + zeilen))
        return _anonym("\n\n".join(absaetze)) + "\n"
    finally:
        i18n.setze_sprache(sprache)


def doctor(opt=None) -> int:
    """--doctor"""
    gemein.zeige(bericht().rstrip("\n"))
    return 0
