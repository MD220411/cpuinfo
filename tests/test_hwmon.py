"""hwmon.py: one scan, classification, stable ids that survive unplugging and renumbering."""

from __future__ import annotations

import os
import re
import sys
import unittest
import zlib

from . import fake


def crc(text: str) -> str:
    return f"{zlib.crc32(text.encode()) & 0xFFFFFFFF:08x}"


USB = "/sys/devices/pci0000:00/0000:00:14.0/usb1"
# name -> (klasse, bus, id, treiber)   for the chips of _mini/chips that exist once
ERWARTET = {
    "coretemp": ("cpu", "platform", "coretemp@coretemp.0", "coretemp"),
    "k10temp": ("cpu", "pci", "k10temp@0000:00:18.3", "k10temp"),
    "amdgpu": ("gpu", "pci", "amdgpu@0000:03:00.0", "amdgpu"),
    "somegpu": ("gpu", "pci", "somegpu@0000:00:02.0", "somegpu"),
    "kraken2023": ("aio", "usb", "kraken2023@usb-1e71:300e#" + crc("0123456789ABCDEF"), "nzxt_kraken3"),
    "corsaircpro": ("hub", "usb", "corsaircpro@usb-1b1c:0c10@1-5.2", "corsair-cpro"),
    "mysterycooler": ("aio", "usb", "mysterycooler@usb-abcd:0001@1-8", "hid-generic"),
    "corsairpsu": ("psu", "usb", "corsairpsu@usb-1b1c:1c0b@1-9", "corsair-psu"),
    "nct6798": ("board", "platform", "nct6798@nct6775.656", "nct6775"),
    "emc2305": ("fanctl", "i2c", "emc2305@0-002e", "emc2305"),
    "foofan": ("board", "platform", "foofan@foofan.0", "foofan"),
    "nvme": ("drive", "nvme", "nvme@nvme0", None),
    "spd5118": ("ram", "i2c", "spd5118@0-0050", "spd5118"),
    "iwlwifi_1": ("net", "pci", "iwlwifi_1@0000:00:14.3", "iwlwifi"),
    "BAT0": ("battery", "acpi", "BAT0@BAT0", None),
    "virtualthing": ("other", "virtual", "virtualthing@virtual", None),
    "r8169_0_400:00": ("net", "pci", "r8169_0_400:00@0000:04:00.0", "RTL8125B"),
    "drivetemp": ("drive", "scsi", "drivetemp@0:0:0:0", "sd"),
    "acpitz": ("board", "virtual", "acpitz@thermal_zone30", None),
}
OCTO_A, OCTO_B = "octo@usb-0c70:f011#" + crc("03577-52143"), "octo@usb-0c70:f011#" + crc("03577-52144")


