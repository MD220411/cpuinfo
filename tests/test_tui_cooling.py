"""The cooling page and its opt-in dialog: every machine, both languages, and nothing but the settings changes."""

from __future__ import annotations

import json
import os
import re
import sys
import time
import unittest

from . import fake
from .tui import Tui

LINUX = sys.platform.startswith("linux")
MASCHINEN = "intel_nvidia_kraken", "amd_radeon_corsair", "laptop_igpu_dgpu", "server_multi_gpu", "arm_sbc", "vm_bare"
GROESSEN = (80, 24), (120, 40), (250, 70)
KRAKEN = "kraken2023@usb-1e71:300e#e0e3901d"
DEUTSCH = re.compile(r"[äöüÄÖÜß]|\b(leise|kühl|Dienst|nicht|nur|Treiber|Anschluss|Drehzahl|Kanal|Hilfe|Ende|Quelle|"
                     r"Zeile|Leistung|Speicher|Temperaturen|ab|und|oder|der|die|das|jetzt|steuern)\b")
ENGLISCH = re.compile(r"\b(quiet|cool|service|not|only|driver|connectors?|speed|channel|help|quit|source|select|power|"
                      r"cooling|memory|temperatures?|from|and|or|the|now|control|read|managed|untested|fans?)\b", re.I)


class Fenster(Tui):
    """A run that starts with given settings; the test itself plays the cooling service."""

    def __init__(self, wurzel, breite=80, hoehe=24, sprache="en", geraete=None, status=None, cfg=None, **mehr):
        super().__init__(breite, hoehe, umgebung={
            "CPUINFO_ROOT": wurzel, "CPUINFO_LANG": sprache, "CPUINFO_STRICT_UI": "1",
            "CPUINFO_UI_ERRORS": f"{wurzel}/fake/ui-errors", **mehr})
        self.wurzel, self._geraete, self._status, self._cfg = wurzel, geraete, status, cfg

    def umgebung(self):
        umgebung = super().umgebung()
        self.datei = os.path.join(self.ordner, "config", "cpuinfo", "config.json")
        inhalt = dict(self._cfg or {})
        if self._geraete is not None:
            inhalt["cooling"] = {"devices": self._geraete}
        if inhalt:
            os.makedirs(os.path.dirname(self.datei), exist_ok=True)
            with open(self.datei, "w") as datei:
                json.dump({"version": 2, **inhalt}, datei)
        if self._status is not None:
            self.dienst(self._status)
        return umgebung

    def dienst(self, geraete, angewendet=True, **mehr):
        """status.json as the service writes it."""
        try:
            stand = os.stat(self.datei)
            marke = [stand.st_mtime_ns, stand.st_size]
        except OSError:
            marke = [0, 0]
        os.makedirs(f"{self.wurzel}/proc/1", exist_ok=True)
        ordner = os.path.join(self.ordner, "run", "cpuinfo")
        os.makedirs(ordner, 0o700, exist_ok=True)
        with open(f"{ordner}/neu", "w") as datei:
            json.dump({"version": 2, "pid": 1, "state": "ok", "applied": marke if angewendet else [1, 1],
                       "devices": geraete, **mehr}, datei)
        os.replace(f"{ordner}/neu", f"{ordner}/status.json")

    def kanaele(self) -> dict:
        """{device id: {channel id: settings}} as saved"""
        try:
            with open(self.datei) as datei:
                geraete = json.load(datei)["cooling"]["devices"]
        except OSError:
            return {}
        return {gid: eintrag.get("channels", {}) for gid, eintrag in geraete.items()}

    def bild(self) -> str:
        return "\n".join(self.schirm())

    def fliesstext(self) -> str:
        """The screen without frames and line breaks, to look for whole sentences."""
        return re.sub(r"[\s│╭╮╰╯─]+", " ", self.bild())

    def warte_bild(self, muster, zeitlimit=8.0) -> bool:
        """True as soon as the screen shows this (regular expression on the running text)."""
        schluss = time.monotonic() + zeitlimit
        while not re.search(muster, self.fliesstext()):
            if time.monotonic() > schluss or not self.laeuft():
                return False
            self.warte(0.05)
        return True


