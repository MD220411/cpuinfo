"""Tables of the screen: process columns, sort menu, signals and the help text."""
# i18n: done

from __future__ import annotations

import signal
from collections import namedtuple

from . import state
from .. import config, host, paths
from ..fmt import cpu_text, groesse, rate, rechenzeit, zahl
from ..i18n import N_, _, uebersetze
from ..konst import ZEITSTUFEN
from ..procs import start_text


NIE = 10**6     # columns that only appear when the user wants them
# titel and name are msgids. ab: shown from this width of the window on. breite: negative is left-aligned; the title
# has to fit in every language (tools/check_i18n.py looks at that).
Spalte = namedtuple("Spalte", "titel breite ab text wert name")
SPALTEN = {
    "pid": Spalte(N_("PID"), 7, 0, lambda p: str(p.pid), lambda p: p.pid, N_("PID")),
    "eltern": Spalte(N_("PPID"), 7, NIE, lambda p: str(p.eltern), lambda p: p.eltern, N_("PID of the parent")),
    "nutzer": Spalte(N_("USER"), -8, 0, lambda p: p.nutzer[:8], lambda p: p.nutzer, N_("User")),
    "start": Spalte(N_("START"), 6, NIE, lambda p: start_text(p), lambda p: p.start, N_("Start time")),
    "pri": Spalte(N_("PRI"), 3, 135, lambda p: "RT" if p.pri < -99 else str(p.pri), lambda p: p.pri, N_("Priority")),
    "nice": Spalte(N_("NI"), 3, 95, lambda p: str(p.nice), lambda p: p.nice, N_("Nice")),
    "anzahl": Spalte(N_("THR"), 4, NIE, lambda p: str(p.threads), lambda p: p.threads, N_("Number of threads")),
    "virt": Spalte(N_("VIRT"), 5, 145, lambda p: groesse(p.virt), lambda p: p.virt, N_("Virtual memory")),
    "ram": Spalte(N_("RAM"), 5, 0, lambda p: groesse(p.ram), lambda p: p.ram, N_("RAM")),
    "shr": Spalte(N_("SHR"), 5, 145, lambda p: "-" if p.shr is None else groesse(p.shr), lambda p: p.shr or 0,
                  N_("Shared memory")),
    "status": Spalte(N_("S"), 1, 0, lambda p: p.status, lambda p: p.status, N_("State")),
    "kern": Spalte(N_("CPU#"), 4, NIE, lambda p: str(p.kern), lambda p: p.kern, N_("Last used CPU")),
    "cpu": Spalte(N_("CPU%"), 5, 0, lambda p: zahl(p.cpu, 1 if p.cpu < 999 else 0), lambda p: p.cpu, N_("CPU")),
    "mem": Spalte(N_("RAM%"), 5, 110, lambda p: zahl(100 * p.ram / state.ram_gesamt), lambda p: p.ram,
                  N_("RAM in %")),
    "gpu": Spalte(N_("GPU%"), 4, 0, lambda p: f"{p.gpu:.0f}" if p.gpu_gemessen and (p.gpu or p.vram) else "",
                  lambda p: p.gpu, N_("GPU")),
    "gpu_art": Spalte(N_("TYPE"), 4, NIE, lambda p: p.gpu_art, lambda p: p.gpu_art,
                      N_("GPU use: C compute, G graphics")),
    "vram": Spalte(N_("VRAM"), 5, 0, lambda p: groesse(p.vram) if p.vram else "", lambda p: p.vram, N_("VRAM")),
    "watt": Spalte(N_("WATT"), 5, 90, lambda p: zahl(p.watt) if p.watt >= 0.05 else "", lambda p: p.watt,
                   N_("Watts (estimated)")),
    "lesen": Spalte(N_("READ"), 5, 118, lambda p: "-" if p.lesen is None else rate(p.lesen), lambda p: p.lesen or 0,
                    N_("Disk read")),
    "schreiben": Spalte(N_("WRITE"), 5, 118, lambda p: "-" if p.schreiben is None else rate(p.schreiben),
                        lambda p: p.schreiben or 0, N_("Disk write")),
    "zeit": Spalte(N_("TIME"), 9, 100, lambda p: rechenzeit(p.ticks), lambda p: p.ticks, N_("CPU time")),
    "befehl": Spalte(N_("COMMAND"), 0, 0, None, lambda p: p.befehl_klein[p.programm[0]:], N_("Command")),
}
SORTIERMENUE = ["cpu", "ram", "gpu", "vram", "watt", "lesen", "schreiben", "zeit", "start", "pid", "nutzer", "befehl",
                "nice", "pri", "anzahl", "virt", "shr", "status", "kern"]
