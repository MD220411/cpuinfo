"""cooling/regler.py: every hardware write is checked in fake/writes.log. Nothing here waits: the clock is the test's."""

from __future__ import annotations

import os
import random
import sys
import unittest

from . import fake
from .test_cooling_model import Uhr

BOARD = "nct6798@nct6775.656"
HW = "sys/class/hwmon/hwmon20"
RUHIG = {"mode": "preset", "preset": "quiet", "source": "cpu"}
LUEFTER = {"role": "fan", "role_confirmed": True}


class Cpu:
    """What regler.py uses of cpu_temp.CpuTemp."""

    def __init__(self, temp=50.0, verlaesslich=True):
        self.temp, self.verlaesslich, self.warm, self.kritisch = temp, verlaesslich, 85, 95

    def schnell_temp(self):
        return self.temp

    regel_temp = schnell_temp


@unittest.skipUnless(sys.platform.startswith("linux"), "the package runs on Linux only")
class Regeln(fake.Maschine):
    NUR = ("base", "cooling")

    def setUp(self):
        super().setUp()
        from cpuinfo.cooling import modell, regler, status, zustand
        self.modell, self.modul, self.texte, self.zustand = modell, regler, status, zustand
        pause, zustand.PAUSE = zustand.PAUSE, 0
        self.addCleanup(setattr, zustand, "PAUSE", pause)
        self.uhr, self.cpu, self.zeilen = Uhr(), Cpu(), []

    def cfg(self, geraet_id=None, flaggen=None, **kanaele):
        from cpuinfo import config
        cfg = config.standard()
        if geraet_id is None:
            (geraet,) = self.modell.finde(None).geraete
            geraet_id = geraet.id
        cfg["cooling"]["devices"][geraet_id] = dict(flaggen or {}, channels=kanaele)
        return config._pruefe(cfg)

    def regler(self, cfg, **mehr):
        kuehlung = self.modell.finde(cfg)
        kuehlung._uhr = self.uhr
        quellen = self.modul.Quellen(kuehlung, lambda neu: self.cpu, self.uhr)
        self.r = self.modul.Regler(kuehlung, cfg, quellen, self.uhr, melde=self.zeilen.append, **mehr)
        return self.r

    def laufe(self, sekunden=0.0):
        """Runs the loop for so long, with exactly the pauses that schritt() asks for."""
        ende = self.uhr.jetzt + sekunden
        while True:
            rest = self.r.schritt()
            self.assertGreater(rest, 0)
            if self.uhr.jetzt + rest > ende:
                self.uhr.jetzt = max(ende, self.uhr.jetzt + 0.01)
                return
            self.uhr.jetzt += rest

    def neu(self):
        """What was written since the last call: [(file name, value)]."""
        alle = [(os.path.basename(p), w) for p, w in self.schreibfolge()]
        stand, self._stand = getattr(self, "_stand", 0), len(alle)
        return alle[stand:]

    def streikt(self, name, nummer=5):
        """A file that may be written and answers with an error (fake/errno would look like a missing permission)."""
        import cpuinfo.cooling.zustand as einer
        vorher = getattr(self, "_schreibe", None) or einer.schreibe
        self._schreibe = vorher

        def schreibe(pfad, wert):
            if os.path.basename(pfad) == name:
                raise OSError(nummer, os.strerror(nummer), pfad)
            vorher(pfad, wert)
        for modul in (einer, self.modul):
            modul.schreibe = schreibe
            self.addCleanup(setattr, modul, "schreibe", vorher)

    def lies(self, name, hw=None):
        with open(self.pfad(f"{hw or self.HW}/{name}"), encoding="utf-8") as datei:
            return datei.read().strip()

    HW = HW

    def stand(self, kanal, geraet=None):
        geraet = geraet or next(iter(self.r.status))
        eintrag = self.r.status[geraet]["channels"][kanal]
        if eintrag.get("code"):
            self.assertIn(eintrag["code"], self.texte.TEXTE)
            return eintrag["state"], eintrag["code"]
        return eintrag["state"]


