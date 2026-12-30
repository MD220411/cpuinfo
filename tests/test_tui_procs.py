"""Memory page, process table, its menus and actions, details and help: on every machine, in three sizes and both
languages, with the guard re-raising. Then the list logic and the hiding of secrets without a terminal."""

from __future__ import annotations

import json
import os
import re
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from unittest import mock

from . import fake
from .tui import Tui

LINUX = sys.platform.startswith("linux")
MASCHINEN = "intel_nvidia_kraken", "amd_radeon_corsair", "laptop_igpu_dgpu", "server_multi_gpu", "arm_sbc", "vm_bare"
GROESSEN = (80, 24), (120, 40), (250, 70)
DEUTSCH = re.compile(r"[äöüÄÖÜß]|\b(Prozesse?|Speicher|Hilfe|Ende|Laufwerke?|Netz|nach|nicht|oder|und|Nutzer|Spalten|"
                     r"Sortierung|Kerne|Befehl|BEFEHL|NUTZER|ZEIT|LIEST|liest|schreibt|frei|geteilt|gesamt|Leertaste)\b")
ENGLISCH = re.compile(r"\b(process(es)?|memory|help|quit|drives?|network|by|not|or|and|users?|columns?|sort|cores|"
                      r"command|time|read|reads|writes?|free|shared|total|space|the|of|with|page|overview)\b", re.I)
SEITENLEISTE = re.compile(r"\b([1-6]) [A-Z]")


def titelzeile(schirm) -> int:
    """Number of the line with the column titles"""
    return next(i for i, zeile in enumerate(schirm) if re.match(r"[│ ] *PID ", zeile))


@unittest.skipUnless(LINUX, "needs a Linux pty")
class Lauf(unittest.TestCase):
    def baue(self, maschine) -> str:
        wurzel = fake.baue(maschine)
        self.addCleanup(fake.loesche, wurzel)
        return wurzel

    def tui(self, wurzel, breite=80, hoehe=24, sprache="en", **umgebung) -> Tui:
        konfig = f"{wurzel}/fake/tui-config"
        tui = Tui(breite, hoehe, umgebung={
            "CPUINFO_ROOT": wurzel, "CPUINFO_LANG": sprache, "CPUINFO_STRICT_UI": "1", "XDG_CONFIG_HOME": konfig,
            "CPUINFO_UI_ERRORS": f"{wurzel}/fake/ui-errors", **umgebung})
        self.addCleanup(tui.schliessen)
        return tui.start()

    def bild(self, tui) -> str:
        return "\n".join(tui.schirm())

    def bis(self, tui, muster, zeitlimit=6.0) -> list:
        """The screen, as soon as it shows the pattern"""
        for _ in range(int(zeitlimit / 0.04)):
            if re.search(muster, self.bild(tui)):
                tui.warte(0.03)         # the rest of the same picture
                return tui.schirm()
            tui.warte(0.04)
        self.fail(f"{muster!r} does not appear\n{self.bild(tui)}")

    def gut(self, tui, wurzel):
        """Ends the program and looks whether everything went well."""
        tui.tasten(["q"], 0)
        self.assertEqual(tui.ende(), 0, self.bild(tui))
        self.assertNotIn("Traceback", tui.ausgabe, tui.ausgabe[-3000:])
        with open(f"{wurzel}/fake/ui-errors", encoding="utf-8") as datei:
            self.assertEqual(datei.read(), "")

    def eingriffe(self, wurzel) -> list:
        """What was done to processes. Loading a library and asking a server only read."""
        return [a for a in fake.aktionen(wurzel) if a[0] not in ("lade_bibliothek", "verbinde")]

    def nebeneinander(self, laeufe, pruefe):
        """pruefe(*lauf) for all of them at the same time. The programs already run: no thread forks."""
        with ThreadPoolExecutor(len(laeufe)) as gruppe:
            for lauf, ergebnis in [(lauf, gruppe.submit(pruefe, *lauf)) for lauf in laeufe]:
                with self.subTest(lauf=lauf[:2]):
                    ergebnis.result()

    def einstellungen(self, wurzel) -> dict:
        with open(f"{wurzel}/fake/tui-config/cpuinfo/config.json", encoding="utf-8") as datei:
            return json.load(datei)


