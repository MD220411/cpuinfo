"""cooling/treiber.py: one case per row of the driver table, lookup by driver link, what the device itself tells."""

from __future__ import annotations

import re
import sys
import unittest

from . import fake

from cpuinfo import hwmon
from cpuinfo.cooling import treiber

NAME = re.compile(r"[^-* \t\n]+")
KRAKEN = ("kurve_geraet", 1, 2, True, None, "untested")
PLATINE = ("auto_restore", 1, 2, True, None, "untested")
NUR_SEHEN = ("readonly", None, None, False, None, "monitor")
HUB = ("manual_only", None, None, True, None, "untested")

# (driver link, hwmon name): (art, enable manual, enable auto, controllable, watchdog, tested)
FAELLE = {
    ("nzxt_kraken3", "kraken2023"): KRAKEN[:-1] + ("verified",),
    ("nzxt_kraken3", "kraken2023elite"): KRAKEN,
    ("nzxt_kraken3", "kraken2024elite"): KRAKEN,
    ("nzxt_kraken3", "z53"): KRAKEN,
    ("nzxt_kraken3", "x53"): KRAKEN,
    ("nzxt-kraken2", "kraken2"): NUR_SEHEN,
    ("gigabyte_waterforce", "waterforce"): NUR_SEHEN,
    ("corsair-psu", "corsairpsu"): NUR_SEHEN,
    ("asus-ec-sensors", "asusec"): NUR_SEHEN,
    ("asus_wmi_sensors", "asus_wmi_sensors"): NUR_SEHEN,
    ("gigabyte-wmi", "gigabyte_wmi"): NUR_SEHEN,
    ("aquacomputer_d5next", "aquastreamxt"): NUR_SEHEN,
    ("aquacomputer_d5next", "farbwerk360"): NUR_SEHEN,
    ("asus_rog_ryujin", "rog_ryujin"): PLATINE,
    ("nzxt-smart2", "nzxtsmart2"): HUB,
    ("corsair-cpro", "corsaircpro"): HUB,
    ("aquacomputer_d5next", "d5next"): HUB,
    ("aquacomputer_d5next", "octo"): HUB,
    ("aquacomputer_d5next", "quadro"): HUB,
    ("aquacomputer_d5next", "aquaero"): HUB[:3] + (False,) + HUB[4:],
    ("arctic_fan", "arctic_fan"): HUB,
    ("nct6775-i2c", "nct6798"): NUR_SEHEN,
    ("nct6775", "nct6798"): ("auto_restore", 1, 5, True, None, "untested"),
    ("nct6775", "nct6106"): ("auto_restore", 1, 5, True, None, "untested"),
    ("nct6687", "nct6687"): PLATINE[:4] + ("nct6687d", "untested"),
    ("nct6687", "nct6686"): PLATINE[:4] + ("nct6687d", "untested"),
    ("nct6687", "nct6683"): PLATINE[:4] + ("nct6687d", "untested"),
    ("nct6683", "nct6687"): PLATINE,
    ("nct6683", "nct6686"): PLATINE,
    ("nct6683", "nct6683"): PLATINE,
    ("it87", "it8689"): PLATINE,
    ("f71882fg", "f71869a"): PLATINE,
    ("f71882fg", "f81866a"): PLATINE,
    ("f71882fg", "f8000"): PLATINE,
    ("pwm-fan", "pwmfan"): HUB,
    ("dell_smm_hwmon", "dell_smm"): ("auto_restore", 1, 2, False, None, "untested"),
    ("thinkpad_hwmon", "thinkpad"): ("auto_restore", 1, 2, False, "thinkpad", "untested"),
    ("cros-ec-hwmon", "cros_ec"): ("auto_restore", 1, 2, False, None, "untested"),
}
UNBEKANNTE = (("asus-nb-wmi", "asus"), ("hp-wmi", "hp"), ("oxp-platform", "oxpec"), ("gpd_fan", "gpd_fan"),
              ("legion", "legion_hwmon"), ("surface_fan", "surface_fan"), ("nct7802", "nct7802"),
              (None, "nct6798"), (None, "it8689"), ("something", "it8689"), (None, "x"))


