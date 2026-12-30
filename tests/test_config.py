"""config.py: version 2 settings, migration of version 1, the legacy shim, locking, damaged and newer files."""

from __future__ import annotations

import glob
import json
import os
import shutil
import stat
import subprocess
import sys
import time
import unittest
import zlib
from unittest import mock

from . import REPO, fake


def crc(text: str) -> str:
    return f"{zlib.crc32(text.encode()) & 0xFFFFFFFF:08x}"


KRAKEN_REFERENZ = "kraken2023@usb-1e71:300e#" + crc("SERIAL0001")
KRAKEN_MINI = "kraken2023@usb-1e71:300e#" + crc("0123456789ABCDEF")
OCTO_A, OCTO_B = "octo@usb-0c70:f011#" + crc("03577-52143"), "octo@usb-0c70:f011#" + crc("03577-52144")
MASCHINEN = ("intel_nvidia_kraken", "amd_radeon_corsair", "laptop_igpu_dgpu", "server_multi_gpu", "arm_sbc",
             "vm_bare", "_mini/chips")


class Basis(fake.Maschine):
    """Helpers around the settings files of the fixture's private home."""

    def setUp(self):
        super().setUp()
        from cpuinfo import config, paths
        self.config, self.paths = config, paths

    def schreibe_v1(self, inhalt=None):
        """Places a version 1 file: the original one, or the given dict."""
        ziel = self.paths.config_alt()
        os.makedirs(os.path.dirname(ziel), exist_ok=True)
        if inhalt is None:
            shutil.copyfile(os.path.join(REPO, "tests", "version1", "cpuinfo.json"), ziel)
        else:
            with open(ziel, "w", encoding="utf-8") as datei:
                json.dump(inhalt, datei, ensure_ascii=False)
        with open(ziel, "rb") as datei:
            return datei.read()

    def schreibe_v2(self, inhalt):
        ziel = self.paths.config_datei()
        os.makedirs(os.path.dirname(ziel), exist_ok=True)
        with open(ziel, "w", encoding="utf-8") as datei:
            if isinstance(inhalt, str):
                datei.write(inhalt)
            else:
                json.dump(inhalt, datei, ensure_ascii=False)

    def lies_v2(self):
        with open(self.paths.config_datei(), encoding="utf-8") as datei:
            return json.load(datei)

    def alte_unit(self):
        ziel = os.path.join(self.paths.systemd_nutzer_dir(), "cpuinfo.service")
        os.makedirs(os.path.dirname(ziel), exist_ok=True)
        shutil.copyfile(os.path.join(REPO, "tests", "version1", "cpuinfo.service"), ziel)

    def alte_regel(self):
        ziel = os.path.join(self.paths.ETC, "udev", "rules.d", "72-cpuinfo-kraken.rules")
        os.makedirs(os.path.dirname(ziel), exist_ok=True)
        with open(ziel, "w", encoding="utf-8") as datei:
            datei.write("# legacy rule\n")

    def geraete(self, cfg=None):
        return (cfg if cfg is not None else self.config.laden())["cooling"]["devices"]


# ---------------------------------------------------------------- migration

