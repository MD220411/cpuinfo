"""i18n: lookup, language selection, catalog loader and tools/check_i18n.py."""

from __future__ import annotations

import contextlib
import io
import os
import shutil
import subprocess
import sys
import tempfile
import types
import unittest

from . import REPO, SRC

sys.path.insert(0, os.path.join(REPO, "tools"))

import check_i18n                                   # noqa: E402
from cpuinfo import i18n, lang                      # noqa: E402
from cpuinfo.i18n import N_, _, n_                  # noqa: E402


class MitSprache(unittest.TestCase):
    """Restores the language that was active before the test."""

    def setUp(self):
        self.addCleanup(i18n.setze_sprache, i18n.SPRACHE)


class Erkennung(unittest.TestCase):
    def test_order_of_the_variables(self):
        for env, soll in (
            ({}, "en"),
            ({"LANG": "de_DE.UTF-8"}, "de"),
            ({"LANG": "en_US.UTF-8"}, "en"),
            ({"LANG": "C"}, "en"),
            ({"LANG": "de_AT"}, "de"),
            ({"LANG": "fr_FR.UTF-8"}, "en"),
            ({"LC_ALL": "en_GB.UTF-8", "LANG": "de_DE.UTF-8"}, "en"),
            ({"LC_MESSAGES": "de_CH.UTF-8", "LANG": "en_US.UTF-8"}, "de"),
            ({"LC_ALL": "", "LC_MESSAGES": "", "LANG": "de_DE.UTF-8"}, "de"),
            ({"LANGUAGE": "de:en", "LANG": "en_US.UTF-8"}, "de"),
            ({"LANGUAGE": "en:de", "LANG": "de_DE.UTF-8"}, "en"),
            ({"LANGUAGE": "", "LANG": "de_DE.UTF-8"}, "de"),
            ({"LANG": "DE_de"}, "de"),
            ({"LANG": "den"}, "de"),            # "starts with de" is the rule of the design
        ):
            with self.subTest(env=env):
                self.assertEqual(i18n.erkenne(env), soll)

    def test_default_is_the_process_environment(self):
        self.assertIn(i18n.erkenne(), ("en", "de"))

    def test_selection_order(self):
        de, en = {"LANG": "de_DE.UTF-8"}, {"LANG": "en_US.UTF-8"}
        self.assertEqual(i18n.waehle(None, None, de), "de")
        self.assertEqual(i18n.waehle(None, "en", de), "en")
        self.assertEqual(i18n.waehle(None, "en", dict(de, CPUINFO_LANG="de")), "de")
        self.assertEqual(i18n.waehle("en", "de", dict(de, CPUINFO_LANG="de")), "en")
        self.assertEqual(i18n.waehle("auto", "auto", dict(en, CPUINFO_LANG="auto")), "en")
        self.assertEqual(i18n.waehle(None, "auto", de), "de")
        self.assertEqual(i18n.waehle(None, 7, en), "en")            # junk in the config file
        self.assertEqual(i18n.waehle("xx", "de", de), "en")         # an explicit unknown language is English

    def test_normalise(self):
        env = {"LANG": "de_DE.UTF-8"}
        for code, soll in (("de", "de"), ("DE", "de"), ("de_DE.UTF-8", "de"), ("de-AT", "de"), ("en", "en"),
                           ("en_US", "en"), ("auto", "de"), ("", "de"), (None, "de"), ("dental", "en"),
                           ("fr", "en"), (3, "de")):
            with self.subTest(code=code):
                self.assertEqual(i18n.normiere(code, env), soll)


