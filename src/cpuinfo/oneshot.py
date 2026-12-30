"""Prints all values once instead of opening the live view."""
# i18n: done

from __future__ import annotations

import sys
import time

from . import paths
from .fmt import dauer_text, grad, groesse, rate, zahl
from .gpu.basis import HINWEISE
from .i18n import _, n_, uebersetze
from .konst import PCIE_TAKT, STICHPROBE
from .werte import Werte

PROZESSE = 10           # lines of the process list
BEFEHL = 70             # characters of a command


def _reihe(*teile):
    """The parts that exist, in one line."""
    return "   ".join(teil for teil in teile if teil)


def _temp(wert):
    return "" if wert is None else f"{grad(wert).strip()} °C"


def _prozent(wert):
    return "" if wert is None else f"{wert:.0f} %"


def _von(teil, ganzes):
    return _("{a} of {b}", a=teil, b=ganzes)


def _tabelle(spalten, zeilen):
    """Lines of a table. spalten: [(title, width)], negative: left-aligned; a longer title widens its column."""
    breiten = [(max(len(titel), abs(breite)), breite < 0) for titel, breite in spalten]

    def zeile(texte):
        felder = [text.ljust(breite) if links else text.rjust(breite) for text, (breite, links) in zip(texte, breiten)]
        return "  ".join(felder).rstrip()

    return [zeile([titel for titel, _breite in spalten])] + [zeile(texte) for texte in zeilen]


# ---------------------------------------------------------------- the lines

def _cpu(w):
    m = w.monitor
    watt = "" if w.cpu_watt is None else f"{w.cpu_watt:.0f} W"
    if w.cpu_watt is None and w.strom.zaehler and not w.strom.lesbar():
        watt = _("power not readable (run once: {command} --setup)", command=paths.programm(kurz=True))
    grund = ""
    if m.temp is None and m.temp_grund:
        grund = _("no temperature sensor")
    teile = [_temp(m.temp), grund, _prozent(m.auslastung), watt]
    if w.strom.watt.get("battery") is not None:
        teile.append(_("System {watt} W (battery)", watt=f"{w.strom.watt['battery']:.0f}"))
    yield "CPU " + _reihe(*teile)


def _kuehlung(w):
    """A line per cooling device: liquid, pumps and the fans that have turned."""
    for geraet in w.kuehlung.geraete:
        teile = []
        if geraet.fluessig_temp is not None:
            teile.append(f"{_('Liquid')} {zahl(geraet.fluessig_temp)} °C")
        for kanal in geraet.kanaele:
            if kanal.rolle == "flow" or kanal.pumpentacho:
                continue
            if kanal.rpm is None:       # a fan without a speed signal
                if kanal.duty is not None:
                    teile.append(f"{kanal.anzeige()} {kanal.duty:.0f} %")
            elif kanal.rpm or kanal.gesehen or kanal.rolle == "pump":
                duty = "" if kanal.duty is None else f" ({kanal.duty:.0f} %)"
                teile.append(f"{kanal.anzeige()} {kanal.rpm} {_('RPM')}{duty}")
        if teile:
            yield f"{geraet.anzeige()}: " + _reihe(*teile)


def _gpu(g):
    if g.schlaeft:
        yield f"{g.name}: " + _("asleep")
        return
    watt = "" if g.watt is None else f"{g.watt:.0f} W" if g.watt_grenze is None else _von(
        f"{g.watt:.0f}", f"{g.watt_grenze:.0f} W")
    vram = "" if g.vram is None else "VRAM " + (_von(groesse(g.vram), groesse(g.vram_gesamt)) if g.vram_gesamt
                                                else groesse(g.vram))
    luefter = _reihe("" if g.luefter is None else f"{_('Fan')} {g.luefter:.0f} %",
                     "" if g.drehzahl is None or g.luefter is not None else f"{_('Fan')} {g.drehzahl} {_('RPM')}")
    pcie = "" if g.empfangen is None or g.gesendet is None else _(
        "PCIe to the card {down}/s, back {up}/s", down=rate(g.empfangen), up=rate(g.gesendet))
    werte = _reihe(_temp(g.temp), _prozent(g.auslastung), watt, vram, "" if g.takt is None else f"{g.takt} MHz",
                   luefter, pcie)
    yield f"{g.name} {werte}" if werte else g.name
    if g.hinweis:
        yield "  " + uebersetze(HINWEISE.get(g.hinweis, g.hinweis))


def _llm(server):
    if server.zustand:
        return f"LLM {server.name}: {server.zustand}"
    teile = [n_("{active} of {n} slot active", "{active} of {n} slots active", len(server.slots),
                active=server.aktive())]
    schreibt, liest = server.summe("schreibtempo"), server.summe("lesetempo")
    if schreibt >= 0.5:
        teile.append(_("writes {n} tokens/s", n=f"{schreibt:.0f}"))
    if liest >= 0.5:
        teile.append(_("reads {n} tokens/s", n=f"{liest:.0f}"))
    return f"LLM {server.name}: " + ", ".join(teile)


