"""Detail page of one process, with passwords and keys hidden."""
# i18n: done

from __future__ import annotations

import os
import re

from .. import config, host, paths
from ..fmt import cpu_text, groesse, rechenzeit, zahl
from ..i18n import N_, _, n_, uebersetze
from ..procs import sauber, start_text
from ..sysfs import lies_roh

ZUSTAENDE = {"R": N_("running"), "S": N_("sleeping"), "D": N_("waiting for a drive or device"), "T": N_("stopped"),
             "t": N_("stopped by a debugger"), "Z": N_("ended, not yet collected by its parent"), "I": N_("idle"),
             "X": N_("ended")}
VERDECKT = "***"


def prozess_details(p, gpus=(), verdecken=None):
    """Everything about a process as a list of (heading or name, text). text None: a heading.

    gpus: the graphics cards, for their names. verdecken: hide what looks like a password or a key; None asks the
    settings (ui.mask_secrets)."""
    if verdecken is None:
        verdecken = config.laden()["ui"]["mask_secrets"]
    ordner = f"{paths.PROC}/{p.haupt}"
    status = dict(z.split(":", 1) for z in lies_roh(f"{ordner}/status").decode("utf-8", "replace").splitlines()
                  if ":" in z)
    fremd = p.uid != host.uid() and host.uid() != 0
    befehl, umgebung, etwas_verdeckt = _texte(p, ordner, verdecken)
    zeilen = [(_("Process"), None), (_("Command"), befehl)]
    if etwas_verdeckt:
        zeilen += [(_("Hidden"), _("passwords and keys are shown as {stars}", stars=VERDECKT)),
                   ("", _("To see them, set \"mask_secrets\" to false in this file:")), ("", paths.config_datei())]
    zeilen += [(_("Program"), _ziel(f"{ordner}/exe")), (_("Folder"), _ziel(f"{ordner}/cwd")),
               (_("Process ID"), _herkunft(p)), (_("User"), f"{p.nutzer} ({p.uid})"), (_("Started"), start_text(p, lang=True)),
               (_("State"), _zustand(p, status)), (_("Service"), _dienst(ordner)),
               (_("Consumption"), None),
               (_("CPU"), n_("{cpu} %, CPU time {time}, {n} thread", "{cpu} %, CPU time {time}, {n} threads", p.threads,
                             cpu=zahl(p.cpu), time=rechenzeit(p.ticks))),
               (_("Cores"), _kerne(p)), *_ram(p, status), (_("GPU"), _gpu(p, gpus)),
               (_("Power"), _("about {watt} W for CPU and GPU, estimated from the load", watt=zahl(p.watt))
                if p.watt >= 0.05 else ""),
               (_("Drive"), _laufwerk(p, fremd)), (_("Switches"), _wechsel(status))]
    zeilen = [(name, text) for name, text in zeilen if text != ""]
    zeilen += _offene_dateien(ordner)
    if umgebung:
        zeilen += [(_("Environment variables"), None)] + [("", zeile) for zeile in umgebung]
    return [(name, text if text is None else sauber(text)) for name, text in zeilen]


def _texte(p, ordner, verdecken) -> tuple:
    """(command, [variables of the environment], something was hidden)"""
    # A thread is called by its own name, the command line is that of its process
    args = [] if p.kernel or p.ist_thread() else lies_roh(f"{ordner}/cmdline").rstrip(b"\0").split(b"\0")
    args = [a.decode("utf-8", "replace") for a in args]
    umgebung = [e.decode("utf-8", "replace") for e in sorted(filter(None, lies_roh(f"{ordner}/environ").split(b"\0")))]
    befehl = " ".join(args) if any(args) else p.befehl
    if not verdecken:
        return befehl, umgebung, False
    offen = [befehl, *umgebung]
    befehl = " ".join(verdecke_argumente(args)) if any(args) else verdecke_text(befehl)
    umgebung = [verdecke_variable(zeile) for zeile in umgebung]
    return befehl, umgebung, [befehl, *umgebung] != offen


# ---------------------------------------------------------------- the lines; '' leaves one out

def _ziel(pfad) -> str:
    """Target of a link in /proc. Kernel threads have none, other users' links cannot be read."""
    try:
        return paths.echt(os.readlink(pfad))
    except PermissionError:
        return _("no permission")
    except OSError:
        return ""


def _herkunft(p) -> str:
    if p.ist_thread():
        return _("thread {tid} of process {pid}", tid=p.pid, pid=p.haupt)
    if p.eltern == 0:
        return _("{pid}, started by the kernel", pid=p.pid)
    eltern = lies_roh(f"{paths.PROC}/{p.eltern}/comm").decode("utf-8", "replace").strip()
    return _("{pid}, started by {parent}", pid=p.pid, parent=f"{p.eltern} {eltern}".strip())


