#!/usr/bin/env python3
"""Static checks of the translation catalog against the source. AST based, imports nothing."""

from __future__ import annotations

import ast
import os
import re
import string
import sys

MARKE = re.compile(r"^[ \t]*# i18n: done[ \t]*$", re.M)
FUNKTIONEN = ("_", "n_", "N_")
UMLAUT = re.compile(r"\w*[äöüÄÖÜß]\w*")
# German words that must not be left in a converted file. They match as whole words and case-sensitively,
# so "und" does not hit "found" and "mit" does not hit "limit". A trailing "…" in the design is a prefix.
STOPPWORTE = ("und", "oder", "nicht", "kein", "keine", "von", "für", "mit", "bitte", "wird", "läuft",
              "Lüfter", "Pumpe", "Speicher", "Leistung", "Fehler", "Temperatur", "gespeichert",
              "Nutzer", "Befehl", "Laufwerk")
STOPP_ANFAENGE = ("Kühl", "Prozess")
STOPP = re.compile(r"\b(?:(?:%s)|(?:%s)\w*)\b" % ("|".join(map(re.escape, STOPPWORTE)),
                                                 "|".join(map(re.escape, STOPP_ANFAENGE))))


def paket_ordner() -> str:
    return os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src", "cpuinfo")


def lies(pfad: str) -> str:
    with open(pfad, encoding="utf-8", newline="") as datei:
        return datei.read()


def quelldateien(paket: str) -> list:
    """(relative name, path) of every module of the package except the catalogs below lang/."""
    dateien = []
    for ordner, unterordner, namen in os.walk(paket):
        unterordner[:] = sorted(u for u in unterordner if u != "__pycache__"
                                and not (ordner == paket and u == "lang"))
        for name in sorted(namen):
            if name.endswith(".py"):
                pfad = os.path.join(ordner, name)
                dateien.append((os.path.relpath(pfad, paket).replace(os.sep, "/"), pfad))
    return dateien


def platzhalter(text: str):
    """The set of field names of a format string; None when it is not a valid format string."""
    try:
        return {feld.split(".")[0].split("[")[0] for _, feld, _, _ in string.Formatter().parse(text)
                if feld is not None}
    except ValueError:
        return None


def deutsche_woerter(text: str, intern=frozenset()) -> list:
    """Words of a string literal that look German: umlauts or a stop word, unless listed in INTERN."""
    if text in intern:
        return []
    funde = []
    for wort in UMLAUT.findall(text) + STOPP.findall(text):
        if wort not in intern and wort not in funde:
            funde.append(wort)
    return funde


# ---------------------------------------------------------------------------------------------------
# catalog


def _literal(knoten):
    """Value of a literal; also frozenset((...)) and set((...)) around a literal."""
    if (isinstance(knoten, ast.Call) and isinstance(knoten.func, ast.Name)
            and knoten.func.id in ("frozenset", "set") and not knoten.keywords):
        return frozenset(_literal(knoten.args[0])) if knoten.args else frozenset()
    return ast.literal_eval(knoten)


def _zuweisungen(baum) -> dict:
    """name -> value node of the simple module-level assignments."""
    werte = {}
    for teil in baum.body:
        if isinstance(teil, ast.Assign) and len(teil.targets) == 1 and isinstance(teil.targets[0], ast.Name):
            werte[teil.targets[0].id] = teil.value
        elif isinstance(teil, ast.AnnAssign) and isinstance(teil.target, ast.Name) and teil.value is not None:
            werte[teil.target.id] = teil.value
    return werte


