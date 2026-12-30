"""Settings file (version 2): defaults, validation, migration of the version 1 file, locked saving."""

from __future__ import annotations

import json
import os
import re
import time

from . import hwmon, paths
from .konst import ZEITSTUFEN           # seconds per history column
from .sysfs import ersetze_datei

VERSION = 2

# Column ids of the process table. A literal on purpose: validating the settings must not import the
# process table (tests/test_config.py asserts that ui.tables holds the same ids).
SPALTEN_IDS = ("pid", "eltern", "nutzer", "start", "pri", "nice", "anzahl", "virt", "ram", "shr", "status", "kern",
               "cpu", "mem", "gpu", "gpu_art", "vram", "watt", "lesen", "schreiben", "zeit", "befehl")
THEMEN = ("auto", "dark", "light", "basic")
MODI = ("auto", "preset", "fixed", "identify")
VERWALTET = ("preset", "fixed")
PRESETS = ("quiet", "normal", "cool")
QUELLEN = ("liquid", "cpu", "gpu", "max")
ROLLEN = ("fan", "pump", "unknown")
LCD_MODI = ("cpu", "liquid", "image", "off")
DREHUNGEN = (0, 90, 180, 270)
IDENTIFY_SEKUNDEN = 30                  # an "identify" request older than this counts as "auto"

KRAKEN_NAME = "kraken2023"              # the only device version 1 ever controlled
KRAKEN_OHNE_ORT = "kraken2023@usb-1e71:300e"    # its key while it is not plugged in; adopted later
ALTE_REGEL = "udev/rules.d/72-cpuinfo-kraken.rules"

_USB = re.compile(r"^(?P<name>[^@]+)@usb-(?P<art>[0-9a-f]{4}:[0-9a-f]{4})(?P<rest>.*)$")
_SPRACHE = re.compile(r"^(auto|[a-z]{2,3}(_[A-Z]{2})?)$")


class NurLesbar(PermissionError):
    """The settings cannot be changed. grund: 'newer' (file of a newer release), 'sudo' (started with
    sudo) or 'unreadable' (the file exists but could not be read, so it is not overwritten)."""

    def __init__(self, grund, text):
        super().__init__(text)
        self.grund = grund


class Einstellungen(dict):
    """The settings as an ordinary dict, plus how they were obtained (these attributes are never saved).

    herkunft   'v2' (config.json), 'v1' (migrated from cpuinfo.json in memory), 'legacy' (no file, but
               the old service was set up: version 1 defaults), 'new' (plain defaults)
    nur_lesen  '' or the reason why changes are refused, see NurLesbar.grund
    beiseite   path a damaged file was renamed to by this very load, else None (tell the user once)"""
    __slots__ = ("herkunft", "nur_lesen", "beiseite")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.herkunft, self.nur_lesen, self.beiseite = "new", "", None


# ---------------------------------------------------------------- validation

def _ganz(wert) -> bool:
    return isinstance(wert, int) and not isinstance(wert, bool)


def _mass(wert) -> bool:
    return isinstance(wert, (int, float)) and not isinstance(wert, bool)


def _wahr(wert) -> bool:
    return isinstance(wert, bool)


def _text_oder_nichts(wert) -> bool:
    return wert is None or isinstance(wert, str)


def _spalten(wert) -> bool:
    return wert is None or isinstance(wert, list) and all(isinstance(w, str) and w in SPALTEN_IDS for w in wert)


def _grad(wert) -> bool:
    return wert is None or _ganz(wert) and 30 <= wert <= 150


# section -> key -> (default, test). An invalid or missing value becomes the default of that key only.
_ABSCHNITTE = {
    "ui": {
        "sort": ("cpu", lambda w: isinstance(w, str) and w in SPALTEN_IDS),
        "tree": (False, _wahr),
        "threads": (False, _wahr),
        "kernel_threads": (False, _wahr),
        "full_path": (False, _wahr),
        "columns": (None, _spalten),
        "timescale": (1, lambda w: _ganz(w) and w in ZEITSTUFEN),
        "interval": (1.0, lambda w: _mass(w) and 0.5 <= w <= 5),
        "theme": ("auto", lambda w: isinstance(w, str) and w in THEMEN),
        "pcie_exact": (True, _wahr),
        "confirm_stress": (True, _wahr),
        "focus_events": (True, _wahr),
        "mask_secrets": (True, _wahr),
        "hdd_temps": (False, _wahr),
    },
    "cpu": {"warn": (None, _grad), "crit": (None, _grad)},
    "stress": {"max_seconds_blind": (60, lambda w: _ganz(w) and 1 <= w <= 300)},
    "cooling": {"interval": (2.0, lambda w: _mass(w) and 1 <= w <= 10)},
    "llm": {"enabled": (True, _wahr)},
}
_REIHENFOLGE = ("ui", "cpu", "stress", "cooling", "llm")