def _zustand(p, status) -> str:
    kurz = (status.get("State", "").split() or [p.status])[0]
    return f"{kurz} ({uebersetze(ZUSTAENDE[kurz])})" if kurz in ZUSTAENDE else kurz


def _dienst(ordner) -> str:
    return lies_roh(f"{ordner}/cgroup").decode("utf-8", "replace").strip().rpartition("/")[2]


def _kerne(p) -> str:
    erlaubt = host.affinitaet(p.pid)
    teile = [_("may run on CPU {list}", list=cpu_text(erlaubt))] if erlaubt else []
    return ", ".join(teile + [f"{_('Nice')} {p.nice}", f"{_('Priority')} {p.pri}"])


def _ram(p, status) -> list:
    """Two lines; a kernel thread has no memory of its own."""
    if p.kernel:
        return []

    def kb(name):
        teile = status.get(name, "").split()
        return groesse(int(teile[0]) * 1024) if teile and teile[0].isdecimal() and int(teile[0]) else None

    teile = [groesse(p.ram)]
    if p.shr is not None:
        teile.append(_("{size} of it shared", size=groesse(p.shr)))
    if kb("VmHWM"):
        teile.append(_("highest {size}", size=kb("VmHWM")))
    weitere = [_("swapped out {size}", size=kb("VmSwap"))] if kb("VmSwap") else []
    return [(_("RAM"), ", ".join(teile)), ("", ", ".join(weitere + [_("reserved {size}", size=groesse(p.virt))]))]


def _gpu(p, gpus) -> str:
    """Only for a process that uses a graphics card. Which one is said where there are several."""
    if not p.gpu_nr:
        return ""
    nummern = [n for n in range(p.gpu_nr.bit_length()) if p.gpu_nr >> n & 1]
    teile = [", ".join(gpus[n].kurz if n < len(gpus) else f"GPU{n}" for n in nummern)] if (
        len(gpus) > 1 or p.gpu_nr > 1) else []
    if p.gpu_gemessen:
        teile.append(f"{zahl(p.gpu, 0)} %")
    if p.vram:
        teile.append(f"{_('VRAM')} {groesse(p.vram)}")
    arten = p.gpu_art.split("+")
    teile += [text for art, text in (("C", _("compute")), ("G", _("graphics"))) if art in arten]
    return ", ".join(teile)


def _laufwerk(p, fremd) -> str:
    if p.io is not None:
        return _("{read} read, {written} written", read=groesse(p.io[0]), written=groesse(p.io[1]))
    return _("no permission") if fremd and not p.kernel else ""


def _wechsel(status) -> str:
    werte = [status.get(name, "").strip() for name in ("voluntary_ctxt_switches", "nonvoluntary_ctxt_switches")]
    return _("{a} voluntary, {b} forced", a=werte[0], b=werte[1]) if all(werte) else ""


def _offene_dateien(ordner) -> list:
    try:
        nummern = sorted(int(name) for name in os.listdir(f"{ordner}/fd") if name.isdecimal())
    except PermissionError:
        return [(_("Open files"), None),
                ("", _("no permission. To see everything: sudo {command}", command=paths.programm()))]
    except OSError:         # ended in the meantime
        return []
    return [(_("Open files ({n})", n=len(nummern)), None)] + [
        (str(nummer), _ziel(f"{ordner}/fd/{nummer}")) for nummer in nummern]


# ---------------------------------------------------------------- passwords and keys
# A guess by names and well-known forms. It protects a screenshot; it is no promise that nothing gets through.

_WOERTER = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+")
_IMMER = re.compile(r".*(passw(or)?d|passphrase|passcode|secrets?|credentials?|token|(api|access|private|secret)key)")
_AM_ENDE = frozenset(("pass", "key", "auth", "authorization", "pw", "pwd", "cookie", "pat", "pin", "apikeys"))
# A name that ends like this says where a secret is or how it is used
_KEIN_WERT = frozenset(("file", "files", "path", "dir", "directory", "sock", "socket", "fd", "type", "name", "size",
                        "length", "limit", "count", "timeout", "ttl", "url", "command", "cmd", "method"))
_NICHTS = frozenset(("", "0", "1", "true", "false", "yes", "no", "on", "off", "none", "null"))
_WERT = re.compile(r"(?i:bearer|basic)\s+\S+|\"[^\"]*\"|'[^']*'|[^\s&;]+")
_ZUWEISUNG = re.compile(r"([A-Za-z_][\w.-]*)\\?[\"']?\s*[=:]\s*")
_OPTION = re.compile(r"(?<!\S)(--?[A-Za-z][\w-]*)\s+(?!-)")
_ADRESSE = re.compile(r"(\b[A-Za-z][\w+.-]*://[^\s/:@]*:)[^\s/]+(?=@)")
_ANMELDUNG = re.compile(r"\b(bearer|basic)(\s+)[\w.~+/=-]{8,}", re.I)
_BEKANNT = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|$)"
    r"|\b(?:sk-[\w-]{16,}|gh[opsur]_\w{20,}|github_pat_\w{20,}|glpat-[\w-]{16,}|xox[a-z]-[\w-]{10,}|hf_\w{20,}"
    r"|AKIA[0-9A-Z]{16}|AIza[\w-]{30,}|eyJ[\w-]{8,}\.[\w-]{8,}\.[\w-]*)", re.S)

