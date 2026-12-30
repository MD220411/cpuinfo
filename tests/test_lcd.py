"""cooling/lcd.py with a stand-in for liquidctl in the fixture's own venv: no test ever reaches a real cooler."""

from __future__ import annotations

import io
import os
import sys
import unittest
import zlib
from unittest import mock

from . import fake

try:
    from PIL import Image, ImageFont
    SCHRIFT = isinstance(ImageFont.load_default(20), getattr(ImageFont, "FreeTypeFont", ()))
except (ImportError, OSError, TypeError):
    Image, SCHRIFT = None, False
mit_pillow = unittest.skipUnless(SCHRIFT, "Pillow 10.1 with FreeType is not installed")

SERIE = "SERIAL0001"            # the Kraken of the fixture
ORT = f"{zlib.crc32(SERIE.encode()):08x}"
KENNUNG = f"kraken2023@usb-1e71:300e#{ORT}"
USB = "sys/devices/pci0000:00/0000:00:14.0/usb1/1-13/1-13.1"

# Same class, method and attribute names as liquidctl 1.14 to 1.16; everything sent ends up in RUFE.
KRAKEN3 = '''
RUFE = []           # (serial number, method, arguments …)
GERAETE = []        # (product id, serial number) that are plugged in
FEHLER = {}         # "find", "connect" or a mode of set_screen -> exception to raise
FIRMWARE = [2, 0, 0]


class Bulk:
    def __init__(self, geraet):
        self.geraet = geraet

    def close(self):
        RUFE.append((self.geraet.serial_number, "bulk close"))


class Hid:
    def clear_enqueued_reports(self):
        pass


class KrakenZ3:
    def __init__(self, product_id, serial_number):
        self.product_id, self.serial_number, self.address, self.port = product_id, serial_number, "/dev/hidraw7", None
        self.lcd_resolution = {0x3008: (320, 320), 0x300e: (240, 240), 0x3014: (240, 240)}.get(product_id, (640, 640))
        self.bulk_device, self.device, self._fw = Bulk(self), Hid(), None

    @classmethod
    def find_supported_devices(cls, **kwargs):
        if "find" in FEHLER:
            raise FEHLER["find"]
        return [cls(*geraet) for geraet in GERAETE]

    def connect(self, **kwargs):
        if "connect" in FEHLER:
            raise FEHLER["connect"]
        RUFE.append((self.serial_number, "connect"))
        return self

    def disconnect(self, **kwargs):
        RUFE.append((self.serial_number, "disconnect"))

    def initialize(self, direct_access=False, **kwargs):
        RUFE.append((self.serial_number, "initialize", direct_access))

    def set_screen(self, channel, mode, value, **kwargs):
        assert channel == "lcd"
        if mode in FEHLER:
            raise FEHLER[mode]
        if mode == "static" and hasattr(value, "read"):
            value = value.read()
        RUFE.append((self.serial_number, mode, value))

    def _get_fw_version(self, clear_reports=True):
        if "firmware" in FEHLER:
            raise FEHLER["firmware"]
        self._fw = tuple(FIRMWARE)

    def _send_data(self, data, bulk_info):
        if "schnell" in FEHLER:
            raise FEHLER["schnell"]
        RUFE.append((self.serial_number, "data", bytes(data), bytes(bulk_info)))

    def _send_2023_data_fw2(self, data, bulk_info):
        self._send_data(data, bulk_info)
'''


class Uhr:
    def __init__(self):
        self.jetzt = 5000.0

    def __call__(self):
        return self.jetzt


