"""Curve history: ring buffers without NaN for readers, gaps, averages, file, lock, GPU names."""

from __future__ import annotations

import collections
import itertools
import json
import math
import os
import random
import subprocess
import sys
import unittest
from unittest import mock

from . import fake

LINUX = sys.platform.startswith("linux")
JETZT = 1767225600.0        # a full minute


@unittest.skipUnless(LINUX, "the package runs on Linux only")
class Ringpuffer(unittest.TestCase):
    def pruefe_leser(self, reihe):
        """What the screen does with a series: no element is NaN, 'wert or 0' and round() work on all of them."""
        for wert in itertools.chain(reihe, reversed(reihe), reihe[:], [reihe[i] for i in range(len(reihe))]):
            self.assertTrue(wert is None or isinstance(wert, float) and math.isfinite(wert), wert)
            round(wert or 0)
            if wert is not None:
                round(wert, 1)

    def test_behaves_like_the_deque_it_replaces(self):
        from cpuinfo.history import LAENGE, Reihe
        zufall = random.Random(3)
        reihe, muster = Reihe(()), collections.deque(maxlen=LAENGE)
        for runde in range(1500):
            wert = None if zufall.random() < 0.3 else float(zufall.randrange(100))
            reihe.weiter(1, wert)
            muster.append(wert)
            if runde in (0, 1, 7, LAENGE - 2, LAENGE - 1, LAENGE, LAENGE + 1, 1499):
                self.assertEqual(len(reihe), len(muster))
                self.assertEqual(list(reihe), list(muster))
                self.assertEqual(list(reversed(reihe)), list(reversed(muster)))
                self.assertEqual([reihe[i] for i in range(-len(muster), len(muster))],
                                 [muster[i] for i in range(-len(muster), len(muster))])
                self.assertEqual(reihe[-5:], list(muster)[-5:])
                self.assertEqual(reihe[::7], list(muster)[::7])
                self.assertEqual(reihe.belegt, sum(w is not None for w in muster))
                self.assertEqual(json.loads(reihe.als_json()), list(muster))
                self.pruefe_leser(reihe)
        for stelle in (LAENGE, -LAENGE - 1):
            with self.assertRaises(IndexError):
                reihe[stelle]

    def test_jump_over_everything(self):
        from cpuinfo.history import LAENGE, Reihe
        reihe = Reihe([1.0, None, 3.0])
        reihe.weiter(10 ** 6)
        self.assertEqual((len(reihe), reihe.belegt, set(reihe)), (LAENGE, 0, {None}))
        reihe.nimm(5.0)
        self.assertEqual((reihe.belegt, reihe[-1], reihe[-2]), (1, 5.0, None))

    def test_unusable_values(self):
        from cpuinfo.history import Reihe
        reihe = Reihe([1, float("nan"), float("inf"), -1e300, "7", None, [], 2.5])
        self.assertEqual(list(reihe), [1.0] + [None] * 6 + [2.5])
        self.pruefe_leser(reihe)

    def test_average_and_peak(self):
        from cpuinfo.history import Reihe, ist_spitze
        mittel, spitze = Reihe(), Reihe(spitze=True)
        for wert in (10.0, 20.0, 60.0):
            mittel.nimm(wert)
            spitze.nimm(wert)
        spitze.nimm(1.0)
        self.assertEqual((list(mittel), list(spitze)), ([30.0], [60.0]))
        self.assertEqual([n for n in ("temp", "gputemp", "gputemp0", "gputemp12", "cpu", "gpu0", "templates", "wasser")
                          if ist_spitze(n)], ["temp", "gputemp", "gputemp0", "gputemp12"])


class MitUhr(fake.Maschine):
    MASCHINE = "vm_bare"
    NUR = ("base",)

    def setUp(self):
        super().setUp()
        self.stelle(JETZT)

    def stelle(self, zeit):
        self.jetzt = zeit
        self.aendere("fake/now", repr(zeit))

    def fuettere(self, verlauf, sekunden, werte, schritt=1.0):
        """One measurement per step; werte is a dict or a function of the running number."""
        for i in range(sekunden):
            self.stelle(self.jetzt + schritt)
            verlauf.neu(werte(i) if callable(werte) else werte)


