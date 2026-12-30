"""The live view starts in a terminal, survives a walk through its pages and ends cleanly."""

from __future__ import annotations

import os
import signal
import sys
import time
import unittest

from . import REPO, fake
from .tui import Tui

LINUX = sys.platform.startswith("linux")
MASCHINEN = "intel_nvidia_kraken", "amd_radeon_corsair", "laptop_igpu_dgpu", "server_multi_gpu", "arm_sbc", "vm_bare"
# No load key and no signal or renice key: nothing here may act on the machine.
FOLGE = "1 2 3 4 5 6 0 ? ? c k 0 t t s Esc / a b Esc Enter Esc q".split()


class Lauf(unittest.TestCase):
    """Helpers: start on a fixture, end with 'q', and the checks that hold for every run."""

    def baue(self, maschine) -> str:
        wurzel = fake.baue(maschine)
        self.addCleanup(fake.loesche, wurzel)
        return wurzel

    def tui(self, wurzel, breite=80, hoehe=24, **umgebung) -> Tui:
        umgebung = {"CPUINFO_ROOT": wurzel, "CPUINFO_LANG": "en", **umgebung}
        return Tui(breite, hoehe, umgebung=umgebung)

    def warte_auf_bild(self, tui):
        self.assertTrue(tui.warte_auf_bild(), f"no screen within the time limit:\n{tui.ausgabe[-2000:]}")

    def gut(self, tui, code=0):
        """The program ends by itself, with that code and without a traceback."""
        ist = tui.ende()
        self.assertNotIn("Traceback", tui.ausgabe, tui.ausgabe[-3000:])
        self.assertFalse(tui.abgewuergt, "the program did not end:\n" + "\n".join(tui.schirm()))
        self.assertEqual(ist, code, tui.ausgabe[-3000:])


class Maschinen(Lauf):
    """Every page on every machine, small and large, with a change of the size in between. One class per machine
    below, so that tools/checks.sh runs them side by side."""
    MASCHINE = ""

    def rundgang(self, sprache):
        wurzel = self.baue(self.MASCHINE)
        with self.tui(wurzel, CPUINFO_STRICT_UI="1", CPUINFO_LANG=sprache) as tui:
            self.warte_auf_bild(tui)
            tui.tasten(FOLGE[:-1], 0.1)
            klein = tui.schirm()
            tui.groesse(140, 45)
            tui.groesse(200, 60)
            tui.tasten(FOLGE[:-1], 0.1)
            gross = tui.schirm()
            tui.tasten(["q"])
            self.gut(tui)
        for schirm, breite in (klein, 80), (gross, 200):
            self.assertTrue(schirm[0].strip() and schirm[-1].strip(), "\n".join(schirm))
            self.assertRegex(schirm[0], r"\d\d:\d\d:\d\d$")
            self.assertLessEqual(max(map(len, schirm)), breite)
        arten = {aktion[0] for aktion in fake.aktionen(wurzel)}
        self.assertLessEqual(arten, {"lade_bibliothek", "verbinde"}, "nothing but the NVML load and LLM queries")
        self.assertEqual(fake.schreibfolge(wurzel), [])


for _maschine in MASCHINEN:
    _name = "Maschine_" + _maschine
    globals()[_name] = unittest.skipUnless(LINUX, "needs a Linux pty")(type(_name, (Maschinen,), {
        "MASCHINE": _maschine, "__module__": __name__, "__qualname__": _name,
        "test_english": lambda self: self.rundgang("en"), "test_german": lambda self: self.rundgang("de")}))


@unittest.skipUnless(LINUX, "needs a Linux pty")
class EchteMaschine(Lauf):
    def test_this_machine(self):
        """Without a fixture: the machine that runs the tests, whatever it has."""
        with Tui(100, 30) as tui:
            self.warte_auf_bild(tui)
            tui.tasten(FOLGE, 0.1)
            self.gut(tui)


