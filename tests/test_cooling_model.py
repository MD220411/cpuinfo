"""cooling/modell.py on the fixture machines: devices, channels, roles, what may be controlled, re-plugging."""

from __future__ import annotations

import os
import sys
import unittest
import zlib

from . import fake

MASCHINEN = ("intel_nvidia_kraken", "amd_radeon_corsair", "laptop_igpu_dgpu", "server_multi_gpu", "arm_sbc", "vm_bare")


def crc(text: str) -> str:
    return f"{zlib.crc32(text.encode()) & 0xFFFFFFFF:08x}"


OCTO_A, OCTO_B = "octo@usb-0c70:f011#" + crc("03577-52143"), "octo@usb-0c70:f011#" + crc("03577-52144")


class Uhr:
    """A clock that only moves when the test says so."""

    def __init__(self):
        self.jetzt = 1000.0

    def __call__(self):
        return self.jetzt


def zusammenfassung(kuehlung) -> dict:
    """What expect_cooling.json holds. A channel: role, certain, art, RPM, duty, seen, floor, why it is locked."""
    return {"liquid": kuehlung.fluessig(), "devices": {
        g.id: {
            "name": g.anzeige(), "class": g.klasse, "controllable": g.regelbar, "tested": g.erprobt,
            "hints": list(g.hinweise), "lcd": list(g.lcd) if g.lcd else None, "liquid": g.fluessig_temp,
            "channels": {k.id: [k.rolle, k.rolle_sicher, k.art, k.rpm, None if k.duty is None else round(k.duty, 1),
                                k.gesehen, k.min_duty, g.sperre(k)] for k in g.kanaele},
        } for g in kuehlung.geraete}}


@unittest.skipUnless(sys.platform.startswith("linux"), "the package runs on Linux only")
class Modell(fake.Maschine):
    def setUp(self):
        super().setUp()
        from cpuinfo import i18n
        self.addCleanup(i18n.setze_sprache, i18n.SPRACHE)
        i18n.setze_sprache("en")
        self.uhr = Uhr()

    def kuehlung(self, cfg=None):
        from cpuinfo.cooling import modell
        kuehlung = modell.finde(cfg)
        kuehlung._uhr = self.uhr
        kuehlung.messen()
        return kuehlung

    def einziges(self, cfg=None):
        (geraet,) = self.kuehlung(cfg).geraete
        return geraet

    def cfg(self, geraet_id, **kanaele):
        from cpuinfo import config
        cfg = config.standard()
        cfg["cooling"]["devices"][geraet_id] = {"channels": kanaele}
        return cfg

    def wechsle(self, maschine):
        """Another fixture in the same test."""
        from cpuinfo import paths
        wurzel = fake.baue(maschine, nur=("base", "cooling"))
        self.addCleanup(fake.loesche, wurzel)
        self.wurzel = wurzel
        paths.setze_wurzel(wurzel)


class Maschinen(Modell):
    MASCHINE = "vm_bare"
    NUR = ("base",)

    def test_expected_devices_and_channels(self):
        for maschine in MASCHINEN:
            with self.subTest(maschine=maschine):
                self.wechsle(maschine)
                self.MASCHINE = maschine
                self.maxDiff = None
                self.assertEqual(zusammenfassung(self.kuehlung()), self.erwartet("cooling"))
                self.assertEqual(self.schreibfolge(), [], "finding and measuring writes nothing")

    def test_fan_without_speed_sensor_is_shown(self):
        self.wechsle("arm_sbc")
        ((geraet, kanal),) = self.kuehlung().luefter()
        self.assertEqual((geraet.name, kanal.gesehen, kanal.rpm), ("pwmfan", False, None))

    def test_no_devices(self):
        self.wechsle("vm_bare")
        kuehlung = self.kuehlung()
        self.assertEqual((kuehlung.geraete, kuehlung.pumpen(), kuehlung.luefter(False), kuehlung.fluessig(),
                          kuehlung.geraet(0), kuehlung.geraet("x")), ([], [], [], None, None, None))
        from cpuinfo.cooling import modell
        self.assertEqual(modell.finde(mit_liquidctl=True).geraete, [])