class Tabelle(unittest.TestCase):
    def test_every_row(self):
        benutzt = set()
        for (verweis, name), erwartet in FAELLE.items():
            with self.subTest(treiber=verweis, name=name):
                zeile = treiber.nach_name(verweis, name)
                self.assertEqual((zeile.art, zeile.enable_manuell, zeile.enable_auto, zeile.regelbar, zeile.wachhund,
                                  zeile.erprobt), erwartet)
                benutzt.add(id(zeile))
        for verweise, namen, zeile in treiber.TABELLE:
            self.assertIn(id(zeile), benutzt, f"no case for {verweise} {namen}")

    def test_only_the_reference_machine_is_verified(self):
        self.assertEqual([namen for _, namen, zeile in treiber.TABELLE if zeile.erprobt == "verified"],
                         [("kraken2023",)])

    def test_unknown_drivers_need_force(self):
        for verweis, name in UNBEKANNTE:
            zeile = treiber.nach_name(verweis, name)
            self.assertIs(zeile, treiber.UNBEKANNT, (verweis, name))
        self.assertEqual((zeile.regelbar, zeile.enable_auto, zeile.erprobt), (False, None, "untested"))

    def test_driver_link_decides_between_two_drivers_of_one_name(self):
        """Mainline nct6683 has no watchdog. An unreadable link must not make us believe in one."""
        for name in ("nct6683", "nct6686", "nct6687"):
            self.assertEqual(treiber.nach_name("nct6687", name).wachhund, "nct6687d")
            for verweis in ("nct6683", None, "something"):
                self.assertIsNone(treiber.nach_name(verweis, name).wachhund, (verweis, name))
                self.assertEqual(treiber.nach_name(verweis, name).enable_auto, 2)

    def test_names_are_legal_hwmon_names(self):
        for _, namen, _ in treiber.TABELLE:
            for name in namen:
                self.assertRegex(name.rstrip("*") if name.endswith("*") else name, rf"\A{NAME.pattern}\Z")
        for _, namen, anfaenge in hwmon.KLASSEN:
            for name in namen + anfaenge:
                self.assertRegex(name, rf"\A{NAME.pattern}\Z")

    def test_every_device_of_the_table_is_shown_as_cooling_device(self):
        from cpuinfo.cooling import modell
        for (_, name) in FAELLE:
            klasse = hwmon.klasse_nach_name(name)
            if klasse is not None:      # f81*: by its fans on the platform bus, see hwmon._klasse()
                self.assertIn(klasse, modell.KLASSEN, name)

    def test_values_that_must_never_be_written(self):
        """Only 1, 2 and 5 are ever written to an enable file, and nothing at all where it is no mode switch."""
        for _, namen, zeile in treiber.TABELLE:
            self.assertIn((zeile.enable_manuell, zeile.enable_auto), ((None, None), (1, 2), (1, 5)), namen)
            self.assertIn(zeile.art, ("kurve_geraet", "auto_restore", "manual_only", "readonly"))
            self.assertEqual(zeile.enable_manuell is None, zeile.art in ("manual_only", "readonly"), namen)
            for code in zeile.hinweise:
                self.assertTrue(treiber.hinweis_text(code), code)
        self.assertEqual(treiber.hinweis_text("no such code"), "")

    def test_specifics(self):
        zeile = treiber.nach_name
        for name in ("d5next", "octo", "quadro", "aquaero"):
            z = zeile(None, name)
            self.assertEqual((z.periode, z.min_schritt, z.pwm_einzeln, z.hinweise[0]), (10.0, 5, True, "device_config"))
        arctic = zeile(None, "arctic_fan")
        self.assertEqual((arctic.freigabe_pwm, arctic.pwm_echt, arctic.alle_kanaele), (102, False, True))
        self.assertEqual(zeile(None, "nzxtsmart2").voraussetzung, "fan_detected")
        self.assertEqual(zeile(None, "corsaircpro").hinweise, ("hub_mode",))
        self.assertEqual((zeile(None, "thinkpad").periode, zeile(None, "dell_smm").periode), (5.0, 5.0))

    def test_steps_round_up(self):
        dell, thinkpad = treiber.nach_name(None, "dell_smm"), treiber.nach_name(None, "thinkpad")
        self.assertEqual([treiber.roh(dell, p) for p in (0, 20, 50, 51, 100)], [0, 128, 128, 255, 255])
        self.assertEqual([treiber.roh(thinkpad, p) for p in (0, 1, 20, 50, 86, 100)], [0, 36, 72, 145, 255, 255])
        self.assertEqual([treiber.roh(treiber.UNBEKANNT, p) for p in (0, 20, 50, 100, 130)], [0, 51, 128, 255, 255])
        # what thinkpad_acpi makes of the raw value (>> 5) is the level the step stands for
        self.assertEqual([wert >> 5 for wert in treiber.THINKPAD_STUFEN], list(range(8)))

    def test_display_names(self):
        from cpuinfo import i18n
        self.addCleanup(i18n.setze_sprache, i18n.SPRACHE)
        for sprache, erwartet in (("en", "Motherboard (NCT6798)"), ("de", "Hauptplatine (NCT6798)")):
            i18n.setze_sprache(sprache)
            self.assertEqual(treiber.anzeigename(treiber.nach_name("nct6775", "nct6798"), "nct6798"), erwartet)
            self.assertEqual(treiber.anzeigename(treiber.nach_name(None, "octo"), "octo"), "Aquacomputer Octo")
            self.assertEqual(treiber.anzeigename(treiber.UNBEKANNT, "legion_hwmon"), "legion_hwmon")


