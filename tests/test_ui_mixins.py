"""The parts of the user interface share one namespace: no name may be defined in two of them."""

from __future__ import annotations

import ast
import glob
import os
import unittest

UI = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src", "cpuinfo", "ui")


def klassen() -> dict:
    """{class name: (file, base names, names defined in the class body)} of all modules of the user interface."""
    ergebnis = {}
    for pfad in sorted(glob.glob(os.path.join(UI, "*.py"))):
        with open(pfad, encoding="utf-8") as datei:
            baum = ast.parse(datei.read())
        for klasse in baum.body:
            if isinstance(klasse, ast.ClassDef):
                namen = {teil.name for teil in klasse.body if isinstance(teil, ast.FunctionDef)}
                namen |= {ziel.id for teil in klasse.body if isinstance(teil, ast.Assign)
                          for ziel in teil.targets if isinstance(ziel, ast.Name)}
                basen = [b.id for b in klasse.bases if isinstance(b, ast.Name)]
                ergebnis[klasse.name] = os.path.basename(pfad), basen, namen
    return ergebnis


class Namensraum(unittest.TestCase):
    def test_no_name_twice(self):
        alle = klassen()
        teile = ["Oberflaeche"] + alle["Oberflaeche"][1]
        self.assertGreater(len(teile), 8)
        besitzer, doppelt = {}, []
        for teil in teile:
            datei, _basen, namen = alle[teil]
            for name in sorted(namen):
                if name in besitzer:
                    doppelt.append(f"{name}: {besitzer[name]} and {datei}")
                besitzer[name] = datei
        self.assertEqual(doppelt, [])


if __name__ == "__main__":
    unittest.main()
