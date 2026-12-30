#!/usr/bin/env python3
"""Performance measurements. They are compared with the limits in tools/perf_targets.json.

    python3 tools/perf.py micro                         list the targets
    python3 tools/perf.py micro TARGET [--root FIXTURE] [--calls 1000] [TARGET OPTIONS ...]
    python3 tools/perf.py tui [--seconds 30] [--size 180x50] [--root FIXTURE] [--unfocused] [--no-pcie] [--no-strace]
                                [--profile]
    python3 tools/perf.py startup [--runs 10]
    python3 tools/perf.py service-offline [--seconds 60] [--lcd cpu|off] [--fast]
    python3 tools/perf.py passive PID [--seconds 300]

micro            times one function in this process, on the live machine (read-only) or on a fixture (--root takes
                 the name of a machine in tests/fixtures or the path of a tree that is built already)
tui              the live view in a terminal of its own, with private settings; --profile shows instead of all this
                 which functions need the CPU time (cProfile makes Python code look dearer than it is)
startup          medians for --version, --help, --once and the first frame
service-offline  the service on a fixture with a Kraken 2023. The display is driven by the installed liquidctl, whose
                 USB connection is replaced: nothing reaches a device, and the cost of the transfers is not included
passive          only reads /proc/PID of a process that runs already

All modes but micro run a precompiled copy of src/ through a launcher, as --install would set it up. Exit code: 0
within the limits, 1 above one of them ("fail"), 2 wrong usage. --json prints the result as one JSON object.

Micro targets live in tools/perf_micro/<area>.py. Such a module has

    ZIELE = {"name": bereite}        # bereite(optionen: list of str) -> function without arguments

bereite() runs after the root is set, does everything that is not to be timed and may raise
SystemExit with a text when the machine has nothing to measure."""

from __future__ import annotations

import glob
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MICRO = os.path.join(REPO, "tools", "perf_micro")
GRENZEN = os.path.join(REPO, "tools", "perf_targets.json")
PROFIL, DIENST = (os.path.join(REPO, "tools", name) for name in ("perf_profil.py", "perf_dienst.py"))
RUNDEN = 20         # the calls are timed in this many batches; the median batch is the result


def lade_ziele() -> dict:
    """{target: (module file, bereite)} of every module in tools/perf_micro."""
    ziele = {}
    for datei in sorted(glob.glob(os.path.join(MICRO, "*.py"))):
        name = os.path.basename(datei)[:-3]
        if name.startswith("_"):
            continue
        bauplan = importlib.util.spec_from_file_location(f"perf_micro_{name}", datei)
        modul = importlib.util.module_from_spec(bauplan)
        bauplan.loader.exec_module(modul)
        for ziel, bereite in getattr(modul, "ZIELE", {}).items():
            if ziel in ziele:
                raise SystemExit(f"perf: target '{ziel}' is defined in {ziele[ziel][0]} and in {datei}")
            ziele[ziel] = (datei, bereite)
    return ziele


def nimm(optionen: list, name: str, vorgabe=None):
    """Removes '--name VALUE' from the list and returns VALUE."""
    if name not in optionen:
        return vorgabe
    stelle = optionen.index(name)
    if stelle + 1 >= len(optionen):
        raise SystemExit(f"perf: {name} needs a value")
    wert = optionen[stelle + 1]
    del optionen[stelle:stelle + 2]
    return wert


def nimm_zahl(optionen: list, name: str, vorgabe: int) -> int:
    try:
        wert = int(nimm(optionen, name, vorgabe))
    except ValueError:
        wert = 0
    if wert < 1:
        raise SystemExit(f"perf: {name} needs a number above 0")
    return wert


def schalter(optionen: list, name: str) -> bool:
    """Removes '--name' from the list; True when it was there."""
    if name not in optionen:
        return False
    optionen.remove(name)
    return True


def keine_weiteren(optionen: list) -> None:
    if optionen:
        raise SystemExit(f"perf: unknown option {optionen[0]}. Try: python3 tools/perf.py --help")


