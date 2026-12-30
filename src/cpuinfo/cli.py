"""Command line: which mode was asked for, with only the modules imported that this mode needs."""
# i18n: done

from __future__ import annotations

import os
import sys

from . import paths

# Flags whose code changes the installation, the system or the fans: not from a source tree (see _gesperrt)
NUR_INSTALLIERT = ("setup", "install", "uninstall", "rollback", "install_deps", "service", "dienst")
ALTE_WERTE = {"leise": "quiet", "kühl": "cool", "kuehl": "cool"}
ALTE_ANZEIGEN = {"wasser": "liquid", "aus": "off"}
EINSTELLUNGEN = "set", "pump", "fan", "display"     # settings that can be combined with each other


def main(argumente=None) -> int:
    argumente = list(sys.argv[1:] if argumente is None else argumente)
    try:
        return _haupt(argumente)
    except KeyboardInterrupt:
        return 130
    except BrokenPipeError:
        os.dup2(os.open(os.devnull, os.O_WRONLY), 1)    # the interpreter flushes once more at its end
        return 1
    finally:
        ziel = os.environ.get("CPUINFO_DUMP_MODULES")   # for tests/test_imports_by_mode.py
        if ziel:
            with open(ziel, "w", encoding="utf-8") as datei:
                datei.write("\n".join(sorted(sys.modules)))


def _haupt(argumente) -> int:
    # The service and its cleanup start without argparse and without any catalog.
    if argumente == ["--restore-fans"]:
        from .service import restore_fans
        return restore_fans()
    if argumente in (["--service"], ["--service", "--supervised"], ["--dienst"]):
        return _dienst(argumente)
    _sprache(argumente)
    if not argumente:
        return _anzeigen(None)
    parser = _parser()
    optionen = parser.parse_args(argumente)
    modus = _modus(parser, optionen)
    if modus in NUR_INSTALLIERT and _gesperrt("--" + modus.replace("_", "-")):
        return 2
    if modus is None and any(getattr(optionen, name) for name in EINSTELLUNGEN):
        return _einstellen(parser, optionen)
    if modus in (None, "once"):
        return _anzeigen(optionen, parser)
    return _MODI[modus](optionen)


def _dienst(argumente) -> int:
    if _gesperrt(argumente[0]):
        return 2
    from .service import dienst
    return dienst("--supervised" in argumente, alt="--dienst" in argumente)


def _gesperrt(flagge) -> bool:
    """True for a source tree: what these flags do belongs to an installed copy. Says so."""
    if paths.archiv() or paths.installiert() or paths.FAKE or os.environ.get("CPUINFO_ALLOW_LEGACY") == "1":
        return False
    print(f"cpuinfo: {flagge}: disabled in development tree", file=sys.stderr)
    return True


def _sprache(argumente) -> None:
    """Selects the language: --lang, CPUINFO_LANG, the settings, the environment. The settings are read as plain
    JSON: loading them properly means looking for coolers, which --help and --update have no use for."""
    from . import i18n
    wunsch = None
    for stelle, argument in enumerate(argumente):
        if argument == "--lang" and stelle + 1 < len(argumente):
            wunsch = argumente[stelle + 1]
        elif argument.startswith("--lang="):
            wunsch = argument.partition("=")[2]
    gespeichert = None
    if wunsch is None and not os.environ.get("CPUINFO_LANG"):
        import json
        try:
            with open(paths.config_datei(), encoding="utf-8") as datei:
                gespeichert = json.load(datei).get("language")
        except (OSError, ValueError, AttributeError, RecursionError):
            pass
    i18n.setze_sprache(i18n.waehle(wunsch, gespeichert))


# ---------------------------------------------------------------- arguments

def _argparse_texte(argparse) -> None:
    """argparse has texts of its own and looks them up with gettext, whose catalogs no system installs for it. Where a
    version of Python words one differently, it stays English."""
    from .i18n import N_, uebersetze
    N_("usage: "), N_("%(prog)s: error: %(message)s\n"), N_("argument %(argument_name)s: %(message)s")
    N_("expected one argument"), N_("invalid %(type)s value: %(value)r"), N_("unrecognized arguments: %s")
    N_("invalid choice: %(value)r (choose from %(choices)s)"), N_("ignored explicit argument %r")
    if hasattr(argparse, "_"):
        argparse._ = uebersetze