@unittest.skipUnless(LINUX, "needs a Linux pty")
class Terminals(Lauf):
    """Sizes, character sets and terminal types."""

    def kurz(self, breite=80, hoehe=24, maschine="arm_sbc", **umgebung):
        """Some pages, then the last screen."""
        with self.tui(self.baue(maschine), breite, hoehe, **umgebung) as tui:
            self.warte_auf_bild(tui)
            tui.tasten(["1", "6", "0", "?", "0"], 0.1)
            schirm = tui.schirm()
            tui.tasten(["q"])
            self.gut(tui)
        return schirm

    def test_tiny_windows(self):
        self.assertIn("window too small", " ".join(self.kurz(20, 5)))
        self.assertIn("window too small", " ".join(self.kurz(39, 30)))

    def test_small_windows(self):
        for groesse in (40, 10), (60, 15):
            with self.subTest(groesse=groesse):
                self.assertNotIn("too small", " ".join(self.kurz(*groesse, maschine="server_multi_gpu")))

    def test_more_cores_than_lines(self):
        """The box of the CPU gives way to the processes and never runs into the footer."""
        with self.tui(self.baue("server_multi_gpu"), 40, 10) as tui:
            self.warte_auf_bild(tui)
            tui.warte(0.5)
            schirm = tui.schirm()
            tui.tasten(["q"])
            self.gut(tui)
        self.assertRegex(schirm[-1], r"^  \? Help .*Q Quit$")
        self.assertRegex("\n".join(schirm), r"PID .*\n +\d+ ")

    def test_message_about_a_missing_page(self):
        with self.tui(self.baue("vm_bare")) as tui:
            self.warte_auf_bild(tui)
            tui.tasten(["3"])
            self.assertIn("No llama-server is running.", " ".join(tui.schirm()))
            tui.tasten(["6"])
            self.assertNotIn("No llama-server is running.", " ".join(tui.schirm()))
            tui.tasten(["q"])
            self.gut(tui)

    def test_c_locale(self):
        """LC_ALL=C: frames by way of C.UTF-8, or ASCII where the system does not have it."""
        self.assertRegex(" ".join(self.kurz(LC_ALL="C", LANG="C")), "[─-]{10}")

    def test_latin1_locale(self):
        self.kurz(LC_ALL=None, LC_CTYPE=None, LANG="en_US.ISO-8859-1")

    def test_linux_console(self):
        schirm = "".join(self.kurz(TERM="linux"))
        self.assertIn("─", schirm)
        self.assertFalse(set("╭╮╰╯━╾▁▂▃▅▆▇") & set(schirm), "characters the console font lacks")

    def test_old_terminal(self):
        self.kurz(TERM="vt100")

    def test_unknown_terminal_is_taken_for_xterm(self):
        self.kurz(TERM="no-such-terminal")

    def test_no_terminal_control(self):
        """TERM=dumb or no TERM at all: the values once, and why."""
        for term in "dumb", None:
            with self.subTest(term=term), self.tui(self.baue("vm_bare"), TERM=term) as tui:
                self.gut(tui)
                self.assertIn("The live view needs a real terminal", " ".join(tui.ausgabe.split()))
                self.assertIn("QEMU Virtual CPU", tui.ausgabe)