@unittest.skipUnless(sys.platform.startswith("linux"), "the package runs on Linux only")
class Basis(fake.Maschine):
    MASCHINE = "intel_nvidia_kraken"
    NUR = ("base", "cooling")
    VERSION = "1.15.0"
    CPU = {"mode": "cpu", "image": None, "brightness": 80, "rotation": 90}
    AUS = dict(CPU, mode="off")

    def setUp(self):
        super().setUp()
        from cpuinfo import hwmon, i18n, paths
        from cpuinfo.cooling import lcd
        self.modul = lcd
        vorher = i18n.SPRACHE
        i18n.setze_sprache("en")
        self.addCleanup(i18n.setze_sprache, vorher)
        pfade, module = list(sys.path), {n: m for n, m in sys.modules.items() if n.split(".")[0] == "liquidctl"}

        def zurueck():
            sys.path[:] = pfade
            self.vergiss("liquidctl")
            sys.modules.update(module)
        self.addCleanup(zurueck)
        self.vergiss("liquidctl")
        hwmon.scan(neu=True)
        self.venv = os.path.join(paths.daten_dir(), "venv")[len(self.wurzel) + 1:]
        self.pakete = f"{self.venv}/lib/python{sys.version_info[0]}.{sys.version_info[1]}/site-packages"
        self.uhr = Uhr()

    @staticmethod
    def vergiss(paket):
        for name in [n for n in sys.modules if n.split(".")[0] == paket]:
            del sys.modules[name]

    def installiere(self, wo=None, version=None, kraken3=KRAKEN3):
        wo = wo or self.pakete
        self.aendere(f"{wo}/liquidctl/__init__.py", f"__version__ = '{version or self.VERSION}'")
        self.aendere(f"{wo}/liquidctl/driver/__init__.py", "")
        if kraken3 is not None:
            self.aendere(f"{wo}/liquidctl/driver/kraken3.py", kraken3)

    def treiber(self, *geraete):
        """Installs the stand-in and returns its module kraken3; default: the cooler of the fixture."""
        self.installiere()
        modul, _version = self.modul.lade_liquidctl("kraken3", (1, 14))
        self.assertTrue(modul.__file__.startswith(self.wurzel))
        modul.GERAETE[:] = geraete or [(0x300E, SERIE)]
        return modul

    def lcd(self, kennung=KENNUNG, pid=0x300E, **kw):
        return self.modul.Lcd(kennung, pid, None, uhr=self.uhr, **kw)

    def schritt(self, lcd, einst=None, cpu=46.2, fluessig=29.4, weiter=0.0):
        self.uhr.jetzt += weiter
        return lcd.schritt(einst or self.CPU, cpu, fluessig, 80, 100)

    def fehlercode(self, lcd):
        self.assertEqual(lcd.status["state"], "error", lcd.status)
        return lcd.status["code"]

    @staticmethod
    def arten(treiber):
        """What was called since the last question, without the serial number."""
        rufe = [ruf[1] if ruf[1] in ("static", "data") else " ".join(map(str, ruf[1:])) for ruf in treiber.RUFE]
        treiber.RUFE.clear()
        return rufe


VERBUNDEN = ["connect", "orientation 90", "brightness 80", "static"]
GETRENNT = ["disconnect", "bulk close"]