# ---------------------------------------------------------------- limits

def urteile(werte: dict) -> list:
    """Compares {name: value} with perf_targets.json; names without a limit and values of None are left out."""
    with open(GRENZEN, encoding="utf-8") as datei:
        grenzen = json.load(datei)["metrics"]
    zeilen = []
    for name, wert in werte.items():
        grenze = grenzen.get(name)
        if grenze is None or wert is None:
            continue
        stand = "ok" if wert <= grenze["target"] else "above target" if wert <= grenze["fail"] else "fail"
        zeilen.append({"metric": name, "value": round(wert, 4), "target": grenze["target"], "fail": grenze["fail"],
                       "unit": grenze["unit"], "result": stand})
    return zeilen


def zeige_urteil(zeilen: list) -> int:
    for z in zeilen:
        print(f"  {z['result']:12} {z['metric']} = {z['value']:g} {z['unit']} (target {z['target']:g}, "
              f"fail above {z['fail']:g})")
    return int(any(z["result"] == "fail" for z in zeilen))


def fertig(modus: str, bedingungen: dict, messung: dict, werte: dict, als_json: bool) -> int:
    pruefung = urteile(werte)
    ergebnis = {"mode": modus, "conditions": {**umstaende(), **bedingungen}, "measured": messung, "checks": pruefung}
    if als_json:
        print(json.dumps(ergebnis))
        return int(any(z["result"] == "fail" for z in pruefung))
    print(json.dumps({name: ergebnis[name] for name in ("mode", "conditions", "measured")}, indent=1))
    return zeige_urteil(pruefung)


def umstaende() -> dict:
    """What the figures depend on; no names of the computer or its user."""
    modell = "?"
    try:
        with open("/proc/cpuinfo", encoding="utf-8", errors="replace") as datei:
            modell = next((z.partition(":")[2].strip() for z in datei if z.startswith("model name")), "?")
        anzahl = sum(name.isdecimal() for name in os.listdir("/proc"))
        last = os.getloadavg()[0]
    except OSError:
        anzahl = last = None
    return {"cpu": modell, "cpus": os.cpu_count(), "python": sys.version.split()[0], "kernel": os.uname().release,
            "processes": anzahl, "load_average": last and round(last, 2)}


# ---------------------------------------------------------------- one process, seen from outside

def rechenzeit(pid: int) -> float:
    """Seconds on a CPU of all threads so far. /proc/PID/schedstat alone covers only the first thread."""
    summe = 0
    for name in os.listdir(f"/proc/{pid}/task"):
        try:
            with open(f"/proc/{pid}/task/{name}/schedstat", encoding="ascii") as datei:
                summe += int(datei.read().split()[0])
        except OSError:
            pass                    # this thread has just ended
    return summe / 1e9


def speicher(pid: int) -> dict:
    """Resident memory now and at its peak, and the part of it that no other process shares, in MiB."""
    felder = {}
    with open(f"/proc/{pid}/status", encoding="ascii", errors="replace") as datei:
        for zeile in datei:
            name, _, rest = zeile.partition(":")
            if name in ("VmRSS", "VmHWM", "RssAnon"):
                felder[name] = int(rest.split()[0]) / 1024
    return {"rss_mb": round(felder["VmRSS"], 1), "peak_mb": round(felder["VmHWM"], 1),
            "anon_mb": round(felder["RssAnon"], 1)}


def beobachte(pid: int, sekunden: float, warte) -> dict:
    """CPU share and memory of a process over that time. warte(seconds) must return after that time."""
    zeit, cpu = time.monotonic(), rechenzeit(pid)
    warte(sekunden)
    dauer, cpu = time.monotonic() - zeit, rechenzeit(pid) - cpu
    return {"seconds": round(dauer, 2), "cpu_ms": round(cpu * 1000, 2), "cpu_percent": round(100 * cpu / dauer, 4),
            **speicher(pid)}


# ---------------------------------------------------------------- an installed copy