class Board(Regeln):
    """nct6798 with five headers on Smart Fan IV (enable 5)."""
    MASCHINE = "amd_radeon_corsair"
    HW = "sys/class/hwmon/hwmon21"

    def eins(self, **einst):
        return self.cfg(BOARD, fan2=dict(RUHIG, **einst))

    def test_takeover_and_release(self):
        import cpuinfo.cooling.regler as modul
        vorher, beim_ersten = modul.schreibe, []

        def schreibe(pfad, wert):
            beim_ersten.append(len(self.zustand.offen()))
            vorher(pfad, wert)
        modul.schreibe = schreibe
        self.addCleanup(setattr, modul, "schreibe", vorher)
        self.regler(self.eins())
        self.assertEqual(self.schreibfolge(), [])
        self.laufe()
        self.assertEqual(self.neu(), [("pwm2_enable", "1"), ("pwm2", "171")])      # unknown role: the pump row
        self.assertEqual(beim_ersten[0], 1, "the record is on disk before the first write")
        (eintrag,) = self.zustand.offen()
        self.assertEqual((eintrag["ziel"], eintrag["sonst"], eintrag["fremd"], eintrag["gelesen"]),
                         ([["pwm2_enable", "5"]], [["pwm2", "255"]], False, {"enable": 5, "pwm": 153}))
        self.assertEqual(self.stand("fan2"), "ok")
        self.laufe(60)
        self.assertEqual(self.neu(), [], "nothing changes, nothing is written")
        self.assertEqual(self.r.freigeben(), [])
        self.assertEqual((self.neu(), self.lies("pwm2_enable")), ([("pwm2_enable", "5")], "5"))
        self.r.freigeben()
        self.assertEqual((self.neu(), self.zustand.offen()), ([], []))

    def test_no_other_channel_is_ever_written(self):
        self.regler(self.eins())
        for temp in (40, 90, 99, 30, None, 70):
            self.cpu.temp = temp
            self.laufe(20)
        self.r.freigeben()
        self.assertEqual({n for n, _ in self.neu()}, {"pwm2", "pwm2_enable"})
        self.assertEqual([w for n, w in self.neu() if n == "pwm2_enable" and w not in ("1", "5")], [])

    def test_nothing_configured(self):
        self.regler(self.cfg(BOARD, fan2={"mode": "auto", "preset": "quiet"}))
        self.laufe(100)
        self.r.freigeben()
        self.assertEqual((self.schreibfolge(), self.r.status), ([], {}))

    def test_killed_and_started_again(self):
        self.regler(self.eins())
        self.laufe(4)
        self.assertEqual(self.lies("pwm2_enable"), "1")
        self.r = None                                   # SIGKILL: nothing of it is left but the state file
        self.regler(self.eins())                        # also when the leftovers were not restored first
        self.laufe(4)
        self.assertEqual(self.stand("fan2"), "ok", "our own manual mode is not somebody else's")
        self.r.freigeben()
        self.assertEqual(self.lies("pwm2_enable"), "5")

    def test_curve(self):
        """Up at once, down only 3 degrees later and slowly."""
        self.regler(self.eins(**LUEFTER))
        self.cpu.temp = 60
        self.laufe(0)
        self.assertEqual(self.lies("pwm2"), str(round(40 * 2.55)))
        self.cpu.temp = 75
        self.laufe(10)
        self.assertEqual(self.lies("pwm2"), str(round(.7 * 255)))
        self.cpu.temp = 73
        self.laufe(60)
        self.assertEqual(self.lies("pwm2"), str(round(.7 * 255)), "2 degrees are not enough")
        self.neu()
        self.cpu.temp = 60
        self.laufe(60)
        werte = [int(w) for _, w in self.neu()]
        self.assertEqual(werte[-1], round(.4 * 255))
        self.assertLessEqual(max(a - b for a, b in zip([178] + werte, werte)), 13.5, "at most 5 points per cycle")
        self.cpu.temp = 85
        self.laufe(2)
        self.assertEqual(self.lies("pwm2"), "255", "from 85 degrees on at once, whatever the mean says")

    def test_floors(self):
        self.cpu.temp = 30
        for einst, erwartet in (({"mode": "fixed", "duty": 20}, 50), (dict(LUEFTER, mode="fixed", duty=20), 20),
                                ({"mode": "fixed", "duty": 20, "role": "pump", "role_confirmed": True}, 50),
                                ({"mode": "fixed", "duty": 20, "role": "fan"}, 50),
                                (dict(LUEFTER, mode="fixed", duty=30, min_duty=45), 45)):
            with self.subTest(einst=einst):
                self.regler(self.cfg(BOARD, fan2=dict(einst, source="cpu")))
                self.laufe(4)
                self.assertEqual(self.lies("pwm2"), str(round(erwartet * 255 / 100)))
                self.r.freigeben()

    def test_stopping_is_only_for_confirmed_fans(self):
        self.cpu.temp = 30
        self.regler(self.eins(allow_stop=True, role="pump", role_confirmed=True))
        self.laufe(10)
        self.assertEqual(self.lies("pwm2"), str(round(.6 * 255)))
        self.r.freigeben()
        self.regler(self.eins(allow_stop=True, **LUEFTER))
        self.laufe(10)
        self.assertEqual(self.lies("pwm2"), "0")
        self.laufe(60)
        self.assertEqual(self.stand("fan2"), "ok", "standing still on purpose is no stall")
        self.neu()
        self.cpu.temp = 45
        while self.lies("pwm2") == "0":
            self.uhr.jetzt += self.r.schritt()
        self.assertEqual(self.neu(), [("pwm2", "102")], "a kick of 40 % starts the fan")
        self.laufe(8)
        self.assertEqual(self.lies("pwm2"), str(round(29 * 2.55)))

    def test_sensor_lost(self):
        self.regler(self.eins())
        self.laufe(2)
        vorher = self.lies("pwm2")
        self.cpu.temp = None
        self.laufe(1)
        self.assertEqual((self.lies("pwm2"), self.stand("fan2")), (vorher, "ok"), "one missing value is bridged")
        self.laufe(6)
        self.assertEqual((self.lies("pwm2"), self.stand("fan2")), ("255", ("failsafe", "sensor_lost")))
        self.assertEqual(self.r.zustand(), "failsafe")
        self.cpu.temp = 50
        self.laufe(60)
        self.assertEqual((self.lies("pwm2"), self.stand("fan2")), (vorher, "ok"))

    def test_impossible_temperatures_are_lost_ones(self):
        for temp in (0, -5, 121, 0.4):
            self.cpu.temp = temp
            self.regler(self.eins())
            self.laufe(1)
            self.assertEqual((self.lies("pwm2"), self.stand("fan2")), ("255", ("failsafe", "sensor_lost")), temp)
            self.r.freigeben()

    def test_unreliable_or_missing_cpu_sensor(self):
        for cpu in (Cpu(40, verlaesslich=False), None):
            self.cpu = cpu
            self.regler(self.eins())
            self.laufe(2)
            self.assertEqual((self.lies("pwm2"), self.stand("fan2")), ("255", ("failsafe", "sensor_lost")))
            self.r.freigeben()

    def test_sensor_is_looked_for_again(self):
        self.cpu.temp = None
        self.regler(self.eins())
        self.laufe(20)
        self.cpu = Cpu(50)                              # the module was loaded again
        self.laufe(120)
        self.assertEqual((self.lies("pwm2"), self.stand("fan2")), ("171", "ok"))

    def test_overtemp_covers_every_software_channel(self):
        """A dead pump: the liquid stays cool while the CPU sits at its limit."""
        cfg = self.cfg(BOARD, fan2=dict(RUHIG, **LUEFTER), fan3=dict(LUEFTER, mode="fixed", duty=20, source="cpu"))
        self.regler(cfg)
        self.r.quellen._fluessig = lambda geraet: 25.0
        for lauf in self.r._laeufe.values():
            lauf.quelle = "liquid"
        self.laufe(4)
        self.assertEqual(self.lies("pwm3"), "51")
        self.cpu.temp = 90
        self.laufe(1)
        self.assertEqual(self.lies("pwm3"), "51", "one hot sample is not enough")
        self.laufe(3)
        self.assertEqual((self.lies("pwm2"), self.lies("pwm3")), ("255", "255"))
        self.assertEqual((self.stand("fan2"), self.stand("fan3")), (("failsafe", "overtemp"),) * 2)
        self.cpu.temp = 86
        self.laufe(60)
        self.assertEqual(self.lies("pwm3"), "255", "until it is below 'warm'")
        self.cpu.temp = None
        self.laufe(60)
        self.assertEqual(self.lies("pwm3"), "255", "no temperature is no reason to slow down")
        self.cpu.temp = 60
        self.laufe(60)
        self.assertEqual((self.lies("pwm3"), self.stand("fan3")), ("51", "ok"))

    def test_already_manual_is_not_ours(self):
        self.aendere(f"{self.HW}/pwm2_enable", 1)
        self.regler(self.eins())
        self.laufe(120)
        self.assertEqual((self.schreibfolge(), self.stand("fan2")), ([], ("error", "already_manual")))

    def test_firmware_takes_over(self):
        self.regler(self.eins())
        self.laufe(4)
        self.neu()
        self.aendere(f"{self.HW}/pwm2_enable", 5)
        self.laufe(2)
        self.assertEqual(self.neu(), [("pwm2_enable", "1"), ("pwm2", "171")])
        self.assertEqual(self.zustand.offen()[0]["ziel"], [["pwm2_enable", "5"]])
        for _ in range(3):
            self.aendere(f"{self.HW}/pwm2_enable", 5)
            self.laufe(2)
        self.assertEqual((self.stand("fan2"), self.lies("pwm2_enable")), (("error", "conflict"), "5"))
        self.neu()
        self.laufe(300)
        self.assertEqual(self.neu(), [], "no second try until the settings change")
        self.r.neu_laden(self.eins(preset="cool"))
        self.laufe(2)
        self.assertEqual((self.stand("fan2"), self.lies("pwm2_enable")), ("ok", "1"))

    def test_foreign_value(self):
        self.regler(self.eins())
        self.laufe(2)
        self.aendere(f"{self.HW}/pwm2", 174)
        self.laufe(20)
        self.assertEqual(self.stand("fan2"), "ok", "drivers round")
        for zyklus in range(3):
            self.assertEqual(self.stand("fan2"), "ok", zyklus)
            self.aendere(f"{self.HW}/pwm2", 60)
            self.laufe(2)
        self.assertEqual((self.stand("fan2"), self.lies("pwm2_enable")), (("error", "conflict"), "5"))

    def test_other_program(self):
        self.aendere("proc/900/comm", "fancontrol")
        self.regler(self.eins())
        self.laufe(300)
        self.assertEqual((self.schreibfolge(), self.stand("fan2")), ([], ("error", "conflict")))
        self.assertEqual(self.r.status[BOARD]["channels"]["fan2"]["detail"], "fancontrol")
        self.entferne("proc/900")
        self.laufe(120)
        self.assertEqual(self.stand("fan2"), "ok")
        self.aendere("proc/901/comm", "coolercontrold")
        self.laufe(62)
        self.assertEqual((self.stand("fan2"), self.lies("pwm2_enable")), (("error", "conflict"), "5"))
        self.r.neu_laden(self.cfg(BOARD, {"ignore_conflict": True}, fan2=RUHIG))
        self.laufe(120)
        self.assertEqual(self.stand("fan2"), "ok")

    def test_busy(self):
        """nct6683: EBUSY for a pwm write when the firmware has switched manual mode off."""
        self.regler(self.eins())
        self.laufe(2)
        self.neu()
        self.streikt("pwm2", 16)
        self.cpu.temp = 85
        self.laufe(2)
        self.assertEqual((self.neu(), self.stand("fan2")), ([("pwm2_enable", "1")], "ok"))
        self.laufe(10)
        self.assertEqual((self.stand("fan2"), self.lies("pwm2_enable")), (("error", "conflict"), "5"))

    def test_write_error(self):
        self.regler(self.eins())
        self.laufe(2)
        self.streikt("pwm2")
        self.cpu.temp = 85
        self.laufe(3)
        self.assertEqual((self.stand("fan2"), self.lies("pwm2_enable")), (("error", "write_failed"), "5"))
        anzahl = len(self.zeilen)
        self.laufe(100)
        self.assertEqual(self.zeilen[anzahl:], [], "one journal line, not one per attempt")
        self.assertEqual(self.lies("pwm2_enable"), "5")
        self.streikt(None)
        self.laufe(11)
        self.assertEqual((self.stand("fan2"), self.lies("pwm2")), ("ok", "255"))

    def test_permission_taken_away(self):
        self.regler(self.eins())
        self.laufe(2)
        self.neu()
        for name in ("pwm2", "pwm2_enable"):
            self.fehler(f"{self.HW}/{name}", "write", "EACCES")
        self.cpu.temp = 80
        self.laufe(30)
        self.assertEqual((self.stand("fan2"), len(self.zustand.offen())), (("error", "no_permission"), 1))
        for name in ("pwm2", "pwm2_enable"):
            self.fehler(f"{self.HW}/{name}", "write", None)
        self.laufe(11)
        self.assertEqual(self.stand("fan2"), "ok")
        self.r.freigeben()
        self.assertEqual(self.lies("pwm2_enable"), "5")

    def test_no_permission_at_all(self):
        self.fehler(f"{self.HW}/pwm2_enable", "write", "EACCES")
        self.regler(self.eins())
        self.laufe(60)
        self.assertEqual((self.schreibfolge(), self.stand("fan2")), ([], ("error", "no_permission")))

    def test_failed_release_is_repeated(self):
        """The user goes back to 'auto' and the chip refuses: full speed, and again until it works."""
        self.regler(self.eins())
        self.laufe(2)
        self.fehler(f"{self.HW}/pwm2_enable", "write", "EIO")
        self.r.neu_laden(self.cfg(BOARD, fan3=RUHIG))
        self.assertEqual((self.lies("pwm2"), self.lies("pwm2_enable")), ("255", "1"))
        self.laufe(30)
        self.fehler(f"{self.HW}/pwm2_enable", "write", None)
        self.laufe(11)
        self.assertEqual(self.lies("pwm2_enable"), "5")
        self.assertEqual([e["nr"] for e in self.zustand.offen()], [3])

    def test_back_to_auto(self):
        self.regler(self.cfg(BOARD, fan2=RUHIG, fan3=RUHIG))
        self.laufe(2)
        self.neu()
        self.r.neu_laden(self.cfg(BOARD, fan2={"mode": "auto"}, fan3=RUHIG))
        self.assertEqual(self.neu(), [("pwm2_enable", "5")], "at once, the other channel is not disturbed")
        self.laufe(60)
        self.assertEqual((self.neu(), list(self.r.status[BOARD]["channels"])), ([], ["fan3"]))

    def test_no_state_file_no_takeover(self):
        import cpuinfo.cooling.zustand as modul
        vorher = modul.ersetze_datei

        def voll(*_, **__):
            raise OSError(28, "No space left on device")
        modul.ersetze_datei = voll
        self.addCleanup(setattr, modul, "ersetze_datei", vorher)
        self.regler(self.eins())
        self.laufe(30)
        self.assertEqual((self.schreibfolge(), self.stand("fan2")), ([], ("error", "write_failed")))

    def test_resume(self):
        """The firmware has set everything back; the record keeps the values from before the first takeover."""
        self.regler(self.eins())
        self.laufe(60)
        for _ in range(8):                              # more often than a conflict would need
            self.neu()
            self.aendere(f"{self.HW}/pwm2_enable", 2)   # not even the mode that was there before
            self.r.nach_standby()
            self.laufe(4)
            self.assertEqual(self.neu(), [("pwm2_enable", "1"), ("pwm2", "171")])
        self.assertEqual(self.stand("fan2"), "ok")
        self.r.freigeben()
        self.assertEqual(self.lies("pwm2_enable"), "5")

    def test_device_vanishes_and_comes_back(self):
        self.regler(self.eins())
        self.laufe(4)
        verweis = self.pfad(self.HW)
        ziel = os.readlink(verweis)
        ordner = os.path.realpath(verweis)
        os.unlink(verweis)
        os.rename(ordner, ordner + "x")
        self.laufe(30)
        self.assertEqual((self.stand("fan2"), len(self.zustand.offen())), (("error", "not_found"), 1))
        os.rename(ordner + "x", ordner[:-2] + "28")
        os.symlink(ziel[:-2] + "28", verweis[:-2] + "28")
        self.neu()
        self.HW = self.HW[:-2] + "28"
        self.aendere(f"{self.HW}/pwm2_enable", 5)
        self.laufe(11)
        self.assertEqual((self.stand("fan2"), self.lies("pwm2_enable")), ("ok", "1"))
        self.r.freigeben()
        self.assertEqual((self.lies("pwm2_enable"), self.zustand.offen()), ("5", []))

    def stehend(self, **einst):
        """fan1 turns, stops when it is driven slowly, and only starts again above 'ab' percent."""
        self.regler(self.cfg(BOARD, fan1=dict(LUEFTER, mode="fixed", duty=30, source="cpu", seen=True, **einst)))

    def test_stall(self):
        from cpuinfo import config
        self.stehend(tach=1)
        self.laufe(4)
        self.aendere(f"{self.HW}/fan1_input", 0)
        self.laufe(9)
        self.assertEqual(self.stand("fan1"), "ok")
        self.laufe(6)
        self.assertEqual((self.stand("fan1"), self.lies("pwm1")), (("failsafe", "fan_stalled"), "255"))
        self.assertEqual(config.kanal(config.laden(), BOARD, "fan1")["mode"], "auto", "nothing invented in the file")
        self.aendere(f"{self.HW}/fan1_input", 900)
        self.laufe(120)
        self.assertEqual((self.stand("fan1"), self.lies("pwm1")), ("ok", "102"), "40 %: ten points above the stall")
        self.aendere(f"{self.HW}/fan1_input", 0)
        self.laufe(120)
        self.assertEqual((self.stand("fan1"), self.lies("pwm1")), (("error", "fan_stalled"), "255"))
        self.aendere(f"{self.HW}/fan1_input", 900)
        self.laufe(600)
        self.assertEqual(self.lies("pwm1"), "255", "it stays there until somebody looks at it")
        self.r.neu_laden(self.cfg(BOARD, fan1=dict(LUEFTER, mode="fixed", duty=70, source="cpu", tach=1)))
        self.laufe(120)
        self.assertEqual((self.stand("fan1"), self.lies("pwm1")), ("ok", "178"))

    def test_learned_floor_is_saved(self):
        from cpuinfo import config
        einst = dict(LUEFTER, mode="fixed", duty=30, source="cpu", tach=1)
        config.aendern(lambda c: config.eintrag(c, BOARD, "fan1").update(einst))
        self.regler(config.laden())
        self.laufe(4)
        self.aendere(f"{self.HW}/fan1_input", 0)
        self.laufe(14)
        gespeichert = config.kanal(config.laden(), BOARD, "fan1")
        self.assertEqual((gespeichert["min_duty"], gespeichert["seen"], gespeichert["duty"]), (40, True, 30))
        self.r.neu_laden(config.laden())                # the service notices its own change
        self.laufe(1)
        self.assertEqual(self.stand("fan1"), ("failsafe", "fan_stalled"), "that is no reason to forget the stall")

    def test_stall_needs_proof_that_the_tach_belongs_to_the_pwm(self):
        self.stehend()
        self.aendere(f"{self.HW}/fan1_input", 0)
        self.laufe(120)
        self.assertEqual((self.stand("fan1"), self.lies("pwm1")), ("ok", "76"))
        self.aendere(f"{self.HW}/fan1_input", 700)
        self.laufe(4)
        self.cpu.temp = 90                              # two cycles: overtemp, 100 %
        self.laufe(4)
        self.aendere(f"{self.HW}/fan1_input", 1500)     # ... and the speed follows
        self.laufe(4)
        self.cpu.temp = 50
        self.laufe(60)
        self.aendere(f"{self.HW}/fan1_input", 0)
        self.laufe(14)
        self.assertEqual(self.stand("fan1"), ("failsafe", "fan_stalled"))

    def test_identify(self):
        import time
        self.regler(self.cfg(BOARD, fan2={"mode": "identify", "since": int(time.time())}))
        self.laufe(1)
        self.assertEqual(self.neu(), [("pwm2_enable", "1"), ("pwm2", "255")])
        self.aendere(f"{self.HW}/fan3_input", 1700)
        self.aendere(f"{self.HW}/fan1_input", 1150)
        self.laufe(3)
        self.assertEqual(self.r.identify, {"device": BOARD, "channel": "fan2", "tach": 3, "before": 864, "after": 1700})
        self.assertEqual((self.neu(), self.zustand.offen()), ([("pwm2_enable", "5")], []))
        self.laufe(20)
        self.assertEqual(self.neu(), [])

    def test_old_identify_request(self):
        self.regler(self.cfg(BOARD, fan2={"mode": "identify", "since": 1}))
        self.laufe(20)
        self.assertEqual(self.schreibfolge(), [])

    def test_unit_of_version_1(self):
        self.regler(self.eins(), alt=True)
        self.laufe(60)
        self.assertEqual((self.schreibfolge(), self.stand("fan2")), ([], ("error", "legacy_unit")))

    def test_unknown_channel_and_device(self):
        cfg = self.cfg("it8689@it87.2624", fan1=RUHIG)
        cfg["cooling"]["devices"][BOARD] = {"channels": {"fan9": RUHIG}}
        self.regler(cfg)
        self.laufe(30)
        self.assertEqual((self.stand("fan1", "it8689@it87.2624"), self.stand("fan9", BOARD)),
                         (("error", "not_found"),) * 2)
        self.assertEqual(self.schreibfolge(), [])

    def test_wakeups(self):
        self.regler(self.eins())
        self.laufe(4)
        runden, ende = 0, self.uhr.jetzt + 100
        while self.uhr.jetzt < ende:
            self.uhr.jetzt += self.r.schritt()
            runden += 1
        self.assertLessEqual(runden, 51)

    def test_no_search_in_the_loop(self):
        """No glob, no listdir and no look at the state file while nothing happens."""
        self.regler(self.eins())
        self.laufe(10)
        gerufen = []
        for name in ("listdir", "scandir"):
            echt = getattr(os, name)
            self.addCleanup(setattr, os, name, echt)
            setattr(os, name, lambda *a, _e=echt, **k: gerufen.append(a) or _e(*a, **k))
        self.laufe(40)
        self.assertEqual(gerufen, [])