@unittest.skipUnless(sys.platform.startswith("linux"), "the package runs on Linux only")
class Chips(fake.Maschine):
    MASCHINE = "_mini/chips"

    def chips(self) -> dict:
        from cpuinfo import hwmon
        return {chip.id: chip for chip in hwmon.scan()}

    def test_classification_bus_id_driver(self):
        from cpuinfo import hwmon
        nach_name = {}
        for chip in hwmon.scan():
            nach_name.setdefault(chip.name, []).append(chip)
        self.assertEqual(sorted(nach_name), sorted(list(ERWARTET) + ["octo"]))
        for name, (klasse, bus, kennung, treiber) in ERWARTET.items():
            with self.subTest(chip=name):
                (chip,) = nach_name[name]
                self.assertEqual((chip.klasse, chip.bus, chip.id, chip.treiber), (klasse, bus, kennung, treiber))
        self.assertEqual(sorted(c.id for c in nach_name["octo"]), sorted([OCTO_A, OCTO_B]))
        self.assertTrue(all(c.klasse == "hub" and c.bus == "usb" for c in nach_name["octo"]))
        for chip in hwmon.scan():
            self.assertIn(chip.klasse, hwmon.ALLE_KLASSEN)
        self.assertEqual(len({c.id for c in hwmon.scan()}), len(hwmon.scan()), "ids are unique")
        self.assertEqual([int(os.path.basename(c.pfad)[5:]) for c in hwmon.scan()],
                         sorted(int(os.path.basename(c.pfad)[5:]) for c in hwmon.scan()), "hwmon order")

    def test_identity_fields(self):
        chips = self.chips()
        kraken = chips[ERWARTET["kraken2023"][2]]
        self.assertEqual(kraken.usb, (0x1E71, 0x300E))
        self.assertEqual(kraken.ort, crc("0123456789ABCDEF"))
        self.assertEqual(kraken.pci, "0000:00:14.0", "the controller the device hangs on")
        self.assertEqual(kraken.geraet, f"{USB}/1-5/1-5:1.0/0003:1E71:300E.0014")
        self.assertEqual(kraken.pfad, self.wurzel + kraken.geraet + "/hwmon/hwmon20",
                         "the path leads through the device, not through /sys/class")
        self.assertNotIn("0123456789ABCDEF", kraken.id, "the serial number itself stays out of ids")
        cpro = chips[ERWARTET["corsaircpro"][2]]
        self.assertEqual((cpro.usb, cpro.ort), ((0x1B1C, 0x0C10), "@1-5.2"))
        octo = chips[OCTO_A]
        self.assertEqual(octo.ort, crc("03577-52143"), "without HID_UNIQ the usb serial attribute counts")
        nvme = chips["nvme@nvme0"]
        self.assertEqual((nvme.usb, nvme.ort, nvme.pci), (None, None, "0000:02:00.0"))
        ohne = chips["virtualthing@virtual"]
        self.assertEqual((ohne.usb, ohne.pci, ohne.treiber, ohne.geraet),
                         (None, None, None, "/sys/devices/virtual/hwmon/hwmon34"))
        self.assertEqual(chips["coretemp@coretemp.0"].pci, None)

    def test_channels(self):
        chips = self.chips()
        gpu = chips["amdgpu@0000:03:00.0"]
        self.assertEqual(gpu.temps, [(1, "edge", f"{gpu.pfad}/temp1_input")])
        self.assertEqual(gpu.fans, [(1, None, f"{gpu.pfad}/fan1_input")])
        self.assertEqual(gpu.pwms, [1])
        self.assertEqual(gpu.extra["power"], [(1, None, f"{gpu.pfad}/power1_average")])
        self.assertEqual(gpu.extra["in"], [(0, "vddgfx", f"{gpu.pfad}/in0_input")])
        self.assertEqual(gpu.extra["freq"], [(1, "sclk", f"{gpu.pfad}/freq1_input")])
        self.assertEqual(gpu.extra["energy"], [])
        self.assertEqual(chips["somegpu@0000:00:02.0"].extra["energy"][0][0], 1)
        kraken = chips[ERWARTET["kraken2023"][2]]
        self.assertEqual([(n, label) for n, label, _ in kraken.fans], [(1, "Pump speed"), (2, "Fan speed")])
        self.assertEqual(kraken.temps[0][:2], (1, "Coolant temp"))
        self.assertEqual(kraken.pwms, [1, 2])
        self.assertEqual(sorted(kraken.extra), ["energy", "freq", "in", "power"])
        nvme = chips["nvme@nvme0"]
        self.assertEqual([(n, label) for n, label, _ in nvme.temps], [(1, "Composite"), (2, "Sensor 1")])
        self.assertEqual(chips["foofan@foofan.0"].pwms, [1])
        self.assertEqual(chips["foofan@foofan.0"].fans, [])
        for chip in chips.values():
            for _, _, pfad in chip.temps + chip.fans:
                self.assertTrue(os.path.isfile(pfad), pfad)

    def test_cache(self):
        from cpuinfo import hwmon
        erste = hwmon.scan()
        self.assertIs(hwmon.scan(), erste)
        self.assertIsNot(hwmon.scan(neu=True), erste)
        self.assertEqual([c.id for c in hwmon.scan()], [c.id for c in erste])

    def test_two_identical_hubs_one_unplugged(self):
        from cpuinfo import hwmon
        vorher = self.chips()
        a, b = vorher[OCTO_A], vorher[OCTO_B]
        self.assertEqual((a.name, a.usb), (b.name, b.usb))
        self.assertNotEqual(a.ort, b.ort)
        self.entferne("sys/class/hwmon/hwmon22")
        self.entferne(f"{USB}/1-6")
        nachher = self.chips()                      # the changed listing alone triggers the new scan
        self.assertNotIn(OCTO_A, nachher)
        self.assertEqual(nachher[OCTO_B].pfad, b.pfad)
        self.assertEqual(set(vorher) - set(nachher), {OCTO_A}, "every other chip keeps its id")
        self.assertIsNone(hwmon.finde(OCTO_A))
        self.assertTrue(hwmon.pruefe(nachher[OCTO_B]))
        self.assertFalse(hwmon.pruefe(a))

    def test_renumbered_after_replug(self):
        """Hub B comes back as hwmon22, the number hub A had: found again under its id, the old path is stale."""
        from cpuinfo import hwmon
        b = self.chips()[OCTO_B]
        self.entferne("sys/class/hwmon/hwmon22")
        self.entferne(f"{USB}/1-6")
        self.entferne("sys/class/hwmon/hwmon23")
        os.rename(b.pfad, os.path.dirname(b.pfad) + "/hwmon22")
        self.verknuepfe("sys/class/hwmon/hwmon22", "../../devices" + b.geraet[len("/sys/devices"):] + "/hwmon/hwmon22")
        self.assertFalse(hwmon.pruefe(b))
        neu = hwmon.finde(OCTO_B)
        self.assertIsNotNone(neu)
        self.assertTrue(neu.pfad.endswith("/1-7/1-7:1.0/0003:0C70:F011.0017/hwmon/hwmon22"), neu.pfad)
        self.assertEqual(neu.geraet, b.geraet)
        self.assertTrue(hwmon.pruefe(neu))
        self.assertIsNone(hwmon.finde(OCTO_A))

    def test_recycled_number_with_unchanged_listing(self):
        """Same hwmon numbers, but another chip sits behind one of them: pruefe() notices, finde() re-scans."""
        from cpuinfo import hwmon
        alt = self.chips()["nct6798@nct6775.656"]
        self.assertTrue(hwmon.pruefe(alt))
        self.aendere("sys/devices/platform/nct6775.656/hwmon/hwmon24/name", "nct6799")
        self.assertFalse(hwmon.pruefe(alt))
        self.assertIsNone(hwmon.finde("nct6798@nct6775.656"))
        self.assertIsNotNone(hwmon.finde("nct6799@nct6775.656"))

    def test_variant_unplugged(self):
        wurzel = fake.baue(self.MASCHINE, variante="unplugged")
        self.addCleanup(fake.loesche, wurzel)
        from cpuinfo import hwmon, paths
        vorher = set(self.chips())
        paths.setze_wurzel(wurzel)
        self.assertEqual(vorher - set(self.chips()), {OCTO_A})
        self.assertTrue(hwmon.finde(OCTO_B).pfad.endswith("hwmon23"), "the remaining hub is not renumbered")

    def test_no_hwmon_at_all(self):
        from cpuinfo import hwmon
        self.entferne("sys/class/hwmon")
        self.assertEqual(hwmon.scan(), [])
        self.assertIsNone(hwmon.finde("coretemp@coretemp.0"))

    def test_broken_entries_are_skipped(self):
        from cpuinfo import hwmon
        self.verknuepfe("sys/class/hwmon/hwmon38", "../../devices/nowhere/hwmon/hwmon38")      # dangling
        os.makedirs(self.pfad("sys/class/hwmon/hwmon39"))                                      # no name file
        self.aendere("sys/class/hwmon/README", "not a chip")
        self.assertEqual(len(hwmon.scan()), len(ERWARTET) + 2)

    def test_same_id_twice_is_told_apart(self):
        """Two chips without any address (or two chips of one device) still get different ids."""
        from cpuinfo import hwmon
        self.aendere("sys/devices/virtual/hwmon/hwmon39/name", "virtualthing")
        self.verknuepfe("sys/class/hwmon/hwmon39", "../../devices/virtual/hwmon/hwmon39")
        ids = [c.id for c in hwmon.scan() if c.name == "virtualthing"]
        self.assertEqual(ids, ["virtualthing@virtual", "virtualthing@virtual~2"])