class Lauf(unittest.TestCase):
    def baue(self, maschine) -> str:
        wurzel = fake.baue(maschine)
        self.addCleanup(fake.loesche, wurzel)
        return wurzel

    def baue_warm(self, maschine) -> str:
        """One of the small trees, with a CPU temperature that a fan curve can follow."""
        wurzel = self.baue(maschine)
        ordner = f"{wurzel}/sys/class/hwmon/hwmon99"
        os.makedirs(ordner)
        for name, wert in ("name", "coretemp"), ("temp1_input", "45000"), ("temp1_label", "Package id 0"):
            with open(f"{ordner}/{name}", "w") as datei:
                datei.write(wert + "\n")
        return wurzel

    def fenster(self, maschine, *groesse, wurzel=None, warten=True, **mehr) -> Fenster:
        fenster = Fenster(wurzel or self.baue(maschine), *groesse, **mehr)
        self.addCleanup(fenster.schliessen)
        fenster.start()
        if warten:
            self.oeffne(fenster)
        return fenster

    def oeffne(self, fenster):
        self.assertTrue(fenster.warte_auf_bild(), fenster.ausgabe[-2000:])
        fenster.tasten(["5"], 0)
        self.sieht(fenster, "Fans and pumps|Lüfter und Pumpen")

    def sieht(self, fenster, muster):
        self.assertTrue(fenster.warte_bild(muster), f"{muster!r} is missing in:\n{fenster.bild()}")

    def sieht_nicht(self, fenster, muster):
        """Not there, or gone within a moment."""
        schluss = time.monotonic() + 3
        while re.search(muster, fenster.fliesstext()) and time.monotonic() < schluss:
            fenster.warte(0.05)
        self.assertNotRegex(fenster.fliesstext(), muster, fenster.bild())

    def gut(self, fenster, geschrieben=False):
        """Ends the program; no error and no write to the hardware."""
        fenster.tasten(["Esc", "Esc", "Esc", "q"], 0.08)
        self.assertEqual(fenster.ende(), 0, fenster.ausgabe[-3000:])
        self.assertNotIn("Traceback", fenster.ausgabe)
        with open(f"{fenster.wurzel}/fake/ui-errors") as datei:
            self.assertEqual(datei.read(), "")
        self.assertEqual(fake.schreibfolge(fenster.wurzel), [])

    def pruefe(self, fenster, sprache):
        """The finished page passes; a picture that is only half drawn gets some more time."""
        schluss = time.monotonic() + 5
        while True:
            try:
                return self._pruefe(fenster, sprache)
            except AssertionError:
                if time.monotonic() > schluss:
                    raise
            fenster.warte(0.1)

    def _pruefe(self, fenster, sprache):
        """Nothing of the other language, nothing outside of its box."""
        schirm, bild = fenster.schirm(), fenster.bild()
        ohne_namen = re.sub(     # names of products and commands
            r"NZXT \S+ \d+|Corsair [\w ]+?(?=  )|PRO Z690.*?\)|\bcpuinfo\b|pwm-fan|/\S+|--\S+|@\S+", "", bild)
        fremd = (DEUTSCH if sprache == "en" else ENGLISCH).search(ohne_namen)
        self.assertIsNone(fremd, f"{fremd}\n{bild}")
        for zeile in schirm[1:-1]:
            if zeile.strip():
                self.assertEqual(len(zeile), fenster.breite, bild)
                self.assertRegex(zeile, r"[│╮╯┃]$", bild)
        self.assertRegex(schirm[-1], "Q Quit$" if sprache == "en" else "Q Ende$", bild)