class Rollen(Modell):
    MASCHINE = "amd_radeon_corsair"
    NUR = ("base", "cooling")
    BOARD = "nct6798@nct6775.656"

    def test_connector_labels_are_no_roles(self):
        """An unlabelled header or 'fan1 4pin' does not say that a fan is plugged in there."""
        for geraet in self.kuehlung().geraete:
            for kanal in geraet.kanaele:
                self.assertEqual((kanal.rolle, kanal.rolle_sicher, kanal.min_duty, kanal.darf_stehen),
                                 ("unknown", False, 50, False), (geraet.id, kanal.id))

    def test_board_is_left_out_unless_a_pump_runs_on_it(self):
        kuehlung = self.kuehlung(self.cfg(self.BOARD, fan1={"role": "fan", "role_confirmed": True}))
        kanal = kuehlung.geraet(self.BOARD).kanaele[0]
        datei = os.path.join(kuehlung.geraet(self.BOARD).pfad, "fan1_input")[len(self.wurzel) + 1:]
        self.aendere(datei, 777)
        kuehlung.messen(platine=False)
        self.assertNotEqual(kanal.rpm, 777)
        kuehlung.messen()
        self.assertEqual(kanal.rpm, 777)
        kuehlung.einstellen(self.cfg(self.BOARD, fan1={"role": "pump", "role_confirmed": True}))
        self.aendere(datei, 888)
        kuehlung.messen(platine=False)
        self.assertEqual(kanal.rpm, 888, "the warning about a pump that stands still must not come later")

    def test_settings(self):
        cfg = self.cfg(self.BOARD,
                       fan1={"role": "fan", "role_confirmed": True, "allow_stop": True, "label": "Rear"},
                       fan2={"role": "fan", "seen": True},
                       fan3={"role": "fan", "role_confirmed": True, "min_duty": 35},
                       fan4={"role": "pump", "role_confirmed": True, "min_duty": 30, "allow_stop": True},
                       fan5={"tach": 3})
        cfg["cooling"]["devices"][self.BOARD]["name"] = "My board"
        kuehlung = self.kuehlung(cfg)
        geraet = kuehlung.geraet(self.BOARD)
        self.assertEqual(geraet.anzeige(), "My board")
        k = {kanal.id: kanal for kanal in geraet.kanaele}
        self.assertEqual((k["fan1"].rolle, k["fan1"].min_duty, k["fan1"].darf_stehen, k["fan1"].anzeige()),
                         ("fan", 20, True, "Rear"))
        self.assertEqual((k["fan2"].rolle, k["fan2"].min_duty, k["fan2"].gesehen, k["fan2"].rpm),
                         ("unknown", 50, True, 0), "a role that nobody confirmed does not count")
        self.assertEqual((k["fan3"].rolle, k["fan3"].min_duty), ("fan", 35), "learned floor")
        self.assertEqual((k["fan4"].rolle, k["fan4"].min_duty, k["fan4"].darf_stehen), ("pump", 50, False))
        self.assertEqual((k["fan5"].tach, k["fan5"].rpm, k["fan5"].anzeige()), (3, 864, "Fan 5"))
        kuehlung.einstellen(None)       # settings taken back while the program runs
        self.assertEqual((k["fan1"].rolle, k["fan1"].darf_stehen, k["fan5"].tach, geraet.eigenname),
                         ("unknown", False, 5, None))

    def test_lists(self):
        kuehlung = self.kuehlung()
        self.assertEqual([(g.name, k.id) for g, k in kuehlung.luefter()],
                         [("corsaircpro", "fan1"), ("corsaircpro", "fan2"), ("corsaircpro", "fan3"),
                          ("nct6798", "fan1"), ("nct6798", "fan3"), ("nct6798", "fan5")])
        self.assertEqual(len(kuehlung.luefter(nur_gesehen=False)), 8)
        self.assertIs(kuehlung.geraet(1), kuehlung.geraet(self.BOARD))

    def test_write_access(self):
        geraet = self.kuehlung().geraet(self.BOARD)
        kanal = geraet.kanal("fan1")
        self.assertEqual([p.rsplit("/", 1)[1] for p in geraet.schreibdateien(kanal)], ["pwm1", "pwm1_enable"])
        self.assertTrue(kanal.schreibbar)
        self.fehler("sys/class/hwmon/hwmon21/pwm1_enable", "write", "EACCES")
        kuehlung = self.kuehlung()
        kanal = kuehlung.geraet(self.BOARD).kanal("fan1")
        self.assertEqual((kanal.treiber_schreibt, kanal.schreibbar), (True, False))
        self.fehler("sys/class/hwmon/hwmon21/pwm1_enable", "write", None)       # --setup ran meanwhile
        kuehlung.messen()
        self.assertFalse(kanal.schreibbar, "looked at every 10 s only")
        self.uhr.jetzt += 11
        kuehlung.messen()
        self.assertTrue(kanal.schreibbar)

    def test_driver_that_does_not_write(self):
        """nct6683 on a board it does not know: 0444."""
        import os
        for nr in range(1, 6):
            os.chmod(self.pfad(f"sys/class/hwmon/hwmon21/pwm{nr}"), 0o444)
        geraet = self.kuehlung().geraet(self.BOARD)
        self.assertEqual((geraet.regelbar, geraet.erprobt), (False, "monitor"))
        for kanal in geraet.kanaele:
            self.assertEqual((kanal.hat_pwm, kanal.treiber_schreibt, kanal.schreibbar, kanal.art, geraet.sperre(kanal)),
                             (True, False, False, "readonly", "no_write_bit"))
            self.assertEqual(geraet.schreibdateien(kanal), [])


