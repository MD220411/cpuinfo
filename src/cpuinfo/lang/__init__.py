"""Catalog loader: merges the fragments of one language into two tables."""

from __future__ import annotations


class KatalogFehler(ValueError):
    """Two fragments translate the same msgid differently, or a fragment is malformed."""


def verbinde(fragmente) -> tuple:
    """Merges (name, module) pairs into (texte, mehrzahl).

    A fragment defines TEXTE = {msgid: text} and MEHRZAHL = {(one, many): (one, many)}; GLEICH (msgids that
    are the same in both languages) is only read by tools/check_i18n.py. The same msgid with two different
    translations is rejected; the same translation twice is tolerated (the check lists it).
    """
    texte, mehrzahl, herkunft = {}, {}, {}
    for name, modul in fragmente:
        for art, ziel in (("TEXTE", texte), ("MEHRZAHL", mehrzahl)):
            tabelle = getattr(modul, art, None) or {}
            if not isinstance(tabelle, dict):
                raise KatalogFehler(f"catalog fragment '{name}': {art} is not a dict")
            for msgid, text in tabelle.items():
                if art == "MEHRZAHL":
                    if not (isinstance(msgid, tuple) and isinstance(text, tuple) and len(msgid) == len(text) == 2):
                        raise KatalogFehler(f"catalog fragment '{name}': plural entry {msgid!r} needs two forms")
                    text = tuple(text)
                elif not (isinstance(msgid, str) and isinstance(text, str)):
                    raise KatalogFehler(f"catalog fragment '{name}': entry {msgid!r} is not text")
                alt = ziel.get(msgid)
                if alt is None:
                    ziel[msgid] = text
                    herkunft[art, msgid] = name
                elif alt != text:
                    raise KatalogFehler(f"msgid {msgid!r} has two translations: {alt!r} in fragment "
                                        f"'{herkunft[art, msgid]}' and {text!r} in fragment '{name}'")
    return texte, mehrzahl


def lade(code) -> tuple:
    """(texte, mehrzahl) of a language. English and unknown languages have empty tables and import nothing."""
    if code == "en" or not (isinstance(code, str) and code.isalpha() and code.islower()):
        return {}, {}
    from importlib import import_module
    try:
        modul = import_module("." + code, __name__)
    except ImportError:
        return {}, {}
    return modul.lade()