@unittest.skipUnless(LINUX, "needs a Linux pty")
class AlleMaschinen(Lauf):
    def test_page(self):
        """All machines and languages side by side: together they take no longer than one."""
        laeufe = [(maschine, sprache, self.fenster(maschine, *GROESSEN[0], sprache=sprache, warten=False))
                  for maschine in MASCHINEN for sprache in ("en", "de")]
        for *_wer, fenster in laeufe:
            self.assertTrue(fenster.warte_auf_bild(), fenster.ausgabe[-2000:])
            fenster.tasten(["5"], 0)
        for nummer, groesse in enumerate(GROESSEN):
            for *_wer, fenster in laeufe:
                if nummer:
                    fenster.groesse(*groesse, 0)
                fenster.tasten(["Down", "u", "End", "PgUp", "u", "Home"], 0)
            for *_wer, fenster in laeufe * 2:
                fenster.warte(0.05)
            for maschine, sprache, fenster in laeufe:
                with self.subTest(maschine=maschine, sprache=sprache, groesse=groesse):
                    if maschine == "vm_bare":       # no sensor and no fan: there is no such page
                        self.sieht_nicht(fenster, "5 Cooling|5 Kühlung")
                        continue
                    self.sieht(fenster, "Temperaturen" if sprache == "de" else "Temperatures")
                    self.pruefe(fenster, sprache)
                    kein_geraet = maschine == "server_multi_gpu"
                    self.assertEqual(kein_geraet, not re.search("Fans and pumps|Lüfter und Pumpen", fenster.bild()))
        for *_wer, fenster in laeufe:
            self.assertEqual(fenster.kanaele(), {})
            self.gut(fenster)