class Kopie:
    """src/ as --install leaves it: unpacked, precompiled and started by a small shell script."""

    def __enter__(self):
        import compileall
        self.ordner = tempfile.mkdtemp(prefix="cpuinfo-perf-")
        self.programm = os.path.join(self.ordner, "programm")
        shutil.copytree(os.path.join(REPO, "src"), self.programm, ignore=shutil.ignore_patterns("__pycache__"))
        compileall.compile_dir(self.programm, quiet=2)
        self.starter = os.path.join(self.ordner, "cpuinfo")
        with open(self.starter, "w", encoding="utf-8") as datei:
            datei.write(f'#!/bin/sh\npy="{sys.executable}"\n[ -x "$py" ] || py=python3\n'
                        f'exec "$py" "{self.programm}" "$@"\n')
        os.chmod(self.starter, 0o755)
        return self

    def __exit__(self, *_fehler):
        shutil.rmtree(self.ordner, ignore_errors=True)

    def pfad(self, *teile) -> str:
        ziel = os.path.join(self.ordner, *teile)
        os.makedirs(os.path.dirname(ziel), exist_ok=True)
        return ziel

    def tui(self, breite=180, hoehe=50, umgebung=None, befehl=(), **weiteres):
        from tests.tui import Tui
        return Tui(breite, hoehe, umgebung={"PYTHONPATH": None, "CPUINFO_ROOT": None, **(umgebung or {})},
                   befehl=[*befehl, self.starter], **weiteres)


# ---------------------------------------------------------------- the live view

EINSCHWINGEN = 6.0      # seconds after the start that are not measured: first scans, first slow readings
FOKUS_WEG = "\x1b[O"
SYSTEMAUFRUF = re.compile(r"^(?:\d+ +)?(\d+\.\d+) ([a-z_0-9]+)\(")


def zaehle_aufrufe(datei: str, ab: float, bis: float) -> dict:
    """{system call: number} between two times (seconds since the epoch) in the output of strace -f -ttt."""
    anzahl = {}
    with open(datei, encoding="utf-8", errors="replace") as quelle:
        for zeile in quelle:
            treffer = SYSTEMAUFRUF.match(zeile)
            if treffer and ab <= float(treffer[1]) < bis:
                anzahl[treffer[2]] = anzahl.get(treffer[2], 0) + 1
    return anzahl


def zeige_profil(kopie, breite, hoehe, umgebung, sekunden, ohne_fokus) -> int:
    import pstats
    from tests.tui import Tui
    datei = kopie.pfad("profil")
    umgebung = {"CPUINFO_ROOT": None, **umgebung, "PYTHONPATH": kopie.programm}
    with Tui(breite, hoehe, umgebung=umgebung, befehl=[sys.executable, PROFIL, datei]) as fenster:
        fenster.warte_auf_bild()
        if ohne_fokus:
            fenster.sende(FOKUS_WEG)
        fenster.warte(sekunden)
        fenster.sende("q")
        if fenster.ende(20) != 0:
            raise SystemExit("perf: the program failed:\n" + fenster.text()[-1000:])
    statistik = pstats.Stats(datei)
    statistik.strip_dirs().sort_stats("tottime").print_stats(45)
    statistik.sort_stats("cumulative").print_stats(60)
    return 0