def _parser():
    import argparse
    from . import i18n
    from .i18n import _
    _argparse_texte(argparse)
    still = argparse.SUPPRESS

    def zahl(unten, oben):
        def lies(text):
            try:
                wert = float(text.replace(",", "."))
            except ValueError:
                wert = None
            if wert is None or not unten <= wert <= oben:
                raise argparse.ArgumentTypeError(_("must be a number from {low} to {high}", low=str(unten).replace(
                    ".", i18n.DEZIMAL), high=oben))
            return wert
        return lies

    p = argparse.ArgumentParser(prog="cpuinfo", usage="cpuinfo [--once] [OPTION ...]", add_help=False,
                                allow_abbrev=False, description=_(
                                    "Shows CPU, graphics cards, memory, power and processes, and controls fans and "
                                    "liquid coolers."),
                                epilog=_("F1 shows all keys in the program."))
    anzeige = p.add_argument_group(_("View"))

    def modus(gruppe, *namen, hilfe=still, **kw):
        gruppe.add_argument(*namen, help=hilfe, **{"action": "store_true", **kw})

    anzeige.add_argument("-h", "--help", action="help", help=_("show this help"))
    modus(anzeige, "--once", hilfe=_("print all values once instead of opening the live view"))
    modus(anzeige, "--einmal", dest="once")
    modus(anzeige, "--version", hilfe=_("print the version"))
    anzeige.add_argument("--limit", type=int, metavar=_("DEG"), help=_(
        "stop the stress test at this CPU temperature (default: 5 °C below the maximum of the CPU)"))
    anzeige.add_argument("--lang", choices=("en", "de"), help=_("language"))
    anzeige.add_argument("--theme", choices=("auto", "dark", "light", "basic"),
                         help=_("colors; auto asks the terminal for its background"))
    anzeige.add_argument("--interval", type=zahl(0.5, 5), metavar=_("SEC"),
                         help=_("seconds between two measurements, 0.5 to 5"))

    k = p.add_argument_group(_("Cooling"))
    werte = _("auto, quiet, normal, cool or 20 to 100 (percent)")
    modus(k, "--list-devices", hilfe=_("list the coolers, fans and pumps with their numbers"))
    k.add_argument("--set", action="append", metavar="DEV:CHANNEL=VALUE[@SOURCE]", help=_(
        "control a fan or pump. DEV: number or id from --list-devices; VALUE: auto, quiet, normal, cool or 20 to 100 "
        "(percent); SOURCE: liquid, cpu, gpu or max"))
    k.add_argument("--role", choices=("fan", "pump"), help=_("with --set: what is connected to the channel"))
    k.add_argument("--pump", metavar=_("VALUE"), help=_("pump of the liquid cooler: {values}", values=werte))
    k.add_argument("--pumpe", dest="pump", help=still)
    k.add_argument("--fan", metavar=_("VALUE"), help=_("fan of the liquid cooler: {values}", values=werte))
    k.add_argument("--lüfter", "--luefter", dest="fan", help=still)
    k.add_argument("--display", metavar=_("VALUE"),
                   help=_("display of the cooler: cpu, liquid, off or an image file"))

    modi = p.add_argument_group(_("Installation and service"))
    modus(modi, "--install", hilfe=_("install this copy for your user account, or update the installed one"))
    modus(modi, "--uninstall", hilfe=_("remove the program"))
    modus(modi, "--rollback", hilfe=_("go back to the version before the last update"))
    modus(modi, "--check-update", hilfe=_("look for a newer version"))
    modus(modi, "--update", hilfe=_("download and install the newest version"))
    modus(modi, "--setup", hilfe=_("once: unlock fan control and more sensors (asks for the administrator password)"))
    modus(modi, "--einrichten", dest="setup")
    modus(modi, "--install-deps", hilfe=_("install what the displays of some coolers need"))
    modus(modi, "--doctor", hilfe=_("check this machine and explain what is missing"))
    modus(modi, "--service-ctl", action="store", choices=("start", "stop", "restart", "status"),
          hilfe=_("control the cooling service"))
    modus(modi, "--restore-fans", hilfe=_("return all fans to their automatic control"))
    modus(modi, "--service")
    modus(modi, "--dienst")
    modi.add_argument("--supervised", action="store_true", help=still)
    for name, hilfe in (("--yes", _("answer yes to every question")),
                        ("--dry-run", _("only show what would be done")),
                        ("--no-service", _("do not set up the cooling service")),
                        ("--no-desktop", _("no entry in the application menu")),
                        ("--no-root", _("skip everything that needs administrator rights")),
                        ("--purge", _("with --uninstall: remove the settings too")),
                        ("--force", _("go on where the program would refuse"))):
        modi.add_argument(name, action="store_true", help=hilfe)
    return p