@mit_pillow
class Bilder(Basis):

    def setUp(self):
        super().setUp()
        self.zaehler = dict(self.modul.ZAEHLER)

    def gezaehlt(self):
        """(pictures drawn, pictures sent) since the last question."""
        vorher, self.zaehler = self.zaehler, dict(self.modul.ZAEHLER)
        return tuple(self.zaehler[k] - vorher[k] for k in ("gerendert", "gesendet"))

    def test_unchanged_picture_is_only_sent_again(self):
        treiber, lcd = self.treiber(), self.lcd()
        self.assertEqual(self.schritt(lcd), 2.0)
        self.assertEqual((lcd.status, lcd.gezeigt), ({"state": "ok"}, True))
        erstes = treiber.RUFE[-1][2]
        self.assertEqual(self.arten(treiber), VERBUNDEN)
        self.assertEqual(self.gezaehlt(), (1, 1))
        with Image.open(io.BytesIO(erstes)) as bild:
            self.assertEqual((bild.format, bild.size), ("PNG", (240, 240)))
        for cpu, fluessig in ((46.4, 29.0), (45.6, 28.6), (46.0, 29.49)):       # the same whole degrees
            self.assertEqual(self.schritt(lcd, cpu=cpu, fluessig=fluessig, weiter=2.0), 2.0)
            self.assertEqual(treiber.RUFE[-1][2], erstes)
        self.assertEqual(self.arten(treiber), ["static"] * 3, "brightness and rotation are sent once")
        self.assertEqual(self.gezaehlt(), (0, 3))
        self.schritt(lcd, cpu=47, weiter=2.0)
        self.assertNotEqual(treiber.RUFE[-1][2], erstes)
        self.assertEqual(self.gezaehlt(), (1, 1))

    def test_nothing_is_sent_too_early(self):
        treiber, lcd = self.treiber(), self.lcd()
        self.schritt(lcd)
        self.arten(treiber)
        self.assertAlmostEqual(self.schritt(lcd, weiter=0.5), 1.5)
        self.assertAlmostEqual(self.schritt(lcd, cpu=60, weiter=0.5), 1.0)
        self.assertEqual((self.arten(treiber), self.gezaehlt()), ([], (1, 1)))
        # changed settings are visible at once
        self.schritt(lcd, dict(self.CPU, brightness=30), weiter=0.1)
        self.assertEqual(self.arten(treiber), ["orientation 90", "brightness 30", "static"])

    def test_large_panel(self):
        """640 px: an unchanged picture every 10 s, a changed one after 2 s."""
        self.aendere(f"{USB}/idProduct", "3012")
        self.neu_suchen()
        treiber = self.treiber((0x3012, SERIE))
        lcd = self.lcd(f"kraken2024elite@usb-1e71:3012#{ORT}", 0x3012)
        zeiten = []
        for sekunde in range(24):
            self.schritt(lcd, cpu=50 if sekunde < 21 else 60, weiter=1)
            zeiten += [sekunde] * self.arten(treiber).count("static")
        self.assertEqual(zeiten, [0, 10, 20, 22])
        self.assertEqual(self.gezaehlt(), (2, 4))

    def neu_suchen(self):
        from cpuinfo import hwmon
        hwmon.scan(neu=True)

    def test_modes_and_colours(self):
        lcd = self.lcd()
        werte, _malen, fehlt = lcd._anzeige("cpu", 81.6, 30.2, 80, 100)
        self.assertEqual((werte, fehlt), (("CPU", 82, "Liquid 30°", 60, 80, 100), False))
        self.assertEqual(lcd._anzeige("liquid", 81.6, 30.2, 80, 100)[0], ("Liquid", 30, "CPU 82°", 40, 50, 60))
        self.assertEqual(lcd._anzeige("cpu", 50, None, None, None)[0], ("CPU", 50, "", 60, 80, 100))
        from cpuinfo import i18n
        i18n.setze_sprache("de")
        self.assertEqual(lcd._anzeige("liquid", None, 30.2, 80, 100)[0][0], "Kühlmittel")
        mitte = {}
        for temp in (30, 65, 85, None):
            bild = self.modul.temperaturbild(240, "CPU", temp, "", 60, 80, 100)
            mitte[temp] = bild.getpixel((45, 190))      # the start of the ring at the lower left
        self.assertEqual(mitte, {30: (60, 210, 120), 65: (255, 190, 40), 85: (255, 70, 60), None: (45, 45, 50)})

    def test_picture_sizes(self):
        """Nothing but the ring lies near the edge of the circle, at every size and with long texts."""
        for groesse in (240, 320, 640, (320, 240)):
            for titel, temp, zusatz in (("CPU", 100, "Kühlmittel 100°"), ("Kühlmittel", -12, "CPU 100°"),
                                        ("A very long title indeed", None, "and a second line that is too long")):
                with self.subTest(groesse=groesse, titel=titel):
                    bild = self.modul.temperaturbild(groesse, titel, temp, zusatz, 101, 102, 100)
                    breite, hoehe = (groesse, groesse) if isinstance(groesse, int) else groesse
                    self.assertEqual(bild.size, (breite, hoehe))
                    kante = min(breite, hoehe)
                    aussen = 0
                    daten = bild.load()
                    for y in range(0, hoehe, 2):
                        for x in range(0, breite, 2):
                            r = ((x + 0.5 - breite / 2) ** 2 + (y + 0.5 - hoehe / 2) ** 2) ** 0.5 * 240 / kante
                            if 96.5 < r and daten[x, y] not in ((0, 0, 0), (45, 45, 50), (60, 210, 120)):
                                aussen += r < 97.5 or r > 109.5
                    self.assertEqual(aussen, 0)

    def test_missing_sensor(self):
        treiber, lcd = self.treiber(), self.lcd()
        self.schritt(lcd)
        for _ in range(2):
            self.schritt(lcd, cpu=None, weiter=2)
            self.assertEqual(lcd.status, {"state": "ok"})
        self.assertEqual(self.gezaehlt(), (1, 3), "the last value stays for a moment")
        self.schritt(lcd, cpu=None, weiter=2)
        self.assertEqual((self.fehlercode(lcd), self.gezaehlt()), ("sensor_lost", (1, 1)))
        self.assertEqual(self.arten(treiber).count("connect"), 1)
        self.schritt(lcd, cpu=50, weiter=2)
        self.assertEqual(lcd.status, {"state": "ok"})

    def test_own_picture(self):
        datei = self.pfad("tmp/picture.png")
        Image.new("RGBA", (400, 200), (200, 0, 0, 255)).save(datei)
        einst = dict(self.CPU, mode="image", image=datei)
        treiber, lcd = self.treiber(), self.lcd()
        self.schritt(lcd, einst)
        for _ in range(3):
            self.schritt(lcd, einst, weiter=2)
        with Image.open(io.BytesIO(treiber.RUFE[-1][2])) as bild:
            self.assertEqual((bild.size, bild.getpixel((5, 5))), ((240, 240), (200, 0, 0)))
        self.assertEqual(self.gezaehlt(), (1, 4), "loaded once")
        Image.new("RGBA", (100, 100), (0, 0, 200, 0)).save(datei)       # fully transparent: black
        self.schritt(lcd, einst, weiter=2)
        with Image.open(io.BytesIO(treiber.RUFE[-1][2])) as bild:
            self.assertEqual(bild.getpixel((5, 5)), (0, 0, 0))
        self.assertEqual(self.gezaehlt(), (1, 1))

    def test_bad_picture(self):
        self.aendere("tmp/text.png", "this is not a picture")
        treiber = self.treiber()
        for wert in (None, "", self.pfad("tmp/missing.png"), self.pfad("tmp/text.png"), self.pfad("tmp"), "a\0b"):
            with self.subTest(wert=wert):
                lcd = self.lcd()
                self.assertEqual(self.schritt(lcd, dict(self.CPU, mode="image", image=wert)), 10.0)
                self.assertEqual((self.fehlercode(lcd), lcd.gezeigt), ("no_image", False))
        self.assertEqual(self.arten(treiber), [], "no USB traffic for a picture that cannot be read")

    def test_fonts(self):
        """Search order below /usr/share/fonts, then fontconfig, then Pillow's own, else no_font."""
        modul = self.modul
        echt = modul._schrift(20)
        self.assertEqual(modul._schriftdatei(), (None, False))
        self.assertTrue(hasattr(echt, "getbbox"))

        def suche():
            modul._vergiss_schriften()
            return modul._schriftdatei()
        self.aendere("fake/run/fc-match", self.pfad("usr/other/Some-Bold.otf"))
        self.assertEqual(suche(), (self.pfad("usr/other/Some-Bold.otf"), True))
        self.aendere("usr/share/fonts/z/LiberationSans-Bold.ttf", "")
        self.aendere("usr/share/fonts/a/b/DejaVuSans-Bold.ttf", "")
        self.assertEqual(suche(), (self.pfad("usr/share/fonts/a/b/DejaVuSans-Bold.ttf"), False))
        self.assertTrue(modul._schrift(20), "an unreadable font file falls back to Pillow's own")
        self.entferne("usr/share/fonts")
        self.entferne("fake/run/fc-match")
        treiber, lcd = self.treiber(), self.lcd()
        self.addCleanup(setattr, ImageFont, "load_default", ImageFont.load_default)
        ImageFont.load_default = lambda *a: object()         # the bitmap font of an old Pillow
        modul._vergiss_schriften()
        self.assertEqual(self.schritt(lcd), 300.0)
        self.assertEqual(lcd.status, {"state": "error", "code": "no_font", "detail": "DejaVu Sans"})
        self.assertEqual((self.arten(treiber), lcd.gezeigt), ([], False))

    def test_wrong_settings_do_not_matter(self):
        treiber, lcd = self.treiber(), self.lcd()
        self.schritt(lcd, {"mode": None, "brightness": "bright", "rotation": 45})
        self.assertEqual(self.arten(treiber), ["connect", "orientation 0", "brightness 60", "static"])

    def test_usb_error_and_recovery(self):
        treiber, lcd = self.treiber(), self.lcd()
        self.schritt(lcd)
        self.arten(treiber)
        treiber.FEHLER["static"] = OSError("read error")
        self.assertEqual(self.schritt(lcd, weiter=2), 10.0)
        self.assertEqual((self.fehlercode(lcd), lcd.status["detail"]), ("lcd_unreachable", "read error"))
        self.assertEqual(self.arten(treiber), GETRENNT)
        treiber.FEHLER.clear()
        self.assertAlmostEqual(self.schritt(lcd, weiter=4), 6.0)
        self.assertEqual(self.arten(treiber), [])
        self.schritt(lcd, weiter=6)
        self.assertEqual((self.arten(treiber), lcd.status), (VERBUNDEN, {"state": "ok"}))
        self.assertEqual(self.gezaehlt(), (1, 2), "the picture itself was still good")

    def test_permission(self):
        for fehler in (PermissionError(13, "Permission denied"), OSError("open failed: Permission denied"),
                       ValueError("The device has no langid (permission issue, no string descriptors supported ...)")):
            with self.subTest(fehler=fehler):
                treiber, lcd = self.treiber(), self.lcd()
                treiber.FEHLER["connect"] = fehler
                self.schritt(lcd)
                self.assertEqual(self.fehlercode(lcd), "no_permission")
                self.assertEqual(self.arten(treiber), GETRENNT)
                treiber.FEHLER.clear()

    def test_resume(self):
        treiber, lcd = self.treiber(), self.lcd()
        self.schritt(lcd)
        lcd.trennen()
        self.arten(treiber)
        self.schritt(lcd, weiter=1)
        self.assertEqual(self.arten(treiber), VERBUNDEN)