# Keys of a device, a channel and an LCD entry: an invalid value is removed (the default is "not set").
_GERAET = {"name": _text_oder_nichts, "force": _wahr, "ignore_conflict": _wahr, "monitor": _wahr}
_KANAL = {
    "preset": lambda w: isinstance(w, str) and w in PRESETS,
    "duty": lambda w: _ganz(w) and 20 <= w <= 100,      # the floor of the role is applied by the controller
    "source": lambda w: isinstance(w, str) and w in QUELLEN,
    "label": _text_oder_nichts,
    "role": lambda w: isinstance(w, str) and w in ROLLEN,
    "role_confirmed": _wahr,
    "tach": lambda w: w is None or _ganz(w) and 1 <= w <= 99,
    "seen": _wahr,
    "allow_stop": _wahr,
    "min_duty": lambda w: w is None or _ganz(w) and 0 <= w <= 100,
    "accept_manual": _wahr,
    "since": _mass,
}
_LCD = {
    "mode": lambda w: isinstance(w, str) and w in LCD_MODI,
    "image": _text_oder_nichts,
    "brightness": lambda w: _ganz(w) and 0 <= w <= 100,
    "rotation": lambda w: _ganz(w) and w in DREHUNGEN,
}


def _entferne_ungueltige(eintrag, tests) -> None:
    for name, test in tests.items():
        if name in eintrag and not test(eintrag[name]):
            del eintrag[name]


def _identify_gilt(kanal, jetzt) -> bool:
    seit = kanal.get("since")
    return _mass(seit) and -5 <= jetzt - seit <= IDENTIFY_SEKUNDEN


def _pruefe_kanal(kanal, jetzt, stempeln) -> None:
    _entferne_ungueltige(kanal, _KANAL)
    bestaetigt = kanal.get("role_confirmed") is True
    if kanal.get("role") == "fan" and not bestaetigt:
        kanal["role"] = "unknown"       # a hand-edited file cannot lower the pump floor by accident
    if "allow_stop" in kanal and not (kanal.get("role") == "fan" and bestaetigt):
        del kanal["allow_stop"]
    modus = kanal.get("mode", "auto")
    if not isinstance(modus, str) or modus not in MODI:
        modus = "auto"
    if modus == "preset" and "preset" not in kanal or modus == "fixed" and "duty" not in kanal:
        modus = "auto"                  # incomplete: unmanaged is the safe reading
    if modus == "identify":
        if "since" not in kanal and stempeln:
            kanal["since"] = int(jetzt)
        elif not _identify_gilt(kanal, jetzt):
            modus = "auto"
    if modus != "identify":
        kanal.pop("since", None)
    if "mode" in kanal or modus != "auto":
        kanal["mode"] = modus


def _pruefe_geraet(geraet, jetzt, stempeln) -> None:
    _entferne_ungueltige(geraet, _GERAET)
    if "channels" in geraet:
        kanaele = geraet["channels"]
        if not isinstance(kanaele, dict):
            del geraet["channels"]
        else:
            for kanal_id in [k for k, v in kanaele.items() if not isinstance(v, dict)]:
                del kanaele[kanal_id]
            for kanal in kanaele.values():
                _pruefe_kanal(kanal, jetzt, stempeln)
    if "lcd" in geraet:
        if isinstance(geraet["lcd"], dict):
            _entferne_ungueltige(geraet["lcd"], _LCD)
        else:
            del geraet["lcd"]