def _modus(parser, optionen):
    """Name of the mode, None for the live view and for settings."""
    from .i18n import _
    modi = [name for name in ("once", *_MODI) if getattr(optionen, name)]
    alle = modi + [name for name in EINSTELLUNGEN if getattr(optionen, name)]
    if modi and len(alle) > 1:      # argparse's exclusive groups cannot say "one of these or any of those"
        parser.error(_("{a} and {b} cannot be combined", a="--" + alle[0].replace("_", "-"),
                       b="--" + alle[1].replace("_", "-")))
    modus = modi[0] if modi else None
    if optionen.role and not optionen.set:
        parser.error(_("{a} needs {b}", a="--role", b="--set"))
    if optionen.purge and modus != "uninstall":
        parser.error(_("{a} needs {b}", a="--purge", b="--uninstall"))
    return modus


# ---------------------------------------------------------------- modes

def _version(_optionen) -> int:
    from .__main__ import versionszeile
    print(versionszeile())
    return 0


def _service(optionen) -> int:
    return _dienst(["--dienst"] if optionen.dienst else ["--service"] + ["--supervised"] * optionen.supervised)


def _restore(_optionen) -> int:
    from .service import restore_fans
    return restore_fans()


def _service_ctl(optionen) -> int:
    from . import dienstctl
    from .i18n import _
    if optionen.service_ctl == "status":
        zustand = dienstctl.zustand()
        if zustand["aktiv"]:
            print(_("The cooling service is running (process {pid}).", pid=zustand["pid"]))
        else:
            print(_("The cooling service is not running."))
            if zustand["fehlgeschlagen"]:
                print(_("It failed: journalctl --user -u cpuinfo shows why."))
            elif not zustand["installiert"]:
                print(_("It is not set up. It starts by itself as soon as a fan is controlled."))
        return 0 if zustand["aktiv"] else 3
    gut, meldung = {"start": dienstctl.starten, "stop": dienstctl.stoppen,
                    "restart": dienstctl.neustarten}[optionen.service_ctl]()
    print(meldung, file=sys.stdout if gut else sys.stderr)
    return 0 if gut else 1


def _installer(modul, funktion):
    def lauf(optionen) -> int:
        import importlib
        return getattr(importlib.import_module(f"{__package__}.install.{modul}"), funktion)(optionen)
    return lauf


def _doctor(optionen) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    return _installer("doctor", "doctor")(optionen)