@mit_pillow
class SchnellerWeg(Basis):

    def erwartete_punkte(self, png, drehung, rgb565):
        """What the two loops of liquidctl build."""
        with Image.open(io.BytesIO(png)) as bild:
            punkte = bild.convert("RGB").resize((240, 240)).rotate(-drehung).tobytes()
        aus = bytearray()
        for i in range(0, len(punkte), 3):
            r, g, b = punkte[i:i + 3]
            if rgb565:
                aus += bytes(((r >> 3 << 3) | (g >> 2 >> 3), ((g >> 2) & 7) << 5 | (b >> 3)))
            else:
                aus += bytes((r, g, b, 0))
        return bytes(aus)

    def test_off_by_default(self):
        treiber = self.treiber()
        self.schritt(self.lcd())
        self.assertNotIn("data", self.arten(treiber))

    def test_same_bytes_as_liquidctl(self):
        treiber = self.treiber()
        for firmware, rgb565, mal in ((2, True, 2), (1, False, 1)):
            for drehung in (0, 90):
                with self.subTest(firmware=firmware, drehung=drehung):
                    treiber.FIRMWARE[0] = firmware
                    treiber.RUFE.clear()
                    lcd = self.lcd(schnell=True)
                    self.schritt(lcd, dict(self.CPU, rotation=drehung))
                    gesendet = [ruf for ruf in treiber.RUFE if ruf[1] == "data"]
                    self.assertEqual(len(gesendet), mal)
                    daten = self.erwartete_punkte(lcd._nutzlast, drehung, rgb565)
                    kopf = bytes((6 if rgb565 else 2, 0, 0, 0)) + len(daten).to_bytes(4, "little")
                    self.assertTrue(gesendet[0][2] == daten)
                    self.assertEqual(gesendet[0][3], kopf)

    def test_falls_back_for_good(self):
        treiber, lcd = self.treiber(), self.lcd(schnell=True)
        treiber.FEHLER["schnell"] = AttributeError("renamed")
        self.schritt(lcd)
        self.assertEqual((self.arten(treiber), lcd.status), (VERBUNDEN, {"state": "ok"}))
        treiber.FEHLER.clear()
        self.schritt(lcd, weiter=2)
        self.assertEqual(self.arten(treiber), ["static"])

    def test_unknown_release(self):
        self.VERSION = "1.17.0"
        treiber = self.treiber()
        self.schritt(self.lcd(schnell=True))
        self.assertNotIn("data", self.arten(treiber))