def _pruefe(cfg, stempeln=False):
    """Fills defaults and repairs invalid values in place. Unknown keys stay as they are."""
    version = cfg.get("version")
    cfg["version"] = version if _ganz(version) and version > VERSION else VERSION
    if not (isinstance(cfg.get("language"), str) and _SPRACHE.match(cfg["language"])):
        cfg["language"] = "auto"
    for name in _REIHENFOLGE:
        abschnitt = cfg.get(name)
        if not isinstance(abschnitt, dict):
            abschnitt = cfg[name] = {}
        for schluessel, (standard, test) in _ABSCHNITTE[name].items():
            if schluessel not in abschnitt or not test(abschnitt[schluessel]):
                abschnitt[schluessel] = standard
    geraete = cfg["cooling"].get("devices")
    if not isinstance(geraete, dict):
        geraete = cfg["cooling"]["devices"] = {}
    for geraet_id in [k for k, v in geraete.items() if not isinstance(v, dict)]:
        del geraete[geraet_id]
    jetzt = time.time()
    for geraet in geraete.values():
        _pruefe_geraet(geraet, jetzt, stempeln)
    _uebernehmen(geraete)
    return cfg


def standard() -> Einstellungen:
    """Fresh defaults: nothing is managed."""
    return _pruefe(Einstellungen())


# ---------------------------------------------------------------- device keys and the adoption rule

def _art(geraet_id):
    """(hwmon name, 'vid:pid') of a USB device id, None for every other id."""
    treffer = _USB.match(geraet_id) if isinstance(geraet_id, str) else None
    return (treffer["name"], treffer["art"]) if treffer else None


def _loser_schluessel(geraete, geraet_id, chips):
    """The config key that the present device geraet_id adopts, None when there is none.

    Adopted is a key without the '#serial' / '@port' part, or with a port where no device is any more,
    and only when exactly one device of that name and vid:pid is present and exactly one such entry exists."""
    art = _art(geraet_id)
    if art is None:
        return None
    eintraege = [schluessel for schluessel in geraete if _art(schluessel) == art]
    if len(eintraege) != 1 or eintraege[0] == geraet_id:
        return None
    rest = _USB.match(eintraege[0])["rest"]
    if rest and not rest.startswith("@"):
        return None             # a serial number: that entry belongs to another device
    passende = [chip.id for chip in chips if _art(chip.id) == art]
    if passende != [geraet_id]:
        return None
    return eintraege[0]


def _umbenennen(geraete, alt, neu) -> None:
    eintraege = [(neu if schluessel == alt else schluessel, wert) for schluessel, wert in geraete.items()]
    geraete.clear()
    geraete.update(eintraege)


def _uebernehmen(geraete) -> None:
    """Rewrites adoptable keys to the id of the device that is present now."""
    lose = False
    for schluessel in geraete:
        treffer = _USB.match(schluessel)
        if treffer and (not treffer["rest"] or treffer["rest"].startswith("@")):
            lose = True
            break
    if not lose:
        return
    chips = hwmon.scan()
    for chip in chips:
        if chip.id not in geraete:
            alt = _loser_schluessel(geraete, chip.id, chips)
            if alt is not None:
                _umbenennen(geraete, alt, chip.id)


def _geraete(cfg) -> dict:
    kuehlung = cfg.get("cooling") if isinstance(cfg, dict) else None
    geraete = kuehlung.get("devices") if isinstance(kuehlung, dict) else None
    return geraete if isinstance(geraete, dict) else {}


def _schluessel(cfg, chip_oder_id):
    """(device id, key of its entry in cfg or None)."""
    geraet_id = chip_oder_id if isinstance(chip_oder_id, str) else chip_oder_id.id
    geraete = _geraete(cfg)
    if geraet_id in geraete:
        return geraet_id, geraet_id
    if _art(geraet_id) is None or not geraete:
        return geraet_id, None
    return geraet_id, _loser_schluessel(geraete, geraet_id, hwmon.scan())


def geraet(cfg, chip_oder_id) -> dict:
    """Settings of one device (a hwmon.Chip or a device id) with defaults; a copy, for reading.

    'lcd' is present only when the device has an lcd entry: a device without one is never touched."""
    _, schluessel = _schluessel(cfg, chip_oder_id)
    ergebnis = {"name": None, "force": False, "ignore_conflict": False, "monitor": False, "channels": {}}
    if schluessel is not None:
        gespeichert = _geraete(cfg)[schluessel]
        ergebnis.update(gespeichert)
        kanaele = gespeichert.get("channels")
        ergebnis["channels"] = {k: dict(v) for k, v in kanaele.items()} if isinstance(kanaele, dict) else {}
        if isinstance(gespeichert.get("lcd"), dict):
            ergebnis["lcd"] = dict(gespeichert["lcd"])
    return ergebnis