def saaten(anzahl):
    """CPUINFO_CHAOS=<n>: so many times more random sequences than in the usual run."""
    return range(anzahl * int(os.environ.get("CPUINFO_CHAOS", "1")))


class Tod(Regeln):
    """SIGKILL before and after every single write of a takeover, some cycles and a release; then --restore-fans."""
    MASCHINE = "amd_radeon_corsair"
    ALLE = {f"fan{n}": dict(RUHIG, **LUEFTER) for n in (1, 2, 3)}

    class Getoetet(BaseException):
        pass

    def frisch(self, maschine, chip):
        """A new tree of this machine; returns (device id, hwmon directory, its pwm files)."""
        from cpuinfo import paths
        fake.loesche(self.wurzel)
        fake.baue(maschine, nur=self.NUR, ziel=self.wurzel)
        fake.umgebung(self.wurzel)
        paths.setze_wurzel(self.wurzel)
        geraet = next(g for g in self.modell.finde(None).geraete if chip in (None, g.name))
        hw = "sys/class/hwmon/" + os.path.basename(geraet.pfad)
        self.cpu = Cpu(50)
        return geraet.id, hw, sorted(n for n in os.listdir(self.pfad(hw)) if n.startswith("pwm"))

    def leben(self, geraet_id):
        kanaele = dict(self.ALLE)
        if "arctic" in geraet_id:           # all connected fans or none
            kanaele["fan4"] = dict(RUHIG, **LUEFTER)
        self.regler(self.cfg(geraet_id, {"force": True}, **kanaele))
        self.laufe(4)
        self.cpu.temp = 80
        self.laufe(12)
        self.r.neu_laden(self.cfg(geraet_id, {"force": True}, fan1=self.ALLE["fan1"]))
        self.laufe(4)
        self.r.freigeben()

    def lebe_bis(self, geraet_id, nummer, davor) -> bool:
        """Lives until write no. nummer; False when there are not so many."""
        import cpuinfo.cooling.zustand as einer
        echt, gezaehlt = einer.schreibe, []

        def schreibe(pfad, wert):
            gezaehlt.append(pfad)
            if len(gezaehlt) > nummer and davor:
                raise self.Getoetet
            echt(pfad, wert)
            if len(gezaehlt) > nummer:
                raise self.Getoetet
        einer.schreibe = self.modul.schreibe = schreibe
        try:
            self.leben(geraet_id)
            return False
        except self.Getoetet:
            return True
        finally:
            einer.schreibe = self.modul.schreibe = echt

    def test_killed_at_every_write(self):
        maschinen = [("amd_radeon_corsair", "nct6798"), ("board_nct6687d", None), ("hub_arctic", None),
                     ("laptop_dell", None)]
        if len(saaten(1)) > 1:
            maschinen += [("board_it87", None), ("hub_octo", None), ("aio_d5next", None)]
        for maschine, chip in maschinen:
            nummer = -1
            while True:
                nummer += 1
                laeuft = False
                for davor in (True, False):
                    geraet_id, hw, namen = self.frisch(maschine, chip)
                    lesbar = [n for n in namen if maschine != "laptop_dell" or not n.endswith("_enable")]
                    anfang = {n: self.lies(n, hw) for n in lesbar}
                    laeuft = self.lebe_bis(geraet_id, nummer, davor)
                    with self.subTest(maschine=maschine, nummer=nummer, davor=davor):
                        self.assertEqual((self.zustand.wiederherstellen(), self.zustand.offen()), ([], []))
                        schalter = [w for p, w in self.schreibfolge() if p.endswith("pwm1_enable")]
                        self.assertNotEqual(schalter[-1:], ["1"])
                        for name in lesbar:
                            if name.endswith("_enable"):
                                self.assertEqual(self.lies(name, hw), anfang[name], name)
                            elif f"{name}_enable" not in namen and maschine != "laptop_dell":
                                self.assertIn(self.lies(name, hw), (anfang[name], "255"), name)
                if not laeuft:
                    break
            self.assertGreater(nummer, 5, maschine)


