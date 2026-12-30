"""LCD of a Kraken cooler: pictures, frame cache and the liquidctl connection."""

from __future__ import annotations

import functools
import io
import os
import sys
import time

from .. import host, hwmon, paths
from ..i18n import _
from ..sysfs import lies


class Modell:
    """One row of the support matrix. auffrischen: seconds after which an unchanged picture is sent again."""
    __slots__ = ("name", "aufloesung", "ab", "auffrischen")

    def __init__(self, name, aufloesung, ab, auffrischen):
        self.name, self.aufloesung, self.ab, self.auffrischen = name, aufloesung, ab, auffrischen


NZXT = 0x1E71
# USB product id -> model. Checked against liquidctl/driver/kraken3.py of the releases 1.14.0, 1.15.0 and 1.16.0.
# Firmware 2.x of the Kraken 2023 returns to its own display when no picture arrives for a few seconds, therefore
# pictures are repeated; a 640 px picture is 1.6 MB, therefore less often there.
MODELLE = {
    0x3008: Modell("Kraken Z53/Z63/Z73", (320, 320), (1, 14), 2.0),
    0x300E: Modell("Kraken 2023", (240, 240), (1, 14), 2.0),
    0x300C: Modell("Kraken 2023 Elite", (640, 640), (1, 14), 10.0),     # liquidctl itself calls this one broken
    0x3012: Modell("Kraken 2024 Elite RGB", (640, 640), (1, 15), 10.0),
    0x3014: Modell("Kraken 2024 Plus", (240, 240), (1, 16), 2.0),
}

TAKT = 2.0              # seconds between two looks at the temperature
RUHE = 10.0             # mode "off": seconds between two looks whether the cooler was plugged in again
PAUSE_GERAET = 10.0     # after a USB error
PAUSE_FEHLT = 300.0     # after a missing or broken package or font
AUSFALL = 3             # so many missing values in a row are bridged with the last one, then "--" is shown
_PAUSEN = dict.fromkeys(("pillow_missing", "liquidctl_missing", "liquidctl_old", "deps_stale", "no_font"), PAUSE_FEHLT)

# Fast path: hand the driver pixels that Pillow converted instead of a picture that it converts in a Python loop
# (0.1 ms instead of 9 ms per picture). It calls private methods of the driver, read in the source of exactly these
# releases, and has not run on a real panel yet. Off until it has.
SCHNELLWEG = False
SCHNELL_VERSIONEN = frozenset(((1, 14, 0), (1, 15, 0), (1, 16, 0)))

# The driver converts every picture pixel by pixel in Python (9 ms for 240 x 240), also one that it has just sent.
# The temperatures of an evening are few numbers, so the results are kept: the display gets the same bytes in the
# same way, only the conversion is left out. One picture has 115 KB (Kraken 2023) to 1.6 MB (640 px panels).
MERKE_BILDER = 16
MERKE_BYTE = 2 * 2**20
UMWANDLER = "_prepare_static_file", "_prepare_static_file_rgb16"

ZAEHLER = {"gerendert": 0, "gesendet": 0}       # pictures drawn and pictures sent


class LcdFehler(Exception):
    """A state that the user can do something about: a code of cooling/status.py and an untranslated detail."""

    def __init__(self, code, detail=""):
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code, self.detail = code, detail


# ---------------------------------------------------------------- optional packages

def venv_einhaengen() -> bool:
    """Puts the private venv of --install-deps in front of all other package directories; False without one.

    Raises LcdFehler("deps_stale") when it was made for another Python version."""
    import glob
    basis = os.path.join(paths.daten_dir(), "venv")
    ordner = sorted(glob.glob(os.path.join(glob.escape(basis), "lib", "python3.*", "site-packages")))
    if not ordner:
        return False
    hier = f"{sys.version_info[0]}.{sys.version_info[1]}"
    for zeile in (lies(os.path.join(basis, "pyvenv.cfg")) or "").splitlines():
        name, _trenner, wert = zeile.partition("=")
        if name.strip() in ("version", "version_info"):
            if wert.strip().split(".")[:2] != hier.split("."):
                raise LcdFehler("deps_stale", f"venv: Python {wert.strip()}, running: {hier}")
            break
    if sys.path[:1] != [ordner[0]]:
        # In front, not at the end: an older liquidctl of the distribution would win otherwise
        sys.path[:] = [ordner[0]] + [p for p in sys.path if p != ordner[0]]
        import importlib
        importlib.invalidate_caches()
    return True