def kanal(cfg, geraet_id, kanal_id) -> dict:
    """Settings of one channel with defaults ({"mode": "auto"}); a copy, for reading."""
    ergebnis = {"mode": "auto"}
    ergebnis.update(geraet(cfg, geraet_id)["channels"].get(kanal_id) or {})
    if ergebnis["mode"] == "identify" and not _identify_gilt(ergebnis, time.time()):
        ergebnis["mode"] = "auto"
    return ergebnis


def eintrag(cfg, chip_oder_id, kanal_id=None) -> dict:
    """The stored entry of a device, or of one of its channels, for changing inside aendern().

    Creates what is missing and gives an adopted entry the id of the present device. Calling this is
    how a device gets an entry at all: never call it for a device the user did not act on."""
    geraet_id, schluessel = _schluessel(cfg, chip_oder_id)
    geraete = cfg.setdefault("cooling", {}).setdefault("devices", {})
    if schluessel is not None and schluessel != geraet_id:
        _umbenennen(geraete, schluessel, geraet_id)
    ziel = geraete.setdefault(geraet_id, {})
    if kanal_id is None:
        return ziel
    return ziel.setdefault("channels", {}).setdefault(kanal_id, {})


def verwaltet(cfg) -> list:
    """[(device id, channel id)] of the channels with mode preset or fixed."""
    liste = []
    for geraet_id, werte in _geraete(cfg).items():
        kanaele = werte.get("channels") if isinstance(werte, dict) else None
        if isinstance(kanaele, dict):
            liste.extend((geraet_id, kanal_id) for kanal_id, k in kanaele.items()
                         if isinstance(k, dict) and k.get("mode") in VERWALTET)
    return liste


def dienst_noetig(cfg) -> bool:
    """True when the service has work: a managed channel, an lcd mode (also "off") or a monitored device."""
    for werte in _geraete(cfg).values():
        if not isinstance(werte, dict):
            continue
        if werte.get("monitor") is True:
            return True
        lcd = werte.get("lcd")
        if isinstance(lcd, dict) and lcd.get("mode") in LCD_MODI:
            return True
    return bool(verwaltet(cfg))


def identify_offen(cfg) -> bool:
    """True while an "identify" request waits: it needs the service too, but only for its few seconds."""
    return any(kanal(cfg, geraet_id, kanal_id)["mode"] == "identify" for geraet_id, werte in list(_geraete(cfg).items())
               if isinstance(werte, dict) and isinstance(werte.get("channels"), dict) for kanal_id in werte["channels"])


# ---------------------------------------------------------------- version 1 and its migration

# The settings of version 1 (flat, German keys) with their defaults.
STANDARD = {"pumpe": "normal", "lüfter": "normal", "display": "cpu", "bild": None,
            "helligkeit": 60, "drehung": 0,
            "sortierung": "cpu", "baum": False, "threads": False, "kernel": False, "ordner": False,
            "spalten": None, "zeitstufe": 1}
_ALT_KANAELE = {"pumpe": "pump", "lüfter": "fan"}
_ALT_PRESETS = {"leise": "quiet", "normal": "normal", "kühl": "cool"}
_ALT_DISPLAY = {"cpu": "cpu", "wasser": "liquid", "bild": "image", "aus": "off"}
_ALT_UI = {"sortierung": "sort", "baum": "tree", "threads": "threads", "kernel": "kernel_threads",
           "ordner": "full_path", "spalten": "columns", "zeitstufe": "timescale"}


def gueltig(schluessel, wert):
    """True when wert is a valid value of the version 1 key schluessel."""
    zahl = _ganz(wert)
    if schluessel in _ALT_KANAELE:
        return wert in _ALT_PRESETS if isinstance(wert, str) else zahl and 20 <= wert <= 100
    if schluessel == "display":
        return isinstance(wert, str) and wert in _ALT_DISPLAY
    if schluessel == "helligkeit":
        return zahl and 0 <= wert <= 100
    if schluessel == "drehung":
        return zahl and wert in DREHUNGEN
    if schluessel == "sortierung":
        return isinstance(wert, str) and wert in SPALTEN_IDS
    if schluessel in ("baum", "threads", "kernel", "ordner"):
        return isinstance(wert, bool)
    if schluessel == "zeitstufe":
        return zahl and wert in ZEITSTUFEN
    if schluessel == "spalten":         # None: chosen by the window width
        return _spalten(wert)
    return wert is None or isinstance(wert, str)


