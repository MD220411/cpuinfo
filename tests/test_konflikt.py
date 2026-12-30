"""cooling/konflikt.py: which running programs count as a conflict for which device."""

from __future__ import annotations

import sys
import unittest

from . import fake


@unittest.skipUnless(sys.platform.startswith("linux"), "the package runs on Linux only")
class Konflikt(fake.Maschine):
    MASCHINE = "amd_radeon_corsair"
    NUR = ("base", "cooling")

    def laufen(self, *namen):
        for pid, name in enumerate(namen, 9000):
            self.aendere(f"proc/{pid}/comm", name)

    def geraet(self, backend="hwmon"):
        from cpuinfo.cooling import modell
        geraet = modell.finde().geraet(0)
        geraet.backend = backend
        return geraet

    def test_nothing_runs(self):
        from cpuinfo.cooling import konflikt
        self.laufen("bash", "sensors", "fancontrol-gui", "python3")
        self.assertEqual(konflikt.fremde(), [])
        self.assertEqual(konflikt.fremde(self.geraet()), [])

    def test_names_fit_into_comm(self):
        from cpuinfo.cooling import konflikt
        self.assertEqual([n for n in konflikt.FREMDE | konflikt.USB if len(n) > 15], [])
        self.assertEqual("coolercontrol-liqctld"[:15], "coolercontrol-l")
        self.assertLessEqual(konflikt.USB, konflikt.FREMDE)

    def test_by_device(self):
        from cpuinfo.cooling import konflikt
        self.laufen("fancontrol", "openrgb", "coolercontrold", "coolercontrol-l", "thinkfan", "bash")
        self.assertEqual(konflikt.fremde(), [(9000, "fancontrol"), (9001, "openrgb"), (9002, "coolercontrold"),
                                             (9003, "coolercontrol-l"), (9004, "thinkfan")])
        self.assertEqual([n for _, n in konflikt.fremde(self.geraet())],
                         ["fancontrol", "coolercontrold", "coolercontrol-l", "thinkfan"], "openrgb sets no fans")
        usb = ["openrgb", "coolercontrold", "coolercontrol-l"]
        self.assertEqual([n for _, n in konflikt.fremde(self.geraet("liquidctl"))], usb)
        self.assertEqual([n for _, n in konflikt.fremde(self.geraet(), lcd=True)], usb)


if __name__ == "__main__":
    unittest.main()
