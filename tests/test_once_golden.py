"""'--once' prints exactly the text kept for each of the six fixture machines.

After a wanted change of the output: python3 -m tests.test_once_golden --write (then read the diff)."""

from __future__ import annotations

import difflib
import os
import sys
import unittest

from . import fake

MASCHINEN = "intel_nvidia_kraken", "amd_radeon_corsair", "laptop_igpu_dgpu", "server_multi_gpu", "arm_sbc", "vm_bare"
LINUX = sys.platform.startswith("linux")


def datei(maschine, sprache="en") -> str:
    return os.path.join(fake.FIXTURES, maschine, f"once.{sprache}.txt")


def lies(maschine) -> str:
    with open(datei(maschine), encoding="utf-8", newline="") as offen:
        return offen.read()


def unterschied(soll, ist) -> str:
    return "\n" + "\n".join(difflib.unified_diff(soll.split("\n"), ist.split("\n"), "kept", "--once", lineterm=""))


@unittest.skipUnless(LINUX, "the package runs on Linux only")
class Genau(unittest.TestCase):
    """One test per machine, so that they are told apart and nothing hides behind the first failure."""
    maxDiff = None

    def pruefe(self, maschine):
        wurzel = fake.baue(maschine)
        self.addCleanup(fake.loesche, wurzel)
        code, ausgabe, fehler = fake.starte(wurzel, "--once")
        self.assertEqual((code, fehler), (0, ""))
        soll = lies(maschine)
        self.assertEqual(ausgabe, soll, unterschied(soll, ausgabe))
        # The run only reads: no write to sysfs, and the only logged actions are the NVML load and the LLM queries.
        self.assertEqual(fake.schreibfolge(wurzel), [])
        self.assertLessEqual({aktion[0] for aktion in fake.aktionen(wurzel)}, {"lade_bibliothek", "verbinde"})


for _maschine in MASCHINEN:
    setattr(Genau, f"test_{_maschine}", lambda self, m=_maschine: self.pruefe(m))


@unittest.skipUnless(LINUX, "the package runs on Linux only")
class Abweichungen(unittest.TestCase):
    def test_unreadable_energy_counter(self):
        """Variant 'norapl': energy_uj as on a system before 'cpuinfo --setup'. A hint takes the place of the watts."""
        code, ausgabe, fehler = fake.starte(MASCHINEN[0], "--once", variante="norapl")
        self.assertEqual((code, fehler), (0, ""))
        zeile = ausgabe.split("\n")[1]
        self.assertIn("power not readable (run once: ", zeile)
        self.assertIn(" --setup)", zeile)
        self.assertNotIn(" W ", zeile)

    def test_output_that_cannot_show_every_character(self):
        """LC_ALL=C and a pipe that takes only ASCII: question marks, but no crash."""
        code, ausgabe, fehler = fake.starte("arm_sbc", "--once", env={"LC_ALL": "C", "PYTHONIOENCODING": "ascii"})
        self.assertEqual((code, fehler), (0, ""))
        self.assertIn("?", ausgabe)

    def test_old_name_in_german(self):
        """'--einmal' stays, and in German the decimal comma is back."""
        code, ausgabe, fehler = fake.starte(MASCHINEN[0], "--einmal", lang="de")
        self.assertEqual((code, fehler), (0, ""))
        self.assertRegex(ausgabe, r"29,4 °C")
        self.assertIn("Befehl", ausgabe)


def schreiben():
    for maschine in MASCHINEN:
        code, ausgabe, fehler = fake.starte(maschine, "--once")
        if code or fehler:
            sys.exit(f"{maschine}: exit {code}\n{fehler}")
        with open(datei(maschine), "w", encoding="utf-8", newline="") as offen:
            offen.write(ausgabe)
        print(datei(maschine))


if __name__ == "__main__":
    schreiben() if "--write" in sys.argv else unittest.main()