class Nachschlagen(MitSprache):
    def test_defaults(self):
        """Before a language is chosen everything is English."""
        code = "import cpuinfo.i18n as i; print(i.SPRACHE, i.DEZIMAL, i._('RPM'))"
        aus = subprocess.run([sys.executable, "-c", code], env=dict(os.environ, PYTHONPATH=SRC, PYTHONIOENCODING="utf-8"),
                             stdout=subprocess.PIPE, universal_newlines=True, check=True).stdout
        self.assertEqual(aus.strip(), "en . RPM")

    def test_english_is_the_msgid(self):
        i18n.setze_sprache("en")
        self.assertEqual((i18n.SPRACHE, i18n.DEZIMAL), ("en", "."))
        self.assertEqual(_("Liquid"), "Liquid")
        self.assertEqual(_("{a} of {b}", a=1, b=2), "1 of 2")
        self.assertEqual(_("100 % {not a field"), "100 % {not a field")
        self.assertEqual(i18n.ja_tasten(), "y")

    def test_german(self):
        i18n.setze_sprache("de")
        self.assertEqual((i18n.SPRACHE, i18n.DEZIMAL), ("de", ","))
        self.assertEqual(_("Liquid"), "Kühlmittel")
        self.assertEqual(_("Fan"), "Lüfter")
        self.assertEqual(_("Pump"), "Pumpe")
        self.assertEqual(_("Power"), "Leistung")
        self.assertEqual(_("Load"), "Last")
        self.assertEqual(_("RPM"), "U/min")
        self.assertEqual(_("Cooling"), "Kühlung")
        self.assertEqual(_("Memory"), "Speicher")
        self.assertEqual(_("max"), "max")
        self.assertEqual(_("{a} of {b}", a=1, b=2), "1 von 2")
        self.assertEqual(_("%b %d"), "%d.%m.")
        self.assertEqual(_("%Y-%m-%d"), "%d.%m.%Y")
        self.assertEqual(_("no such text {x}"), "no such text {x}")
        self.assertEqual(i18n.ja_tasten(), "yj")

    def test_switching_back_and_forth(self):
        for code, soll in (("de", "Kühlung"), ("en", "Cooling"), ("de", "Kühlung"), ("en", "Cooling")):
            i18n.setze_sprache(code)
            self.assertEqual(_("Cooling"), soll)

    def test_auto_and_junk(self):
        i18n.setze_sprache("auto")
        self.assertEqual(i18n.SPRACHE, i18n.erkenne())
        for code in ("xx", "", None, 5, "de_DE.UTF-8"):
            i18n.setze_sprache(code)
            self.assertIn(i18n.SPRACHE, i18n.SPRACHEN)
            self.assertEqual(i18n.DEZIMAL, "," if i18n.SPRACHE == "de" else ".")
        self.assertEqual(i18n.SPRACHE, "de")

    def test_direct_assignment_is_noticed(self):
        """The tables follow SPRACHE even when a test or old code sets the attribute itself."""
        i18n.setze_sprache("en")
        self.assertEqual(_("Pump"), "Pump")
        i18n.SPRACHE = "de"
        self.assertEqual(_("Pump"), "Pumpe")

    def test_missing_value_does_not_raise(self):
        for code in ("en", "de"):
            i18n.setze_sprache(code)
            self.assertIn("{b}", _("{a} of {b}", a=1))
            self.assertEqual(n_("{n} process of {x}", "{n} processes of {x}", 2), "{n} processes of {x}")

    def test_plural(self):
        i18n.setze_sprache("en")
        self.assertEqual([n_("{n} process", "{n} processes", n) for n in (0, 1, 2)],
                         ["0 processes", "1 process", "2 processes"])
        self.assertEqual(n_("{n} thing in {ort}", "{n} things in {ort}", 3, ort="x"), "3 things in x")
        i18n.setze_sprache("de")
        self.assertEqual([n_("{n} process", "{n} processes", n) for n in (0, 1, 2)],
                         ["0 Prozesse", "1 Prozess", "2 Prozesse"])
        self.assertEqual(n_("{n} thing", "{n} things", 1), "1 thing")       # not in the catalog

    def test_marker_and_late_translation(self):
        i18n.setze_sprache("de")
        tabelle = [N_("Fan"), N_("Pump")]
        self.assertEqual(tabelle, ["Fan", "Pump"])
        self.assertEqual([i18n.uebersetze(t) for t in tabelle], ["Lüfter", "Pumpe"])
        self.assertEqual(i18n.uebersetze("{a} of {b}", a="x", b="y"), "x von y")
        i18n.setze_sprache("en")
        self.assertEqual([i18n.uebersetze(t) for t in tabelle], ["Fan", "Pump"])

    def test_listeners_run_on_every_change(self):
        rufe = []
        melder = lambda: rufe.append(i18n.SPRACHE)      # noqa: E731
        i18n.bei_wechsel(melder)
        i18n.bei_wechsel(melder)
        self.addCleanup(i18n._hoerer.remove, melder)
        i18n.setze_sprache("en")
        i18n.setze_sprache("de")
        self.assertEqual(rufe, ["en", "de"])

    def test_english_imports_no_catalog(self):
        code = ("import sys, cpuinfo.i18n as i; i.setze_sprache('en'); i._('Fan'); i.n_('{n} a', '{n} b', 2); "
                "i.ja_tasten(); print(sorted(m for m in sys.modules if m.startswith('cpuinfo.lang')))")
        aus = subprocess.run([sys.executable, "-c", code], env=dict(os.environ, PYTHONPATH=SRC),
                             stdout=subprocess.PIPE, universal_newlines=True, check=True).stdout
        self.assertEqual(aus.strip(), "[]")

    def test_intern(self):
        self.assertIsInstance(i18n.INTERN, frozenset)
        for wort in ("übersicht", "kühlung", "heiß"):
            self.assertIn(wort, i18n.INTERN)
        self.assertEqual(check_i18n.lies_intern(os.path.join(SRC, "cpuinfo")), i18n.INTERN)