AUFSTEIGEND = {"pid", "eltern", "nutzer", "befehl", "nice", "pri", "kern"}  # the smallest one comes first
GPU_SPALTEN = {"gpu", "gpu_art", "vram"}


def spalte_da(werte, name) -> bool:
    """False for a column that stays empty on this machine: GPU columns when no card reports its processes, watts
    when nothing measures them."""
    if name in GPU_SPALTEN:
        return any(g.hat_prozesse for g in werte.gpus)
    if name == "watt":
        return bool(werte.strom.joule) or werte.gpu_watt is not None
    return True


def signale() -> list:
    """[(signal, what it does)], those that are useful by hand first"""
    liste = [(signal.SIGTERM, _("ask to end")), (signal.SIGKILL, _("kill at once, unsaved data is lost")),
             (signal.SIGINT, _("like {key}", key=_("Ctrl+C"))),
             (signal.SIGHUP, _("terminal closed; services often reload")),
             (signal.SIGSTOP, _("pause")), (signal.SIGCONT, _("continue"))]
    bekannt = {s for s, _text in liste}
    return liste + [(s, "") for s in signal.Signals if s not in bekannt]


# ---------------------------------------------------------------- help

def hilfe(werte) -> list:
    """[(key or name, text)], text None for a heading. Only keys and values that this machine has."""
    return [*_hilfe_ansichten(werte), *_hilfe_prozesse(werte), *_hilfe_kuehlung(werte), *_hilfe_last(werte),
            *_hilfe_anzeige(werte)]


def _seiten(werte) -> dict:
    """Page -> its digit, for the pages that this machine has"""
    from types import SimpleNamespace
    from .keys import Tasten
    from .theme import SEITEN
    ui = SimpleNamespace(werte=werte)
    return {seite: ziffer for ziffer, seite in enumerate(SEITEN, 1) if Tasten.hat_seite(ui, seite)}


def _hilfe_ansichten(werte):
    seiten = _seiten(werte)
    blaettern = f"↑ ↓ {_('PgUp')} {_('PgDn')}"
    yield _("Views"), None
    yield (cpu_text(seiten.values()).replace(",", ", "),
           _("open a box in full, with more values and curves. Or click the box"))
    yield "Tab", _("next page, with Shift the previous one. Esc or 0 back to the overview")
    yield "<  >", _("time span of the curves: one column stands for {spans}", spans=_zeitstufen())
    yield "C", _("like 1: every core. There {space} loads the core selected with ↑ ↓, or stops it", space=_("Space"))
    if "kühlung" in seiten:
        yield "K", (_("like 5: coolers, pumps, fans and temperatures") if werte.kuehlung.geraete else
                    _("like 5: temperatures"))
    if len(werte.gpus) > 1:
        yield "← →", _("on the GPU page: select the graphics card")
    yield blaettern, _("scroll long pages like this one")
    yield "Enter", _("details of the selected process: files, folder, environment. X ends it there too")
    yield "Esc", _("in the overview: clear selection, filter and marks")
    yield "?  F1", _("this help, and back")
    yield "Q  F10", _("quit")


def _zeitstufen() -> str:
    texte = [f"{s} s" if s < 60 else f"{s // 60} min" for s in ZEITSTUFEN]
    return _("{list} or {last}", list=", ".join(texte[:-1]), last=texte[-1])


def _hilfe_prozesse(werte):
    direkt = [f"{taste} {uebersetze(SPALTEN[spalte].titel)}" for taste, spalte in (
        ("P", "cpu"), ("M", "ram"), ("G", "gpu"), ("V", "vram"), ("W", "watt"), ("Z", "zeit"))
        if spalte_da(werte, spalte)]
    yield _("Processes"), None
    yield (f"↑ ↓ {_('PgUp')} {_('PgDn')}",
           _("select; the selection then follows the process. {home} back to the top", home=_("Home")))
    yield "← →", _("move long commands sideways; in the tree: collapse and expand")
    yield "/  F4", _("filter: only processes with this text or this PID")
    yield "F  F3", _("search: jump to a match, the list stays complete. N next match")
    yield "S  F6", _("choose the order. Directly: {keys}", keys=", ".join(direkt))
    yield "I", _("reverse the order")
    yield "E  F2", _("choose the columns")
    yield "T  F5", _("tree: who started whom")
    yield "H  O", _("show every thread  /  show kernel processes")
    yield "D", _("show the folders of the programs")
    yield "U", _("only the processes of one user")
    yield _("Space"), _("mark; X, nice and A then apply to all marked ones")
    yield f"X  F9  {_('Del')}", _("end the process or send another signal")
    yield "]  [  F7  F8", _("higher / lower priority (nice)") + (
        "" if host.uid() == 0 else ". " + _("Higher usually needs sudo"))
    yield "A", _("run only on certain CPUs, for example 0-3")
    if host.uid() != 0:
        yield "sudo", _("processes of other users can only be changed with: sudo {command}", command=paths.programm())
    yield _("Mouse"), _("everything can be clicked, column titles and the bottom line too. Double click: details")
    yield "", _("The wheel scrolls. To select text as usual, hold down Shift")