def _system(s):
    swap = "Swap " + _von(groesse(s.swap_belegt), groesse(s.swap_gesamt)) if s.swap_gesamt else ""
    yield _reihe(f"RAM {_von(groesse(s.ram_belegt), groesse(s.ram_gesamt))} (Cache {groesse(s.ram_puffer)})", swap,
                 f"{_('Load average')} {' '.join(map(zahl, s.last))}", f"{_('Uptime')} {dauer_text(s.laufzeit)}")
    for name, r in s.platten.items():
        yield f"{name} " + _("reads {read}/s, writes {write}/s", read=rate(r.pro_s[0]), write=rate(r.pro_s[1]))
    if s.dateisysteme:
        yield _reihe(*(f"{ordner} {_von(groesse(belegt), groesse(gesamt))}"
                       for ordner, belegt, gesamt in s.dateisysteme))
    for name, r in s.netze.items():
        yield f"{name} " + _("receives {down}/s, sends {up}/s", down=rate(r.pro_s[0]), up=rate(r.pro_s[1]))
    temperaturen = [f"{name} {von} °C" if von == bis else f"{name} {von}-{bis} °C"
                    for name, (von, bis) in s.temperaturen().items()]
    if temperaturen:
        yield _reihe(*temperaturen)


def _kerne(m):
    """The table of cores; columns that this machine has no values for are left out."""
    temp = any(k.temp is not None for k in m.kerne)
    spalten = [(_("Core"), -4), ("Threads", -7)] + [(_("Temperature"), 6)] * temp
    spalten += [(_("Clock"), 8)] * m.hat_takt + [(_("Usage"), 5)]
    zeilen = []
    for k in m.kerne:
        zeile = [k.name, ",".join(map(str, k.threads))]
        if temp:
            zeile.append(f"{grad(k.temp).strip()} °C")
        if m.hat_takt:
            zeile.append("--" if k.mhz is None else f"{k.mhz} MHz")
        zeilen.append(zeile + [f"{k.auslastung:.0f} %"])
    return _tabelle(spalten, zeilen)


def _prozesse(w):
    gpu, watt = any(p.gpu or p.vram for p in w.prozesse.alle.values()), w.summe is not None
    spalten = [("PID", 7), (_("User"), -8), ("CPU%", 6), ("RAM", 5)] + [("GPU%", 4), ("VRAM", 5)] * gpu
    spalten += [("Watt", 5)] * watt + [(_("Command"), -7)]
    zeilen = []
    for p in sorted(w.prozesse.alle.values(), key=lambda p: (-p.cpu - p.gpu, -p.ram, p.pid))[:PROZESSE]:
        zeile = [str(p.pid), p.nutzer[:8], zahl(p.cpu), groesse(p.ram)]
        if gpu:
            zeile += [f"{p.gpu:.0f}", groesse(p.vram)]
        if watt:
            zeile.append(zahl(p.watt))
        zeilen.append(zeile + [p.befehl[:BEFEHL]])
    return _tabelle(spalten, zeilen)


def zeilen(w):
    """All lines of --once."""
    yield w.monitor.modell
    yield from _cpu(w)
    for label, temp, _cpus in w.monitor.temp_gruppen if len(w.monitor.temp_gruppen) > 1 else ():
        if temp is not None:
            yield f"  {label} {_temp(temp)}"
    yield from _kuehlung(w)
    for g in w.gpus:
        yield from _gpu(g)
    for server in w.llm.values():
        yield _llm(server)
    yield from _system(w.system)
    hinweise = [text for _rang, _name, text in w.hinweise()]
    if hinweise:
        yield f"{_('Warning')}: " + ", ".join(hinweise)
    yield ""
    yield from _kerne(w.monitor)
    yield ""
    yield from _prozesse(w)


# ---------------------------------------------------------------- measuring

def messe(monitor, cfg=None, schlafe=time.sleep) -> Werte:
    """Two samples STICHPROBE seconds apart. The history file is neither read nor written."""
    werte = Werte(monitor, cfg, laden=False)
    werte.prozesse_messen(False)
    ende = time.monotonic() + STICHPROBE
    while True:
        rest = ende - time.monotonic()
        if rest <= 0:
            break
        schlafe(min(rest, PCIE_TAKT) if werte.pcie_zaehlt or werte.llm else rest)
        werte.zwischendurch()
    werte.takt(STICHPROBE)
    werte.prozesse_messen(False)
    return werte


def einmal(monitor, cfg=None) -> int:
    """Measures and prints. A closed pipe (cpuinfo --once | head) ends the output quietly."""
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    werte = messe(monitor, cfg)
    try:
        for zeile in zeilen(werte):
            print(zeile)
        sys.stdout.flush()
    except BrokenPipeError:
        import os
        os.dup2(os.open(os.devnull, os.O_WRONLY), 1)    # the interpreter flushes once more at its end
    finally:
        werte.trennen()
    return 0