def _list_devices(_optionen) -> int:
    """Every cooler with its channels: what --set needs to know."""
    from . import config, sysfs
    from .cooling import modell, status
    from .fmt import zahl
    from .i18n import N_, _, uebersetze
    N_("quiet"), N_("normal"), N_("cool")       # names of the curves, translated below
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    cfg = config.laden()
    kuehlung = modell.finde(cfg, mit_liquidctl=True)
    kuehlung.messen()
    sysfs.schliesse_alle()
    if not kuehlung.geraete:
        print(_("No cooler, fan or pump found that the system knows."))
        return 0
    for nummer, geraet in enumerate(kuehlung.geraete):
        fluessig = "" if geraet.fluessig_temp is None else f"   {_('Liquid')} {zahl(geraet.fluessig_temp, 1)} °C"
        print(f"{nummer}  {geraet.anzeige()}{fluessig}\n   {geraet.id}")
        zeilen = []
        for kanal in geraet.kanaele:
            einst = config.kanal(cfg, geraet.id, kanal.id)
            modus = einst["mode"]
            if modus in config.VERWALTET:
                modus = uebersetze(einst["preset"]) if modus == "preset" else f"{einst['duty']} %"
                modus += f" @{einst['source']}" if einst.get("source") else ""
            sperre = geraet.sperre(kanal)
            recht = (_("read-only") if sperre in ("no_pwm", "monitor_only") else
                     status.text("not_controllable", sperre) if sperre else
                     _("only monitored") if not geraet.regelbar else
                     _("can be controlled") if kanal.schreibbar else status.text("no_permission", "", geraet, kanal))
            rolle = {"fan": _("Fan"), "pump": _("Pump"), "flow": _("flow sensor")}.get(kanal.rolle, _("unknown"))
            einheit = kanal.einheit or "" if kanal.rolle == "flow" else _("RPM")
            zeilen.append((kanal.id, kanal.anzeige(), rolle, "" if kanal.rolle == "flow" else modus,
                           "--" if kanal.rpm is None else f"{kanal.rpm} {einheit}",
                           "" if kanal.duty is None else f"{kanal.duty:.0f} %", recht))
        breiten = [max(len(zeile[spalte]) for zeile in zeilen) for spalte in range(7)] if zeilen else []
        for zeile in zeilen:
            felder = [text.rjust(b) if spalte in (4, 5) else text.ljust(b)
                      for spalte, (text, b) in enumerate(zip(zeile, breiten))]
            print("     " + "  ".join(felder).rstrip())
    return 0


_MODI = {
    "version": _version, "service": _service, "dienst": _service, "restore_fans": _restore,
    "service_ctl": _service_ctl, "list_devices": _list_devices, "doctor": _doctor,
    "setup": _installer("setup", "einrichten"), "install": _installer("installer", "installieren"),
    "uninstall": _installer("installer", "deinstallieren"), "rollback": _installer("installer", "zurueckrollen"),
    "install_deps": _installer("deps", "installieren"), "update": _installer("update", "aktualisieren"),
    "check_update": _installer("update", "pruefen"),
}


# ---------------------------------------------------------------- settings of the coolers

class Unmoeglich(Exception):
    """A setting that cannot be made; the text says why. code: exit code."""

    def __init__(self, text, code=1):
        super().__init__(text)
        self.code = code


def _einstellen(_parser, optionen) -> int:
    """--set, --pump, --fan and --display, in any combination: all of them or none is saved."""
    from . import config, dienstctl
    from .cooling import modell
    from .i18n import _
    try:
        if paths.NUR_LESEN:
            raise Unmoeglich(_("Started with sudo: settings cannot be changed here."), 2)
        cfg = config.laden()
        kuehlung = modell.finde(cfg, mit_liquidctl=True)
        kuehlung.messen()
        schritte = [_kanal_schritt(cfg, kuehlung, optionen, *_ziel(kuehlung, angabe)) for angabe in optionen.set or ()]
        for rolle in ("pump", "fan"):
            if getattr(optionen, rolle):
                schritte.append(_kanal_schritt(cfg, kuehlung, optionen, *_aio(kuehlung, rolle),
                                               getattr(optionen, rolle), None))
        if optionen.display:
            schritte.append(_anzeige_schritt(kuehlung, optionen.display))

        def alle(neu):
            for eintragen, _text in schritte:
                eintragen(neu)

        config.aendern(alle)
    except Unmoeglich as grund:
        print(f"cpuinfo: {grund}", file=sys.stderr)
        return grund.code
    except config.NurLesbar as grund:
        print(f"cpuinfo: {nur_lesbar(grund.grund)}", file=sys.stderr)
        return 1
    except OSError as fehler:
        print(f"cpuinfo: {_('Saving failed: {error}', error=fehler)}", file=sys.stderr)
        return 1
    for _eintragen, text in schritte:
        print(_("Saved: {what}", what=text))
    ergebnis = dienstctl.anwenden()
    if ergebnis.startswith("failed: "):
        print(_("The cooling service is not running, so nothing changes yet. {detail}",
                detail=ergebnis.partition(" ")[2]), file=sys.stderr)
        return 1
    return 0