def _lies_datei(pfad):
    """(bytes, None), or (None, 'missing' | 'unreadable')."""
    try:
        with open(pfad, "rb") as datei:
            return datei.read(), None
    except (FileNotFoundError, NotADirectoryError):
        return None, "missing"
    except OSError:
        return None, "unreadable"


def _json_dict(daten):
    """The parsed object, None when the bytes are not a JSON object."""
    try:
        wert = json.loads(daten.decode("utf-8"))
    except (ValueError, RecursionError):
        return None
    return wert if isinstance(wert, dict) else None


def _alte_einrichtung() -> bool:
    """True when the version 1 service was set up here: its unit ('--dienst') or its udev rule exists."""
    daten, _ = _lies_datei(os.path.join(paths.systemd_nutzer_dir(), "cpuinfo.service"))
    if daten:
        for zeile in daten.decode("utf-8", "replace").splitlines():
            name, _, wert = zeile.partition("=")
            if name.strip() == "ExecStart" and "--dienst" in wert.split():
                return True
    return os.path.exists(f"{paths.ETC}/{ALTE_REGEL}")


def _kanal_von_alt(wert) -> dict:
    if isinstance(wert, str):
        return {"mode": "preset", "preset": _ALT_PRESETS[wert], "source": "liquid"}
    return {"mode": "fixed", "duty": wert, "source": "liquid"}


def _migriere() -> Einstellungen:
    """Settings for a user without a version 2 file: migrated from version 1 or empty. Nothing is written."""
    cfg = Einstellungen()
    daten, grund = _lies_datei(paths.config_alt())
    hat_datei = grund != "missing"
    alt = dict(STANDARD)
    if daten is not None:
        gelesen = _json_dict(daten) or {}       # the old program read a damaged file as an empty one
        alt.update((k, gelesen[k]) for k in STANDARD if k in gelesen and gueltig(k, gelesen[k]))
    if hat_datei:
        cfg["ui"] = {neu: alt[schluessel] for schluessel, neu in _ALT_UI.items()}
    eingerichtet = _alte_einrichtung()
    kraken = [chip.id for chip in hwmon.scan() if chip.name == KRAKEN_NAME]
    # Version 1 always managed the Kraken 2023, also without a file. A file alone proves nothing: the
    # old TUI wrote pump and fan defaults into every file, on machines without a Kraken too.
    if eingerichtet or hat_datei and kraken:
        schluessel = kraken[0] if len(kraken) == 1 else KRAKEN_OHNE_ORT
        cfg["cooling"] = {"devices": {schluessel: {
            "channels": {neu: _kanal_von_alt(alt[name]) for name, neu in _ALT_KANAELE.items()},
            "lcd": {"mode": _ALT_DISPLAY[alt["display"]], "image": alt["bild"],
                    "brightness": alt["helligkeit"], "rotation": alt["drehung"]},
        }}}
    cfg.herkunft = "v1" if hat_datei else "legacy" if eingerichtet else "new"
    return cfg


# ---------------------------------------------------------------- loading and saving

class _Sperre:
    """Exclusive lock on config.json.lock for one read-modify-write. The lock file is never removed."""

    def __enter__(self):
        import fcntl
        ordner = paths.config_dir()
        os.makedirs(ordner, 0o700, exist_ok=True)
        self.fd = os.open(paths.config_datei() + ".lock",
                          os.O_RDWR | os.O_CREAT | os.O_CLOEXEC | os.O_NOFOLLOW, 0o600)
        try:
            fcntl.flock(self.fd, fcntl.LOCK_EX)
        except OSError:
            pass                # a file system without locks (some network homes): better unlocked than not at all
        return self

    def __exit__(self, *fehler):
        os.close(self.fd)       # closing releases the lock
        return False


def _hat_beiseite() -> bool:
    """True when a damaged version 2 file was set aside here: version 2 was in use, version 1 is history."""
    try:
        return any(name.startswith("config.json.bad-") for name in os.listdir(paths.config_dir()))
    except OSError:
        return False


def _beiseite(gesperrt):
    """Renames the damaged file. Returns (new path or None, bytes when it turned out to be fine after all,
    'missing' when there is no file any more, else 'unreadable')."""
    if paths.NUR_LESEN:
        return None, None, "unreadable"
    pfad = paths.config_datei()

    def unter_sperre():
        # Looked at again under the lock: another process may just have replaced the file.
        daten, grund = _lies_datei(pfad)
        if daten is None or _json_dict(daten) is not None:
            return None, daten, grund
        ziel = f"{pfad}.bad-{int(time.time())}"
        while os.path.lexists(ziel):
            ziel += "x"
        os.rename(pfad, ziel)
        return ziel, None, "missing"

    try:
        if gesperrt:
            return unter_sperre()
        with _Sperre():
            return unter_sperre()
    except OSError:
        return None, None, "unreadable"