@unittest.skipUnless(LINUX, "the package runs on Linux only")
class Messreihen(MitUhr):
    def neu(self, **kw):
        from cpuinfo.history import Verlauf
        return Verlauf(**kw)

    def test_time_steps(self):
        v = self.neu()
        v.neu({"cpu": 0, "temp": 0})
        self.fuettere(v, 59, lambda i: {"cpu": i + 1, "temp": 100 - i, "fehlt": None})
        self.assertEqual(sorted(v.reihen), [1, 5, 20, 60])
        self.assertEqual(list(v.reihen[1]["cpu"]), [float(i) for i in range(60)])
        self.assertEqual(list(v.reihen[5]["cpu"]), [2.0 + 5 * i for i in range(12)])
        self.assertAlmostEqual(v.reihen[60]["cpu"][0], 29.5, places=3)
        self.assertEqual(list(v.reihen[60]["temp"]), [100.0])
        self.assertEqual({name for reihen in v.reihen.values() for name in reihen}, {"cpu", "temp"})

    def test_late_measurement_is_no_gap(self):
        v = self.neu()
        v.neu({"cpu": 1})
        self.stelle(JETZT + 2)
        v.neu({"cpu": 3})
        self.assertEqual(list(v.reihen[1]["cpu"]), [1.0, 3.0, 3.0])
        self.stelle(JETZT + 7)
        v.neu({"cpu": 4})
        self.assertEqual(list(v.reihen[1]["cpu"]), [1.0, 3.0, 3.0, None, None, None, None, 4.0])
        self.stelle(JETZT + 3)          # the clock was set back
        v.neu({"cpu": 5})
        self.assertEqual(list(v.reihen[1]["cpu"])[-2:], [4.0, 5.0])

    def test_slow_refresh_is_no_gap(self):
        """ui.interval or a window without focus: up to 5 s between two measurements."""
        v = self.neu()
        for i in range(4):
            self.stelle(JETZT + 5 * i)
            v.neu({"cpu": i}, abstand=5.0)
        self.assertEqual(list(v.reihen[1]["cpu"]), [0.0] + [1.0] * 5 + [2.0] * 5 + [3.0] * 5)
        self.stelle(JETZT + 40)
        v.neu({"cpu": 9}, abstand=5.0)
        self.assertEqual(v.reihen[1]["cpu"][-3:], [None, None, 9.0])

    def test_series_without_values_disappear(self):
        from cpuinfo.history import LAENGE
        v = self.neu()
        self.fuettere(v, 3, {"token": 5.0, "cpu": 1.0, "wasser": None, "kaputt": float("nan")})
        self.assertEqual(sorted(v.reihen[1]), ["cpu", "token"])
        self.fuettere(v, LAENGE - 1, {"cpu": 1.0})
        self.assertIn("token", v.reihen[1])
        self.fuettere(v, 1, {"cpu": 1.0})
        self.assertEqual(sorted(v.reihen[1]), ["cpu"])
        self.assertIn("token", v.reihen[5])
        self.fuettere(v, 1, {"cpu": 1.0, "token": 8.0})
        self.assertEqual(list(v.reihen[1]["token"]), [8.0])

    def test_gpu_names(self):
        from cpuinfo.history import migriere_gpu
        v = self.neu()
        self.fuettere(v, 3, lambda i: {"gpu": i, "gputemp": 50 + i, "vram": 2, "gpuwatt": 9, "cpu": 1})
        self.assertIs(migriere_gpu(v.reihen), v.reihen)
        for reihen in v.reihen.values():
            self.assertEqual(sorted(reihen), ["cpu", "gpu0", "gputemp0", "gpuwatt", "vram0"])
        self.assertEqual(list(v.reihen[1]["gpu0"]), [0.0, 1.0, 2.0])
        self.fuettere(v, 1, {"gpu0": 7, "gputemp0": 40, "vram0": 2})
        self.assertEqual(list(v.reihen[1]["gpu0"]), [0.0, 1.0, 2.0, 7.0])
        # Doing it again changes nothing, and a series with the new name is never replaced by an old one.
        roh = {1: {"gpu": [1], "gpu0": [2], "vram": [3]}, 5: {}}
        self.assertEqual(migriere_gpu(migriere_gpu(roh)), {1: {"gpu0": [2], "vram0": [3]}, 5: {}})