class AlleMaschinen(Lauf):
    """One run per language, resized twice; every run goes through all views."""

    def sprachprobe(self, zeilen, sprache):
        """Nothing of the other language. The lines of processes are left out: their commands are not ours."""
        bild = "\n".join(z for z in zeilen if not re.match(r"[│ ] *\d+ \S+ .*\d[KMGT] ", z))
        fremd = (DEUTSCH if sprache == "en" else ENGLISCH).search(bild)
        self.assertIsNone(fremd, f"{fremd}\n{bild}")

    def rahmenprobe(self, schirm, breite):
        for zeile in schirm[1:-1]:
            self.assertLessEqual(len(zeile), breite)
            if zeile[:1] in ("╭", "│", "╰"):
                self.assertEqual(len(zeile), breite, "\n".join(schirm))
                self.assertIn(zeile[-1], "│╮╯┃", "\n".join(schirm))

    def tabellenprobe(self, schirm, baum=False):
        """Every value ends below the end of its title, and the command begins below its title."""
        bild, kopf = "\n".join(schirm), titelzeile(schirm)
        titel = schirm[kopf]
        zeilen = []
        for zeile in schirm[kopf + 1:-1]:
            if not re.match(r"[│ ] *\d+ ", zeile):
                break
            zeilen.append(zeile)
        self.assertTrue(zeilen, bild)
        spalten = list(re.finditer(r"[^\s│┃]+", titel))
        befehl = spalten[-1].start()
        self.assertIn(spalten[-1][0], ("COMMAND", "BEFEHL"), bild)
        for zeile in zeilen:
            for spalte in spalten[:-1]:
                if spalte[0] in ("USER", "NUTZER"):
                    self.assertEqual(zeile[spalte.start() - 1], " ", bild)
                    self.assertNotEqual(zeile[spalte.start()], " ", bild)
                else:
                    self.assertEqual(zeile[spalte.end()], " ", f"{spalte[0]}\n{bild}")
            self.assertEqual(zeile[befehl - 1], " ", bild)
            if not baum:
                self.assertNotEqual(zeile[befehl], " ", bild)

    def rundgang(self, tui, sprache, breite):
        de = sprache == "de"

        def seite(tasten, muster, tabelle=False, baum=False):
            tui.tasten(tasten, 0)
            schirm = self.bis(tui, muster)
            self.rahmenprobe(schirm, breite)
            if tabelle:
                self.tabellenprobe(schirm, baum)
            return schirm

        prozesse, sortiert = ("Prozesse", "nach") if de else ("Processes", "Sort:")
        schirm = seite(["Home"], f"{prozesse} ─ {sortiert} ", True)
        self.sprachprobe(schirm[titelzeile(schirm) - 1:titelzeile(schirm) + 1], sprache)
        seite(["m"], f"{prozesse} ─ {sortiert} RAM", True)
        seite(["t"], f"{prozesse} ─ {'Baum' if de else 'Tree'}", True, True)
        seite(["t"], f"{prozesse} ─ {sortiert} RAM", True)
        seite(["p"], f"{prozesse} ─ {sortiert} CPU", True)
        seite(["/", "s", "y", "s", "Enter"], r"Filter: sys ─", True)
        seite(["Esc", "Esc"], f"{prozesse} ─ {sortiert} CPU ─ 1 ", True)

        schirm = seite(["s"], "Sortieren nach" if de else "Sort by")
        self.assertRegex("\n".join(schirm), "CPU")
        tui.tasten(["Esc"], 0.06)
        schirm = seite(["e"], r"\[x\] " + ("automatisch" if de else "automatic"))
        tui.tasten(["Esc"], 0.06)
        self.bis(tui, r"  \? (Hilfe|Help) ")

        schirm = seite(["Enter"], "Rechenzeit" if de else "CPU time")
        self.assertRegex("\n".join(schirm), r"(Prozess|Process) \d+ ─")
        tui.tasten(["Esc"], 0.06)
        seite([], f"{prozesse} ─ {sortiert} CPU", True)

        schirm = seite(["6"], "Speicher \\+ Netz" if de else "Memory \\+ Network")
        self.sprachprobe(schirm[:-1], sprache)
        self.sprachprobe(schirm[-1:], sprache)
        ziffern = SEITENLEISTE.findall(schirm[0])
        tui.tasten(["Esc"], 0.06)

        schirm = seite(["?"], "─ (Hilfe|Help) ─|■? ?(Hilfe|Help) ─")
        self.assertRegex(self.bild(tui), "(Ansichten|Views)")
        text = list(schirm)
        for _ in range(8):
            tui.tasten(["PgDn"], 0.03)
            neu = tui.schirm()
            text += neu
        self.sprachprobe(text, sprache)
        angabe = re.search(r"│ ([\d][\d, -]*\d) {2,}", "\n".join(text))[1]
        genannt = []
        for teil in angabe.split(","):
            von, _strich, bis = teil.strip().partition("-")
            genannt += map(str, range(int(von), int(bis or von) + 1))
        self.assertEqual(genannt, ziffern)
        tui.tasten(["Esc"], 0.06)

    def test_tour(self):
        laeufe = []
        for maschine in MASCHINEN:
            for sprache in "en", "de":
                wurzel = self.baue(maschine)
                laeufe.append((maschine, sprache, wurzel, self.tui(wurzel, *GROESSEN[0], sprache)))
        self.nebeneinander(laeufe, self.pruefe)

    def pruefe(self, _maschine, sprache, wurzel, tui):
        self.assertTrue(tui.warte_auf_bild(), tui.ausgabe[-2000:])
        for breite, hoehe in GROESSEN:
            if (breite, hoehe) != (tui.breite, tui.hoehe):
                tui.groesse(breite, hoehe, 0.15)
            self.rundgang(tui, sprache, breite)
        self.assertEqual(self.eingriffe(wurzel), [], "looking around changes nothing")

        # Signal, priority and CPUs reach the log of the fixture and nothing else
        self.bis(tui, r"  \? (Hilfe|Help) ")
        tui.tasten(["Home"], 0.05)
        schirm = self.bis(tui, " PID ")
        pid = re.search(r"\d+", schirm[titelzeile(schirm) + 1])[0]
        tui.tasten(["x"], 0)
        self.bis(tui, f"(Signal an|Signal to) {pid} ")
        tui.tasten(["Enter"], 0)
        self.bis(tui, "SIGTERM (gesendet|sent)")
        tui.tasten(["]"], 0)
        self.bis(tui, r": Nice -?\d+")
        tui.tasten(["a"], 0)
        self.bis(tui, "(Auf diese CPUs festlegen|Run only on these CPUs)")
        tui.tasten(["0", "Enter"], 0)
        self.bis(tui, "(läuft jetzt auf CPU|now runs on CPU) 0")
        aktionen = self.eingriffe(wurzel)
        self.assertEqual(aktionen[0], ("signal", pid, "15"))
        self.assertEqual({a[0] for a in aktionen}, {"signal", "setze_nice", "setze_affinitaet"})
        self.assertIn(pid, [a[1] for a in aktionen if a[0] == "setze_nice"])
        self.assertIn(("setze_affinitaet", pid, "0"), aktionen)
        self.assertEqual(fake.schreibfolge(wurzel), [], "nothing was written to the hardware")
        self.gut(tui, wurzel)