@mit_pillow
class Gemerkt(Basis):
    """The driver converts a picture only once, and the display still gets the bytes that liquidctl makes."""
    WANDLER = '''
UMGEWANDELT = []


def _prepare_static_file_rgb16(self, path, rotation):
    UMGEWANDELT.append(rotation)
    return [(byte + rotation) % 256 for byte in path.read()]


def _set_screen(self, channel, mode, value, **kwargs):
    if mode == "static":
        value = bytes(self._prepare_static_file_rgb16(value, kwargs.get("rotation", 0)))
    RUFE.append((self.serial_number, mode, value))


KrakenZ3._prepare_static_file_rgb16, KrakenZ3.set_screen = _prepare_static_file_rgb16, _set_screen
'''

    def installiere(self, wo=None, version=None, kraken3=KRAKEN3 + WANDLER):
        super().installiere(wo, version, kraken3)

    def bilder(self, treiber, lcd, *grade):
        """Shows the temperatures one after the other; returns what the display got."""
        treiber.RUFE.clear()
        for cpu in grade:
            self.schritt(lcd, cpu=cpu, weiter=2.0)
        self.assertEqual(lcd.status, {"state": "ok"})
        return [ruf[2] for ruf in treiber.RUFE if ruf[1] == "static"]

    def test_same_bytes_converted_once(self):
        treiber, lcd = self.treiber(), self.lcd()
        gesendet = self.bilder(treiber, lcd, 50, 51, 50, 50, 51)
        self.assertEqual(len(treiber.UMGEWANDELT), 2)
        self.assertEqual([gesendet.index(daten) for daten in gesendet], [0, 1, 0, 0, 1])
        self.assertTrue(all(type(daten) is bytes for daten in gesendet))
        self.VERSION = "1.17.0"             # a release whose source nobody has read: the driver does everything
        self.vergiss("liquidctl")
        treiber, lcd = self.treiber(), self.lcd()
        self.assertEqual(self.bilder(treiber, lcd, 50, 51, 50, 50, 51), gesendet)
        self.assertEqual(len(treiber.UMGEWANDELT), 5)

    def test_old_pictures_are_dropped(self):
        treiber, lcd = self.treiber(), self.lcd()
        self.bilder(treiber, lcd, *range(30, 31 + self.modul.MERKE_BILDER))
        self.assertEqual(len(lcd._bilder), self.modul.MERKE_BILDER)
        treiber.UMGEWANDELT.clear()
        self.bilder(treiber, lcd, 31)       # the oldest one that is left
        self.assertEqual(treiber.UMGEWANDELT, [])
        self.bilder(treiber, lcd, 30)
        self.assertEqual(len(treiber.UMGEWANDELT), 1)

    def test_little_memory(self):
        with mock.patch.object(self.modul, "MERKE_BYTE", 1):
            treiber, lcd = self.treiber(), self.lcd()
            self.assertEqual(len(self.bilder(treiber, lcd, 50, 51, 50)), 3)
            self.assertEqual((len(lcd._bilder), len(treiber.UMGEWANDELT)), (1, 3))

    def test_after_replugging(self):
        """A new driver object converts again: its converter may be another one."""
        treiber, lcd = self.treiber(), self.lcd()
        erstes = self.bilder(treiber, lcd, 50)
        treiber.FEHLER["static"] = OSError("unplugged")
        self.schritt(lcd, weiter=2.0)
        treiber.FEHLER.clear()
        treiber.RUFE.clear()
        self.schritt(lcd, cpu=50, weiter=60.0)
        self.assertEqual([ruf[2] for ruf in treiber.RUFE if ruf[1] == "static"], erstes)


