"""host.py: reads come from the fixture, actions are logged and never carried out."""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import time
import unittest

from . import fake


@unittest.skipUnless(sys.platform.startswith("linux"), "the package runs on Linux only")
class Auskunft(fake.Maschine):
    MASCHINE = "_mini/eins"

    def test_identity_and_clocks(self):
        from cpuinfo import host
        self.assertEqual(host.uid(), 1001)
        self.aendere("fake/uid", 5)
        self.assertEqual(host.uid(), 1001, "read once")
        self.assertEqual(host.uhrzeit(), 1700000000.5)
        self.assertEqual(host.betriebszeit(), 1000.5)
        self.assertEqual(host.bootzeit_versatz(), 0.0)
        self.aendere("fake/boot_offset", "42.5")
        self.assertEqual(host.bootzeit_versatz(), 42.5)
        self.assertEqual(host.last(), (0.1, 0.2, 0.3))
        self.assertEqual(host.boot_id(), "00000000-0000-4000-8000-000000001001")
        self.assertGreater(host.takte(), 0)
        self.assertGreater(host.seite(), 0)
        self.entferne("fake/now")
        self.assertAlmostEqual(host.uhrzeit(), time.time(), delta=5)

    def test_missing_or_broken_inputs(self):
        from cpuinfo import host, paths
        for datei in ("fake/uid", "proc/uptime", "proc/loadavg", "fake/statvfs", "fake/passwd", "fake/groups",
                      "proc/sys/kernel/random/boot_id"):
            self.entferne(datei)
        paths.setze_wurzel(self.wurzel)
        self.assertEqual(host.uid(), os.getuid())
        self.assertEqual(host.betriebszeit(), 0.0)
        self.assertEqual(host.last(), (0.0, 0.0, 0.0))
        self.assertIsNone(host.statvfs("/"))
        self.assertEqual(host.nutzername(1001), "1001")
        self.assertEqual(host.gruppen(), (set(), {}))
        self.assertEqual(host.boot_id(), "")
        self.aendere("proc/loadavg", "garbage")
        self.aendere("proc/uptime", "x y")
        self.assertEqual(host.last(), (0.0, 0.0, 0.0))
        self.assertEqual(host.betriebszeit(), 0.0)

    def test_file_systems_and_network(self):
        from cpuinfo import host
        self.assertEqual(host.statvfs("/"), (1000000, 250000))
        self.assertEqual(host.statvfs("/mnt/with space"), (2000, 1000))
        self.assertIsNone(host.statvfs("/not/mounted"))
        self.assertEqual(host.netz_adresse("eth0"), "192.0.2.7")
        self.assertIsNone(host.netz_adresse("wlan9"))

    def test_users_and_groups(self):
        from cpuinfo import host
        self.assertEqual(host.nutzername(1001), "eins")
        self.assertEqual(host.nutzername(0), "root")
        self.assertEqual(host.nutzername(4711), "4711")
        eigene, namen = host.gruppen()
        self.assertEqual(eigene, {46, 1001})
        self.assertEqual(namen, {"root": 0, "plugdev": 46, "eins": 1001})
        self.assertIs(host.gruppen(), host.gruppen())

    def test_processes(self):
        from cpuinfo import host
        self.assertEqual(host.besitzer(4242), 1001)
        self.assertEqual(host.besitzer(1), 0)
        self.assertIsNone(host.besitzer(999999))
        self.assertEqual(host.nice(4242), 5)
        self.assertIsNone(host.nice(999999))
        self.assertIsNone(host.affinitaet(4242))
        self.assertTrue(host.lebt(1))
        self.assertFalse(host.lebt(999999))
        self.assertFalse(host.lebt(os.getpid()), "a real process is not part of the fixture")
        self.assertEqual(host.prozesse_namens({"init", "fancontrol"}), [(1, "init"), (77, "fancontrol")])
        self.assertEqual(host.prozesse_namens(("thermald",)), [])

    def test_drm_descriptors(self):
        from cpuinfo import host
        self.assertEqual(host.ist_drm_fd(4242, 3), 128)
        self.assertIsNone(host.ist_drm_fd(4242, 4))
        self.assertEqual(host.ist_drm_fd(4242, 5), 1)
        self.assertIsNone(host.ist_drm_fd(4242, 9))
        self.assertIsNone(host.ist_drm_fd(1, 0))

    def test_darf_schreiben(self):
        from cpuinfo import host
        datei = "sys/devices/platform/coretemp.0/hwmon/hwmon0/temp1_max"
        self.assertTrue(host.darf_schreiben(self.pfad(datei)))
        os.chmod(self.pfad(datei), 0o444)
        self.assertFalse(host.darf_schreiben(self.pfad(datei)))
        os.chmod(self.pfad(datei), 0o644)
        self.fehler(datei, "write", "EACCES")
        self.assertFalse(host.darf_schreiben(self.pfad(datei)))
        self.assertFalse(host.darf_schreiben(self.pfad("sys/nothing")))

    def test_caches_are_reset_with_the_root(self):
        from cpuinfo import host, paths
        self.assertEqual((host.uid(), host.nutzername(1001)), (1001, "eins"))
        host.gruppen()
        self.aendere("fake/uid", 7)
        self.aendere("fake/passwd", "1001 renamed")
        self.aendere("fake/groups", "wheel 10 member")
        paths.setze_wurzel(self.wurzel)
        self.assertEqual((host.uid(), host.nutzername(1001)), (7, "renamed"))
        self.assertEqual(host.gruppen(), ({10}, {"wheel": 10}))