@unittest.skipUnless(sys.platform.startswith("linux"), "the package runs on Linux only")
class AmGeraet(fake.Maschine):
    """zeile(chip): what cannot be read from the name."""
    MASCHINE = "laptop_dell"

    def zeile(self):
        (chip,) = [c for c in hwmon.scan(neu=True) if c.fans or c.pwms]
        return treiber.zeile(chip)

    def kuehlgeraet(self, nummer, art, hoechste):
        ordner = f"sys/devices/virtual/thermal/cooling_device{nummer}"
        self.aendere(f"{ordner}/type", art)
        self.aendere(f"{ordner}/max_state", hoechste)
        self.verknuepfe(f"sys/class/thermal/cooling_device{nummer}",
                        f"../../devices/virtual/thermal/cooling_device{nummer}")

    def test_dell_steps(self):
        self.assertEqual(self.zeile().stufen, (0, 128, 255))
        self.kuehlgeraet(20, "Processor", 10)
        self.kuehlgeraet(21, "dell-smm-fan1", 3)
        self.assertEqual(self.zeile().stufen, (0, 85, 170, 255))

    def test_dell_with_one_switch_per_fan(self):
        self.assertEqual((self.zeile().global_enable, self.zeile().enable_lesbar), (True, False))
        for nr in (1, 2, 3):
            self.entferne(f"sys/class/hwmon/hwmon20/pwm{nr}_enable")
            self.aendere(f"sys/class/hwmon/hwmon20/pwm{nr}_enable", 2)
        self.assertEqual((self.zeile().global_enable, self.zeile().enable_lesbar), (False, True))

    def test_pwm_fan(self):
        import os
        self.aendere("sys/class/hwmon/hwmon20/name", "pwmfan")
        self.assertEqual((self.zeile().regelbar, self.zeile().hinweise), (True, ()))
        self.kuehlgeraet(20, "pwm-fan", 4)
        self.assertEqual((self.zeile().regelbar, self.zeile().hinweise), (False, ("kernel_thermal",)))
        os.unlink(self.pfad("sys/class/thermal/cooling_device20"))
        self.assertTrue(self.zeile().regelbar)
        self.aendere("sys/devices/platform/dell_smm_hwmon/of_node/cooling-levels", "x")
        self.assertFalse(self.zeile().regelbar)

    def test_file_mode_decides(self):
        import os
        self.aendere("sys/class/hwmon/hwmon20/name", "nct6687")
        self.assertEqual(self.zeile().art, "auto_restore")
        for nr in (1, 2, 3):
            os.chmod(self.pfad(f"sys/class/hwmon/hwmon20/pwm{nr}"), 0o444)
        self.assertEqual((self.zeile().art, self.zeile().regelbar, self.zeile().erprobt), ("readonly", False, "monitor"))


if __name__ == "__main__":
    unittest.main()