class Katalog:
    """The merged catalog of one language, read from the fragment files without importing them."""

    def __init__(self, code: str):
        self.code = code
        self.texte = {}         # msgid -> text
        self.mehrzahl = {}      # (one, many) -> (one, many)
        self.gleich = set()
        self.ort = {}           # (kind, msgid) -> "file:line" of the first definition
        self.fehler = []
        self.hinweise = []

    def _eintrag(self, art, ziel, msgid, text, ort):
        alt = ziel.get(msgid)
        if alt is None:
            ziel[msgid] = text
            self.ort[art, msgid] = ort
        elif alt != text:
            self.fehler.append(f"{ort}: msgid {msgid!r} has two different translations: {text!r} here and "
                               f"{alt!r} at {self.ort[art, msgid]}")
        else:
            self.hinweise.append(f"{ort}: msgid {msgid!r} is repeated with the same translation "
                                 f"(first at {self.ort[art, msgid]}); consolidate into core.py")

    def lies_fragment(self, pfad: str, anzeige: str) -> None:
        try:
            werte = _zuweisungen(ast.parse(lies(pfad), pfad))
        except (OSError, SyntaxError, ValueError) as fehler:
            self.fehler.append(f"{anzeige}: cannot read the fragment: {fehler}")
            return
        for art, ziel in (("TEXTE", self.texte), ("MEHRZAHL", self.mehrzahl)):
            knoten = werte.get(art)
            if knoten is None:
                self.fehler.append(f"{anzeige}: {art} is missing")
                continue
            if not isinstance(knoten, ast.Dict):
                self.fehler.append(f"{anzeige}:{knoten.lineno}: {art} must be a dict literal")
                continue
            for k, v in zip(knoten.keys, knoten.values):
                ort = f"{anzeige}:{(k or v).lineno}"
                try:
                    msgid, text = ast.literal_eval(k), ast.literal_eval(v)
                except (ValueError, TypeError, SyntaxError):
                    self.fehler.append(f"{ort}: {art} entries must be literals")
                    continue
                if art == "TEXTE":
                    if not (isinstance(msgid, str) and isinstance(text, str)):
                        self.fehler.append(f"{ort}: TEXTE maps text to text, found {msgid!r}: {text!r}")
                        continue
                    self._pruefe_platzhalter(ort, msgid, [msgid], [text])
                    if msgid == text:
                        self.hinweise.append(f"{ort}: {msgid!r} is translated to itself; it belongs in GLEICH")
                else:
                    if not (isinstance(msgid, tuple) and isinstance(text, tuple) and len(msgid) == 2
                            and len(text) == 2 and all(isinstance(t, str) and t for t in msgid + text)):
                        self.fehler.append(f"{ort}: plural entry {msgid!r} is incomplete: both sides need "
                                           "two non-empty forms")
                        continue
                    self._pruefe_platzhalter(ort, msgid, msgid, text)
                self._eintrag(art, ziel, msgid, text, ort)
        knoten = werte.get("GLEICH")
        if knoten is not None:
            try:
                gleich = _literal(knoten)
                if isinstance(gleich, (str, bytes, dict)) or not all(isinstance(t, str) for t in gleich):
                    raise ValueError("not a collection of texts")
            except (ValueError, TypeError, SyntaxError):
                self.fehler.append(f"{anzeige}:{knoten.lineno}: GLEICH must be a literal collection of texts")
            else:
                for msgid in gleich:
                    self.ort.setdefault(("GLEICH", msgid), f"{anzeige}:{knoten.lineno}")
                self.gleich.update(gleich)

    def _pruefe_platzhalter(self, ort, msgid, quelle, ziel) -> None:
        felder = [[platzhalter(t) for t in seite] for seite in (quelle, ziel)]
        if any(f is None for seite in felder for f in seite):
            if any(f is not None for seite in felder for f in seite):
                self.fehler.append(f"{ort}: {msgid!r}: malformed braces in the msgid or in the translation")
            return
        vorn, hinten = set().union(*felder[0]), set().union(*felder[1])
        if "" in vorn or "" in hinten or any(n.isdigit() for n in vorn | hinten):
            self.fehler.append(f"{ort}: {msgid!r}: placeholders must be named")
        if vorn != hinten:
            self.fehler.append(f"{ort}: {msgid!r}: placeholders differ: {sorted(vorn)} in the msgid, "
                               f"{sorted(hinten)} in the translation")

    def abschluss(self) -> None:
        for msgid in sorted(self.gleich & set(self.texte)):
            self.fehler.append(f"{self.ort['TEXTE', msgid]}: {msgid!r} is translated and also listed in GLEICH")

    def text(self, msgid: str) -> str:
        return self.texte.get(msgid, msgid)


def lade_katalog(paket: str, code: str) -> Katalog:
    """Reads every fragment of lang/<code>/ and compares the files with FRAGMENTE of its __init__.py."""
    katalog = Katalog(code)
    ordner = os.path.join(paket, "lang", code)
    try:
        vorhanden = sorted(n[:-3] for n in os.listdir(ordner) if n.endswith(".py") and n != "__init__.py")
    except OSError as fehler:
        katalog.fehler.append(f"lang/{code}: {fehler}")
        return katalog
    genannt = None
    try:
        knoten = _zuweisungen(ast.parse(lies(os.path.join(ordner, "__init__.py")))).get("FRAGMENTE")
        genannt = list(ast.literal_eval(knoten)) if knoten is not None else None
    except (OSError, SyntaxError, ValueError, TypeError):
        pass
    if genannt is None:
        katalog.fehler.append(f"lang/{code}/__init__.py: FRAGMENTE (a literal tuple of fragment names) is missing")
        genannt = vorhanden
    for name in sorted(set(vorhanden) ^ set(genannt)):
        katalog.fehler.append(f"lang/{code}/{name}.py: " + ("file is not listed in FRAGMENTE"
                                                           if name in vorhanden else "listed in FRAGMENTE but missing"))
    for name in [n for n in genannt if n in vorhanden] + [n for n in vorhanden if n not in genannt]:
        katalog.lies_fragment(os.path.join(ordner, name + ".py"), f"lang/{code}/{name}.py")
    katalog.abschluss()
    return katalog


