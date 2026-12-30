"""service.py: the loop with an injected clock, and the real process with its signals, lock and supervisor."""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
import unittest

from . import REPO, fake
from .test_regler import BOARD, LUEFTER, RUHIG, Uhr

HW = "sys/class/hwmon/hwmon21"
KRAKEN = "kraken2023@usb-1e71:300e#e0e3901d"
PROGRAMM = "import sys; from cpuinfo.service import dienst, restore_fans; "


@unittest.skipUnless(sys.platform.startswith("linux"), "the package runs on Linux only")
class Dienste(fake.Maschine):
    MASCHINE = "amd_radeon_corsair"
    NUR = ("base", "cpu", "cooling")

    def setUp(self):
        super().setUp()
        from cpuinfo import config, paths, service
        from cpuinfo.cooling import status, zustand
        self.config, self.paths, self.service, self.status, self.zustand = config, paths, service, status, zustand
        pause, zustand.PAUSE = zustand.PAUSE, 0
        self.addCleanup(setattr, zustand, "PAUSE", pause)
        self.uhr, self.zeilen = Uhr(), []
        for name, wert in (("_melde", self.zeilen.append), ("ENDPAUSE", 0)):
            self.addCleanup(setattr, service, name, getattr(service, name))
            setattr(service, name, wert)

    def stelle(self, geraet=BOARD, flaggen=None, **kanaele):
        """Writes the settings of one device into the file."""
        def setze(cfg):
            cfg["cooling"]["devices"][geraet] = dict(flaggen or {}, channels=kanaele)
        self.config.aendern(setze)
        datei = self.config.pfad() if hasattr(self.config, "pfad") else self.paths.config_datei()
        self._zeit = getattr(self, "_zeit", time.time_ns()) + 10 ** 9
        os.utime(datei, ns=(self._zeit, self._zeit))

    def lies(self, name, hw=HW):
        with open(self.pfad(f"{hw}/{name}"), encoding="utf-8") as datei:
            return datei.read().strip()

    def lage(self):
        """status.json as it is: status.lies() would look for the process in the fixture."""
        return self.status._lade(self.paths.status_datei())

    def dienst(self, **mehr):
        dienst = self.service._Dienst(uhr=self.uhr, **mehr)
        self.addCleanup(dienst.ende)
        dienst.beginne()
        return dienst

    def laufe(self, dienst, sekunden):
        ende = self.uhr.jetzt + sekunden
        while self.uhr.jetzt < ende:
            rest = dienst.runde()
            if rest is None:
                return None
            self.uhr.jetzt += max(rest, 0.01)
        return True

    def namen(self):
        return {os.path.basename(p) for p, _ in self.schreibfolge()}