def tui(optionen: list) -> int:
    als_json, ohne_fokus = schalter(optionen, "--json"), schalter(optionen, "--unfocused")
    ohne_pcie, ohne_strace = schalter(optionen, "--no-pcie"), schalter(optionen, "--no-strace")
    profil = schalter(optionen, "--profile")
    sekunden, maschine = nimm_zahl(optionen, "--seconds", 30), nimm(optionen, "--root")
    groesse = nimm(optionen, "--size", "180x50")
    keine_weiteren(optionen)
    try:
        breite, hoehe = map(int, groesse.split("x"))
    except ValueError:
        raise SystemExit("perf: --size needs a value like 180x50")
    from tests import fake
    wurzel = fake.baue(maschine) if maschine else None
    try:
        with Kopie() as kopie:
            umgebung = {"XDG_CONFIG_HOME": kopie.pfad("config"), "CPUINFO_ROOT": wurzel}
            # Always a file: without one, traces of version 1 on this machine would count as its settings
            with open(kopie.pfad("config", "cpuinfo", "config.json"), "w", encoding="utf-8") as datei:
                json.dump({"version": 2, "ui": {"pcie_exact": not ohne_pcie}}, datei)
            if profil:
                return zeige_profil(kopie, breite, hoehe, umgebung, sekunden, ohne_fokus)

            def lauf(dauer, befehl=(), nummer=[0]):
                """(figures from outside, counters of the program, start and end of the measured time)"""
                nummer[0] += 1
                zaehler = kopie.pfad(f"zaehler{nummer[0]}.json")
                with kopie.tui(breite, hoehe, {**umgebung, "CPUINFO_PERF": zaehler}, befehl) as fenster:
                    if not fenster.warte_auf_bild():
                        raise SystemExit("perf: no picture appeared:\n" + fenster.text()[-1000:])
                    if ohne_fokus:
                        fenster.sende(FOKUS_WEG)
                    fenster.warte(EINSCHWINGEN)
                    von = time.time()
                    aussen = beobachte(fenster.pid, dauer, fenster.warte) if dauer else {}
                    bis = time.time()
                    fenster.sende("q")
                    if fenster.ende(20) != 0:
                        raise SystemExit("perf: the program failed:\n" + fenster.text()[-1000:])
                with open(zaehler, encoding="utf-8") as datei:
                    return aussen, json.load(datei), von, bis

            # What the start costs is in the counters, too: a run that ends where the measured time begins is subtracted
            aussen, lang, _von, _bis = lauf(sekunden)
            _aussen, kurz, _von, _bis = lauf(0)
            zeit = lang["seconds"] - kurz["seconds"]
            raten = {name: round((lang[name] - kurz[name]) / zeit, 2)
                     for name in ("iterations", "frames", "ticks", "scans")}
            raten.update({name: round((lang["sysfs"][name] - kurz["sysfs"][name]) / zeit, 1) for name in lang["sysfs"]})
            messung = {**aussen, "per_second": raten}
            aufrufe = None
            if shutil.which("strace") and not ohne_strace:
                protokoll, dauer = kopie.pfad("strace.txt"), min(sekunden, 12)
                _aussen, _zaehler, von, bis = lauf(dauer, ("strace", "-f", "-ttt", "-s", "0", "-o", protokoll))
                einzeln = zaehle_aufrufe(protokoll, von, bis)
                aufrufe = sum(einzeln.values()) / (bis - von)
                messung["syscalls_per_second"] = round(aufrufe, 1)
                haeufig = sorted(einzeln.items(), key=lambda paar: -paar[1])[:12]
                messung["most_frequent"] = {name: round(zahl / (bis - von), 1) for name, zahl in haeufig}
    finally:
        if wurzel:
            fake.loesche(wurzel)
    if maschine:            # the limits are for the live reference machine, but for one
        werte = {f"tui_rss_mb_{maschine}": aussen["rss_mb"]}
    elif ohne_fokus:
        werte = {"tui_cpu_unfocused": aussen["cpu_percent"], "tui_rss_mb": aussen["rss_mb"]}
    else:
        art = "" if ohne_pcie else "_pcie"
        werte = {f"tui_cpu{art}": aussen["cpu_percent"], f"tui_iterations{art}": raten["iterations"],
                 "tui_opens": raten["open"], "tui_preads": raten["pread"], "tui_syscalls": aufrufe,
                 "tui_rss_mb": aussen["rss_mb"]}
    return fertig("tui", {"machine": maschine or "live", "size": groesse, "focused": not ohne_fokus,
                          "pcie_exact": not ohne_pcie}, messung, werte, als_json)


# ---------------------------------------------------------------- start-up