def _importiere(name):
    """import_module() with the errors of an optional package turned into status codes."""
    import importlib
    import importlib.util
    paket = name.split(".")[0]
    venv_einhaengen()
    if paths.FAKE and paket == "liquidctl" and paket not in sys.modules:
        # A fixture never reaches real hardware: only a stand-in that is part of the fixture is loaded.
        try:
            fund = importlib.util.find_spec(paket)
        except (ImportError, ValueError):
            fund = None
        if fund is None or not (fund.origin or "").startswith(paths.ROOT + "/"):
            raise LcdFehler("liquidctl_missing")
    try:
        return importlib.import_module(name)
    except ModuleNotFoundError as fehler:
        if fehler.name == "PIL":            # liquidctl's Kraken driver imports it too
            raise LcdFehler("pillow_missing") from None
        if fehler.name == "liquidctl":
            raise LcdFehler("liquidctl_missing") from None
        if fehler.name == name:             # the package is there, this part of it is not
            raise LcdFehler("liquidctl_old" if paket == "liquidctl" else "deps_stale", str(fehler)) from None
        raise LcdFehler("deps_stale", str(fehler)) from None
    except Exception as fehler:             # compiled for another Python, half removed, ...
        raise LcdFehler("deps_stale", f"{type(fehler).__name__}: {fehler}") from None


def _version(text) -> tuple:
    """(1, 15, 0) for '1.15.0' and '1.15.0.dev3+g123'; () when there is no number."""
    zahlen = []
    for teil in str(text).split("."):
        if not teil.isdecimal():
            break
        zahlen.append(int(teil))
    return tuple(zahlen)


def lade_liquidctl(treiber, ab):
    """(driver module liquidctl.driver.<treiber>, version). Raises LcdFehler when liquidctl is missing, broken or
    older than ab."""
    paket = _importiere("liquidctl")
    version = _version(getattr(paket, "__version__", ""))
    if version < ab:
        raise LcdFehler("liquidctl_old", f"{getattr(paket, '__version__', '?')} < {'.'.join(map(str, ab))}")
    return _importiere(f"liquidctl.driver.{treiber}"), version


# ---------------------------------------------------------------- pictures

_SCHRIFTEN = ("NotoSans-Bold.ttf", "DejaVuSans-Bold.ttf", "LiberationSans-Bold.ttf")


@functools.lru_cache(maxsize=1)
def _schriftdatei():
    """(font file, chosen by fontconfig) of a bold sans font; (None, False) when there is none."""
    gefunden = {}
    for ordner, unterordner, dateien in os.walk(f"{paths.USR}/share/fonts"):
        unterordner.sort()
        for name in _SCHRIFTEN:
            if name in dateien:
                gefunden.setdefault(name, os.path.join(ordner, name))
        if _SCHRIFTEN[0] in gefunden:
            break
    for name in _SCHRIFTEN:
        if name in gefunden:
            return gefunden[name], False
    import subprocess
    try:
        lauf = host.starte(["fc-match", "-f", "%{file}", "sans:bold"], stdout=subprocess.PIPE,
                           stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL, timeout=10)
        datei = os.fsdecode(lauf.stdout or b"").strip()
    except (OSError, ValueError, subprocess.SubprocessError):
        datei = ""
    return (datei, True) if datei else (None, False)


@functools.lru_cache(maxsize=32)
def _schrift(groesse):
    from PIL import ImageFont
    datei, von_fontconfig = _schriftdatei()
    if datei:
        try:
            schrift = ImageFont.truetype(datei, groesse)
        except (OSError, ImportError):      # not a font Pillow can read, or Pillow without FreeType
            schrift = None
        if schrift is not None:
            if von_fontconfig:
                try:
                    schrift.set_variation_by_name("Bold")       # one file with all weights
                except (OSError, AttributeError, NotImplementedError, ValueError):
                    pass
            return schrift
    try:
        schrift = ImageFont.load_default(groesse)       # Pillow 10.1 brings a scalable font
    except (TypeError, OSError, ImportError):
        schrift = None
    if not isinstance(schrift, getattr(ImageFont, "FreeTypeFont", ())):
        raise LcdFehler("no_font", "DejaVu Sans")       # only the 11 px bitmap font is left: unreadable
    return schrift


def _vergiss_schriften():
    _schriftdatei.cache_clear()
    _schrift.cache_clear()


