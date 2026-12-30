"""llm.py: question and answer without waiting, speed, options of the command line, log file.

lege_server() and antwort() put a llama-server on any fixture machine; tests/test_tui_llm.py uses them too."""

from __future__ import annotations

import json
import os
import struct
import sys
import types
import unittest
from unittest import mock

from . import fake

LINUX = sys.platform.startswith("linux")


def slot(nummer=0, auftrag=None, geschrieben=0, eingabe=1000, cache=600, gelesen=400, kontext=16384) -> dict:
    """An entry of /slots as llama-server writes it. auftrag None: idle."""
    return {"id": nummer, "id_task": -1 if auftrag is None else auftrag, "n_ctx": kontext,
            "is_processing": auftrag is not None, "n_prompt_tokens": eingabe, "n_prompt_tokens_cache": cache,
            "n_prompt_tokens_processed": gelesen,
            "next_token": [{"has_next_token": True, "has_new_line": False, "n_remain": -1, "n_decoded": geschrieben}]}


def antwort(slots, status="200 OK") -> bytes:
    inhalt = slots if isinstance(slots, bytes) else json.dumps(slots).encode()
    return b"HTTP/1.1 " + status.encode() + b"\r\nContent-Type: application/json\r\n\r\n" + inhalt


def lege_server(wurzel, pid=4000, port=8080, slots=None, protokoll=None, name="qwen3-coder", laeuft=1500) -> None:
    """Adds a running llama-server of the user to a built fixture tree. protokoll: bytes of its log file; laeuft: seconds
    since its start."""
    ordner = f"{wurzel}/proc/{pid}"
    os.makedirs(ordner + "/fd", exist_ok=True)
    with open(f"{wurzel}/proc/uptime") as datei:
        start = int((float(datei.read().split()[0]) - laeuft) * os.sysconf("SC_CLK_TCK"))
    with open(f"{wurzel}/fake/uid") as datei:
        uid = datei.read().strip()
    werte = [1, pid, pid, 0, -1, 4194304, 0, 0, 0, 0, 27000, 1100, 0, 0, 20, 0, 36, 0, start, 126958862336, 1500000]
    befehl = ["/usr/bin/llama-server", "--model", f"/models/{name}-30b-q4_k_m.gguf", "--alias", name, "--port", str(port)]
    dateien = {
        "stat": f"{pid} (llama-server) S {' '.join(map(str, werte + [0] * 14 + [3] + [0] * 13))}\n", "comm": "llama-server\n",
        "statm": "30995816 1500000 20000 3 0 1604808 0\n", "cmdline": "\0".join(befehl) + "\0",
        "status": f"Name:\tllama-server\nUid:\t{uid}\t{uid}\t{uid}\t{uid}\n", "io": "read_bytes: 0\nwrite_bytes: 0\n"}
    for datei_name, text in dateien.items():
        with open(f"{ordner}/{datei_name}", "w") as datei:
            datei.write(text)
    if protokoll is not None:
        with open(f"{ordner}/llama.log", "wb") as datei:
            datei.write(protokoll)
        if not os.path.lexists(ordner + "/fd/2"):
            os.symlink(f"{ordner}/llama.log", ordner + "/fd/2")
    setze_antwort(wurzel, port, [slot(0), slot(1)] if slots is None else slots)


def setze_antwort(wurzel, port, slots) -> None:
    """What the server says from now on; replaced at once, for the program may read it at any time."""
    ziel = f"{wurzel}/fake/llm/{port}.http"
    os.makedirs(os.path.dirname(ziel), exist_ok=True)
    with open(ziel + ".neu", "wb") as datei:
        datei.write(antwort(slots) if isinstance(slots, list) else slots)
    os.replace(ziel + ".neu", ziel)


def zeit(sekunden) -> str:
    """The clock of llama-server's log"""
    return f"{int(sekunden) // 60}.{int(sekunden) % 60:02d}.{round(sekunden % 1 * 1000):03d}.000 "