def sprachen(paket: str) -> list:
    try:
        return sorted(n for n in os.listdir(os.path.join(paket, "lang"))
                      if n != "__pycache__" and os.path.isdir(os.path.join(paket, "lang", n)))
    except OSError:
        return []


def lies_intern(paket: str) -> frozenset:
    """i18n.INTERN, read from the source."""
    try:
        knoten = _zuweisungen(ast.parse(lies(os.path.join(paket, "i18n.py")))).get("INTERN")
        return frozenset(_literal(knoten)) if knoten is not None else frozenset()
    except (OSError, SyntaxError, ValueError, TypeError):
        return frozenset()


# ---------------------------------------------------------------------------------------------------
# source


def _aufruf_name(knoten):
    """'_', 'n_' or 'N_' when the call is one of the translation functions (bare or as i18n.<name>)."""
    func = knoten.func
    if isinstance(func, ast.Name) and func.id in FUNKTIONEN:
        return func.id
    if (isinstance(func, ast.Attribute) and func.attr in FUNKTIONEN and isinstance(func.value, ast.Name)
            and func.value.id == "i18n"):
        return func.attr
    return None


def _text(knoten):
    return knoten.value if isinstance(knoten, ast.Constant) and isinstance(knoten.value, str) else None


def _docstrings(baum) -> set:
    orte = set()
    for knoten in ast.walk(baum):
        if isinstance(knoten, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and knoten.body:
            erster = knoten.body[0]
            if isinstance(erster, ast.Expr) and _text(erster.value) is not None:
                orte.add(id(erster.value))
    return orte


def _zahl(knoten):
    if isinstance(knoten, ast.UnaryOp) and isinstance(knoten.op, ast.USub):
        wert = _zahl(knoten.operand)
        return None if wert is None else -wert
    if isinstance(knoten, ast.Constant) and isinstance(knoten.value, int) and not isinstance(knoten.value, bool):
        return knoten.value
    return None


class Quelle:
    """What one source file uses: msgids, plural pairs, column titles, German leftovers."""

    def __init__(self, name: str, quelltext: str, intern=frozenset()):
        self.name = name
        self.fehler = []
        self.texte = {}         # msgid -> first line
        self.mehrzahl = {}      # (one, many) -> first line
        self.spalten = []       # (line, title msgid, width)
        self.fertig = bool(MARKE.search(quelltext))
        try:
            baum = ast.parse(quelltext, name)
        except (SyntaxError, ValueError) as fehler:
            self.fehler.append(f"{name}: cannot parse: {fehler}")
            return
        docstrings = _docstrings(baum) if self.fertig else set()
        for knoten in ast.walk(baum):
            if isinstance(knoten, ast.Call):
                self._aufruf(knoten)
            elif self.fertig and _text(knoten) is not None and id(knoten) not in docstrings:
                woerter = deutsche_woerter(knoten.value, intern)
                if woerter:
                    self.fehler.append(f"{name}:{knoten.lineno}: German left in a file marked '# i18n: done': "
                                       f"{', '.join(woerter)} in {knoten.value[:60]!r}")

    def _aufruf(self, knoten) -> None:
        ort = f"{self.name}:{knoten.lineno}"
        art = _aufruf_name(knoten)
        if art is None:
            if isinstance(knoten.func, ast.Name) and knoten.func.id == "Spalte":
                self._spalte(knoten)
            return
        anzahl = 2 if art == "n_" else 1
        teile = [_text(a) for a in knoten.args[:anzahl]]
        if len(teile) < anzahl or None in teile:
            self.fehler.append(f"{ort}: {art}() needs a literal msgid as "
                               + ("its first two arguments" if anzahl == 2 else "its first argument")
                               + " (use N_() in the table and i18n.uebersetze() at the place of use)")
            return
        if any(not t for t in teile):
            self.fehler.append(f"{ort}: {art}() with an empty msgid")
            return
        if art == "n_":
            self.mehrzahl.setdefault(tuple(teile), knoten.lineno)
        else:
            self.texte.setdefault(teile[0], knoten.lineno)
        felder = [platzhalter(t) for t in teile]
        if None in felder:
            if knoten.keywords or art == "n_":
                self.fehler.append(f"{ort}: {teile[0]!r}: malformed braces in a msgid that is formatted")
            return
        felder = set().union(*felder)
        if "" in felder or any(f.isdigit() for f in felder):
            self.fehler.append(f"{ort}: {teile[0]!r}: placeholders must be named")
        if art == "N_" or any(k.arg is None for k in knoten.keywords):
            return
        gegeben = {k.arg for k in knoten.keywords}
        if art == "n_":
            gegeben.add("n")
        elif not gegeben:
            return          # not formatted here: braces are plain text or filled in later
        if felder - gegeben:
            self.fehler.append(f"{ort}: {teile[0]!r}: no value for placeholder "
                               f"{', '.join(sorted(felder - gegeben))}")

    def _spalte(self, knoten) -> None:
        """Spalte(titel, breite, …): remembers title and width for the width rule."""
        werte = dict(zip(("titel", "breite"), knoten.args))
        werte.update((k.arg, k.value) for k in knoten.keywords if k.arg in ("titel", "breite"))
        titel, breite = werte.get("titel"), werte.get("breite")
        if isinstance(titel, ast.Call) and _aufruf_name(titel) and titel.args:
            titel = titel.args[0]
        titel, breite = _text(titel) if titel is not None else None, _zahl(breite) if breite is not None else None
        if titel is not None and breite is not None:
            self.spalten.append((knoten.lineno, titel, breite))


# ---------------------------------------------------------------------------------------------------
# the checks


def pruefe(paket=None, streng=False) -> tuple:
    """Runs all checks over a package directory. Returns (errors, notes) as lists of text.

    streng: catalog entries that no source file uses are errors instead of notes (release check).
    """
    paket = paket or paket_ordner()
    fehler, hinweise = [], []
    intern = lies_intern(paket)
    quellen = []
    for name, pfad in quelldateien(paket):
        try:
            quellen.append(Quelle(name, lies(pfad), intern))
        except (OSError, UnicodeDecodeError) as grund:
            fehler.append(f"{name}: cannot read: {grund}")
    for quelle in quellen:
        fehler += quelle.fehler                                 # checks 4 and 5, placeholders of the calls
    codes = sprachen(paket)
    if not codes:
        fehler.append("lang/: no catalog found")
    for code in codes:
        katalog = lade_katalog(paket, code)
        fehler += katalog.fehler                                # checks 2 (conflicts) and 3
        hinweise += katalog.hinweise
        benutzt, benutzt_mehrzahl = set(), set()
        for quelle in quellen:
            for msgid, zeile in sorted(quelle.texte.items(), key=lambda e: e[1]):       # check 1
                benutzt.add(msgid)
                if msgid not in katalog.texte and msgid not in katalog.gleich:
                    fehler.append(f"{quelle.name}:{zeile}: msgid {msgid!r} is not in the '{code}' catalog "
                                  "(add it to your fragment's TEXTE, or to GLEICH when it reads the same)")
            for paar, zeile in sorted(quelle.mehrzahl.items(), key=lambda e: e[1]):
                benutzt_mehrzahl.add(paar)
                if paar not in katalog.mehrzahl:
                    fehler.append(f"{quelle.name}:{zeile}: plural msgid {paar!r} is not in the '{code}' catalog "
                                  "(MEHRZAHL)")
            for zeile, titel, breite in quelle.spalten:                                 # check 6
                for sprache, text in (("en", titel), (code, katalog.text(titel))):
                    if breite and len(text) > abs(breite):
                        fehler.append(f"{quelle.name}:{zeile}: column title {text!r} ({sprache}) is wider than "
                                      f"its column ({abs(breite)})")
        unbenutzt = [(katalog.ort["TEXTE", m], repr(m)) for m in katalog.texte if m not in benutzt]     # check 2
        unbenutzt += [(katalog.ort["MEHRZAHL", m], repr(m)) for m in katalog.mehrzahl if m not in benutzt_mehrzahl]
        unbenutzt += [(katalog.ort["GLEICH", m], f"{m!r} (GLEICH)") for m in sorted(katalog.gleich)
                      if m not in benutzt]
        for ort, msgid in unbenutzt:
            (fehler if streng else hinweise).append(f"{ort}: catalog entry {msgid} is not used by any source file")
    return list(dict.fromkeys(fehler)), list(dict.fromkeys(hinweise))


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else list(argv)
    streng = "--strict" in argv
    leise = "--quiet" in argv
    ziele = [a for a in argv if not a.startswith("--")]
    if "--help" in argv or "-h" in argv or len(ziele) > 1:
        print("usage: check_i18n.py [--strict] [--quiet] [PACKAGE_DIR]\n"
              "  --strict  unused catalog entries are errors (release check)\n"
              "  --quiet   do not print notes")
        return 0 if len(ziele) <= 1 else 2
    fehler, hinweise = pruefe(ziele[0] if ziele else None, streng)
    if not leise:
        for zeile in hinweise:
            print("note: " + zeile)
    for zeile in fehler:
        print("error: " + zeile)
    print(f"check_i18n: {len(fehler)} error(s), {len(hinweise)} note(s)")
    return 1 if fehler else 0


if __name__ == "__main__":
    sys.exit(main())
