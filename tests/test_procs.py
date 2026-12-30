"""Process table: what is read for which row, rates, estimated watts, GPU data, tolerance."""

from __future__ import annotations

import os
import sys
import time
import types
import unittest
from unittest import mock

from . import fake

LINUX = sys.platform.startswith("linux")
MASCHINEN = ("intel_nvidia_kraken", "amd_radeon_corsair", "laptop_igpu_dgpu", "server_multi_gpu", "arm_sbc", "vm_bare")


class Uhr:
    """An injected clock: the test says how much time passes."""

    def __init__(self):
        self.jetzt = 1000.0

    def __call__(self):
        return self.jetzt


def stat_text(pid, name="prog", status="S", eltern=1, flags=0x400000, ticks=(100, 20), threads=1, start=5000,
              virt=8 << 20, rss=500, kern=3) -> str:
    felder = [status, eltern, pid, pid, 0, -1, flags, 1, 0, 0, 0, ticks[0], ticks[1], 0, 0, 20, 0, threads, 0, start,
              virt, rss, 2**64 - 1] + [0] * 12 + [17, kern, 0, 0] + [0] * 11
    felder.insert(23, 0)
    return f"{pid} ({name}) " + " ".join(map(str, felder[:23] + felder[24:]))


class Zaehlung:
    """Records the files that os.open() opens inside the fixture's /proc."""

    def __init__(self):
        self.pfade = []
        self._echt = os.open

    def __enter__(self):
        def oeffne(pfad, *argumente, **benannte):
            self.pfade.append(str(pfad))
            return self._echt(pfad, *argumente, **benannte)
        self._ersatz = mock.patch("os.open", oeffne)
        self._ersatz.start()
        return self

    def __exit__(self, *_):
        self._ersatz.stop()

    def pids(self, datei) -> set:
        """PIDs whose /proc/<pid>/<datei> was opened."""
        treffer = [p.split("/")[-2] for p in self.pfade if p.endswith("/" + datei) and "/task/" not in p]
        assert len(treffer) == len(set(treffer)), f"{datei} was opened twice for one process"
        return {int(pid) for pid in treffer}


