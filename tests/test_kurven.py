"""cooling/kurven.py: presets, interpolation, and the same Kraken curves as the original program."""

from __future__ import annotations

import json
import os
import unittest

from . import REPO

from cpuinfo.cooling import kurven


class Version1(unittest.TestCase):
    """version1/kraken_curves.json holds the curves that version 1 loaded into the cooler."""

    def test_kraken_curves(self):
        with open(os.path.join(REPO, "tests", "version1", "kraken_curves.json"), encoding="utf-8") as datei:
            alt = json.load(datei)
        self.assertEqual(kurven.VOLL_AB, alt["full_from"])
        for rolle in ("pump", "fan"):
            for name in ("quiet", "normal", "cool"):
                self.assertEqual(kurven.kurve_kraken(rolle, name), alt[rolle][name], (rolle, name))
                self.assertEqual(kurven.kurve_kraken(rolle, {"mode": "preset", "preset": name}), alt[rolle][name])
            self.assertEqual(len(alt[rolle]["fixed"]), 81)
            for prozent, erwartet in alt[rolle]["fixed"].items():
                self.assertEqual(kurven.kurve_kraken(rolle, {"mode": "fixed", "duty": int(prozent)}), erwartet)


class Kurven(unittest.TestCase):
    def test_shape(self):
        self.assertEqual({rolle for rolle, _ in kurven.PRESETS}, {"fan", "pump"})
        self.assertEqual({quelle for _, quelle in kurven.PRESETS}, {"liquid", "cpu", "gpu", "max"})
        for (rolle, quelle), tabelle in kurven.PRESETS.items():
            self.assertEqual(list(tabelle), ["quiet", "normal", "cool"])
            for name, liste in tabelle.items():
                with self.subTest(rolle=rolle, quelle=quelle, name=name):
                    self.assertEqual(liste, sorted(liste))
                    self.assertEqual(sorted(p for _, p in liste), [p for _, p in liste], "never falls with heat")
                    self.assertEqual(liste[-1][1], 100)
                    self.assertLessEqual(liste[-1][0], kurven.voll_ab(quelle, 100))
            for temp in range(0, 110):
                werte = [kurven.duty(tabelle[name], temp) for name in ("quiet", "normal", "cool")]
                self.assertEqual(werte, sorted(werte), f"{rolle} {quelle} {temp} °C: quiet <= normal <= cool")

    def test_unknown_role_gets_the_pump_curves(self):
        for quelle in ("liquid", "cpu", "gpu", "max"):
            for name in ("quiet", "normal", "cool"):
                for rolle in ("unknown", "other"):
                    self.assertEqual(kurven.punkte(rolle, quelle, name), kurven.punkte("pump", quelle, name))
                self.assertNotEqual(kurven.punkte("fan", quelle, name), kurven.punkte("pump", quelle, name))
        self.assertEqual(kurven.kurve_kraken("unknown", "quiet"), kurven.kurve_kraken("pump", "quiet"))

    def test_table_of_the_design(self):
        self.assertEqual(kurven.punkte("fan", "cpu", {"mode": "preset", "preset": "normal"}),
                         [(40, 30), (55, 45), (70, 75), (80, 100)])
        self.assertEqual(kurven.punkte("pump", "cpu", "cool"), [(40, 85), (60, 100)])
        self.assertEqual(kurven.punkte("fan", "gpu", "quiet"), kurven.punkte("fan", "max", "quiet"))

    def test_duty(self):
        punkte = [(40, 30), (55, 45), (80, 100)]
        for temp, prozent in ((-10, 30), (40, 30), (47.5, 38), (55, 45), (67.5, 72), (80, 100), (200, 100)):
            self.assertEqual(kurven.duty(punkte, temp), prozent, temp)
            self.assertIsInstance(kurven.duty(punkte, temp), int)
        self.assertEqual([kurven.duty(kurven.punkte("fan", "cpu", {"mode": "fixed", "duty": 60}), t)
                          for t in (0, 50, 100)], [60] * 3)

    def test_result_is_a_copy(self):
        kurven.punkte("fan", "cpu", "quiet").clear()
        self.assertTrue(kurven.punkte("fan", "cpu", "quiet"))

    def test_full_speed_limit(self):
        self.assertEqual([kurven.voll_ab("liquid", 100), kurven.voll_ab("cpu", 100), kurven.voll_ab("cpu", 90),
                          kurven.voll_ab("cpu", None), kurven.voll_ab("gpu", 80), kurven.voll_ab("max", 89.5)],
                         [50, 85, 80, 85, 85, 79])


if __name__ == "__main__":
    unittest.main()