def anfrage_zeilen(ende, nummer=0, auftrag=7, gelesen=400, lesezeit=0.5, geschrieben=300, schreibzeit=6.0, cache=600,
                   treffer=None, beginn=True) -> str:
    """The lines of a finished request, as the current versions write them"""
    kopf = f"{zeit(ende)}I slot print_timing: id  {nummer} | task {auftrag} | "
    zeilen = [f"{zeit(ende - lesezeit - schreibzeit)}I slot launch_slot_: id  {nummer} | task {auftrag} | processing task"
              ] if beginn else []
    zeilen += [f"{kopf}prompt eval time = {lesezeit * 1000:10.2f} ms / {gelesen:5d} tokens (    1.25 ms per token)",
               f"{kopf}       eval time = {schreibzeit * 1000:10.2f} ms / {geschrieben:5d} tokens (   20.00 ms per token)"]
    if treffer:
        zeilen.append(f"{kopf}draft acceptance = 0.80000 ( {treffer[0]:5d} accepted / {treffer[1]:5d} generated)")
    zeilen.append(f"{zeit(ende)}I slot      release: id  {nummer} | task {auftrag} | stop processing: n_tokens = "
                  f"{cache + gelesen + geschrieben}, truncated = 0")
    return "\n".join(zeilen) + "\n"


class Leitung:
    """A connection whose answer arrives when the test says so. alter: ms since the last data, None: a kernel that
    does not tell."""

    def __init__(self):
        self.daten, self.zu, self.alter = None, False, None

    def sendall(self, daten):
        self.frage = daten

    def setblocking(self, an):
        pass

    def getsockopt(self, ebene, name, laenge):
        if self.alter is None:
            raise OSError("not supported")
        return struct.pack("13I", *[0] * 12, 0)[:52] + struct.pack("I", self.alter())

    def recv(self, n):
        if self.daten is None:
            raise BlockingIOError
        teil, self.daten = self.daten[:n], self.daten[n:]
        return teil

    def close(self):
        self.zu = True


@unittest.skipUnless(LINUX, "the package runs on Linux only")
class MitUhr(fake.Maschine):
    """A server on the smallest machine, with a clock and connections that the test controls."""
    MASCHINE = "vm_bare"

    def setUp(self):
        super().setUp()
        from cpuinfo import host, i18n
        self.addCleanup(i18n.setze_sprache, i18n.SPRACHE)
        i18n.setze_sprache("en")
        self.jetzt, self.leitungen, self.erreichbar = 100.0, [], True
        flicken = mock.patch.object(host, "verbinde", self.verbinde)
        flicken.start()
        self.addCleanup(flicken.stop)

    def verbinde(self, adresse, _frist):
        self.versuche = getattr(self, "versuche", []) + [(adresse, self.jetzt)]
        if not self.erreichbar:
            return None
        self.leitungen.append(Leitung())
        return self.leitungen[-1]

    def server(self, befehl="llama-server -m /m/a.gguf"):
        from cpuinfo.llm import LlmServer
        prozess = types.SimpleNamespace(pid=4000, start=0, befehl=befehl)
        server = LlmServer(prozess, uhr=lambda: self.jetzt)
        self.addCleanup(server.trennen)
        return server