class Tabelle(unittest.TestCase):
    def test_table_names_are_legal_hwmon_names(self):
        from cpuinfo import hwmon
        for klasse, namen, anfaenge in hwmon.KLASSEN:
            self.assertIn(klasse, hwmon.ALLE_KLASSEN)
            for name in tuple(namen) + tuple(anfaenge):
                self.assertTrue(re.fullmatch(r"[^-* \t\n]+", name), f"{klasse}: {name!r}")
        alle = [name for _, namen, _ in hwmon.KLASSEN for name in namen]
        self.assertEqual(len(alle), len(set(alle)), "no name in two classes")

    def test_class_by_name(self):
        from cpuinfo import hwmon
        faelle = {"coretemp": "cpu", "zenpower": "cpu", "cpu_thermal": "cpu", "amdgpu": "gpu", "xe": "gpu",
                  "nvme": "drive", "kraken2023": "aio", "d5next": "aio", "x53": "aio", "octo": "hub",
                  "farbwerk360": "hub", "highflownext": "hub", "corsairpsu": "psu", "nct6687": "board",
                  "nct6798": "board", "nct7802": "board", "it8689": "board", "f71882fg": "board", "w83627ehf": "board",
                  "sch5627": "board", "thinkpad": "board", "dell_smm": "board", "pwmfan": "board", "acpitz": "board",
                  "spd5118": "ram", "jc42": "ram", "iwlwifi_1": "net", "mt7921_phy0": "net", "BAT1": "battery",
                  "adt7475": None, "something": None, "": None}
        for name, klasse in faelle.items():
            self.assertEqual(hwmon.klasse_nach_name(name), klasse, name)