class Chaos(Regeln):
    """Everything goes wrong in random order. Whatever happens, manual mode has a record that ends it, a hot CPU
    means full speed, no other file is written, and afterwards every channel is in good hands again."""
    MASCHINE = "amd_radeon_corsair"
    HW = "sys/class/hwmon/hwmon21"
    GERAET, FLAGGEN, KANAELE, SAATEN = BOARD, None, (1, 3), 10

    def einstellungen(self, preset="quiet"):
        return self.cfg(self.GERAET, self.FLAGGEN, **{f"fan{nr}": dict(RUHIG, preset=preset, **LUEFTER)
                                                      for nr in self.KANAELE})

    def dateien(self):
        """The files of the chip that may ever be written, and those that end the manual mode."""
        ordner = os.listdir(self.pfad(self.HW))
        pwm = [f"pwm{nr}" for nr in self.KANAELE]
        return pwm, [f"{name}_enable" for name in pwm if f"{name}_enable" in ordner]

    def heil(self, namen):
        for name in namen:
            for art in ("read", "write"):
                self.fehler(f"{self.WAHR}/{name}", art, None)

    def pruefe(self, schalter):
        nummern = {e["nr"] for e in self.zustand.offen()}
        for name in schalter:
            if self.lies(name) == "1":
                self.assertTrue(nummern & {int(name[3:-7])}, f"{name} is manual and nobody would notice a crash")

    def test_random_faults(self):
        self.WAHR = os.path.realpath(self.pfad(self.HW))[len(self.wurzel) + 1:]
        pwm, schalter = self.dateien()
        anfang = {name: self.lies(name) for name in pwm + schalter}
        erlaubt = {"fan_control_watchdog", *pwm, *schalter}
        for saat in saaten(self.SAATEN):
            with self.subTest(saat=saat):
                wuerfel = random.Random(saat)
                for name, wert in anfang.items():
                    self.aendere(f"{self.HW}/{name}", wert)
                self.neu()
                self.cpu = Cpu(50)
                cfg = self.einstellungen()
                self.regler(cfg)
                for _ in range(30):
                    self.zufall(wuerfel, pwm, schalter, cfg)
                    self.laufe(wuerfel.choice((0, 1, 5, 30)))
                    self.pruefe(schalter)
                self.heil(pwm + schalter)
                heiss, unser = self.r.ueberhitzt, {f"pwm{e['nr']}" for e in self.zustand.offen()}
                self.assertEqual((self.r.freigeben(), self.zustand.offen()), ([], []))
                for name in schalter:
                    # when the channel was free, the "firmware" may have chosen another automatic mode
                    self.assertIn(self.lies(name), (anfang[name], "0", "2", "5"))
                for name in () if schalter else unser:
                    self.assertGreaterEqual(int(self.lies(name)), 255 if heiss else 51)
                geschrieben = self.neu()
                self.assertLessEqual({n for n, _ in geschrieben}, erlaubt)
                self.assertLessEqual({w for n, w in geschrieben if n in schalter}, {"0", "1", "2", "5"})
                self.assertEqual([w for n, w in geschrieben if n in pwm and int(w) < 51], [])

    def zufall(self, wuerfel, pwm, schalter, cfg):
        name, was = wuerfel.choice(pwm + schalter), wuerfel.randrange(10)
        if was == 0:
            self.fehler(f"{self.WAHR}/{name}", "write", wuerfel.choice(("EIO", "EBUSY", "EACCES", "EINVAL")))
        elif was == 1:
            self.fehler(f"{self.WAHR}/{name}", "read", wuerfel.choice(("EIO", "ENODATA")))
        elif was == 2 and name in schalter:         # the firmware, not a user: somebody else's 1 has no record
            self.aendere(f"{self.HW}/{name}", wuerfel.choice((0, 2, 5)))
        elif was == 2:
            self.aendere(f"{self.HW}/{name}", wuerfel.randrange(256))
        elif was == 3:
            self.cpu.temp = wuerfel.choice((None, 20, 50, 80, 92, 99, 0, 200))
        elif was == 4:
            self.r.nach_standby()
        elif was == 5:
            self.regler(cfg)                        # killed and started again, records left over
        elif was == 6:
            self.r.neu_laden(self.einstellungen(wuerfel.choice(("cool", "normal", "quiet"))))
        elif was == 7:
            self.cpu.verlaesslich = wuerfel.random() < .5
        else:
            self.heil(pwm + schalter)
            if was == 9:                            # nothing is broken: a hot CPU means full speed
                self.laufe(40)
                for nr in self.KANAELE:
                    if self.cpu.temp in (92, 99) and self.stand(f"fan{nr}", self.GERAET)[0] != "error":
                        self.assertGreaterEqual(int(self.lies(f"pwm{nr}")), 249)     # drivers round


