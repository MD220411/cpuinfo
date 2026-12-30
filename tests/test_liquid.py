"""cooling/liquid.py with a stand-in for liquidctl in the fixture's own venv: no test ever reaches a real device."""

from __future__ import annotations

import os
import subprocess
import sys
import unittest

from . import REPO, fake
from .test_lcd import Basis
from .test_regler import Regeln

# Same class, method and argument names as liquidctl 1.16; everything sent to a device ends up in the file RUFE.
TREIBER = '''
import json

DATEI = "WURZEL/fake/liquidctl.json"


class Geraet:
    KENNUNGEN = ()
    MODI = ()

    def __init__(self, vendor_id, product_id, serial_number, address):
        self.vendor_id, self.product_id, self.serial_number = vendor_id, product_id, serial_number
        self.address, self.port, self.offen = address, None, False

    @classmethod
    def lage(cls):
        with open(DATEI, encoding="utf-8") as datei:
            return json.load(datei)

    @classmethod
    def find_supported_devices(cls, **kwargs):
        return [cls(*geraet) for geraet in cls.lage()["geraete"] if geraet[1] in cls.KENNUNGEN]

    def ruf(self, name, *werte):
        if name in self.lage().get("fehler", ()):
            raise OSError(5, "hid error")
        assert self.offen or name == "connect", "not connected"
        with open(DATEI + ".log", "a", encoding="utf-8") as datei:
            datei.write(json.dumps([name, *werte]) + "\\n")

    def connect(self, **kwargs):
        self.ruf("connect")
        self.offen = True
        return self

    def disconnect(self, **kwargs):
        self.ruf("disconnect")
        self.offen = False

    def initialize(self, pump_mode=None, **kwargs):
        assert not kwargs and (pump_mode is None or pump_mode in self.MODI), pump_mode
        self.ruf("initialize", *([pump_mode] if pump_mode else []))

    def get_status(self, **kwargs):
        self.ruf("get_status")
        return [tuple(zeile) for zeile in self.lage().get("status", ())]

    def set_fixed_speed(self, channel, duty, **kwargs):
        self.ruf("set_fixed_speed", channel, duty)

    def set_speed_profile(self, channel, profile, **kwargs):
        self.ruf("set_speed_profile", channel, [list(punkt) for punkt in profile])
'''
KLASSEN = {
    "kraken3": "class KrakenZ3(Geraet):\n    KENNUNGEN = (0x3008, 0x300e, 0x300c, 0x3012, 0x3014)\n",
    "asetek": "class Hydro690Lc(Geraet):\n    KENNUNGEN = (0x0c02, 0x0c03, 0x0c07, 0x0c08, 0x0c09, 0x0c0a)\n",
    "asetek_pro": "class HydroPro(Geraet):\n    KENNUNGEN = (0x0c12, 0x0c13, 0x0c15)\n"
                  "    MODI = ('quiet', 'balanced', 'performance')\n",
    "hydro_platinum": "class HydroPlatinum(Geraet):\n    KENNUNGEN = (0x0c18, 0x0c22)\n"
                      "    MODI = ('quiet', 'balanced', 'extreme')\n",
    "lianli_uni": "class LianLiUni(Geraet):\n    KENNUNGEN = (0xa100, 0xa102)\n",
}
RUHIG = {"mode": "preset", "preset": "quiet"}