@unittest.skipUnless(LINUX, "needs a Linux pty")
class Signale(Lauf):
    def test_silent_terminal_costs_time_once(self):
        """A terminal that does not answer the question about its background: remembered for the next start."""
        wurzel = self.baue("vm_bare")
        zustand = os.path.join(wurzel, "home-of-this-test")
        dauer = []
        for _nummer in range(2):
            beginn = time.monotonic()
            with Tui(80, 24, antworten=False, umgebung={"CPUINFO_ROOT": wurzel, "XDG_CACHE_HOME": zustand,
                                                        "XDG_STATE_HOME": zustand}) as tui:
                self.warte_auf_bild(tui)
                dauer.append(time.monotonic() - beginn)
                tui.tasten(["q"], 0)
                self.gut(tui)
        self.assertLess(dauer[1], dauer[0] - 0.5, dauer)

    def test_termination_resets_the_terminal(self):
        for nummer in signal.SIGTERM, signal.SIGHUP:
            with self.subTest(signal=nummer), self.tui(self.baue("vm_bare")) as tui:
                self.warte_auf_bild(tui)
                tui.warte(0.8)
                beginn = time.monotonic()
                os.kill(tui.pid, nummer)        # our own child
                self.gut(tui)
                self.assertLess(time.monotonic() - beginn, 2)
                for folge in "\x1b[?1049l", "\x1b[?1004l":
                    self.assertIn(folge, tui.ausgabe[-400:])

    def test_stop_and_continue(self):
        """Ctrl+Z and fg in a shell with job control; the kernel stops no program that has none above it."""
        umgebung = {"CPUINFO_ROOT": self.baue("vm_bare"), "CPUINFO_LANG": "en"}
        shell = f"{sys.executable} -m cpuinfo; echo HELD; read zeile; fg; exit $?"
        with Tui(80, 24, umgebung=umgebung, befehl=["bash", "-mc", shell]) as tui:
            self.warte_auf_bild(tui)
            tui.warte(0.8)
            laenge = len(tui.ausgabe)
            tui.sende("\x1a")
            self.assertTrue(tui.warte_auf("HELD", 3), "it does not stop")
            self.assertRegex(tui.ausgabe[laenge:], r"\x1b\[\?1049l[\s\S]*HELD", "the terminal is given back first")
            laenge = len(tui.ausgabe)
            tui.sende("\r")
            tui.warte(0.8)
            self.assertIn("\x1b[?1049h", tui.ausgabe[laenge:])
            self.assertIn("QEMU", " ".join(tui.schirm()))
            tui.tasten(["q"])
            self.gut(tui)


@unittest.skipUnless(LINUX, "needs a Linux pty")
class Start(Lauf):
    def test_downloaded_file(self):
        """The archive runs without being installed and says once more how to install it."""
        import shutil
        import subprocess
        import tempfile
        ordner = tempfile.mkdtemp(prefix="cpuinfo-pyz-")
        self.addCleanup(shutil.rmtree, ordner, ignore_errors=True)
        datei = os.path.join(ordner, "cpuinfo.pyz")
        subprocess.run([sys.executable, os.path.join(REPO, "tools", "build.py"), "--out", datei], check=True,
                       stdout=subprocess.DEVNULL, timeout=60)
        with Tui(120, 30, umgebung={"CPUINFO_ROOT": self.baue("arm_sbc"), "CPUINFO_LANG": "en", "PYTHONPATH": None},
                 befehl=[sys.executable, datei]) as tui:
            self.warte_auf_bild(tui)
            tui.warte(0.5)
            hinweis = f"not installed: python3 {datei} --install"
            self.assertIn(hinweis, " ".join(tui.schirm()))
            tui.tasten(["q"])
            self.gut(tui)
            self.assertIn(hinweis, tui.ausgabe[-200:])

    def test_fans_left_over_from_a_killed_service(self):
        """They go back to automatic at the start, by a process of its own."""
        import json
        wurzel = self.baue("amd_radeon_corsair")
        umgebung = fake.umgebung(wurzel)
        boot = self.lies(wurzel + "/proc/sys/kernel/random/boot_id")
        chip = next(os.path.join("/sys/class/hwmon", n) for n in os.listdir(wurzel + "/sys/class/hwmon")
                    if self.lies(f"{wurzel}/sys/class/hwmon/{n}/name") == "nct6798")
        ordner = os.path.realpath(wurzel + chip)[len(os.path.realpath(wurzel)):]
        geraet = os.path.dirname(os.path.dirname(ordner))
        with open(wurzel + ordner + "/pwm1_enable", "w") as datei:
            datei.write("1\n")
        eintrag = {"device": "nct6798@nct6775.656", "backend": "hwmon", "hwmon_name": "nct6798", "device_path": geraet,
                   "nr": 1, "fremd": False, "gelesen": {"enable": 5, "pwm": 97}, "ziel": [["pwm1_enable", "5"]],
                   "sonst": [["pwm1", "255"]]}
        with open(os.path.join(umgebung["CPUINFO_STATE_DIR"], "fan-state.json"), "w") as datei:
            json.dump({"boot_id": boot, "channels": [eintrag]}, datei)
        with self.tui(wurzel, CPUINFO_STATE_DIR=umgebung["CPUINFO_STATE_DIR"]) as tui:
            self.warte_auf_bild(tui)
            tui.warte(0.5)
            self.assertIn("was returned to automatic", " ".join(tui.schirm()))
            tui.tasten(["q"])
            self.gut(tui)
        # With a fixture root the live view only notes the call, so it is made here
        aufrufe = [a for a in fake.aktionen(wurzel) if a[0] == "starte"]
        self.assertEqual([a[-1] for a in aufrufe], ["--restore-fans"])
        self.assertEqual(fake.schreibfolge(wurzel), [], "the live view itself never writes")
        self.assertEqual(fake.starte(wurzel, "--restore-fans")[0], 0)
        self.assertEqual(fake.schreibfolge(wurzel), [(ordner + "/pwm1_enable", "5")])

    @staticmethod
    def lies(pfad) -> str:
        with open(pfad) as datei:
            return datei.read().strip()


