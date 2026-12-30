"""cooling/status.py: the status file of the service and the translated texts of its codes."""

from __future__ import annotations

import json
import os
import sys
import unittest

from . import fake

REGEL_USB = ('ACTION!="remove", SUBSYSTEM=="hwmon", ATTR{{name}}=="{name}", ATTRS{{idVendor}}=="{vid}", '
             'ATTRS{{idProduct}}=="{pid}", RUN+="/bin/sh -c \'cd /sys%p || exit 0; for f in {dateien}; do '
             '[ -e $$f ] && chown 1000:cpuinfo $$f && chmod ug+w $$f; done; :\'"\n')
REGEL_BOARD = ('ACTION!="remove", SUBSYSTEM=="hwmon", KERNELS=="{ort}", ATTR{{name}}=="{name}", '
               'RUN+="/bin/sh -c \'cd /sys%p || exit 0; for f in {dateien}; do [ -e $$f ] && chown 1000:cpuinfo $$f '
               '&& chmod ug+w $$f; done; :\'"\n')
KOPF = "# Created by cpuinfo --setup for uid 1000. Remove with: cpuinfo --uninstall\n"


@unittest.skipUnless(sys.platform.startswith("linux"), "the package runs on Linux only")
class Status(fake.Maschine):
    MASCHINE = "amd_radeon_corsair"
    NUR = ("base", "cooling")

    def setUp(self):
        super().setUp()
        from cpuinfo import i18n
        self.addCleanup(i18n.setze_sprache, i18n.SPRACHE)
        i18n.setze_sprache("en")


class Datei(Status):
    GERAETE = {"nct6798@nct6775.656": {"channels": {"fan1": {"state": "ok"}, "fan2": {"state": "error",
               "code": "write_failed", "detail": "Device or resource busy"}}, "lcd": {"state": "ok"}}}

    def lebend(self):
        self.aendere(f"proc/{os.getpid()}/comm", "python3")

    def test_round_trip(self):
        from cpuinfo import paths
        from cpuinfo.cooling import status
        self.lebend()
        self.assertIsNone(status.lies(), "no file yet")
        self.assertTrue(status.schreibe_wenn_neu(self.GERAETE, (1766840000123456789, 412)))
        self.assertEqual(os.stat(paths.status_datei()).st_mode & 0o777, 0o600)
        gelesen = status.lies()
        self.assertEqual((gelesen["version"], gelesen["pid"], gelesen["state"], gelesen["applied"]),
                         (2, os.getpid(), "ok", (1766840000123456789, 412)))
        self.assertEqual(gelesen["devices"], self.GERAETE)
        self.assertEqual(status.kanal(gelesen, "nct6798@nct6775.656", "fan2")["code"], "write_failed")
        self.assertEqual(status.kanal(gelesen, "nct6798@nct6775.656", "lcd"), {"state": "ok"})
        for wert, geraet, kanal in ((gelesen, "x", "fan1"), (gelesen, "nct6798@nct6775.656", "fan9"), (None, "x", "y")):
            self.assertEqual(status.kanal(wert, geraet, kanal), {})

    def test_written_only_on_change(self):
        from cpuinfo import paths
        from cpuinfo.cooling import status
        self.assertTrue(status.schreibe_wenn_neu(self.GERAETE, (1, 2)))
        stempel = os.stat(paths.status_datei()).st_ino
        self.assertFalse(status.schreibe_wenn_neu(json.loads(json.dumps(self.GERAETE)), [1, 2]))
        self.assertEqual(os.stat(paths.status_datei()).st_ino, stempel)
        self.assertTrue(status.schreibe_wenn_neu(self.GERAETE, (3, 2)))
        self.assertTrue(status.schreibe_wenn_neu(self.GERAETE, (3, 2), identify={"channel": "fan2", "tach": 3}))
        os.unlink(paths.status_datei())
        self.assertTrue(status.schreibe_wenn_neu(self.GERAETE, (3, 2), identify={"channel": "fan2", "tach": 3}),
                        "somebody removed the file: the readers would take the service for dead")

    def test_unwritable_directory_does_not_stop_the_service(self):
        from cpuinfo import paths
        from cpuinfo.cooling import status
        ordner = paths.laufzeit_dir()
        os.makedirs(os.path.dirname(ordner), exist_ok=True)
        with open(ordner, "w", encoding="utf-8"):
            pass                                    # a file where the directory should be
        self.assertFalse(status.schreibe_wenn_neu(self.GERAETE, (1, 2)))
        status.entferne()

    def test_writer_is_gone(self):
        from cpuinfo.cooling import status
        status.schreibe_wenn_neu({}, (0, 0))
        self.assertIsNone(status.lies(), "no process with that number")

    def test_damaged_files(self):
        from cpuinfo import paths
        from cpuinfo.cooling import status
        self.lebend()
        status.schreibe_wenn_neu({}, (0, 0))
        for text in ("", "{", "[]", "null", '{"pid": "7"}', '{"pid": true}', '{"pid": -1}', '{"devices": {}}'):
            with open(paths.status_datei(), "w", encoding="utf-8") as datei:
                datei.write(text)
            self.assertIsNone(status.lies(), text)
        with open(paths.status_datei(), "w", encoding="utf-8") as datei:
            json.dump({"pid": os.getpid(), "devices": {"a": 1, "b": {"channels": 5}}, "applied": 3}, datei)
        gelesen = status.lies()
        self.assertEqual((gelesen["devices"], gelesen["applied"]), ({"b": {"channels": 5}}, ()))
        self.assertEqual(status.kanal(gelesen, "b", "fan1"), {})

    def test_removed_on_exit(self):
        from cpuinfo import paths
        from cpuinfo.cooling import status
        status.schreibe_wenn_neu({}, (0, 0))
        status.entferne()
        self.assertFalse(os.path.exists(paths.status_datei()))
        with open(paths.status_datei(), "w", encoding="utf-8") as datei:
            json.dump({"pid": 1}, datei)
        status.entferne()
        self.assertTrue(os.path.exists(paths.status_datei()), "written by another service")


