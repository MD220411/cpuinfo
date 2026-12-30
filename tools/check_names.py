#!/usr/bin/env python3
"""Static checks for every Python file: unresolved global names and the Python 3.8 floor."""

from __future__ import annotations

import ast
import builtins
import os
import symtable
import sys

# Names that exist in every module without being assigned in its source.
MODUL_NAMEN = frozenset((
    "__name__", "__file__", "__doc__", "__package__", "__spec__", "__loader__", "__path__",
    "__builtins__", "__debug__", "__class__", "__annotations__", "__dict__", "__qualname__", "__module__",
    "WindowsError",
))

# Attribute names that only exist after Python 3.8, whatever the object is.
SPAETE_ATTRIBUTE = {
    "removeprefix": "str.removeprefix (3.9)",
    "removesuffix": "str.removesuffix (3.9)",
    "bit_count": "int.bit_count (3.10)",
    "is_relative_to": "PurePath.is_relative_to (3.9)",
    "BooleanOptionalAction": "argparse.BooleanOptionalAction (3.9)",
    "getdefaultlocale": "locale.getdefaultlocale (deprecated, removed in 3.15)",
}
# (module, attribute) pairs that only exist after Python 3.8.
SPAETE_MODUL_ATTRIBUTE = {
    ("functools", "cache"): "functools.cache (3.9)",
    ("ast", "unparse"): "ast.unparse (3.9)",
    ("math", "lcm"): "math.lcm (3.9)",
    ("resources", "files"): "importlib.resources.files (3.9)",
    ("importlib.resources", "files"): "importlib.resources.files (3.9)",
    ("locale", "getdefaultlocale"): "locale.getdefaultlocale (deprecated, removed in 3.15)",
    ("argparse", "BooleanOptionalAction"): "argparse.BooleanOptionalAction (3.9)",
}
SPAETE_MODULE = {"zoneinfo": "zoneinfo (3.9)", "tomllib": "tomllib (3.11)"}
EINGEBAUTE_GENERISCHE = frozenset(("list", "dict", "tuple", "set", "frozenset", "type"))


def _tabellen(tabelle):
    yield tabelle
    for kind in tabelle.get_children():
        yield from _tabellen(kind)


def globale_namen(quelle: str, datei: str = "<string>"):
    """Returns (defined, read): the names bound at module level and the names read as globals anywhere."""
    oben = symtable.symtable(quelle, datei, "exec")
    definiert, gelesen = set(), set()
    for tabelle in _tabellen(oben):
        ist_modul = tabelle is oben
        if not ist_modul and tabelle.get_type() not in ("function", "class") and (
                str(tabelle.get_type()).lower().split(".")[-1] not in ("function", "class")):
            continue    # annotation and type-parameter scopes of newer Pythons: never evaluated at runtime
        for symbol in tabelle.get_symbols():
            name = symbol.get_name()
            gebunden = symbol.is_assigned() or symbol.is_imported() or symbol.is_namespace()
            if ist_modul:
                if gebunden:
                    definiert.add(name)
                if symbol.is_referenced():
                    gelesen.add(name)
            elif symbol.is_global():
                if gebunden:
                    definiert.add(name)     # "global x" followed by an assignment inside a function
                if symbol.is_referenced():
                    gelesen.add(name)
    return definiert, gelesen


def ungeloeste(quelle: str, datei: str = "<string>") -> set:
    """Global names that a module reads but neither defines nor imports nor finds in builtins."""
    definiert, gelesen = globale_namen(quelle, datei)
    return {name for name in gelesen - definiert if not hasattr(builtins, name) and name not in MODUL_NAMEN}


def _zeile_von(baum, name):
    zeilen = [k.lineno for k in ast.walk(baum) if isinstance(k, ast.Name) and k.id == name]
    return min(zeilen, default=0)