class Schleife(Dienste):
    def test_only_what_is_configured(self):
        self.stelle(fan1={"mode": "auto"}, fan2=RUHIG)
        dienst = self.dienst()
        self.laufe(dienst, 30)
        self.assertEqual(self.lies("pwm2_enable"), "1")
        self.assertEqual(self.namen(), {"pwm2", "pwm2_enable"})
        inhalt = self.lage()
        self.assertEqual(inhalt["devices"][BOARD]["channels"], {"fan2": {"state": "ok"}})
        self.assertEqual(dienst.ende(), 0)
        self.assertEqual((self.lies("pwm2_enable"), self.zustand.offen()), ("5", []))
        self.assertIsNone(self.lage())
        self.assertEqual(dienst.ende(), 0)

    def test_nothing_to_do(self):
        self.stelle(fan1={"mode": "auto", "label": "Rear"})
        dienst = self.dienst()
        self.assertIsNone(dienst.runde())
        dienst.ende()
        self.assertEqual(self.schreibfolge(), [])

    def test_last_channel_back_to_auto(self):
        self.stelle(fan2=RUHIG)
        dienst = self.dienst()
        self.assertTrue(self.laufe(dienst, 10))
        self.stelle(fan2={"mode": "auto"})
        self.assertIsNone(dienst.runde())
        dienst.ende()
        self.assertEqual((self.lies("pwm2_enable"), self.zustand.offen()), ("5", []))

    def test_settings_are_read_only_when_they_changed(self):
        self.stelle(fan2=dict(LUEFTER, mode="fixed", duty=40, source="cpu"))
        dienst = self.dienst()
        self.laufe(dienst, 120)
        self.assertEqual((dienst.geladen, self.lies("pwm2")), (1, "102"))
        self.stelle(fan2=dict(LUEFTER, mode="fixed", duty=80, source="cpu"))
        vorher = self.uhr.jetzt
        dienst.runde(geweckt=True)
        self.assertEqual((dienst.geladen, self.lies("pwm2")), (2, "204"))
        self.assertLess(self.uhr.jetzt - vorher, 1)
        self.assertEqual(tuple(self.lage()["applied"]), self.config.marke())

    def test_unreadable_settings_keep_the_fans_under_control(self):
        """Somebody saves half a file: that is no reason to change anything."""
        self.stelle(fan2=RUHIG)
        dienst = self.dienst()
        self.laufe(dienst, 10)
        echt = self.config.laden

        def kaputt():
            cfg = echt()
            cfg["cooling"]["devices"] = {}
            cfg.nur_lesen = "unreadable"
            return cfg
        self.config.laden = kaputt
        self.addCleanup(setattr, self.config, "laden", echt)
        for _ in range(5):
            self.assertIsNotNone(dienst.runde(geweckt=True))
        self.assertEqual((self.lies("pwm2_enable"), len(self.zeilen)), ("1", 1))

    def test_leftovers_of_a_killed_service(self):
        self.stelle(fan2=RUHIG)
        erster = self.service._Dienst(uhr=self.uhr)
        erster.beginne()
        erster.runde()
        self.assertEqual(self.lies("pwm2_enable"), "1")
        erster._zu_ende = True                          # SIGKILL
        dienst = self.dienst()
        self.assertEqual((self.lies("pwm2_enable"), self.zeilen),
                         ("5", ["restored 1 channels left over from an earlier run"]))
        dienst.runde()
        self.assertEqual(self.lies("pwm2_enable"), "1")
        dienst.ende()
        self.assertEqual(self.lies("pwm2_enable"), "5")

    def test_leftovers_although_nothing_is_managed_any_more(self):
        self.stelle(fan2=RUHIG)
        erster = self.service._Dienst(uhr=self.uhr)
        erster.beginne()
        erster.runde()
        erster._zu_ende = True
        self.stelle(fan2={"mode": "auto"})
        self.assertIsNone(self.dienst().runde())
        self.assertEqual(self.lies("pwm2_enable"), "5")

    def test_resume(self):
        self.stelle(fan2=RUHIG)
        dienst = self.dienst()
        self.laufe(dienst, 10)
        self.aendere(f"{HW}/pwm2_enable", 5)
        self.aendere(f"{HW}/pwm2", 90)
        self.aendere("fake/boot_offset", 99999)
        dienst.runde()
        self.assertEqual((self.lies("pwm2_enable"), self.zeilen), ("1", ["resumed from standby"]))
        self.assertNotEqual(self.lies("pwm2"), "90")

    def test_unit_of_version_1(self):
        os.environ["RUNTIME_DIRECTORY"] = "/run/user/1000/cpuinfo"
        self.addCleanup(os.environ.pop, "RUNTIME_DIRECTORY", None)
        gesehen = []
        self.addCleanup(setattr, self.service, "_laufen", self.service._laufen)
        self.service._laufen = lambda signale, alt: gesehen.append(alt) or 0
        self.assertEqual((self.service.dienst(), gesehen), (0, [True]))
        self.stelle(fan2=RUHIG)
        dienst = self.dienst(alt=True)
        self.laufe(dienst, 30)
        self.assertEqual(self.schreibfolge(), [])
        self.assertEqual(self.lage()["devices"][BOARD]["channels"]["fan2"]["code"], "legacy_unit")

    def test_identify_without_anything_else(self):
        self.stelle(fan2={"mode": "identify", "since": int(time.time())})
        dienst = self.dienst()
        self.assertIsNotNone(dienst.runde())
        self.assertEqual(self.lies("pwm2"), "255")
        self.aendere(f"{HW}/fan2_input", 2500)
        self.laufe(dienst, 4)
        self.assertEqual(self.lage()["identify"]["tach"], 2)
        self.assertEqual(self.lies("pwm2_enable"), "5")

    def test_failing_release_is_repeated_at_the_end(self):
        self.stelle(fan2=RUHIG)
        dienst = self.dienst()
        dienst.runde()
        echt, versuche = self.zustand.schreibe, []

        def schreibe(pfad, wert):
            if pfad.endswith("pwm2_enable"):
                versuche.append(wert)
                if len(versuche) <= 2 * self.zustand.VERSUCHE:
                    raise OSError(5, "Input/output error")
            echt(pfad, wert)
        self.zustand.schreibe = schreibe
        self.addCleanup(setattr, self.zustand, "schreibe", echt)
        self.assertEqual(dienst.ende(), 0)
        self.assertEqual((self.lies("pwm2_enable"), self.zustand.offen()), ("5", []))

    def test_work_per_turn(self):
        """Few wake-ups and no search for files in the loop."""
        self.stelle(fan2=RUHIG)
        dienst = self.dienst()
        self.laufe(dienst, 20)
        gerufen = []
        for name in ("listdir", "scandir"):
            echt = getattr(os, name)
            self.addCleanup(setattr, os, name, echt)
            setattr(os, name, lambda *a, _e=echt, **k: gerufen.append(a) or _e(*a, **k))
        runden = dienst.runden
        self.laufe(dienst, 100)
        self.assertLessEqual(dienst.runden - runden, 51)
        self.assertEqual({a[0] for a in gerufen}, {self.pfad("proc")}, "other programs that control fans")
        self.assertLessEqual(len(gerufen), 2, "once a minute")