class Texte(Status):
    BOARD = "nct6798@nct6775.656"

    def modell(self, geraet_id=BOARD):
        from cpuinfo.cooling import modell
        geraet = next(g for g in modell.finde().geraete if g.id.startswith(geraet_id))
        return geraet, geraet.kanal("fan2")

    def text(self, code="no_permission", detail="", geraet_id=BOARD):
        from cpuinfo.cooling import status
        geraet, kanal = self.modell(geraet_id)
        return status.text(code, detail, geraet=geraet, kanal=kanal)

    def regeln(self, *zeilen):
        self.aendere("etc/udev/rules.d/72-cpuinfo.rules", KOPF + "".join(zeilen))

    def test_three_kinds_of_no_permission(self):
        einrichten = "no write access: run cpuinfo --setup"
        anmelden = "log out and back in (or reboot) to activate the new group"
        treiber = "this driver does not allow control on this board"
        self.fehler("sys/class/hwmon/hwmon21/pwm2", "write", "EACCES")
        self.aendere("fake/uid", os.getuid())       # the files of the fixture belong to whoever runs the test
        self.neu_lesen()
        self.assertEqual(self.text(), einrichten, "no rules file")
        regel = REGEL_BOARD.format(ort="nct6775.656", name="nct6798", dateien="pwm1 pwm1_enable pwm12")
        self.regeln(regel)
        self.assertEqual(self.text(), einrichten, "the rules do not name this channel")
        self.regeln(regel.replace("pwm12", "pwm2 pwm2_enable"))
        self.assertEqual(self.text(), einrichten, "rule there, but no group cpuinfo: setup did not finish")
        with open(self.pfad("fake/groups"), "a", encoding="utf-8") as datei:
            datei.write("cpuinfo 987\n")
        self.neu_lesen()
        self.assertEqual(self.text(), einrichten, "our own file: a new login would change nothing")
        self.aendere("fake/uid", os.getuid() + 4242)
        self.neu_lesen()
        self.assertEqual(self.text(), anmelden, "a second user, whose group is not active yet")
        with open(self.pfad("fake/groups"), "a", encoding="utf-8") as datei:
            datei.write("cpuinfo 987 member\n")
        self.neu_lesen()
        self.assertEqual(self.text(), einrichten)
        os.chmod(self.pfad("sys/class/hwmon/hwmon21/pwm2"), 0o444)
        self.assertEqual(self.text(), treiber)

    @staticmethod
    def neu_lesen():
        """uid and groups are read once per process; the program would be a new one."""
        from cpuinfo import host
        host._zuruecksetzen()

    def test_rule_belongs_to_this_device(self):
        from cpuinfo.cooling import status
        hub, kanal = self.modell("corsaircpro")
        regel = dict(name="corsaircpro", vid="1b1c", pid="0c10", dateien="pwm1 pwm2 pwm3")
        for aenderung, erwartet in (({}, True), ({"pid": "1d00"}, False), ({"name": "octo"}, False),
                                    ({"dateien": "pwm1 pwm2_enable"}, False)):
            self.regeln(REGEL_USB.format(**dict(regel, **aenderung)))
            self.assertEqual(status.regel_vorhanden(hub, kanal), erwartet, aenderung)
        self.regeln("# " + REGEL_USB.format(**regel))
        self.assertFalse(status.regel_vorhanden(hub, kanal), "commented out")
        board, kanal = self.modell()
        for ort, erwartet in (("nct6775.656", True), ("nct6775.2592", False)):
            self.regeln(REGEL_BOARD.format(ort=ort, name="nct6798", dateien="pwm2 pwm2_enable"))
            self.assertEqual(status.regel_vorhanden(board, kanal), erwartet, ort)

    def test_every_code_in_both_languages(self):
        from cpuinfo import i18n
        from cpuinfo.cooling import status
        codes = ("not_found no_permission relogin_needed write_failed not_controllable needs_all already_manual "
                 "legacy_unit conflict sensor_lost overtemp fan_stalled liquidctl_missing liquidctl_old deps_stale "
                 "lcd_unreachable no_image pillow_missing no_font").split()
        self.assertEqual(sorted(status.TEXTE), sorted(codes))
        texte = {}
        for sprache in ("en", "de"):
            i18n.setze_sprache(sprache)
            texte[sprache] = [status.text(code) for code in codes]
            self.assertNotIn("", texte[sprache])
        self.assertFalse(set(texte["en"]) & set(texte["de"]), "translated when it is read")

    def test_details(self):
        from cpuinfo.cooling import status
        for code, detail, erwartet in (
                ("conflict", "fancontrol", "fancontrol is running and controls fans too"),
                ("conflict", "", "another program keeps changing this channel, cpuinfo has let go of it"),
                ("write_failed", "EBUSY {x}", "the device did not accept the value (EBUSY {x})"),
                ("not_controllable", "kernel_thermal", "the kernel already controls this fan by temperature"),
                ("not_controllable", "monitor_only", "this device is only monitored"),
                ("no_font", None, "no usable font for the display: install DejaVu Sans"),
                ("deps_stale", "", "run cpuinfo --install-deps"),
                ("legacy_unit", "", "run cpuinfo --install to update the service"),
                ("from_the_future", "x", "from_the_future: x"), ("from_the_future", "", "from_the_future")):
            self.assertEqual(status.text(code, detail), erwartet)


if __name__ == "__main__":
    unittest.main()