@unittest.skipUnless(LINUX, "needs a Linux pty")
class Seite(Lauf):
    def test_monitoring_only(self):
        """Visible, not controllable, with the reason and what to do."""
        fenster = self.fenster("laptop_igpu_dgpu")
        self.sieht(fenster, "monitoring only.*read-only.*module option fan_control=1.*Laptop fans are left to the "
                            "firmware.*\"force\": true")
        fenster.tasten(["Right", "a", "s", "i", "p"], 0.05)
        self.assertEqual(fenster.kanaele(), {})
        self.assertNotIn("What is connected", fenster.text())
        self.gut(fenster)
        fenster = self.fenster("intel_nvidia_kraken")
        fenster.tasten(["End"], 0.1)
        self.sieht(fenster, "10 more connectors, U shows them.*The separate driver nct6687d can control them")
        fenster.tasten(["u", "Right"], 0.1)
        self.sieht(fenster, "Fan 1 2948 RPM.*only repeats the speed of the pump")
        self.assertEqual(fenster.kanaele(), {})
        self.gut(fenster)
        fenster = self.fenster("arm_sbc", sprache="de")
        self.sieht(fenster, "-- U/min 37 % nur lesbar.*Es ist nichts zu tun")
        self.gut(fenster)

    def test_error_in_plain_words(self):
        """80x24: the hint of the setup is there in full, for the selected line and for another one."""
        geraete = {KRAKEN: {"channels": {k: {"mode": "preset", "preset": "quiet", "source": "liquid", "role": k,
                                             "role_confirmed": True} for k in ("pump", "fan")}}}
        fehler = {"state": "error", "code": "no_permission", "detail": ""}
        fenster = self.fenster("intel_nvidia_kraken", geraete=geraete,
                               status={KRAKEN: {"channels": {"pump": {"state": "ok"}, "fan": fehler}}})
        self.sieht(fenster, r"service: fault.*! Fan .*Fan: no write access: run cpuinfo --setup")
        fenster.tasten(["Down"], 0.1)
        self.sieht(fenster, r"Fan: no write access: run cpuinfo --setup")
        self.assertTrue(any("no write access: run cpuinfo --setup" in zeile for zeile in fenster.schirm()))
        fenster.dienst({KRAKEN: {"channels": {"pump": {"state": "ok"}, "fan": {"state": "ok"}}}})
        self.sieht(fenster, "service: ok")
        self.sieht_nicht(fenster, "no write access")
        self.gut(fenster)

    def test_no_write_access(self):
        """Before the setup: consent can be given, and the page then says what is missing, in one line of 80x24."""
        for sprache, ja, hinweis in ("en", "y", "no write access: run cpuinfo --setup"), (
                "de", "j", "keine Schreibrechte: cpuinfo --setup ausführen"):
            with self.subTest(sprache=sprache):
                wurzel = self.baue("amd_radeon_corsair")
                pfade = [os.path.join(ordner, name) for ordner, _, namen in os.walk(f"{wurzel}/sys/devices")
                         for name in namen if re.fullmatch(r"pwm\d+(_enable)?", name)]
                self.assertTrue(pfade)
                with open(f"{wurzel}/fake/errno", "a") as datei:
                    datei.writelines(f"{pfad[len(wurzel):]} write EACCES\n" for pfad in pfade)
                fenster = self.fenster("", wurzel=wurzel, sprache=sprache, status={})
                fenster.tasten(["Right"], 0.1)
                self.sieht(fenster, "What is connected|Was ist an")
                self.assertIn(hinweis.split(":")[0], fenster.fliesstext())      # so there is no identify
                self.sieht_nicht(fenster, "First find out|Erst herausfinden")
                fenster.tasten(["Enter", ja], 0.15)
                self.sieht(fenster, "! fan1 4pin")
                self.assertTrue(any(hinweis in zeile for zeile in fenster.schirm()), fenster.bild())
                self.gut(fenster)

    def test_service_not_running(self):
        geraete = {KRAKEN: {"channels": {"pump": {"mode": "fixed", "duty": 60, "source": "liquid",
                                                  "role_confirmed": True}}}}
        fenster = self.fenster("intel_nvidia_kraken", geraete=geraete)
        self.sieht(fenster, "service: not running.*! Pump.*60 %.*Install first: .*--install")
        self.gut(fenster)

    def test_device_gone(self):
        geraete = {"nct6798@isa-0290": {"channels": {"fan1": {"mode": "fixed", "duty": 60}}}}
        fenster = self.fenster("intel_nvidia_kraken", geraete=geraete)
        fenster.tasten(["End"], 0.1)
        self.sieht(fenster, "device not found.*is set up but not found")
        fenster.tasten(["a"], 0.3)
        self.sieht_nicht(fenster, "device not found")
        self.assertEqual(fenster.kanaele()["nct6798@isa-0290"]["fan1"]["mode"], "auto")
        self.gut(fenster)

    def test_read_only(self):
        """Settings of a newer version: no arrows, no keys for changes, the reason on the page."""
        fenster = self.fenster("intel_nvidia_kraken", cfg={"version": 99})
        with open(fenster.datei) as datei:
            inhalt = datei.read()
        self.sieht_nicht(fenster, "◂|A auto|←→")
        fenster.tasten(["Right", "a", "n", "p", "Enter", "y"], 0.05)
        with open(fenster.datei) as datei:
            self.assertEqual(datei.read(), inhalt)
        self.sieht_nicht(fenster, "Take control")
        self.gut(fenster)

    def test_mouse(self):
        """A click selects a line, a click on the arrow beside its value changes it."""
        fenster = self.fenster("intel_nvidia_kraken")

        def klick(muster, zeichen):
            y, zeile = next((y, z) for y, z in enumerate(fenster.schirm()) if re.search(muster, z))
            x = zeile.index(zeichen) + 1
            fenster.tasten([f"\x1b[<0;{x};{y + 1}M\x1b[<0;{x};{y + 1}m"], 0.15)
        klick("Fan  ", "Fan")
        self.sieht(fenster, "Pump auto .*Fan ◂ auto ▸")
        klick("Fan  ", "▸")
        self.sieht(fenster, "Take control of Fan on NZXT")
        self.assertEqual(fenster.kanaele(), {})
        fenster.tasten(["n"], 0.1)
        klick("more connectors", "more")
        self.sieht(fenster, "Fan 10 ")
        self.gut(fenster)

    def test_scrolls(self):
        """A small window: the selection stays visible below the header of its device."""
        fenster = self.fenster("amd_radeon_corsair", 80, 16)
        fenster.tasten(["u"] + ["Down"] * 6, 0.05)
        self.sieht(fenster, r"Motherboard \(NCT6798\).*◂ auto")
        fenster.tasten(["Home"], 0.1)
        self.sieht(fenster, "Corsair Commander Pro.*fan1 4pin ◂ auto")
        self.gut(fenster)