@unittest.skipUnless(sys.platform.startswith("linux"), "the package runs on Linux only")
class Handlungen(fake.Maschine):
    """In a fixture every action is one line in fake/actions.log and nothing happens on the machine."""
    MASCHINE = "_mini/eins"

    def verbiete(self, objekt, name):
        echt = getattr(objekt, name)

        def verboten(*argumente, **schluessel):
            raise AssertionError(f"{name}{argumente} was really called")
        setattr(objekt, name, verboten)
        self.addCleanup(setattr, objekt, name, echt)

    def test_signal_nice_affinity(self):
        from cpuinfo import host
        kind = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        self.addCleanup(kind.wait)
        self.addCleanup(kind.kill)
        vorher = (os.getpriority(os.PRIO_PROCESS, kind.pid), os.sched_getaffinity(kind.pid))
        for name in ("kill", "setpriority", "sched_setaffinity"):
            self.verbiete(os, name)
        host.signal(kind.pid, signal.SIGKILL)
        host.signal(kind.pid, 15)
        host.setze_nice(kind.pid, 19)
        host.setze_affinitaet(kind.pid, {3, 0, 1})
        time.sleep(0.2)
        self.assertIsNone(kind.poll(), "the process was not signalled")
        self.assertEqual((os.getpriority(os.PRIO_PROCESS, kind.pid), os.sched_getaffinity(kind.pid)), vorher)
        self.assertEqual(self.aktionen(), [("signal", str(kind.pid), "9"), ("signal", str(kind.pid), "15"),
                                           ("setze_nice", str(kind.pid), "19"),
                                           ("setze_affinitaet", str(kind.pid), "0,1,3")])

    def test_connection_is_a_replay(self):
        import socket
        from cpuinfo import host
        self.verbiete(socket, "create_connection")
        self.verbiete(socket, "socket")
        verbindung = host.verbinde(("127.0.0.1", 8080), 0.1)
        verbindung.sendall(b"GET /slots HTTP/1.0\r\n\r\n")
        verbindung.setblocking(False)
        antwort = b""
        while True:
            teil = verbindung.recv(16)
            if not teil:
                break
            antwort += teil
        verbindung.close()
        kopf, _, inhalt = antwort.partition(b"\r\n\r\n")
        self.assertEqual(kopf.split(b"\r\n")[0], b"HTTP/1.1 200 OK")
        self.assertEqual(inhalt, b'[{"id": 0, "is_processing": false}]')
        self.assertIsNone(host.verbinde(("127.0.0.1", 9), 0.1))
        self.assertEqual(self.aktionen(), [("verbinde", "127.0.0.1", "8080"), ("verbinde", "127.0.0.1", "9")])

    def test_no_library_is_loaded(self):
        import ctypes
        from cpuinfo import host
        self.verbiete(ctypes, "CDLL")
        self.assertIsNone(host.lade_bibliothek("libc.so.6"))
        self.assertEqual(self.aktionen(), [("lade_bibliothek", "libc.so.6")])

    def test_no_command_runs(self):
        from cpuinfo import host
        self.verbiete(subprocess, "run")
        self.verbiete(subprocess, "Popen")
        lauf = host.starte(["systemctl", "--user", "is-active", "cpuinfo.service"], stdout=subprocess.PIPE, text=True,
                           check=True)
        self.assertEqual((lauf.returncode, lauf.stdout), (0, "active\n"))
        lauf = host.starte(["/usr/bin/udevadm", "settle"], stdout=subprocess.PIPE)
        self.assertEqual((lauf.returncode, lauf.stdout), (0, b""))
        self.assertEqual(self.aktionen(), [("starte", "systemctl", "--user", "is-active", "cpuinfo.service"),
                                           ("starte", "/usr/bin/udevadm", "settle")])

    def test_stress_children_are_simulated(self):
        from cpuinfo import stress

        class Kern:
            def __init__(self, *threads):
                self.threads = list(threads)
        for name in ("fork", "kill", "waitpid", "sched_setaffinity"):
            self.verbiete(os, name)
        last = stress.Last()
        self.assertTrue(last.simuliert)
        a, b = Kern(0, 1), Kern(2)
        last.start([a, b])
        self.assertTrue(last.aktiv(a) and last.aktiv(b))
        self.assertIsNotNone(last.beginn)
        self.assertTrue(last.bewacht())
        self.assertTrue(all(pid >= 2**22 for pid in last.prozesse.values()), "no number a real process could have")
        pids = dict(last.prozesse)
        last.stop([b])
        self.assertTrue(last.aktiv(a) and not last.aktiv(b))
        last.stop()
        self.assertEqual(last.prozesse, {})
        self.assertIsNone(last.beginn)
        self.assertEqual(self.aktionen(), [("last_start", "0"), ("last_start", "1"), ("last_start", "2"),
                                           ("signal", str(pids[2]), "9"), ("signal", str(pids[0]), "9"),
                                           ("signal", str(pids[1]), "9")])