class MigrationReferenz(Basis):
    MASCHINE = "intel_nvidia_kraken"

    def test_original_file(self):
        vorher = self.schreibe_v1()
        cfg = self.config.laden()
        self.assertEqual(cfg.herkunft, "v1")
        self.assertEqual(list(self.geraete(cfg)), [KRAKEN_REFERENZ])
        geraet = self.geraete(cfg)[KRAKEN_REFERENZ]
        self.assertEqual(geraet["channels"]["pump"], {"mode": "preset", "preset": "cool", "source": "liquid"})
        self.assertEqual(geraet["channels"]["fan"], {"mode": "preset", "preset": "cool", "source": "liquid"})
        self.assertEqual(geraet["lcd"], {"mode": "cpu", "image": None, "brightness": 80, "rotation": 90})
        self.assertEqual(sorted(self.config.verwaltet(cfg)), [(KRAKEN_REFERENZ, "fan"), (KRAKEN_REFERENZ, "pump")])
        self.assertTrue(self.config.dienst_noetig(cfg))
        self.assertEqual(cfg["version"], 2)
        self.assertEqual(cfg["ui"]["sort"], "cpu")
        # migrated in memory only; the first save writes the new file and leaves the old one alone
        self.assertFalse(os.path.exists(self.paths.config_datei()))
        self.assertEqual(self.config.marke(), (0, 0))
        self.config.speichern(cfg)
        self.assertEqual(cfg.herkunft, "v2")
        self.assertEqual(self.lies_v2()["cooling"]["devices"][KRAKEN_REFERENZ]["lcd"]["rotation"], 90)
        with open(self.paths.config_alt(), "rb") as datei:
            self.assertEqual(datei.read(), vorher)
        self.assertEqual(stat.S_IMODE(os.stat(self.paths.config_datei()).st_mode), 0o600)
        self.assertNotEqual(self.config.marke(), (0, 0))
        self.assertEqual(self.config.laden().herkunft, "v2")

    def test_fixed_values_and_ui_keys(self):
        self.schreibe_v1({"pumpe": 45, "lüfter": "leise", "display": "bild", "bild": "/tmp/x.png", "helligkeit": 30,
                          "drehung": 270, "sortierung": "ram", "baum": True, "threads": True, "kernel": True,
                          "ordner": True, "spalten": ["pid", "cpu", "befehl"], "zeitstufe": 20})
        cfg = self.config.laden()
        geraet = self.geraete(cfg)[KRAKEN_REFERENZ]
        self.assertEqual(geraet["channels"]["pump"], {"mode": "fixed", "duty": 45, "source": "liquid"})
        self.assertEqual(geraet["channels"]["fan"], {"mode": "preset", "preset": "quiet", "source": "liquid"})
        self.assertEqual(geraet["lcd"], {"mode": "image", "image": "/tmp/x.png", "brightness": 30, "rotation": 270})
        ui = cfg["ui"]
        self.assertEqual((ui["sort"], ui["tree"], ui["threads"], ui["kernel_threads"], ui["full_path"],
                          ui["columns"], ui["timescale"]), ("ram", True, True, True, True, ["pid", "cpu", "befehl"], 20))

    def test_invalid_v1_values_become_v1_defaults(self):
        self.schreibe_v1({"pumpe": 5, "lüfter": "turbo", "display": "nix", "helligkeit": 900, "drehung": 45,
                          "sortierung": "gibtsnicht"})
        cfg = self.config.laden()
        geraet = self.geraete(cfg)[KRAKEN_REFERENZ]
        self.assertEqual(geraet["channels"]["pump"]["preset"], "normal")
        self.assertEqual(geraet["channels"]["fan"]["preset"], "normal")
        self.assertEqual(geraet["lcd"], {"mode": "cpu", "image": None, "brightness": 60, "rotation": 0})
        self.assertEqual(cfg["ui"]["sort"], "cpu")

    def test_no_file_but_legacy_unit(self):
        self.alte_unit()
        cfg = self.config.laden()
        self.assertEqual(cfg.herkunft, "legacy")
        geraet = self.geraete(cfg)[KRAKEN_REFERENZ]
        self.assertEqual(geraet["channels"]["pump"], {"mode": "preset", "preset": "normal", "source": "liquid"})
        self.assertEqual(geraet["channels"]["fan"], {"mode": "preset", "preset": "normal", "source": "liquid"})
        self.assertEqual(geraet["lcd"], {"mode": "cpu", "image": None, "brightness": 60, "rotation": 0})
        self.assertTrue(self.config.dienst_noetig(cfg))

    def test_no_file_but_legacy_udev_rule(self):
        self.alte_regel()
        cfg = self.config.laden()
        self.assertEqual(cfg.herkunft, "legacy")
        self.assertEqual(sorted(self.config.verwaltet(cfg)), [(KRAKEN_REFERENZ, "fan"), (KRAKEN_REFERENZ, "pump")])

    def test_a_new_unit_is_not_a_legacy_unit(self):
        ziel = os.path.join(self.paths.systemd_nutzer_dir(), "cpuinfo.service")
        os.makedirs(os.path.dirname(ziel), exist_ok=True)
        with open(ziel, "w", encoding="utf-8") as datei:
            datei.write("[Service]\nExecStart=/home/x/.local/bin/cpuinfo --service --supervised\n# --dienst\n")
        cfg = self.config.laden()
        self.assertEqual(cfg.herkunft, "new")
        self.assertEqual(self.geraete(cfg), {})

    def test_fresh_install_manages_nothing(self):
        cfg = self.config.laden()
        self.assertEqual(cfg.herkunft, "new")
        self.assertEqual(self.geraete(cfg), {})
        self.assertFalse(self.config.dienst_noetig(cfg))
        self.assertEqual(self.config.verwaltet(cfg), [])
        self.assertEqual(self.config.kanal(cfg, KRAKEN_REFERENZ, "pump"), {"mode": "auto"})
        self.assertEqual(self.config.geraet(cfg, KRAKEN_REFERENZ),
                         {"name": None, "force": False, "ignore_conflict": False, "monitor": False, "channels": {}})
        self.assertFalse(os.path.exists(self.paths.config_dir()), "loading creates nothing")

    def test_v2_file_wins_over_v1(self):
        self.schreibe_v1()
        self.alte_unit()
        self.schreibe_v2({"version": 2})
        cfg = self.config.laden()
        self.assertEqual(cfg.herkunft, "v2")
        self.assertEqual(self.geraete(cfg), {})


