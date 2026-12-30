"""install/update.py with a fake opener and a fake child starter; the network is never used."""

from __future__ import annotations

import contextlib
import hashlib
import io
import os
import re
import socket
import sys
import unittest
import zipfile
from unittest import mock

from . import REPO, SRC, fake
from . import test_install as basis
from .test_dienstctl import lies


def archiv_bytes(version="2.1.0", stub=True, inhalt=None) -> bytes:
    puffer = io.BytesIO()
    with zipfile.ZipFile(puffer, "w") as archiv:
        if stub:
            archiv.writestr("__main__.py", "raise SystemExit('must not run')\n")
        archiv.writestr("cpuinfo/_version.py", inhalt or f'__version__ = "{version}"\n')
    return puffer.getvalue()


def summen(version, daten) -> str:
    summe = hashlib.sha256(daten).hexdigest()
    return f"{summe}  cpuinfo-{version}.pyz\n{summe}  cpuinfo.pyz\n"


class Antwort(io.BytesIO):
    def __init__(self, daten, url):
        super().__init__(daten)
        self.url = url

    def geturl(self):
        return self.url


class Netz:
    """The release page: {end of the URL: bytes, exception or (bytes, final URL)}. Notes what was asked for."""

    def __init__(self, dateien):
        self.dateien, self.fragen, self.zeiten = dateien, [], []

    def __call__(self, url, timeout):
        self.fragen.append(url)
        self.zeiten.append(timeout)
        for ende, inhalt in self.dateien.items():
            if url.endswith(ende):
                if isinstance(inhalt, Exception):
                    raise inhalt
                daten, ziel = inhalt if isinstance(inhalt, tuple) else (inhalt, "https://objects.example/x")
                return Antwort(daten if isinstance(daten, bytes) else daten.encode(), ziel)
        raise AssertionError("unexpected URL " + url)


class HttpFehler(OSError):
    code = 404
    reason = "Not Found"