class PillowSperre:
    """An import hook that notes and refuses every import of Pillow."""

    def __init__(self):
        self.versuche = []

    def find_spec(self, name, pfad=None, ziel=None):
        if name.split(".")[0] == "PIL":
            self.versuche.append(name)
            raise ModuleNotFoundError(f"No module named '{name}'", name="PIL")
        return None


class OhnePillow(Basis):

    def setUp(self):
        super().setUp()
        self.sperre = PillowSperre()
        module = {n: m for n, m in sys.modules.items() if n.split(".")[0] == "PIL"}
        self.vergiss("PIL")
        sys.meta_path.insert(0, self.sperre)

        def zurueck():
            sys.meta_path.remove(self.sperre)
            self.vergiss("PIL")
            sys.modules.update(module)
            self.modul._vergiss_schriften()
        self.addCleanup(zurueck)

    def test_off_is_sent_once(self):
        treiber, lcd = self.treiber(), self.lcd()
        self.assertEqual(self.schritt(lcd, self.AUS), 10.0)
        self.assertEqual(self.arten(treiber), ["connect", "brightness 0"] + GETRENNT)
        for _ in range(5):
            self.assertEqual(self.schritt(lcd, self.AUS, weiter=10), 10.0)
        self.assertEqual(self.arten(treiber), [])
        lcd.trennen()                               # after resume
        self.schritt(lcd, self.AUS, weiter=1)
        self.assertEqual(self.arten(treiber), ["connect", "brightness 0"] + GETRENNT)
        self.assertEqual((lcd.status, lcd.gezeigt, self.sperre.versuche), ({"state": "ok"}, False, []))

    def test_off_again_after_replugging(self):
        self.aendere(f"{USB}/devnum", 7)
        treiber, lcd = self.treiber(), self.lcd()
        self.schritt(lcd, self.AUS)
        self.arten(treiber)
        self.aendere(f"{USB}/devnum", 9)
        self.schritt(lcd, self.AUS, weiter=10)
        self.assertEqual(self.arten(treiber), ["connect", "brightness 0"] + GETRENNT)

    def test_off_keeps_trying(self):
        treiber, lcd = self.treiber(), self.lcd()
        treiber.FEHLER["brightness"] = OSError("busy")
        self.schritt(lcd, self.AUS)
        self.assertEqual(self.fehlercode(lcd), "lcd_unreachable")
        treiber.FEHLER.clear()
        self.arten(treiber)
        self.schritt(lcd, self.AUS, weiter=10)
        self.assertEqual(self.arten(treiber), ["connect", "brightness 0"] + GETRENNT)
        self.assertEqual(lcd.status, {"state": "ok"})

    def test_pillow_missing(self):
        treiber, lcd = self.treiber(), self.lcd()
        self.assertEqual(self.schritt(lcd), 300.0)
        self.assertEqual((self.fehlercode(lcd), self.arten(treiber)), ("pillow_missing", []))
        # liquidctl's own Kraken module needs it too, also for mode "off"
        self.vergiss("liquidctl")
        self.installiere(kraken3="from PIL import Image")
        self.schritt(lcd, self.AUS)
        self.assertEqual(self.fehlercode(lcd), "pillow_missing")

    def test_stop_leaves_a_dark_panel_dark(self):
        treiber, lcd = self.treiber(), self.lcd()
        self.schritt(lcd, self.AUS)
        self.arten(treiber)
        lcd.beenden()
        self.assertEqual(self.arten(treiber), [])


