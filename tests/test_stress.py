"""stress.py: who may start load, when it has to stop, and the processes behind it (without burning any CPU)."""

from __future__ import annotations

import os
import signal
import sys
import time
import unittest
from unittest import mock

from . import fake

LINUX = sys.platform.startswith("linux")


class Kern:
    def __init__(self, *threads):
        self.threads = list(threads)


class FalscherMonitor:
    """What the guard needs of a Monitor, every value set by the test."""

    def __init__(self, temp=45.0, kerne=8, kritisch=100, geraten=False):
        self.wert, self.kritisch, self.kritisch_geraten = temp, kritisch, geraten
        self.kerne = [Kern(n, n + kerne) for n in range(kerne)]
        self.temp_quelle, self.temp_verlaesslich, self.temp_fehlend = "coretemp", True, 0
        self.auslastung, self.betriebspunkt = 3.0, False

    def paket_temp(self):
        return self.wert


@unittest.skipUnless(LINUX, "the package runs on Linux only")
class Basis(fake.Maschine):
    """The simulated load of a fixture: nothing is forked."""
    MASCHINE, NUR = "vm_bare", ("base", "cpu")

    def setUp(self):
        super().setUp()
        from cpuinfo import i18n, stress
        self.addCleanup(i18n.setze_sprache, i18n.SPRACHE)
        i18n.setze_sprache("en")
        self.i18n, self.stress, self.zeit = i18n, stress, 500.0

    def waechter(self, monitor, **mehr):
        self.last = self.stress.Last()
        self.assertTrue(self.last.simuliert)
        return self.stress.Waechter(monitor, self.last, uhr=lambda: self.zeit, **mehr)

    def laufen(self, w, sekunden, grad=None, schritt=0.5):
        """pruefe() until the time is over or the load was stopped."""
        ende = self.zeit + sekunden
        while self.zeit < ende:
            self.zeit += schritt
            if grad is not None:
                w.monitor.wert = grad
            ergebnis = w.pruefe()
            if ergebnis:
                self.assertEqual(self.last.prozesse, {})
                self.assertIsNone(self.last.beginn)
                return ergebnis
        return None


class OhneSensor(Basis):
    """The virtual machine: no temperature at all."""

    def wege(self, monitor):
        """What each of the four ways to add load hands over: L, +, Space on the cores page, a click on a core."""
        return {"L": monitor.kerne, "+": self.last.frei(monitor.kerne)[:1], "space": [monitor.kerne[2]],
                "click": [monitor.kerne[3]]}

    def test_each_way_asks_once_per_run(self):
        from cpuinfo.cpu import Monitor
        monitor = Monitor(uhr=lambda: self.zeit)
        monitor.messen()
        self.assertIsNone(monitor.temp)
        for weg in ("L", "+", "space", "click"):
            with self.subTest(weg=weg):
                w = self.waechter(monitor)
                kerne = self.wege(monitor)[weg]
                self.assertEqual(w.darf_starten(kerne), ("confirm", 60))
                self.assertEqual(w.starte(kerne), ("confirm", 60))
                self.assertEqual(self.last.start(kerne), [])            # even past the user interface
                self.assertEqual((self.last.prozesse, self.last.verweigert), ({}, ("confirm", 60)))
                self.assertEqual(w.starte(kerne, bestaetigt=True), ("ok", []))
                self.assertTrue(self.last.prozesse)
                for anderer, mehr in self.wege(monitor).items():        # no second question within the run
                    self.assertEqual(w.starte(mehr), ("ok", []) if mehr else ("no", "no_cores"), anderer)
                self.last.stop()
                self.assertEqual(w.darf_starten(kerne), ("confirm", 60), "a new run asks again")

    def test_agreement_is_not_kept(self):
        w = self.waechter(FalscherMonitor(None))
        w.starte(w.monitor.kerne[:1], bestaetigt=True)
        self.last.stop()
        self.assertEqual(w.starte(w.monitor.kerne), ("confirm", 60))

    def test_time_limit_is_not_extended_by_more_cores(self):
        w = self.waechter(FalscherMonitor(None))
        w.starte(w.monitor.kerne[:1], bestaetigt=True)
        self.assertIsNone(self.laufen(w, 50))
        self.assertEqual(w.starte(w.monitor.kerne[1:2]), ("ok", []))
        code, daten = self.laufen(w, 11)
        self.assertEqual((code, daten["dauer"], daten["temp"]), ("time_limit", 60, None))
        self.assertIn("after 60 s", w.text(code, daten))

    def test_no_more_load_after_the_time_is_up(self):
        w = self.waechter(FalscherMonitor(None))
        w.starte(w.monitor.kerne[:1], bestaetigt=True)
        self.zeit += 61         # the check did not come yet
        self.assertEqual(w.starte(w.monitor.kerne, bestaetigt=True), ("no", "time_limit"))

    def test_setting_is_clamped(self):
        for gewollt, sekunden in ((None, 60), (20, 20), (5000, 300), (0, 1), (-3, 1)):
            w = self.waechter(FalscherMonitor(None), max_sekunden=gewollt)
            self.assertEqual(w.darf_starten(w.monitor.kerne), ("confirm", sekunden))

    def test_placeholder_source_counts_as_none(self):
        monitor = FalscherMonitor(40.0)
        monitor.temp_verlaesslich, monitor.temp_quelle = False, "acpitz"
        w = self.waechter(monitor)
        self.assertEqual(w.starte(monitor.kerne), ("confirm", 60))
        w.starte(monitor.kerne, bestaetigt=True)
        self.assertIsNone(self.laufen(w, 55))           # it does not move, and that ends nothing before the time
        self.assertEqual(self.laufen(w, 10)[0], "time_limit")

    def test_a_blind_run_still_respects_a_value_that_rises(self):
        monitor = FalscherMonitor(40.0, geraten=True)
        monitor.temp_verlaesslich = False
        w = self.waechter(monitor)
        w.starte(monitor.kerne, bestaetigt=True)
        self.assertIsNone(self.laufen(w, 10, 80.0))
        self.assertEqual(self.laufen(w, 10, 90.0)[0], "limit")

    def test_sensor_that_appears_during_a_blind_run(self):
        monitor = FalscherMonitor(None)
        w = self.waechter(monitor)
        w.starte(monitor.kerne, bestaetigt=True)
        self.assertIsNone(self.laufen(w, 5))
        self.assertEqual(self.laufen(w, 5, 97.0)[0], "limit")