class Abfrage(MitUhr):
    def takt(self, server, daten, sekunden=1.0):
        """A tick as werte.messen() makes it: collect, then ask. The answer to that question is there at once."""
        self.jetzt += sekunden
        server.abholen()
        server.abfragen()
        self.leitungen[-1].daten = antwort(daten)

    def test_speed_is_stable_with_a_tick_of_delay(self):
        """40 tokens/s, each answer is collected one tick after the question."""
        server = self.server()
        for nummer in range(8):
            self.takt(server, [slot(0, 7, geschrieben=40 * (nummer + 1))])
            if nummer >= 2:
                self.assertAlmostEqual(server.summe("schreibtempo"), 40, places=6)
        self.assertEqual((server.lage, server.zustand, server.aktive()), ("", "", 1))
        self.assertEqual(server.slots[0].belegt, 1000 + 40 * 7)

    def test_speed_when_keys_collect_early(self):
        """The kernel knows when the answer came, so it does not matter when it is collected."""
        server = self.server()
        tempi = []
        for nummer in range(12):
            self.jetzt += 1.0
            server.abholen()
            server.abfragen()
            leitung, da = self.leitungen[-1], self.jetzt + 0.01
            leitung.daten = antwort([slot(0, 7, geschrieben=40 * (nummer + 1))])
            leitung.alter = lambda da=da: round((self.jetzt - da) * 1000)
            if nummer % 3 == 1:         # a key
                self.jetzt += 0.2
                server.abholen()
                self.jetzt -= 0.2
            tempi.append(server.summe("schreibtempo"))
        for tempo in tempi[3:]:
            self.assertAlmostEqual(tempo, 40, delta=0.5)

    def test_reading_speed(self):
        server = self.server()
        self.takt(server, [slot(0)])
        for gelesen in 0, 500, 1000, 1500, 1500:
            self.takt(server, [slot(0, 7, eingabe=4000, cache=0, gelesen=gelesen)])
        self.takt(server, [slot(0, 7, eingabe=4000, cache=0, gelesen=2000)])
        self.assertAlmostEqual(server.summe("lesetempo"), 500, places=6)
        self.assertEqual(server.summe("schreibtempo"), 0)

    def test_finished_request_from_the_slots(self):
        server = self.server()
        self.takt(server, [slot(0)])
        for geschrieben in 50, 100, 150, 200:
            self.takt(server, [slot(0, 7, geschrieben)])
        self.takt(server, [slot(0)])
        self.assertEqual(len(server.anfragen.liste), 0)
        self.takt(server, [slot(0)])
        (fertig,) = server.anfragen.liste
        self.assertTrue(server.anfragen.beobachtet)
        self.assertEqual((fertig.cache, fertig.gelesen, fertig.geschrieben), (600, 400, 200))
        self.assertAlmostEqual(fertig.schreibzeit, 4.0)
        self.assertAlmostEqual(server.slots[0].zuletzt, 50.0)

    def test_nobody_waits_for_a_busy_server(self):
        server = self.server()
        server.abfragen()
        for _ in range(29):
            self.jetzt += 1.0
            server.abholen()
            server.abfragen()
        self.assertEqual(len(self.leitungen), 1, "one question at a time")
        self.assertEqual(server.zustand, "starting")
        self.jetzt += 1.0
        server.abholen()
        server.abfragen()
        self.assertEqual(len(self.leitungen), 2, "after 30 s it is asked again")
        self.assertTrue(self.leitungen[0].zu)

    def test_unreachable_server_every_five_seconds(self):
        server = self.server()
        self.erreichbar = False
        for _ in range(11):
            server.abfragen()
            server.abholen()
            self.jetzt += 1.0
        self.assertEqual([wann for _adresse, wann in self.versuche], [100.0, 105.0, 110.0])
        self.assertEqual((server.zustand, server.slots), ("not reachable", {}))
        self.erreichbar = True
        self.jetzt = 115.0
        self.takt(server, [slot(0)], 0)
        self.takt(server, [slot(0)])
        self.assertEqual((server.zustand, len(server.slots)), ("", 1))

    def test_answers_without_slots(self):
        from cpuinfo import i18n
        faelle = {"503 Service Unavailable": "loading the model", "401 Unauthorized": "protected by an API key",
                  "501 Not Implemented": "slot data is switched off (--no-slots)", "404 Not Found": "gives no information"}
        for status, text in faelle.items():
            server = self.server()
            server.abfragen()
            self.leitungen[-1].daten = antwort(b'{"error": {}}', status)
            server.abholen()
            self.assertEqual((server.zustand, server.slots), (text, {}), status)
        i18n.setze_sprache("de")
        self.assertEqual(server.zustand, "gibt keine Auskunft")

    def test_malformed_answers(self):
        kaputt = [b"", b"nonsense", antwort(b""), antwort(b"{}"), antwort(b"[1]"), antwort(b"[{}]"), antwort(b"[null]"),
                  antwort(b'[{"id": 0, "n_ctx": "x"}]'), antwort(b'[{"id": 0, "n_ctx": 1e999}]'),
                  antwort(b'[{"id": 0, "next_token": [3]}]'), antwort(b"[" * 100000)]
        for daten in kaputt:
            with self.subTest(daten=daten[:80]):
                server = self.server()
                server.abfragen()
                self.leitungen[-1].daten = daten
                server.abholen()
                self.assertEqual((server.zustand, server.slots), ("gives no information", {}))
        server = self.server()                      # fields that this version does not send
        server.abfragen()
        self.leitungen[-1].daten = antwort(b'[{"id": 0}, {"id": 1, "is_processing": true, "next_token": {"n_decoded": 3}}]')
        server.abholen()
        self.assertEqual((server.zustand, server.aktive(), server.slots[1].geschrieben), ("", 1, 3))