@unittest.skipUnless(sys.platform.startswith("linux"), "the package runs on Linux only")
class Wirklich(fake.Maschine):
    """Without a fixture root the same functions ask the machine (read-only calls only)."""
    MASCHINE = "_mini/eins"

    def setUp(self):
        super().setUp()
        from cpuinfo import paths
        paths.setze_wurzel("")

    def test_reads(self):
        from cpuinfo import host
        self.assertEqual(host.uid(), os.getuid())
        self.assertEqual(host.takte(), os.sysconf("SC_CLK_TCK"))
        self.assertEqual(host.seite(), os.sysconf("SC_PAGE_SIZE"))
        self.assertAlmostEqual(host.uhrzeit(), time.time(), delta=5)
        self.assertAlmostEqual(host.betriebszeit(), time.clock_gettime(time.CLOCK_BOOTTIME), delta=5)
        self.assertGreaterEqual(host.bootzeit_versatz(), -1.0)
        self.assertEqual(len(host.last()), 3)
        gesamt, frei = host.statvfs("/")
        self.assertGreaterEqual(gesamt, frei)
        self.assertIsNone(host.statvfs("/no/such/directory"))
        self.assertIsNone(host.netz_adresse("no-such-if0"))
        self.assertEqual(host.besitzer(os.getpid()), os.getuid())
        self.assertIsNone(host.besitzer(2**22 + 5))
        self.assertTrue(host.nutzername(os.getuid()))
        self.assertEqual(host.nutzername(2**31 - 7), str(2**31 - 7))
        eigene, namen = host.gruppen()
        self.assertIn(os.getegid(), eigene)
        self.assertIsInstance(namen, dict)
        self.assertEqual(host.affinitaet(os.getpid()), os.sched_getaffinity(0))
        self.assertIsNone(host.affinitaet(2**22 + 5))
        self.assertEqual(host.nice(os.getpid()), os.getpriority(os.PRIO_PROCESS, 0))
        self.assertIsNone(host.nice(2**22 + 5))
        self.assertTrue(host.lebt(os.getpid()))
        self.assertTrue(host.lebt(1), "another user's process is alive too")
        self.assertFalse(host.lebt(2**22 + 5))
        self.assertIsNone(host.ist_drm_fd(os.getpid(), 0))
        self.assertTrue(host.darf_schreiben(self.pfad("fake/uid")))
        self.assertEqual(self.aktionen(), [], "nothing is logged outside a fixture")

    def test_actions_on_our_own_child(self):
        from cpuinfo import host
        kind = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        self.addCleanup(kind.wait)
        self.addCleanup(kind.kill)
        host.setze_nice(kind.pid, 10)
        self.assertEqual(host.nice(kind.pid), 10)
        erlaubt = host.affinitaet(kind.pid)
        eine = {min(erlaubt)}
        host.setze_affinitaet(kind.pid, eine)
        self.assertEqual(host.affinitaet(kind.pid), eine)
        host.signal(kind.pid, signal.SIGTERM)
        self.assertEqual(kind.wait(timeout=10), -signal.SIGTERM)
        with self.assertRaises(ProcessLookupError):
            host.signal(2**22 + 5, 0)

    def test_connection_library_command(self):
        import socket
        from cpuinfo import host
        lauscher = socket.socket()
        self.addCleanup(lauscher.close)
        lauscher.bind(("127.0.0.1", 0))
        lauscher.listen(1)
        verbindung = host.verbinde(lauscher.getsockname(), 1.0)
        self.assertIsNotNone(verbindung)
        verbindung.close()
        port = lauscher.getsockname()[1]
        lauscher.close()
        self.assertIsNone(host.verbinde(("127.0.0.1", port), 0.2), "nobody listens: None, no exception")
        self.assertIsNone(host.lade_bibliothek("libthere-is-no-such-library.so.9"))
        import ctypes.util
        libc = ctypes.util.find_library("c")
        if libc:
            self.assertIsNotNone(host.lade_bibliothek(libc))
        lauf = host.starte([sys.executable, "-c", "print('ok')"], stdout=subprocess.PIPE, text=True)
        self.assertEqual((lauf.returncode, lauf.stdout), (0, "ok\n"))


if __name__ == "__main__":
    unittest.main()