class Kraken(Modell):
    MASCHINE = "intel_nvidia_kraken"
    NUR = ("base", "cooling")

    def test_roles_and_files(self):
        geraet = self.kuehlung().geraet(0)
        self.assertEqual([(k.id, k.nr, k.rolle, k.rolle_sicher, k.min_duty) for k in geraet.kanaele],
                         [("pump", 1, "pump", True, 20), ("fan", 2, "fan", True, 20)])
        self.assertEqual([k.anzeige() for k in geraet.kanaele], ["Pump", "Fan"])
        dateien = [p.rsplit("/", 1)[1] for p in geraet.schreibdateien(geraet.kanal("pump"))]
        self.assertEqual(dateien[:3] + dateien[-1:], ["pwm1", "pwm1_enable", "temp1_auto_point1_pwm",
                                                      "temp1_auto_point40_pwm"])
        self.assertEqual(geraet.lcd, (240, 240, 0x300E))
        self.assertEqual(geraet.bedenken(geraet.kanal("pump")), [], "the only device that was tested")

    def test_user_can_only_be_stricter_than_the_label(self):
        kennung = self.kuehlung().geraet(0).id
        geraet = self.kuehlung(self.cfg(kennung, pump={"role": "fan", "role_confirmed": True},
                                        fan={"role": "pump", "role_confirmed": True})).geraet(0)
        self.assertEqual([k.rolle for k in geraet.kanaele], ["pump", "pump"])

    def test_pump_tacho(self):
        """The board header that repeats the pump speed is hidden, until the user says what it is."""
        from cpuinfo.cooling import modell
        kuehlung = self.kuehlung()
        board = kuehlung.geraet(1)
        self.assertTrue(board.kanal("fan1").pumpentacho)
        self.assertTrue(board.kanal("fan1").pumpe_vermutet)
        self.assertNotIn(board.id, [g.id for g, _ in kuehlung.luefter(nur_gesehen=True)])
        self.assertEqual([k.id for _, k in kuehlung.pumpen()], ["pump"])
        cfg = self.cfg(board.id, fan1={"role": "fan", "role_confirmed": True})
        kuehlung.einstellen(cfg)
        kuehlung.messen()
        self.assertFalse(board.kanal("fan1").pumpentacho)
        self.aendere("sys/class/hwmon/hwmon21/fan1_input", "2200")
        kuehlung.einstellen(None)
        kuehlung.messen()
        self.assertFalse(board.kanal("fan1").pumpentacho or board.kanal("fan1").pumpe_vermutet)
        self.assertEqual(modell.hauptplatine(), " ".join(filter(None, (
            self.text("sys/class/dmi/id/board_vendor"), self.text("sys/class/dmi/id/board_name")))))

    def text(self, pfad):
        try:
            with open(self.pfad(pfad), encoding="utf-8") as datei:
                return datei.read().strip()
        except OSError:
            return ""

    def test_steady_speed_suggests_a_pump(self):
        kuehlung = self.kuehlung()
        kanal = kuehlung.geraet(1).kanal("fan2")
        for rpm, sekunden, vermutet in ((2000, 0, False), (2040, 30, False), (1990, 29, False), (2010, 2, True),
                                        (2200, 1, False), (2210, 59, False), (2200, 2, True), (1700, 1, False)):
            self.aendere("sys/class/hwmon/hwmon21/fan2_input", str(rpm))
            self.uhr.jetzt += sekunden
            kuehlung.messen()
            self.assertEqual(kanal.pumpe_vermutet, vermutet, (rpm, sekunden))
        self.assertEqual(kanal.rolle, "unknown", "a hint, never a decision")

    def test_same_numbers_after_standby(self):
        """The Kraken registers again: the hwmon numbers stay, the device directory is a new one."""
        import os
        kuehlung = self.kuehlung()
        geraet = kuehlung.geraet(0)
        alt = os.path.dirname(os.path.dirname(geraet.pfad))
        neu = alt[:-1] + "9"
        os.rename(alt, neu)
        hw = f"{neu}/hwmon/{os.path.basename(geraet.pfad)}"
        os.unlink(f"{hw}/device")
        os.symlink("../..", f"{hw}/device")
        os.unlink(self.pfad("sys/class/hwmon/hwmon20"))
        os.symlink(hw, self.pfad("sys/class/hwmon/hwmon20"))
        self.uhr.jetzt += 2
        kuehlung.messen()
        self.assertIs(kuehlung.geraet(0), geraet)
        self.assertEqual((geraet.pfad, geraet.kanal("pump").rpm, geraet.fluessig_temp), (hw, 2940, 29.4))

    def test_vanishes_and_comes_back(self):
        import os
        cfg = self.cfg(self.kuehlung().geraet(0).id, pump={"label": "My pump"})
        kuehlung = self.kuehlung(cfg)
        geraet = kuehlung.geraet(0)
        verweis = self.pfad("sys/class/hwmon/hwmon20")
        ziel = os.readlink(verweis)
        ordner = os.path.realpath(verweis)
        os.unlink(verweis)
        os.rename(ordner, ordner + "x")
        self.uhr.jetzt += 2
        kuehlung.messen()
        self.assertEqual([g.name for g in kuehlung.geraete], ["nct6687"])
        self.assertIsNone(kuehlung.fluessig(), "no old value is passed off as a current one")
        self.assertEqual((geraet.pfad, geraet.kanal("pump").rpm, geraet.aufloesen()), (None, None, False))
        os.rename(ordner + "x", ordner)
        os.symlink(ziel, verweis)
        kuehlung.messen()
        self.assertIs(kuehlung.geraet(0), geraet)
        self.assertEqual((geraet.kanal("pump").rpm, geraet.kanal("pump").anzeige()), (2940, "My pump"))
        self.assertTrue(geraet.aufloesen())