class Pakete(Basis):
    """Where liquidctl comes from, and what the user is told when that does not work."""

    def code(self, lcd=None):
        lcd = lcd or self.lcd()
        self.assertIn(self.schritt(lcd, self.AUS), (10.0, 300.0))
        return self.fehlercode(lcd)

    def test_venv_wins(self):
        """An older liquidctl of the distribution later on the path does not count."""
        self.installiere("usr/lib/python3/dist-packages", "1.13.0")
        sys.path.insert(0, self.pfad("usr/lib/python3/dist-packages"))
        self.assertEqual(self.code(), "liquidctl_old")
        self.vergiss("liquidctl")
        self.installiere(version="1.16.0")
        treiber, version = self.modul.lade_liquidctl("kraken3", (1, 16))
        self.assertEqual((sys.path[0], version), (self.pfad(self.pakete), (1, 16, 0)))
        self.assertTrue(treiber.__file__.startswith(self.pfad(self.pakete)))
        self.modul.venv_einhaengen()
        self.assertEqual(sys.path.count(self.pfad(self.pakete)), 1)

    def test_missing(self):
        """Without a stand-in in the fixture a really installed liquidctl is not loaded either."""
        self.assertEqual(self.code(), "liquidctl_missing")
        fremd = os.path.join(self.wurzel + "-outside", "liquidctl")
        os.makedirs(fremd)
        self.addCleanup(fake.loesche, os.path.dirname(fremd))
        with open(os.path.join(fremd, "__init__.py"), "w", encoding="utf-8") as datei:
            datei.write("raise SystemExit('loaded a package from outside the fixture')")
        sys.path.insert(0, os.path.dirname(fremd))
        self.assertEqual(self.code(), "liquidctl_missing")

    def test_too_old(self):
        self.VERSION = "1.14.0"
        self.treiber()
        self.aendere(f"{USB}/idProduct", "3012")
        from cpuinfo import hwmon
        hwmon.scan(neu=True)
        lcd = self.lcd(f"x@usb-1e71:3012#{ORT}", 0x3012)
        self.assertEqual((self.code(lcd), lcd.status["detail"]), ("liquidctl_old", "1.14.0 < 1.15"))
        self.vergiss("liquidctl")
        self.installiere(version="1.15.0", kraken3=None)
        os.unlink(self.pfad(f"{self.pakete}/liquidctl/driver/kraken3.py"))
        self.assertEqual(self.code(self.lcd(f"x@usb-1e71:3012#{ORT}", 0x3012)), "liquidctl_old")

    def test_stale(self):
        """Compiled for another Python, a missing dependency, a venv of another Python version."""
        for text in ("raise ImportError('undefined symbol: _Py_Foo')", "import hid_of_another_python",
                     "raise SyntaxError('x')"):
            with self.subTest(text=text):
                self.vergiss("liquidctl")
                self.installiere(kraken3=text)
                self.assertEqual(self.code(), "deps_stale")
        self.vergiss("liquidctl")
        self.installiere()
        self.aendere(f"{self.venv}/pyvenv.cfg", "home = /usr/bin\nversion = 3.1.4")
        lcd = self.lcd()
        self.assertEqual(self.code(lcd), "deps_stale")
        self.assertIn("3.1.4", lcd.status["detail"])
        self.aendere(f"{self.venv}/pyvenv.cfg", f"version = {sys.version_info[0]}.{sys.version_info[1]}.0")
        self.assertTrue(self.modul.venv_einhaengen())

    def test_repair_is_noticed_when_settings_change(self):
        lcd = self.lcd()
        self.assertEqual(self.code(lcd), "liquidctl_missing")
        treiber = self.treiber()
        self.assertEqual(self.schritt(lcd, self.AUS, weiter=100), 200.0)
        self.assertEqual(self.schritt(lcd, dict(self.AUS, brightness=1)), 10.0)
        self.assertEqual((lcd.status, len(self.arten(treiber))), ({"state": "ok"}, 4))

    def test_not_plugged_in(self):
        """Without the cooler nothing is imported at all."""
        self.installiere()
        self.entferne("sys/class/hwmon")
        from cpuinfo import hwmon
        hwmon.scan(neu=True)
        lcd = self.lcd()
        self.assertEqual((self.code(lcd), lcd.status["detail"]), ("lcd_unreachable", "not connected"))
        self.assertNotIn("liquidctl", sys.modules)

    def test_version_numbers(self):
        for text, zahlen in (("1.15.0", (1, 15, 0)), ("1.16.0.dev3+g12ab", (1, 16, 0)), ("1.14.0rc1", (1, 14)),
                             ("unknown", ()), ("", ()), (None, ())):
            self.assertEqual(self.modul._version(text), zahlen)