@unittest.skipUnless(LINUX, "needs a Linux pty")
class Uebernahme(Lauf):
    def test_kraken(self):
        """The tested cooler: its driver names the pump, one question with yes as the default."""
        fenster = self.fenster("intel_nvidia_kraken", status={})
        fenster.tasten(["Right"], 0.1)
        self.sieht(fenster, "Take control of Pump on NZXT Kraken 2023[?].*until it loses power")
        self.assertEqual(fenster.kanaele(), {})
        fenster.tasten(["Enter"], 0.1)
        self.sieht(fenster, "◂ quiet ▸ Liquid .*applying…")
        kanal = fenster.kanaele()[KRAKEN]["pump"]
        self.assertEqual((kanal["mode"], kanal["preset"], kanal["source"], kanal["role"], kanal["role_confirmed"]),
                         ("preset", "quiet", "liquid", "pump", True))
        fenster.dienst({KRAKEN: {"channels": {"pump": {"state": "ok"}}}})
        self.sieht(fenster, "service: ok")
        self.sieht_nicht(fenster, "applying…")
        fenster.tasten(["Right"] * 4, 0.05)        # normal, cool, 30, 40 %: no further question
        self.sieht(fenster, "◂ 40 % ▸.*Always 40 %")
        self.assertEqual(fenster.kanaele()[KRAKEN]["pump"]["duty"], 40)
        fenster.tasten(["a"], 0.1)
        self.sieht(fenster, "◂ auto ▸.*stays in the cooler until it loses power")
        self.assertEqual(fenster.kanaele()[KRAKEN]["pump"]["mode"], "auto")
        self.gut(fenster)

    def test_role_question(self):
        """Without an answer nothing happens; 'not sure' is the default and means the limits of a pump."""
        for sprache, ja in ("en", "y"), ("de", "j"), ("de", "y"):
            with self.subTest(sprache=sprache, ja=ja):
                fenster = self.fenster("amd_radeon_corsair", sprache=sprache)
                fenster.tasten(["Right"], 0.1)
                self.sieht(fenster, r"What is connected to fan1 4pin\?" if sprache == "en" else
                           r"Was ist an fan1 4pin angeschlossen\?")
                self.sieht(fenster, r"corsair-cpro \((untested|ungetestet)\)")
                fenster.tasten([ja, "Right", "Esc"], 0.1)
                self.sieht_nicht(fenster, "What is connected|Was ist an")
                self.assertEqual(fenster.kanaele(), {})
                fenster.tasten(["Right", "Enter"], 0.1)
                self.sieht(fenster, "50 %.*not been tested" if sprache == "en" else "50 %.*(getestet|erprobt)")
                fenster.tasten(["Enter"], 0.1)          # the default is no
                self.assertEqual(fenster.kanaele(), {})
                fenster.tasten(["Right", "Enter", ja], 0.15)
                (kanaele,) = fenster.kanaele().values()
                self.assertEqual((kanaele["fan1"]["role"], kanaele["fan1"]["role_confirmed"]), ("unknown", True))
                self.assertEqual(list(kanaele), ["fan1"])
                self.gut(fenster)

    def test_steps_start_at_the_floor(self):
        """A channel that may be a pump has no value below the floor of a pump; allow_stop needs a fan."""
        fenster = self.fenster("amd_radeon_corsair")
        fenster.tasten(["Right", "Enter", "y"] + ["Right"] * 3, 0.1)
        self.sieht(fenster, "◂ 50 % ▸")
        fenster.tasten(["p"], 0.1)
        self.sieht(fenster, "What is connected")
        self.sieht_nicht(fenster, "may stand still")
        fenster.tasten(["Home", "Enter"], 0.1)
        self.sieht(fenster, r"\(Fan\)")
        fenster.tasten(["p"], 0.1)
        self.sieht(fenster, "Fan, may stand still while it is cool")
        fenster.tasten(["End", "Enter"], 0.1)
        (kanaele,) = fenster.kanaele().values()
        self.assertEqual((kanaele["fan1"]["role"], kanaele["fan1"]["allow_stop"]), ("fan", True))
        fenster.tasten(["p", "End", "Up", "Up", "Enter"], 0.1)     # now it is a pump
        (kanaele,) = fenster.kanaele().values()
        self.assertEqual(kanaele["fan1"]["role"], "pump")
        self.assertNotIn("allow_stop", kanaele["fan1"])
        self.gut(fenster)