class Befehlszeile(MitUhr):
    def test_target(self):
        from cpuinfo.llm import ziel
        lokal = ("127.0.0.1",)
        for rechner in None, "", "0.0.0.0", "::", "[::]", "*":
            self.assertEqual(ziel(rechner, None), (lokal, 8080), rechner)
        self.assertEqual(ziel("localhost", "9000"), (("127.0.0.1", "::1"), 9000))
        self.assertEqual(ziel("192.168.1.5", "9000"), (("192.168.1.5",), 9000))
        self.assertEqual(ziel("[fe80::1]", "9000"), (("fe80::1",), 9000))
        self.assertEqual(ziel("/run/llama.sock", None), ((), 8080))
        for port in "", "http", "-1", "0", "70000", "80a":
            self.assertEqual(ziel(None, port), (lokal, 8080), port)

    def test_names(self):
        for befehl, name, modell in (
                ("llama-server --model /m/qwen-00001-of-00003.gguf", "qwen", "qwen"),
                ("llama-server -m /m/a.gguf -a chat", "chat", "a"),
                ("llama-server --model=/m/a.gguf --alias=chat", "chat", "a"),
                ("llama-server -hf org/Model-GGUF:Q4_K_M", "Model-GGUF:Q4_K_M", "Model-GGUF:Q4_K_M"),
                ("llama-server --port", "llama-server", "")):
            server = self.server(befehl)
            self.assertEqual((server.name, server.modell), (name, modell), befehl)

    def test_path_with_blanks(self):
        self.aendere("proc/4000/cmdline", b"llama-server\0-m\0/my models/big one.gguf\0--port\0" + b"9001\0")
        server = self.server("llama-server -m /my models/big one.gguf --port 9001")
        self.assertEqual((server.name, server._port), ("big one", 9001))

    def test_socket_file(self):
        server = self.server("llama-server --host /run/llama.sock")
        server.abfragen()
        self.assertEqual((server.zustand, self.leitungen), ("not reachable", []))


