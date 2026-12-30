"""tools/release.py: every check stops a release, the files fit cpuinfo --update, nothing is published; the texts
that GitHub shows are complete and hold no private data."""

from __future__ import annotations

import contextlib
import hashlib
import io
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from . import REPO

if os.path.join(REPO, "tools") not in sys.path:
    sys.path.insert(0, os.path.join(REPO, "tools"))
import release  # noqa: E402

LINUX = sys.platform.startswith("linux")
WORKFLOW = ".github/workflows/test.yml"
NAME = release.lies_repo(REPO)


def lies(datei, wurzel=REPO) -> str:
    return release.lies(wurzel, datei)


@unittest.skipUnless(LINUX, "the package runs on Linux only")
class Ablauf(unittest.TestCase):
    """The whole tool on a copy of the repository. The test suite itself is replaced: it is what runs this test."""

    def setUp(self):
        self.ordner = tempfile.mkdtemp(prefix="cpuinfo-release-test-")
        self.addCleanup(shutil.rmtree, self.ordner, ignore_errors=True)
        self.kopie = os.path.join(self.ordner, "repo")
        os.makedirs(self.kopie)
        for name in ("src", "docs", ".github"):
            shutil.copytree(os.path.join(REPO, name), os.path.join(self.kopie, name),
                            ignore=shutil.ignore_patterns("__pycache__"))
        for name in (".gitignore", "VERSION", "LICENSE", "CHANGELOG.md") + release.README:
            shutil.copy(os.path.join(REPO, name), self.kopie)
        self.ersetze("docs/PERFORMANCE.md", release.OFFEN, "1 %")
        self.version = lies("VERSION").strip()

    def ersetze(self, datei, alt, neu):
        text = lies(datei, self.kopie)
        self.assertTrue(alt in text or alt == release.OFFEN, f"{alt} is not in {datei}")
        with open(os.path.join(self.kopie, datei), "w", encoding="utf-8", newline="\n") as offen:
            offen.write(text.replace(alt, neu))

    def starte(self, *argumente) -> tuple:
        """(exit code, stdout, stderr); no connection is possible and the test suite counts as passed."""
        aus, fehler = io.StringIO(), io.StringIO()
        with mock.patch.object(release, "pruefe_tests"), \
                mock.patch("socket.socket", side_effect=AssertionError("release.py opened a connection")), \
                contextlib.redirect_stdout(aus), contextlib.redirect_stderr(fehler):
            code = release.main(list(argumente) or ["--skip-remote"], self.kopie)
        return code, aus.getvalue(), fehler.getvalue()

    def git(self, *befehl):
        subprocess.run(["git", "-c", "user.name=test", "-c", "user.email=test@example.invalid", "-c",
                        "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null", *befehl], cwd=self.kopie, check=True,
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    @contextlib.contextmanager
    def programme(self, danach):
        """PATH holds nothing but programs that write down their arguments and then do 'danach' (shell text). Gives
        a function that returns these lines."""
        stubs, protokoll = os.path.join(self.ordner, "bin"), os.path.join(self.ordner, "calls")
        os.mkdir(stubs)
        for name in ("gh", "git", "ssh", "curl", "wget", "bash"):
            with open(os.path.join(stubs, name), "w", encoding="utf-8") as datei:
                datei.write(f'#!/bin/sh\necho "{name} $*" >>"{protokoll}"\n{danach}')
            os.chmod(os.path.join(stubs, name), 0o755)

        def aufrufe():
            if not os.path.exists(protokoll):
                return []
            with open(protokoll, encoding="utf-8") as datei:
                return datei.read().splitlines()
        with mock.patch.dict(os.environ, {"PATH": stubs}):
            yield aufrufe

    def test_release_files_and_commands(self):
        """A complete run, with programs in PATH that report every call and fail."""
        with self.programme("exit 1\n") as aufrufe:
            code, ausgabe, fehler = self.starte()
        self.assertEqual((code, fehler), (0, ""))
        self.assertEqual(aufrufe(), [])
        dist = os.path.join(self.kopie, "dist")
        archive = [os.path.join(dist, name) for name in (f"cpuinfo-{self.version}.pyz", "cpuinfo.pyz")]
        self.assertEqual(sorted(os.listdir(dist)),
                         sorted([os.path.basename(a) for a in archive] + ["SHA256SUMS", "RELEASE_NOTES.md"]))
        inhalt = []
        for name in archive:
            with open(name, "rb") as datei:
                inhalt.append(datei.read())
        self.assertEqual(inhalt[0], inhalt[1])
        summe = hashlib.sha256(inhalt[0]).hexdigest()
        self.assertEqual(lies("dist/SHA256SUMS", self.kopie),
                         f"{summe}  cpuinfo-{self.version}.pyz\n{summe}  cpuinfo.pyz\n")
        if shutil.which("sha256sum"):
            subprocess.run(["sha256sum", "-c", "SHA256SUMS"], cwd=dist, check=True, stdout=subprocess.DEVNULL)
        notizen = lies("dist/RELEASE_NOTES.md", self.kopie)
        for text in (release.ERPROBT, summe, "Linux only (not Windows or macOS), needs Python 3.8+", "cpuinfo --update",
                     *release.installationsbefehle(NAME)):
            self.assertIn(text, notizen)
        self.assertTrue(notizen.startswith(release.neuester_eintrag(lies("CHANGELOG.md"))[1]))
        ende = ausgabe.rstrip().split("\n")[-3:]
        self.assertEqual(ende[0], f"git tag v{self.version} && git push origin v{self.version}")
        self.assertEqual(ende[1], f"gh release create v{self.version} dist/cpuinfo.pyz dist/cpuinfo-{self.version}.pyz "
                                  "dist/SHA256SUMS \\")
        self.assertIn(f"--repo {NAME} ", ende[2])
        self.assertTrue(ende[2].endswith("--notes-file dist/RELEASE_NOTES.md --verify-tag"), ende[2])

    def test_other_repository(self):
        """REPO is the only place that decides: the README files no longer fit, the printed command follows."""
        self.ersetze("src/cpuinfo/_version.py", f'"{NAME}"', '"someone/other"')
        code, ausgabe, fehler = self.starte()
        self.assertEqual(code, 1)
        for name in release.README:
            self.assertIn(f"{name}: names github.com/{NAME}, but REPO is someone/other", fehler)
        self.assertNotIn("gh release", ausgabe)
        self.assertIn("--repo someone/other ", release.befehle(release.lies_repo(self.kopie), self.version))

    def test_reasons_to_refuse(self):
        def eintrag(datei, alt, neu, meldung):
            vorher = lies(datei, self.kopie)
            self.ersetze(datei, alt, neu)
            with self.subTest(meldung):
                code, ausgabe, fehler = self.starte()
                self.assertEqual(code, 1)
                self.assertIn(meldung, fehler)
                self.assertNotIn("gh release", ausgabe)
                self.assertFalse(os.path.exists(os.path.join(self.kopie, "dist")))
            with open(os.path.join(self.kopie, datei), "w", encoding="utf-8", newline="\n") as offen:
                offen.write(vorher)
        eintrag("docs/PERFORMANCE.md", "| Value |", f"| {release.OFFEN} |", "values are still TODO-PERF")
        eintrag("CHANGELOG.md", f"## {self.version}", "## 0.0.1", "the top entry of CHANGELOG.md is 0.0.1")
        eintrag("VERSION", self.version, "2.0.0-rc1", "a release needs N.N.N")
        eintrag("README.md", "cpuinfo --rollback", "cpuinfo --go-back", "the option --go-back")
        eintrag("README.de.md", "wget -O cpuinfo.pyz", "wget cpuinfo.pyz", "README.de.md: this command is missing")
        eintrag("README.md", "](docs/SUPPORT.md)", "](docs/HARDWARE.md)", "link to docs/HARDWARE.md")
        eintrag("docs/SUPPORT.md", "| verified |", "| untested |", "differs from the tables")
        os.unlink(os.path.join(self.kopie, "LICENSE"))
        self.assertIn("LICENSE is missing", self.starte()[2])

    @unittest.skipUnless(shutil.which("git"), "needs git")
    def test_work_tree(self):
        self.git("init", "-q")
        self.assertIn("no commit yet", self.starte()[2])
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "one")
        self.assertEqual(release.pruefe_stand(self.kopie, self.version), [])
        with self.programme(f'[ "${{0##*/}}" = git ] && exec "{shutil.which("git")}" "$@"\nexit 1\n') as aufrufe:
            code, _ausgabe, fehler = self.starte()
        self.assertEqual((code, fehler), (0, ""))
        self.assertEqual({" ".join(zeile.split()[:2]) for zeile in aufrufe()},
                         {"git status", "git rev-parse", "git log"})        # all of them only read
        self.git("tag", f"v{self.version}")
        self.assertEqual(release.pruefe_stand(self.kopie, self.version), [])
        self.git("commit", "-q", "--allow-empty", "-m", "two")
        self.assertIn("points to another commit", release.pruefe_stand(self.kopie, self.version)[0])
        self.git("tag", "-d", f"v{self.version}")
        self.ersetze("README.md", "# cpuinfo", "# Cpuinfo")
        self.assertIn("not clean: 1 files, for example README.md", release.pruefe_stand(self.kopie, self.version)[0])

    def test_support_only_writes_the_table(self):
        with open(os.path.join(self.kopie, release.SUPPORT), "w", encoding="utf-8") as datei:
            datei.write("old")
        code, _ausgabe, fehler = self.starte("--support")
        self.assertEqual((code, fehler), (0, ""))
        self.assertEqual(lies(release.SUPPORT, self.kopie), release.support_text())
        self.assertFalse(os.path.exists(os.path.join(self.kopie, "dist")))