class Auswahl(Basis):
    """Which device is opened, and that all others are closed again."""

    def test_by_serial_number(self):
        treiber = self.treiber((0x3008, "Z"), (0x300E, "OTHER"), (0x300E, SERIE))
        self.schritt(self.lcd(), self.AUS)
        self.assertEqual({ruf[0] for ruf in treiber.RUFE if ruf[1] not in GETRENNT}, {SERIE})
        self.assertEqual({ruf[0] for ruf in treiber.RUFE if ruf[1] == "bulk close"}, {"Z", "OTHER", SERIE})

    def test_undecidable(self):
        treiber = self.treiber((0x300E, "A"), (0x300E, "B"))
        lcd = self.lcd()
        self.schritt(lcd, self.AUS)
        self.assertEqual(self.fehlercode(lcd), "lcd_unreachable")
        self.assertNotIn("connect", self.arten(treiber))

    def test_only_one_there(self):
        """An unreadable serial number does not matter with one device."""
        treiber = self.treiber((0x300E, ""))
        self.schritt(self.lcd(), self.AUS)
        self.assertIn("brightness 0", self.arten(treiber))

    def test_another_cooler_of_the_same_model(self):
        """The settings belong to one cooler, not to whatever is plugged in now."""
        treiber = self.treiber()
        lcd = self.lcd("kraken2023@usb-1e71:300e#00000000")
        self.schritt(lcd, self.AUS)
        self.assertEqual((self.fehlercode(lcd), self.arten(treiber)), ("lcd_unreachable", []))

    def test_without_kernel_driver(self):
        """Kraken 2024 Plus: found through its USB device, by port when it has no serial number; initialised here."""
        geraet = "sys/devices/pci0000:00/0000:00:14.0/usb1/1-9"
        for datei, wert in (("idVendor", "1e71"), ("idProduct", "3014"), ("devnum", "4")):
            self.aendere(f"{geraet}/{datei}", wert)
        self.verknuepfe("sys/bus/usb/devices/1-9", f"../../../{geraet[4:]}")
        self.verknuepfe("sys/bus/usb/devices/1-9:1.0", f"../../../{geraet[4:]}")
        self.aendere(f"{geraet}/1-9:1.0/0003:1E71:3014.0001/uevent", "")
        self.verknuepfe("sys/class/hidraw/hidraw7/device", f"../../../{geraet[4:]}/1-9:1.0/0003:1E71:3014.0001")
        self.VERSION = "1.16.0"
        treiber = self.treiber((0x3014, "?"))
        for kennung in ("liquidctl@usb-1e71:3014@1-9", None):
            lcd = self.lcd(kennung, 0x3014)
            self.assertEqual(lcd._passt(treiber.KrakenZ3(0x3014, "?")), kennung is not None)
            self.schritt(lcd, self.AUS)
            self.assertEqual(self.arten(treiber), ["connect", "initialize False", "brightness 0"] + GETRENNT)
        lcd = self.lcd("liquidctl@usb-1e71:3014@1-8", 0x3014)
        self.schritt(lcd, self.AUS)
        self.assertEqual(lcd.status["detail"], "not connected")

    def test_unknown_model(self):
        with self.assertRaises(ValueError):
            self.lcd(None, 0x2007)


class Ende(Basis):
    """No old temperature stays on the panel."""

    def gezeigt(self, treiber, pid=0x300E):
        lcd = self.lcd()
        lcd._verbinden()
        lcd.gezeigt = True
        self.arten(treiber)
        return lcd

    def test_stop(self):
        treiber = self.treiber()
        for firmware, erwartet in (([1, 2, 0], ["liquid None"]), ([2, 0, 0], [])):
            with self.subTest(firmware=firmware):
                treiber.FIRMWARE[:] = firmware
                lcd = self.gezeigt(treiber)
                lcd.beenden()
                self.assertEqual((self.arten(treiber), lcd.gezeigt), (erwartet + GETRENNT, False))
                lcd.beenden()
                self.assertEqual(self.arten(treiber), [])

    def test_dark_when_the_driver_cannot(self):
        treiber = self.treiber()
        treiber.FIRMWARE[0] = 1
        for art in ("liquid", "firmware"):
            with self.subTest(art=art):
                lcd = self.gezeigt(treiber)
                treiber.FEHLER[art] = NotImplementedError()
                lcd.beenden()
                self.assertEqual((self.arten(treiber), lcd.gezeigt), (["brightness 0"] + GETRENNT, False))
                treiber.FEHLER.clear()

    def test_stop_never_raises(self):
        treiber = self.treiber()
        treiber.FIRMWARE[0] = 1
        lcd = self.gezeigt(treiber)
        treiber.FEHLER.update(liquid=OSError("gone"), brightness=OSError("gone"))
        lcd.beenden()
        self.assertEqual((self.fehlercode(lcd), lcd.gezeigt), ("lcd_unreachable", True))

    def test_record(self):
        """--restore-fans after a crash works from the record alone."""
        treiber = self.treiber()
        treiber.FIRMWARE[0] = 1
        eintrag = self.lcd().eintrag()
        self.assertEqual(eintrag, {"backend": "lcd", "usb": "1e71:300e", "ort": ORT})
        self.modul.zuruecksetzen(eintrag)
        self.assertEqual(self.arten(treiber), ["connect", "liquid None"] + GETRENNT)
        self.assertEqual(self.lcd("x@usb-1e71:300e@1-5.2").eintrag()["ort"], "@1-5.2")
        self.assertIsNone(self.lcd(None).eintrag()["ort"])

    def test_record_failures(self):
        treiber = self.treiber()
        fehler = self.modul.LcdFehler
        for eintrag in ({}, None, {"usb": "1e71"}, {"usb": "1e71:2007"}, {"usb": "0000:300e"},
                        {"usb": "1e71:300e", "ort": "00000000"}, {"usb": "1e71:300e", "ort": 5}):
            with self.subTest(eintrag=eintrag), self.assertRaises(fehler):
                self.modul.zuruecksetzen(eintrag)
        treiber.FEHLER["connect"] = OSError("open failed")
        with self.assertRaises(fehler) as fall:
            self.modul.zuruecksetzen({"usb": "1e71:300e", "ort": ORT})
        self.assertEqual((fall.exception.code, fall.exception.detail), ("lcd_unreachable", "open failed"))


if __name__ == "__main__":
    unittest.main()