class Aktualisieren(basis.Umgebung):
    def setUp(self):
        super().setUp()
        from cpuinfo.install import update
        self.installiere("2.0.0")
        for name, wert in (("__version__", "2.0.0"), ("__file__", self.daten + "/2.0.0/cpuinfo/install/update.py")):
            flicken = mock.patch.object(update, name, wert)
            flicken.start()
            self.addCleanup(flicken.stop)
        flicken = mock.patch.object(socket, "socket", side_effect=AssertionError("network"))
        flicken.start()
        self.addCleanup(flicken.stop)
        self.kinder, self.kind_code, self.gesehen = [], 0, None
        self.vorher = self.baum()

    def starte(self, argv):
        self.kinder.append(argv)
        with open(argv[1], "rb") as datei:
            self.gesehen = datei.read()
        return self.kind_code

    def netz(self, version="2.1.0", daten=None, liste=None):
        daten = archiv_bytes(version) if daten is None else daten
        return Netz({"SHA256SUMS": summen(version, daten) if liste is None else liste, ".pyz": daten})

    def aktualisiere(self, netz, **flaggen):
        from cpuinfo.install import update
        if flaggen.get("antworten") is None:
            flaggen.setdefault("yes", True)
        return self.rufe(update.aktualisieren, netz, self.starte, **flaggen)

    def unveraendert(self):
        self.assertEqual(self.baum(), self.vorher)
        self.assertEqual([n for n in os.listdir(self.daten) if n.startswith(".update")], [])
        self.assertEqual(self.kinder, [])

    def test_newer_release(self):
        from cpuinfo.install import update
        daten = archiv_bytes()
        netz = self.netz(daten=daten)
        self.assertEqual(self.aktualisiere(netz, no_service=True, no_desktop=True, force=True), 0, self.fehler)
        self.assertEqual(netz.fragen, [update.basis() + "/latest/download/SHA256SUMS",
                                       update.basis() + "/download/v2.1.0/cpuinfo-2.1.0.pyz"])
        self.assertEqual(set(netz.zeiten), {15})
        (argv,) = self.kinder
        self.assertEqual((argv[0], argv[2:]), (sys.executable, ["--install", "--yes", "--no-service", "--no-desktop",
                                                                "--force"]))
        self.assertEqual(self.gesehen, daten)
        self.assertIn("Update: 2.0.0 → 2.1.0", self.aus)
        self.assertIn("--rollback", self.aus)
        self.kinder.clear()
        self.unveraendert()

    def test_question(self):
        self.assertEqual(self.aktualisiere(self.netz(), antworten=["n"]), 0)
        self.unveraendert()
        self.assertEqual(self.aktualisiere(self.netz(), antworten=[""]), 0)
        self.assertEqual(self.kinder[0][2:], ["--install"])

    def test_nobody_can_answer(self):
        netz = self.netz()
        self.assertEqual(self.aktualisiere(netz, yes=False), 2)
        self.assertEqual(len(netz.fragen), 1)
        self.unveraendert()

    def test_exit_code_of_the_child(self):
        self.kind_code = 5
        self.assertEqual(self.aktualisiere(self.netz()), 5)
        self.assertNotIn("--rollback", self.aus)
        self.kinder.clear()
        self.unveraendert()

    def test_up_to_date(self):
        netz = self.netz("2.0.0")
        self.assertEqual(self.aktualisiere(netz), 0)
        self.assertEqual(len(netz.fragen), 1, "no download")
        self.unveraendert()
        self.assertEqual(self.aktualisiere(netz, force=True), 0)
        self.assertEqual(len(self.kinder), 1)

    def test_lower_release(self):
        for flaggen in ({}, {"force": True}):
            netz = self.netz("1.9.9")
            self.assertEqual(self.aktualisiere(netz, **flaggen), 0)
            self.assertEqual(len(netz.fragen), 1)
            self.unveraendert()

    def test_dry_run(self):
        netz = self.netz()
        self.assertEqual(self.aktualisiere(netz, dry_run=True), 0)
        self.assertEqual(len(netz.fragen), 1)
        self.unveraendert()

    def test_bad_downloads(self):
        from cpuinfo.install import update
        gut = archiv_bytes()
        liste = summen("2.1.0", gut)
        faelle = {
            "hash": (gut + b"x", liste, "does not match its checksum"),
            "cut short": (gut[:-20], liste, "does not match its checksum"),
            "empty": (b"", liste, "does not match its checksum"),
            "redirect": ((gut, "http://objects.example/x"), liste, "without HTTPS"),
            "no zip": (b"<html>", summen("2.1.0", b"<html>"), "not the expected cpuinfo release"),
            "other version": (archiv_bytes("2.2.0"), summen("2.1.0", archiv_bytes("2.2.0")), "not the expected"),
            "no program": (archiv_bytes(stub=False), summen("2.1.0", archiv_bytes(stub=False)), "not the expected"),
            "404": (HttpFehler(), liste, "cannot be reached"),
            "reset": (ConnectionResetError(104, "reset by peer"), liste, "reset by peer"),
        }
        for name, (daten, summe, meldung) in faelle.items():
            with self.subTest(name):
                self.assertEqual(self.aktualisiere(Netz({"SHA256SUMS": summe, ".pyz": daten})), 1)
                self.assertIn(meldung, self.fehler)
                self.assertIn("--install", self.aus, "the way by hand")
                self.unveraendert()
        with mock.patch.object(update, "GRENZE_ARCHIV", len(gut) - 1):
            self.assertEqual(self.aktualisiere(self.netz(daten=gut)), 1)
        self.assertIn("larger than expected", self.fehler)
        self.unveraendert()

    def test_bad_checksum_lists(self):
        h, i = "a" * 64, "b" * 64
        faelle = {
            "empty": "", "html": "<html></html>\n", "stable name only": f"{h}  cpuinfo.pyz\n",
            "two versions": f"{h}  cpuinfo-2.1.0.pyz\n{h}  cpuinfo-2.2.0.pyz\n",
            "twice": f"{h}  cpuinfo-2.1.0.pyz\n{h}  cpuinfo-2.1.0.pyz\n",
            "two hashes": f"{h}  cpuinfo-2.1.0.pyz\n{i}  cpuinfo.pyz\n",
            "short hash": f"{h[1:]}  cpuinfo-2.1.0.pyz\n", "upper case": f"{h.upper()}  cpuinfo-2.1.0.pyz\n",
            "path": f"{h}  ../cpuinfo-2.1.0.pyz\n", "path in the version": f"{h}  cpuinfo-2.1.0/../../x.pyz\n",
            "text version": f"{h}  cpuinfo-2.1.0-evil.pyz\n", "option": f"{h}  cpuinfo---install.pyz\n",
            "one number": f"{h}  cpuinfo-2.pyz\n", "five numbers": f"{h}  cpuinfo-2.1.0.0.0.pyz\n",
            "other digits": f"{h}  cpuinfo-２.1.0.pyz\n", "other line": f"{h}  cpuinfo-2.1.0.pyz\nhello\n",
            "return": f"{h}  cpuinfo-2.1.0.pyz\r\n", "zero byte": f"{h}  cpuinfo-2.1.0.pyz\0\n",
        }
        for name, text in faelle.items():
            with self.subTest(name):
                netz = self.netz(liste=text)
                self.assertEqual(self.aktualisiere(netz), 1)
                self.assertIn("checksum list", self.fehler)
                self.assertEqual(len(netz.fragen), 1)
                self.unveraendert()
        for liste, meldung in ((HttpFehler(), "No release has been published yet"),
                               (TimeoutError("timed out"), "timed out"), ("x" * (65 * 1024), "larger than expected"),
                               ((summen("2.1.0", b""), "http://plain.example/"), "without HTTPS"),
                               (ValueError(), "ValueError")):
            with self.subTest(meldung):
                self.assertEqual(self.aktualisiere(self.netz(liste=liste)), 1)
                self.assertIn(meldung, self.fehler)
                self.unveraendert()

    def test_disk_full(self):
        from cpuinfo.install import update
        with mock.patch.object(update._Fortschritt, "write", side_effect=OSError(28, "No space left on device")):
            self.assertEqual(self.aktualisiere(self.netz()), 1)
        self.assertIn("no space left on the disk", self.fehler)
        self.unveraendert()

    def test_ctrl_c(self):
        from cpuinfo.install import update
        with mock.patch.object(update, "_pruefe_archiv", side_effect=KeyboardInterrupt):
            self.assertEqual(self.aktualisiere(self.netz()), 130)
        self.unveraendert()

    def test_not_installed(self):
        from cpuinfo.install import update
        befehl = (f"curl -fL -o cpuinfo.pyz {update.basis()}/latest/download/cpuinfo.pyz && "
                  "python3 cpuinfo.pyz --install")
        with mock.patch.object(update, "__file__", "/somewhere/else/update.py"), \
                mock.patch.object(update.shutil, "which", return_value="/usr/bin/curl"):
            self.assertEqual(self.aktualisiere(self.netz()), 2)
        self.assertIn(befehl, self.aus)
        self.unveraendert()
        with mock.patch.object(update.shutil, "which", lambda name: "/usr/bin/wget" if name == "wget" else None):
            self.assertTrue(update.installationsbefehl().startswith("wget -O cpuinfo.pyz https://"))
        with mock.patch.object(update.shutil, "which", return_value=None):
            self.assertEqual(update.installationsbefehl(), befehl)

    def test_check_update(self):
        from cpuinfo.install import update
        for version, code, text in (("2.0.0", 0, "is up to date"), ("2.1.0", 3, "Update available: 2.0.0 → 2.1.0"),
                                    ("1.0.0", 0, "newer than the latest release")):
            netz = self.netz(version)
            self.assertEqual(self.rufe(update.pruefen, netz), code)
            self.assertIn(text, self.aus)
            self.assertEqual(len(netz.fragen), 1)
        self.assertEqual(self.rufe(update.pruefen, self.netz(liste=OSError("no route"))), 1)
        with mock.patch.object(update, "__file__", "/somewhere/else/update.py"):
            self.assertEqual(self.rufe(update.pruefen, self.netz()), 3)
        self.assertIn("cpuinfo.pyz --install", self.aus)
        self.unveraendert()

    def test_child_environment(self):
        from cpuinfo import host
        from cpuinfo.install import update
        with mock.patch.object(host, "starte") as starte:
            starte.return_value.returncode = 4
            self.assertEqual(update._starte(["a"]), 4)
        self.assertEqual(starte.call_args[1]["env"]["CPUINFO_UPDATE"], "1")

    def test_through_to_the_installed_version(self):
        """With the real child process: the small program of version 2.1.0 is started with --install."""
        from cpuinfo.install import update
        _art, datei = self.programm("2.1.0", True)
        with open(datei, "rb") as quelle:
            daten = quelle.read()
        self.assertEqual(self.rufe(update.aktualisieren, self.netz(daten=daten), yes=True), 0, self.fehler)
        self.assertRegex(self.protokoll()[-1], r"\Acpuinfo-2\.1\.0\.pyz --install --yes\Z")