def _hilfe_kuehlung(werte):
    """The keys of the cooling page (TeilKuehlung._kuehl_fuss): those that do something for at least one line of it."""
    cfg = werte.cfg
    geraete = werte.kuehlung.geraete
    if not geraete:
        return
    alle = [(g, k) for g in geraete for k in g.kanaele]
    nur_lesen = paths.NUR_LESEN or getattr(cfg, "nur_lesen", "")
    frei = [] if nur_lesen else [k for g, k in alle if k.rolle != "flow" and not g.sperre(k) and (
        g.regelbar or config.geraet(cfg, g.id)["force"])]
    schaltbar = not nur_lesen and any(
        g.lcd or getattr(getattr(g, "familie", None), "modul", None) is not None for g in geraete)
    yield _("Cooling page"), None
    yield "↑ ↓", _("select a fan, a pump or a display")
    if frei:
        yield "← →", _("change it: auto, quiet, normal, cool or a fixed percentage. The first time it asks what is "
                       "connected")
        yield "A", _("back to automatic: the BIOS or the device decides again")
    elif schaltbar:
        yield "← →", _("change the selected line")
        yield "A", _("leave it to the device again")
    if any(k.art != "kurve_geraet" for k in frei):
        yield "S", _("source: the temperature that the fan follows")
        yield "P", _("say whether a pump or a fan is connected")
        yield "I", _("identify: full speed for a few seconds, to see which fan reacts")
    if alle and not nur_lesen:
        yield "N", _("give it a name")
    if any(g.backend == "hwmon" and k.rolle != "flow" and not k.eigenname and (
            k.pumpentacho or not k.gesehen and any(k2._rpm for k2 in g.kanaele)) for g, k in alle):
        yield "U", _("show unused connectors, or hide them")
    if not nur_lesen and not frei and not schaltbar:
        yield "", _("On this machine cpuinfo only reads the speeds; the page says why")


def _hilfe_last(werte):
    yield _("Load and values"), None
    if werte.monitor.temp is not None:
        yield "L", _("full load on all cores on/off. Ends when it gets too hot, and when the window hangs")
    else:
        yield "L", _("full load on all cores on/off. Ends after a set time, because this CPU has no temperature sensor")
    yield "+ -", _("load on one more / one less core")
    yield "R", (_("reset highest values and consumption") if werte.summe is not None else _("reset highest values"))


def _hilfe_anzeige(werte):
    seiten = _seiten(werte)
    farben = [_("blue CPU")]
    if werte.gpus:
        farben.append(_("green graphics card"))
    if werte.llm:
        farben.append(_("violet LLM"))
    if "kühlung" in seiten:
        farben.append(_("turquoise cooling"))
    farben.append(_("pink memory"))
    yield _("What the screen shows"), None
    yield _("Colors"), ", ".join(farben) + ". " + _("On a light background: --theme light")
    yield _("Yellow, red"), _("something is wrong here: too hot or almost full")
    yield _("Curves"), _("the right end is now. They are kept until the computer restarts")
    yield "", _("Gray base line: cpuinfo was not running. Temperatures: highest value, others: average")
    yield _("CPU bar"), _("programs, lighter with low priority (nice), darker the kernel")
    yield _("RAM bar"), _("light: in use, dark: cache, files kept in RAM that make room at once when needed")
    yield "CPU%", _("100 % is one fully used thread, several threads add up to more")
    if spalte_da(werte, "watt"):
        yield _("WATT"), _("estimated: power of the CPU by CPU time, power of the GPU by its load")
    if werte.summe is not None:
        yield werte.summe_name(), _("only what is measured. Power supply, motherboard, RAM and monitor do not "
                                    "measure themselves")
    if any(g.empfangen is not None for g in werte.gpus):
        yield "PCIe ↓ ↑", _("data to the graphics card (↓) and back from it (↑)")
    yield "LLM", _("appears as soon as llama-server runs. Slot bar: how full its context is")
    if werte.llm:
        if werte.summe is not None:
            yield _("J/token"), _("energy for one written token (joule = watt second), {what}", what=werte.summe_name())
        yield "CACHE", _("part of the input that was still in the slot and did not have to be read again")
        yield "MTP", _("share of the tokens guessed in advance that were right")
    if werte.system.engpass:
        yield _("Wait time"), _("how long processes recently had to wait for CPU, RAM or drive")
    yield _("Warning"), _("appears at the top when there is a problem: heat, a stopped pump, memory or drive full")