def mitte(zeiten: list) -> float:
    zeiten = sorted(zeiten)
    return (zeiten[(len(zeiten) - 1) // 2] + zeiten[len(zeiten) // 2]) / 2


def erstes_bild(kopie, umgebung=None, antworten=True) -> float:
    """Seconds from the start of the launcher until the first frame has arrived."""
    with kopie.tui(umgebung=umgebung, antworten=antworten) as fenster:
        beginn = time.perf_counter()
        while "╰".encode() not in fenster.roh and "└".encode() not in fenster.roh:
            if time.perf_counter() - beginn > 20 or not fenster.laeuft():
                raise SystemExit("perf: no picture appeared:\n" + fenster.text()[-1000:])
            fenster._lies(0.05)
        dauer = time.perf_counter() - beginn
        fenster.warte(0.3)
        fenster.sende("q")
        fenster.ende()
    return dauer


def startup(optionen: list) -> int:
    als_json, anzahl = schalter(optionen, "--json"), nimm_zahl(optionen, "--runs", 10)
    keine_weiteren(optionen)
    from tests.tui import Tui
    messung = {}
    with Kopie() as kopie:
        privat = Tui(umgebung={"PYTHONPATH": None})
        privat.ordner = kopie.pfad("privat", "")
        umgebung = privat.umgebung()

        def befehl(argument):
            beginn = time.perf_counter()
            subprocess.run([kopie.starter, argument], env=umgebung, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                           check=True, timeout=60)
            return time.perf_counter() - beginn

        speicher_ordner = kopie.pfad("terminal", "")

        def stumm(frisch):
            if frisch:
                shutil.rmtree(speicher_ordner, ignore_errors=True)
            return erstes_bild(kopie, {"XDG_CACHE_HOME": speicher_ordner}, antworten=False)

        for name, messen, mal in (("version_ms", lambda: befehl("--version"), anzahl),
                                  ("help_ms", lambda: befehl("--help"), anzahl),
                                  ("once_ms", lambda: befehl("--once"), anzahl),
                                  ("first_frame_ms", lambda: erstes_bild(kopie), anzahl),
                                  ("first_frame_silent_new_ms", lambda: stumm(True), anzahl),
                                  ("first_frame_silent_known_ms", lambda: stumm(False), anzahl)):
            messen()            # warms the file cache and, for the last one, writes the note about this terminal
            messung[name] = round(mitte([messen() for _ in range(mal)]) * 1000, 1)
    return fertig("startup", {"runs": anzahl, "size": "180x50"}, messung, dict(messung), als_json)


# ---------------------------------------------------------------- the service

def temperaturverlauf(sekunde: float) -> int:
    """Millidegrees of a CPU in light use. The number on the display changes with two of three pictures, as it did in
    100 seconds of the package temperature recorded on the reference machine."""
    import math
    return round(45 + 2 * math.sin(sekunde / 11) + 2.5 * math.sin(sekunde * 1.7) + math.sin(sekunde * 0.6)) * 1000


def service_offline(optionen: list) -> int:
    als_json, schnell = schalter(optionen, "--json"), schalter(optionen, "--fast")
    sekunden, lcd = nimm_zahl(optionen, "--seconds", 60), nimm(optionen, "--lcd", "cpu")
    keine_weiteren(optionen)
    weg = "fast" if schnell else "public"
    if lcd not in ("cpu", "off"):
        raise SystemExit("perf: --lcd needs cpu or off")
    from tests import fake
    wurzel = fake.baue("intel_nvidia_kraken")
    # The package temperature has two files, and the service takes the higher one
    fuehler = [os.path.join(wurzel, "sys/class", name)
               for name in ("hwmon/hwmon0/temp1_input", "thermal/thermal_zone0/temp")]
    try:
        with Kopie() as kopie:
            umgebung = fake.umgebung(wurzel, env={"PYTHONPATH": kopie.programm, "CPUINFO_PERF": kopie.pfad("z.json")})
            fremd = os.path.join(wurzel, "fake", "py")
            if lcd != "off":
                # The program loads packages only from inside a fixture: a copy of the installed one goes there
                fund = importlib.util.find_spec("liquidctl")
                if fund is None or not importlib.util.find_spec("PIL"):
                    raise SystemExit("perf: the display needs liquidctl and Pillow; --lcd off works without them")
                shutil.copytree(os.path.dirname(fund.origin), os.path.join(fremd, "liquidctl"))
            beginn = time.monotonic()
            with subprocess.Popen([sys.executable, DIENST, lcd, weg, fremd], env=umgebung,
                                  stdin=subprocess.DEVNULL) as dienst:

                def warte(dauer):
                    ende = time.monotonic() + dauer
                    while time.monotonic() < ende:
                        if dienst.poll() is not None:
                            raise SystemExit("perf: the service ended early")
                        for name in fuehler:
                            with open(name, "r+", encoding="ascii") as datei:
                                datei.write(f"{temperaturverlauf(time.monotonic() - beginn)}\n")
                        time.sleep(min(1.0, max(0.0, ende - time.monotonic())))
                try:
                    warte(EINSCHWINGEN)
                    aussen = beobachte(dienst.pid, sekunden, warte)
                    zustand = [open(name, encoding="utf-8").read() for name in glob.glob(
                        os.path.join(wurzel, "fake", "**", "status.json"), recursive=True)]
                finally:
                    dienst.terminate()
                if dienst.wait(30) != 0:
                    raise SystemExit("perf: the service failed")
            with open(kopie.pfad("z.json"), encoding="utf-8") as datei:
                zaehler = json.load(datei)
    finally:
        fake.loesche(wurzel)
    raten = {name: round(zaehler[name] / zaehler["seconds"], 3) for name in ("iterations", "lcd_rendered", "lcd_sent")}
    messung = {**aussen, "per_second": raten,
               "ms_per_iteration": round(aussen["cpu_ms"] / aussen["seconds"] / raten["iterations"], 3)}
    if raten["lcd_sent"]:
        messung["ms_per_picture"] = round(aussen["cpu_ms"] / aussen["seconds"] / raten["lcd_sent"], 3)
    if lcd == "off":
        werte = {"service_cpu_curves": aussen["cpu_percent"], "service_rss_mb": aussen["rss_mb"]}
    else:
        werte = {"service_cpu_lcd_fast" if schnell else "service_cpu_lcd": aussen["cpu_percent"],
                 "service_rss_lcd_mb": aussen["rss_mb"]}
        if not zaehler["lcd_sent"]:
            raise SystemExit("perf: no picture was sent, this measured nothing. Status: " + " ".join(zustand))
    return fertig("service-offline", {"machine": "intel_nvidia_kraken", "lcd": lcd, "path": weg,
                                      "usb": "not included"}, messung, werte, als_json)


def passiv(optionen: list) -> int:
    als_json, sekunden = schalter(optionen, "--json"), nimm_zahl(optionen, "--seconds", 300)
    if len(optionen) != 1 or not optionen[0].isdecimal():
        raise SystemExit("perf: passive needs the number of a process")
    pid = int(optionen[0])
    try:
        messung = beobachte(pid, sekunden, time.sleep)
    except OSError as fehler:
        raise SystemExit(f"perf: process {pid}: {fehler.strerror}")
    return fertig("passive", {}, messung, {}, als_json)


# ---------------------------------------------------------------- micro

def setze_wurzel(angabe):
    """Points the package at a fixture. Returns the directory to remove afterwards, or None."""
    from cpuinfo import paths
    if not angabe:
        return None
    if os.path.isdir(angabe) and os.path.isdir(os.path.join(angabe, "fake")):
        paths.setze_wurzel(os.path.abspath(angabe))
        return None
    from tests import fake
    wurzel = fake.baue(angabe)
    paths.setze_wurzel(wurzel)
    return wurzel


def miss(aufruf, anzahl: int) -> dict:
    from cpuinfo import sysfs
    for _ in range(min(20, anzahl)):        # warm up: first calls open files and fill caches
        aufruf()
    je_runde = max(1, anzahl // RUNDEN)
    vorher = dict(sysfs.ZAEHLER)
    zeiten = []
    uhr = time.perf_counter_ns
    for _ in range(RUNDEN):
        beginn = uhr()
        for _ in range(je_runde):
            aufruf()
        zeiten.append((uhr() - beginn) / je_runde)
    gesamt = je_runde * RUNDEN
    zeiten.sort()
    return {
        "calls": gesamt,
        "ms_median": round(zeiten[len(zeiten) // 2] / 1e6, 6),
        "ms_min": round(zeiten[0] / 1e6, 6),
        "ms_max": round(zeiten[-1] / 1e6, 6),
        "per_call": {name: round((sysfs.ZAEHLER[name] - vorher.get(name, 0)) / gesamt, 3) for name in sysfs.ZAEHLER},
    }


def micro(optionen: list) -> int:
    ziele = lade_ziele()
    if not optionen or optionen[0].startswith("-"):
        print("targets: " + (", ".join(sorted(ziele)) or "none"))
        return 0 if not optionen else 2
    ziel = optionen.pop(0)
    if ziel not in ziele:
        print(f"perf: no target '{ziel}'. Targets: {', '.join(sorted(ziele)) or 'none'}", file=sys.stderr)
        return 2
    als_json = schalter(optionen, "--json")
    ganze_wahl = [ziel, *optionen]
    anzahl = nimm_zahl(optionen, "--calls", 1000)
    wurzel_angabe = nimm(optionen, "--root")
    aufraeumen = setze_wurzel(wurzel_angabe)
    try:
        aufruf = ziele[ziel][1](optionen)
        ergebnis = {"target": ziel, "root": wurzel_angabe or "live"}
        ergebnis.update(miss(aufruf, anzahl))
    finally:
        if aufraeumen:
            from cpuinfo import paths
            from tests import fake
            paths.setze_wurzel("")
            fake.loesche(aufraeumen)
    werte = {}
    if not wurzel_angabe and ziel in ("monitor", "scan"):       # the limits are for the live reference machine
        art = "1" if ziel == "monitor" else "stat"
        for wort in ("0", "alles"):
            if wort in ganze_wahl:
                art = wort
        werte[f"micro_{ziel}_{art}_ms"] = ergebnis["ms_median"]
    if als_json:
        ergebnis["checks"] = urteile(werte)
        print(json.dumps(ergebnis, sort_keys=True))
        return int(any(zeile["result"] == "fail" for zeile in ergebnis["checks"]))
    zaehler = "  ".join(f"{name} {wert:g}" for name, wert in sorted(ergebnis["per_call"].items()))
    print(f"{ziel} ({ergebnis['root']}): {ergebnis['ms_median'] * 1000:.2f} µs per call "
          f"(median of {RUNDEN} batches, {ergebnis['ms_min'] * 1000:.2f} to {ergebnis['ms_max'] * 1000:.2f}), "
          f"{ergebnis['calls']} calls; per call: {zaehler}")
    return zeige_urteil(urteile(werte))


def main(argumente=None) -> int:
    argumente = list(sys.argv[1:] if argumente is None else argumente)
    for ordner in (REPO, os.path.join(REPO, "src")):
        if ordner not in sys.path:
            sys.path.insert(0, ordner)
    if not argumente or argumente[0] in ("-h", "--help"):
        print(__doc__.strip())
        return 0 if argumente else 2
    modus = argumente.pop(0)
    if modus == "micro":
        return micro(argumente)
    modi = {"tui": tui, "startup": startup, "service-offline": service_offline, "passive": passiv}
    if modus in modi:
        if not sys.platform.startswith("linux"):
            raise SystemExit("perf: this mode needs Linux")
        return modi[modus](argumente)
    print(f"perf: unknown mode '{modus}'. Try: python3 tools/perf.py --help", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