@unittest.skipUnless(LINUX, "the package runs on Linux only")
class Dokumente(unittest.TestCase):
    def test_documentation(self):
        """What release.py checks, except for the numbers that are still to be measured."""
        fehler = [f for f in release.pruefe_doku(REPO, NAME) if release.OFFEN not in f]
        self.assertEqual(fehler, [])
        mit_luecken = [name for name in release.DOKUMENTE if release.OFFEN in lies(name)]
        self.assertIn(mit_luecken, ([], ["docs/PERFORMANCE.md"]))

    def test_install_commands_are_those_of_the_program(self):
        from cpuinfo.install import update
        with mock.patch.object(update.shutil, "which", return_value="/usr/bin/curl"):
            self.assertEqual(update.installationsbefehl(), release.installationsbefehle(NAME)[0])
        with mock.patch.object(update.shutil, "which", side_effect=lambda name: name == "wget" or None):
            self.assertEqual(update.installationsbefehl(), release.installationsbefehle(NAME)[1])

    def test_support_covers_every_row(self):
        from cpuinfo.cooling import lcd, liquid, treiber
        text = lies(release.SUPPORT)
        zeilen = [zeile for zeile in text.splitlines() if zeile.startswith("| ")]
        namen = [name for _, namen, _ in treiber.TABELLE for name in namen]
        ids = [f"{a:04x}:{b:04x}" for a, b in liquid.NUR_LIQUIDCTL] + [f"1e71:{pid:04x}" for pid in lcd.MODELLE]
        for stueck in namen + ids:
            self.assertTrue(any(stueck in zeile for zeile in zeilen), stueck)
        # Nothing but the hardware of the reference machine may claim to be verified.
        erprobt = [zeile for zeile in zeilen if "verified" in zeile]
        self.assertEqual([zeile.split(" | ")[0] for zeile in erprobt],
                         ["| coretemp", "| rapl", "| NVIDIA", "| NZXT Kraken 2023", "| NZXT Kraken 2023"])