@unittest.skipUnless(LINUX, "the package runs on Linux only")
class Leseaufwand(fake.Maschine):
    """The acceptance numbers of 7.2 #5 on the snapshot of the reference machine."""
    MASCHINE = "intel_nvidia_kraken"
    NUR = ("base", "procs")

    def setUp(self):
        super().setUp()
        from cpuinfo.procs import Prozesse
        Prozesse().messen(False, [])        # looks up the user names, which are kept from then on

    def miss(self, tabelle, **kw):
        from cpuinfo import sysfs
        vorher = sysfs.ZAEHLER["open"]
        with Zaehlung() as zaehlung:
            tabelle.messen(False, [], None, **kw)
        # Beyond os.open() only a few files of the fixture itself are read (uptime, uid).
        self.assertIn(sysfs.ZAEHLER["open"] - vorher - len(zaehlung.pfade), range(0, 4))
        return zaehlung

    def test_statm_and_io_only_for_visible_rows(self):
        from cpuinfo import host
        from cpuinfo.procs import Prozesse
        tabelle = Prozesse()
        self.miss(tabelle, sichtbar=())
        alle = tabelle.alle.values()
        programme = {p.pid for p in alle if not p.kernel}
        eigene = {p.pid for p in alle if p.uid == host.uid()}
        self.assertGreater(len(alle), 350)
        self.assertGreater(len(eigene), 40)
        self.assertTrue(all(p.shr is None and p.io is None and p.lesen is None for p in alle if not p.kernel))

        sichtbar = set(sorted(eigene)[:28] + sorted(programme - eigene)[:10]
                       + sorted(p.pid for p in alle if p.kernel)[:2])
        self.assertEqual(len(sichtbar), 40)
        for art in (list, frozenset):
            zaehlung = self.miss(tabelle, sichtbar=art(sichtbar))
            self.assertEqual(zaehlung.pids("stat"), set(tabelle.alle))
            self.assertEqual(zaehlung.pids("statm"), sichtbar & programme)
            self.assertEqual(zaehlung.pids("io"), sichtbar & eigene)
            # stat of all, two files for the visible rows, and a sixteenth of the programs described anew
            self.assertLess(len(zaehlung.pfade), len(alle) + 2 * 40 + 2 * len(programme) / 16 + 10)
        self.assertTrue(all(tabelle.alle[pid].shr > 0 for pid in sichtbar & programme))
        self.assertTrue(all(tabelle.alle[pid].shr is None for pid in programme - sichtbar))

        # Sorted by I/O or SHR, the box with the top I/O processes, the detail page: everything.
        zaehlung = self.miss(tabelle)
        self.assertEqual(zaehlung.pids("statm"), programme)
        self.assertEqual(zaehlung.pids("io"), eigene)

        zaehlung = self.miss(tabelle, sichtbar=frozenset())
        self.assertEqual(zaehlung.pids("statm") | zaehlung.pids("io"), set())

    def test_root_reads_io_of_everybody(self):
        from cpuinfo import host
        from cpuinfo.procs import Prozesse
        with mock.patch.object(host, "uid", lambda: 0):
            zaehlung = self.miss(Prozesse())
        self.assertGreater(len(zaehlung.pids("io")), 350)

    def test_descriptions_are_refreshed_within_16_scans(self):
        from cpuinfo.procs import BESCHREIBEN_ALLE, Prozesse
        tabelle = Prozesse()
        tabelle.messen(False, [])
        programme = {p.pid for p in tabelle.alle.values() if not p.kernel}
        gelesen = set()
        for _ in range(BESCHREIBEN_ALLE):
            gelesen |= self.miss(tabelle, sichtbar=()).pids("cmdline")
        self.assertEqual(gelesen, programme)

    def test_threads_read_stat_only(self):
        from cpuinfo.procs import Prozesse
        tabelle = Prozesse()
        with Zaehlung() as zaehlung:
            tabelle.messen(True, [])
        je_thread = {p.rsplit("/", 1)[1] for p in zaehlung.pfade if "/task/" in p}
        self.assertEqual(je_thread, {"stat"})
        threads = [p for p in tabelle.alle.values() if p.ist_thread()]
        self.assertGreater(len(threads), 100)
        for t in threads:
            p = tabelle.alle[t.haupt]
            self.assertEqual((t.ram, t.shr, t.io, t.uid, t.nutzer, t.eltern),
                             (p.ram, p.shr, p.io, p.uid, p.nutzer, p.pid))
            self.assertIsNone(t.lesen)
        # The row of a thread is on screen, its process is not.
        thread = next(t for t in threads if tabelle.alle[t.haupt].io)
        with Zaehlung() as zaehlung:
            tabelle.messen(True, [], None, {thread.pid})
        self.assertEqual(zaehlung.pids("statm"), {thread.haupt})
        self.assertGreater(tabelle.alle[thread.pid].shr, 0)


