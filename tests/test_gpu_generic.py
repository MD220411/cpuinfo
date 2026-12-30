"""Cards without a backend of their own: nouveau, SoC, virtual machines, unknown drivers; the texts of the hints."""

from __future__ import annotations

import unittest

from .test_gpu_drm import Basis

NOUVEAU = "sys/devices/pci0000:00/0000:00:01.0/0000:01:00.0"
MALI = "sys/devices/platform/fb000000.gpu"


class Nouveau(Basis):
    MASCHINE = "nouveau_old"

    def test_expected_values(self):
        self.vergleiche([self.gpu()])

    def test_other_drivers_use_the_full_pwm_range(self):
        self.aendere(f"{NOUVEAU}/uevent", "DRIVER=radeon\nPCI_CLASS=30000\nPCI_ID=1002:6779\nPCI_SLOT_NAME=0000:01:00.0")
        self.aendere(f"{NOUVEAU}/hwmon/hwmon10/pwm1", 102)
        gpu = self.gpu()
        self.assertEqual((gpu.treiber, gpu.hersteller, gpu.luefter, gpu.hinweis), ("radeon", "amd", 40, None))

    def test_power_and_clock_when_the_chip_has_them(self):
        self.aendere(f"{NOUVEAU}/hwmon/hwmon10/power1_input", 33000000)
        self.aendere(f"{NOUVEAU}/hwmon/hwmon10/power1_cap", 140000000)
        self.aendere(f"{NOUVEAU}/hwmon/hwmon10/freq1_input", 980000000)
        gpu = self.gpu()
        self.assertEqual((gpu.watt, gpu.watt_grenze, gpu.takt), (33.0, 140.0, 980))

    def test_pwm_without_tachometer(self):
        self.entferne(f"{NOUVEAU}/hwmon/hwmon10/fan1_input")
        self.assertEqual(self.gpu().luefter_liste, [(None, 40)])

    def test_no_sensors_at_all(self):
        self.entferne(f"{NOUVEAU}/hwmon")
        gpu = self.gpu()
        self.takt(gpu, langsam=True)
        self.assertEqual((gpu.temp, gpu.luefter_liste, gpu.hinweis, gpu.heiss), (None, [], "nouveau", 90))

    def test_driver_reloaded_with_another_number(self):
        gpu = self.gpu()
        for name, wert in (("name", "nouveau"), ("temp1_input", 51000)):
            self.aendere(f"{NOUVEAU}/hwmon/hwmon11/{name}", wert)
        self.entferne(f"{NOUVEAU}/hwmon/hwmon10")
        self.takt(gpu)
        self.assertIsNone(gpu.temp)
        self.takt(gpu, 60.0)
        self.assertEqual(gpu.temp, 51.0)


class Arm(Basis):
    MASCHINE = "arm_sbc"

    def test_expected_values(self):
        self.vergleiche([self.gpu()])

    def test_temperature_of_the_gpu_zone(self):
        for nummer, art, wert in ((10, "npu-thermal", 40000), (11, "gpu-thermal", 47300)):
            self.aendere(f"sys/class/thermal/thermal_zone{nummer}/type", art)
            self.aendere(f"sys/class/thermal/thermal_zone{nummer}/temp", wert)
        self.assertEqual(self.gpu().temp, 47.3)

    def test_clock_follows_devfreq(self):
        gpu = self.gpu()
        self.aendere(f"{MALI}/devfreq/fb000000.gpu/cur_freq", 850000000)
        self.takt(gpu)
        self.assertEqual(gpu.takt, 850)

    def test_without_devfreq(self):
        self.entferne("sys/class/devfreq")
        gpu = self.gpu()
        self.assertEqual((gpu.takt, gpu.takt_max), (None, None))

    def test_load_only_from_fresh_fdinfo(self):
        gpu = self.gpu()
        gpu.fdinfo_setzen({520: (12.0, 4096, "G")}, 12, None, None, 4096)
        self.takt(gpu)
        self.assertEqual((gpu.auslastung, gpu.vram), (12, 4096))
        self.takt(gpu, 10.0)
        self.assertIsNone(gpu.auslastung)


class Virtuell(Basis):
    MASCHINE = "vm_bare"

    def test_expected_values(self):
        self.vergleiche([self.gpu()])

    def test_other_hypervisors(self):
        ort = "sys/devices/pci0000:00/0000:00:01.0"
        for treiber, ids, art in (("vmwgfx", "15AD:0405", "virtual"), ("qxl", "1B36:0100", "virtual"),
                                  ("vboxvideo", "80EE:BEEF", "virtual"), ("", "1234:1111", "virtual")):
            self.aendere(f"{ort}/uevent", (f"DRIVER={treiber}\n" if treiber else "")
                         + f"PCI_CLASS=30000\nPCI_ID={ids}\nPCI_SLOT_NAME=0000:00:01.0")
            if not treiber:
                self.entferne(f"{ort}/driver")
            self.assertEqual([k.art for k in self.karten()], [art], treiber or ids)


class Texte(Basis):
    MASCHINE = "nvidia_no_lib"

    def test_missing_library(self):
        gpu = self.gpu()
        self.vergleiche([gpu])
        self.assertEqual(type(gpu).__name__, "GenericDrmGpu")

    def test_every_code_has_an_english_and_a_german_text(self):
        from cpuinfo import i18n
        from cpuinfo.gpu import amd, basis, nvidia
        from cpuinfo.lang.de import core, gpu as katalog
        texte = set(core.TEXTE) | set(core.GLEICH) | set(katalog.TEXTE) | set(katalog.GLEICH)
        self.assertLessEqual({code for _, code in nvidia.DROSSEL} | {code for _, code in amd.DROSSEL},
                             set(basis.DROSSEL_TEXTE))
        for text in list(basis.HINWEISE.values()) + list(basis.DROSSEL_TEXTE.values()):
            self.assertTrue(text)
            self.assertIn(text, texte)
            self.assertIsInstance(i18n.uebersetze(text), str)


if __name__ == "__main__":
    unittest.main()