class MitSensor(Basis):
    def test_healthy_run(self):
        w = self.waechter(FalscherMonitor())
        self.assertEqual(w.starte(w.monitor.kerne), ("ok", []))
        self.assertEqual(len(self.last.prozesse), 16)
        for grad in (55, 65, 72, 72, 72):
            self.assertIsNone(self.laufen(w, 60, grad))
        self.assertEqual((w.temp, len(self.last.prozesse)), (72, 16))

    def test_no_cores(self):
        w = self.waechter(FalscherMonitor())
        self.assertEqual(w.starte([]), ("no", "no_cores"))
        self.assertEqual(self.last.start([]), [])

    def test_too_hot(self):
        w = self.waechter(FalscherMonitor(95.0))
        for kerne in (w.monitor.kerne, w.monitor.kerne[:1]):
            self.assertEqual(w.starte(kerne), ("no", "too_hot"))
            self.assertEqual((self.last.start(kerne), self.last.prozesse), ([], {}))
        self.assertEqual(w.text("too_hot"), "Load not started: the CPU is already at 95 °C (limit 95 °C)")
        w.monitor.wert = 94.9
        self.assertEqual(w.starte(w.monitor.kerne), ("ok", []))

    def test_limits(self):
        m = FalscherMonitor
        for monitor, wunsch, limit in ((m(), None, 95), (m(geraten=True), None, 90), (m(), 80, 80), (m(), 150, 100),
                                       (m(geraten=True), 150, 95), (m(), 5, 40), (m(kritisch=68, geraten=True), None, 58)):
            self.assertEqual(self.waechter(monitor, limit=wunsch).limit, limit)
        self.assertEqual(self.stress.limit_bereich(m()), (40, 100))
        self.assertEqual(self.stress.limit_bereich(m(geraten=True)), (40, 95))

    def test_limit_stops_and_explains_only_what_is_designed(self):
        for dauer, betriebspunkt, erklaert in ((10, True, True), (10, False, False), (40, True, False)):
            monitor = FalscherMonitor()
            monitor.betriebspunkt = betriebspunkt
            w = self.waechter(monitor)
            w.starte(monitor.kerne)
            self.assertIsNone(self.laufen(w, dauer, 90.0))
            code, daten = self.laufen(w, 1, 95.0)
            self.assertEqual((code, daten["limit"], daten["temp"], daten["ausgelegt"]), ("limit", 95, 95.0, erklaert))
            self.assertEqual("designed to run at its limit" in w.text(code, daten), erklaert)
            self.assertIn(f"after {dauer}.5 s: 95 °C reached (limit 95 °C)", w.text(code, daten))

    def test_failed_reads(self):
        w = self.waechter(FalscherMonitor())
        w.starte(w.monitor.kerne)
        self.laufen(w, 3, 60.0)
        w.monitor.wert = None
        self.assertIsNone(self.laufen(w, 1.5))
        w.monitor.wert = 61.0
        self.assertIsNone(self.laufen(w, 5))
        w.monitor.wert = None
        self.assertIsNone(self.laufen(w, 1))
        self.assertEqual(w.starte(w.monitor.kerne), ("no", "sensor_lost"))
        self.assertEqual(self.last.start(w.monitor.kerne), [])
        self.assertEqual(w.text("sensor_lost"), "No more load: the temperature sensor does not answer.")
        code, daten = self.laufen(w, 2)
        self.assertEqual(code, "sensor_lost")
        self.assertEqual(w.text(code, daten), "Load stopped: the temperature sensor no longer answers.")
        self.assertEqual(w.darf_starten(w.monitor.kerne), ("confirm", 60))

    def test_one_of_two_sockets_goes_silent(self):
        w = self.waechter(FalscherMonitor())
        w.starte(w.monitor.kerne)
        self.assertIsNone(self.laufen(w, 5, 60.0))
        w.monitor.temp_fehlend = 1          # the other one still answers with a harmless value
        self.assertEqual(self.laufen(w, 3)[0], "sensor_lost")

    def test_source_disappears_for_good(self):
        w = self.waechter(FalscherMonitor())
        w.starte(w.monitor.kerne)
        self.laufen(w, 5, 60.0)
        w.monitor.wert = w.monitor.temp_quelle = None
        self.assertEqual(self.laufen(w, 3)[0], "sensor_lost")

    def test_load_that_was_there_before_the_guard(self):
        last = self.stress.Last()
        monitor = FalscherMonitor(97.0)
        last.start(monitor.kerne)
        w = self.stress.Waechter(monitor, last, uhr=lambda: self.zeit)
        self.assertEqual(w.pruefe()[0], "limit")
        self.assertEqual(last.prozesse, {})

    def test_hung_window(self):
        w = self.waechter(FalscherMonitor())
        w.starte(w.monitor.kerne)
        with mock.patch.object(self.last, "bewacht", return_value=False):
            code, daten = w.pruefe()
        self.assertEqual((code, self.last.prozesse), ("stalled", {}))
        self.assertIn("the window hung", w.text(code, daten))