class ChaosPacht(Chaos):
    MASCHINE, HW, GERAET, SAATEN = "board_nct6687d", HW, None, 5


class ChaosIte(Chaos):
    MASCHINE, HW, GERAET, SAATEN = "board_it87", HW, None, 5


class ChaosOcto(Chaos):
    MASCHINE, HW, GERAET, SAATEN = "hub_octo", HW, None, 5


class ChaosSmart2(Chaos):
    MASCHINE, HW, GERAET, SAATEN, KANAELE = "hub_nzxtsmart2", HW, None, 5, (1, 2)

    def dateien(self):
        return ["pwm1", "pwm2"], []                 # the enable files are never written


class Manuell(Regeln):
    MASCHINE = "board_manual"

    def test_needs_the_confirmation(self):
        self.regler(self.cfg(fan2=RUHIG))
        self.laufe(30)
        self.assertEqual((self.schreibfolge(), self.stand("fan2")), ([], ("error", "already_manual")))
        self.regler(self.cfg(fan2=dict(RUHIG, accept_manual=True)))
        self.laufe(4)
        self.assertEqual(self.stand("fan2"), "ok")
        (eintrag,) = self.zustand.offen()
        self.assertEqual((eintrag["fremd"], eintrag["ziel"]), (True, [["pwm2_enable", "5"]]))
        self.r.freigeben()
        self.assertEqual(self.lies("pwm2_enable"), "5", "the automatic mode of the chip, not manual mode again")


