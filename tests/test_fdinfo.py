"""Graphics use per process: parsing, clients shared between processes, rates, sleeping cards, who is read when."""

from __future__ import annotations

import unittest
from unittest import mock

from .test_gpu_drm import Basis

SPIELER = {1100: "kwin", 1287: "Xwayland", 2001: "firefox", 2050: "steam", 2077: "steamwebhelper", 2101: "game", 2345: "rocm"}


class Text(unittest.TestCase):
    """lies_text()"""

    def lies(self, text):
        from cpuinfo.gpu.fdinfo import lies_text
        return lies_text(text.encode())

    def test_not_a_client(self):
        for text in ("", "pos:\t0\nflags:\t02\n", "eventfd-count: 3\n"):
            self.assertIsNone(self.lies(text))

    def test_all_kinds_of_keys(self):
        daten = self.lies("pos:\t0\ndrm-driver:\txe\ndrm-client-id:\t7\ndrm-pdev:\t0000:03:00.0\n"
                          "drm-engine-render:\t55 ns\ndrm-engine-capacity-video:\t2\ndrm-cycles-rcs:\t10\n"
                          "drm-total-cycles-rcs:\t100\ndrm-cycles-bcs:\t5\ndrm-resident-vram0:\t2 MiB\n"
                          "drm-memory-vram0:\t9 MiB\ndrm-memory-gtt: \t3 KiB\ndrm-resident-x:\t44\ndrm-engine-y:\t-\n")
        self.assertEqual((daten["pdev"], daten["client"]), ("0000:03:00.0", "7"))
        self.assertEqual((daten["ns"], daten["anzahl"]), ({"render": 55}, {"video": 2}))
        self.assertEqual(daten["zyklen"], {"rcs": (10, 100)}, "cycles without a total are useless")
        self.assertEqual(daten["speicher"], {"vram0": 2 << 20, "gtt": 3 << 10, "x": 44})


class Scanner(Basis):
    """Common part: a scanner over the cards of the fixture and the processes that have a fd directory."""
    PIDS = ()

    def setUp(self):
        super().setUp()
        from cpuinfo.gpu import fdinfo
        self.fdinfo = fdinfo
        self.karten_liste = self.gpus()
        self.scanner = fdinfo.FdinfoScanner(self.karten_liste)
        self.pids = [(pid, 1, 1000) for pid in self.PIDS]

    def runde(self, sekunden=2.0, entdecken=True):
        self.uhr.weiter(sekunden)
        if entdecken:
            self.scanner.entdecken(self.pids)
        self.scanner.messen()

    def schreibe(self, pid, fd, **werte):
        """Changes lines of a fdinfo file: key with _ for -, value as text."""
        pfad = f"proc/{pid}/fdinfo/{fd}"
        with open(self.pfad(pfad), encoding="utf-8") as datei:
            zeilen = datei.read().splitlines()
        for name, wert in werte.items():
            name = "drm-" + name.replace("_", "-")
            zeilen = [z for z in zeilen if z.split(":")[0].strip() != name] + [f"{name}:\t{wert}"]
        self.aendere(pfad, "\n".join(zeilen))

    def gelesen(self):
        """Patches the reading of fdinfo files and returns the list of (pid, fd) that will be read."""
        liste, echt = [], self.scanner._lies

        def lies(pid, fd):
            liste.append((pid, fd))
            return echt(pid, fd)
        self.scanner._lies = lies
        return liste