class Eingefroren(Basis):
    def test_frozen_sensor_under_load(self):
        w = self.waechter(FalscherMonitor(45.0))
        w.starte(w.monitor.kerne)
        self.assertIsNone(self.laufen(w, 14.5))
        code, daten = self.laufen(w, 1)
        self.assertEqual((code, daten["dauer"]), ("sensor_frozen", 15))
        self.assertEqual(w.text(code, daten), "Load stopped: the temperature sensor did not react to the load.")
        # the same dead sensor must not give 15 more unprotected seconds each time
        self.assertEqual(w.starte(w.monitor.kerne), ("confirm", 60))
        w.monitor.wert = 46.0
        self.assertEqual(w.starte(w.monitor.kerne), ("ok", []))

    def test_noise_is_no_reaction(self):
        w = self.waechter(FalscherMonitor(45.0))
        w.starte(w.monitor.kerne)
        for _ in range(7):
            self.assertIsNone(self.laufen(w, 1, 46.0) or self.laufen(w, 1, 45.0))
        self.assertEqual(self.laufen(w, 2, 46.0)[0], "sensor_frozen")

    def test_two_degrees_are_a_reaction(self):
        w = self.waechter(FalscherMonitor(45.0))
        w.starte(w.monitor.kerne)
        self.assertIsNone(self.laufen(w, 5, 47.0))
        self.assertIsNone(self.laufen(w, 100, 46.0))

    def test_little_load_proves_nothing(self):
        w = self.waechter(FalscherMonitor(45.0))
        w.starte(w.monitor.kerne[:3])
        self.assertIsNone(self.laufen(w, 100))
        w.starte(w.monitor.kerne[3:4])                  # now half of the cores
        self.assertIsNone(self.laufen(w, 14))
        self.assertEqual(self.laufen(w, 2)[0], "sensor_frozen")

    def test_cpu_that_was_hot_already(self):
        w = self.waechter(FalscherMonitor(80.0))
        w.monitor.auslastung = 95.0
        w.starte(w.monitor.kerne)
        self.laufen(w, 5, 81.0)
        self.assertIsNone(self.laufen(w, 100, 80.0))
        self.last.stop()
        w.starte(w.monitor.kerne)
        self.assertEqual(self.laufen(w, 20, 80.0)[0], "sensor_frozen")

    def test_the_monitor_notices_it_first(self):
        w = self.waechter(FalscherMonitor(45.0))
        w.starte(w.monitor.kerne)
        self.assertIsNone(self.laufen(w, 5, 60.0))
        w.monitor.temp_verlaesslich = False
        self.assertEqual(self.laufen(w, 1)[0], "sensor_frozen")