class Verhalten(Lauf):
    def offen(self, maschine, breite=120, hoehe=40, sprache="en", **umgebung):
        self.wurzel = self.baue(maschine)
        tui = self.tui(self.wurzel, breite, hoehe, sprache, **umgebung)
        self.assertTrue(tui.warte_auf_bild(), tui.ausgabe[-2000:])
        self.bis(tui, " PID ")
        return tui

    def test_view_is_kept_and_only_the_view(self):
        """Settings of others, even unknown ones, stay as they are."""
        wurzel = self.wurzel = self.baue("amd_radeon_corsair")
        ordner = f"{wurzel}/fake/tui-config/cpuinfo"
        os.makedirs(ordner)
        tui = self.tui(wurzel, 120, 40)
        self.assertTrue(tui.warte_auf_bild())
        tui.tasten(["m"], 0)
        self.bis(tui, "Sort: RAM")
        vorher = self.einstellungen(wurzel)
        vorher["cooling"]["devices"]["test:1"] = {"name": "Mine", "later": 7}
        vorher["stress"]["later"] = [1]
        with open(f"{ordner}/config.json", "w", encoding="utf-8") as datei:
            json.dump(vorher, datei)
        tui.tasten(["t", "h", "o", "d"], 0.1)
        tui.tasten(["e"], 0)
        self.bis(tui, "automatic, by the width")
        tui.tasten(["Down", "Down", "Enter", "Esc"], 0.1)
        nachher = self.einstellungen(wurzel)
        self.gut(tui, wurzel)
        ansicht = nachher.pop("ui")
        alt = vorher.pop("ui")
        self.assertEqual(nachher, vorher)
        self.assertEqual((ansicht["tree"], ansicht["threads"], ansicht["kernel_threads"], ansicht["full_path"]),
                         tuple(not alt[name] for name in ("tree", "threads", "kernel_threads", "full_path")))
        self.assertIn("eltern", ansicht["columns"])
        self.assertEqual(ansicht["mask_secrets"], alt["mask_secrets"])
        self.assertEqual(self.eingriffe(wurzel), [], "the service is not woken for a view")

    def details(self, tui, pid):
        """All lines of the details page"""
        tui.tasten(["/", *str(pid), "Enter", "Enter"], 0.05)
        zeilen = self.bis(tui, f"Process {pid} ─")
        for _ in range(4):
            tui.tasten(["PgDn"], 0.05)
            zeilen = zeilen + tui.schirm()
        tui.tasten(["Esc", "Esc"], 0.06)
        return "\n".join(zeilen)

    def test_secrets_are_hidden(self):
        tui = self.offen("amd_radeon_corsair")
        text = self.details(tui, 2301)
        self.assertIn("EXAMPLE_API_KEY=***", text)
        self.assertIn("mask_secrets", text)
        text += self.details(tui, 2345)
        self.assertIn("--password ***", text)
        self.assertNotIn("not-a-real", text)
        self.gut(tui, self.wurzel)

    def test_secrets_on_request(self):
        wurzel = self.wurzel = self.baue("amd_radeon_corsair")
        ordner = f"{wurzel}/fake/tui-config/cpuinfo"
        os.makedirs(ordner)
        with open(f"{ordner}/config.json", "w", encoding="utf-8") as datei:
            json.dump({"version": 2, "ui": {"mask_secrets": False}}, datei)
        tui = self.tui(wurzel, 120, 40)
        self.assertTrue(tui.warte_auf_bild())
        self.bis(tui, " PID ")
        text = self.details(tui, 2301)
        self.assertIn("EXAMPLE_API_KEY=not-a-real-key", text)
        self.assertNotIn("***", text)
        self.gut(tui, wurzel)

    def test_marked_processes_and_wrong_cpus(self):
        tui = self.offen("vm_bare")
        tui.tasten(["Home", "Space", "Space", "x"], 0.05)
        self.bis(tui, "Signal to 2 marked processes")
        tui.tasten(["Down", "Enter"], 0.05)
        self.bis(tui, "2 processes: SIGKILL sent")
        self.assertEqual([(a[0], a[2]) for a in self.eingriffe(self.wurzel)], [("signal", "9")] * 2)
        for eingabe, antwort in ("4096", "This machine has no CPU 4096, only 0"), ("a", "Please enter CPUs like this"):
            tui.tasten(["a", *eingabe, "Enter"], 0.03)
            self.bis(tui, antwort)
        self.assertEqual(len(self.eingriffe(self.wurzel)), 2)
        self.gut(tui, self.wurzel)

    def test_columns_of_this_machine(self):
        """Without a GPU and without a power meter there are no such columns, menu entries or keys."""
        tui = self.offen("vm_bare", 250, 70)
        kopf = self.bis(tui, " PID ")
        titel = kopf[titelzeile(kopf)].split()
        self.assertIn("RAM%", titel)
        for name in "GPU%", "VRAM", "WATT":
            self.assertNotIn(name, titel)
        tui.tasten(["s"], 0)
        self.assertNotRegex("\n".join(self.bis(tui, "Sort by")), "VRAM|Watts")
        tui.tasten(["Esc", "w"], 0.1)
        self.bis(tui, "does not measure its power")
        tui.tasten(["?"], 0)
        text = "\n".join(self.bis(tui, "Directly:"))
        self.assertIn("P CPU%, M RAM, Z TIME", text)
        self.gut(tui, self.wurzel)

    def test_help_names_the_keys_of_the_cooling_page(self):
        """The bottom line of the page, line by line, against the help."""
        laeufe = []
        for maschine in MASCHINEN:
            wurzel = self.baue(maschine)
            laeufe.append((maschine, "en", wurzel, self.tui(wurzel, 250, 70)))
        self.nebeneinander(laeufe, self.kuehltasten)

    def kuehltasten(self, maschine, _sprache, wurzel, tui):
        self.bis(tui, " PID ")
        tui.tasten(["?"], 0)
        hilfe = "\n".join(self.bis(tui, "Views"))
        teil = re.search(r"│ Cooling page +│\n(.*?)\n│ +│\n", hilfe, re.S)
        genannt = set(re.findall(r"^│ (↑ ↓|← →|[A-Z])  ", teil[1], re.M)) if teil else set()
        tui.tasten(["Esc", "5"], 0.1)
        da = set()
        if "5 Cooling" in tui.schirm()[0]:
            tui.tasten(["u"], 0.1)          # everything, also what is not connected
            for _ in range(25):
                fuss = tui.schirm()[-1]
                da |= {taste for taste, name in (
                    ("↑ ↓", "↑↓ Select"), ("← →", "←→ Change"), ("S", "S Source"), ("P", "P Pump or fan"),
                    ("I", "I Identify"), ("N", "N Name"), ("A", "A auto")) if name in fuss}
                tui.tasten(["Down"], 0.05)
            tui.tasten(["u"], 0.15)
            if "U all" in tui.schirm()[-1]:
                da.add("U")
        self.assertEqual(genannt, da, hilfe)
        self.assertEqual("← →" in da, maschine in ("intel_nvidia_kraken", "amd_radeon_corsair"))
        self.assertEqual(bool(da), maschine not in ("server_multi_gpu", "vm_bare"), "no fans that anything can read")
        self.gut(tui, wurzel)