def nur_lesbar(grund) -> str:
    """Sentence for config.NurLesbar.grund; the live view shows it too."""
    from .i18n import _
    return {"newer": _("The settings were written by a newer version of cpuinfo and are not changed."),
            "sudo": _("Started with sudo: settings cannot be changed here."),
            "unreadable": _("The settings file cannot be read, so it is not overwritten.")}.get(grund, grund)


def _ziel(kuehlung, angabe):
    """(device, channel, value, source) of 'DEV:CHANNEL=VALUE[@SOURCE]'. Device ids contain ':' and '@'."""
    from .config import QUELLEN
    from .i18n import _
    links, gleich, wert = angabe.partition("=")
    geraet_text, doppelpunkt, kanal_text = links.rpartition(":")
    if not (gleich and doppelpunkt and geraet_text and kanal_text and wert):
        raise Unmoeglich(_("--set needs DEV:CHANNEL=VALUE, for example 0:fan2=quiet. --list-devices shows the names."),
                         2)
    quelle = None
    vorn, at, hinten = wert.rpartition("@")
    if at and hinten in QUELLEN:
        wert, quelle = vorn, hinten
    if geraet_text.isdecimal():
        geraete = [kuehlung.geraet(int(geraet_text))]
    else:
        geraete = [g for g in kuehlung.geraete if g.id == geraet_text] or [
            g for g in kuehlung.geraete if g.id.startswith(geraet_text)]
    if not geraete or geraete[0] is None:
        raise Unmoeglich(_("There is no device {name}. --list-devices shows all of them.", name=geraet_text))
    if len(geraete) > 1:
        raise Unmoeglich(_("{name} fits several devices: {list}", name=geraet_text,
                           list=", ".join(g.id for g in geraete)))
    kanal = geraete[0].kanal(kanal_text)
    if kanal is None:
        raise Unmoeglich(_("{device} has no channel {name}, only: {list}", device=geraete[0].anzeige(),
                           name=kanal_text, list=", ".join(k.id for k in geraete[0].kanaele)))
    return geraete[0], kanal, wert, quelle


def _aio(kuehlung, rolle):
    from .cooling.modell import AIO_KLASSEN
    from .i18n import _
    for geraet in kuehlung.geraete:
        if geraet.klasse in AIO_KLASSEN:
            for kanal in geraet.kanaele:
                if kanal.rolle == rolle and kanal.hat_pwm:
                    return geraet, kanal
    raise Unmoeglich(_("No liquid cooler with a controllable pump found. --list-devices shows what there is.")
                     if rolle == "pump" else
                     _("No liquid cooler with a controllable fan found. --list-devices shows what there is."))


def _kanal_schritt(cfg, kuehlung, optionen, geraet, kanal, wert, quelle):
    """(function that enters the new value into the settings, text about it). Asks what has to be asked first."""
    import copy
    from . import config
    from .i18n import _, uebersetze
    wert = wert.strip().lower()
    wert = ALTE_WERTE.get(wert, wert)
    zahl = wert.rstrip("% ")
    if zahl.isdecimal() and 20 <= int(zahl) <= 100:
        neu = {"mode": "fixed", "duty": int(zahl)}
    elif wert in config.PRESETS:
        neu = {"mode": "preset", "preset": wert}
    elif wert == "auto":
        neu = {"mode": "auto"}
    else:
        raise Unmoeglich(_("{value} is not possible here: auto, quiet, normal, cool or 20 to 100", value=wert), 2)
    alt = config.kanal(cfg, geraet.id, kanal.id)
    if quelle:
        neu["source"] = quelle
    elif neu["mode"] != "auto" and "source" not in alt:
        neu["source"] = "liquid" if geraet.fluessig or geraet.klasse == "aio" else "cpu"
    if neu["mode"] != "auto":
        neu.update(_uebernahme(cfg, optionen, geraet, kanal, alt))

    def eintragen(ziel):
        eintrag = config.eintrag(ziel, geraet.id, kanal.id)
        eintrag.update(neu)
        eintrag.pop("since", None)

    if neu["mode"] == "fixed":
        probe = copy.deepcopy(cfg)          # the lowest speed depends on the role that was just stated
        eintragen(probe)
        kuehlung.einstellen(probe)
        kleinste = kanal.min_duty
        kuehlung.einstellen(cfg)
        if neu["duty"] < kleinste:
            raise Unmoeglich(_("{channel} must run at {n} % at least", channel=kanal.anzeige(), n=kleinste))
    name = f"{neu['duty']} %" if neu["mode"] == "fixed" else uebersetze(wert)
    return eintragen, f"{geraet.anzeige()}, {kanal.anzeige()}: {name}"