class Smart2(Regeln):
    MASCHINE = "hub_nzxtsmart2"

    def test_enable_is_never_written(self):
        self.fehler(f"{HW}/pwm1_enable", "write", "EOPNOTSUPP")
        self.regler(self.cfg(fan1=dict(RUHIG, **LUEFTER), fan3=RUHIG))
        vorher = self.lies("pwm1")
        self.laufe(4)
        self.assertEqual(self.stand("fan1"), "ok")
        self.assertEqual(self.stand("fan3"), ("error", "not_controllable"))
        self.assertEqual(next(iter(self.r.status.values()))["channels"]["fan3"]["detail"], "no_fan")
        self.r.freigeben()
        self.assertEqual({n for n, _ in self.neu()}, {"pwm1"})
        self.assertEqual(self.lies("pwm1"), vorher if int(vorher) >= 51 else "255")


class PwmFan(Regeln):
    MASCHINE = "sbc_pwmfan_free"

    def test_enable_is_never_written(self):
        self.regler(self.cfg(fan1=dict(RUHIG, **LUEFTER)))
        self.laufe(4)
        self.r.freigeben()
        self.assertEqual(self.neu(), [("pwm1", "82"), ("pwm1", "255")])


class PwmFanKernel(Regeln):
    MASCHINE = "arm_sbc"

    def test_the_kernel_regulates_it(self):
        self.regler(self.cfg(None, {"force": True}, fan1=RUHIG))
        self.laufe(30)
        self.assertEqual((self.schreibfolge(), self.stand("fan1")), ([], ("error", "not_controllable")))


class Dell(Regeln):
    MASCHINE = "laptop_dell"
    ALLE = {f"fan{n}": dict(LUEFTER, mode="fixed", duty=20, source="cpu") for n in (1, 2, 3)}

    def test_all_or_none(self):
        zwei = {k: self.ALLE[k] for k in ("fan1", "fan2")}
        self.regler(self.cfg(None, {"force": True}, **zwei))
        self.laufe(30)
        self.assertEqual((self.schreibfolge(), self.stand("fan1"), self.stand("fan2")),
                         ([], ("error", "needs_all"), ("error", "needs_all")))

    def test_needs_force(self):
        self.regler(self.cfg(**self.ALLE))
        self.laufe(30)
        self.assertEqual((self.schreibfolge(), self.stand("fan1")), ([], ("error", "not_controllable")))

    def test_one_switch_for_all(self):
        self.regler(self.cfg(None, {"force": True}, **self.ALLE))
        self.laufe(1)
        self.assertEqual(self.neu(), [("pwm1_enable", "1"), ("pwm1", "128"), ("pwm2", "128"), ("pwm3", "128")],
                         "20 % is rounded up to the next step the device knows")
        self.r.neu_laden(self.cfg(None, {"force": True}, **{k: self.ALLE[k] for k in ("fan1", "fan3")}))
        self.assertEqual(set(self.neu()), {("pwm1_enable", "2")}, "one channel back to auto takes all of them along")
        self.laufe(30)
        self.assertEqual((self.neu(), self.stand("fan1"), self.zustand.offen()), ([], ("error", "needs_all"), []))

    def test_error_on_one_channel(self):
        self.streikt("pwm3")
        self.regler(self.cfg(None, {"force": True}, **self.ALLE))
        self.laufe(1)
        self.assertEqual(self.neu()[-1], ("pwm1_enable", "2"))
        self.assertEqual((self.stand("fan1"), self.zustand.offen()), (("error", "write_failed"), []))
        self.laufe(60)
        self.assertEqual(self.schreibfolge()[-1][1], "2")


class ChaosDell(Regeln):
    """The one switch cannot be read: only the log tells who has the fans."""
    MASCHINE, ALLE = Dell.MASCHINE, Dell.ALLE

    def test_random_faults(self):
        ort = os.path.realpath(self.pfad(HW))[len(self.wurzel) + 1:]
        for saat in saaten(8):
            with self.subTest(saat=saat):
                wuerfel, wahl = random.Random(saat), self.ALLE
                self.cpu = Cpu(50)
                self.regler(self.cfg(None, {"force": True}, **wahl))
                for _ in range(20):
                    was = wuerfel.randrange(6)
                    if was == 0:
                        self.fehler(f"{ort}/pwm{wuerfel.choice((1, 2, 3))}", "write", "EIO")
                    elif was == 1:
                        self.cpu.temp = wuerfel.choice((None, 50, 95))
                    elif was == 2:
                        wahl = wuerfel.choice((self.ALLE, {"fan1": self.ALLE["fan1"]}))
                        self.r.neu_laden(self.cfg(None, {"force": True}, **wahl))
                    elif was == 3:
                        self.r.nach_standby()
                    elif was == 4:
                        self.regler(self.cfg(None, {"force": True}, **wahl))
                    else:
                        for nr in (1, 2, 3):
                            self.fehler(f"{ort}/pwm{nr}", "write", None)
                    self.laufe(wuerfel.choice((1, 6, 30)))
                    schalter = [w for p, w in self.schreibfolge() if p.endswith("pwm1_enable")]
                    if schalter and schalter[-1] == "1":
                        self.assertTrue(self.zustand.offen())
                for nr in (1, 2, 3):
                    self.fehler(f"{ort}/pwm{nr}", "write", None)
                self.assertEqual((self.r.freigeben(), self.zustand.offen()), ([], []))
                schalter = [w for p, w in self.schreibfolge() if p.endswith("pwm1_enable")]
                self.assertEqual(schalter[-1:], ["2"] if schalter else [])


class Nct6687d(Regeln):
    MASCHINE = "board_nct6687d"

    def test_lease(self):
        self.regler(self.cfg(fan1=RUHIG, fan3=RUHIG))
        self.laufe(0)
        folge = self.neu()
        self.assertEqual(folge[0], ("fan_control_watchdog", "30"))
        self.assertEqual([n for n, _ in folge if n.endswith("_enable")], ["pwm1_enable", "pwm3_enable"])
        self.laufe(20)
        self.assertGreaterEqual(self.neu().count(("fan_control_watchdog", "30")), 9, "every cycle")
        self.cpu.temp = None
        self.laufe(20)
        self.assertGreaterEqual(self.neu().count(("fan_control_watchdog", "30")), 9, "also in the fail-safe")
        self.r.neu_laden(self.cfg(fan3=RUHIG))
        self.assertEqual(self.neu(), [("pwm1_enable", "2")], "the lease goes on for the other channel")
        self.r.freigeben()
        self.assertEqual(self.neu(), [("pwm3_enable", "2"), ("fan_control_watchdog", "0")])

    def test_lease_cannot_be_renewed(self):
        self.regler(self.cfg(fan1=RUHIG))
        self.laufe(4)
        self.fehler(f"{HW}/fan_control_watchdog", "write", "EIO")
        self.laufe(4)
        self.assertEqual((self.stand("fan1"), self.lies("pwm1_enable")), (("error", "write_failed"), "2"))


class Mainline(Regeln):
    MASCHINE = "intel_nvidia_kraken"
    BOARD = "nct6687@nct6687.2592"

    def test_no_write_bit(self):
        ((geraet_id),) = [g.id for g in self.modell.finde(None).geraete if g.klasse == "board"]
        self.regler(self.cfg(geraet_id, {"force": True}, fan2=RUHIG))
        self.laufe(30)
        self.assertEqual((self.schreibfolge(), self.stand("fan2")), ([], ("error", "not_controllable")))