class Radeon(Scanner):
    MASCHINE = "amd_radeon_corsair"
    PIDS = tuple(SPIELER) + (933, 1290)

    def setUp(self):
        super().setUp()
        self.karte = self.karten_liste[0]

    def test_first_reading_has_memory_but_no_percent(self):
        self.runde()
        self.assertEqual(self.karte.prozesse[2101], (None, 6442450944, "C+G"))
        self.assertEqual(self.karte.prozesse[2345], (None, 1073741824, "C"))
        self.assertEqual(self.karte.prozesse[1100], (None, (196608 + 4096) * 1024, "G"), "two clients of one process")
        self.assertEqual(set(self.karte.prozesse), set(SPIELER) - {2077})

    def test_percent_from_two_readings(self):
        self.runde()
        self.schreibe(2101, 23, engine_gfx=f"{3600000000000 + 1500000000} ns")
        self.schreibe(2345, 5, engine_compute=f"{77000000000 + 600000000} ns")
        self.runde()
        self.assertAlmostEqual(self.karte.prozesse[2101][0], 75.0)
        self.assertAlmostEqual(self.karte.prozesse[2345][0], 30.0)
        self.assertEqual(self.karte.prozesse[1287][0], 0.0)
        self.assertEqual(self.karte.auslastung, 97, "the card itself knows its load")

    def test_shared_client_counts_once_and_keeps_its_owner(self):
        self.runde()
        self.assertIn(2050, self.karte.prozesse)
        self.assertNotIn(2077, self.karte.prozesse)
        for pid in (2050, 2077):
            self.schreibe(pid, 61, engine_gfx=f"{9000000000 + 400000000} ns")
        self.runde()
        self.assertAlmostEqual(self.karte.prozesse[2050][0], 20.0)
        # The parent ends: the client goes on in the child, and its counter is not taken for a new one.
        self.entferne("proc/2050")
        self.pids = [p for p in self.pids if p[0] != 2050]
        self.schreibe(2077, 61, engine_gfx=f"{9000000000 + 800000000} ns")
        self.runde()
        self.assertAlmostEqual(self.karte.prozesse[2077][0], 20.0)

    def test_owner_stays_when_an_older_pid_joins(self):
        self.pids = [(2077, 1, 1000)]
        self.runde()
        self.assertIn(2077, self.karte.prozesse)
        self.pids.append((2050, 1, 1000))
        self.runde(11.0)
        self.assertIn(2077, self.karte.prozesse)
        self.assertNotIn(2050, self.karte.prozesse)

    def test_duplicate_descriptor_is_read_once(self):
        self.runde()
        gelesen = self.gelesen()
        self.runde(entdecken=False)
        self.assertEqual([fd for pid, fd in gelesen if pid == 2101], ["23"])

    def test_counter_steps_back(self):
        self.runde()
        self.schreibe(2101, 23, engine_gfx="3500000000000 ns")
        self.runde()
        self.assertEqual(self.karte.prozesse[2101][0], 0.0)
        self.schreibe(2101, 23, engine_gfx=f"{3600000000000 + 200000000} ns")
        self.runde()
        self.assertAlmostEqual(self.karte.prozesse[2101][0], 10.0)

    def test_closed_descriptor(self):
        self.runde()
        self.entferne("proc/2101/fdinfo/23")
        self.entferne("proc/2101/fd/23")
        self.runde(entdecken=False)
        self.assertNotIn(2101, self.karte.prozesse)
        self.runde()                                # the other descriptor is found again at once
        self.assertIn(2101, self.karte.prozesse)

    def test_number_reused_by_another_file(self):
        self.runde()
        self.aendere("proc/2345/fdinfo/5", "pos:\t0\nflags:\t02\nmnt_id:\t9\nino:\t1")
        self.entferne("proc/2345/fd/5")
        self.runde(entdecken=False)
        self.assertNotIn(2345, self.karte.prozesse)

    def test_search_intervals(self):
        gesucht = []
        echt = self.scanner._suche
        self.scanner._suche = lambda pid: gesucht.append(pid) or echt(pid)
        self.runde()
        self.assertEqual(set(gesucht), {p[0] for p in self.pids})
        gesucht.clear()
        self.runde()
        self.assertEqual(gesucht, [])
        self.runde(9.0)
        self.assertEqual(set(gesucht), set(SPIELER), "users of the card every 10 s, the others every 60 s")
        gesucht.clear()
        self.runde(61.0)
        self.assertEqual(set(gesucht), {p[0] for p in self.pids})
        gesucht.clear()
        self.pids[0] = (self.pids[0][0], 2, 1000)       # same number, other process
        self.runde()
        self.assertEqual(gesucht, [self.pids[0][0]])

    def test_processes_of_others_are_not_touched(self):
        self.pids = [(pid, start, 0) for pid, start, _ in self.pids]
        self.scanner._suche = mock.Mock(side_effect=AssertionError("not ours"))
        self.runde()
        self.assertEqual(self.karte.prozesse, {})

    def test_root_reads_everybody(self):
        self.aendere("fake/uid", 0)
        self.pids = [(pid, start, 4711) for pid, start, _ in self.pids]
        self.runde()
        self.assertEqual(len(self.karte.prozesse), 6)

    def test_refused_directory_is_not_asked_again(self):
        gefragt = []

        def listdir(ordner):
            gefragt.append(ordner)
            raise PermissionError(13, "Permission denied")
        with mock.patch.object(self.fdinfo.os, "listdir", listdir):
            self.runde()
            self.runde(100.0)
        self.assertEqual(len(gefragt), len(self.pids))

    def test_other_files_are_not_asked_for_their_type(self):
        from cpuinfo import host
        gefragt, echt = [], host.ist_drm_fd
        with mock.patch.object(host, "ist_drm_fd", lambda pid, fd: gefragt.append((pid, fd)) or echt(pid, fd)):
            self.runde()
        self.assertNotIn((1100, "3"), gefragt)
        self.assertIn((1100, "14"), gefragt)

    def test_gone_process(self):
        self.runde()
        self.pids = [p for p in self.pids if p[0] != 2101]
        self.runde()
        self.assertNotIn(2101, self.karte.prozesse)
        self.assertNotIn(2101, self.scanner._pids)
        self.assertEqual(len(self.scanner._clients), 6)

    def test_sleeping_card_is_not_read(self):
        self.runde()
        self.aendere("sys/devices/pci0000:00/0000:00:03.1/0000:0b:00.0/0000:0c:00.0/0000:0d:00.0/power/runtime_status",
                     "suspended")
        self.takt(self.karte)
        gelesen = self.gelesen()
        self.runde()
        self.assertEqual((gelesen, self.karte.prozesse), ([], {}))

    def test_new_user_ends_the_15_second_rest(self):
        self.runde()
        self.karte._naechste, self.karte._gemessen = self.uhr.jetzt + 1000, self.uhr.jetzt - 5
        gelesen = self.gelesen()
        self.runde(entdecken=False)
        self.assertEqual(gelesen, [])
        self.pids[0] = (self.pids[0][0], 2, 1000)
        self.runde()
        self.assertFalse(self.karte.im_ruhetakt())
        self.assertTrue(gelesen)

    def test_when_it_is_needed(self):
        self.assertFalse(self.scanner.noetig(set()))
        self.assertFalse(self.scanner.noetig({"gpu", "sensoren"}), "the card knows its load without it")
        self.assertTrue(self.scanner.noetig({"gpu_prozesse"}))
        self.assertTrue(self.scanner.noetig({"gpu_detail"}))