class Minis(Modell):
    MASCHINE = "aio_x53"

    def test_x53_without_values(self):
        from cpuinfo import hwmon, paths
        kuehlung = self.kuehlung()
        geraet = kuehlung.geraet(0)
        self.assertEqual([(k.id, k.rolle, k.art, k.rpm, k.duty, k.enable) for k in geraet.kanaele],
                         [("pump", "pump", "kurve_geraet", None, None, None)])
        self.assertEqual((geraet.fluessig_temp, geraet.regelbar, geraet.erprobt, geraet.lcd),
                         (None, True, "untested", None))
        chips = hwmon.scan()
        for _ in range(5):
            self.uhr.jetzt += 10
            kuehlung.messen()
        self.assertIs(hwmon.scan(), chips, "'no data yet' does not search for the device again")
        for datei in ("temp1_input", "fan1_input", "pwm1", "pwm1_enable"):
            self.fehler(f"{paths.echt(geraet.pfad)}/{datei}", "read", None)
        self.aendere("sys/class/hwmon/hwmon20/temp1_input", "30100")
        self.aendere("sys/class/hwmon/hwmon20/fan1_input", "2100")
        kuehlung.messen()
        self.assertEqual((geraet.fluessig_temp, geraet.kanal("pump").rpm, kuehlung.fluessig()), (30.1, 2100, 30.1))

    def test_kraken2_has_the_pump_second(self):
        self.wechsle("aio_kraken2")
        geraet = self.einziges()
        self.assertEqual([(k.id, k.nr, k.rolle, k.rpm, k.art, geraet.sperre(k)) for k in geraet.kanaele],
                         [("fan", 1, "fan", 911, "readonly", "no_pwm"), ("pump", 2, "pump", 2671, "readonly", "no_pwm")])
        self.assertEqual((geraet.regelbar, geraet.erprobt, geraet.fluessig_temp), (False, "monitor", 31.8))

    def test_octo(self):
        self.wechsle("hub_octo")
        kuehlung = self.kuehlung()
        geraet = kuehlung.geraet(0)
        fluss = geraet.kanal("fan9")
        self.assertEqual((fluss.rolle, fluss.einheit, fluss.rpm, fluss.hat_pwm), ("flow", "dL/h", 1420, False))
        self.assertNotIn(fluss, [k for _, k in kuehlung.luefter(False)])
        self.assertEqual([k.rolle for k in geraet.kanaele[:8]], ["unknown"] * 8, "'Fan 1 speed' names a connector")
        self.assertEqual({k.art for k in geraet.kanaele[:8]}, {"manual_only"})
        self.assertEqual(sum(k.duty is not None for k in geraet.kanaele), 1, "one slow pwm read per measurement")
        for _ in range(7):
            kuehlung.messen()
        self.assertEqual([round(k.duty) for k in geraet.kanaele[:8]], [35, 35, 35, 0, 0, 0, 0, 0])
        self.assertEqual(geraet.bedenken(geraet.kanal("fan1")), ["manual_only", "device_config", "untested"])

    def test_d5next(self):
        """Labels of the D5 Next: the pump and the fan connector of an AIO class device."""
        self.wechsle("hub_octo")
        hw = "sys/class/hwmon/hwmon20"
        for nr in range(3, 10):
            for datei in (f"fan{nr}_input", f"fan{nr}_label", f"pwm{nr}"):
                self.entferne(f"{hw}/{datei}")
        for datei, text in (("name", "d5next"), ("fan1_label", "Pump speed"), ("fan2_label", "Fan speed"),
                            ("temp1_label", "Coolant temp")):
            self.aendere(f"{hw}/{datei}", text)
        geraet = self.einziges()
        self.assertEqual((geraet.klasse, geraet.fluessig_temp, geraet.zeile.anzeige), ("aio", 24.5, "Aquacomputer D5 Next"))
        self.assertEqual([(k.id, k.rolle, k.rolle_sicher, k.min_duty) for k in geraet.kanaele],
                         [("fan1", "pump", True, 50), ("fan2", "fan", True, 20)])

    def test_smart_device(self):
        self.wechsle("hub_nzxtsmart2")
        geraet = self.einziges()
        self.assertEqual([(k.rolle, k.art, k.enable, geraet.sperre(k)) for k in geraet.kanaele],
                         [("unknown", "manual_only", 1, ""), ("unknown", "manual_only", 1, ""),
                          ("unknown", "manual_only", 0, "no_fan")])
        self.assertEqual([p.rsplit("/", 1)[1] for p in geraet.schreibdateien(geraet.kanaele[0])], ["pwm1"],
                         "pwm1_enable is never written, so write access to it is not needed")

    def test_arctic(self):
        self.wechsle("hub_arctic")
        geraet = self.einziges()
        self.assertEqual(len(geraet.kanaele), 10)
        self.assertEqual({k.duty for k in geraet.kanaele}, {None}, "102 is the start value of the driver's cache")
        self.assertEqual(len(geraet.schreibdateien(geraet.kanaele[0])), 10, "every write sends all channels")

    def test_nct6687d(self):
        self.wechsle("board_nct6687d")
        geraet = self.einziges()
        self.assertEqual((geraet.zeile.wachhund, geraet.treiber, geraet.anzeige()),
                         ("nct6687d", "nct6687", "Motherboard (NCT6687)"))
        self.assertEqual([k.rolle for k in geraet.kanaele], ["unknown", "pump"] + ["unknown"] * 6,
                         "the driver prints 'CPU Fan' on every board; only 'Pump Fan' makes it stricter")
        self.assertEqual([p.rsplit("/", 1)[1] for p in geraet.schreibdateien(geraet.kanaele[0])],
                         ["pwm1", "pwm1_enable", "fan_control_watchdog"])

    def test_dell(self):
        self.wechsle("laptop_dell")
        kuehlung = self.kuehlung()
        geraet = kuehlung.geraet(0)
        self.assertEqual((geraet.regelbar, geraet.zeile.global_enable, geraet.zeile.enable_lesbar, geraet.hinweise),
                         (False, True, False, ("smm",)))
        self.assertEqual([(k.art, k.enable) for k in geraet.kanaele], [("auto_restore", None)] * 3)
        self.assertEqual([p.rsplit("/", 1)[1] for p in geraet.schreibdateien(geraet.kanaele[2])], ["pwm3", "pwm1_enable"])
        self.aendere("sys/class/hwmon/hwmon20/fan1_input", "2500")
        self.uhr.jetzt += 2
        kuehlung.messen()
        self.assertEqual(geraet.kanaele[0].rpm, 2310, "firmware calls every 5 s only")
        self.uhr.jetzt += 3
        kuehlung.messen()
        self.assertEqual(geraet.kanaele[0].rpm, 2500)

    def test_pwm_fan_without_thermal_zone(self):
        self.wechsle("sbc_pwmfan_free")
        geraet = self.einziges()
        (kanal,) = geraet.kanaele
        self.assertEqual((geraet.regelbar, geraet.hinweise, kanal.art, geraet.sperre(kanal), kanal.rpm),
                         (True, (), "manual_only", "", 2380))

    def test_already_manual(self):
        self.wechsle("board_manual")
        geraet = self.einziges()
        self.assertEqual([geraet.bedenken(k) for k in geraet.kanaele],
                         [["untested"], ["already_manual", "untested"], ["untested"]])

    def test_header_without_mode_switch(self):
        """nct6683 on one board family: pwmN can be written but there is no pwmN_enable."""
        self.wechsle("board_it87")
        self.entferne("sys/class/hwmon/hwmon20/pwm3_enable")
        geraet = self.einziges()
        self.assertEqual([k.art for k in geraet.kanaele],
                         ["auto_restore", "auto_restore", "manual_only", "auto_restore", "auto_restore"])

    def test_thinkpad_with_fan_control(self):
        self.wechsle("laptop_igpu_dgpu")
        geraet = self.einziges()
        kanal = geraet.kanaele[0]
        self.assertEqual((geraet.regelbar, geraet.sperre(kanal), geraet.bedenken(kanal)),
                         (False, "fan_control", ["fan_control", "untested"]))
        self.aendere("sys/module/thinkpad_acpi/parameters/fan_control", "Y")
        self.assertEqual((geraet.regelbar, geraet.sperre(kanal)), (False, ""), "then \"force\" is enough")


class ZweiGleiche(Modell):
    MASCHINE = "two_octo"

    def test_ids_survive_unplugging(self):
        self.assertEqual([g.id for g in self.kuehlung().geraete], [OCTO_A, OCTO_B])


class EinerWeg(Modell):
    MASCHINE = "two_octo"
    VARIANTE = "unplugged"

    def test_the_other_keeps_its_id(self):
        """Its hwmon number is now the one the missing hub had."""
        cfg = self.cfg(OCTO_A, fan1={"mode": "fixed", "duty": 60, "label": "first hub"})
        cfg["cooling"]["devices"][OCTO_B] = {"channels": {"fan1": {"label": "second hub"}}}
        geraet = self.einziges(cfg)
        self.assertEqual((geraet.id, geraet.kanal("fan1").anzeige()), (OCTO_B, "second hub"))


if __name__ == "__main__":
    unittest.main()