LEER = tuple(f"pwm{n}" for n in range(5, 11))       # connectors of hub_arctic without a fan


class Arctic(Regeln):
    MASCHINE = "hub_arctic"

    def alle(self):
        return self.cfg(**{f"fan{n}": dict(RUHIG, **LUEFTER) for n in range(1, 5)})

    def test_all_ten_channels(self):
        self.regler(self.alle())
        self.cpu.temp = 75
        self.laufe(0)
        folge = self.neu()
        self.assertEqual(sorted(n for n, _ in folge), sorted(f"pwm{n}" for n in range(1, 11)))
        self.assertEqual({w for n, w in folge if n in LEER}, {"102"}, "empty connectors keep the driver's value")
        self.assertEqual({w for n, w in folge if n not in LEER}, {"178"})
        self.laufe(30)
        self.assertEqual(self.neu(), [], "the cache of the driver is no answer of the device")
        self.r.nach_standby()
        self.laufe(1)
        self.assertEqual(len(self.neu()), 10, "the driver resets its cache during standby")
        self.r.freigeben()
        self.assertEqual(self.neu(), [(f"pwm{n}", "102") for n in range(1, 5)])

    def test_one_fan_alone_is_refused(self):
        """Every write sends all ten values, so the fans without consent would change too."""
        self.regler(self.cfg(fan4=dict(RUHIG, **LUEFTER)))
        self.laufe(30)
        self.assertEqual((self.schreibfolge(), self.stand("fan4")), ([], ("error", "needs_all")))

    def test_taking_one_fan_out_gives_all_back(self):
        self.regler(self.alle())
        self.laufe(5)
        self.neu()
        cfg = self.alle()
        for geraet in cfg["cooling"]["devices"].values():
            del geraet["channels"]["fan2"]
        self.r.neu_laden(cfg)
        self.assertEqual(self.neu(), [(f"pwm{n}", "102") for n in range(1, 5)])
        self.laufe(30)
        self.assertEqual((self.neu(), self.stand("fan1")), ([], ("error", "needs_all")))


class Octo(Regeln):
    MASCHINE = "hub_octo"

    def test_writes_rarely(self):
        """Every write rewrites the settings stored in the device."""
        self.regler(self.cfg(fan1=dict(RUHIG, **LUEFTER)))
        zeiten, wuerfel = [], random.Random(1)
        for _ in range(300):
            self.cpu.temp = wuerfel.uniform(45, 84)
            vorher = len(self.schreibfolge())
            rest = self.r.schritt()
            if len(self.schreibfolge()) > vorher:
                zeiten.append(self.uhr.jetzt)
            self.uhr.jetzt += rest
        self.assertGreater(len(zeiten), 5)
        self.assertGreaterEqual(min(b - a for a, b in zip(zeiten, zeiten[1:])), 9.9)
        werte = [int(w) for _, w in self.neu()]
        self.assertGreaterEqual(min(abs(a - b) for a, b in zip(werte, werte[1:])), 12)

    def test_overtemp_does_not_wait_for_the_next_cycle(self):
        self.regler(self.cfg(fan1=dict(RUHIG, **LUEFTER)))
        self.laufe(35)
        self.cpu.temp = 95
        self.laufe(4)
        self.assertEqual(self.lies("pwm1"), "255")

    def test_release(self):
        """No automatic mode: the old speed, but never a stopped or very slow fan, and not while the CPU is hot."""
        for vorher, temp, danach in ((89, 50, "89"), (0, 50, "255"), (40, 50, "255"), (89, 95, "255")):
            with self.subTest(vorher=vorher, temp=temp):
                self.aendere(f"{HW}/pwm1", vorher)
                self.cpu.temp = temp
                self.regler(self.cfg(fan1=RUHIG))
                self.laufe(25)
                self.r.freigeben()
                self.assertEqual((self.lies("pwm1"), self.zustand.offen()), (danach, []))


class D5Next(Octo):
    MASCHINE = "aio_d5next"

    def test_pump_is_never_slow(self):
        self.regler(self.cfg(fan1=dict(LUEFTER, mode="fixed", duty=20, source="cpu", min_duty=0)))
        self.laufe(30)
        self.assertEqual(self.lies("pwm1"), "128", "the label says pump, whatever the settings say")

    def test_writes_rarely(self):
        self.regler(self.cfg(fan2=dict(RUHIG, **LUEFTER)))
        self.laufe(100)
        self.assertEqual({n for n, _ in self.neu()}, {"pwm2"})


class Aquaero(Regeln):
    MASCHINE = "hub_aquaero"

    def test_needs_force(self):
        self.regler(self.cfg(fan1=RUHIG))
        self.laufe(30)
        self.assertEqual((self.schreibfolge(), self.stand("fan1")), ([], ("error", "not_controllable")))
        self.regler(self.cfg(None, {"force": True}, fan1=RUHIG))
        self.laufe(1)
        self.assertEqual((len(self.neu()), self.stand("fan1")), (1, "ok"))


class Corsair(Regeln):
    MASCHINE = "amd_radeon_corsair"

    def test_hub_mode(self):
        hub = next(g.id for g in self.modell.finde(None).geraete if g.name == "corsaircpro")
        self.regler(self.cfg(hub, fan3=RUHIG))
        self.laufe(2)
        self.assertEqual(self.zustand.offen()[0]["ziel"], [["pwm3", "255"]], "its own curve cannot be read")
        self.assertEqual({n for n, _ in self.neu()}, {"pwm3"})


class Thinkpad(Regeln):
    MASCHINE = "laptop_igpu_dgpu"

    def bereit(self, frist):
        (self.geraet_id,) = [g.id for g in self.modell.finde(None).geraete if g.name == "thinkpad"]
        self.HW = "sys/class/hwmon/" + os.path.basename(self.modell.finde(None).geraet(self.geraet_id).pfad)
        self.aendere("sys/module/thinkpad_acpi/parameters/fan_control", "Y")
        self.aendere("sys/bus/platform/drivers/thinkpad_hwmon/fan_watchdog", frist)
        for name in ("pwm1", "pwm1_enable"):
            self.fehler(f"{self.HW}/{name}", "write", None)
            self.fehler(os.path.realpath(self.pfad(f"{self.HW}/{name}"))[len(self.wurzel) + 1:], "write", None)
        self.aendere(f"{self.HW}/pwm1_enable", 2)

    def test_watchdog_of_the_driver(self):
        self.bereit(8)
        self.regler(self.cfg(self.geraet_id, {"force": True}, fan1=dict(RUHIG, **LUEFTER)))
        self.laufe(0)
        self.assertEqual(self.neu()[0], ("pwm1_enable", "1"))
        self.laufe(40)
        self.assertGreaterEqual(len(self.neu()), 9, "at least every 4 s, also when nothing changed")

    def test_locked_by_the_module(self):
        self.bereit(0)
        self.aendere("sys/module/thinkpad_acpi/parameters/fan_control", "N")
        self.regler(self.cfg(self.geraet_id, {"force": True}, fan1=RUHIG))
        self.laufe(30)
        self.assertEqual((self.schreibfolge(), self.stand("fan1")), ([], ("error", "not_controllable")))