def _uebernahme(cfg, optionen, geraet, kanal, alt) -> dict:
    """The rules for taking over a channel. Returns the answers that are stored with it."""
    from . import config
    from .cooling import konflikt, status, treiber
    from .i18n import _
    from .install.gemein import eingabe, frage, terminal
    sperre = geraet.sperre(kanal)
    name = kanal.anzeige()
    if sperre or not geraet.regelbar:
        raise Unmoeglich(f"{geraet.anzeige()}, {name}: " + status.text("not_controllable", sperre))
    andere = [] if config.geraet(cfg, geraet.id)["ignore_conflict"] else konflikt.fremde(geraet)
    if andere:
        raise Unmoeglich(f"{geraet.anzeige()}: " + status.text("conflict", andere[0][1]))
    if not kanal.schreibbar:
        print(f"{geraet.anzeige()}, {name}: " + status.text("no_permission", "", geraet, kanal), file=sys.stderr)
    verwaltet = any(geraet_id == geraet.id for geraet_id, _kanal in config.verwaltet(cfg))
    if alt.get("role_confirmed") or (alt["mode"] in config.VERWALTET or verwaltet) and kanal.rolle_sicher:
        return {"role": optionen.role, "role_confirmed": True} if optionen.role else {}
    rolle = kanal.rolle if kanal.rolle_sicher else optionen.role
    if rolle is None:
        if not terminal():
            raise Unmoeglich(_("It is not known what is connected to {channel}: add --role fan or --role pump.",
                               channel=name), 2)
        print(_("What is connected to {channel}?", channel=name))
        print(f"  1  {_('Fan')}\n  2  {_('Pump')}\n  3  {_('Not sure')}")
        antwort = eingabe("[3] ")
        if antwort is None:
            raise Unmoeglich(_("Nothing was changed."))
        rolle = {"1": "fan", "2": "pump"}.get(antwort, "unknown")
    if not optionen.yes and not terminal():
        raise Unmoeglich(_("Nothing was changed: nobody can answer here. Use --yes to confirm."), 2)
    codes = geraet.bedenken(kanal)
    for satz in filter(None, map(treiber.hinweis_text, codes)):
        print(satz)
    if kanal.art == "kurve_geraet":
        print(_("The cooler stores the curve and follows it by itself, also without cpuinfo, until it loses power."))
        text = _("Take control of {channel} on {device}?", channel=name, device=geraet.anzeige())
    else:
        text = _("Take control of {channel} on {device}? Automatic control is restored when cpuinfo stops.",
                 channel=name, device=geraet.anzeige())
    if not frage(text, False, optionen):
        raise Unmoeglich(_("Nothing was changed."))
    antworten = {"role": rolle, "role_confirmed": True}
    if "already_manual" in codes:
        antworten["accept_manual"] = True
    return antworten