class Geheimnisse(unittest.TestCase):
    def test_names(self):
        from cpuinfo.ui.details import ist_geheim
        for name in ("API_KEY", "EXAMPLE_API_KEY", "--password", "authToken", "DB_PASSWORD", "client-secret", "PGPASSWORD",
                     "AWS_SECRET_ACCESS_KEY", "HF_TOKEN"):
            self.assertTrue(ist_geheim(name), name)
        for name in ("PWD", "OLDPATH", "HOME", "--no-password", "SSH_AUTH_SOCK", "PASSWORD_FILE", "--key-file", "KEYBOARD",
                     "--max-tokens", "MONKEY", "TOKENIZERS"):
            self.assertFalse(ist_geheim(name), name)

    def test_arguments(self):
        from cpuinfo.ui.details import verdecke_argumente
        for args, ergebnis in (
                ("x --password geheim -v", "x --password *** -v"), ("x --api-key=geheim", "x --api-key=***"),
                ("mysql -u root -pgeheim db", "mysql -u root -p*** db"), ("/usr/bin/sshpass -p geheim ssh a", None),
                ("curl -u name:geheim https://a", "curl -u name:*** https://a"),
                ("x https://name:geheim@host/a", "x https://name:***@host/a"), ("env TOKEN=geheim x", "env TOKEN=*** x"),
                ("x --port 8080 --model a.gguf -p 1", "x --port 8080 --model a.gguf -p 1"),
                ("x --password --verbose a", "x --password --verbose a")):
            text = " ".join(verdecke_argumente(args.split()))
            self.assertNotIn("geheim", text)
            if ergebnis is not None:
                self.assertEqual(text, ergebnis)

    def test_variables(self):
        from cpuinfo.ui.details import verdecke_variable
        for zeile, ergebnis in (
                ("DB_PASSWORD=a b=c", "DB_PASSWORD=***"), ("PATH=/usr/bin:/bin", "PATH=/usr/bin:/bin"), ("LEER=", "LEER="),
                ("URL=postgres://u:geheim@h/db", "URL=postgres://u:***@h/db"), ("API_TOKEN=", "API_TOKEN="),
                ("OPTS=--password geheim --port 1", "OPTS=--password *** --port 1"), ("PWD=/home/a", "PWD=/home/a"),
                ("DSN=host=h password=geheim user=u", "DSN=host=h password=*** user=u"), ("ohne", "ohne")):
            self.assertEqual(verdecke_variable(zeile), ergebnis)