class Kraken(Regeln):
    MASCHINE = "intel_nvidia_kraken"
    ID = "kraken2023@usb-1e71:300e#e0e3901d"

    def test_upload_as_version_1_did(self):
        einst = {"pump": {"mode": "preset", "preset": "cool"}, "fan": {"mode": "fixed", "duty": 60}}
        self.regler(self.cfg(self.ID, **einst))
        self.laufe(0)
        folge = self.schreibfolge()
        self.assertEqual(len(folge), 2 * 43)
        self.assertEqual((self.stand("pump"), self.stand("fan"), self.zustand.offen()), ("ok", "ok", []))
        from cpuinfo.cooling import kurven
        erwartet = []
        for nr, rolle, name in ((1, "pump", "cool"), (2, "fan", {"mode": "fixed", "duty": 60})):
            pwm = [round(p * 255 / 100) for p in kurven.kurve_kraken(rolle, name)]
            erwartet += [(f"pwm{nr}", str(max(pwm[:kurven.VOLL_AB - 20]))), (f"pwm{nr}_enable", "1")]
            erwartet += [(f"temp{nr}_auto_point{stelle}_pwm", str(punkt)) for stelle, punkt in enumerate(pwm, 1)]
            erwartet += [(f"pwm{nr}_enable", "2")]
        self.assertEqual([(os.path.basename(pfad), str(wert)) for pfad, wert in folge], erwartet)

    def test_only_when_needed(self):
        self.regler(self.cfg(self.ID, pump={"mode": "preset", "preset": "cool"}))
        runden, ende = 0, self.uhr.jetzt + 100
        while self.uhr.jetzt < ende:
            self.uhr.jetzt += self.r.schritt()
            runden += 1
        self.assertLessEqual(runden, 11, "at most one wake-up in 10 s")
        self.assertEqual(len(self.neu()), 43)
        self.aendere(f"{HW}/pwm1_enable", 1)
        self.laufe(11)
        self.assertEqual(len(self.neu()), 41, "not in curve mode: without the fixed value first")
        self.r.nach_standby()
        self.laufe(1)
        self.assertEqual(len(self.neu()), 43)
        self.r.neu_laden(self.cfg(self.ID, pump={"mode": "preset", "preset": "quiet"}))
        self.laufe(0)
        self.assertEqual(len(self.neu()), 43)
        self.r.freigeben()
        self.assertEqual(self.neu(), [], "the cooler goes on by itself")

    def test_also_for_the_unit_of_version_1(self):
        self.regler(self.cfg(self.ID, pump={"mode": "preset", "preset": "cool"}), alt=True)
        self.laufe(1)
        self.assertEqual(self.stand("pump"), "ok")

    def test_interrupted_upload(self):
        """Killed between 'fixed speed' and 'curve', the cooler would stay at a fixed speed for ever."""
        einst = {"mode": "preset", "preset": "cool"}
        self.regler(self.cfg(self.ID, pump=einst))
        import cpuinfo.cooling.regler as modul
        vorher, anzahl = modul.schreibe, []

        class Getoetet(BaseException):
            pass

        def schreibe(pfad, wert):
            if len(anzahl) == 20:
                raise Getoetet
            anzahl.append(pfad)
            vorher(pfad, wert)
        modul.schreibe = schreibe
        self.addCleanup(setattr, modul, "schreibe", vorher)
        with self.assertRaises(Getoetet):
            self.r.schritt()
        self.assertEqual(self.lies("pwm1_enable"), "1")
        self.assertEqual(self.zustand.wiederherstellen(), [])
        self.assertEqual(self.lies("pwm1_enable"), "2")
        from cpuinfo.cooling import kurven
        punkte = [self.lies(f"temp1_auto_point{n}_pwm") for n in range(1, 41)]
        self.assertEqual(punkte, [str(round(p * 255 / 100)) for p in kurven.kurve_kraken("pump", einst)])

    def test_failed_upload(self):
        self.regler(self.cfg(self.ID, pump={"mode": "preset", "preset": "cool"}))
        self.streikt("temp1_auto_point30_pwm")
        self.laufe(30)
        self.assertEqual((self.stand("pump"), len(self.zustand.offen())), (("error", "write_failed"), 1))
        self.streikt(None)
        self.laufe(11)
        self.assertEqual((self.stand("pump"), self.lies("pwm1_enable"), self.zustand.offen()), ("ok", "2", []))

    def test_no_permission(self):
        self.fehler(f"{HW}/temp1_auto_point30_pwm", "write", "EACCES")
        self.regler(self.cfg(self.ID, pump={"mode": "preset", "preset": "cool"}))
        self.laufe(30)
        self.assertEqual((self.stand("pump"), self.schreibfolge()), (("error", "no_permission"), []))


class Kraken53(Regeln):
    MASCHINE = "aio_x53"

    def test_without_a_status_report(self):
        self.regler(self.cfg(pump={"mode": "preset", "preset": "normal"}))
        self.laufe(60)
        self.assertEqual((self.stand("pump"), self.lies("pwm1_enable"), len(self.neu())), ("ok", "2", 41))


class Temperaturen(Regeln):
    """Quellen: what the curves follow."""
    MASCHINE = "intel_nvidia_kraken"
    NUR = None

    def quellen(self):
        kuehlung = self.modell.finde(None)
        return kuehlung, self.modul.Quellen(kuehlung, lambda neu: self.cpu, self.uhr)

    def test_liquid_of_the_cooler_for_a_board_fan(self):
        kuehlung, quellen = self.quellen()
        kraken, board = kuehlung.geraete[:2]
        self.assertEqual((quellen.wert("liquid", kraken), quellen.wert("liquid", board)), ((29.4, "ok"),) * 2)
        self.fehler(f"{HW}/temp1_input", "read", "ENODATA")
        self.assertEqual(quellen.wert("liquid", board), (None, "lost"))

    def test_nvidia(self):
        kuehlung, quellen = self.quellen()
        temp, art = quellen.wert("gpu", kuehlung.geraete[1])
        self.assertEqual(art, "ok")
        self.assertTrue(20 < temp < 100)
        self.cpu.temp = 10
        self.assertEqual(quellen.wert("max", kuehlung.geraete[1]), (temp, "ok"))
        self.cpu.temp = 99
        self.assertEqual(quellen.wert("max", kuehlung.geraete[1]), (99, "ok"))


class GpuSchlaeft(Regeln):
    MASCHINE = "amd_radeon_corsair"
    NUR = None
    HW = "sys/class/hwmon/hwmon21"

    def test_curve_minimum(self):
        from cpuinfo.gpu import drm
        for karte in drm.finde_karten():
            self.aendere(karte.geraet[len(self.wurzel):] + "/power/runtime_status", "suspended")
        self.regler(self.cfg(BOARD, fan2=dict(RUHIG, source="gpu", **LUEFTER)))
        self.laufe(30)
        self.assertEqual((self.lies("pwm2"), self.stand("fan2")), (str(round(.25 * 255)), "ok"))
        self.assertEqual(self.r.quellen.wert("max", None), (50.0, "ok"))

    def test_awake(self):
        self.regler(self.cfg(BOARD, fan2=dict(RUHIG, source="gpu", **LUEFTER)))
        temp, art = self.r.quellen.wert("gpu", None)
        self.assertEqual(art, "ok")
        self.assertTrue(20 < temp < 110)


if __name__ == "__main__":
    unittest.main()