def _anmerkungen(baum):
    """Every annotation expression of a module."""
    for knoten in ast.walk(baum):
        if isinstance(knoten, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if knoten.returns is not None:
                yield knoten.returns
            argumente = knoten.args
            alle = list(argumente.args) + list(argumente.kwonlyargs) + list(getattr(argumente, "posonlyargs", []))
            alle += [a for a in (argumente.vararg, argumente.kwarg) if a is not None]
            for argument in alle:
                if argument.annotation is not None:
                    yield argument.annotation
        elif isinstance(knoten, ast.AnnAssign):
            yield knoten.annotation


def _braucht_future(anmerkung) -> bool:
    for knoten in ast.walk(anmerkung):
        if isinstance(knoten, ast.BinOp) and isinstance(knoten.op, ast.BitOr):
            return True
        if isinstance(knoten, ast.Subscript) and isinstance(knoten.value, ast.Name) and (
                knoten.value.id in EINGEBAUTE_GENERISCHE):
            return True
    return False


def _hat_future(baum) -> bool:
    return any(isinstance(k, ast.ImportFrom) and k.module == "__future__"
               and any(a.name == "annotations" for a in k.names) for k in baum.body)


def _punktname(knoten):
    """'a.b.c' for a chain of names and attributes, else None."""
    teile = []
    while isinstance(knoten, ast.Attribute):
        teile.append(knoten.attr)
        knoten = knoten.value
    if isinstance(knoten, ast.Name):
        teile.append(knoten.id)
        return ".".join(reversed(teile))
    return None


def _ist_dict(knoten) -> bool:
    return isinstance(knoten, (ast.Dict, ast.DictComp))


def regeln_38(baum, quelle: str):
    """Yields (line, message) for every construct that Python 3.8 does not have."""
    try:
        ast.parse(quelle, feature_version=(3, 8))
    except SyntaxError as fehler:
        yield fehler.lineno or 0, f"syntax newer than Python 3.8: {fehler.msg}"
    if not _hat_future(baum):
        for anmerkung in _anmerkungen(baum):
            if _braucht_future(anmerkung):
                yield anmerkung.lineno, "annotation needs 'from __future__ import annotations' on Python 3.8"
                break
    for knoten in ast.walk(baum):
        if isinstance(knoten, ast.Attribute):
            if knoten.attr in SPAETE_ATTRIBUTE:
                yield knoten.lineno, f"not in Python 3.8: {SPAETE_ATTRIBUTE[knoten.attr]}"
            else:
                basis = _punktname(knoten.value)
                if basis and (basis, knoten.attr) in SPAETE_MODUL_ATTRIBUTE:
                    yield knoten.lineno, f"not in Python 3.8: {SPAETE_MODUL_ATTRIBUTE[(basis, knoten.attr)]}"
        elif isinstance(knoten, ast.Import):
            for alias in knoten.names:
                if alias.name.split(".")[0] in SPAETE_MODULE:
                    yield knoten.lineno, f"not in Python 3.8: {SPAETE_MODULE[alias.name.split('.')[0]]}"
        elif isinstance(knoten, ast.ImportFrom):
            modul = knoten.module or ""
            if modul.split(".")[0] in SPAETE_MODULE:
                yield knoten.lineno, f"not in Python 3.8: {SPAETE_MODULE[modul.split('.')[0]]}"
            for alias in knoten.names:
                if (modul, alias.name) in SPAETE_MODUL_ATTRIBUTE:
                    yield knoten.lineno, f"not in Python 3.8: {SPAETE_MODUL_ATTRIBUTE[(modul, alias.name)]}"
                elif alias.name in SPAETE_ATTRIBUTE and modul in ("argparse", "locale"):
                    yield knoten.lineno, f"not in Python 3.8: {SPAETE_ATTRIBUTE[alias.name]}"
                if alias.name == "*":
                    yield knoten.lineno, "'import *' hides where a name comes from"
        elif isinstance(knoten, ast.Call):
            ziel = _punktname(knoten.func)
            schluessel = {k.arg for k in knoten.keywords}
            if ziel == "zip" and "strict" in schluessel:
                yield knoten.lineno, "not in Python 3.8: zip(strict=) (3.10)"
            if ziel in ("shutil.rmtree", "rmtree") and "onexc" in schluessel:
                yield knoten.lineno, "not in Python 3.8: shutil.rmtree(onexc=) (3.12)"
            if ziel in ("isinstance", "issubclass") and len(knoten.args) == 2 and (
                    isinstance(knoten.args[1], ast.BinOp) and isinstance(knoten.args[1].op, ast.BitOr)):
                yield knoten.lineno, "not in Python 3.8: 'X | Y' as a runtime type (3.10)"
        elif isinstance(knoten, ast.AugAssign) and isinstance(knoten.op, ast.BitOr) and _ist_dict(knoten.value):
            yield knoten.lineno, "not in Python 3.8: dict '|=' (3.9), use .update()"
        elif isinstance(knoten, ast.BinOp) and isinstance(knoten.op, ast.BitOr) and (
                _ist_dict(knoten.left) or _ist_dict(knoten.right)):
            yield knoten.lineno, "not in Python 3.8: dict '|' (3.9)"


def pruefe(pfad: str) -> list:
    """All findings of one file as (line, message)."""
    try:
        with open(pfad, encoding="utf-8") as datei:
            quelle = datei.read()
    except (OSError, UnicodeDecodeError) as fehler:
        return [(0, f"unreadable: {fehler}")]
    if "\r" in quelle:
        return [(0, "CR line endings (files must use LF)")]
    try:
        baum = ast.parse(quelle, pfad)
    except SyntaxError as fehler:
        return [(fehler.lineno or 0, f"syntax error: {fehler.msg}")]
    funde = [(_zeile_von(baum, name), f"undefined name '{name}'") for name in ungeloeste(quelle, pfad)]
    funde.extend(regeln_38(baum, quelle))
    return sorted(set(funde))


def dateien(ziele):
    for ziel in ziele:
        if os.path.isfile(ziel):
            yield ziel
            continue
        for ordner, unterordner, namen in os.walk(ziel):
            unterordner[:] = sorted(u for u in unterordner if u != "__pycache__" and not u.startswith("."))
            for name in sorted(namen):
                if name.endswith(".py"):
                    yield os.path.join(ordner, name)


def main(argumente=None) -> int:
    ziele = list(sys.argv[1:] if argumente is None else argumente)
    if not ziele:
        print("usage: check_names.py PATH [PATH ...]", file=sys.stderr)
        return 2
    fehlend = [z for z in ziele if not os.path.exists(z)]
    if fehlend:
        print(f"check_names: no such path: {', '.join(fehlend)}", file=sys.stderr)
        return 2
    anzahl = fehler = 0
    for pfad in dateien(ziele):
        anzahl += 1
        for zeile, text in pruefe(pfad):
            fehler += 1
            print(f"{pfad.replace(os.sep, '/')}:{zeile}: {text}")
    print(f"check_names: {anzahl} files, {fehler} problems", file=sys.stderr)
    return 1 if fehler else 0


if __name__ == "__main__":
    sys.exit(main())