@unittest.skipUnless(LINUX, "needs /proc of a fixture")
class Liste(fake.Maschine):
    """The list logic without a terminal"""
    MASCHINE = "amd_radeon_corsair"

    def setUp(self):
        super().setUp()
        from cpuinfo import config, i18n
        i18n.setze_sprache("en")
        self.addCleanup(i18n.setze_sprache, "en")
        from cpuinfo.ui.proclist import Prozessliste
        self.liste = Prozessliste()
        self.liste.cfg = config.laden()
        self.liste.stufe = 0
        self.liste.melden = lambda text, sekunden=0: self.meldungen.append(text)
        self.meldungen = []
        self.liste.werte = SimpleNamespace(prozesse=SimpleNamespace(alle={}), gpus=[SimpleNamespace(hat_prozesse=True)],
                                           strom=SimpleNamespace(joule={}), gpu_watt=None)
        self.liste._init_prozessliste()

    def prozess(self, pid, befehl="x", **werte):
        eigen = dict(pid=pid, haupt=pid, eltern=1, befehl=befehl, befehl_klein=befehl.lower(), programm=(0, len(befehl)),
                     nutzer="alex", uid=1000, status="S", kernel=False, cpu=0.0, ram=0, shr=None, lesen=None,
                     schreiben=None, gpu=0.0, vram=0, gpu_gemessen=False, gpu_nr=0, nice=0, lebt=lambda: True)
        eigen.update(werte)
        p = self.liste.werte.prozesse.alle[pid] = SimpleNamespace(**eigen)
        return p

    def pids(self):
        self.liste.liste_bauen()
        return [p.pid for p, _linien in self.liste.liste]

    def test_order(self):
        self.prozess(3, "Beta", shr=5, cpu=1.0)
        self.prozess(2, "alpha", lesen=7.0)
        self.prozess(4, "gamma", cpu=1.0)
        self.assertEqual(self.pids(), [3, 4, 2])
        for spalte, folge in ("shr", [3, 2, 4]), ("lesen", [2, 3, 4]), ("befehl", [2, 3, 4]), ("watt", [3, 4, 2]):
            self.liste.sortierung = spalte
            self.assertEqual(self.pids(), folge, spalte)
        self.liste.filter = "BET"
        self.assertEqual(self.pids(), [3])

    def test_cells(self):
        from cpuinfo.ui.tables import SPALTEN
        p = self.prozess(5, gpu_nr=1, vram=2**30)
        self.assertEqual([SPALTEN[s].text(p) for s in ("shr", "lesen", "schreiben")], ["-"] * 3)
        self.assertEqual(SPALTEN["gpu"].text(p), "", "not measured is not 0 %")
        p.gpu_gemessen = True
        self.assertEqual(SPALTEN["gpu"].text(p), "0")

    def test_titles_fit(self):
        from cpuinfo import i18n
        from cpuinfo.ui.tables import SPALTEN
        for sprache in "en", "de":
            i18n.setze_sprache(sprache)
            for name, spalte in SPALTEN.items():
                if spalte.breite:
                    self.assertLessEqual(len(i18n.uebersetze(spalte.titel)), abs(spalte.breite), (sprache, name))

    def test_no_permission_and_gone(self):
        from cpuinfo import host

        def verboten(_p):
            raise PermissionError

        p = self.prozess(6, "x", nutzer="root")
        with mock.patch.object(host, "uid", return_value=1000):
            self.liste.anwenden([p], verboten, lambda: "ok")
        self.assertRegex(self.meldungen[-1], r"^no permission for 6 \(root\), start this instead: sudo .*cpuinfo")
        p.lebt = lambda: False
        self.liste.anwenden([p], verboten, lambda: "ok")
        self.assertEqual(self.meldungen[-1], "6 is no longer running")


if __name__ == "__main__":
    unittest.main()