@unittest.skipUnless(sys.platform.startswith("linux"), "the package runs on Linux only")
class Liquid(Regeln):
    MASCHINE = "sbc_pwmfan_free"            # nothing that would be in the way
    GERAET = (0x1B1C, 0x0C09, "S1")
    STATUS = [["Liquid temperature", 31.5, "°C"], ["Fan speed", 900, "rpm"], ["Pump speed", 2400, "rpm"]]
    VERSION = "1.16.0"
    vergiss = staticmethod(Basis.vergiss)

    def setUp(self):
        super().setUp()
        from cpuinfo import paths
        from cpuinfo.cooling import liquid
        self.liquid = liquid
        pfade = list(sys.path)

        def zurueck():
            sys.path[:] = pfade
            self.vergiss("liquidctl")
        self.addCleanup(zurueck)
        self.vergiss("liquidctl")
        ordner = os.path.join(paths.daten_dir(), "venv")[len(self.wurzel) + 1:]
        self.pakete = f"{ordner}/lib/python{sys.version_info[0]}.{sys.version_info[1]}/site-packages/liquidctl"
        self.aendere(f"{self.pakete}/__init__.py", f"__version__ = '{self.VERSION}'")
        self.aendere(f"{self.pakete}/driver/__init__.py", "")
        self.aendere(f"{self.pakete}/driver/gemeinsam.py", TREIBER.replace("WURZEL", self.wurzel))
        for modul, klasse in KLASSEN.items():
            self.aendere(f"{self.pakete}/driver/{modul}.py", "from .gemeinsam import Geraet\n\n\n" + klasse)
        self.stecke(self.GERAET)

    def stecke(self, *geraete, **mehr):
        import json
        self.entferne("sys/bus/usb/devices") if os.path.exists(self.pfad("sys/bus/usb/devices")) else None
        for nr, (hersteller, produkt, seriennummer) in enumerate(geraete, 1):
            ort = f"sys/bus/usb/devices/1-{nr}"
            self.aendere(f"{ort}/idVendor", f"{hersteller:04x}")
            self.aendere(f"{ort}/idProduct", f"{produkt:04x}")
            if seriennummer:
                self.aendere(f"{ort}/serial", seriennummer)
        lage = dict({"status": self.STATUS}, **mehr)
        lage["geraete"] = [[v, p, s, f"/dev/hidraw{nr}"] for nr, (v, p, s) in enumerate(geraete, 1)]
        self.aendere("fake/liquidctl.json", json.dumps(lage))

    def rufe(self, ohne=("get_status",)):
        """What the devices were told since the last call."""
        import json
        try:
            with open(self.pfad("fake/liquidctl.json.log"), encoding="utf-8") as datei:
                alle = [json.loads(zeile) for zeile in datei]
        except FileNotFoundError:
            return []
        self.entferne("fake/liquidctl.json.log")
        return [ruf for ruf in alle if ruf[0] not in ohne]

    def kennung(self):
        (geraet,) = self.liquid.geraete()
        return geraet.id

    def cfg(self, geraet_id=None, flaggen=None, **kanaele):
        return super().cfg(geraet_id or self.kennung(), flaggen, **kanaele)

    def regler(self, cfg, **mehr):
        from cpuinfo.cooling import modell
        echt = modell.finde
        self.modell = type("Modell", (), {"finde": staticmethod(lambda cfg: echt(cfg, mit_liquidctl=True))})
        try:
            return super().regler(cfg, **mehr)
        finally:
            self.modell = modell


class Oeffnen(Liquid):
    def test_not_opened_without_consent(self):
        """Opening some coolers resets them: seeing one is no reason to open it."""
        self.regler(self.cfg(pump={"mode": "auto"}))
        self.laufe(60)
        self.r.freigeben()
        self.assertEqual((self.rufe(ohne=()), self.r.status), ([], {}))
        self.assertNotIn("liquidctl", sys.modules)
        geraet = self.liquid.geraete()[0]
        geraet.messen(0.0)
        with self.assertRaises(Exception):
            geraet.setze_kurve(geraet.kanal("pump"), RUHIG)
        self.assertEqual(self.rufe(ohne=()), [])

    def test_monitor(self):
        self.regler(self.cfg(None, {"monitor": True}))
        self.laufe(11)
        rufe = self.rufe(ohne=())
        self.assertEqual({r[0] for r in rufe}, {"connect", "get_status"}, "watching never initializes the device")
        self.assertEqual(self.r.status[self.kennung()]["readings"]["liquid"], 31.5)
        self.assertEqual(self.r.status[self.kennung()]["readings"]["channels"]["pump"]["rpm"], 2400)
        self.r.neu_laden(self.cfg(pump={"mode": "auto"}))
        self.assertEqual(self.rufe(), [["disconnect"]])

    def test_kernel_driver_wins(self):
        self.stecke((0x1E71, 0x300E, "K1"))
        self.assertEqual(len(self.liquid.geraete()), 1)
        geraet = self.liquid.geraete()[0]
        self.liquid._hat_kernel_treiber = lambda usb, _e=self.liquid._hat_kernel_treiber: True
        self.addCleanup(setattr, self.liquid, "_hat_kernel_treiber", lambda usb: False)
        import importlib
        self.addCleanup(importlib.reload, self.liquid)
        self.assertEqual(self.liquid.geraete(), [])
        geraet.freischalten(True)
        geraet.messen(0.0)
        self.assertEqual((geraet.fehler[0], self.rufe(ohne=())), ("not_controllable", []))

    def test_shared_usb_id_and_read_only_devices(self):
        for usb in ((0x2433, 0xB200), (0x1B1C, 0x0C1C), (0x1B1C, 0x0C04)):
            self.stecke(usb + ("X",))
            (geraet,) = self.liquid.geraete()
            self.assertEqual((geraet.regelbar, geraet.zeile.art, geraet.kanaele), (False, "readonly", []))
        self.stecke((0x2433, 0xB200, "X"))
        self.regler(self.cfg(None, {"monitor": True}))
        self.laufe(30)
        self.assertEqual(self.rufe(ohne=()), [])
        self.assertEqual(self.r.status[self.kennung()]["error"]["code"], "not_controllable")

    def test_old_or_missing_liquidctl(self):
        self.aendere(f"{self.pakete}/__init__.py", "__version__ = '1.13.0'")
        self.regler(self.cfg(pump=RUHIG))
        self.laufe(30)
        self.assertEqual(self.stand("pump")[0], "error")
        self.assertEqual(self.rufe(ohne=()), [])
        self.vergiss("liquidctl")
        self.entferne(self.pakete)
        self.regler(self.cfg(pump=RUHIG))
        self.laufe(30)
        self.assertEqual(self.stand("pump")[0], "error")

    def test_two_of_a_kind(self):
        self.stecke((0x1B1C, 0x0C09, "S1"), (0x1B1C, 0x0C09, "S2"), (0x1B1C, 0x0C09, None))
        kennungen = [g.id for g in self.liquid.geraete()]
        self.assertEqual(len(set(kennungen)), 3)
        self.regler(self.cfg(kennungen[1], pump=RUHIG))
        self.laufe(1)
        self.assertEqual(self.stand("pump", kennungen[1]), "ok")
        self.assertEqual([r[0] for r in self.rufe()].count("connect"), 1)