def _laden(gesperrt=False):
    """(settings, text of the version 2 file as it is on disk or None)."""
    daten, grund = _lies_datei(paths.config_datei())
    beiseite = None
    if daten is not None and _json_dict(daten) is None:
        beiseite, daten, grund = _beiseite(gesperrt)
    if daten is not None:
        cfg = Einstellungen(_json_dict(daten) or {})
        cfg.herkunft = "v2"
    elif grund == "missing" and beiseite is None and not _hat_beiseite():
        cfg = _migriere()
    else:
        cfg = Einstellungen()
    try:
        _pruefe(cfg)
    except (TypeError, ValueError, AttributeError, KeyError):
        herkunft = cfg.herkunft
        cfg = _pruefe(Einstellungen())          # must not happen; never let the settings stop the program
        cfg.herkunft = herkunft
    cfg.beiseite = beiseite
    if paths.NUR_LESEN:
        cfg.nur_lesen = "sudo"
    elif cfg["version"] > VERSION:
        cfg.nur_lesen = "newer"
    elif grund == "unreadable":
        cfg.nur_lesen = "unreadable"
    return cfg, None if daten is None else daten.decode("utf-8", "replace")


def laden() -> Einstellungen:
    """The settings: defaults filled, validated, version 1 migrated in memory. Never raises."""
    return _laden()[0]


def _text(cfg) -> str:
    return json.dumps(cfg, ensure_ascii=False, indent=2) + "\n"


def _verweigern(grund) -> None:
    if grund:
        raise NurLesbar(grund, {
            "newer": "the settings file was written by a newer version of cpuinfo and is not changed",
            "sudo": "started with sudo: settings cannot be changed here",
        }.get(grund, "the settings file cannot be read and is therefore not overwritten"))


def _schreiben(cfg, vorher) -> None:
    text = _text(cfg)
    if text != vorher:
        ersetze_datei(paths.config_datei(), text, modus=0o600)
    if isinstance(cfg, Einstellungen):
        cfg.herkunft = "v2"


def speichern(cfg) -> None:
    """Validates cfg in place and writes it (lock, atomic replace, mode 0600). Raises OSError.

    This overwrites what another process saved since cfg was loaded; to change settings use aendern()."""
    _verweigern("sudo" if paths.NUR_LESEN else getattr(cfg, "nur_lesen", ""))
    with _Sperre():
        daten, grund = _lies_datei(paths.config_datei())
        if daten is not None and _json_dict(daten) is None:
            daten, grund = _beiseite(True)[1:]
        gelesen = _json_dict(daten) if daten is not None else None
        if gelesen is not None and _ganz(gelesen.get("version")) and gelesen["version"] > VERSION:
            _verweigern("newer")
        if daten is None and grund == "unreadable":
            _verweigern("unreadable")
        _pruefe(cfg, stempeln=True)
        _schreiben(cfg, None if daten is None else daten.decode("utf-8", "replace"))


def aendern(funktion) -> Einstellungen:
    """Lock, reload, funktion(cfg), validate, write. Returns the new settings. Raises OSError.

    funktion changes the dict in place or returns a new one. Nothing is written when funktion raises,
    and the file is left alone when the result equals what is on disk already."""
    _verweigern("sudo" if paths.NUR_LESEN else "")
    with _Sperre():
        cfg, vorher = _laden(gesperrt=True)
        _verweigern(cfg.nur_lesen)
        ergebnis = funktion(cfg)
        if isinstance(ergebnis, dict) and ergebnis is not cfg:
            neu = Einstellungen(ergebnis)
            neu.herkunft, neu.beiseite = cfg.herkunft, cfg.beiseite
            cfg = neu
        _pruefe(cfg, stempeln=True)
        _schreiben(cfg, vorher)
    return cfg


def marke() -> tuple:
    """(st_mtime_ns, st_size) of the version 2 file, (0, 0) when there is none: cheap change detection."""
    try:
        zustand = os.stat(paths.config_datei())
    except OSError:
        return (0, 0)
    return (zustand.st_mtime_ns, zustand.st_size)