paths.bei_wechsel(_vergiss_schriften)


def temperaturbild(groesse, titel, temp, zusatz, gelb, rot, voll):
    """Round gauge with the temperature in the middle; only the circle in the square is visible on the panel.

    groesse: edge length in pixels or (width, height). The layout is made for 240 px and scaled. temp None: "--".
    Raises LcdFehler("no_font")."""
    from PIL import Image, ImageDraw
    breite, hoehe = (groesse, groesse) if isinstance(groesse, int) else groesse
    kante = min(breite, hoehe)
    links, oben, mass = (breite - kante) // 2, (hoehe - kante) // 2, kante / 240

    def px(wert):
        return max(1, round(wert * mass))

    bild = Image.new("RGB", (breite, hoehe), "black")
    stift = ImageDraw.Draw(bild)
    rahmen = (links + px(10), oben + px(10), links + px(230), oben + px(230))
    stift.arc(rahmen, 135, 405, fill=(45, 45, 50), width=px(14))
    if temp is not None:
        farbe = (255, 70, 60) if temp >= rot else (255, 190, 40) if temp >= gelb else (60, 210, 120)
        anteil = max(0.0, min(1.0, temp / voll))
        stift.arc(rahmen, 135, 135 + 270 * anteil, fill=farbe, width=px(14))

    def text(y, inhalt, hoch, farbe):
        """Centred text, smaller where it would run into the ring."""
        rand = abs(y - 120) + 0.36 * hoch               # the corner of the text that is nearest to the ring
        platz = 2 * max(0.0, 96 ** 2 - rand ** 2) ** 0.5 * mass
        schrift = _schrift(px(hoch))
        laenge = stift.textlength(inhalt, font=schrift)
        if laenge > platz > 0:
            schrift = _schrift(max(1, int(px(hoch) * platz / laenge)))
        stift.text((links + px(120), oben + px(y)), inhalt, font=schrift, fill=farbe, anchor="mm")

    text(58, titel, 24, (170, 170, 175))
    text(116, "--" if temp is None else f"{temp:.0f}°", 80, "white")
    if zusatz:
        text(178, zusatz, 20, (110, 180, 255))
    return bild


def _bilddatei(pfad, aufloesung):
    """The user's picture, cut to the shape of the panel. Raises LcdFehler("no_image")."""
    from PIL import Image, ImageOps
    try:
        with Image.open(pfad) as quelle:
            bild = ImageOps.exif_transpose(quelle).convert("RGBA")
        grund = Image.new("RGBA", bild.size, "black")
        return ImageOps.fit(Image.alpha_composite(grund, bild).convert("RGB"), aufloesung)
    except Exception as fehler:         # Pillow raises many kinds of errors for damaged or huge files
        raise LcdFehler("no_image", f"{os.path.basename(pfad)}: {fehler}") from None


def _png(bild) -> bytes:
    puffer = io.BytesIO()
    bild.save(puffer, "PNG", compress_level=1)
    return puffer.getvalue()


def _bildpunkte(bild, drehung, rgb565) -> bytes:
    """The bytes that liquidctl's _prepare_static_file (4 bytes per pixel) and _prepare_static_file_rgb16 build."""
    from PIL import Image, ImageChops
    rot, gruen, blau = bild.convert("RGB").rotate(-drehung).split()
    if not rgb565:
        return Image.merge("RGBA", (rot, gruen, blau, Image.new("L", bild.size))).tobytes()
    hoch = ImageChops.add(rot.point([w & 0xF8 for w in range(256)]), gruen.point([w >> 5 for w in range(256)]))
    tief = ImageChops.add(gruen.point([(w << 3) & 0xE0 for w in range(256)]), blau.point([w >> 3 for w in range(256)]))
    return Image.merge("LA", (hoch, tief)).tobytes()


# ---------------------------------------------------------------- the device

def _schliesse(geraet) -> None:
    """Closes both connections of a driver object. The device may be gone already, or have no bulk part."""
    for ziel, name in ((geraet, "disconnect"), (getattr(geraet, "bulk_device", None), "close")):
        try:
            schliessen = getattr(ziel, name, None)
            if schliessen is not None:
                schliessen()
        except Exception:
            pass


def _kurz(seriennummer):
    """A serial number as it appears in the ids of hwmon.py, None without one."""
    import zlib
    if not seriennummer:
        return None
    return f"{zlib.crc32(str(seriennummer).encode('utf-8', 'replace')) & 0xFFFFFFFF:08x}"