class Iris(Scanner):
    MASCHINE = "laptop_igpu_dgpu"
    PIDS = (1500, 1502, 2020, 3120, 1340)

    def test_load_of_the_card(self):
        iris = self.karten_liste[1]
        self.runde()
        self.assertEqual(iris.vram, (98304 + 16384 + 8192 + 262144 + 131072) * 1024)
        self.schreibe(2020, 55, engine_render=f"{23000000000 + 500000000} ns", engine_video=f"{5000000000 + 1000000000} ns")
        self.schreibe(1500, 11, engine_render=f"{61000000000 + 300000000} ns")
        self.runde()
        self.assertEqual((iris.auslastung, iris.auslastung_art, iris.decoder, iris.encoder), (40, "own", 25, 0))
        self.assertAlmostEqual(iris.prozesse[2020][0], 25.0)
        self.assertEqual(iris.prozesse[2020][2], "G")
        self.assertEqual(self.karten_liste[0].prozesse, {})

    def test_when_it_is_needed(self):
        self.assertTrue(self.scanner.noetig({"gpu"}))
        self.assertFalse(self.scanner.noetig({"sensoren"}))


class Arc(Scanner):
    MASCHINE = "intel_arc_xe"
    PIDS = (100, 101)

    def test_cycles_instead_of_time(self):
        arc = self.karten_liste[0]
        self.runde()
        self.schreibe(100, 7, cycles_rcs=1000000 + 30, total_cycles_rcs=100000000 + 100, cycles_vcs=200000 + 50,
                      total_cycles_vcs=100000000 + 100)
        self.schreibe(101, 7, cycles_ccs=5000000 + 90, total_cycles_ccs=100000000 + 100)
        self.runde(0.5)
        self.assertAlmostEqual(arc.prozesse[100][0], 30.0)
        self.assertAlmostEqual(arc.prozesse[101][0], 90.0)
        self.assertEqual((arc.auslastung, arc.decoder), (100, 25), "limited to 100, two video engines")
        self.assertEqual((arc.vram, arc.prozesse[101][1:]), (3 << 30, (2 << 30, "C")))


class Mali(Scanner):
    MASCHINE = "arm_sbc"
    PIDS = (520, 601, 700)

    def test_unknown_engine_names(self):
        mali = self.karten_liste[0]
        self.runde()
        self.schreibe(520, 19, engine_panthor=f"{71000000000 + 1000000000} ns")
        self.runde()
        self.assertEqual((mali.auslastung, mali.vram), (50, (49152 + 20480) * 1024))
        self.assertAlmostEqual(mali.prozesse[520][0], 50.0)


class Keine(Scanner):
    MASCHINE = "vm_bare"
    PIDS = (402,)

    def test_nothing_to_do(self):
        self.scanner._suche = mock.Mock(side_effect=AssertionError("no card reports clients"))
        self.runde()
        self.assertFalse(self.scanner.noetig({"gpu_prozesse", "gpu", "gpu_detail"}))


if __name__ == "__main__":
    unittest.main()