def _anzeige_schritt(kuehlung, wert):
    from . import config
    from .i18n import _
    geraet = next((g for g in kuehlung.geraete if g.lcd), None)
    if geraet is None:
        raise Unmoeglich(_("No cooler with a display found."))
    modus = ALTE_ANZEIGEN.get(wert.lower(), wert.lower())
    neu = {"mode": modus}
    if modus not in ("cpu", "liquid", "off"):
        neu = {"mode": "image", "image": _bild(wert)}

    def eintragen(ziel):
        config.eintrag(ziel, geraet.id).setdefault("lcd", {}).update(neu)

    text = {"cpu": _("CPU temperature"), "liquid": _("liquid temperature"), "off": _("off")}.get(modus, wert)
    return eintragen, _("{device}, display: {what}", device=geraet.anzeige(), what=text)


def _bild(datei) -> str:
    """Absolute path of an image that Pillow can read."""
    from .cooling.lcd import venv_einhaengen
    from .i18n import _
    venv_einhaengen()
    try:
        from PIL import Image
    except ImportError:
        raise Unmoeglich(_("Pictures need the Python package Pillow. Install it with: {command} --install-deps",
                           command=paths.programm(kurz=True)))
    try:
        with Image.open(datei) as bild:
            bild.load()
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as fehler:
        raise Unmoeglich(_("{file} is not a readable image: {error}", file=datei, error=fehler), 2)
    return os.path.abspath(datei)


# ---------------------------------------------------------------- live view and one-shot output

def _anzeigen(optionen, parser=None) -> int:
    """The live view, or the values once: when asked for, without a terminal and where curses cannot start."""
    einmal = optionen is not None and optionen.once
    grund, kodierung = "", _zeichensatz()
    if not einmal:
        if sys.stdin is None or sys.stdout is None or not (sys.stdin.isatty() and sys.stdout.isatty()):
            einmal = True
        else:
            grund = _curses_fehlt()
            einmal = bool(grund)
    from . import config
    from .cpu import Monitor
    from .stress import limit_bereich
    cfg = config.laden()
    monitor = Monitor(cfg)
    limit = optionen.limit if optionen is not None else None
    unten, oben = limit_bereich(monitor)
    if limit is not None and not unten <= limit <= oben:
        from .i18n import _
        parser.error(_("--limit must be between {low} and {high}", low=unten, high=oben))
    if einmal:
        from .oneshot import einmal as drucke
        code = drucke(monitor, cfg)
        if grund:
            print(f"\ncpuinfo: {grund}", file=sys.stderr)
        return code
    from .ui.app import starte
    return starte(monitor, cfg, limit, kodierung, optionen.theme if optionen is not None else None,
                  optionen.interval if optionen is not None else None)


def _zeichensatz() -> str:
    """Prepares the character set for curses and returns its name. An environment without UTF-8 is tried with
    C.UTF-8, which most systems have; when that fails too, the screen uses ASCII drawing characters."""
    import locale
    try:
        locale.setlocale(locale.LC_ALL, "")
    except locale.Error:
        pass            # the environment names a locale this system does not have: stay with "C"

    def name():
        return locale.nl_langinfo(locale.CODESET) or "ascii"

    if name().lower().replace("-", "") != "utf8":
        try:
            locale.setlocale(locale.LC_CTYPE, "C.UTF-8")
        except locale.Error:
            pass
    return name()


def _curses_fehlt() -> str:
    """Why the live view cannot start in this terminal, '' when it can. initscr() would end the process instead."""
    from .i18n import _
    try:
        import curses
    except ImportError:
        from .install import distro
        if distro.erkenne().paket == "zypper":
            return _("The Python module curses is missing, the live view needs it. Install it as root with: {line}",
                     line="zypper install python3-curses")
        return _("The Python module curses is missing, the live view needs it. Install the curses package for Python "
                 "of your distribution.")
    name = os.environ.get("TERM", "")
    if not name or name == "dumb":
        return _("The live view needs a real terminal, but TERM is not set or 'dumb'.")
    for versuch in (name, "xterm-256color"):
        try:
            curses.setupterm(versuch, 1)
        except curses.error:
            continue
        os.environ["TERM"] = versuch
        if curses.tigetstr("cup"):
            return ""
        break
    return _("The live view cannot start: this system does not know how to control a terminal of type {name}.",
             name=name)