class Texte(unittest.TestCase):
    def test_flags_are_found(self):
        text = ("Use `cpuinfo --one` or `--two`.\n```sh\npython3 cpuinfo.pyz --three && sha256sum --no SUMS\n"
                "curl -fL -o cpuinfo.pyz https://example.invalid/cpuinfo.pyz\n~/.local/bin/cpuinfo --four x\n```\n--five")
        self.assertEqual(release.genannte_flaggen(text), {"--one", "--two", "--three", "--four"})

    def test_workflow(self):
        text = lies(WORKFLOW)
        for stueck in ("ubuntu-latest", 'python-version: ["3.8", "3.x"]', "permissions:\n  contents: read\n",
                       "fail-fast: false", "push", "pull_request",
                       "run: python tools/check_names.py src tests tools\n",
                       "run: python -m unittest discover -s tests -t .\n"):
            self.assertIn(stueck, text)
        for stueck in ("secrets", "write", "pip install", "gh release"):
            self.assertNotIn(stueck, text)
        for aktion in re.findall(r"uses: *(\S+)", text):
            self.assertRegex(aktion, r"^actions/[a-z-]+@v\d+$")

    def test_license(self):
        text = lies("LICENSE")
        self.assertTrue(text.startswith("MIT License\n"))
        self.assertIn(f"Copyright (c) 2026 {NAME.split('/')[0]}\n", text)

    def test_no_private_data_and_no_emojis(self):
        muster = {
            "e-mail address": r"[\w.+-]+@[\w-]+\.[a-z]{2,}", "home directory": r"/home/\w|/Users/\w|[A-Z]:\\",
            "IP address": r"\b\d{1,3}(?:\.\d{1,3}){3}\b", "MAC address": r"(?i)\b[0-9a-f]{2}(?::[0-9a-f]{2}){5}\b",
            "emoji": "[\u2600-\u27bf\U0001f000-\U0001faff]"}
        for name in release.PFLICHT:
            for art, ausdruck in muster.items():
                self.assertEqual(re.findall(ausdruck, lies(name)), [], f"{art} in {name}")

    def test_both_languages_have_the_same_parts(self):
        teile = [[len(kopf) for kopf in re.findall(r"^(#+) ", re.sub(r"```.*?```", "", lies(name), flags=re.S), re.M)]
                 for name in release.README]
        self.assertEqual(*teile)
        befehle = [[block for block in re.findall(r"```sh\n(.*?)```", lies(name), re.S)] for name in release.README]
        self.assertEqual(*befehle)

    def test_screens_are_real_and_complete(self):
        """Both screens are filled; a hand-made edit would break the width of the lines."""
        for name in release.README:
            bilder = re.findall(r"<!-- screen: (\w+) -->\n```text\n(.*?)\n```", lies(name), re.S)
            self.assertEqual([bild for bild, _ in bilder], list(release.BILDER), name)
            for bild, text in bilder:
                self.assertGreater(len(text.split("\n")), 10, bild)
                self.assertLessEqual(max(map(len, text.split("\n"))), release.BREITE, bild)
                self.assertIn("Kraken 2023" if bild == "cooling" else "i7-12700KF", text)

    def test_screen_block_is_replaced(self):
        text = "a\n<!-- screen: x -->\n```text\nold\n```\nb ``` c"
        self.assertEqual(release.setze_bilder(text, {"x": "new\\1"}),
                         "a\n<!-- screen: x -->\n```text\nnew\\1\n```\nb ``` c")
        with self.assertRaises(release.Halt):
            release.setze_bilder(text, {"y": ""})


if __name__ == "__main__":
    unittest.main()
