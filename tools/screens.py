#!/usr/bin/env python3
"""Draws the pictures in docs/images: the program itself, in colour, on the recorded and anonymous test machine.

    python3 tools/screens.py        needs Linux, the packages pyte and Pillow, and the font DejaVu Sans Mono

The load and the curves are played, because the values of a recording stand still."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

WURZEL = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, WURZEL)

MASCHINE = "intel_nvidia_kraken"
ORDNER = os.path.join(WURZEL, "docs", "images")
SPRACHEN = "en", "de"
BILDER = {"overview": (160, 46, ()), "cooling": (120, 34, ("5",))}      # name -> (columns, lines, keys to press)
# Load that is played on the recorded machine, whose counters stand still: percent per CPU thread, percent of one
# CPU per process, watts per energy counter
LAST_CPUS = (64, 12, 38, 9, 71, 15, 22, 6, 31, 8, 17, 4, 12, 3, 9, 2, 14, 7, 11, 5)
LAST_PROZESSE = {4489: 148, 2994: 31, 2741: 7, 3192: 4, 1975: 1}
LAST_WATT = {"intel-rapl:0": 58, "intel-rapl:0/intel-rapl:0:0": 41}


def spiele_last(wurzel, sekunden, stand) -> None:
    """Moves the counters of a built fixture on as if the machine had worked for that long. stand: their first
    contents, filled by the first call."""
    def ersetze(pfad, aendern):
        if pfad not in stand:
            with open(pfad, encoding="utf-8") as datei:
                stand[pfad] = datei.read()
        with open(pfad, "r+", encoding="utf-8") as datei:       # counters only grow: no moment without content
            datei.write(aendern(stand[pfad]))

    def cpus(text):
        zeilen, summe = text.split("\n"), 0
        for stelle, zeile in enumerate(zeilen):
            teile = zeile.split()
            if teile and re.fullmatch(r"cpu\d+", teile[0]):
                ticks = int(sekunden * LAST_CPUS[int(teile[0][3:]) % len(LAST_CPUS)])
                teile[1], teile[4] = str(int(teile[1]) + ticks), str(int(teile[4]) + int(sekunden * 100) - ticks)
                zeilen[stelle], summe = " ".join(teile), summe + ticks
        teile = zeilen[0].split()
        teile[1] = str(int(teile[1]) + summe)
        teile[4] = str(int(teile[4]) + int(sekunden * 100) * len(LAST_CPUS) - summe)
        return "\n".join([" ".join(teile)] + zeilen[1:])

    def prozess(prozent):
        def aendern(text):
            vorn, _, hinten = text.rpartition(")")
            teile = hinten.split()
            teile[11] = str(int(teile[11]) + int(sekunden * prozent))       # utime
            return f"{vorn}) {' '.join(teile)}\n"
        return aendern

    ersetze(f"{wurzel}/proc/stat", cpus)
    for pid, prozent in LAST_PROZESSE.items():
        ersetze(f"{wurzel}/proc/{pid}/stat", prozess(prozent))
    for zone, watt in LAST_WATT.items():
        ersetze(f"{wurzel}/sys/devices/virtual/powercap/intel-rapl/{zone}/energy_uj",
                lambda text, watt=watt: f"{int(text) + int(sekunden * watt * 1e6)}\n")


# ---------------------------------------------------------------- the curves

# Runs in a process of its own with the environment of the program: writes the history file that the program reads.
VERLAUF = r'''
import random, sys
sys.path.insert(0, "src")
from cpuinfo import host, paths
from cpuinfo.history import Verlauf
if not paths.verlauf_datei().startswith(sys.argv[1]):
    sys.exit("the history would not go into the temporary directory: " + paths.verlauf_datei())
random.seed(7)
ende, verlauf, jetzt, rauschen = host.uhrzeit(), Verlauf(laden=False), [0], {}
host.uhrzeit = lambda: jetzt[0]

def wackeln(name, staerke):
    rauschen[name] = 0.95 * rauschen.get(name, 0) + random.gauss(0, staerke)
    return rauschen[name]

gpu_grad, cpu_grad = 55.0, 44.0
for sekunde in range(4 * 3600, -1, -1):
    jetzt[0], minute = ende - sekunde, -sekunde / 60
    last = minute > -7 or -16 < minute < -11 or -34 < minute < -22 or -90 < minute < -60 or minute < -150
    cpu = max(3, min(96, (20 if last else 7) + wackeln("cpu", 2.2) + (40 if sekunde % 610 < 25 else 0)))
    gpu = max(0, min(100, (89 if last else 12) + wackeln("gpu", 1.2)))
    gpu_grad += ((66 if last else 47) - gpu_grad) / 90
    cpu_grad += (34 + cpu * 0.55 - cpu_grad) / 12
    verlauf.neu({"cpu": cpu, "temp": cpu_grad, "liquid": 28.6 + (gpu_grad - 47) / 12, "ram": 7.7 if last else 6.1,
                 "platte": 2e5, "netz": 1e5, "cpuwatt": 14 + cpu * 1.6, "gpuwatt": 22 + gpu * 1.38, "gpu0": gpu,
                 "gputemp0": gpu_grad, "vram0": 11.5, "token": max(0, 44 + wackeln("token", 1.0)) if last else 0,
                 "lesen": 0}, 1.0)
sys.exit(0 if verlauf.sichern() else "the history was not saved")
'''


def nimm_auf(sprache, breite, hoehe, tasten) -> str:
    """What the program writes to its terminal until the picture is complete."""
    from tests import fake
    from tests.tui import Tui
    maschine, ordner = fake.baue(MASCHINE), tempfile.mkdtemp(prefix="cpuinfo-screens-")
    umgebung = {"CPUINFO_ROOT": maschine, "CPUINFO_LANG": sprache, "CPUINFO_STRICT_UI": "1", "TZ": "UTC",
                "XDG_RUNTIME_DIR": ordner}
    try:
        subprocess.run([sys.executable, "-c", VERLAUF, ordner], env={**os.environ, **umgebung}, cwd=WURZEL, check=True)
        with Tui(breite, hoehe, umgebung=umgebung) as tui:
            stand, anfang = {}, time.monotonic()
            spiele_last(maschine, 0, stand)
            fertig = tui.warte_auf_bild()
            tui.tasten(tasten)
            while time.monotonic() - anfang < 6:
                tui.warte(0.1)
                spiele_last(maschine, time.monotonic() - anfang, stand)
            if not fertig or not tui.laeuft():
                sys.exit(f"the program did not draw its screen:\n{tui.text()[-1500:]}")
            return bytes(tui.roh).decode("utf-8", "replace")
    finally:
        fake.loesche(maschine)
        shutil.rmtree(ordner)


# ---------------------------------------------------------------- the picture

FARBEN = {"black": "#1e1e1e", "red": "#e05561", "green": "#8cc265", "brown": "#d18f52", "blue": "#4aa5f0",
          "magenta": "#c162de", "cyan": "#42b3c2", "white": "#d7dae0", "brightblack": "#6b7280", "brightred": "#ff616e",
          "brightgreen": "#a5e075", "brightbrown": "#f0a45d", "brightblue": "#4dc4ff", "brightmagenta": "#de73ff",
          "brightcyan": "#4cd1e0", "brightwhite": "#ffffff"}
SCHRIFT, GRUND = "#d7dae0", "#14161b"
ZELLE = 9, 18


def lies_schirm(roh, breite, hoehe):
    """The cells of the terminal after everything in roh was shown."""
    import pyte

    class Schirm(pyte.Screen):
        """pyte does not know the two commands that scroll by several lines."""
        def _rolle(self, zeilen, schritt, rand):
            zeile = self.cursor.y
            for _ in range(zeilen or 1):
                self.cursor.y = rand
                schritt()
            self.cursor.y = zeile

        def hoch(self, zeilen=1):
            self._rolle(zeilen, self.index, self.margins.bottom if self.margins else self.lines - 1)

        def runter(self, zeilen=1):
            self._rolle(zeilen, self.reverse_index, self.margins.top if self.margins else 0)

    class Strom(pyte.Stream):
        csi = dict(pyte.Stream.csi, S="hoch", T="runter")
        events = pyte.Stream.events | {"hoch", "runter"}

    schirm = Schirm(breite, hoehe)
    Strom(schirm).feed(roh)
    return schirm.buffer


def male(zellen, breite, hoehe, datei) -> None:
    from PIL import Image, ImageDraw, ImageFont
    schriften = [ImageFont.truetype(name, 15) for name in ("DejaVuSansMono.ttf", "DejaVuSansMono-Bold.ttf")]
    b, h = ZELLE
    bild = Image.new("RGB", (breite * b, hoehe * h), GRUND)
    stift = ImageDraw.Draw(bild)
    for y in range(hoehe):
        for x in range(breite):
            zelle = zellen[y][x]
            vorn, hinten = (standard if farbe == "default" else FARBEN.get(farbe) or f"#{farbe}"
                            for farbe, standard in ((zelle.fg, SCHRIFT), (zelle.bg, GRUND)))
            if zelle.reverse:
                vorn, hinten = hinten, vorn
            links, oben, rechts, unten = x * b, y * h, x * b + b - 1, y * h + h - 1
            if hinten != GRUND:
                stift.rectangle((links, oben, rechts, unten), fill=hinten)
            achtel = ord(zelle.data[0]) - 0x2580 if zelle.data else 0
            if 1 <= achtel <= 8:            # bars and lines are drawn, so that no gap is left between the lines
                stift.rectangle((links, unten + 1 - round(h * achtel / 8), rechts, unten), fill=vorn)
            elif zelle.data == "│":
                stift.line((links + b // 2, oben, links + b // 2, unten), fill=vorn)
            elif zelle.data.strip():
                stift.text((links, oben), zelle.data, font=schriften[zelle.bold], fill=vorn)
    bild.quantize(128, dither=Image.Dither.NONE).save(datei, optimize=True)


def main() -> None:
    from concurrent.futures import ThreadPoolExecutor
    os.makedirs(ORDNER, exist_ok=True)
    auftraege = [(name, sprache) for name in BILDER for sprache in SPRACHEN]
    with ThreadPoolExecutor(len(auftraege)) as helfer:
        aufnahmen = list(helfer.map(lambda auftrag: nimm_auf(auftrag[1], *BILDER[auftrag[0]]), auftraege))
    for (name, sprache), roh in zip(auftraege, aufnahmen):
        breite, hoehe, _ = BILDER[name]
        male(lies_schirm(roh, breite, hoehe), breite, hoehe, os.path.join(ORDNER, f"{name}.{sprache}.png"))
        print(f"written: docs/images/{name}.{sprache}.png")


if __name__ == "__main__":
    main()