class Transport(unittest.TestCase):
    def test_default_opener_refuses_other_protocols(self):
        from cpuinfo.install import update
        with mock.patch.object(socket, "socket", side_effect=AssertionError("network")):
            oeffne = update.oeffner()
            for url in ("http://github.com/x", "file:///etc/passwd", "ftp://github.com/x"):
                with self.assertRaises(update.Fehler) as problem:
                    oeffne(url, 1)
                self.assertEqual(problem.exception.code, "insecure")
            with self.assertRaises(update.Fehler):
                update._nur_https().redirect_request(None, None, 302, "", {}, "http://github.com/x")

    def test_versions(self):
        from cpuinfo.install import gemein
        self.assertEqual(gemein.versions_tupel("2.10.1"), (2, 10, 1))
        for a, b, erwartet in (("2.1", "2.1.0", 0), ("2.10.0", "2.9.9", 1), ("0.0.0.dev0", "0.0.1", -1)):
            self.assertEqual(gemein.vergleiche(a, b), erwartet)


class ImFixture(fake.Maschine):
    MASCHINE = "vm_bare"

    def test_no_socket_with_a_fixture_root(self):
        from cpuinfo.install import update
        fehler = io.StringIO()
        with mock.patch.object(socket, "socket", side_effect=AssertionError("network")), \
                contextlib.redirect_stderr(fehler):
            self.assertEqual(update.pruefen(), 1)
        self.assertIn("fixture root", fehler.getvalue())


class Quelltext(unittest.TestCase):
    def dateien(self, *orte):
        for ort in orte:
            for ordner, _u, namen in os.walk(ort):
                for name in namen:
                    if name.endswith((".py", ".sh")):
                        yield os.path.relpath(os.path.join(ordner, name), REPO).replace(os.sep, "/")

    def test_network_modules_only_here(self):
        muster = re.compile(r"^\s*(?:import|from)\s+(?:urllib|http|ssl|ftplib|smtplib)\b", re.M)
        treffer = [d for d in self.dateien(SRC) if muster.search(lies(os.path.join(REPO, d)))]
        self.assertEqual(treffer, ["src/cpuinfo/install/update.py"])
        for zeile in lies(os.path.join(REPO, treffer[0])).splitlines():
            if muster.match(zeile):
                self.assertTrue(zeile.startswith("    "), "imported inside functions only")

    def test_repository_name_is_written_once(self):
        from cpuinfo._version import REPO as name
        treffer = [d for d in self.dateien(SRC, os.path.join(REPO, "tools")) if name in lies(os.path.join(REPO, d))]
        self.assertEqual(treffer, ["src/cpuinfo/_version.py"])


if __name__ == "__main__":
    unittest.main()