@unittest.skipUnless(LINUX, "the package runs on Linux only")
class Datei(MitUhr):
    def neu(self, **kw):
        from cpuinfo.history import Verlauf
        return Verlauf(**kw)

    def inhalt(self, v) -> dict:
        return {stufe: {name: list(reihe) for name, reihe in reihen.items()} for stufe, reihen in v.reihen.items()}

    def test_survives_a_restart(self):
        from cpuinfo import paths
        v = self.neu()
        self.assertFalse(v.sichern())           # nothing measured yet
        self.assertFalse(os.path.exists(paths.verlauf_datei()))
        self.fuettere(v, 130, lambda i: {"cpu": i % 50 if i % 9 else None, "temp": 45.5, "platte": 3e9 + i})
        self.assertTrue(v.sichern())
        self.assertFalse(v.sichern())           # nothing new
        self.assertEqual(os.stat(paths.verlauf_datei()).st_mode & 0o777, 0o600)
        with open(paths.verlauf_datei(), encoding="utf-8") as datei:
            daten = json.load(datei)
        self.assertEqual((daten["version"], daten["time"], sorted(daten["series"])), (2, JETZT + 130, ["1", "20", "5", "60"]))
        self.assertEqual(os.listdir(os.path.dirname(paths.verlauf_alt())).count("cpuinfo-verlauf.json"), 0)
        neu = self.neu()
        for stufe, reihen in self.inhalt(v).items():
            for name, werte in reihen.items():
                gelesen = list(neu.reihen[stufe][name])
                self.assertEqual(len(gelesen), len(werte))
                for alt, wert in zip(werte, gelesen):
                    self.assertEqual(alt is None, wert is None)
                    self.assertAlmostEqual(alt or 0, wert or 0, delta=max(0.051, abs(alt or 0) * 1e-6))
        self.assertFalse(neu.sichern())         # opened and closed at once: nothing to add
        # Ten seconds without the program are a gap.
        self.stelle(self.jetzt + 10)
        neu.neu({"cpu": 1.0})
        self.assertEqual(neu.reihen[1]["cpu"][-10:], [None] * 9 + [1.0])
        self.assertEqual(neu.reihen[1]["temp"][-11:], [45.5] + [None] * 10)
        self.assertIsInstance(neu.reihen, dict)
        self.assertEqual(self.neu(laden=False).reihen, {1: {}, 5: {}, 20: {}, 60: {}})

    def schreibe_alt(self, **aenderung):
        from cpuinfo import paths
        daten = {"zeit": JETZT - 1, "spalte": {str(s): int((JETZT - 1) // s) for s in (1, 5, 20, 60)},
                 "reihen": {str(s): {"cpu": [None, 12.5, 40], "gputemp": [61.0], "leer": [None, None]}
                            for s in (1, 5, 20, 60)}}
        daten.update(aenderung)
        with open(paths.verlauf_alt(), "w", encoding="utf-8") as datei:
            json.dump(daten, datei)
        return daten

    def test_version_1_is_read_once_and_never_written(self):
        from cpuinfo import paths
        self.schreibe_alt()
        with open(paths.verlauf_alt(), "rb") as datei:
            vorher = datei.read()
        v = self.neu()
        self.assertEqual({n: list(r) for n, r in v.reihen[1].items()}, {"cpu": [None, 12.5, 40.0], "gputemp": [61.0]})
        v.neu({"cpu": 7})
        self.assertEqual(list(v.reihen[1]["cpu"]), [None, 12.5, 40.0, 7.0])
        self.assertTrue(v.sichern())
        with open(paths.verlauf_alt(), "rb") as datei:
            self.assertEqual(datei.read(), vorher)
        self.schreibe_alt(reihen={str(s): {"alt": [1]} for s in (1, 5, 20, 60)})
        self.assertNotIn("alt", self.neu().reihen[1])       # version 2 exists now

    def test_unusable_files(self):
        from cpuinfo import paths
        for text in ("", "{", "[]", "null", "7", '{"version": 3}', '{"version": []}', '{"version": 2}', "\x00\xff",
                     '{"version": 2, "time": 1, "columns": {}, "series": {"1": []}}', "[" * 100000,
                     json.dumps(dict(self.schreibe_alt(), reihen={str(s): {"cpu": "abc"} for s in (1, 5, 20)}))):
            with self.subTest(text=text[:40]):
                with open(paths.verlauf_datei(), "w", encoding="utf-8") as datei:
                    datei.write(text or " ")
                v = self.neu()
                self.assertEqual(self.inhalt(v), {1: {}, 5: {}, 20: {}, 60: {}})
                v.neu({"cpu": 1})
                self.assertEqual(list(v.reihen[1]["cpu"]), [1.0])
        with open(paths.verlauf_datei(), "w", encoding="utf-8") as datei:
            datei.write('{"version": 2, "time": %f, "columns": {"1": 1, "5": 1, "20": 1, "60": 1}, "series": '
                        '{"1": {"a": [NaN, Infinity, 1e999, true, "x", 5], "b": [], "c": {}}, "5": {}, "20": {}, "60": {}}}'
                        % JETZT)
        self.assertEqual(self.inhalt(self.neu())[1], {})    # one series is no list: the file is not trusted

    def test_only_one_instance_writes(self):
        from cpuinfo import paths
        erste, zweite = self.neu(), self.neu()
        self.fuettere(erste, 2, {"cpu": 1})
        self.fuettere(zweite, 2, {"cpu": 2})
        self.assertTrue(erste.sichern())
        self.assertFalse(zweite.sichern())
        # Another process does not get the lock either.
        programm = ("from cpuinfo.history import Verlauf; v = Verlauf(); v.neu({'cpu': 3}); "
                    "print(v.sichern(), len(v.reihen[1]['cpu']))")

        def anderer():
            lauf = subprocess.run([sys.executable, "-c", programm], env=fake.umgebung(self.wurzel), timeout=60,
                                  stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            self.assertEqual(lauf.stderr, b"")
            return lauf.stdout.decode().split()
        self.assertEqual(anderer(), ["False", "4"])
        with open(paths.verlauf_datei(), encoding="utf-8") as datei:
            self.assertEqual(json.load(datei)["series"]["1"]["cpu"], [1.0, 1.0])
        # The writer ends, and at its next save another one takes over.
        erste.freigeben()
        self.assertTrue(zweite.sichern())
        zweite.freigeben()
        self.stelle(self.jetzt + 1)
        self.assertEqual(anderer()[0], "True")

    def test_root_switch_gives_the_lock_back(self):
        from cpuinfo import paths
        v = self.neu()
        v.neu({"cpu": 1})
        self.assertTrue(v.sichern())
        self.assertGreaterEqual(v._sperre, 0)
        paths.setze_wurzel(self.wurzel)
        self.assertEqual(v._sperre, -1)

    def test_nowhere_to_write(self):
        """Missing or read-only directory, no locks, sudo: nothing is created and nothing is raised."""
        import errno
        import fcntl
        from cpuinfo import paths
        v = self.neu()
        v.neu({"cpu": 1})
        with mock.patch.dict(os.environ, XDG_RUNTIME_DIR=self.pfad("fake/nirgends")):
            self.assertFalse(v.sichern())
            self.assertFalse(os.path.exists(self.pfad("fake/nirgends")))
        with mock.patch.object(paths, "NUR_LESEN", True):
            self.assertFalse(v.sichern())
        ordner = os.path.dirname(paths.verlauf_datei())
        self.assertEqual(os.listdir(ordner), [])
        if os.getuid():
            os.chmod(ordner, 0o500)
            self.assertFalse(v.sichern())
            os.chmod(ordner, 0o700)
        with mock.patch("os.replace", side_effect=OSError(errno.ENOSPC, "full")):
            self.assertFalse(v.sichern())
        v.freigeben()
        with mock.patch.object(fcntl, "flock", side_effect=OSError(errno.ENOLCK, "no locks")):
            self.assertTrue(v.sichern())

    def test_save_interval(self):
        zeit = [100.0]
        v = self.neu(uhr=lambda: zeit[0])
        gesichert = []
        for sekunde in range(200):
            zeit[0] = 100.0 + sekunde
            self.stelle(JETZT + sekunde)
            v.neu({"cpu": sekunde})
            if v.sichern_wenn_faellig():
                gesichert.append(sekunde)
        self.assertEqual(gesichert, [60, 120, 180])

    def test_private_directory(self):
        """Without a runtime directory the file lies in our own directory below /tmp, and so does the lock."""
        from cpuinfo import paths
        with mock.patch.dict(os.environ):
            del os.environ["XDG_RUNTIME_DIR"]
            v = self.neu()
            v.neu({"cpu": 1})
            self.assertTrue(v.sichern())
            ordner = os.path.dirname(paths.verlauf_datei())
            self.assertTrue(ordner.startswith(self.wurzel))
            self.assertEqual(sorted(os.listdir(ordner)), ["history-v2.json", "history.lock"])


if __name__ == "__main__":
    unittest.main()