# Programs whose short option is a password: (what stands alone before it, what it is attached to,
# separator after which it begins)
_MYSQL = ((), ("-p",), "")
_KURZ = {**dict.fromkeys(("mysql", "mysqldump", "mysqladmin", "mariadb", "mariadb-dump", "mariadb-admin"), _MYSQL),
         **dict.fromkeys(("7z", "7za", "7zr"), _MYSQL), "sshpass": (("-p",), ("-p",), ""),
         "curl": (("-u", "--user", "-U", "--proxy-user"), ("-u", "-U"), ":"), "smbclient": (("-U",), ("-U",), "%"),
         "redis-cli": (("-a",), (), ""), "unzip": (("-P",), (), ""), "ipmitool": (("-P",), (), ""),
         **dict.fromkeys(("ldapsearch", "ldapadd", "ldapmodify"), (("-w",), ("-w",), "")),
         **dict.fromkeys(("xfreerdp", "xfreerdp3"), ((), ("/p:",), ""))}


def ist_geheim(name) -> bool:
    """True for the name of a variable or option whose value nobody else should read: API_KEY, --password, authToken"""
    woerter = [wort.lower() for wort in _WOERTER.findall(name)]
    if not woerter or woerter[-1] in _KEIN_WERT or woerter == ["pwd"] or woerter[0] == "no":
        return False
    return woerter[-1] in _AM_ENDE or any(map(_IMMER.fullmatch, woerter))


def verdecke_text(text) -> str:
    """The text with everything replaced that looks like a password or a key."""
    text = _BEKANNT.sub(VERDECKT, text)
    text = _ADRESSE.sub(lambda t: t[1] + VERDECKT, text)
    text = _ANMELDUNG.sub(lambda t: t[1] + t[2] + VERDECKT, text)
    return _nach_namen(_nach_namen(text, _ZUWEISUNG), _OPTION)


def _nach_namen(text, muster) -> str:
    """Replaces the values behind secret names. The value of another name may hold a secret itself, so the search goes
    on inside it."""
    teile, ende, treffer = [], 0, muster.search(text)
    while treffer:
        weiter = treffer.end()
        wert = _WERT.match(text, weiter) if ist_geheim(treffer[1]) else None
        if wert and wert[0].lower() not in _NICHTS:
            teile += [text[ende:weiter], VERDECKT]
            ende = weiter = wert.end()
        treffer = muster.search(text, weiter)
    return "".join(teile) + text[ende:]


def verdecke_variable(zeile) -> str:
    """The same for one 'NAME=value' of an environment."""
    name, trenner, wert = zeile.partition("=")
    if trenner and ist_geheim(name) and wert.lower() not in _NICHTS:
        return f"{name}={VERDECKT}"
    return name + trenner + verdecke_text(wert)


def verdecke_argumente(args) -> list:
    """The same for a command line in pieces."""
    neu, kurz, folgt = [], ((), (), ""), None      # folgt: the next one is a secret, after this separator
    for arg in args:
        name, trenner, wert = arg.partition("=")
        if folgt is not None and not arg.startswith("--"):
            vorn, mitte, geheim = arg.partition(folgt) if folgt else ("", "", arg)
            neu.append(vorn + mitte + VERDECKT if geheim else arg)
            folgt = None
            continue
        folgt = None
        kurz = _KURZ.get(os.path.basename(arg), kurz)
        angehaengt = next((o for o in kurz[1] if arg.startswith(o) and len(arg) > len(o)), None)
        if arg in kurz[0]:
            folgt = kurz[2]
        elif angehaengt and not arg.startswith("--"):
            vorn, mitte, geheim = arg[len(angehaengt):].partition(kurz[2]) if kurz[2] else (
                "", "", arg[len(angehaengt):])
            arg = angehaengt + vorn + mitte + (VERDECKT if geheim else "")
        elif trenner and re.fullmatch(r"[\w.-]+", name) and ist_geheim(name) and wert.lower() not in _NICHTS:
            arg = f"{name}={VERDECKT}"
        elif not trenner and re.fullmatch(r"--?[A-Za-z][\w.-]*", arg):
            folgt = "" if ist_geheim(arg) else None
        else:
            arg = verdecke_text(arg)
        neu.append(arg)
    return neu