class Kurven(Liquid):
    def test_690lc(self):
        self.regler(self.cfg(pump=RUHIG, fan=RUHIG))
        self.laufe(1)
        rufe = self.rufe()
        self.assertEqual([r[0] for r in rufe], ["connect", "initialize", "set_fixed_speed", "set_speed_profile"])
        self.assertEqual(rufe[2][1:], ["pump", 60])
        kanal, punkte = rufe[3][1:]
        self.assertEqual(kanal, "fan")
        self.assertLessEqual(len(punkte), 6)
        self.assertEqual(punkte[-1][1], 100)
        self.assertEqual(sorted(punkte), punkte)
        self.assertEqual((self.stand("pump"), self.stand("fan"), self.zustand.offen()), ("ok", "ok", []))
        self.laufe(300)
        self.assertEqual(self.rufe(), [], "it regulates by itself")
        self.r.nach_standby()
        self.laufe(1)
        self.assertEqual([r[0] for r in self.rufe()],
                         ["disconnect", "connect", "initialize", "set_fixed_speed", "set_speed_profile"])
        self.r.freigeben()
        self.assertEqual(self.rufe(), [["disconnect"]])

    def test_only_what_is_managed(self):
        self.regler(self.cfg(fan=RUHIG))
        self.laufe(1)
        self.assertEqual([r[:2] for r in self.rufe()], [["connect"], ["initialize"], ["set_speed_profile", "fan"]])

    def test_hydro_pro(self):
        self.stecke((0x1B1C, 0x0C12, "P1"))
        self.regler(self.cfg(fan1=RUHIG))
        self.laufe(1)
        self.assertEqual([r[0] for r in self.rufe()], ["connect", "set_speed_profile"], "the pump is not opted in")
        self.r.neu_laden(self.cfg(fan1=RUHIG, pump={"mode": "preset", "preset": "cool"}))
        self.laufe(1)
        self.assertIn(["initialize", "performance"], self.rufe())

    def test_hydro_platinum(self):
        """One report sets everything: all channels or none."""
        self.stecke((0x1B1C, 0x0C18, "P1"))
        self.regler(self.cfg(fan1=RUHIG))
        self.laufe(30)
        self.assertEqual(self.stand("fan1"), ("error", "needs_all"))
        self.assertEqual([r for r in self.rufe() if r[0].startswith(("set", "init"))], [])
        self.r.neu_laden(self.cfg(pump={"mode": "fixed", "duty": 90}, fan1=RUHIG, fan2=RUHIG))
        self.laufe(1)
        rufe = [r for r in self.rufe() if r[0] not in ("connect", "disconnect")]
        self.assertEqual(rufe[0], ["initialize", "extreme"])
        self.assertEqual([r[:2] for r in rufe[1:]], [["set_speed_profile", "fan1"], ["set_speed_profile", "fan2"]])

    def test_kraken(self):
        from cpuinfo.cooling import kurven
        self.stecke((0x1E71, 0x3014, "K1"))
        self.regler(self.cfg(pump=RUHIG))
        self.laufe(1)
        rufe = self.rufe()
        self.assertEqual([r[0] for r in rufe], ["connect", "initialize", "set_speed_profile"])
        self.assertEqual([p for _, p in rufe[2][2]], list(kurven.kurve_kraken("pump", RUHIG)))
        self.assertEqual((rufe[2][2][0][0], rufe[2][2][-1][0]), (20, 59))

    def test_error_and_recovery(self):
        self.stecke(self.GERAET, fehler=["set_fixed_speed"])
        self.regler(self.cfg(pump=RUHIG))
        self.laufe(30)
        self.assertEqual(self.stand("pump"), ("error", "write_failed"))
        self.stecke(self.GERAET)
        self.laufe(11)
        self.assertEqual(self.stand("pump"), "ok")
        self.stecke()                               # unplugged
        self.stecke(fehler=["get_status"])
        self.laufe(30)
        self.assertNotEqual(self.stand("pump"), "ok")
        self.rufe()
        self.stecke(self.GERAET)
        self.laufe(30)
        self.assertEqual(self.stand("pump"), "ok")
        self.assertIn(["set_fixed_speed", "pump", 60], self.rufe(), "it was without power: told again")