@unittest.skipUnless(LINUX, "needs a Linux pty")
class Sonderfaelle(Lauf):
    def test_already_manual(self):
        fenster = self.fenster("", 100, 30, wurzel=self.baue_warm("board_manual"))
        fenster.tasten(["Down", "Right", "Home", "Enter"], 0.1)
        self.sieht(fenster, "Take control of .*manual")
        fenster.tasten(["y"], 0.15)
        (kanaele,) = fenster.kanaele().values()
        (kanal,) = kanaele.values()
        self.assertIs(kanal["accept_manual"], True)
        fenster.tasten(["a"], 0.1)
        (kanaele,) = fenster.kanaele().values()
        self.assertNotIn("accept_manual", *kanaele.values())
        self.gut(fenster)

    def test_all_or_none(self):
        """A hub that switches everything at once: a question for each channel, one confirmation for all."""
        fenster = self.fenster("", 100, 30, wurzel=self.baue_warm("hub_arctic"))
        fenster.tasten(["Right"], 0.1)
        fragen = 0
        while fenster.warte_bild(r"What is connected to", 0.4) and fragen < 20:
            self.assertEqual(fenster.kanaele(), {})
            self.sieht_nicht(fenster, "First find out")
            fenster.tasten(["Home", "Enter"], 0.1)
            fragen += 1
        self.assertGreater(fragen, 1)
        self.sieht(fenster, "Take control of all fans of .*all .*of them or none")
        fenster.tasten(["y"], 0.15)
        (kanaele,) = fenster.kanaele().values()
        self.assertEqual(len(kanaele), fragen)
        self.assertEqual({k["mode"] for k in kanaele.values()}, {"preset"})
        fenster.tasten(["a"], 0.15)
        (kanaele,) = fenster.kanaele().values()
        self.assertEqual({k["mode"] for k in kanaele.values()}, {"auto"})
        self.gut(fenster)

    def test_small_window(self):
        """A question that cannot be read in full is not asked."""
        fenster = self.fenster("intel_nvidia_kraken", 40, 8, warten=False)
        self.assertTrue(fenster.warte_auf_bild())
        fenster.tasten(["5", "Right", "y", "Enter"], 0.15)
        self.assertEqual(fenster.kanaele(), {})
        self.gut(fenster)

    def test_other_program(self):
        """Another program that controls the cooler: explained, not asked."""
        wurzel = self.baue("intel_nvidia_kraken")
        os.makedirs(f"{wurzel}/proc/99001", exist_ok=True)
        with open(f"{wurzel}/proc/99001/comm", "w") as datei:
            datei.write("coolercontrold\n")
        fenster = self.fenster("", wurzel=wurzel)
        fenster.tasten(["Right"], 0.1)
        self.sieht(fenster, "coolercontrold is running and uses this device too")
        self.sieht_nicht(fenster, "Take control")
        self.assertEqual(fenster.kanaele(), {})
        self.gut(fenster)


