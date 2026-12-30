"""German catalog: merges the fragments of the owning work packages."""

from __future__ import annotations

# One fragment per owning work package. core.py holds the shared vocabulary.
FRAGMENTE = ("core", "cpu", "gpu", "cooling", "system", "procs", "install",
             "ui_main", "ui_cpu", "ui_gpu", "ui_cooling", "ui_mem", "ui_llm", "ui_proc")


def lade() -> tuple:
    """(texte, mehrzahl) merged from all fragments; raises lang.KatalogFehler on conflicting translations."""
    from importlib import import_module
    from .. import verbinde
    return verbinde((name, import_module("." + name, __name__)) for name in FRAGMENTE)