class EingefrorenAmFixture(Basis):
    """The whole chain: a frozen sensor file, the real Monitor, simulated load."""
    MASCHINE = "intel_nvidia_kraken"

    def test_reference_machine(self):
        from cpuinfo.cpu import Monitor
        monitor = Monitor(uhr=lambda: self.zeit)
        monitor.messen()
        w = self.waechter(monitor)
        self.assertEqual((w.limit, w.starte(monitor.kerne)), (95, ("ok", [])))
        self.assertEqual(len(self.last.prozesse), 20)
        self.assertEqual(self.laufen(w, 20)[0], "sensor_frozen")
        self.assertEqual(self.schreibfolge(), [])

    def test_sensor_file_fails(self):
        from cpuinfo.cpu import Monitor
        monitor = Monitor(uhr=lambda: self.zeit)
        w = self.waechter(monitor)
        w.starte(monitor.kerne)
        for datei in ("sys/class/thermal/thermal_zone0/temp", "sys/class/hwmon/hwmon0/temp1_input"):
            self.fehler(datei, "read", "EIO")
        self.assertEqual(self.laufen(w, 5)[0], "sensor_lost")


class Texte(Basis):
    def test_every_message_in_both_languages(self):
        w = self.waechter(FalscherMonitor(71.4))
        daten = {"dauer": 12.34, "temp": 71.4, "limit": 95, "ausgelegt": True}
        codes = ("limit", "too_hot", "stalled", "sensor_lost", "sensor_frozen", "time_limit")
        texte = {}
        for sprache in ("en", "de"):
            self.i18n.setze_sprache(sprache)
            texte[sprache] = [w.text(code, daten) for code in codes] + [w.frage_text(60),
                                                                       self.stress.text_nicht_fest({7, 3})]
        for en, de in zip(texte["en"], texte["de"]):
            self.assertTrue(en and de)
            self.assertNotEqual(en, de)
            self.assertNotIn("{", en + de)
        self.assertIn("3, 7", texte["en"][-1])
        self.assertIn("60 s", texte["de"][-2])
        self.assertEqual((w.text("no_cores"), self.stress.text_nicht_fest(())), ("", ""))
        w.temp = None
        self.assertIn("-- °C", w.text("too_hot"))


# ---------------------------------------------------------------- real processes, which only sleep

def _schlafen(last, thread, eltern):
    signal.pause()
    return 0