@unittest.skipUnless(LINUX, "the package runs on Linux only")
class Werte(fake.Maschine):
    """Numbers of single processes, on a small machine with an injected clock."""
    MASCHINE = "vm_bare"
    NUR = ("base", "procs")

    def setUp(self):
        super().setUp()
        from cpuinfo.procs import Prozesse
        self.uhr = Uhr()
        self.tabelle = Prozesse(self.uhr)

    def lege_an(self, pid, *, io=None, statm=None, cmdline=b"/opt/tool/Prog\0--flag\0", uid=1000, **stat):
        self.aendere(f"proc/{pid}/stat", stat_text(pid, **stat))
        self.aendere(f"proc/{pid}/cmdline", cmdline)
        self.aendere(f"proc/{pid}/status", f"Name:\tprog\nUid:\t{uid}\t{uid}\t{uid}\t{uid}")
        if statm:
            self.aendere(f"proc/{pid}/statm", "2048 {} {} 1 0 1 0".format(*statm))
        if io:
            self.aendere(f"proc/{pid}/io", "rchar: 1\nwchar: 2\nread_bytes: {}\nwrite_bytes: {}".format(*io))

    def miss(self, sekunden=2.0, energie=None, gpus=(), **kw):
        self.uhr.jetzt += sekunden
        self.tabelle.messen(kw.pop("mit_threads", False), list(gpus), energie, **kw)
        return self.tabelle.alle

    def test_cpu_percent(self):
        from cpuinfo import host
        takte = host.takte()
        self.lege_an(777, ticks=(100, 20))
        self.assertEqual(self.miss()[777].cpu, 0.0)
        vorher = self.tabelle.alle[777]
        self.lege_an(777, ticks=(100 + takte, 20 + takte))
        p = self.miss(4.0)[777]
        self.assertIs(p, vorher)            # the detail page and the selection keep the object
        self.assertAlmostEqual(p.cpu, 50.0)
        self.assertEqual(p.ticks, 120 + 2 * takte)
        self.assertEqual(self.miss()[777].cpu, 0.0)     # the text did not change: it slept
        self.assertEqual(p.ticks, 120 + 2 * takte)

    def test_fields(self):
        from cpuinfo import host
        self.lege_an(777, name="a) (b", status="R", eltern=344, threads=3, kern=2, statm=(600, 200))
        p = self.miss()[777]
        self.assertEqual((p.name, p.status, p.eltern, p.threads, p.kern, p.virt, p.haupt),
                         (b"a) (b", "R", 344, 3, 2, 8 << 20, 777))
        self.assertEqual((p.ram, p.shr), (600 * host.seite(), 200 * host.seite()))
        self.assertEqual((p.befehl, p.befehl_klein), ("/opt/tool/Prog --flag", "/opt/tool/prog --flag"))
        self.assertEqual(p.befehl[slice(*p.programm)], "Prog")
        self.assertEqual((p.nutzer, p.uid, p.kernel), ("dev", 1000, False))
        kernel = self.tabelle.alle[2]
        self.assertEqual((kernel.befehl, kernel.kernel, kernel.shr), ("[kthreadd]", True, 0))
        self.assertEqual(self.tabelle.laufend, 1)
        self.assertEqual(self.tabelle.anzahl, len(self.tabelle.alle))

    def test_started_since_the_last_scan(self):
        """All CPU time of a new process counts, but not that of an old one that is seen for the first time."""
        from cpuinfo import host
        takte = host.takte()
        self.miss()
        self.lege_an(777, start=int((3600 - 1) * takte), ticks=(takte, 0))
        self.lege_an(778, start=5000, ticks=(takte, 0))
        alle = self.miss()
        self.assertAlmostEqual(alle[777].cpu, 50.0)
        self.assertEqual(alle[778].cpu, 0.0)

    def test_number_is_given_out_again(self):
        self.lege_an(777, start=5000, ticks=(9000, 0), io=(1, 1))
        alt = self.miss()[777]
        self.assertTrue(alt.lebt())
        self.lege_an(777, start=6000, ticks=(5, 0), io=(7, 7), cmdline=b"other\0")
        neu = self.miss()[777]
        self.assertIsNot(alt, neu)
        self.assertFalse(alt.lebt())
        self.assertEqual((neu.cpu, neu.befehl, neu.lesen), (0.0, "other", None))
        self.entferne("proc/777")
        self.assertNotIn(777, self.miss())
        self.assertFalse(neu.lebt())

    def test_exec_shows_the_new_command_line(self):
        from cpuinfo import host
        self.miss()
        # Seen between fork and exec: still the command line of the shell.
        self.lege_an(777, name="sh", start=int(3599.5 * host.takte()), cmdline=b"sh\0")
        self.assertEqual(self.miss()[777].befehl, "sh")
        self.lege_an(777, name="sh", start=int(3599.5 * host.takte()), cmdline=b"sh\0backup.sh\0", virt=9 << 20)
        self.assertEqual(self.miss()[777].befehl, "sh backup.sh")
        self.lege_an(777, name="rsync", start=int(3599.5 * host.takte()), cmdline=b"rsync\0-a\0")
        self.assertEqual(self.miss()[777].befehl, "rsync -a")

    def test_io_rates(self):
        self.lege_an(777, io=(1000, 50))
        p = self.miss()[777]
        self.assertEqual((p.io, p.lesen, p.schreiben), ((1000, 50), None, None))
        self.lege_an(777, io=(5000, 50))
        self.miss()
        self.assertEqual((p.io, p.lesen, p.schreiben), ((5000, 50), 2000.0, 0.0))
        # Scrolled out of view and back: no number until there are two readings again.
        self.miss(sichtbar=())
        self.assertEqual((p.io, p.lesen, p.schreiben, p.shr), (None, None, None, None))
        self.lege_an(777, io=(90000, 50))
        self.miss(sichtbar={777})
        self.assertEqual((p.lesen, p.schreiben), (None, None))
        self.miss(sichtbar={777})
        self.assertEqual((p.lesen, p.schreiben), (0.0, 0.0))
        # Other users' files are not even tried, unreadable ones are "unknown".
        self.assertIsNone(self.tabelle.alle[250].io)
        self.fehler("proc/777/io", "read", "EACCES")
        self.miss()
        self.assertEqual((p.io, p.lesen, p.schreiben), (None, None, None))
        self.fehler("proc/777/io", "read", None)
        self.aendere("proc/777/io", "read_bytes: many\nwrite_bytes: 1")
        self.miss()
        self.assertIsNone(p.lesen)

    def test_resident_size_keeps_the_correction(self):
        """stat counts less than statm. A row must not change its place only because it was looked at."""
        from cpuinfo import host
        self.lege_an(777, rss=500, statm=(620, 100))
        p = self.miss(sichtbar=())[777]
        self.assertEqual(p.ram, 500 * host.seite())
        self.miss(sichtbar={777})
        self.assertEqual(p.ram, 620 * host.seite())
        self.miss(sichtbar=())
        self.assertEqual(p.ram, 620 * host.seite())
        self.lege_an(777, rss=510, ticks=(101, 20), statm=(640, 100))
        self.miss(sichtbar=())
        self.assertEqual(p.ram, 630 * host.seite())
        self.miss(sichtbar={777})
        self.assertEqual(p.ram, 640 * host.seite())

    def test_broken_files(self):
        """Cut off, foreign, empty and vanished files cost the row or the value, never the scan."""
        anzahl = len(self.miss())
        self.aendere("proc/900/stat", "900 (kaputt) S 1 2")
        self.aendere("proc/901/stat", stat_text(901).replace(" 5000 ", " later "))
        self.aendere("proc/902/stat", b"")
        os.makedirs(self.pfad("proc/903"))
        self.lege_an(904, cmdline=b"")          # neither statm nor io
        self.lege_an(905, cmdline=b"\xff\x1b[31m\0", statm=("x", "y"))
        self.fehler("proc/402/stat", "read", "EACCES")
        alle = self.miss()
        self.assertEqual(len(alle), anzahl + 2 - 1)
        self.assertEqual((alle[904].befehl, alle[904].shr, alle[904].io), ("prog", 0, None))
        self.assertTrue(alle[905].befehl.isprintable())
        # A line that breaks later leaves the old numbers alone until the process is gone.
        p = alle[904]
        self.aendere("proc/904/stat", stat_text(904, ticks=(5000, 0)).replace(" 500 ", " x "))
        self.assertNotIn(904, self.miss())
        self.assertEqual(p.ticks, 120)
        self.entferne("proc")
        self.assertEqual(self.miss(), {})
        self.assertEqual(self.tabelle.anzahl, 0)

    def test_watts_from_the_core_counter(self):
        from cpuinfo import host
        from cpuinfo.procs import Energie
        takte = host.takte()
        self.lege_an(777, ticks=(0, 0))
        self.lege_an(778, ticks=(0, 0))
        self.miss(energie=(1000.0, 0))
        self.lege_an(777, ticks=(takte, takte))
        alle = self.miss(energie=(1060.0, 4 * takte))       # 60 J in 2 s, half of the busy time
        self.assertAlmostEqual(alle[777].watt, 15.0)
        self.assertEqual(alle[778].watt, 0.0)
        self.assertEqual(self.tabelle.grundlast, 0.0)
        # The counter failed once, or gives another quantity from now on: no estimate for one scan.
        self.lege_an(777, ticks=(2 * takte, takte))
        self.assertEqual(self.miss(energie=None)[777].watt, 0.0)
        self.lege_an(777, ticks=(3 * takte, takte))
        self.assertEqual(self.miss(energie=(1100.0, 6 * takte))[777].watt, 0.0)
        self.lege_an(777, ticks=(4 * takte, takte))
        self.assertEqual(self.miss(energie=Energie(5.0, 7 * takte, 99 * takte, "package"))[777].watt, 0.0)

    def test_package_power_minus_idle_power(self):
        from cpuinfo import host
        from cpuinfo.procs import Energie
        takte = host.takte()
        stand = {"joule": 0.0, "ticks": 0, "gesamt": 0, "eigene": 0}

        def scan(watt, last, sekunden=2.0):
            """One interval on 4 CPUs in which process 777 does all the work."""
            stand["joule"] += watt * sekunden
            stand["gesamt"] += int(4 * takte * sekunden)
            stand["ticks"] += int(4 * takte * sekunden * last)
            self.lege_an(777, ticks=(stand["ticks"], 0))
            energie = Energie(stand["joule"], stand["ticks"], stand["gesamt"], "package")
            return self.miss(sekunden, energie)[777].watt

        scan(0, 0)
        self.assertAlmostEqual(scan(50, 0.5), 50.0)         # no idle phase seen yet: the baseline is 0
        self.assertAlmostEqual(scan(20, 0.02), 0.0)         # idle: this is the baseline
        self.assertAlmostEqual(self.tabelle.grundlast, 20.0)
        self.assertAlmostEqual(scan(50, 0.5), 30.0)
        scan(16, 0.01)
        self.assertAlmostEqual(scan(50, 0.5), 34.0)
        scan(18, 0.01)                                      # the lowest one counts
        self.assertAlmostEqual(self.tabelle.grundlast, 16.0)
        self.assertAlmostEqual(scan(10, 0.5), 0.0)          # never negative
        scan(1, 0.0, sekunden=0.1)                          # a key press: too short to say anything
        scan(0, 0.0)                                        # the counter stood still
        self.assertAlmostEqual(self.tabelle.grundlast, 16.0)

    def test_gpu_data_of_several_cards(self):
        def karte(prozesse, watt=None):
            return types.SimpleNamespace(prozesse=prozesse, watt=watt)

        self.lege_an(777)
        self.lege_an(778)
        self.lege_an(779)
        gpus = [karte({777: (40.0, 100, "C"), 779: (None, 7, "G"), 4242: (9.0, 1, "C")}, 200.0),
                karte(None), karte({777: (20.0, None, "G"), 778: (0.0, 50, "C+G")}), karte({777: (None, 5, "C")}, 50.0)]
        alle = self.miss(gpus=gpus)
        p = alle[777]
        self.assertEqual((p.gpu, p.vram, p.gpu_art, p.gpu_nr, p.gpu_gemessen), (60.0, 105, "C+G", 0b1101, True))
        self.assertAlmostEqual(p.watt, 80.0)
        self.assertEqual((alle[778].gpu, alle[778].gpu_art, alle[778].gpu_nr, alle[778].gpu_gemessen),
                         (0.0, "C+G", 0b100, True))
        # Percentage unknown: the number stays sortable, gpu_gemessen says that it means nothing.
        self.assertEqual((alle[779].gpu, alle[779].vram, alle[779].gpu_nr, alle[779].gpu_gemessen), (0.0, 7, 1, False))
        self.assertEqual((alle[1].gpu_nr, alle[1].gpu_gemessen), (0, False))
        self.miss(gpus=gpus)
        self.assertEqual((p.gpu, p.vram, p.gpu_nr), (60.0, 105, 0b1101))    # not added up over the scans
        self.miss()
        self.assertEqual((p.gpu, p.vram, p.gpu_art, p.gpu_nr, p.gpu_gemessen, p.watt), (0.0, 0, "", 0, False, 0.0))

    def test_start_text(self):
        from cpuinfo import host, i18n, procs
        self.addCleanup(i18n.setze_sprache, i18n.SPRACHE)
        self.addCleanup(time.tzset)
        self.addCleanup(os.environ.__setitem__, "TZ", os.environ.get("TZ", ""))
        os.environ["TZ"] = "UTC"
        time.tzset()
        # now is 2026-01-01 00:00:00 UTC, the machine has been running for an hour
        self.aendere("fake/now", "1767268800.0")        # 12:00
        p = types.SimpleNamespace(start=int(1800 * host.takte()))
        gestern = types.SimpleNamespace(start=-int(86400 * 3 * host.takte()))
        i18n.setze_sprache("en")
        self.assertEqual(procs.start_text(p), "11:30")
        self.assertEqual(procs.start_text(gestern), "Dec 29")
        self.assertEqual(procs.start_text(p, lang=True), "2026-01-01 11:30:00")
        i18n.setze_sprache("de")
        self.assertEqual(procs.start_text(p), "11:30")
        self.assertEqual(procs.start_text(gestern), "29.12.")
        self.assertEqual(procs.start_text(gestern, lang=True), "29.12.2025 11:00:00")