def _ohne_rechte(fehler) -> bool:
    import errno
    return (isinstance(fehler, PermissionError) or getattr(fehler, "errno", None) in (errno.EACCES, errno.EPERM)
            or "permission" in str(fehler).lower())       # PyUSB: "The device has no langid (permission issue, ...)"


def _firmwareanzeige(geraet) -> None:
    """The panel shows the cooler's own display again; dark where that is not possible.

    Firmware 2.x of the Kraken 2023 is an exception: it returns to its own display by itself as soon as no more
    pictures arrive, and must not be sent to its mode "liquid": the driver never leaves that mode there, so all
    later pictures would stay invisible (seen on the real cooler)."""
    if geraet.product_id == 0x300E:
        try:
            geraet._get_fw_version()        # the driver asks the same before every picture and keeps the answer
            hauptversion = geraet._fw[0]
        except Exception:
            hauptversion = None
        if hauptversion == 2:
            return
        if hauptversion is None:            # a dark panel is right for every firmware
            geraet.set_screen("lcd", "brightness", 0)
            return
    try:
        geraet.set_screen("lcd", "liquid", None)
    except Exception:
        geraet.set_screen("lcd", "brightness", 0)


def _zahl(wert, standard, erlaubt) -> int:
    try:
        wert = int(wert)
    except (TypeError, ValueError):
        return standard
    return wert if wert in erlaubt else standard