def fragment(texte=None, mehrzahl=None):
    return types.SimpleNamespace(TEXTE=texte or {}, MEHRZAHL=mehrzahl or {})


class Lader(unittest.TestCase):
    def test_english_and_unknown_languages_are_empty(self):
        for code in ("en", "xx", "", None, "../de", "DE", "de.core"):
            with self.subTest(code=code):
                self.assertEqual(lang.lade(code), ({}, {}))

    def test_german_catalog(self):
        texte, mehrzahl = lang.lade("de")
        self.assertEqual(texte["Liquid"], "Kühlmittel")
        self.assertEqual(mehrzahl["{n} process", "{n} processes"], ("{n} Prozess", "{n} Prozesse"))
        from cpuinfo.lang import de
        self.assertEqual(de.FRAGMENTE[0], "core")
        self.assertEqual(set(de.FRAGMENTE), {"core", "cpu", "gpu", "cooling", "system", "procs", "install",
                                             "ui_main", "ui_cpu", "ui_gpu", "ui_cooling", "ui_mem", "ui_llm",
                                             "ui_proc"})

    def test_merge(self):
        texte, mehrzahl = lang.verbinde([("a", fragment({"Fan": "Lüfter"}, {("{n} x", "{n} xs"): ("{n} y", "{n} ys")})),
                                         ("b", fragment({"Pump": "Pumpe"})),
                                         ("c", types.SimpleNamespace())])
        self.assertEqual(texte, {"Fan": "Lüfter", "Pump": "Pumpe"})
        self.assertEqual(mehrzahl, {("{n} x", "{n} xs"): ("{n} y", "{n} ys")})

    def test_same_translation_twice_is_tolerated(self):
        texte, _mehrzahl = lang.verbinde([("a", fragment({"Fan": "Lüfter"})), ("b", fragment({"Fan": "Lüfter"}))])
        self.assertEqual(texte, {"Fan": "Lüfter"})

    def test_conflicting_duplicate_is_rejected(self):
        with self.assertRaises(lang.KatalogFehler) as fang:
            lang.verbinde([("a", fragment({"Fan": "Lüfter"})), ("b", fragment({"Fan": "Ventilator"}))])
        for teil in ("'Fan'", "'a'", "'b'", "Ventilator"):
            self.assertIn(teil, str(fang.exception))
        with self.assertRaises(lang.KatalogFehler):
            lang.verbinde([("a", fragment(None, {("{n} x", "{n} xs"): ("{n} y", "{n} ys")})),
                           ("b", fragment(None, {("{n} x", "{n} xs"): ("{n} y", "{n} yy")}))])

    def test_malformed_fragments_are_rejected(self):
        for kaputt in (fragment({"Fan": 3}), fragment(None, {("{n} x", "{n} xs"): ("{n} y",)}),
                       fragment(None, {"{n} x": ("a", "b")}), types.SimpleNamespace(TEXTE=["Fan"])):
            with self.assertRaises(lang.KatalogFehler):
                lang.verbinde([("a", kaputt)])


I18N = '''"""x"""
INTERN = frozenset(("kühlung", "--lüfter"))
'''
LEER = 'TEXTE = {}\nMEHRZAHL = {}\nGLEICH = frozenset(())\n'