class Hub(Liquid):
    GERAET = (0x0CF2, 0xA102, "L1")
    STATUS = [["Fan 1", 900, "rpm"], ["Fan 2", 0, "rpm"]]

    def test_software_curve(self):
        self.regler(self.cfg(fan1=dict(RUHIG, source="cpu", role="fan", role_confirmed=True), fan2=dict(RUHIG, source="cpu")))
        self.laufe(4)
        rufe = self.rufe()
        self.assertNotIn("initialize", [r[0] for r in rufe], "that would hand all fans to the motherboard")
        self.assertEqual(rufe[:2], [["connect"], ["set_fixed_speed", "fan1", 40]])
        self.assertEqual([(e["kanal"], e["ziel"]) for e in self.zustand.offen()],
                         [("fan1", {"fest": 60}), ("fan2", {"fest": 100})])
        self.cpu.temp = 95
        self.laufe(6)
        rufe = self.rufe()
        self.assertIn(["set_fixed_speed", "fan1", 100], rufe)
        self.assertEqual(self.stand("fan1"), ("failsafe", "overtemp"))
        self.cpu.temp = 50
        self.laufe(60)
        self.rufe()
        self.assertEqual(self.r.freigeben(), [])
        self.assertEqual([r for r in self.rufe() if r[0].startswith("set")],
                         [["set_fixed_speed", "fan1", 60], ["set_fixed_speed", "fan2", 100]])
        self.assertEqual(self.zustand.offen(), [])

    def test_restored_by_restore_fans(self):
        """Killed: --restore-fans, a process of its own, gives the fixed speeds back."""
        self.regler(self.cfg(fan1=dict(RUHIG, source="cpu", role="fan", role_confirmed=True)))
        self.laufe(4)
        self.rufe()
        lauf = subprocess.run([sys.executable, "-c", "import sys; from cpuinfo.service import restore_fans; "
                               "sys.exit(restore_fans())"], cwd=REPO, env=fake.umgebung(self.wurzel),
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
        self.assertEqual((lauf.returncode, lauf.stderr), (0, b""))
        self.assertEqual(self.rufe(), [["connect"], ["set_fixed_speed", "fan1", 60], ["disconnect"]])
        self.assertEqual(self.zustand.offen(), [])

    def test_gone_at_restore(self):
        self.regler(self.cfg(fan1=dict(RUHIG, source="cpu")))
        self.laufe(4)
        self.stecke()
        self.assertEqual((self.zustand.wiederherstellen(), self.zustand.offen()), ([], []))

    def test_restore_fails(self):
        self.regler(self.cfg(fan1=dict(RUHIG, source="cpu")))
        self.laufe(4)
        self.r = None
        self.vergiss("liquidctl")
        self.stecke(self.GERAET, fehler=["connect"])
        self.assertEqual((len(self.zustand.wiederherstellen()), len(self.zustand.offen())), (1, 1))


if __name__ == "__main__":
    unittest.main()