@unittest.skipUnless(LINUX, "needs a Linux pty")
class Zuordnen(Lauf):
    def start(self) -> Fenster:
        fenster = self.fenster("amd_radeon_corsair", status={})
        fenster.tasten(["End", "Up", "Right", "End", "Enter"], 0.1)
        self.sieht(fenster, "Run Fan 5 on .* at 100 % for a few seconds")
        self.assertEqual(fenster.kanaele(), {})
        return fenster

    def test_found(self):
        """The dialog goes on with what was found; without the last yes only the name and the number stay."""
        fenster = self.start()
        fenster.tasten(["y"], 0.15)
        self.sieht(fenster, "Fan 5 runs at 100 %")
        ((gid, kanaele),) = fenster.kanaele().items()
        self.assertEqual(kanaele["fan5"]["mode"], "identify")
        self.assertNotIn("role_confirmed", kanaele["fan5"])
        fenster.dienst({gid: {"channels": {"fan5": {"state": "ok"}}}},
                       identify={"device": gid, "channel": "fan5", "tach": 3, "before": {}, "after": {}})
        self.sieht(fenster, "Name for Fan 5")
        fenster.tasten([*"Rear", "Enter"], 0.05)
        self.sieht(fenster, "drives the fan measured as Fan 3.*What is connected to")
        kanal = fenster.kanaele()[gid]["fan5"]
        self.assertEqual((kanal["mode"], kanal["tach"], kanal["label"]), ("auto", 3, "Rear"))
        fenster.tasten(["Esc"], 0.1)
        self.assertNotIn("role_confirmed", fenster.kanaele()[gid]["fan5"])
        self.gut(fenster)

    def test_cancelled_or_failed(self):
        fenster = self.start()
        fenster.tasten(["y", "Esc"], 0.15)
        ((gid, kanaele),) = fenster.kanaele().items()
        self.assertEqual(kanaele["fan5"]["mode"], "auto")
        fenster.tasten(["Right", "End", "Enter", "y"], 0.15)
        self.assertEqual(fenster.kanaele()[gid]["fan5"]["mode"], "identify")
        fenster.dienst({gid: {"channels": {"fan5": {"state": "error", "code": "write_failed", "detail": ""}}}})
        self.sieht(fenster, "the device did not accept the value.*What is connected to")
        self.assertEqual(fenster.kanaele()[gid]["fan5"]["mode"], "auto")
        self.gut(fenster)


@unittest.skipUnless(LINUX, "needs a Linux pty")
class Anzeige(Lauf):
    def test_display(self):
        fenster = self.fenster("intel_nvidia_kraken")
        fenster.tasten(["Down", "Down", "Right"], 0.1)
        self.sieht(fenster, "Let cpuinfo control the display of NZXT Kraken 2023[?]")
        fenster.tasten(["y"], 0.15)
        self.sieht(fenster, "Display ◂ CPU temperature ▸.*Brightness 60 %.*Rotation 0°")
        fenster.tasten(["Down", "Right", "Down", "Left"], 0.1)
        with open(fenster.datei) as datei:
            lcd = json.load(datei)["cooling"]["devices"][KRAKEN]["lcd"]
        self.assertEqual((lcd["mode"], lcd["brightness"], lcd["rotation"]), ("cpu", 70, 270))
        fenster.tasten(["Up", "Up", "a"], 0.1)
        self.sieht_nicht(fenster, "Brightness")
        self.gut(fenster)

    def test_liquidctl_device(self):
        """A cooler without a kernel driver is listed; its values come from the service only."""
        wurzel = self.baue("intel_offline")
        ordner = f"{wurzel}/sys/bus/usb/devices/1-9"
        os.makedirs(ordner)
        for name, wert in ("idVendor", "1b1c"), ("idProduct", "0c13"), ("serial", "ABC123"):
            with open(f"{ordner}/{name}", "w") as datei:
                datei.write(wert + "\n")
        fenster = self.fenster("", wurzel=wurzel)
        self.sieht(fenster, "Corsair Hydro.*untested.*not managed.*-- RPM.*Read values off")
        fenster.tasten(["End", "Right"], 0.15)
        self.sieht(fenster, "Read values ◂ on")
        with open(fenster.datei) as datei:
            ((gid, eintrag),) = json.load(datei)["cooling"]["devices"].items()
        self.assertIs(eintrag["monitor"], True)
        fenster.dienst({gid: {"readings": {"liquid": 31.5, "channels": {"pump": {"rpm": 2222, "duty": None}}}}})
        self.sieht(fenster, "31.5 °C.*service: ok.*Pump .*2222 RPM")
        self.gut(fenster)


if __name__ == "__main__":
    unittest.main()