@unittest.skipUnless(LINUX, "the package runs on Linux only")
class Prozesse(unittest.TestCase):
    def setUp(self):
        from cpuinfo import paths, stress
        self.assertFalse(paths.FAKE)
        self.stress = stress
        self.last = stress.Last()
        self.addCleanup(self.last.stop)
        self.cpus = sorted(os.sched_getaffinity(0))

    def rechnen(self, ersatz):
        flicken = mock.patch.object(self.stress.Last, "_rechnen", ersatz)
        flicken.start()
        self.addCleanup(flicken.stop)

    def warten(self, bedingung):
        """For something another process does at once; gives up after 5 s."""
        ende = time.monotonic() + 5
        while not bedingung():
            if time.monotonic() > ende:
                self.fail("nothing happened within 5 s")
            time.sleep(0.005)

    def weg(self, pid):
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        return False

    def test_start_pin_and_stop(self):
        self.rechnen(_schlafen)
        kern, zweiter = Kern(self.cpus[0]), Kern(self.cpus[-1])
        self.assertEqual(self.last.start([kern]), [])
        pid = self.last.prozesse[self.cpus[0]]
        self.assertEqual(os.sched_getaffinity(pid), {self.cpus[0]})
        self.assertTrue(self.last.aktiv(kern) and self.last.bewacht())
        beginn = self.last.beginn
        self.assertIsNotNone(beginn)
        self.last.start([kern, zweiter])                # nothing twice, and the run keeps its beginning
        self.assertEqual((self.last.prozesse[self.cpus[0]], self.last.beginn), (pid, beginn))
        pids = list(self.last.prozesse.values())
        self.last.stop([kern])
        self.assertTrue(self.weg(pid))
        self.last.stop()
        self.assertTrue(all(self.weg(p) for p in pids))
        self.assertEqual((self.last.prozesse, self.last.beginn), ({}, None))
        self.last.stop()

    def test_thread_outside_the_cpuset(self):
        self.rechnen(_schlafen)
        verboten = 1000                                 # no such CPU: EINVAL, as in a restricted cpuset
        self.assertEqual(self.last.start([Kern(self.cpus[0], verboten)]), [verboten])
        self.assertEqual(list(self.last.prozesse), [self.cpus[0]])
        self.assertTrue(self.last.aktiv(Kern(self.cpus[0], verboten)))      # everything that is possible
        self.assertFalse(self.last.aktiv(Kern(verboten)))
        self.assertEqual(self.last.frei([Kern(verboten)]), [])
        self.assertTrue(self.last.bewacht())
        with self.assertRaises(ChildProcessError):      # no zombie either
            self.last.stop()
            os.waitpid(-1, os.WNOHANG)

    def test_child_reports_that_it_is_not_pinned(self):
        self.rechnen(lambda last, thread, eltern: self.stress.NICHT_FEST)
        self.last.start([Kern(self.cpus[0])])
        self.warten(lambda: not (self.last.bewacht() and self.last.prozesse))
        self.assertEqual((self.last.prozesse, self.last.nicht_fest), ({}, {self.cpus[0]}))
        self.assertTrue(self.last.bewacht(), "that is not a hung window")

    def test_children_that_gave_up(self):
        self.rechnen(lambda last, thread, eltern: self.stress.KEINE_AUFSICHT)
        self.last.start([Kern(self.cpus[0])])
        self.warten(lambda: not self.last.bewacht())
        self.assertEqual(self.last.prozesse, {})

    def test_killed_from_outside(self):
        self.rechnen(_schlafen)
        self.last.start([Kern(self.cpus[0])])
        os.kill(self.last.prozesse[self.cpus[0]], signal.SIGKILL)
        self.warten(lambda: self.last.bewacht() and not self.last.prozesse)

    def test_exception_in_the_child_does_not_reach_the_caller(self):
        def kaputt(last, thread, eltern):
            os.dup2(os.open(os.devnull, os.O_WRONLY), 2)
            raise RuntimeError("only in the child")
        self.rechnen(kaputt)
        self.last.start([Kern(self.cpus[0])])
        self.warten(lambda: self.last.bewacht() and not self.last.prozesse)

    def test_process_limit(self):
        self.rechnen(_schlafen)
        with mock.patch("os.fork", side_effect=BlockingIOError(11, "Resource temporarily unavailable")):
            self.assertEqual(self.last.start([Kern(self.cpus[0])]), [])
        self.assertEqual((self.last.prozesse, self.last.nicht_gestartet, self.last.beginn), ({}, {self.cpus[0]}, None))
        self.assertEqual(signal.pthread_sigmask(signal.SIG_BLOCK, ()) & {signal.SIGINT, signal.SIGTERM}, set())

    def test_loop_ends_without_supervision_or_parent(self):
        """The real loop, called directly: it must notice at once that nobody watches."""
        self.last._stempeln()
        with mock.patch("os.nice"), mock.patch("cpuinfo.host.setze_affinitaet"):
            self.assertEqual(self.last._rechnen(0, os.getppid() + 1), 1)
            with mock.patch("time.monotonic", return_value=time.monotonic() + self.stress.UNBEWACHT + 1):
                self.assertEqual(self.last._rechnen(0, os.getppid()), self.stress.KEINE_AUFSICHT)
        with mock.patch("cpuinfo.host.setze_affinitaet", side_effect=OSError(22, "Invalid argument")):
            self.assertEqual(self.last._rechnen(0, os.getppid()), self.stress.NICHT_FEST)

    def test_refused_start_forks_nothing(self):
        monitor = FalscherMonitor(None)
        self.stress.Waechter(monitor, self.last)
        with mock.patch("os.fork") as fork:
            self.assertEqual(self.last.start(monitor.kerne), [])
        fork.assert_not_called()


if __name__ == "__main__":
    unittest.main()