@unittest.skipUnless(LINUX, "the package runs on Linux only")
class Alle(unittest.TestCase):
    """The process manifests of all machines are complete and fit pids.txt."""

    def test_machines(self):
        for maschine in MASCHINEN:
            with self.subTest(maschine=maschine):
                fall = type("Fall", (fake.Maschine,), {"MASCHINE": maschine, "NUR": ("base", "procs"),
                                                       "runTest": self.pruefe})()
                ergebnis = unittest.TestResult()
                fall.run(ergebnis)
                probleme = [text for _, text in ergebnis.errors + ergebnis.failures]
                self.assertEqual(probleme, [], "\n".join(probleme))

    @staticmethod
    def pruefe(fall):
        from cpuinfo import host, paths
        from cpuinfo.procs import Prozesse
        with open(os.path.join(fake.ordner_von(fall.MASCHINE), "pids.txt"), encoding="utf-8") as datei:
            pids = {int(zeile) for zeile in datei if zeile.strip()}
        tabelle = Prozesse()
        tabelle.messen(True, [])
        alle = tabelle.alle
        fall.assertEqual({p.pid for p in alle.values() if not p.ist_thread()}, pids)
        fall.assertTrue(any(p.kernel for p in alle.values()))
        jetzt = (host.betriebszeit() + 1) * host.takte()        # taking the snapshot lasted a moment
        for p in alle.values():
            fall.assertTrue(p.befehl and p.befehl.isprintable(), p.pid)
            fall.assertLessEqual(p.start, jetzt, p.pid)
            fall.assertGreaterEqual(p.uid, 0, p.pid)
            if not p.ist_thread():
                fall.assertTrue(p.eltern in pids or p.eltern == 0 and p.pid in (1, 2), (p.pid, p.eltern))
            # The own sshd session is not readable even for its user: "own" does not imply a value.
            fall.assertTrue(p.io is None or p.uid == host.uid(), p.pid)
        fall.assertTrue(os.path.isdir(f"{paths.PROC}/1"))


if __name__ == "__main__":
    unittest.main()