class Pruefung(unittest.TestCase):
    """tools/check_i18n.py against small packages written into a temporary directory."""

    def paket(self, dateien: dict, fragmente=("core",)) -> str:
        ordner = tempfile.mkdtemp(prefix="cpuinfo-i18n-")
        self.addCleanup(shutil.rmtree, ordner, True)
        alle = {"i18n.py": I18N, "lang/__init__.py": '"""x"""\n',
                "lang/de/__init__.py": f'"""x"""\nFRAGMENTE = {tuple(fragmente)!r}\n'}
        for name in fragmente:
            alle[f"lang/de/{name}.py"] = LEER
        alle.update(dateien)
        for name, text in alle.items():
            pfad = os.path.join(ordner, name)
            os.makedirs(os.path.dirname(pfad), exist_ok=True)
            with open(pfad, "w", encoding="utf-8", newline="") as datei:
                datei.write(text)
        return ordner

    def pruefe(self, dateien, fragmente=("core",), streng=False):
        return check_i18n.pruefe(self.paket(dateien, fragmente), streng)

    def assert_fehler(self, fehler, *teile):
        self.assertTrue(any(all(t in zeile for t in teile) for zeile in fehler), f"{teile} not in {fehler}")

    def test_the_real_tree_is_clean(self):
        fehler, _hinweise = check_i18n.pruefe()
        self.assertEqual(fehler, [], "\n" + "\n".join(fehler))

    def test_command_line(self):
        ergebnis = subprocess.run([sys.executable, os.path.join(REPO, "tools", "check_i18n.py"), "--quiet"],
                                  stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True)
        self.assertEqual(ergebnis.returncode, 0, ergebnis.stdout)
        self.assertIn("0 error(s)", ergebnis.stdout)
        kaputt = self.paket({"a.py": 'from .i18n import _\nx = _("Missing")\n'})
        ausgabe = io.StringIO()
        with contextlib.redirect_stdout(ausgabe):
            self.assertEqual(check_i18n.main(["--quiet", kaputt]), 1)
        self.assertIn("error: a.py:2: msgid 'Missing'", ausgabe.getvalue())

    def test_clean_package(self):
        fehler, hinweise = self.pruefe({
            "a.py": 'from .i18n import _, n_, N_\nfrom . import i18n\n'
                    'x = [_("Fan"), _("CPU"), N_("Pump"), i18n._("{a} of {b}", a=1, b=2), n_("{n} fan", "{n} fans", 2)]\n',
            "lang/de/core.py": 'TEXTE = {"Fan": "Lüfter", "Pump": "Pumpe", "{a} of {b}": "{a} von {b}"}\n'
                               'MEHRZAHL = {("{n} fan", "{n} fans"): ("{n} Lüfter", "{n} Lüfter")}\n'
                               'GLEICH = frozenset(("CPU",))\n'})
        self.assertEqual((fehler, hinweise), ([], []))

    def test_missing_msgid(self):
        fehler, _h = self.pruefe({"a.py": 'x = _("Fan")\ny = N_("Pump")\nz = n_("{n} a", "{n} b", 2)\n'})
        self.assertEqual(len(fehler), 3, fehler)
        self.assert_fehler(fehler, "a.py:1", "'Fan'", "not in the 'de' catalog")
        self.assert_fehler(fehler, "a.py:2", "'Pump'")
        self.assert_fehler(fehler, "a.py:3", "plural")

    def test_conflicting_duplicate_msgids_are_rejected(self):
        fehler, _h = self.pruefe({"lang/de/core.py": 'TEXTE = {"Fan": "Lüfter"}\nMEHRZAHL = {}\n',
                                  "lang/de/gpu.py": 'TEXTE = {"Fan": "Ventilator"}\nMEHRZAHL = {}\n',
                                  "a.py": 'x = _("Fan")\n'}, ("core", "gpu"))
        self.assertEqual(len(fehler), 1, fehler)
        self.assert_fehler(fehler, "lang/de/gpu.py:1", "two different translations", "lang/de/core.py:1")

    def test_conflict_inside_one_fragment(self):
        """A dict literal silently keeps the last of two equal keys; the check reads the source instead."""
        fehler, _h = self.pruefe({"lang/de/core.py": 'TEXTE = {"Fan": "Lüfter",\n "Fan": "Ventilator"}\nMEHRZAHL = {}\n',
                                  "a.py": 'x = _("Fan")\n'})
        self.assert_fehler(fehler, "lang/de/core.py:2", "two different translations")

    def test_same_translation_in_two_fragments_is_a_note(self):
        fehler, hinweise = self.pruefe({"lang/de/core.py": 'TEXTE = {"Fan": "Lüfter"}\nMEHRZAHL = {}\n',
                                        "lang/de/gpu.py": 'TEXTE = {"Fan": "Lüfter"}\nMEHRZAHL = {}\n',
                                        "a.py": 'x = _("Fan")\n'}, ("core", "gpu"))
        self.assertEqual(fehler, [])
        self.assertEqual(len(hinweise), 1, hinweise)
        self.assertIn("consolidate into core.py", hinweise[0])

    def test_unused_entries_are_judged_over_the_merged_catalog(self):
        dateien = {"lang/de/core.py": 'TEXTE = {"Fan": "Lüfter", "Pump": "Pumpe"}\n'
                                      'MEHRZAHL = {("{n} a", "{n} b"): ("{n} c", "{n} d")}\nGLEICH = {"CPU", "GPU"}\n',
                   "lang/de/gpu.py": 'TEXTE = {"Load": "Last"}\nMEHRZAHL = {}\n',
                   "a.py": 'x = _("Fan"), _("Load"), _("GPU")\n'}
        fehler, hinweise = self.pruefe(dateien, ("core", "gpu"))
        self.assertEqual(fehler, [])
        self.assertEqual(len(hinweise), 3, hinweise)
        for teil in ("'Pump'", "('{n} a', '{n} b')", "'CPU' (GLEICH)"):
            self.assert_fehler(hinweise, teil, "not used")
        fehler, hinweise = self.pruefe(dateien, ("core", "gpu"), streng=True)
        self.assertEqual((len(fehler), hinweise), (3, []))

    def test_placeholders(self):
        fehler, _h = self.pruefe({
            "lang/de/core.py": 'TEXTE = {"{a} of {b}": "{a} von {c}", "{} x": "{} y", "ok {a}": "gut {a:>5}",\n'
                               ' "Fan": "Lüfter {n}"}\n'
                               'MEHRZAHL = {("one of {m}", "{n} of {m}"): ("eins von {m}", "{n} von {m}"),\n'
                               ' ("{n} a", "{n} b"): ("{n} c", "{x} d")}\n',
            "a.py": 'x = [_("{a} of {b}", a=1, b=2), _("{} x"), _("ok {a}", a=1), _("Fan"),\n'
                    ' n_("one of {m}", "{n} of {m}", 2, m=3), n_("{n} a", "{n} b", 1)]\n'})
        self.assert_fehler(fehler, "lang/de/core.py:1", "'{a} of {b}'", "placeholders differ")
        self.assert_fehler(fehler, "lang/de/core.py:1", "'{} x'", "must be named")
        self.assert_fehler(fehler, "lang/de/core.py:2", "'Fan'", "placeholders differ")
        self.assert_fehler(fehler, "lang/de/core.py:4", "placeholders differ")
        self.assert_fehler(fehler, "a.py:1", "'{} x'", "must be named")
        self.assertEqual(len(fehler), 5, fehler)

    def test_call_without_a_value_for_a_placeholder(self):
        fehler, _h = self.pruefe({
            "lang/de/core.py": 'TEXTE = {"{a} of {b}": "{a} von {b}"}\n'
                               'MEHRZAHL = {("{n} a of {m}", "{n} b of {m}"): ("{n} c von {m}", "{n} d von {m}")}\n',
            "a.py": 'w = {}\nx = [_("{a} of {b}", a=1), _("{a} of {b}"), _("{a} of {b}", **w),\n'
                    ' n_("{n} a of {m}", "{n} b of {m}", 2)]\n'})
        self.assertEqual(len(fehler), 2, fehler)
        self.assert_fehler(fehler, "a.py:2", "no value for placeholder b")
        self.assert_fehler(fehler, "a.py:3", "no value for placeholder m")

    def test_incomplete_plural(self):
        for eintrag in ('("{n} a", "{n} b"): ("{n} c",)', '("{n} a",): ("{n} c", "{n} d")',
                        '("{n} a", "{n} b"): ("{n} c", "")', '"{n} a": "{n} c"'):
            with self.subTest(eintrag=eintrag):
                fehler, _h = self.pruefe({"lang/de/core.py": "TEXTE = {}\nMEHRZAHL = {%s}\n" % eintrag})
                self.assert_fehler(fehler, "lang/de/core.py:2", "incomplete")

    def test_non_literal_msgid(self):
        fehler, _h = self.pruefe({"a.py": 'from . import i18n\nt = "Fan"\nx = _(t)\ny = _(f"Fan {t}")\n'
                                          'z = n_("{n} a", t, 2)\nu = i18n._(t + "x")\nv = N_(t)\nw = _()\n'
                                          'ok = i18n.uebersetze(t)\nfor _ in range(2): pass\n'})
        self.assertEqual(sorted(z.split(": ")[0] for z in fehler), ["a.py:3", "a.py:4", "a.py:5", "a.py:6", "a.py:7",
                                                                    "a.py:8"], fehler)
        self.assert_fehler(fehler, "a.py:3", "literal msgid")

    def test_german_left_in_a_marked_file(self):
        fehler, _h = self.pruefe({
            "a.py": '"""Modul für Lüfter und Pumpe."""\n# i18n: done\n\n'
                    'def f():\n    """nicht übersetzt: der Speicher"""\n    return "Kühlmittel"\n\n'
                    'A = "Fan und Pump"\nB = f"Fehler {A}"\nC = "kühlung"\nD = ["--lüfter", "übersicht"]\n'
                    'E = "Prozesse"\nF = "page kühlung"\n',
            "b.py": 'A = "nicht übersetzt, kein Fehler"\n'})
        orte = sorted(z.split(": ")[0] for z in fehler)
        self.assertEqual(orte, ["a.py:11", "a.py:12", "a.py:6", "a.py:8", "a.py:9"], fehler)
        self.assert_fehler(fehler, "a.py:6", "Kühlmittel")
        self.assert_fehler(fehler, "a.py:8", "und")
        self.assert_fehler(fehler, "a.py:9", "Fehler")
        self.assert_fehler(fehler, "a.py:11", "übersicht")
        self.assert_fehler(fehler, "a.py:12", "Prozesse")

    def test_marker_must_be_a_comment_line_of_its_own(self):
        fehler, _h = self.pruefe({"a.py": 'A = "# i18n: done"\nB = "Lüfter"  # i18n: done later\n'})
        self.assertEqual(fehler, [])
        fehler, _h = self.pruefe({"a.py": '"""x"""\n    # i18n: done\nB = "Lüfter"\n'})
        self.assertEqual(len(fehler), 1, fehler)

    def test_stop_words_do_not_match_inside_english_words(self):
        englisch = ("No sensor found", "Temperature limit reached", "funding refund under bound", "Submit a commit",
                    "Convert the inventory", "keine-Frage".replace("keine", "Keine"), "Wired or wireless",
                    "Und so", "MIT license", "Von Neumann", "Oder river", "pumped, Pumpen station",
                    "undo", "mitigation", "order", "nichts", "Temperaturen", "bitter", "Nutzerin")
        for text in englisch:
            with self.subTest(text=text):
                self.assertEqual(check_i18n.deutsche_woerter(text), [])
        fehler, _h = self.pruefe({"a.py": "# i18n: done\nA = %r\n" % (englisch,)})
        self.assertEqual(fehler, [])

    def test_stop_words_match_as_whole_words(self):
        for text, wort in (("Fan und Pump", "und"), ("on oder off", "oder"), ("nicht ok", "nicht"), ("kein x", "kein"),
                           ("keine x", "keine"), ("a von b", "von"), ("mit x", "mit"), ("bitte warten", "bitte"),
                           ("x wird y", "wird"), ("Pumpe an", "Pumpe"), ("Speicher voll", "Speicher"),
                           ("Leistung: 5 W", "Leistung"), ("Prozess 5", "Prozess"), ("5 Prozesse", "Prozesse"),
                           ("Prozessor", "Prozessor"), ("(Fehler)", "Fehler"), ("Temperatur", "Temperatur"),
                           ("gespeichert.", "gespeichert"), ("Nutzer", "Nutzer"), ("Befehl", "Befehl"),
                           ("Laufwerk", "Laufwerk"), ("und/oder", "und"), ("Daten für x", "für"),
                           ("es läuft", "läuft"), ("Lüfter 1", "Lüfter"), ("Kühlung", "Kühlung"),
                           ("Kühlmittel", "Kühlmittel"), ("Größe", "Größe"), ("x-Straße", "Straße"),
                           ("ÄNDERN", "ÄNDERN")):
            with self.subTest(text=text):
                self.assertIn(wort, check_i18n.deutsche_woerter(text))
        self.assertEqual(check_i18n.deutsche_woerter("page kühlung", frozenset(("kühlung",))), [])
        self.assertEqual(check_i18n.deutsche_woerter("--lüfter", frozenset(("--lüfter",))), [])
        self.assertEqual(check_i18n.deutsche_woerter("Kühlung", frozenset(("kühlung",))), ["Kühlung"])

    def test_column_widths(self):
        fehler, _h = self.pruefe({
            "lang/de/core.py": 'TEXTE = {"USER": "NUTZER", "TYPE": "ARTEN", "COMMAND": "BEFEHL", "READ": "LIEST"}\n'
                               'MEHRZAHL = {}\nGLEICH = {"PID", "VIRTUAL"}\n',
            "ui/tables.py": 'S = {\n "a": Spalte(N_("PID"), 7, 0),\n "b": Spalte(N_("USER"), -8, 0),\n'
                            ' "c": Spalte(N_("TYPE"), 4, 0),\n "d": Spalte(N_("COMMAND"), 0, 0),\n'
                            ' "e": Spalte(titel=N_("VIRTUAL"), breite=-5),\n "f": Spalte(N_("READ"), 5, 0),\n'
                            ' "g": Spalte("LANGTEXT", 3, 0),\n}\n'})
        self.assertEqual(len(fehler), 5, fehler)
        self.assert_fehler(fehler, "ui/tables.py:4", "'ARTEN' (de)", "(4)")
        self.assert_fehler(fehler, "ui/tables.py:6", "'VIRTUAL' (en)", "(5)")
        self.assert_fehler(fehler, "ui/tables.py:6", "'VIRTUAL' (de)")
        self.assert_fehler(fehler, "ui/tables.py:8", "'LANGTEXT' (en)")

    def test_fragment_list_and_files_must_agree(self):
        fehler, _h = self.pruefe({"lang/de/extra.py": LEER})
        self.assert_fehler(fehler, "lang/de/extra.py", "not listed in FRAGMENTE")
        fehler, _h = self.pruefe({"lang/de/__init__.py": 'FRAGMENTE = ("core", "gone")\n'})
        self.assert_fehler(fehler, "lang/de/gone.py", "missing")

    def test_broken_fragment(self):
        fehler, _h = self.pruefe({"lang/de/core.py": "TEXTE = {\n"})
        self.assert_fehler(fehler, "lang/de/core.py", "cannot read")
        fehler, _h = self.pruefe({"lang/de/core.py": 'TEXTE = dict(a="b")\nMEHRZAHL = {}\nGLEICH = 3\n'})
        self.assert_fehler(fehler, "TEXTE must be a dict literal")
        self.assert_fehler(fehler, "GLEICH must be")
        fehler, _h = self.pruefe({"lang/de/core.py": 'TEXTE = {"Fan": "Fan"}\nMEHRZAHL = {}\nGLEICH = ("Fan",)\n',
                                  "a.py": 'x = _("Fan")\n'})
        self.assert_fehler(fehler, "'Fan'", "also listed in GLEICH")

    def test_catalogs_are_not_scanned_as_source(self):
        namen = [name for name, _pfad in check_i18n.quelldateien(os.path.join(SRC, "cpuinfo"))]
        self.assertIn("i18n.py", namen)
        self.assertIn("fmt.py", namen)
        self.assertFalse([n for n in namen if n.startswith("lang/")])


class EchterKatalog(MitSprache):
    def test_runtime_tables_equal_what_the_check_reads(self):
        katalog = check_i18n.lade_katalog(os.path.join(SRC, "cpuinfo"), "de")
        self.assertEqual(katalog.fehler, [])
        texte, mehrzahl = lang.lade("de")
        self.assertEqual(texte, katalog.texte)
        self.assertEqual(mehrzahl, katalog.mehrzahl)

    def test_converted_files_are_marked(self):
        for name in ("i18n.py", "fmt.py"):
            self.assertTrue(check_i18n.MARKE.search(check_i18n.lies(os.path.join(SRC, "cpuinfo", name))), name)


if __name__ == "__main__":
    unittest.main()