def klick(x, y, knopf=0) -> str:
    """Press and release as xterm reports them; knopf 64 and 65 are the wheel."""
    druck = f"\x1b[<{knopf};{x + 1};{y + 1}"
    return druck + "M" + (druck + "m" if knopf < 64 else "")


@unittest.skipUnless(LINUX, "needs a Linux pty")
class Bedienung(Lauf):
    """What the keys and the mouse do, read from the screen."""

    def zeile(self, tui, text) -> int:
        """Number of the first line with that text."""
        schirm = tui.schirm()
        for nummer, zeile in enumerate(schirm):
            if text in zeile:
                return nummer
        self.fail(f"{text!r} is not on the screen:\n" + "\n".join(schirm))

    def offen(self, maschine="arm_sbc"):
        tui = self.tui(self.baue(maschine), 120, 40)
        self.addCleanup(tui.schliessen)
        tui.start()
        self.warte_auf_bild(tui)
        tui.warte(0.8)
        return tui

    def test_details(self):
        """Enter and a double click open them, Enter, Esc and 0 lead back."""
        tui = self.offen()
        for zurueck in "Enter", "Esc", "0":
            tui.tasten(["Home", "Down", "Enter"])
            self.zeile(tui, "/usr/lib/systemd/systemd-journald")
            self.assertNotIn("CPU Radxa", " ".join(tui.schirm()))
            tui.tasten([zurueck])
            self.zeile(tui, "CPU Radxa")
        y = self.zeile(tui, "sshd")
        tui.tasten([klick(30, y)] * 2, 0.05)
        tui.warte(0.3)
        self.assertNotIn("CPU Radxa", " ".join(tui.schirm()))
        self.zeile(tui, "/usr/sbin/sshd")
        tui.tasten(["Esc", "q"])
        self.gut(tui)

    def test_mouse(self):
        tui = self.offen("intel_nvidia_kraken")
        tui.tasten([klick(5, 2)])                                       # a box opens its page
        self.zeile(tui, "Threads")
        self.assertIn("5 Cooling", tui.schirm()[0])
        tui.tasten([klick(tui.schirm()[0].index("Memory") + 2, 0)])     # a tab
        self.zeile(tui, "/boot/efi")
        tui.tasten(["0"])
        kopf = self.zeile(tui, "PID ")
        tui.tasten([klick(4, kopf)])                                    # a column title sorts
        vorher = tui.schirm()[self.zeile(tui, "Processes ─")]
        tui.tasten([klick(30, kopf + 2, 65)])                           # the wheel moves the selection
        self.assertNotEqual(tui.schirm()[self.zeile(tui, "Processes ─")], vorher)
        tui.tasten([klick(tui.schirm()[-1].index("Quit") + 1, 39)])
        self.gut(tui)

    def test_help_and_back(self):
        tui = self.offen()
        tui.tasten(["6", "?"])
        self.zeile(tui, "─ Help ─")
        tui.tasten(["?"])
        self.assertIn("6 Memory", tui.schirm()[0], "back to the page it was called from")
        tui.tasten(["Tab"])
        self.zeile(tui, "CPU Radxa")
        tui.tasten(["Tab"])
        self.zeile(tui, "Threads")
        tui.tasten(["q"])
        self.gut(tui)

    def test_filter_and_menus(self):
        tui = self.offen()
        tui.tasten(["/", "s", "s", "h", "d", "Enter"], 0.1)
        self.zeile(tui, "sshd")
        self.assertNotIn("NetworkManager", " ".join(tui.schirm()))
        tui.tasten(["Esc"])
        self.zeile(tui, "NetworkManager")
        for taste in "s", "e", "u", "x":
            tui.tasten([taste])
            self.assertRegex(" ".join(tui.schirm()), "Enter (choose|on/off), Esc")
            tui.tasten(["Esc"])
        tui.tasten(["q"])
        self.gut(tui)