class Kuehler(Dienste):
    MASCHINE = "intel_nvidia_kraken"

    def test_curves_only(self):
        self.stelle(KRAKEN, pump={"mode": "preset", "preset": "cool"}, fan={"mode": "auto"})
        dienst = self.dienst()
        self.laufe(dienst, 20)
        runden = dienst.runden
        self.laufe(dienst, 100)
        self.assertLessEqual(dienst.runden - runden, 11, "at most 0.1 per second")
        self.assertEqual({n for n in self.namen() if n.startswith(("pwm2", "temp2"))}, set())
        dienst.ende()

    def test_resume(self):
        """The cooler may have been without power: nothing it shows tells whether it still has the curve."""
        self.stelle(KRAKEN, pump={"mode": "preset", "preset": "cool"})
        dienst = self.dienst()
        self.laufe(dienst, 60)
        anzahl = len(self.schreibfolge())
        self.aendere("fake/boot_offset", 99999)
        dienst.runde()
        self.assertEqual(len(self.schreibfolge()), 2 * anzahl)

    def test_also_with_the_unit_of_version_1(self):
        self.stelle(KRAKEN, pump={"mode": "preset", "preset": "cool"})
        self.laufe(self.dienst(alt=True), 5)
        self.assertIn("temp1_auto_point40_pwm", self.namen())

    def test_imports(self):
        """The service is small: no library that nobody asked for."""
        def setze(cfg, lcd=None):
            cfg["cooling"]["devices"][KRAKEN] = {"channels": {"pump": {"mode": "preset", "preset": "cool"}}}
            if lcd:
                cfg["cooling"]["devices"][KRAKEN]["lcd"] = {"mode": lcd}
        for lcd, verboten in ((None, {"PIL", "liquidctl", "cpuinfo.cooling.lcd"}), ("off", {"PIL"})):
            with self.subTest(lcd=lcd):
                self.config.aendern(lambda cfg, lcd=lcd: setze(cfg, lcd))
                programm = ("import sys; from cpuinfo import service; d = service._Dienst(); d.beginne(); d.runde(); "
                            "d.runde(); d.ende(); print(' '.join(sys.modules))")
                lauf = subprocess.run([sys.executable, "-c", programm], cwd=REPO, env=fake.umgebung(self.wurzel),
                                      stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
                self.assertEqual((lauf.returncode, lauf.stderr), (0, b""))
                module = set(lauf.stdout.decode().splitlines()[-1].split())
                verboten |= {"argparse", "curses", "ctypes", "socket", "cpuinfo.procs", "cpuinfo.llm",
                             "cpuinfo.history", "cpuinfo.cpu", "cpuinfo.werte", "cpuinfo.gpu.nvidia"}
                self.assertEqual(module & verboten, set())
                self.assertEqual([m for m in module if m.startswith(("cpuinfo.ui", "cpuinfo.lang"))], [])


class Anzeige(Dienste):
    """The display with a stand-in for lcd.Lcd: what is drawn is tested in test_lcd.py."""
    MASCHINE = "intel_nvidia_kraken"

    def setUp(self):
        super().setUp()
        from cpuinfo.cooling import lcd
        rufe = self.rufe = []

        class Lcd:
            def __init__(self, kennung, usb_pid, aufloesung, uhr):
                self.gezeigt, self.status, self._rest = False, {"state": "ok"}, 4.0

            def eintrag(self):
                return {"backend": "lcd", "device": KRAKEN, "usb": "1e71:300e", "ort": "e0e3901d"}

            def schritt(self, einst, cpu, fluessig, warm, kritisch):
                rufe.append((einst["mode"], cpu, fluessig, warm, kritisch))
                self.gezeigt = einst["mode"] != "off"
                return self._rest

            def trennen(self):
                rufe.append("trennen")

            def beenden(self):
                rufe.append("beenden")
                self.gezeigt = False
        self.addCleanup(setattr, lcd, "Lcd", lcd.Lcd)
        lcd.Lcd = Lcd

    def lcd(self, modus):
        self.stelle(KRAKEN, {"lcd": {"mode": modus}} if modus else {}, pump={"mode": "preset", "preset": "cool"})

    def test_temperature(self):
        self.lcd("cpu")
        dienst = self.dienst()
        dienst.runde()
        (ruf,) = self.rufe
        self.assertEqual(ruf[0], "cpu")
        self.assertTrue(20 < ruf[1] < 100 and ruf[2] == 29.4 and ruf[3] < ruf[4], ruf)
        self.assertEqual([e["backend"] for e in self.zustand.offen()], ["lcd"], "so that a crash is noticed")
        self.assertEqual(self.lage()["devices"][KRAKEN]["lcd"], {"state": "ok"})
        self.laufe(dienst, 40)
        self.assertLessEqual(len(self.rufe), 12)
        self.lcd("off")
        dienst.runde()
        self.assertEqual((self.rufe[-1][0], self.zustand.offen()), ("off", []))
        self.lcd("cpu")
        dienst.runde()
        self.lcd(None)
        dienst.runde()
        self.assertEqual((self.rufe[-1], self.zustand.offen()), ("beenden", []))

    def test_end(self):
        self.lcd("cpu")
        dienst = self.dienst()
        dienst.runde()
        dienst.ende()
        self.assertEqual((self.rufe[-1], self.zustand.offen()), ("beenden", []))

    def test_other_program(self):
        self.lcd("cpu")
        dienst = self.dienst()
        dienst.runde()
        self.aendere("proc/901/comm", "coolercontrold")
        self.laufe(dienst, 70)
        self.assertEqual((self.rufe[-1], self.zustand.offen()), ("beenden", []))
        self.assertEqual(self.lage()["devices"][KRAKEN]["lcd"]["code"], "conflict")
        anzahl = len(self.rufe)
        self.laufe(dienst, 50)
        self.assertEqual([r for r in self.rufe[anzahl:] if r != "beenden"], [])

    def test_resume(self):
        self.lcd("cpu")
        dienst = self.dienst()
        dienst.runde()
        self.aendere("fake/boot_offset", 99999)
        dienst.runde()
        self.assertEqual([self.rufe[1], self.rufe[2][0]], ["trennen", "cpu"])


class Prozesse(Dienste):
    """The real process. The times are real as well: it is woken by signals instead of being waited for."""

    def start(self, aufruf="dienst()", **umgebung):
        lauf = subprocess.Popen([sys.executable, "-c", PROGRAMM + f"sys.exit({aufruf})", "--service"], cwd=REPO,
                                env=fake.umgebung(self.wurzel, env=umgebung), stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        self.addCleanup(self.beende, lauf)
        return lauf

    @staticmethod
    def beende(lauf):
        if lauf.poll() is None:
            lauf.kill()
        lauf.communicate()

    def warte(self, bedingung, was="nothing happened", frist=20):
        ende = time.monotonic() + frist
        while not bedingung():
            self.assertLess(time.monotonic(), ende, was)
            time.sleep(0.01)

    def geregelt(self):
        return self.lies("pwm2_enable") == "1" and self.lage() is not None

    def fertig(self, lauf, code=0):
        ausgabe, _ = lauf.communicate(timeout=20)
        self.assertEqual(lauf.returncode, code, ausgabe.decode())
        return ausgabe.decode().splitlines()

    def laeuft(self, aufruf="dienst()", **umgebung):
        self.stelle(fan2=RUHIG)
        lauf = self.start(aufruf, **umgebung)
        self.warte(self.geregelt)
        return lauf

    def test_every_signal_gives_the_fans_back(self):
        for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            with self.subTest(sig=sig):
                lauf = self.laeuft()
                lauf.send_signal(sig)
                self.assertEqual(self.fertig(lauf), [])
                self.assertEqual((self.lies("pwm2_enable"), self.zustand.offen()), ("5", []))
                self.assertIsNone(self.lage())

    def test_killed_started_again_and_stopped(self):
        lauf = self.laeuft()
        lauf.kill()
        lauf.wait()
        self.assertEqual((self.lies("pwm2_enable"), len(self.zustand.offen())), ("1", 1))
        self.entferne(self.paths.status_datei()[len(self.wurzel) + 1:])
        lauf = self.laeuft()
        lauf.send_signal(signal.SIGTERM)
        self.assertEqual(self.fertig(lauf), ["restored 1 channels left over from an earlier run"])
        self.assertEqual(self.lies("pwm2_enable"), "5")

    def test_killed_and_restored(self):
        """ExecStopPost."""
        lauf = self.laeuft()
        lauf.kill()
        lauf.wait()
        self.assertEqual(self.fertig(self.start("restore_fans()")), ["restored 1 channels left over from an earlier run"])
        self.assertEqual((self.lies("pwm2_enable"), self.zustand.offen()), ("5", []))
        self.assertEqual(self.fertig(self.start("restore_fans()")), [])

    def test_restore_reports_a_failure(self):
        lauf = self.laeuft()
        lauf.kill()
        lauf.wait()
        self.fehler(f"{HW}/pwm2_enable", "write", "EIO")
        self.assertIn("could not be given back", self.fertig(self.start("restore_fans()"), 1)[0])
        self.assertEqual((self.lies("pwm2"), len(self.zustand.offen())), ("255", 1))

    def test_second_instance(self):
        lauf = self.laeuft()
        folge, offen = self.schreibfolge(), self.zustand.offen()
        self.assertEqual(self.fertig(self.start()), ["another cpuinfo service is running"])
        self.assertEqual(self.fertig(self.start("dienst(ueberwacht=True)")), ["another cpuinfo service is running"])
        self.assertEqual(self.fertig(self.start("restore_fans()")), [], "its ExecStopPost")
        self.assertEqual((self.schreibfolge(), self.zustand.offen()), (folge, offen))
        self.assertTrue(self.geregelt())
        lauf.send_signal(signal.SIGTERM)
        self.fertig(lauf)

    def test_wakes_up_for_new_settings(self):
        lauf = self.laeuft()
        self.stelle(fan2=dict(LUEFTER, mode="fixed", duty=90, source="cpu"))
        lauf.send_signal(signal.SIGUSR1)
        self.warte(lambda: self.lies("pwm2") == str(round(.9 * 255)), frist=5)
        self.stelle(fan2={"mode": "auto"})
        lauf.send_signal(signal.SIGUSR1)
        self.assertEqual(self.fertig(lauf), ["nothing to manage"])
        self.assertEqual(self.lies("pwm2_enable"), "5")

    def test_crash_in_the_loop(self):
        """A bug of ours: the fans are given back before the traceback is printed."""
        self.stelle(fan2=RUHIG)
        lauf = self.start("(setattr(__import__('cpuinfo.service').service._Anzeigen, 'status', None), dienst())[1]")
        self.assertIn("TypeError", self.fertig(lauf, 1)[-1])
        self.assertIn(("pwm2_enable", "1"), [(os.path.basename(p), w) for p, w in self.schreibfolge()])
        self.assertEqual((self.lies("pwm2_enable"), self.zustand.offen()), ("5", []))

    def test_systemd_watchdog(self):
        import socket
        adresse = os.path.join(self.wurzel, "n")
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as s:
            s.bind(adresse)
            s.settimeout(20)
            lauf = self.laeuft(NOTIFY_SOCKET=adresse)
            self.assertEqual(s.recv(100), b"WATCHDOG=1")
            lauf.send_signal(signal.SIGTERM)
            self.fertig(lauf)

    def test_measurement(self):
        datei = os.path.join(self.wurzel, "perf.json")
        lauf = self.laeuft(CPUINFO_PERF=datei)
        lauf.send_signal(signal.SIGTERM)
        self.fertig(lauf)
        with open(datei, encoding="utf-8") as quelle:
            inhalt = json.load(quelle)
        self.assertGreaterEqual(inhalt["iterations"], 1)
        self.assertEqual(inhalt["lcd_rendered"], 0)

    # ------------------------------------------------------------ supervised

    UEBERWACHT = "dienst(ueberwacht=True)"

    def kinder(self, lauf):
        """Process ids of the workers of this service."""
        with open(f"/proc/{lauf.pid}/task/{lauf.pid}/children", encoding="ascii") as datei:
            return [int(pid) for pid in datei.read().split()]

    def test_supervised_stop(self):
        lauf = self.laeuft(self.UEBERWACHT)
        self.assertEqual(len(self.kinder(lauf)), 1)
        lauf.send_signal(signal.SIGTERM)
        self.fertig(lauf)
        self.assertEqual((self.lies("pwm2_enable"), self.zustand.offen(), self.lage()), ("5", [], None))

    def test_supervised_new_settings(self):
        lauf = self.laeuft(self.UEBERWACHT)
        self.stelle(fan2={"mode": "auto"})
        lauf.send_signal(signal.SIGUSR1)
        self.assertEqual(self.fertig(lauf), ["nothing to manage"])
        self.assertEqual(self.lies("pwm2_enable"), "5")

    def kurz(self, **werte):
        """The supervised service with other times."""
        setzen = ", ".join(f"setattr(s, '{name}', {wert!r})" for name, wert in werte.items())
        return f"(s := __import__('cpuinfo.service').service, {setzen}, s.dienst(ueberwacht=True))[-1]"

    def test_worker_killed(self):
        lauf = self.laeuft(self.kurz(WARTEN=(0.3, 1.0)))
        (alt,) = self.kinder(lauf)
        os.kill(alt, signal.SIGKILL)
        self.warte(lambda: self.lies("pwm2_enable") == "5", "not given back")
        self.warte(lambda: self.kinder(lauf) not in ([], [alt]), "no new worker")
        self.warte(self.geregelt)
        lauf.send_signal(signal.SIGTERM)
        zeilen = self.fertig(lauf)
        self.assertEqual(zeilen[0], "restored 1 channels after the worker had stopped")
        self.assertIn("ended unexpectedly", zeilen[1])
        self.assertEqual(self.lies("pwm2_enable"), "5")

    def test_worker_hangs(self):
        lauf = self.laeuft(self.kurz(HERZSCHLAG=3.0, WARTEN=(30.0, 60.0)))
        (alt,) = self.kinder(lauf)
        os.kill(alt, signal.SIGSTOP)
        self.warte(lambda: self.lies("pwm2_enable") == "5", "not given back")
        self.assertIsNone(self.lage())
        lauf.send_signal(signal.SIGTERM)                # during the pause before the next start
        self.assertEqual(self.fertig(lauf)[0], "the worker does not answer any more")

    def test_worker_ignores_the_end(self):
        lauf = self.laeuft(self.kurz(FRIST=0.5))
        (alt,) = self.kinder(lauf)
        os.kill(alt, signal.SIGSTOP)
        lauf.send_signal(signal.SIGTERM)
        self.fertig(lauf)
        self.assertEqual((self.lies("pwm2_enable"), self.zustand.offen()), ("5", []))

    def test_supervisor_killed(self):
        """The worker notices it in its next turn, gives the fans back and frees the lock."""
        lauf = self.laeuft(self.UEBERWACHT)
        (kind,) = self.kinder(lauf)
        lauf.kill()
        self.warte(lambda: self.lies("pwm2_enable") == "5", "not given back")
        self.warte(lambda: not os.path.exists(f"/proc/{kind}") or self.service._sperren(False) is not None)
        self.assertEqual(self.zustand.offen(), [])


if __name__ == "__main__":
    unittest.main()