@unittest.skipUnless(sys.platform.startswith("linux"), "the package runs on Linux only")
class Referenzmaschine(fake.Maschine):
    MASCHINE = "intel_nvidia_kraken"
    NUR = ("base", "cpu", "gpu", "cooling", "system")

    def test_chips_of_the_reference_machine(self):
        from cpuinfo import hwmon
        chips = {c.name: c for c in hwmon.scan()}
        self.assertEqual({name: c.klasse for name, c in chips.items()},
                         {"coretemp": "cpu", "kraken2023": "aio", "nct6687": "board", "acpitz": "board",
                          "drivetemp": "drive"})
        self.assertEqual(chips["nct6687"].treiber, "nct6683", "the mainline driver, not the out-of-tree nct6687d")
        self.assertEqual(chips["nct6687"].id, "nct6687@nct6683.2592")
        self.assertRegex(chips["kraken2023"].id, r"^kraken2023@usb-1e71:300e#[0-9a-f]{8}$")
        self.assertEqual(chips["kraken2023"].treiber, "nzxt_kraken3")
        self.assertEqual(chips["coretemp"].id, "coretemp@coretemp.0")
        self.assertEqual(chips["drivetemp"].bus, "scsi")
        self.assertEqual(len(chips["coretemp"].temps), 13, "package and twelve cores")
        self.assertEqual(chips["kraken2023"].pwms, [1, 2])
        for chip in chips.values():
            self.assertTrue(hwmon.pruefe(chip))
            self.assertIs(hwmon.finde(chip.id), chip)


@unittest.skipUnless(sys.platform.startswith("linux"), "the package runs on Linux only")
class JedeMaschine(unittest.TestCase):
    """Every chip of every fixture machine gets a class and a unique id."""

    def test_all_fixtures(self):
        from cpuinfo import hwmon, paths
        vorher = paths.ROOT
        self.addCleanup(paths.setze_wurzel, vorher)
        for name in sorted(os.listdir(fake.FIXTURES)):
            ordner = os.path.join(fake.FIXTURES, name)
            maschinen = [name] if name != "_mini" else [f"_mini/{n}" for n in sorted(os.listdir(ordner))]
            for maschine in maschinen:
                if not fake.manifeste(maschine):
                    continue
                with self.subTest(maschine=maschine):
                    wurzel = fake.baue(maschine)
                    try:
                        paths.setze_wurzel(wurzel)
                        chips = hwmon.scan()
                        self.assertEqual(len({c.id for c in chips}), len(chips))
                        for chip in chips:
                            self.assertIn(chip.klasse, hwmon.ALLE_KLASSEN)
                            self.assertRegex(chip.id, r"^[^@]+@.+$")
                            self.assertTrue(hwmon.pruefe(chip))
                    finally:
                        paths.setze_wurzel(vorher)
                        fake.loesche(wurzel)


if __name__ == "__main__":
    unittest.main()