class MigrationOhneKraken(Basis):
    MASCHINE = "amd_radeon_corsair"

    def test_v1_file_without_kraken_and_without_unit(self):
        self.schreibe_v1({"pumpe": "kühl", "lüfter": 70, "display": "wasser", "sortierung": "ram", "baum": True})
        cfg = self.config.laden()
        self.assertEqual(cfg.herkunft, "v1")
        self.assertEqual(self.geraete(cfg), {})
        self.assertFalse(self.config.dienst_noetig(cfg))
        self.assertEqual((cfg["ui"]["sort"], cfg["ui"]["tree"]), ("ram", True))
        self.config.speichern(cfg)
        self.assertEqual(self.lies_v2()["cooling"]["devices"], {})

    def test_original_file_without_kraken(self):
        self.schreibe_v1()
        self.assertEqual(self.geraete(), {})

    def test_legacy_unit_with_unplugged_kraken(self):
        self.schreibe_v1()
        self.alte_unit()
        cfg = self.config.laden()
        self.assertEqual(list(self.geraete(cfg)), ["kraken2023@usb-1e71:300e"])
        self.assertEqual(self.geraete(cfg)["kraken2023@usb-1e71:300e"]["channels"]["pump"]["preset"], "cool")

    def test_nothing_at_all(self):
        cfg = self.config.laden()
        self.assertEqual((cfg.herkunft, self.geraete(cfg)), ("new", {}))


# ---------------------------------------------------------------- validation

