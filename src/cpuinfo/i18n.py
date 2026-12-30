"""Translation lookup, language selection and the decimal separator."""
# i18n: done

from __future__ import annotations

import os

SPRACHEN = ("en", "de")
SPRACHE = "en"
DEZIMAL = "."

_DEZIMAL = {"de": ","}      # every language that is not listed writes "."
_geladen = None             # language code the two tables below belong to; None: nothing loaded yet
_texte = {}                 # msgid -> translation
_mehrzahl = {}              # (singular msgid, plural msgid) -> (singular, plural)
_hoerer = []                # callbacks of modules that cache translated text

# Identifiers that look German but are never shown to the user: tools/check_i18n.py
# accepts them in files marked "# i18n: done". Only identifiers that the check would otherwise report
# need an entry (umlauts or a stop word); the owner of a file adds what its converted file still needs.
INTERN = frozenset((
    # page ids
    "übersicht", "kühlung",
    # palette keys
    "heiß",
    # v1 config keys and values (also curve presets)
    "lüfter", "kühl", "kuehl",
    # German CLI aliases
    "--lüfter", "--luefter",
))


def erkenne(env=None) -> str:
    """'de' when the first variable that is set of LANGUAGE (first entry), LC_ALL, LC_MESSAGES, LANG starts with 'de'."""
    if env is None:
        env = os.environ
    for name in ("LANGUAGE", "LC_ALL", "LC_MESSAGES", "LANG"):
        wert = env.get(name) or ""
        if name == "LANGUAGE":
            wert = wert.split(":")[0]
        wert = wert.strip()
        if wert:
            return "de" if wert.lower().startswith("de") else "en"
    return "en"


def normiere(code, env=None) -> str:
    """A language code of SPRACHEN for 'en', 'de', 'de_DE.UTF-8', 'auto', None or anything unusable (then 'en')."""
    text = code.strip().lower() if isinstance(code, str) else ""
    if text in ("", "auto"):
        return erkenne(env)
    for sprache in SPRACHEN:
        if text == sprache or text[:len(sprache) + 1] in (sprache + "_", sprache + "-", sprache + "."):
            return sprache
    return "en"


def waehle(lang=None, konfig=None, env=None) -> str:
    """Selection order: --lang > env CPUINFO_LANG > config 'language' > erkenne(). Returns the code."""
    if env is None:
        env = os.environ
    for wunsch in (lang, env.get("CPUINFO_LANG"), konfig):
        if isinstance(wunsch, str) and wunsch.strip().lower() not in ("", "auto"):
            return normiere(wunsch, env)
    return erkenne(env)


def bei_wechsel(funktion) -> None:
    """Registers a callback that setze_sprache() calls; for modules that cache translated or formatted text."""
    if funktion not in _hoerer:
        _hoerer.append(funktion)


def setze_sprache(code) -> None:
    """'en' | 'de' | 'auto': sets SPRACHE and DEZIMAL and clears every cache that depends on the language."""
    global SPRACHE, DEZIMAL, _geladen, _texte, _mehrzahl
    SPRACHE = normiere(code)
    DEZIMAL = _DEZIMAL.get(SPRACHE, ".")
    _geladen, _texte, _mehrzahl = None, {}, {}
    for funktion in list(_hoerer):
        funktion()


def _lade() -> None:
    """Fills the tables for SPRACHE. English needs none, and then no catalog module is imported."""
    global _geladen, _texte, _mehrzahl
    sprache = SPRACHE
    if sprache == "en":
        _texte, _mehrzahl = {}, {}
    else:
        from . import lang
        _texte, _mehrzahl = lang.lade(sprache)
    _geladen = sprache


def _fuelle(text, kw) -> str:
    try:
        return text.format(**kw)
    except (LookupError, ValueError):       # a broken placeholder must never take the program down
        return text


def _(text, **kw) -> str:
    """The text in the active language. text is a literal English msgid; it is formatted only when kw is given."""
    if _geladen != SPRACHE:
        _lade()
    text = _texte.get(text, text)
    return _fuelle(text, kw) if kw else text


def n_(einzahl, mehrzahl, n, **kw) -> str:
    """Plural by n == 1; the text is formatted with n=n plus kw."""
    if _geladen != SPRACHE:
        _lade()
    formen = _mehrzahl.get((einzahl, mehrzahl)) or (einzahl, mehrzahl)
    kw["n"] = n
    return _fuelle(formen[0 if n == 1 else 1], kw)


def N_(text) -> str:
    """Marks a msgid for the catalog check without translating it (module-level tables)."""
    return text


def uebersetze(text, **kw) -> str:
    """Translates a msgid that was marked with N_() elsewhere; the only lookup that takes a variable."""
    if _geladen != SPRACHE:
        _lade()
    text = _texte.get(text, text)
    return _fuelle(text, kw) if kw else text


def ja_tasten() -> str:
    """Accepted 'yes' keys in lower case: always 'y', plus the letter of the active catalog ('yj' in German)."""
    eigene = _("y").lower()
    return "y" if eigene == "y" or len(eigene) != 1 else "y" + eigene