class Protokoll(MitUhr):
    """The log of a server started 1500 s ago. The file was last written in second 'letzte' of the server."""

    def anlegen(self, text, letzte=100):
        lege_server(self.wurzel, protokoll=text.encode())
        self.log = f"{self.wurzel}/proc/4000/llama.log"
        self.stempel(letzte)
        from cpuinfo.procs import Prozesse
        prozess = types.SimpleNamespace(pid=4000, start=Prozesse.startzeit(4000), befehl="llama-server")
        from cpuinfo.llm import LlmServer
        server = LlmServer(prozess, uhr=lambda: self.jetzt)
        self.addCleanup(server.trennen)
        return server

    def stempel(self, letzte):
        os.utime(self.log, (self.beginn + letzte, self.beginn + letzte))

    def dazu(self, text, letzte=110):
        with open(self.log, "ab") as datei:
            datei.write(text.encode())
        self.stempel(letzte)

    @property
    def beginn(self):
        from cpuinfo import host
        return host.uhrzeit() - 1500

    def test_requests(self):
        server = self.anlegen("build: 1234\n" + anfrage_zeilen(99.5, treffer=(80, 100)))
        (a,) = server.anfragen.liste
        self.assertEqual((a.slot, a.cache, a.gelesen, a.lesezeit, a.geschrieben, a.schreibzeit, a.treffer),
                         (0, 600, 400, 0.5, 300, 6.0, (80, 100)))
        self.assertAlmostEqual(a.zeit, self.beginn + 99.5, places=1)
        self.assertFalse(server.anfragen.beobachtet)
        self.assertAlmostEqual(server.anfragen.seit, self.beginn, places=1)
        zeilen = anfrage_zeilen(110, 1, 8)
        self.dazu(zeilen[:200])
        server.protokoll.lesen()
        self.assertEqual(len(server.anfragen.liste), 1, "an incomplete line waits for its rest")
        self.dazu(zeilen[200:])
        server.protokoll.lesen()
        self.assertEqual([a.slot for a in server.anfragen.liste], [0, 1])
        self.assertEqual(server.anfragen.summe["geschrieben"], 600)

    def test_lines_of_older_versions(self):
        """There the values follow on lines without the number of the slot."""
        text = ("slot launch_slot_: id  2 | task 5 | processing task\n"
                "slot print_timing: id  2 | task 5 | \n"
                "prompt eval time =     500.00 ms /   400 tokens (    1.25 ms per token,   800.00 tokens per second)\n"
                "       eval time =    6000.00 ms /   300 tokens (   20.00 ms per token,    50.00 tokens per second)\n"
                "      total time =    6500.00 ms /   700 tokens\n"
                "slot      release: id  2 | task 5 | stop processing: n_past = 1299, truncated = 0\n")
        (a,) = self.anlegen(text).anfragen.liste
        self.assertEqual((a.slot, a.cache, a.gelesen, a.geschrieben, a.schreibzeit), (2, 599, 400, 300, 6.0))

    def test_running_request(self):
        server = self.anlegen(anfrage_zeilen(80) + f"{zeit(95)}I slot launch_slot_: id  0 | task 9 | processing task\n", 95)
        server.slots = {0: types.SimpleNamespace(nummer=0, beginn=None)}
        self.assertAlmostEqual(server.dauer(server.slots[0]), 1405, delta=0.1)

    def test_only_the_end_of_a_large_file(self):
        from cpuinfo.llm import LlmProtokoll
        anfang = anfrage_zeilen(10) + ("x" * 99 + "\n") * (LlmProtokoll.LESEN // 100)
        server = self.anlegen(anfang + anfrage_zeilen(90, 1), 90)
        self.assertEqual([a.slot for a in server.anfragen.liste], [1])
        self.assertAlmostEqual(server.anfragen.seit, self.beginn + 90, places=1)

    def test_nothing_is_read_while_the_size_is_the_same(self):
        server = self.anlegen(anfrage_zeilen(90))
        datei = server.protokoll._datei
        server.protokoll._datei = mock.Mock(wraps=datei, closed=False)
        server.protokoll.lesen()
        server.protokoll._datei.read.assert_not_called()
        self.dazu("one more line\n")
        server.protokoll.lesen()
        server.protokoll._datei.read.assert_called_once()

    def test_emptied_file(self):
        server = self.anlegen(anfrage_zeilen(90))
        with open(self.log, "w"):
            pass
        server.protokoll.lesen()
        self.dazu(anfrage_zeilen(110, 1))
        server.protokoll.lesen()
        self.assertEqual([a.slot for a in server.anfragen.liste], [0, 1])

    def test_end_closes_the_file(self):
        server = self.anlegen(anfrage_zeilen(90))
        server.trennen()
        self.assertTrue(server.protokoll._datei.closed)
        server.protokoll.lesen()
        self.assertEqual(len(server.anfragen.liste), 1, "what was read stays")

    def test_standby_and_restart(self):
        """The clock of the server stands still in standby, and a restarted one begins at zero in the same file."""
        server = self.anlegen(anfrage_zeilen(90), letzte=90)
        self.assertAlmostEqual(server.anfragen.liste[0].zeit, self.beginn + 90, places=1)
        self.dazu(anfrage_zeilen(100, 1), letzte=1100)
        server.protokoll.lesen()
        self.assertAlmostEqual(server.anfragen.liste[1].zeit, self.beginn + 1100, places=1)
        self.dazu(anfrage_zeilen(20, 2), letzte=1200)
        server.protokoll.lesen()
        self.assertEqual([a.slot for a in server.anfragen.liste], [2])

    def test_log_file_option(self):
        """--log-file, absolute (below the root of the fixture) and relative to the directory of the server."""
        from cpuinfo.llm import LlmProtokoll
        lege_server(self.wurzel)
        self.aendere("var/log/llama.log", anfrage_zeilen(50))
        self.verknuepfe("proc/4000/cwd", self.pfad("var/log"))
        from cpuinfo.procs import Prozesse
        prozess = types.SimpleNamespace(pid=4000, start=Prozesse.startzeit(4000))
        for datei in "/var/log/llama.log", "llama.log":
            protokoll = LlmProtokoll.finden(prozess, datei)
            self.assertEqual(len(protokoll.anfragen.liste), 1, datei)
            protokoll.schliessen()
        self.assertIsNone(LlmProtokoll.finden(prozess, "none.log"))


@unittest.skipUnless(LINUX, "the package runs on Linux only")
class Fixture(fake.Maschine):
    """The real host.verbinde() on a fixture: it replays a file and opens no connection."""
    MASCHINE = "intel_nvidia_kraken"

    def test_replay(self):
        from cpuinfo import config
        from cpuinfo.cpu import Monitor
        from cpuinfo.werte import Werte
        cfg = config.laden()
        with mock.patch("socket.create_connection", side_effect=AssertionError("a real connection")):
            w = Werte(Monitor(cfg), cfg, False)
            self.addCleanup(w.trennen)
            w.prozesse_messen(False)
            (server,) = w.llm.values()
            self.assertEqual((server.name, server.zustand), ("example", "starting"))
            w.messen()
        self.assertEqual((server.zustand, len(server.slots), server.aktive()), ("", 2, 1))
        self.assertEqual(server.slots[0].belegt, 1830 + 212)
        self.assertIn(("verbinde", "127.0.0.1", "8080"), self.aktionen())


@unittest.skipUnless(LINUX, "needs Linux")
class EchteLeitung(unittest.TestCase):
    def test_arrival_time_of_the_kernel(self):
        """TCP_INFO of a real loopback connection says when the answer came, also after the other side has closed."""
        import socket
        import time
        from cpuinfo.llm import LlmServer
        with socket.create_server(("127.0.0.1", 0)) as lauscher:
            server = LlmServer(types.SimpleNamespace(pid=2**22 + 1, start=0, befehl="llama-server"))
            server._verbindung = socket.create_connection(lauscher.getsockname(), timeout=5)
            server._gesendet = server._leer = time.monotonic()
            gegen, _adresse = lauscher.accept()
            time.sleep(0.15)
            gegen.sendall(antwort([slot(0)]))
            gegen.close()
            da = time.monotonic()
            time.sleep(0.25)
            self.assertAlmostEqual(server._zeitpunkt(time.monotonic()), da, delta=0.04)
            server.abholen()
            self.assertEqual((server.zustand, len(server.slots)), ("", 1))
            server.trennen()


if __name__ == "__main__":
    unittest.main()