def kinder(pid) -> list:
    """Real child processes of a process, read from the real /proc."""
    gefunden = []
    try:
        for faden in os.listdir(f"/proc/{pid}/task"):
            with open(f"/proc/{pid}/task/{faden}/children") as datei:
                gefunden += datei.read().split()
    except OSError:
        pass
    return gefunden


@unittest.skipUnless(LINUX, "needs a Linux pty")
class AufDerFixture(Lauf):
    """On a fixture root the keys that act on processes and the load key leave lines in fake/actions.log
    and do nothing else: no signal, no renice, no affinity change, no forked load process."""
    MASCHINE = "intel_nvidia_kraken"

    def setUp(self):
        self.wurzel = self.baue(self.MASCHINE)
        with open(os.path.join(fake.FIXTURES, self.MASCHINE, "pids.txt")) as datei:
            self.pids = set(datei.read().split())

    def test_action_keys_only_reach_the_log(self):
        with Tui(120, 40, umgebung={"CPUINFO_ROOT": self.wurzel}) as tui:
            self.assertTrue(tui.warte_auf_bild(), tui.ausgabe[-2000:])
            self.assertTrue(tui.warte_auf(r"llama-server|gnome-shell|python3"), "no process list:\n" + tui.text()[-2000:])
            tui.warte(0.5)
            tui.tasten(["x", "Enter"])                          # signal menu, first entry: SIGTERM
            tui.tasten(["]"])                                   # one nice step up in priority
            tui.tasten(["a", "\x15", "0-1", "Enter"])           # pin to CPUs 0 and 1
            tui.tasten(["l"])                                   # load on every core: asks for a second L
            self.assertEqual([a for a in fake.aktionen(self.wurzel) if a[0] == "last_start"], [])
            tui.tasten(["l"])
            tui.warte(1.0)
            eigene_kinder = kinder(tui.pid)
            tui.tasten(["l"])                                   # and off again
            tui.tasten(["q"])
            code = tui.ende()
            ausgabe = tui.ausgabe
        self.assertNotIn("Traceback", ausgabe, ausgabe[-3000:])
        self.assertEqual((code, tui.abgewuergt), (0, False), ausgabe[-3000:])
        self.assertEqual(eigene_kinder, [], "the load key forked real processes")

        aktionen = [a for a in fake.aktionen(self.wurzel) if a[0] not in ("lade_bibliothek", "verbinde")]
        arten = [a[0] for a in aktionen]
        self.assertEqual(sorted(set(arten)), ["last_start", "setze_affinitaet", "setze_nice", "signal"], aktionen)

        beendet = [a for a in aktionen if a[0] == "signal" and a[2] == "15"]
        self.assertEqual(len(beendet), 1, aktionen)
        ziel = beendet[0][1]
        self.assertIn(ziel, self.pids, "the signalled process is one of the fixture")
        nett = [a for a in aktionen if a[0] == "setze_nice"]
        self.assertTrue(nett and all(a[2] == nett[0][2] for a in nett), aktionen)
        self.assertLessEqual({a[1] for a in nett}, self.pids)
        fest = [a for a in aktionen if a[0] == "setze_affinitaet"]
        self.assertTrue(fest and all(a[2] == "0,1" for a in fest), aktionen)
        self.assertLessEqual({a[1] for a in fest}, self.pids)

        gestartet = [a[1] for a in aktionen if a[0] == "last_start"]
        self.assertEqual(sorted(map(int, gestartet)), list(range(20)), "one simulated load process per thread")
        gestoppt = [a for a in aktionen if a[0] == "signal" and a[2] == "9"]
        self.assertEqual(len(gestoppt), 20, aktionen)
        self.assertTrue(all(int(a[1]) >= 2**22 for a in gestoppt), "simulated children have numbers no process has")
        # in the order of the keys
        self.assertLess(arten.index("signal"), arten.index("setze_nice"))
        self.assertLess(arten.index("setze_nice"), arten.index("setze_affinitaet"))
        self.assertLess(arten.index("setze_affinitaet"), arten.index("last_start"))

    def gestartet(self, wurzel) -> list:
        return [a for a in fake.aktionen(wurzel) if a[0] == "last_start"]

    def gestoppt(self, wurzel) -> list:
        return [a for a in fake.aktionen(wurzel) if a[0] == "signal" and a[2] == "9"]

    def test_heat_ends_the_load(self):
        """The guard sees the temperature within fractions of a second, on every way to start a load."""
        zone = self.wurzel + "/sys/class/thermal/thermal_zone0"
        with open(zone + "/type") as datei:
            self.assertEqual(datei.read().strip(), "x86_pkg_temp", "the sensor that the guard reads")
        fuehler = zone + "/temp"
        for tasten in ["l", "l"], ["+"], ["c", " "]:
            with self.subTest(tasten=tasten):
                with open(fuehler, "w") as datei:
                    datei.write("46000\n")
                vorher = len(self.gestoppt(self.wurzel))
                with self.tui(self.wurzel, 120, 40) as tui:
                    self.warte_auf_bild(tui)
                    tui.warte(0.7)
                    tui.tasten(tasten, 0.3)
                    self.assertEqual(len(self.gestoppt(self.wurzel)), vorher)
                    self.assertGreater(len(self.gestartet(self.wurzel)), vorher)
                    with open(fuehler, "w") as datei:
                        datei.write("99000\n")
                    tui.warte(0.6)
                    self.assertEqual(len(self.gestoppt(self.wurzel)), len(self.gestartet(self.wurzel)))
                    self.assertIn("99 °C", " ".join(tui.schirm()))
                    tui.tasten(["q"])
                    self.gut(tui)

    def test_load_without_a_sensor_is_a_question(self):
        """A machine that nobody can watch: every key that starts a load asks, and only yes starts it."""
        wurzel = self.baue("vm_bare")
        with self.tui(wurzel, 100, 30) as tui:
            self.warte_auf_bild(tui)
            tui.warte(0.7)
            for tasten in ["l"], ["+"], ["c", " "]:
                tui.tasten(tasten + ["n"])
                self.assertEqual(self.gestartet(wurzel), [], tasten)
            tui.tasten(["l", "Enter"])
            self.assertEqual(self.gestartet(wurzel), [], "Enter is no")
            tui.tasten(["l", "y"], 0.4)
            self.assertEqual(len(self.gestartet(wurzel)), 4)
            self.assertIn("stops after", " ".join(tui.schirm()))
            tui.tasten(["q"])
            self.gut(tui)
        self.assertEqual(len(self.gestoppt(wurzel)), 4, "the end of the program ends the load")


if __name__ == "__main__":
    unittest.main()
