"""Formatting of numbers, sizes, rates, durations and names."""
# i18n: done

from __future__ import annotations

import re
import time

from . import host, i18n
from .i18n import _

MONATE = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()  # strftime's %b would follow the locale


def zahl(wert, stellen=1):
    """Fixed number of decimals with the decimal separator of the active language."""
    text = f"{wert:.{stellen}f}"
    return text if i18n.DEZIMAL == "." else text.replace(".", i18n.DEZIMAL)


def groesse(byte):
    """At most 5 characters: 812K, 11.2G"""
    wert = byte / 1024
    for einheit in "KMGTP":
        if wert < 999.5 or einheit == "P":
            return f"{zahl(wert, 0 if wert >= 99.95 or einheit == 'K' else 1)}{einheit}"
        wert /= 1024


def rate(byte):
    return "0" if byte < 512 else groesse(byte)


def tausend(anzahl):
    """Token counts: 812, 14.5k, 1.2M"""
    if anzahl >= 999_500:
        return f"{zahl(anzahl / 1e6)}M"
    return str(anzahl) if anzahl < 1000 else f"{zahl(anzahl / 1000, 1 if anzahl < 99950 else 0)}k"


def rechenzeit(ticks):
    sekunden = ticks / host.takte()
    if sekunden >= 3600:
        return f"{int(sekunden // 3600)}h{int(sekunden % 3600 // 60):02d}m{int(sekunden % 60):02d}"
    text = f"{int(sekunden // 60)}:{sekunden % 60:05.2f}"
    return text if i18n.DEZIMAL == "." else text.replace(".", i18n.DEZIMAL)


def dauer_text(sekunden):
    minuten = int(sekunden // 60)
    if minuten < 2:
        return f"{int(sekunden)} s"
    if minuten < 60:
        return f"{minuten} min"
    tage = f"{minuten // 1440} {_('d')} " if minuten >= 1440 else ""
    return f"{tage}{minuten % 1440 // 60}:{minuten % 60:02d} h"


def zeitspanne(sekunden):
    """For axes and requests: 7.8 s, 45 s, 2 min, 2:30 min, 1:20 h"""
    if sekunden < 59.5:
        return f"{zahl(sekunden)} s" if sekunden < 9.95 else f"{sekunden:.0f} s"
    gross, klein = divmod(round(sekunden), 60)
    einheit = "min"
    if gross >= 60:
        gross, klein, einheit = gross // 60, gross % 60, "h"
    return f"{gross}:{klein:02d} {einheit}" if klein else f"{gross} {einheit}"


def uhrzeit(zeit):
    """Today to the second, otherwise with the weekday, after about a week only the date"""
    jetzt = host.uhrzeit()
    damals, tage = time.localtime(zeit), (jetzt - zeit) / 86400
    if damals[:3] == time.localtime(jetzt)[:3]:
        return time.strftime("%H:%M:%S", damals)
    if tage < 6:
        return _("Mon Tue Wed Thu Fri Sat Sun").split()[damals.tm_wday] + time.strftime(" %H:%M", damals)
    return time.strftime(_("%b %d").replace("%b", MONATE[damals.tm_mon - 1]), damals)


def cpu_text(cpus):
    """Counterpart of cpu_liste: {0, 1, 2, 8} -> '0-2,8'"""
    gruppen = []
    for cpu in sorted(cpus):
        if gruppen and cpu == gruppen[-1][1] + 1:
            gruppen[-1][1] = cpu
        else:
            gruppen.append([cpu, cpu])
    return ",".join(str(a) if a == b else f"{a}-{b}" for a, b in gruppen)


def kurzname(modell):
    kurz = re.sub(r"\((R|TM|tm|r)\)(?=-)", "", modell)      # FX(tm)-8350
    kurz = re.sub(r"\((R|TM|tm|r)\)|\bCPU\b|@.*|\d+(th|st|nd|rd) Gen|with Radeon.*|Intel|Core\b(?!s)|AMD|"
                  r"\S+-Cores?( Processor)?", " ", kurz)
    return " ".join(kurz.split()) or modell


def passend(teile, breite, trenner="   "):
    """As many parts as fit completely into the width. Truncated numbers would be wrong numbers."""
    text = ""
    for teil in filter(None, teile):
        neu = text + trenner + teil if text else teil
        if len(neu) <= breite:
            text = neu
    return text


def grad(wert):
    return " --" if wert is None else f"{wert:3.0f}"
