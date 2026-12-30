"""fmt: numbers, sizes, durations and dates in both languages."""

from __future__ import annotations

import sys
import time
import unittest
from unittest import mock

from . import SRC  # noqa: F401  (makes the package importable)

from cpuinfo import i18n


@unittest.skipUnless(sys.platform.startswith("linux"), "the package runs on Linux only")
class Formate(unittest.TestCase):
    def setUp(self):
        from cpuinfo import fmt, host
        self.fmt, self.host = fmt, host
        self.addCleanup(i18n.setze_sprache, i18n.SPRACHE)

    def beide(self, funktion, *argumente):
        """Result in English and in German."""
        ergebnis = []
        for code in ("en", "de"):
            i18n.setze_sprache(code)
            ergebnis.append(funktion(*argumente))
        return tuple(ergebnis)

    def test_zahl(self):
        zahl = self.fmt.zahl
        self.assertEqual(self.beide(zahl, 3.14159), ("3.1", "3,1"))
        self.assertEqual(self.beide(zahl, 3.14159, 3), ("3.142", "3,142"))
        self.assertEqual(self.beide(zahl, 42, 0), ("42", "42"))
        self.assertEqual(self.beide(zahl, -0.25, 2), ("-0.25", "-0,25"))
        self.assertEqual(self.beide(zahl, 1234567.89), ("1234567.9", "1234567,9"))

    def test_zahl_follows_the_separator(self):
        i18n.setze_sprache("en")
        self.assertEqual(self.fmt.zahl(1.5), "1.5")
        i18n.setze_sprache("de")
        self.assertEqual(self.fmt.zahl(1.5), "1,5")
        i18n.setze_sprache("auto")
        self.assertEqual(self.fmt.zahl(1.5), "1,5" if i18n.erkenne() == "de" else "1.5")

    def test_groesse(self):
        groesse = self.fmt.groesse
        self.assertEqual(self.beide(groesse, 0), ("0K", "0K"))
        self.assertEqual(self.beide(groesse, 812 * 1024), ("812K", "812K"))
        self.assertEqual(self.beide(groesse, int(11.2 * 1024 ** 3)), ("11.2G", "11,2G"))
        self.assertEqual(self.beide(groesse, 150 * 1024 ** 2), ("150M", "150M"))
        self.assertEqual(self.beide(groesse, 1024 ** 2), ("1.0M", "1,0M"))
        self.assertEqual(self.beide(groesse, 3 * 1024 ** 4), ("3.0T", "3,0T"))
        for byte in (1, 999, 10 ** 6, 10 ** 9, 10 ** 12, 10 ** 15, 5 * 10 ** 17):
            for text in self.beide(groesse, byte):
                self.assertLessEqual(len(text), 5, (byte, text))
        self.assertTrue(groesse(10 ** 30).endswith("P"))

    def test_rate(self):
        self.assertEqual(self.beide(self.fmt.rate, 0), ("0", "0"))
        self.assertEqual(self.beide(self.fmt.rate, 511), ("0", "0"))
        self.assertEqual(self.beide(self.fmt.rate, 2048), ("2K", "2K"))
        self.assertEqual(self.beide(self.fmt.rate, 5 * 1024 ** 2 + 1024 ** 2 // 2), ("5.5M", "5,5M"))

    def test_tausend(self):
        tausend = self.fmt.tausend
        self.assertEqual(self.beide(tausend, 812), ("812", "812"))
        self.assertEqual(self.beide(tausend, 14500), ("14.5k", "14,5k"))
        self.assertEqual(self.beide(tausend, 250000), ("250k", "250k"))
        self.assertEqual(self.beide(tausend, 1200000), ("1.2M", "1,2M"))

    def test_rechenzeit(self):
        with mock.patch.object(self.host, "takte", return_value=100):
            self.assertEqual(self.beide(self.fmt.rechenzeit, 0), ("0:00.00", "0:00,00"))
            self.assertEqual(self.beide(self.fmt.rechenzeit, 6150), ("1:01.50", "1:01,50"))
            self.assertEqual(self.beide(self.fmt.rechenzeit, 359999), ("59:59.99", "59:59,99"))
            self.assertEqual(self.beide(self.fmt.rechenzeit, 360000 + 6100), ("1h01m01", "1h01m01"))

    def test_dauer_text(self):
        dauer = self.fmt.dauer_text
        self.assertEqual(self.beide(dauer, 45), ("45 s", "45 s"))
        self.assertEqual(self.beide(dauer, 119.9), ("119 s", "119 s"))
        self.assertEqual(self.beide(dauer, 600), ("10 min", "10 min"))
        self.assertEqual(self.beide(dauer, 2 * 3600 + 5 * 60), ("2:05 h", "2:05 h"))
        self.assertEqual(self.beide(dauer, 3 * 86400 + 4 * 3600 + 7 * 60), ("3 d 4:07 h", "3 T 4:07 h"))

    def test_zeitspanne(self):
        spanne = self.fmt.zeitspanne
        self.assertEqual(self.beide(spanne, 7.8), ("7.8 s", "7,8 s"))
        self.assertEqual(self.beide(spanne, 45), ("45 s", "45 s"))
        self.assertEqual(self.beide(spanne, 120), ("2 min", "2 min"))
        self.assertEqual(self.beide(spanne, 150), ("2:30 min", "2:30 min"))
        self.assertEqual(self.beide(spanne, 4800), ("1:20 h", "1:20 h"))
        self.assertEqual(self.beide(spanne, 7200), ("2 h", "2 h"))

    def test_uhrzeit(self):
        jetzt = time.mktime((2026, 3, 18, 15, 30, 0, 0, 0, -1))         # a Wednesday afternoon
        heute = time.mktime((2026, 3, 18, 9, 5, 7, 0, 0, -1))
        montag = time.mktime((2026, 3, 16, 8, 15, 0, 0, 0, -1))
        frueher = time.mktime((2026, 2, 3, 8, 15, 0, 0, 0, -1))
        with mock.patch.object(self.host, "uhrzeit", return_value=jetzt):
            self.assertEqual(self.beide(self.fmt.uhrzeit, heute), ("09:05:07", "09:05:07"))
            self.assertEqual(self.beide(self.fmt.uhrzeit, montag), ("Mon 08:15", "Mo 08:15"))
            en, de = self.beide(self.fmt.uhrzeit, frueher)
        self.assertEqual(en, time.strftime("%b %d", time.localtime(frueher)))
        self.assertEqual(de, "03.02.")

    def test_weekday_tables_are_complete(self):
        for code in ("en", "de"):
            i18n.setze_sprache(code)
            tage = i18n._("Mon Tue Wed Thu Fri Sat Sun").split()
            self.assertEqual(len(tage), 7, tage)
            self.assertEqual(len(set(tage)), 7, tage)

    def test_language_independent_helpers(self):
        fmt = self.fmt
        self.assertEqual(fmt.cpu_text({0, 1, 2, 8}), "0-2,8")
        self.assertEqual(fmt.cpu_text([]), "")
        self.assertEqual(fmt.cpu_text([5]), "5")
        self.assertEqual(fmt.kurzname("13th Gen Intel(R) Core(TM) i9-13900K"), "i9-13900K")
        self.assertEqual(fmt.kurzname("AMD Ryzen 9 7950X 16-Core Processor"), "Ryzen 9 7950X")
        self.assertEqual(fmt.kurzname("Intel(R) Core(TM) i7-8700 CPU @ 3.20GHz"), "i7-8700")
        self.assertEqual(fmt.kurzname("Intel"), "Intel")
        self.assertEqual(fmt.kurzname("AMD FX(tm)-8350 Eight-Core Processor"), "FX-8350")
        self.assertEqual(fmt.kurzname("AMD Ryzen Threadripper PRO 5995WX 64-Cores"), "Ryzen Threadripper PRO 5995WX")
        self.assertEqual(fmt.kurzname("AMD Ryzen 7 5700G with Radeon Graphics"), "Ryzen 7 5700G")
        self.assertEqual(fmt.passend(["abc", "", None, "defgh", "ij"], 9), "abc   ij")
        self.assertEqual(fmt.passend(["abc", "de"], 8, " "), "abc de")
        self.assertEqual(fmt.passend([], 10), "")
        self.assertEqual(fmt.grad(None), " --")
        self.assertEqual(fmt.grad(41.6), " 42")
        self.assertEqual(fmt.grad(100), "100")

    def test_default_output_is_still_the_original(self):
        """Pre-integration default (German) prints what the single file printed."""
        i18n.setze_sprache("de")
        self.assertEqual(self.fmt.zahl(12.34), "12,3")
        self.assertEqual(self.fmt.dauer_text(2 * 86400), "2 T 0:00 h")


if __name__ == "__main__":
    unittest.main()