class Lcd:
    """Keeps one panel up to date. The caller only calls schritt() when the time it returned has passed, and
    earlier when the settings changed. No method raises.

    status   the entry "lcd" of status.json: {"state": "ok"} or {"state": "error", "code": …, "detail": …}
    gezeigt  True while a picture of ours may be on the panel, so that somebody has to call beenden() or
             zuruecksetzen(eintrag()); eintrag() is the record for the state file"""

    def __init__(self, geraet_id, usb_pid, aufloesung=None, uhr=time.monotonic, schnell=None):
        if usb_pid not in MODELLE:
            raise ValueError(f"no supported LCD: 1e71:{usb_pid:04x}")
        self.geraet_id, self.usb_pid, self.modell = geraet_id, usb_pid, MODELLE[usb_pid]
        self.aufloesung = tuple(aufloesung) if aufloesung else self.modell.aufloesung
        # The end of a hwmon id (4.2): '#<crc32 of the serial number>' or '@<port>'
        ende = (geraet_id or "").partition(f"usb-{NZXT:04x}:{usb_pid:04x}")[2]
        self.ort = ende[1:] if ende.startswith("#") else ende if ende.startswith("@") else None
        self.status = {"state": "ok"}
        self.gezeigt = False
        self._uhr = uhr
        self._schnell = SCHNELLWEG if schnell is None else schnell
        self._geraet = self._version = None
        self._grund = None              # (brightness, rotation) as last sent
        self._schluessel = self._nutzlast = None    # what the prepared picture shows, and the picture as PNG
        self._bilder = {}               # the last pictures: key -> [PNG, {converter and rotation: bytes}]
        self._punkte = None             # fast path: ((picture, rotation, format), bytes for the device)
        self._gesendet = None           # when the picture was sent last
        self._wunsch = None             # settings of the last step
        self._pause_bis = None
        self._dunkel = None             # mode "off": (the USB device that was switched off,)
        self._ausfall = 0
        self._letzte = None             # the last temperature that was there

    # ------------------------------------------------------------ for the service

    def eintrag(self) -> dict:
        return {"backend": "lcd", "usb": f"{NZXT:04x}:{self.usb_pid:04x}", "ort": self.ort}

    def schritt(self, einst, cpu_temp, fluessig, warm, kritisch) -> float:
        """Shows what the settings ask for and returns the seconds until the next call.

        einst: the "lcd" entry of the config. warm and kritisch: limits of the CPU, for the colours."""
        jetzt = self._uhr()
        art = einst.get("mode") or "cpu"
        helligkeit = _zahl(einst.get("brightness"), 60, range(101))
        drehung = _zahl(einst.get("rotation"), 0, (0, 90, 180, 270))
        wunsch = (art, einst.get("image") if art == "image" else None, helligkeit, drehung)
        neu, self._wunsch = wunsch != self._wunsch, wunsch
        if self._pause_bis is not None:
            if jetzt < self._pause_bis and not neu:
                return self._pause_bis - jetzt
            self._pause_bis = None
        try:
            if art == "off":
                rest = self._ausschalten()
                self.status = {"state": "ok"}
                return rest
            self._dunkel = None
            if art == "image":
                schluessel, malen, fehlt = *self._eigenes_bild(einst.get("image")), False
            else:
                schluessel, malen, fehlt = self._anzeige(art, cpu_temp, fluessig, warm, kritisch)
            rest = self._zeigen(schluessel + (helligkeit, drehung), malen, (helligkeit, drehung), jetzt, neu)
            if art != "image":
                rest = min(rest, TAKT)
            self.status = {"state": "error", "code": "sensor_lost", "detail": ""} if fehlt else {"state": "ok"}
            return rest
        except LcdFehler as fehler:
            return self._gescheitert(fehler.code, fehler.detail, jetzt)
        except Exception as fehler:     # liquidctl, hidapi and PyUSB raise very different errors
            code = "no_permission" if _ohne_rechte(fehler) else "lcd_unreachable"
            return self._gescheitert(code, str(fehler) or type(fehler).__name__, jetzt)

    def trennen(self) -> None:
        """Closes the connection and forgets what the device was told: after resume or when it was re-plugged."""
        geraet, self._geraet = self._geraet, None
        self._grund = self._gesendet = self._pause_bis = self._dunkel = None
        if geraet is not None:
            _schliesse(geraet)

    def beenden(self) -> None:
        """Clean stop: no picture with an old temperature stays on the panel. A dark panel stays dark."""
        if self.gezeigt:
            try:
                if self._geraet is None:
                    self._verbinden()
                _firmwareanzeige(self._geraet)
                self.gezeigt = False
            except Exception as fehler:
                self.status = {"state": "error", "code": getattr(fehler, "code", "lcd_unreachable"),
                               "detail": getattr(fehler, "detail", None) or str(fehler) or type(fehler).__name__}
        self.trennen()

    # ------------------------------------------------------------ what to show

    def _anzeige(self, art, cpu_temp, fluessig, warm, kritisch):
        """(key, function that draws the picture, True when the value is missing) of a temperature display."""
        fluessig_text = "" if fluessig is None else f"{_('Liquid')} {round(fluessig)}°"
        if art == "liquid":
            titel, temp, gelb, rot, voll = _("Liquid"), fluessig, 40, 50, 60
            zusatz = "" if cpu_temp is None else f"CPU {round(cpu_temp)}°"
        else:
            warm = 80 if warm is None else warm
            titel, temp, gelb, rot, voll = "CPU", cpu_temp, warm - 20, warm, max(1, kritisch or 100)
            zusatz = fluessig_text
        if temp is not None:
            self._ausfall, self._letzte = 0, (art, temp)
        else:
            self._ausfall += 1
            if self._ausfall < AUSFALL and self._letzte is not None and self._letzte[0] == art:
                temp = self._letzte[1]
        fehlt = temp is None
        temp = None if fehlt else round(temp)       # drawn exactly as the key says
        werte = (titel, temp, zusatz, gelb, rot, voll)
        return werte, lambda: temperaturbild(self.aufloesung, *werte), fehlt

    def _eigenes_bild(self, pfad):
        if not pfad:
            raise LcdFehler("no_image")
        try:
            zustand = os.stat(pfad)
        except (OSError, ValueError, TypeError) as fehler:
            raise LcdFehler("no_image", str(getattr(fehler, "strerror", None) or fehler)) from None
        return (pfad, zustand.st_mtime_ns, zustand.st_size), lambda: _bilddatei(pfad, self.aufloesung)

    def _bereite(self, schluessel, malen):
        """Draws and encodes the picture unless it is one of the last."""
        schluessel = (self.aufloesung,) + schluessel
        if schluessel == self._schluessel:
            return
        self._schluessel = self._nutzlast = None
        bild = self._bilder.pop(schluessel, None)
        if bild is None:
            _importiere("PIL")
            bild = [_png(malen()), {}]
            ZAEHLER["gerendert"] += 1
        self._bilder[schluessel] = bild         # the dict is in the order of use
        self._nutzlast, self._schluessel = bild[0], schluessel
        self._vergiss_alte()

    def _vergiss_alte(self) -> None:
        """Drops the pictures that were not shown for the longest time, but never the current one."""
        umfang = sum(len(png) + sum(map(len, daten.values())) for png, daten in self._bilder.values())
        while len(self._bilder) > 1 and (len(self._bilder) > MERKE_BILDER or umfang > MERKE_BYTE):
            png, daten = self._bilder.pop(next(iter(self._bilder)))
            umfang -= len(png) + sum(map(len, daten.values()))

    def _merke_umwandlung(self, geraet) -> None:
        """Lets the driver convert each picture only once. Only for releases whose source was read: there the
        converters depend on nothing but the file and the rotation, and their result is only cut and sent."""
        def einmal(name, wandle):
            def umwandeln(datei, drehung):
                bild = self._bilder.get(self._schluessel)
                if bild is None:
                    return wandle(datei, drehung)
                daten = bild[1].get((name, drehung))
                if daten is None:
                    daten = bild[1][name, drehung] = bytes(wandle(datei, drehung))
                    self._vergiss_alte()
                return daten
            return umwandeln

        if self._version in SCHNELL_VERSIONEN:
            for name in UMWANDLER:
                wandle = getattr(geraet, name, None)
                if callable(wandle):
                    setattr(geraet, name, einmal(name, wandle))

    def _zeigen(self, schluessel, malen, grund, jetzt, neu) -> float:
        """Sends the picture when it changed or has to be repeated; returns the seconds until it has to be again."""
        auffrischen = self.modell.auffrischen
        if self._geraet is not None and self._gesendet is not None and not neu:
            alter = jetzt - self._gesendet
            gleich = (self.aufloesung,) + schluessel == self._schluessel
            grenze = auffrischen if gleich else TAKT
            if alter < grenze - 0.05:           # called early, for example woken by a signal
                return grenze - alter
        self._bereite(schluessel, malen)        # first, so that a missing font or picture costs no USB traffic
        if self._geraet is None:
            self._verbinden()
            self._bereite(schluessel, malen)    # the driver may know a better resolution
        helligkeit, drehung = grund
        if grund != self._grund:
            self._geraet.set_screen("lcd", "orientation", drehung)
            self._geraet.set_screen("lcd", "brightness", helligkeit)
            self._grund = grund
        self.gezeigt = True
        self._senden(drehung)
        ZAEHLER["gesendet"] += 1
        self._gesendet = jetzt
        return auffrischen

    def _senden(self, drehung):
        if self._schnell and self._version in SCHNELL_VERSIONEN:
            try:
                self._schnell_senden(drehung)
                return
            except Exception:
                self._schnell = False           # never again; the public way follows at once
        self._geraet.set_screen("lcd", "static", io.BytesIO(self._nutzlast))

    def _schnell_senden(self, drehung):
        """What KrakenZ3.set_screen("lcd", "static", …) of the releases in SCHNELL_VERSIONEN does, without its loops."""
        from PIL import Image
        geraet = self._geraet
        neue_firmware = False
        if self.usb_pid == 0x300E:
            geraet._get_fw_version()
            neue_firmware = geraet._fw[0] == 2
        schluessel = (self._schluessel, drehung, neue_firmware)
        if self._punkte is None or self._punkte[0] != schluessel:
            with Image.open(io.BytesIO(self._nutzlast)) as bild:
                self._punkte = schluessel, _bildpunkte(bild, drehung, neue_firmware)
        daten = self._punkte[1]
        geraet.device.clear_enqueued_reports()
        laenge = list(len(daten).to_bytes(4, "little"))
        if neue_firmware:
            for _mal in range(2):               # the driver sends it twice as well
                geraet._send_2023_data_fw2(daten, [0x06, 0x0, 0x0, 0x0] + laenge)
        else:
            geraet._send_data(daten, [0x02, 0x0, 0x0, 0x0] + laenge)

    # ------------------------------------------------------------ connection

    def _usb_geraet(self):
        """(directory of the USB device, its number on the bus), None when the cooler is not connected.

        The number changes with every plugging. Needs neither liquidctl nor access rights."""
        kandidaten = []
        for chip in hwmon.scan():
            if chip.usb == (NZXT, self.usb_pid):
                kandidaten.append(((chip.ort,), paths.ROOT + chip.geraet))
        if not kandidaten:                      # no kernel driver: look at the USB devices themselves
            basis = f"{paths.SYS}/bus/usb/devices"
            try:
                namen = sorted(n for n in os.listdir(basis) if ":" not in n)
            except OSError:
                namen = []
            for name in namen:
                if (lies(f"{basis}/{name}/idVendor"), lies(f"{basis}/{name}/idProduct")) == (
                        f"{NZXT:04x}", f"{self.usb_pid:04x}"):
                    orte = ("@" + name, _kurz(lies(f"{basis}/{name}/serial")))
                    kandidaten.append((orte, os.path.realpath(f"{basis}/{name}")))
        for orte, ordner in kandidaten:
            if self.ort is None or self.ort in orte:
                while len(ordner) > len(paths.SYS) and not os.path.exists(f"{ordner}/idVendor"):
                    ordner = os.path.dirname(ordner)
                return ordner, lies(f"{ordner}/devnum")
        return None

    def _passt(self, geraet) -> bool:
        """True when a driver object belongs to the device that geraet_id names."""
        if self.ort is None:
            return False
        if self.ort.startswith("@"):
            # hidraw: '/dev/hidraw3', a link into the USB tree; the libusb variant of hidapi: '1-5.2:1.0'
            adresse = str(getattr(geraet, "address", "") or "")
            pfad = os.path.realpath(f"{paths.SYS}/class/hidraw/{os.path.basename(adresse)}/device")
            return self.ort[1:] in pfad.split("/") or adresse.split(":")[0] == self.ort[1:]
        return _kurz(getattr(geraet, "serial_number", None)) == self.ort

    def _verbinden(self):
        """Opens the device. Raises LcdFehler or whatever liquidctl raises."""
        if self._usb_geraet() is None:          # do not load the packages for a cooler that is not there
            raise LcdFehler("lcd_unreachable", "not connected")
        treiber, self._version = lade_liquidctl("kraken3", self.modell.ab)
        gefunden = list(treiber.KrakenZ3.find_supported_devices())
        passend = [g for g in gefunden if g.product_id == self.usb_pid]
        genau = [g for g in passend if self._passt(g)]
        geraet = genau[0] if genau else passend[0] if len(passend) == 1 else None
        for anderes in gefunden:
            if anderes is not geraet:
                _schliesse(anderes)             # the driver opens the bulk part of every device it finds
        if geraet is None:
            raise LcdFehler("lcd_unreachable", "several identical devices" if passend else "not found by liquidctl")
        try:
            geraet.connect()
            if not any(chip.usb == (NZXT, self.usb_pid) for chip in hwmon.scan()):
                geraet.initialize()             # otherwise the kernel driver has done that
        except BaseException:
            _schliesse(geraet)
            raise
        self._merke_umwandlung(geraet)
        self._geraet = geraet
        aufloesung = getattr(geraet, "lcd_resolution", None)
        if aufloesung:
            self.aufloesung = tuple(aufloesung)

    def _ausschalten(self) -> float:
        """Mode "off": makes the panel dark once per plugging and resume, then leaves the device alone."""
        stand = self._usb_geraet()
        if stand is None:
            raise LcdFehler("lcd_unreachable", "not connected")
        if self._dunkel != (stand,):
            if self._geraet is None:
                self._verbinden()
            self._geraet.set_screen("lcd", "brightness", 0)
            self.trennen()
            self.gezeigt = False
            self._schluessel = self._nutzlast = None
            self._dunkel = (stand,)
        return RUHE

    def _gescheitert(self, code, detail, jetzt) -> float:
        self.trennen()
        self.status = {"state": "error", "code": code, "detail": detail}
        if code == "no_font":
            _vergiss_schriften()                # it may be installed by the next attempt
        pause = _PAUSEN.get(code, PAUSE_GERAET)
        self._pause_bis = jetzt + pause
        return pause


def zuruecksetzen(eintrag) -> None:
    """--restore-fans after an unclean end: no old picture stays on the panel. Raises LcdFehler when that failed."""
    try:
        hersteller, produkt = (int(teil, 16) for teil in str(eintrag["usb"]).split(":"))
        ort = eintrag.get("ort")
        ende = "" if not ort else ort if ort.startswith("@") else "#" + ort
        if hersteller != NZXT:
            raise ValueError(eintrag["usb"])
        lcd = Lcd(f"lcd@usb-{hersteller:04x}:{produkt:04x}{ende}", produkt)
    except (KeyError, TypeError, ValueError, AttributeError) as fehler:
        raise LcdFehler("lcd_unreachable", f"invalid record: {fehler}") from None
    lcd.gezeigt = True
    lcd.beenden()
    if lcd.gezeigt:
        raise LcdFehler(lcd.status["code"], lcd.status["detail"])