class Pruefung(Basis):
    MASCHINE = "vm_bare"

    def test_defaults(self):
        cfg = self.config.laden()
        self.assertEqual(dict(cfg), {
            "version": 2, "language": "auto",
            "ui": {"sort": "cpu", "tree": False, "threads": False, "kernel_threads": False, "full_path": False,
                   "columns": None, "timescale": 1, "interval": 1.0, "theme": "auto", "pcie_exact": True,
                   "confirm_stress": True, "focus_events": True, "mask_secrets": True, "hdd_temps": False},
            "cpu": {"warn": None, "crit": None},
            "stress": {"max_seconds_blind": 60},
            "cooling": {"interval": 2.0, "devices": {}},
            "llm": {"enabled": True}})
        self.assertEqual((cfg.nur_lesen, cfg.beiseite), ("", None))

    def test_design_example_is_valid(self):
        beispiel = {
            "version": 2, "language": "auto",
            "ui": {"sort": "cpu", "tree": False, "threads": False, "kernel_threads": False, "full_path": False,
                   "columns": None, "timescale": 1, "interval": 1.0, "theme": "auto", "pcie_exact": True,
                   "confirm_stress": True, "focus_events": True, "mask_secrets": True, "hdd_temps": False},
            "cpu": {"warn": None, "crit": None},
            "stress": {"max_seconds_blind": 60},
            "cooling": {"interval": 2.0, "devices": {
                "kraken2023@usb-1e71:300e#5f0c21aa": {
                    "name": None, "force": False, "ignore_conflict": False, "monitor": False,
                    "channels": {"pump": {"mode": "preset", "preset": "cool", "source": "liquid"},
                                 "fan": {"mode": "fixed", "duty": 60, "source": "liquid"}},
                    "lcd": {"mode": "cpu", "image": None, "brightness": 80, "rotation": 90}},
                "nct6798@nct6775.656": {
                    "channels": {"fan2": {"mode": "preset", "preset": "quiet", "source": "cpu", "label": "Rear",
                                          "role": "fan", "role_confirmed": True, "tach": 2, "seen": True,
                                          "allow_stop": False, "min_duty": None}}}}},
            "llm": {"enabled": True}}
        self.schreibe_v2(beispiel)
        cfg = self.config.laden()
        self.assertEqual(dict(cfg), beispiel)
        self.assertEqual(sorted(self.config.verwaltet(cfg)),
                         [("kraken2023@usb-1e71:300e#5f0c21aa", "fan"), ("kraken2023@usb-1e71:300e#5f0c21aa", "pump"),
                          ("nct6798@nct6775.656", "fan2")])
        self.assertEqual(self.config.kanal(cfg, "nct6798@nct6775.656", "fan2")["label"], "Rear")
        self.assertEqual(self.config.kanal(cfg, "nct6798@nct6775.656", "fan3"), {"mode": "auto"})
        self.assertEqual(self.config.geraet(cfg, "nct6798@nct6775.656")["force"], False)
        self.assertNotIn("lcd", self.config.geraet(cfg, "nct6798@nct6775.656"))

    def test_invalid_values_fall_back_per_key(self):
        self.schreibe_v2({
            "version": "zwei", "language": 7,
            "ui": {"sort": "nix", "tree": 1, "columns": ["pid", "nix"], "timescale": 7, "interval": 99,
                   "theme": "pink", "threads": True, "hdd_temps": True},
            "cpu": {"warn": "heiss", "crit": 95},
            "stress": {"max_seconds_blind": 100000},
            "cooling": {"interval": True, "devices": {
                "a@b": "kaputt",
                "nct6798@nct6775.656": {"force": "ja", "monitor": True, "name": 5, "lcd": [],
                                        "channels": {"fan1": {"mode": "preset", "preset": "turbo"},
                                                     "fan2": {"mode": "fixed", "duty": 5},
                                                     "fan3": {"mode": "fixed", "duty": 60, "source": "moon",
                                                              "tach": "x", "min_duty": 500},
                                                     "fan4": {"mode": "warp"},
                                                     "fan5": 3,
                                                     "fan6": {"mode": "fixed", "duty": True}}}}},
            "llm": "nein"})
        cfg = self.config.laden()
        self.assertEqual((cfg["version"], cfg["language"]), (2, "auto"))
        ui = cfg["ui"]
        self.assertEqual((ui["sort"], ui["tree"], ui["columns"], ui["timescale"], ui["interval"], ui["theme"]),
                         ("cpu", False, None, 1, 1.0, "auto"))
        self.assertEqual((ui["threads"], ui["hdd_temps"]), (True, True), "valid neighbours are kept")
        self.assertEqual(cfg["cpu"], {"warn": None, "crit": 95})
        self.assertEqual(cfg["stress"], {"max_seconds_blind": 60})
        self.assertEqual(cfg["cooling"]["interval"], 2.0)
        self.assertEqual(cfg["llm"], {"enabled": True})
        self.assertEqual(list(self.geraete(cfg)), ["nct6798@nct6775.656"])
        geraet = self.geraete(cfg)["nct6798@nct6775.656"]
        self.assertEqual({k: v for k, v in geraet.items() if k != "channels"}, {"monitor": True})
        kanaele = geraet["channels"]
        self.assertEqual(sorted(kanaele), ["fan1", "fan2", "fan3", "fan4", "fan6"])
        for name in ("fan1", "fan2", "fan4", "fan6"):
            self.assertEqual(kanaele[name], {"mode": "auto"}, name)
        self.assertEqual(kanaele["fan3"], {"mode": "fixed", "duty": 60})
        self.assertEqual(self.config.verwaltet(cfg), [("nct6798@nct6775.656", "fan3")])
        self.assertTrue(self.config.dienst_noetig(cfg))

    def test_allow_stop_needs_a_confirmed_fan(self):
        def kanal(**werte):
            self.schreibe_v2({"version": 2, "cooling": {"devices": {"x@y": {"channels": {"fan1": werte}}}}})
            return self.geraete()["x@y"]["channels"]["fan1"]
        self.assertEqual(kanal(allow_stop=True), {})
        self.assertEqual(kanal(allow_stop=True, role="fan"), {"role": "unknown"})
        self.assertEqual(kanal(allow_stop=True, role="fan", role_confirmed=False),
                         {"role": "unknown", "role_confirmed": False})
        self.assertEqual(kanal(allow_stop=True, role="fan", role_confirmed="yes"), {"role": "unknown"})
        self.assertEqual(kanal(allow_stop=True, role="pump", role_confirmed=True),
                         {"role": "pump", "role_confirmed": True})
        self.assertEqual(kanal(allow_stop=True, role="unknown", role_confirmed=True),
                         {"role": "unknown", "role_confirmed": True})
        self.assertEqual(kanal(allow_stop=True, role="fan", role_confirmed=True),
                         {"allow_stop": True, "role": "fan", "role_confirmed": True})
        # the same on the way to the file
        self.config.aendern(lambda cfg: self.config.eintrag(cfg, "x@y", "fan2").update(allow_stop=True, role="fan"))
        self.assertEqual(self.lies_v2()["cooling"]["devices"]["x@y"]["channels"]["fan2"], {"role": "unknown"})

    def test_service_needed(self):
        def noetig(geraet):
            self.schreibe_v2({"version": 2, "cooling": {"devices": {"x@y": geraet}}})
            return self.config.dienst_noetig(self.config.laden())
        self.assertFalse(noetig({}))
        self.assertFalse(noetig({"channels": {"fan1": {"mode": "auto", "role": "pump"}}, "name": "x"}))
        self.assertFalse(noetig({"lcd": {"brightness": 50}}))
        self.assertFalse(noetig({"monitor": False}))
        self.assertTrue(noetig({"monitor": True}))
        self.assertTrue(noetig({"lcd": {"mode": "off"}}))
        self.assertTrue(noetig({"lcd": {"mode": "cpu"}}))
        self.assertTrue(noetig({"channels": {"fan1": {"mode": "preset", "preset": "quiet"}}}))
        self.assertTrue(noetig({"channels": {"fan1": {"mode": "fixed", "duty": 40}}}))

    def test_identify_expires(self):
        cfg = self.config.aendern(lambda c: self.config.eintrag(c, "x@y", "fan1").update(mode="identify"))
        kanal = cfg["cooling"]["devices"]["x@y"]["channels"]["fan1"]
        self.assertEqual(kanal["mode"], "identify")
        self.assertLessEqual(abs(kanal["since"] - time.time()), 5)
        self.assertEqual(self.config.kanal(self.config.laden(), "x@y", "fan1")["mode"], "identify")
        self.assertEqual(self.config.verwaltet(cfg), [], "identify is not a managed mode")
        gespeichert = self.lies_v2()
        gespeichert["cooling"]["devices"]["x@y"]["channels"]["fan1"]["since"] = time.time() - 31
        self.schreibe_v2(gespeichert)
        self.assertEqual(self.geraete()["x@y"]["channels"]["fan1"], {"mode": "auto"})
        # a settings object that is kept for a while (TUI) sees the request expire too
        kanal["since"] = time.time() - 31
        self.assertEqual(self.config.kanal(cfg, "x@y", "fan1")["mode"], "auto")
        # written by hand without a time: not trusted
        self.schreibe_v2({"version": 2, "cooling": {"devices": {"x@y": {"channels": {"fan1": {"mode": "identify"}}}}}})
        self.assertEqual(self.geraete()["x@y"]["channels"]["fan1"], {"mode": "auto"})

    def test_unknown_keys_are_kept(self):
        self.schreibe_v2({
            "version": 2, "zukunft": {"a": [1, 2]}, "ui": {"sort": "ram", "neu": 1},
            "cooling": {"devices": {"x@y": {"farbe": "rot", "channels": {"fan1": {"mode": "auto", "kurve": [1]}},
                                            "lcd": {"mode": "off", "gif": True}}}, "extra": None}})
        self.config.aendern(lambda cfg: cfg["ui"].update(tree=True))
        gespeichert = self.lies_v2()
        self.assertEqual(gespeichert["zukunft"], {"a": [1, 2]})
        self.assertEqual((gespeichert["ui"]["neu"], gespeichert["ui"]["sort"], gespeichert["ui"]["tree"]),
                         (1, "ram", True))
        self.assertIsNone(gespeichert["cooling"]["extra"])
        geraet = gespeichert["cooling"]["devices"]["x@y"]
        self.assertEqual(geraet["farbe"], "rot")
        self.assertEqual(geraet["channels"]["fan1"], {"mode": "auto", "kurve": [1]})
        self.assertEqual(geraet["lcd"], {"mode": "off", "gif": True})

    def test_column_ids_match_the_process_table(self):
        from cpuinfo import konst
        from cpuinfo.ui import tables
        self.assertEqual(self.config.SPALTEN_IDS, tuple(tables.SPALTEN))
        self.assertEqual(tuple(self.config.ZEITSTUFEN), tuple(konst.ZEITSTUFEN))

    def test_config_does_not_import_the_process_table(self):
        lauf = subprocess.run(
            [sys.executable, "-c", "import sys, cpuinfo.config\n"
             "print(sorted(m for m in sys.modules if m.startswith('cpuinfo.')))"],
            env=fake.umgebung(self.wurzel), stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
        self.assertEqual(lauf.returncode, 0, lauf.stderr.decode())
        geladen = lauf.stdout.decode()
        for modul in ("cpuinfo.ui", "cpuinfo.procs", "cpuinfo.cooling", "cpuinfo.cpu", "cpuinfo.gpu"):
            self.assertNotIn(f"'{modul}", geladen)

    def test_legacy_validation(self):
        gueltig = self.config.gueltig
        self.assertTrue(all(gueltig(k, v) for k, v in self.config.STANDARD.items()))
        self.assertTrue(gueltig("pumpe", "kühl") and gueltig("lüfter", 20) and gueltig("display", "wasser"))
        self.assertFalse(gueltig("pumpe", 19) or gueltig("pumpe", True) or gueltig("lüfter", "cool"))
        self.assertFalse(gueltig("drehung", 45) or gueltig("sortierung", "x") or gueltig("spalten", ["x"]))


# ---------------------------------------------------------------- saving

class Speichern(Basis):
    MASCHINE = "vm_bare"

    def test_aendern_returns_and_writes(self):
        cfg = self.config.aendern(lambda c: c["ui"].update(sort="ram"))
        self.assertEqual(cfg["ui"]["sort"], "ram")
        self.assertEqual(self.lies_v2()["ui"]["sort"], "ram")
        self.assertEqual(stat.S_IMODE(os.stat(self.paths.config_datei()).st_mode), 0o600)
        self.assertEqual(glob.glob(self.paths.config_datei() + ".*.tmp"), [])
        with open(self.paths.config_datei(), "rb") as datei:
            roh = datei.read()
        self.assertTrue(roh.endswith(b"\n") and b"\r" not in roh)

    def test_function_may_return_a_new_dict(self):
        cfg = self.config.aendern(lambda c: {"version": 2, "ui": {"sort": "pid"}})
        self.assertEqual((cfg["ui"]["sort"], cfg["ui"]["tree"]), ("pid", False))
        self.assertEqual(self.lies_v2()["ui"]["sort"], "pid")

    def test_invalid_change_falls_back(self):
        cfg = self.config.aendern(lambda c: c["ui"].update(sort="quatsch", timescale=5))
        self.assertEqual((cfg["ui"]["sort"], cfg["ui"]["timescale"]), ("cpu", 5))

    def test_error_in_function_writes_nothing(self):
        self.config.aendern(lambda c: c["ui"].update(sort="ram"))
        marke = self.config.marke()

        def kaputt(cfg):
            cfg["ui"]["sort"] = "pid"
            raise RuntimeError("x")
        with self.assertRaises(RuntimeError):
            self.config.aendern(kaputt)
        self.assertEqual(self.config.marke(), marke)
        self.assertEqual(self.lies_v2()["ui"]["sort"], "ram")
        self.config.aendern(lambda c: c["ui"].update(sort="pid"))      # and the lock is free again
        self.assertEqual(self.lies_v2()["ui"]["sort"], "pid")

    def test_unchanged_file_is_not_rewritten(self):
        self.config.aendern(lambda c: c["ui"].update(sort="ram"))
        vorher = os.stat(self.paths.config_datei())
        self.config.aendern(lambda c: c["ui"].update(sort="ram"))
        self.config.aendern(lambda c: None)
        nachher = os.stat(self.paths.config_datei())
        self.assertEqual((vorher.st_ino, vorher.st_mtime_ns), (nachher.st_ino, nachher.st_mtime_ns))

    def test_marke(self):
        self.assertEqual(self.config.marke(), (0, 0))
        self.config.aendern(lambda c: None)
        zustand = os.stat(self.paths.config_datei())
        self.assertEqual(self.config.marke(), (zustand.st_mtime_ns, zustand.st_size))

    def test_damaged_file_is_set_aside(self):
        for nummer, inhalt in enumerate(('{"version": 2, "ui": {"sort": "ram"', "", "[1, 2]", "\xff\xfe")):
            with self.subTest(inhalt=inhalt):
                for alt in glob.glob(self.paths.config_datei() + ".bad-*"):
                    os.unlink(alt)
                ziel = self.paths.config_datei()
                os.makedirs(os.path.dirname(ziel), exist_ok=True)
                with open(ziel, "wb") as datei:
                    datei.write(inhalt.encode("latin-1"))
                cfg = self.config.laden()
                self.assertEqual(cfg["ui"]["sort"], "cpu")
                self.assertFalse(os.path.exists(ziel))
                beiseite = glob.glob(ziel + ".bad-*")
                self.assertEqual(beiseite, [cfg.beiseite])
                self.assertRegex(os.path.basename(cfg.beiseite), r"^config\.json\.bad-[0-9]+$")
                with open(cfg.beiseite, "rb") as datei:
                    self.assertEqual(datei.read(), inhalt.encode("latin-1"))
                zweites = self.config.laden()
                self.assertIsNone(zweites.beiseite, "reported once")
                self.assertEqual(zweites.nur_lesen, "")
                self.config.aendern(lambda c: c["ui"].update(sort="ram"))
                self.assertEqual(self.lies_v2()["ui"]["sort"], "ram")
                os.unlink(ziel)

    def test_damaged_file_found_while_changing(self):
        self.schreibe_v2("{kaputt")
        cfg = self.config.aendern(lambda c: c["ui"].update(sort="ram"))
        self.assertEqual(len(glob.glob(self.paths.config_datei() + ".bad-*")), 1)
        self.assertIsNotNone(cfg.beiseite)
        self.assertEqual(self.lies_v2()["ui"]["sort"], "ram")

    def test_newer_version_is_never_rewritten(self):
        self.schreibe_v2({"version": 3, "ui": {"sort": "ram", "tree": "vielleicht"}, "neues": {"x": 1},
                          "cooling": {"devices": {"x@y": {"channels": {"fan1": {"mode": "fixed", "duty": 55}}}}}})
        with open(self.paths.config_datei(), "rb") as datei:
            vorher = datei.read()
        marke = self.config.marke()
        cfg = self.config.laden()
        self.assertEqual((cfg["version"], cfg.nur_lesen), (3, "newer"))
        self.assertEqual((cfg["ui"]["sort"], cfg["ui"]["tree"]), ("ram", False), "understood keys are used")
        self.assertEqual(self.config.verwaltet(cfg), [("x@y", "fan1")])
        with self.assertRaises(self.config.NurLesbar) as fehler:
            self.config.aendern(lambda c: c["ui"].update(sort="pid"))
        self.assertEqual(fehler.exception.grund, "newer")
        self.assertIsInstance(fehler.exception, OSError)
        self.assertTrue(str(fehler.exception))
        with self.assertRaises(self.config.NurLesbar):
            self.config.speichern(cfg)
        with self.assertRaises(self.config.NurLesbar):
            self.config.speichern(self.config.standard())
        with open(self.paths.config_datei(), "rb") as datei:
            self.assertEqual(datei.read(), vorher)
        self.assertEqual(self.config.marke(), marke)
        self.assertEqual(glob.glob(self.paths.config_datei() + ".bad-*"), [])

    def test_v1_is_not_resurrected_after_a_damaged_v2(self):
        """A set-aside version 2 file must not hand control back to the settings of version 1."""
        self.schreibe_v1()
        self.alte_unit()
        self.schreibe_v2("{kaputt")
        self.assertEqual(self.geraete(), {})
        self.assertEqual(self.geraete(), {}, "also on the next load, when only the .bad file is left")

    def test_started_with_sudo_writes_nothing(self):
        self.schreibe_v2({"version": 2, "ui": {"sort": "ram"}})
        datei, ordner, alt = self.paths.config_datei(), self.paths.config_dir(), self.paths.config_alt()
        self.paths.NUR_LESEN = True     # as under sudo; the invoking user's files stay those of the fixture
        self.addCleanup(setattr, self.paths, "NUR_LESEN", False)
        with mock.patch.object(self.paths, "config_datei", return_value=datei), \
                mock.patch.object(self.paths, "config_dir", return_value=ordner), \
                mock.patch.object(self.paths, "config_alt", return_value=alt):
            cfg = self.config.laden()
            self.assertEqual((cfg["ui"]["sort"], cfg.nur_lesen), ("ram", "sudo"))
            with self.assertRaises(self.config.NurLesbar):
                self.config.aendern(lambda c: c["ui"].update(sort="pid"))
            with self.assertRaises(self.config.NurLesbar):
                self.config.speichern(cfg)
        self.paths.NUR_LESEN = False
        self.assertFalse(os.path.exists(datei + ".lock"))
        self.assertEqual(self.lies_v2(), {"version": 2, "ui": {"sort": "ram"}})

    def test_two_processes_lose_no_update(self):
        programm = (
            "import sys\n"
            "from cpuinfo import config\n"
            "name = sys.argv[1]\n"
            "def mehr(cfg):\n"
            "    zaehler = cfg.setdefault('x_test', {})\n"
            "    zaehler['alle'] = zaehler.get('alle', 0) + 1\n"
            "    zaehler[name] = zaehler.get(name, 0) + 1\n"
            "for _ in range(150):\n"
            "    config.aendern(mehr)\n")
        umgebung = fake.umgebung(self.wurzel)
        laeufe = [subprocess.Popen([sys.executable, "-c", programm, name], env=umgebung, stderr=subprocess.PIPE)
                  for name in ("a", "b", "c")]
        for lauf in laeufe:
            _, fehler = lauf.communicate(timeout=120)
            self.assertEqual(lauf.returncode, 0, fehler.decode())
        self.assertEqual(self.lies_v2()["x_test"], {"alle": 450, "a": 150, "b": 150, "c": 150})
        self.assertEqual(glob.glob(self.paths.config_datei() + ".*.tmp"), [])
        self.assertEqual(glob.glob(self.paths.config_datei() + ".bad-*"), [])


# ---------------------------------------------------------------- device keys

class Uebernahme(Basis):
    MASCHINE = "_mini/chips"

    def geraet_mit(self, *schluessel):
        self.schreibe_v2({"version": 2, "cooling": {"devices": {
            s: {"channels": {"fan1": {"mode": "fixed", "duty": 50 + n}}} for n, s in enumerate(schluessel)}}})

    def test_key_without_serial_is_adopted(self):
        self.geraet_mit("kraken2023@usb-1e71:300e")
        cfg = self.config.laden()
        self.assertEqual(list(self.geraete(cfg)), [KRAKEN_MINI])
        self.assertEqual(self.config.kanal(cfg, KRAKEN_MINI, "fan1")["duty"], 50)
        self.assertEqual(list(self.lies_v2()["cooling"]["devices"]), ["kraken2023@usb-1e71:300e"], "not yet saved")
        self.config.aendern(lambda c: None)
        self.assertEqual(list(self.lies_v2()["cooling"]["devices"]), [KRAKEN_MINI], "rewritten by the next save")

    def test_adoption_by_chip_object(self):
        from cpuinfo import hwmon
        chip = next(c for c in hwmon.scan() if c.name == "kraken2023")
        roh = {"cooling": {"devices": {"kraken2023@usb-1e71:300e": {"monitor": True, "channels": {
            "pump": {"mode": "fixed", "duty": 70}}}}}}
        self.assertTrue(self.config.geraet(roh, chip)["monitor"])
        self.assertEqual(self.config.kanal(roh, chip, "pump")["duty"], 70)
        self.assertEqual(self.config.kanal(roh, chip.id, "fan"), {"mode": "auto"})
        self.config.eintrag(roh, chip, "fan")["mode"] = "auto"
        self.assertEqual(list(roh["cooling"]["devices"]), [KRAKEN_MINI])
        self.assertEqual(sorted(roh["cooling"]["devices"][KRAKEN_MINI]["channels"]), ["fan", "pump"])

    def test_migration_key_is_adopted_when_the_kraken_returns(self):
        self.entferne("sys/class/hwmon/hwmon20")
        self.schreibe_v1()
        self.alte_unit()
        cfg = self.config.laden()
        self.assertEqual(list(self.geraete(cfg)), ["kraken2023@usb-1e71:300e"])
        self.config.speichern(cfg)
        self.assertEqual(list(self.lies_v2()["cooling"]["devices"]), ["kraken2023@usb-1e71:300e"])

    def test_moved_port_is_adopted(self):
        self.geraet_mit("corsaircpro@usb-1b1c:0c10@1-9.9")
        self.assertEqual(list(self.geraete()), ["corsaircpro@usb-1b1c:0c10@1-5.2"])

    def test_other_serial_is_not_adopted(self):
        fremd = "kraken2023@usb-1e71:300e#00000000"
        self.geraet_mit(fremd)
        cfg = self.config.laden()
        self.assertEqual(list(self.geraete(cfg)), [fremd])
        self.assertEqual(self.config.kanal(cfg, KRAKEN_MINI, "fan1"), {"mode": "auto"})

    def test_two_entries_are_not_adopted(self):
        self.geraet_mit("kraken2023@usb-1e71:300e", "kraken2023@usb-1e71:300e@1-2")
        cfg = self.config.laden()
        self.assertEqual(len(self.geraete(cfg)), 2)
        self.assertNotIn(KRAKEN_MINI, self.geraete(cfg))
        self.assertEqual(self.config.kanal(cfg, KRAKEN_MINI, "fan1"), {"mode": "auto"})

    def test_two_identical_devices_are_not_adopted(self):
        self.geraet_mit("octo@usb-0c70:f011")
        cfg = self.config.laden()
        self.assertEqual(list(self.geraete(cfg)), ["octo@usb-0c70:f011"])
        for octo in (OCTO_A, OCTO_B):
            self.assertEqual(self.config.kanal(cfg, octo, "fan1"), {"mode": "auto"})
        self.config.aendern(lambda c: None)
        self.assertEqual(list(self.lies_v2()["cooling"]["devices"]), ["octo@usb-0c70:f011"])

    def test_exact_key_and_other_devices_stay(self):
        self.geraet_mit(KRAKEN_MINI, "nct6798@nct6775.656", "gibtsnicht@usb-1234:5678")
        cfg = self.config.laden()
        self.assertEqual(list(self.geraete(cfg)), [KRAKEN_MINI, "nct6798@nct6775.656", "gibtsnicht@usb-1234:5678"])
        self.assertEqual(self.config.kanal(cfg, "nct6798@nct6775.656", "fan1")["duty"], 51)


class EinGeraetVonZweien(Basis):
    MASCHINE = "_mini/chips"
    VARIANTE = "unplugged"

    def test_single_remaining_hub_adopts_the_loose_key(self):
        self.schreibe_v2({"version": 2, "cooling": {"devices": {"octo@usb-0c70:f011": {"monitor": True}}}})
        self.assertEqual(list(self.geraete()), [OCTO_B])

    def test_entry_of_the_unplugged_hub_is_not_taken_over(self):
        self.schreibe_v2({"version": 2, "cooling": {"devices": {OCTO_A: {"monitor": True}}}})
        cfg = self.config.laden()
        self.assertEqual(list(self.geraete(cfg)), [OCTO_A])
        self.assertFalse(self.config.geraet(cfg, OCTO_B)["monitor"])

if __name__ == "__main__":
    unittest.main()
