"""Mixin TeilKuehlung: cooling section: overview box, the page with all fans and pumps, and the opt-in dialog."""
# i18n: done
# Nothing here writes to hardware: every change goes into the settings, and the service applies it.

from __future__ import annotations

import curses
import textwrap
import time
from collections import namedtuple

from .. import config, paths
from ..cooling import konflikt, kurven, modell, status, treiber
from ..fmt import grad, passend, zahl
from ..i18n import N_, _, n_, uebersetze
from .theme import Kasten, WASSER
from .widgets import Eingabe, Menue

PROZENTE = range(30, 101, 10)
HELLIGKEITEN = range(10, 101, 10)
UEBERNAHME_FRIST = 15.0     # seconds in which the service should have taken over a change
IDENTIFY_FRIST = config.IDENTIFY_SEKUNDEN + 5.0     # then the request has expired, whatever the service does
NAME_LAENGE = 24
LAPTOPS = "dell_smm", "thinkpad", "cros_ec"
QUELLEN = {"liquid": N_("Liquid"), "cpu": N_("CPU"), "gpu": N_("GPU"), "max": N_("CPU+GPU")}
ROLLEN = {"fan": N_("Fan"), "pump": N_("Pump"), "unknown": N_("Not sure")}
ANZEIGEN = {None: N_("auto"), "cpu": N_("CPU temperature"), "liquid": N_("liquid temperature"),
            "image": N_("own picture"), "off": N_("off")}
WAEHLBAR = "kanal", "mode", "brightness", "rotation", "monitor", "mehr", "fehlt"
AUTO = {"mode": "auto"}

# One line of the list. art: 'kopf' (a device), 'kanal' (a channel), 'mode'/'brightness'/'rotation' (its display),
# 'monitor' (whether a liquidctl device is read), 'wert' (a speed only the service knows), 'mehr' (how many are hidden,
# with the first of them),
# 'fehlt' (settings of a device that is not there). gid: id of the device; kid: of the channel, else None
Zeile = namedtuple("Zeile", "art gid geraet kid kanal", defaults=(None, None, None))


class Auswahl(Menue):
    """A menu with lines of text above its entries. The text cannot be selected."""

    def __init__(self, titel, text, eintraege, aktion, stelle=0):
        self._texte, self._stelle = len(text), len(text) + stelle
        alle = [(zeile, None) for zeile in text] + list(eintraege)
        super().__init__(titel, lambda: alle, aktion, self._stelle)

    @property
    def stelle(self):
        return self._stelle

    @stelle.setter
    def stelle(self, neu):
        if neu >= self._texte:
            self._stelle = neu
        elif neu == self._texte - 1 and self._stelle == self._texte:    # up from the first entry
            self._stelle = len(self.eintraege()) - 1
        elif neu == 0:                                                  # down from the last one, or Home
            self._stelle = self._texte


class Auftrag:
    """A takeover the user is being asked about: nothing of it is saved before the last answer."""

    def __init__(self, geraet, kanaele, neu):
        self.geraet, self.kanaele, self.neu = geraet, kanaele, neu
        self.rollen = {}            # channel id -> role; the answers so far
        self.gefunden = {}          # channel id -> what identify found out, for the question that follows


class TeilKuehlung:
    """Cooling section: overview box, page and its keys."""

    def _init_kuehlung(self):
        self.kuehl_wahl = None      # (device id, art, channel id) of the selected line
        self.kuehl_oben = 0         # first line of the list that is visible
        self.kuehl_alle = False     # also show connectors that never turned
        self.kuehl_neu = {}         # (device id, channel id) -> when it was changed; until the service has it
        self.kuehl_test = None      # a running "identify", see _identify_starten()
        self.kuehl_ohne_dienst = ""     # why the service does not run
        self.kuehl_platine = modell.hauptplatine()
        self._geraete_ohne_treiber()

    def _geraete_ohne_treiber(self):
        """Adds the coolers that only liquidctl knows; nothing is opened for that."""
        from ..cooling import liquid
        w = self.werte
        if not any(g.backend == "liquidctl" for g in w.kuehlung.geraete) and liquid.geraete(self.cfg):
            w.kuehlung = modell.finde(self.cfg, mit_liquidctl=True)
            w.kuehlung.messen()

    # ------------------------------------------------------------ settings and state

    def _kuehl_nur_lesen(self) -> str:
        """Why the settings cannot be changed, '' when they can."""
        grund = "sudo" if paths.NUR_LESEN else getattr(self.cfg, "nur_lesen", "")
        if not grund:
            return ""
        from ..cli import nur_lesbar
        return nur_lesbar(grund)

    def _kuehl_einst(self, geraet, kanal) -> dict:
        return config.kanal(self.cfg, geraet.id, kanal.id)

    def _kuehl_verwaltet(self, geraet_id) -> bool:
        """The service has something to do with this device."""
        eigene = config.geraet(self.cfg, geraet_id)
        return (any(k.get("mode") in config.VERWALTET for k in eigene["channels"].values())
                or bool((eigene.get("lcd") or {}).get("mode")) or eigene["monitor"])

    def _ablesung(self, geraet) -> dict:
        """What the service reads from a device that only it may open."""
        eintrag = ((self.werte.dienst or {}).get("devices") or {}).get(geraet.id) or {}
        ablesung = eintrag.get("readings")
        return ablesung if isinstance(ablesung, dict) else {}

    def _kuehl_messwerte(self, geraet, kanal) -> tuple:
        """(RPM, duty in percent), None for what is not known."""
        if geraet.backend == "hwmon":
            return kanal.rpm, kanal.duty
        return self._abgelesen(geraet, kanal.id)

    def _abgelesen(self, geraet, kanal_id) -> tuple:
        kanaele = self._ablesung(geraet).get("channels")
        werte = kanaele.get(kanal_id) if isinstance(kanaele, dict) else None
        werte = werte if isinstance(werte, dict) else {}
        return tuple(w if isinstance(w, (int, float)) else None for w in (werte.get("rpm"), werte.get("duty")))

    def _kuehl_fluessig(self, geraet):
        if geraet.backend == "hwmon":
            return geraet.fluessig_temp
        wert = self._ablesung(geraet).get("liquid")
        return wert if isinstance(wert, (int, float)) else None

    def _fluessig_alle(self):
        """The liquid temperature of the overview: the first cooler that has one."""
        wert = self.werte.kuehlung.fluessig()
        if wert is not None:
            return wert
        return next((w for w in map(self._kuehl_fluessig, self.werte.kuehlung.geraete) if w is not None), None)

    def kuehlung_bedarf(self) -> set:
        """Runs before every measurement while the page is open: the place to look what the service has done."""
        if self.kuehl_neu or self.kuehl_test:
            self.werte.dienst = status.lies()
        self._uebernommen()
        self._identify_pruefen()
        self.kuehl_ohne_dienst = ""
        if self.werte.dienst is None and config.dienst_noetig(self.cfg):
            from .. import dienstctl
            befehl = paths.programm(kurz=True)
            self.kuehl_ohne_dienst = _("the cooling service is not running: {command} --service-ctl start",
                                       command=befehl) if dienstctl.starter() else (
                _("Install first: {command} --install", command=befehl))
        return {"gpu", "platine"}

    def _uebernommen(self) -> None:
        """Forgets the changes that the service has acted on, and those it should have by now."""
        if not self.kuehl_neu:
            return
        dienst, jetzt = self.werte.dienst, time.monotonic()
        if dienst is not None and tuple(dienst.get("applied") or ()) == tuple(config.marke()):
            self.kuehl_neu.clear()
        self.kuehl_neu = {k: seit for k, seit in self.kuehl_neu.items() if jetzt - seit < UEBERNAHME_FRIST}

    def _kuehl_speichern(self, geraet_id, aenderungen) -> bool:
        """aenderungen: {channel id: keys to set, None removes one}. The service hears of it at once."""
        def eintragen(cfg):
            for kanal_id, werte in aenderungen.items():
                eintrag = config.eintrag(cfg, geraet_id, kanal_id)
                for name, wert in werte.items():
                    if wert is None:
                        eintrag.pop(name, None)
                    else:
                        eintrag[name] = wert
        return self._kuehl_merken(eintragen, geraet_id, aenderungen)

    def _kuehl_merken(self, eintragen, geraet_id, namen) -> bool:
        self.melden("")
        if not self.cfg_aendern(eintragen):
            return False
        from .. import dienstctl
        if self.werte.dienst is not None or dienstctl.starter():    # else nobody will apply it
            self.kuehl_neu.update({(geraet_id, name): time.monotonic() for name in namen})
        return True

    # ------------------------------------------------------------ what is possible

    def _kuehl_grund(self, geraet, kanal) -> list:
        """Sentences on why this channel is only monitored and what can be done about it; [] when it can be
        controlled."""
        sperre = geraet.sperre(kanal)
        if kanal.rolle == "flow":
            return [_("This is a sensor, there is nothing to control.")]
        if sperre == "no_write_bit" and geraet.treiber == "nct6683" and geraet.name in ("nct6686", "nct6687"):
            return [self._kuehl_satz(_(
                "the fans of this motherboard can be read but not controlled with the driver of the kernel (nct6683). "
                "The separate driver nct6687d can control them; cpuinfo does not install it."))]
        if sperre in ("no_pwm", "no_write_bit") and geraet.klasse == "board":
            return [_("The driver reports this speed but cannot change it. The BIOS setup may offer fan curves.")]
        if sperre in ("no_pwm", "no_write_bit", "monitor_only"):
            return [_("Monitoring only: there is no way for cpuinfo to control this device.")]
        if sperre == "no_fan":
            return [self._kuehl_satz(status.text("not_controllable", sperre)) + ". " + _("Check the plug.")]
        if sperre == "kernel_thermal":
            return [treiber.hinweis_text(sperre) + " " + _("There is nothing to do.")]
        gruende = []
        if sperre == "fan_control":
            gruende.append(treiber.hinweis_text(sperre) + " " + _(
                "Write 'options thinkpad_acpi fan_control=1' into a file in /etc/modprobe.d and restart the computer."))
        elif sperre:
            gruende.append(self._kuehl_satz(status.text("not_controllable", sperre)))
        if not geraet.regelbar and not config.geraet(self.cfg, geraet.id)["force"]:
            if geraet.name in LAPTOPS:
                text = _("Laptop fans are left to the firmware, which protects the laptop.")
            elif geraet.name == "aquaero":
                text = treiber.hinweis_text("aquaero")
            else:
                text = _("cpuinfo does not know this driver and therefore only reads.")
            gruende.append(text + " " + _("To control it anyway, set \"force\": true for the device {id} in {file}.",
                                          id=geraet.id, file=paths.echt(paths.config_datei())))
        return gruende

    @staticmethod
    def _kuehl_satz(text) -> str:
        return text[:1].upper() + text[1:]

    def _kuehl_quellen(self, geraet, kanal) -> list:
        """The temperatures that a curve of this channel can follow on this machine."""
        if kanal.art == "kurve_geraet":
            return ["liquid"]
        w = self.werte
        cpu = w.monitor.temp is not None and w.monitor.temp_verlaesslich
        gpu = any(g.temp is not None or g.schlaeft for g in w.gpus)
        da = {"liquid": self._fluessig_alle() is not None, "cpu": cpu, "gpu": gpu, "max": cpu and gpu}
        return [name for name in config.QUELLEN if da[name]]

    def _kuehl_quelle(self, geraet, kanal, einst) -> str:
        """The source in use, or the one a takeover starts with; '' when nothing measures a temperature."""
        if einst.get("source"):
            return einst["source"]
        da = self._kuehl_quellen(geraet, kanal)
        eigene = "liquid" if geraet.fluessig or geraet.klasse == "aio" else "cpu"
        return eigene if eigene in da else da[0] if da else ""

    @staticmethod
    def _kuehl_boden(geraet, kanal, rolle) -> int:
        """Lowest duty in percent for a role; what was learned from a stall stays."""
        if rolle == kanal.rolle:
            boden = kanal.min_duty
        elif rolle == "fan":
            boden = modell.LUEFTER_BODEN
        else:
            boden = modell.KRAKEN_BODEN if geraet.zeile.art == "kurve_geraet" else modell.PUMPE_BODEN
        if geraet.backend == "liquidctl":
            from ..cooling import liquid
            if geraet.familie.steuern == "fest":
                boden = max(boden, liquid.LUEFTER_BODEN)
            elif geraet.familie.steuern == "690lc" and kanal.id == "pump":
                boden = max(boden, liquid.PUMPE_690LC["quiet"])
        return boden

    def _kuehl_stufen(self, geraet, kanal) -> list:
        """The values that the arrow keys go through."""
        stufen = [AUTO] + [{"mode": "preset", "preset": name} for name in config.PRESETS]
        if geraet.backend == "liquidctl" and geraet.familie.pumpe and kanal.id == "pump":
            return stufen           # this pump knows three modes and no percentages
        boden = self._kuehl_boden(geraet, kanal, kanal.rolle)
        return stufen + [{"mode": "fixed", "duty": p} for p in PROZENTE if p >= boden]

    def _kuehl_naechste(self, geraet, kanal, einst, richtung):
        """The next value in this direction, None at the end."""
        stufen = self._kuehl_stufen(geraet, kanal)
        jetzt = {name: einst[name] for name in ("mode", "preset", "duty") if name in einst}
        if einst["mode"] in ("auto", "identify"):
            jetzt = AUTO
        elif einst["mode"] == "preset":
            jetzt.pop("duty", None)
        else:
            jetzt.pop("preset", None)
        if jetzt in stufen:
            stelle = stufen.index(jetzt) + richtung
        else:                       # a value in between that was set on the command line, e.g. 45 %
            groesser = [i for i, s in enumerate(stufen) if s.get("duty", 0) > jetzt.get("duty", 0)]
            erste = groesser[0] if groesser else len(stufen)
            stelle = erste if richtung > 0 else erste - 1
        return stufen[stelle] if 0 <= stelle < len(stufen) else None

    @staticmethod
    def _kuehl_gruppe(geraet, kanal) -> list:
        """The channels that can only be controlled together with this one, itself included."""
        if not geraet.zeile.nur_gemeinsam:
            return [kanal]
        return [k for k in geraet.kanaele
                if k is kanal or k.hat_pwm and (geraet.zeile.global_enable or k.gesehen)]

    def _bedenken(self, geraet, kanal) -> list:
        """geraet.bedenken(), but the manual mode that cpuinfo itself has set is no finding."""
        codes = geraet.bedenken(kanal)
        if "already_manual" in codes:
            from ..cooling import zustand
            if any(e.get("device") == geraet.id and e.get("nr") == kanal.nr for e in zustand.offen()):
                codes.remove("already_manual")
        return codes

    def _unbestaetigt(self, geraet, kanal) -> bool:
        """True when the user has to be asked before this channel may be controlled."""
        einst = self._kuehl_einst(geraet, kanal)
        if status.kanal(self.werte.dienst, geraet.id, kanal.id).get("code") == "already_manual":
            return True
        if einst["mode"] in config.VERWALTET:
            return not kanal.rolle_sicher
        if einst.get("role_confirmed"):
            return not einst.get("accept_manual") and "already_manual" in self._bedenken(geraet, kanal)
        aio = geraet.klasse == "aio" and kanal.rolle_sicher and not geraet.zeile.nur_gemeinsam
        return not (aio and any(gid == geraet.id for gid, _kid in config.verwaltet(self.cfg)))

    # ------------------------------------------------------------ keys

    def kuehlung_taste(self, taste):
        zeilen = [z for z in self._kuehl_zeilen() if z.art in WAEHLBAR]
        if taste == "u":
            self._alle_zeigen()
            return True
        if not zeilen:
            return False
        stelle = self._kuehl_stelle(zeilen)
        seite = max(1, self.mass[0] // 2)
        spruenge = {curses.KEY_UP: -1, curses.KEY_DOWN: 1, curses.KEY_PPAGE: -seite, curses.KEY_NPAGE: seite,
                    curses.KEY_HOME: -len(zeilen), curses.KEY_END: len(zeilen)}
        if taste in spruenge:
            self._kuehl_waehle(zeilen[max(0, min(len(zeilen) - 1, stelle + spruenge[taste]))])
            return True
        tasten = {curses.KEY_LEFT: lambda z: self._kuehl_aendern(z, -1),
                  curses.KEY_RIGHT: lambda z: self._kuehl_aendern(z, 1),
                  "s": self._quelle_wechseln, "a": self._auf_auto, "n": self._umbenennen,
                  "i": self._identify_fragen, "p": self._rolle_aendern}
        if taste not in tasten:
            return False
        nur_lesen = self._kuehl_nur_lesen()
        if zeilen[stelle].art == "mehr":
            if taste == curses.KEY_RIGHT:
                self._alle_zeigen()
        elif nur_lesen:
            self.melden(nur_lesen, 10)
        else:
            tasten[taste](zeilen[stelle])
        return True

    def kanal_klick(self, *ziel):
        """A click selects a line; the arrows beside its value change it."""
        self.kuehl_wahl, richtung = ziel
        if richtung:                # only the selected line has them
            self.kuehlung_taste(curses.KEY_RIGHT if richtung > 0 else curses.KEY_LEFT)

    def _alle_zeigen(self):
        """The key U. The selection moves on to the first line that appears."""
        self.kuehl_alle = not self.kuehl_alle
        gid, art, _kid = self.kuehl_wahl or (None, None, None)
        geraet = self.werte.kuehlung.geraet(gid) if art == "mehr" else None
        for kanal in geraet.kanaele if geraet else ():
            if self._kuehl_versteckt(geraet, kanal):
                self.kuehl_wahl = gid, "kanal", kanal.id
                return

    def _kuehl_waehle(self, zeile):
        self.kuehl_wahl = zeile.gid, zeile.art, zeile.kid

    def _kuehl_stelle(self, zeilen) -> int:
        return next((i for i, z in enumerate(zeilen) if (z.gid, z.art, z.kid) == self.kuehl_wahl), 0)

    def _kuehl_aendern(self, zeile, richtung):
        if zeile.art == "kanal":
            self._kanal_aendern(zeile.geraet, zeile.kanal, richtung)
        elif zeile.art == "monitor":
            self._lesen_schalten(zeile.geraet, richtung > 0)
        elif zeile.art != "fehlt":
            self._anzeige_aendern(zeile.geraet, zeile.art, richtung)

    def _kanal_aendern(self, geraet, kanal, richtung):
        if self._kuehl_grund(geraet, kanal):
            return                  # the lines below the list say why
        einst = self._kuehl_einst(geraet, kanal)
        neu = self._kuehl_naechste(geraet, kanal, einst, richtung)
        if neu is None:
            return
        if neu is AUTO:
            self._kuehl_freigeben(geraet, kanal)
            return
        gruppe = self._kuehl_gruppe(geraet, kanal)
        if any(self._unbestaetigt(geraet, k) for k in gruppe):
            self._uebernahme(geraet, kanal, neu)
            return
        self._kuehl_speichern(geraet.id, {k.id: self._kuehl_werte(geraet, k, neu, k.rolle) for k in gruppe
                                    if k is kanal or self._kuehl_einst(geraet, k)["mode"] == "auto"})

    def _kuehl_werte(self, geraet, kanal, neu, rolle) -> dict:
        """The keys for a new value; a fixed one never falls below the floor of the role."""
        quelle = self._kuehl_quelle(geraet, kanal, self._kuehl_einst(geraet, kanal))
        werte = {"mode": neu["mode"], "preset": neu.get("preset"), "duty": None, "source": quelle or None,
                 "since": None}
        if neu["mode"] == "fixed":
            werte["duty"] = max(neu["duty"], self._kuehl_boden(geraet, kanal, rolle))
        return werte

    def _kuehl_freigeben(self, geraet, kanal):
        """Back to automatic. The consent to take over a channel in manual mode does not outlive this."""
        gruppe = [k for k in self._kuehl_gruppe(geraet, kanal) if self._kuehl_einst(geraet, k)["mode"] != "auto"]
        if gruppe and self._kuehl_speichern(geraet.id, {k.id: {"mode": "auto", "since": None, "accept_manual": None}
                                                  for k in gruppe}) and len(gruppe) > 1:
            self.melden(_("All fans of this device went back to automatic together."), 8)

    def _auf_auto(self, zeile):
        """The key A."""
        if zeile.art == "kanal":
            self._kuehl_freigeben(zeile.geraet, zeile.kanal)
        elif zeile.art == "monitor":
            self._lesen_schalten(zeile.geraet, False)
        elif zeile.art == "fehlt":
            def vergessen(cfg):
                eintrag = config.eintrag(cfg, zeile.gid)
                for kanal in (eintrag.get("channels") or {}).values():
                    kanal["mode"] = "auto"
                eintrag.pop("lcd", None)
                eintrag["monitor"] = False
            self._kuehl_merken(vergessen, zeile.gid, ())
        elif (config.geraet(self.cfg, zeile.gid).get("lcd") or {}).get("mode"):
            self._anzeige_speichern(zeile.geraet, None)

    def _quelle_wechseln(self, zeile):
        """The key S: the next temperature for the curve."""
        if zeile.art != "kanal" or self._kuehl_grund(zeile.geraet, zeile.kanal):
            return
        einst = self._kuehl_einst(zeile.geraet, zeile.kanal)
        da = self._kuehl_quellen(zeile.geraet, zeile.kanal)
        if einst["mode"] not in config.VERWALTET or not da:
            return
        jetzt = self._kuehl_quelle(zeile.geraet, zeile.kanal, einst)
        neu = da[(da.index(jetzt) + 1) % len(da)] if jetzt in da else da[0]
        if neu != jetzt:
            self._kuehl_speichern(zeile.gid, {zeile.kid: {"source": neu}})

    def _umbenennen(self, zeile):
        """The key N."""
        if zeile.art == "kanal":
            self.eingabe = Eingabe(_("Name for {channel}", channel=zeile.kanal.anzeige()), zeile.kanal.eigenname or "",
                                   fertig=lambda text: self._name_speichern(zeile.geraet, zeile.kanal, text))

    def _name_speichern(self, geraet, kanal, text):
        name = text.strip()[:NAME_LAENGE].strip()
        if name != (kanal.eigenname or ""):
            self._kuehl_speichern(geraet.id, {kanal.id: {"label": name or None}})

    # ------------------------------------------------------------ display of the cooler, devices of liquidctl

    @staticmethod
    def _ist_erprobt(geraet) -> bool:
        """The one device that the developers have: only here the questions suggest yes."""
        return geraet.backend == "hwmon" and geraet.name == config.KRAKEN_NAME and geraet.erprobt == "verified"

    def _stoert(self, geraet, lcd=False) -> bool:
        """Another program drives this device: says so and stops there."""
        if config.geraet(self.cfg, geraet.id)["ignore_conflict"]:
            return False
        andere = konflikt.fremde(geraet, lcd=lcd)
        if andere:
            self.melden(_("{program} is running and uses this device too. Two programs would work against each other: "
                          "stop {program} first. Nothing was changed.", program=andere[0][1]), 15)
        return bool(andere)

    def _anzeige_werte(self, geraet, art, lcd) -> list:
        if art == "brightness":
            return list(HELLIGKEITEN)
        if art == "rotation":
            return list(config.DREHUNGEN)
        fluessig = geraet.fluessig or geraet.backend == "liquidctl"
        return [None, "cpu"] + ["liquid"] * bool(fluessig) + ["image"] * bool(lcd.get("image")) + ["off"]

    def _anzeige_aendern(self, geraet, art, richtung):
        lcd = config.geraet(self.cfg, geraet.id).get("lcd") or {}
        werte = self._anzeige_werte(geraet, art, lcd)
        jetzt = lcd.get(art, 0 if art == "rotation" else 60 if art == "brightness" else None)
        if jetzt in werte:
            stelle = werte.index(jetzt) + richtung
        else:
            groesser = [i for i, w in enumerate(werte) if isinstance(w, int) and isinstance(jetzt, int) and w > jetzt]
            stelle = (groesser[0] if groesser else len(werte)) - (richtung < 0)
        if art == "rotation":
            stelle %= len(werte)
        if not 0 <= stelle < len(werte):
            return
        neu = werte[stelle]
        if art != "mode":
            self._anzeige_speichern(geraet, {art: neu})
        elif neu is None or lcd.get("mode"):
            self._anzeige_speichern(geraet, neu and {"mode": neu})
        elif not self._stoert(geraet, lcd=True):
            teile = [_("Let cpuinfo control the display of {device}?", device=geraet.anzeige()),
                     _("It starts with: {value}.", value=uebersetze(ANZEIGEN[neu])),
                     _("When the cooling service stops, the cooler shows its own picture again, or the display goes "
                       "dark.")]
            if not self._ist_erprobt(geraet):
                teile.append(treiber.hinweis_text("untested"))
            self._kuehl_bestaetigen(teile, lambda: self._anzeige_speichern(geraet, {"mode": neu}),
                                    self._ist_erprobt(geraet))

    def _anzeige_speichern(self, geraet, werte):
        """None: cpuinfo leaves the display alone; an own picture is remembered."""
        def eintragen(cfg):
            eintrag = config.eintrag(cfg, geraet.id).setdefault("lcd", {})
            if werte is None:
                eintrag.pop("mode", None)
            else:
                eintrag.update(werte)
        self._kuehl_merken(eintragen, geraet.id, ("lcd",))

    def _lesen_schalten(self, geraet, ein):
        """Whether the service reads a device that has no kernel driver."""
        if config.geraet(self.cfg, geraet.id)["monitor"] == ein or ein and self._stoert(geraet):
            return

        def eintragen(cfg):
            config.eintrag(cfg, geraet.id)["monitor"] = ein
        self._kuehl_merken(eintragen, geraet.id, ("monitor",))

    # ------------------------------------------------------------ the opt-in dialog

    def _kuehl_breite_text(self) -> int:
        return max(20, min(self.mass[1] - 12, 68))

    def _kuehl_bestaetigen(self, saetze, bei_ja, standard=False):
        """A yes/no question. It is only asked, and a yes only counts, where all of it can be read."""
        text = " ".join(filter(None, saetze))

        def passt():
            if len(textwrap.wrap(text, max(1, min(self.mass[1] - 8, 72)))) <= self.mass[0] - 4:
                return True
            self.melden(_("This window is too small for the question. Nothing was changed."), 10)
            return False

        if passt():
            self.frage(text, lambda: bei_ja() if passt() else None, standard)

    def _uebernahme(self, geraet, kanal, neu):
        """Asks everything that has to be asked before cpuinfo controls this channel."""
        geraet.messen()             # the questions show and judge the state of this moment
        if self._stoert(geraet):
            return
        if not self._kuehl_quelle(geraet, kanal, self._kuehl_einst(geraet, kanal)):
            self.melden(_("There is no temperature sensor that a fan curve could follow. Nothing was changed."), 10)
            return
        self._rollen_fragen(Auftrag(geraet, self._kuehl_gruppe(geraet, kanal), neu))

    def _rollen_fragen(self, auftrag):
        """What is connected? One question per channel of which it is not known, then the confirmation."""
        for kanal in auftrag.kanaele:
            if kanal.id not in auftrag.rollen:
                if not kanal.rolle_sicher:
                    self._rolle_fragen(auftrag, kanal)
                    return
                auftrag.rollen[kanal.id] = kanal.rolle
        self._uebernahme_bestaetigen(auftrag)

    def _rolle_fragen(self, auftrag, kanal):
        geraet = auftrag.geraet
        rpm, duty = self._kuehl_messwerte(geraet, kanal)
        jetzt = "   ".join(filter(None, (None if rpm is None else f"{rpm} {_('RPM')}",
                                         None if duty is None else f"{duty:.0f} %")))
        text = [_("{channel} now: {values}", channel=kanal.anzeige(), values=jetzt or "--"),
                _("Driver: {name}", name=geraet.treiber or geraet.name)
                + ("" if geraet.erprobt == "verified" else f" ({_('untested')})")]
        if kanal.id in auftrag.gefunden:
            text.append(auftrag.gefunden[kanal.id])
        if kanal.pumpe_vermutet:
            text.append(_("Its steady speed looks like a pump."))
        if len(auftrag.kanaele) > 1:
            text.append(_("This device switches all its fans together, so each of them has to be named."))
        eintraege = [(uebersetze(name), rolle) for rolle, name in ROLLEN.items()]
        hindernis = self._identify_hindernis(geraet, kanal)
        if not hindernis:
            eintraege.append((_("First find out which fan reacts"), "identify"))
        elif not geraet.zeile.nur_gemeinsam:
            text.append(_("Finding out which fan reacts is not possible: {reason}", reason=hindernis))
        frage = [_("What is connected to {channel}?", channel=kanal.anzeige()),
                 _("A pump must never stop. If you are not sure, the limits of a pump apply: at least {n} %.",
                   n=self._kuehl_boden(geraet, kanal, "unknown"))]

        def gewaehlt(rolle):
            if rolle == "identify":
                self._identify_ankuendigen(geraet, kanal, auftrag)
                return
            auftrag.rollen[kanal.id] = rolle
            self._rollen_fragen(auftrag)

        vorschlag = 1 if kanal.pumpe_vermutet else 2
        zeilen = self._kuehl_umbrechen(frage)
        platz = self.mass[0] - 5 - len(eintraege) - len(zeilen)
        if platz < 0:
            self.melden(_("This window is too small for the question. Nothing was changed."), 10)
            return
        self.menue = Auswahl(geraet.anzeige(), [*self._kuehl_umbrechen([*text, ""])[:platz], *zeilen], eintraege,
                             gewaehlt, vorschlag)

    def _kuehl_umbrechen(self, text) -> list:
        breite = self._kuehl_breite_text()      # commands and paths are not split at their hyphens
        return [zeile for absatz in text for zeile in textwrap.wrap(absatz, breite, break_on_hyphens=False) or [""]]

    def _uebernahme_bestaetigen(self, auftrag):
        geraet, kanaele, neu = auftrag.geraet, auftrag.kanaele, auftrag.neu
        codes = {k.id: self._bedenken(geraet, k) for k in kanaele}
        erster = kanaele[0]
        wert = uebersetze(neu["preset"]) if neu["mode"] == "preset" else f"{neu['duty']} %"
        quelle = self._kuehl_quelle(geraet, erster, self._kuehl_einst(geraet, erster))
        if len(kanaele) > 1:
            namen = ", ".join(f"{k.anzeige()} ({uebersetze(ROLLEN[auftrag.rollen[k.id]])})" for k in kanaele)
            saetze = [_("Take control of all fans of {device}: {list}?", device=geraet.anzeige(), list=namen),
                      _("This device switches them together: all of them or none.")]
        else:
            saetze = [_("Take control of {channel} on {device}?", channel=erster.anzeige(), device=geraet.anzeige())]
        saetze.append(_("It starts with \"{value}\", temperature source: {source}.", value=wert,
                        source=uebersetze(QUELLEN[quelle])))
        saetze.append(_("The lowest speed is {n} %.", n=max(self._kuehl_boden(geraet, k, auftrag.rollen[k.id])
                                                           for k in kanaele)) if len(kanaele) == 1 else "")
        if erster.art == "kurve_geraet":
            saetze.append(_(
                "The cooler stores the curve and follows it by itself, also without cpuinfo, until it loses power."))
        else:
            saetze.append(_("The cooling service does this in the background, also when this window is closed."))
            if erster.art == "auto_restore":
                saetze.append(_("When it stops, automatic control is restored."))
        saetze += self._bedenken_saetze(geraet, codes)
        self._kuehl_bestaetigen(saetze, lambda: self._uebernehmen(auftrag, codes),
                          self._ist_erprobt(geraet) and not any(codes.values()))

    @staticmethod
    def _bedenken_saetze(geraet, codes) -> list:
        """The sentences of all codes, each once. codes: {channel id: codes}"""
        saetze = [treiber.hinweis_text(code) for code in dict.fromkeys(c for liste in codes.values() for c in liste)
                  if code != "already_manual" or geraet.zeile.enable_auto is not None]
        if geraet.zeile.enable_auto is None and any("already_manual" in liste for liste in codes.values()):
            saetze.append(_("This channel is already in manual mode. When cpuinfo stops it runs at full speed, because "
                            "the automatic mode of this driver is not known."))
        return saetze

    def _uebernehmen(self, auftrag, codes):
        """The last answer was yes."""
        geraet = auftrag.geraet
        aenderungen = {}
        for kanal in auftrag.kanaele:
            rolle = auftrag.rollen[kanal.id]
            aenderungen[kanal.id] = dict(self._kuehl_werte(geraet, kanal, auftrag.neu, rolle),
                                         role=rolle, role_confirmed=True)
            if "already_manual" in codes[kanal.id]:
                aenderungen[kanal.id]["accept_manual"] = True
        self._kuehl_speichern(geraet.id, aenderungen)

    def _rolle_aendern(self, zeile):
        """The key P: another answer to the question what is connected."""
        geraet, kanal = zeile.geraet, zeile.kanal
        if zeile.art != "kanal" or self._kuehl_grund(geraet, kanal):
            return
        einst = self._kuehl_einst(geraet, kanal)
        if any(self._unbestaetigt(geraet, k) for k in self._kuehl_gruppe(geraet, kanal)):
            neu = einst if einst["mode"] in config.VERWALTET else {"mode": "preset", "preset": config.PRESETS[0]}
            self._uebernahme(geraet, kanal, neu)
            return
        if geraet._rolle(kanal, {}) == ("pump", True):      # without any answer of the user
            self.melden(_("The driver itself says that this is the pump."), 8)
            return
        eintraege = [(uebersetze(name), rolle) for rolle, name in ROLLEN.items()]
        darf = einst.get("allow_stop") is True
        if (einst.get("role") == "fan" and einst.get("role_confirmed") and kanal.rolle == "fan"
                and kanal.art in ("auto_restore", "manual_only") and geraet.backend == "hwmon"):
            eintraege.append((_("Fan, never let it stand still") if darf else
                              _("Fan, may stand still while it is cool"), "allow_stop"))

        def gewaehlt(rolle):
            if rolle == "allow_stop":
                self._kuehl_speichern(geraet.id, {kanal.id: {"allow_stop": None if darf else True}})
                return
            werte = {"role": rolle, "role_confirmed": True}
            if rolle != "fan":
                werte["allow_stop"] = None
            if einst["mode"] == "fixed":
                werte["duty"] = max(einst["duty"], self._kuehl_boden(geraet, kanal, rolle))
            self._kuehl_speichern(geraet.id, {kanal.id: werte})

        self.menue = Auswahl(geraet.anzeige(), self._kuehl_umbrechen([
            _("What is connected to {channel}?", channel=kanal.anzeige()), ""]), eintraege, gewaehlt,
            list(ROLLEN).index(kanal.rolle) if kanal.rolle in ROLLEN else 2)

    # ------------------------------------------------------------ identify: which fan belongs to a channel?

    def _identify_hindernis(self, geraet, kanal) -> str:
        """Why the test run is not possible, '' when it is."""
        if kanal.art not in ("auto_restore", "manual_only"):
            return _("the driver already says which speed belongs to this channel")
        if geraet.zeile.nur_gemeinsam:
            return _("this device switches all its fans together")
        if not kanal.schreibbar:
            return status.text("no_permission", "", geraet, kanal)
        if self.werte.dienst is None:
            from .. import dienstctl
            if dienstctl.starter() is None:
                return _("the cooling service is not installed, that needs {command} --install",
                         command=paths.programm(kurz=True))
        return ""

    def _identify_fragen(self, zeile):
        """The key I."""
        if zeile.art != "kanal" or self._kuehl_grund(zeile.geraet, zeile.kanal):
            return
        hindernis = self._identify_hindernis(zeile.geraet, zeile.kanal)
        if hindernis:
            self.melden(_("Finding out which fan reacts is not possible: {reason}", reason=hindernis), 10)
        elif self._unbestaetigt(zeile.geraet, zeile.kanal):
            zeile.geraet.messen()
            if not self._stoert(zeile.geraet):
                self._identify_ankuendigen(zeile.geraet, zeile.kanal)
        else:
            self._identify_starten(zeile.geraet, zeile.kanal)

    def _identify_ankuendigen(self, geraet, kanal, auftrag=None):
        """The test run already takes the channel over for a moment: what speaks against that is said before."""
        codes = {kanal.id: self._bedenken(geraet, kanal)}
        saetze = [_("Run {channel} on {device} at 100 % for a few seconds, to see which fan reacts?",
                    channel=kanal.anzeige(), device=geraet.anzeige()), _("After that the channel is given back.")]
        self._kuehl_bestaetigen(saetze + self._bedenken_saetze(geraet, codes), lambda: self._identify_starten(
            geraet, kanal, auftrag, "already_manual" in codes[kanal.id]))

    def _identify_starten(self, geraet, kanal, auftrag=None, manuell=False):
        vorher = self._kuehl_einst(geraet, kanal)["mode"]
        werte = {"mode": "identify", "since": None}
        if manuell:
            werte["accept_manual"] = True
        if not self._kuehl_speichern(geraet.id, {kanal.id: werte}):
            return
        menue = Auswahl(geraet.anzeige(), self._kuehl_umbrechen([
            _("{channel} runs at 100 % for a few seconds …", channel=kanal.anzeige()), ""]), [(_("Cancel"), None)],
            lambda _wert: self._identify_ende())
        self.menue = menue
        self.kuehl_test = {"geraet": geraet, "kanal": kanal, "auftrag": auftrag, "manuell": manuell, "menue": menue,
                           "vorher": vorher if vorher in config.VERWALTET else "auto", "seit": time.monotonic(),
                           "angenommen": False}

    def _identify_ende(self, tach=None):
        """The channel gets its old mode back; returns the finished request."""
        test, self.kuehl_test = self.kuehl_test, None
        if test is None:
            return None
        if self.menue is test["menue"]:
            self.menue = None
        werte = {"mode": test["vorher"], "since": None}
        if tach:
            werte["tach"] = tach
        if test["manuell"] and test["vorher"] == "auto":
            werte["accept_manual"] = None
        self._kuehl_speichern(test["geraet"].id, {test["kanal"].id: werte})
        return test

    def _identify_pruefen(self):
        """Looks whether the service has an answer."""
        test = self.kuehl_test
        if test is None:
            return
        geraet, kanal, dienst = test["geraet"], test["kanal"], self.werte.dienst or {}
        if tuple(dienst.get("applied") or ()) == tuple(config.marke()):
            test["angenommen"] = True
        grund, ergebnis = self._anwender_text if self.werte.dienst is None else None, None
        if test["angenommen"] and not grund:
            eintrag, antwort = status.kanal(dienst, geraet.id, kanal.id), dienst.get("identify")
            if eintrag.get("state") not in (None, "ok"):
                grund = status.text(eintrag.get("code"), eintrag.get("detail"), geraet, kanal)
            elif isinstance(antwort, dict) and (antwort.get("device"), antwort.get("channel")) == (geraet.id, kanal.id):
                ergebnis = antwort
        if ergebnis is None and not grund:
            if time.monotonic() - test["seit"] < IDENTIFY_FRIST:
                return
            grund = _("the cooling service did not answer")
        tach = ergebnis.get("tach") if ergebnis else None
        tach = tach if isinstance(tach, int) else None
        self._identify_ende(tach)
        if grund:
            text = _("Finding out which fan reacts is not possible: {reason}", reason=grund)
        elif tach:
            text = _("{channel} drives the fan measured as {fan}.", channel=kanal.anzeige(), fan=_("Fan {n}", n=tach))
        else:
            text = _("No measured speed reacted to {channel}.", channel=kanal.anzeige())
        self._identify_weiter(test, text, bool(tach))

    def _identify_weiter(self, test, text, gefunden):
        geraet, kanal, auftrag = test["geraet"], test["kanal"], test["auftrag"]
        self.melden(text, 15)

        def weiter():
            if auftrag is not None:
                auftrag.gefunden[kanal.id] = text
                self._rollen_fragen(auftrag)

        def benannt(name):
            self._name_speichern(geraet, kanal, name)
            weiter()

        if gefunden and not kanal.eigenname:
            self.eingabe = Eingabe(_("Name for {channel}, or leave it empty", channel=kanal.anzeige()), "",
                                   fertig=benannt, abbruch=weiter)
        else:
            weiter()

    # ------------------------------------------------------------ the list

    def _kuehl_versteckt(self, geraet, kanal) -> bool:
        """A connector without a fan of its own. What the settings mention always shows."""
        if (kanal.rolle == "flow" or kanal.eigenname or self._kuehl_einst(geraet, kanal)["mode"] != "auto"
                or geraet.backend != "hwmon"):
            return False
        return kanal.pumpentacho or not kanal.gesehen and any(k._rpm for k in geraet.kanaele)

    def _kuehl_zeilen(self) -> list:
        """Every line of the list. An open device header comes before its channels."""
        zeilen, da = [], set()
        for geraet in self.werte.kuehlung.geraete:
            da.add(geraet.id)
            kopf = Zeile("kopf", geraet.id, geraet)
            zeilen.append(kopf)
            versteckt = []
            for kanal in geraet.kanaele:
                if self._kuehl_versteckt(geraet, kanal) and not self.kuehl_alle:
                    versteckt.append(kanal)
                else:
                    zeilen.append(kopf._replace(art="kanal", kid=kanal.id, kanal=kanal))
            zeilen += self._kuehl_sonderzeilen(kopf)
            if versteckt:
                zeilen.append(kopf._replace(art="mehr", kid=len(versteckt), kanal=versteckt[0]))
        for gid in self.cfg["cooling"]["devices"]:
            if gid not in da and self._kuehl_verwaltet(gid):
                zeilen.append(Zeile("fehlt", gid))
        return zeilen

    def _kuehl_sonderzeilen(self, kopf) -> list:
        geraet, zeilen = kopf.geraet, []
        eigene = config.geraet(self.cfg, geraet.id)
        if geraet.backend == "liquidctl":
            kanaele = self._ablesung(geraet).get("channels")
            for name in sorted(kanaele) if isinstance(kanaele, dict) else ():
                if geraet.kanal(name) is None:
                    zeilen.append(kopf._replace(art="wert", kid=name))
            if geraet.familie.modul is not None:
                zeilen.append(kopf._replace(art="monitor"))
        if geraet.lcd:
            zeilen.append(kopf._replace(art="mode"))
            if (eigene.get("lcd") or {}).get("mode") not in (None, "off"):
                zeilen += [kopf._replace(art="brightness"), kopf._replace(art="rotation")]
        return zeilen

    def _kuehl_stoerungen(self, zeile) -> list:
        """What is wrong with this line, in plain words."""
        if zeile.art == "fehlt":
            return [_("This device is set up but not found. A makes cpuinfo forget its settings.")]
        if zeile.art == "monitor":
            if not config.geraet(self.cfg, zeile.gid)["monitor"]:
                return []
            name = "monitor"
            eintrag = ((self.werte.dienst or {}).get("devices") or {}).get(zeile.gid, {}).get("error")
        elif zeile.art == "mode":
            if not (config.geraet(self.cfg, zeile.gid).get("lcd") or {}).get("mode"):
                return []
            name, eintrag = "lcd", status.kanal(self.werte.dienst, zeile.gid, "lcd")
        elif zeile.art == "kanal":
            if self._kuehl_einst(zeile.geraet, zeile.kanal)["mode"] not in config.VERWALTET:
                return []
            name, eintrag = zeile.kid, status.kanal(self.werte.dienst, zeile.gid, zeile.kid)
        else:
            return []
        texte = []
        if (zeile.gid, name) not in self.kuehl_neu:
            if self.werte.dienst is None:
                texte.append(self.kuehl_ohne_dienst or _("The cooling service is not running."))
            elif isinstance(eintrag, dict) and eintrag.get("state") not in (None, "ok"):
                texte.append(status.text(eintrag.get("code"), eintrag.get("detail"), zeile.geraet, zeile.kanal))
        if zeile.art == "kanal" and zeile.geraet.backend == "hwmon" and not zeile.kanal.schreibbar and (
                not isinstance(eintrag, dict) or eintrag.get("code") != "no_permission"):
            texte.append(status.text("no_permission", "", zeile.geraet, zeile.kanal))
        return texte

    def _kuehl_hinweise(self, zeilen, wahl) -> list:
        """[(text, colour)] for the lines below the list: problems first, then what the selected line does."""
        texte, nur_lesen = [], self._kuehl_nur_lesen()
        if nur_lesen:
            texte.append((nur_lesen, self.warm))
        eigene = self._kuehl_stoerungen(wahl) if wahl else []
        if eigene:
            texte += [(f"{self._kuehl_zeilenname(wahl)}: {text}", self.warm | curses.A_BOLD) for text in eigene]
        else:
            for zeile in zeilen:
                fremde = self._kuehl_stoerungen(zeile)
                if fremde:
                    texte.append((f"{self._kuehl_zeilenname(zeile)}: {fremde[0]}", self.warm | curses.A_BOLD))
                    break
        if wahl:
            texte += [(text, 0) for text in self._kuehl_erklaerung(wahl)]
        return texte

    def _kuehl_erklaerung(self, zeile) -> list:
        """What the selected line does now, or why nothing can be done with it."""
        if zeile.art == "fehlt":
            return []
        geraet, kanal = zeile.geraet, zeile.kanal
        if zeile.art == "monitor":
            return [_("The cooling service reads this device over USB only when you switch it on here.")]
        if zeile.art == "mehr":
            return self._kuehl_grund(geraet, kanal)
        if zeile.art in ("mode", "brightness", "rotation"):
            return [_("Own picture: {command} --display FILE", command=paths.programm(kurz=True))]
        if kanal.pumpentacho:
            return [_("This connector only repeats the speed of the pump.")]
        gruende = self._kuehl_grund(geraet, kanal)
        if gruende:
            return gruende
        einst = self._kuehl_einst(geraet, kanal)
        if einst["mode"] in config.VERWALTET:
            return self._kurventext(geraet, kanal, einst)
        if kanal.art == "kurve_geraet":
            return [_("auto: cpuinfo leaves this channel alone. A curve that was set before stays in the cooler until "
                      "it loses power.")]
        if kanal.art == "manual_only":
            text = _("auto: cpuinfo leaves this channel alone; the device decides.")
        else:
            text = _("auto: the BIOS or the firmware controls this channel.")
        if geraet.zeile.nur_gemeinsam:
            text += " " + _("cpuinfo can only control all fans of this device together.")
        return [text]

    def _kurventext(self, geraet, kanal, einst) -> list:
        quelle = self._kuehl_quelle(geraet, kanal, einst) or "cpu"
        name, voll = uebersetze(QUELLEN[quelle]), kurven.voll_ab(quelle, self.werte.monitor.kritisch)
        if einst["mode"] == "fixed":
            return [_("Always {n} %, 100 % from {temp} °C on ({source})", n=einst["duty"], temp=voll, source=name)]
        punkte = [(t, max(p, kanal.min_duty)) for t, p in kurven.punkte(kanal.rolle, quelle, einst)]
        return [f"{name}:  " + "   ".join(f"{t}° {p} %" for t, p in punkte)]

    def _kuehl_zeilenname(self, zeile) -> str:
        if zeile.art == "kanal":
            return zeile.kanal.anzeige()
        if zeile.art == "wert":
            return _("Pump") if zeile.kid == "pump" else _("Fan {n}", n=zeile.kid[3:]) if zeile.kid[3:] else _("Fan")
        if zeile.art == "fehlt":
            name = zeile.gid.partition("@")[0]
            return (config.geraet(self.cfg, zeile.gid)["name"]
                    or treiber.anzeigename(treiber.nach_name(None, name), name))
        return {"mode": _("Display"), "brightness": _("Brightness"), "rotation": _("Rotation"),
                "monitor": _("Read values")}[zeile.art]

    def _kuehl_wert(self, zeile) -> str:
        """The setting of a line as it is shown."""
        if zeile.art == "kanal":
            if self._kuehl_grund(zeile.geraet, zeile.kanal):
                return ""
            einst = self._kuehl_einst(zeile.geraet, zeile.kanal)
            return {"preset": lambda: uebersetze(einst["preset"]), "fixed": lambda: f"{einst['duty']} %",
                    "identify": lambda: _("test")}.get(einst["mode"], lambda: _("auto"))()
        eigene = config.geraet(self.cfg, zeile.gid)
        if zeile.art == "monitor":
            return _("on") if eigene["monitor"] else _("off")
        lcd = eigene.get("lcd") or {}
        if zeile.art == "mode":
            return uebersetze(ANZEIGEN.get(lcd.get("mode"), ANZEIGEN[None]))
        return f"{lcd.get('brightness', 60)} %" if zeile.art == "brightness" else f"{lcd.get('rotation', 0)}°"

    # ------------------------------------------------------------ drawing the list

    def _geraetekasten(self, breite, platz) -> Kasten:
        """All devices; what does not fit scrolls with the selection. The lines about the selected one stay visible."""
        zeilen = self._kuehl_zeilen()
        waehlbar = [z for z in zeilen if z.art in WAEHLBAR]
        wahl = waehlbar[self._kuehl_stelle(waehlbar)] if waehlbar else None
        unten = [(teil, stil) for text, stil in self._kuehl_hinweise(zeilen, wahl)
                 for teil in textwrap.wrap(text, breite, break_on_hyphens=False)]
        unten = unten[:max(1, platz - 4)]
        unten += [("", 0)] * (min(2, max(1, platz - 4)) - len(unten))
        sichtbar, balken = self._kuehl_ausschnitt(zeilen, wahl, max(1, platz - 1 - len(unten)))
        spalten = self._kuehl_spaltenbreiten(zeilen, breite)
        bauer = [self._kuehl_kopf(z, breite) if z.art == "kopf" else self._kuehl_reihe(z, z is wahl, spalten, breite)
                 for z in sichtbar]
        if balken and bauer:
            bauer[0] = self._kuehl_mit_balken(bauer[0], breite, len(sichtbar), len(zeilen))
        bauer.append(lambda y, x: self.text(y, x, "─" * breite, self.linie))
        bauer += [lambda y, x, t=text, s=stil: self.text(y, x, t, s) if s else self.zahlen(y, x, t)
                  for text, stil in unten]
        return Kasten(("kühlung",), _("Fans and pumps"), [], [], bauer)

    def _kuehl_mit_balken(self, erste, breite, platz, anzahl):
        def zeichnen(y, x):
            erste(y, x)
            self.rollbalken(y, x + breite + 1, platz, anzahl, self.kuehl_oben)
        return zeichnen

    def _kuehl_ausschnitt(self, zeilen, wahl, platz):
        """(visible lines, there are more). The header of a device stays above its first visible line."""
        if len(zeilen) <= platz:
            self.kuehl_oben = 0
            return zeilen, False
        stelle = zeilen.index(wahl) if wahl else 0
        davor = int(platz > 1 and stelle > 0)       # room for the header above the selected line
        oben = min(self.kuehl_oben, max(0, stelle - davor))
        oben = max(oben, stelle - platz + 1)
        self.kuehl_oben = oben = max(0, min(oben, len(zeilen) - platz))
        sichtbar = zeilen[oben:oben + platz]
        if sichtbar[0].geraet is not None and sichtbar[0].art != "kopf" and sichtbar[0] is not wahl:
            sichtbar[0] = Zeile("kopf", sichtbar[0].gid, sichtbar[0].geraet)
        return sichtbar, True

    def _kuehl_spaltenbreiten(self, zeilen, breite) -> dict:
        """Widths from the longest texts; columns that a narrow window has no room for are missing."""
        namen = [len(self._kuehl_zeilenname(z)) for z in zeilen if z.art not in ("kopf", "mehr", "fehlt")]
        werte = [len(self._kuehl_wert(z)) for z in zeilen if z.art == "kanal"]
        werte += [len(uebersetze(name)) for name in (*config.PRESETS, "auto")]
        spalten = {"name": max(6, min(max(namen or [0]), breite - 26)), "wert": max(werte + [len("100 %")])}
        spalten["rpm"] = max([len("9999 ") + len(_("RPM"))] + [
            len(f"99999 {z.kanal.einheit or ''}") for z in zeilen if z.art == "kanal" and z.kanal.rolle == "flow"])
        rest = breite - spalten["name"] - spalten["wert"] - 9 - spalten["rpm"]
        quellen = max(len(uebersetze(name)) for name in QUELLEN.values()) + 1
        bemerkung = 2 + max(len(_("applying…")), len(_("read-only")))
        for name, noetig in (("duty", 7), ("quelle", quellen), ("rest", bemerkung)):
            if rest >= noetig:
                spalten[name] = noetig
                rest -= noetig
        return spalten

    def _kuehl_kopf(self, zeile, breite):
        geraet = zeile.geraet
        fluessig = self._kuehl_fluessig(geraet)
        teile = []
        if fluessig is not None:
            teile.append((f"{_('Liquid')} {zahl(fluessig)} °C", self.farbe(fluessig, WASSER)))
        if geraet.erprobt == "untested":
            teile.append((_("untested"), self.blass))
        teile.append(self._dienststand(geraet))
        name, platine = geraet.anzeige(), self.kuehl_platine if geraet.klasse == "board" else ""
        if any(g is not geraet and g.anzeige() == name for g in self.werte.kuehlung.geraete):
            platine = geraet.id.partition("@")[2]       # two of a kind: where each of them is plugged in

        def zeichnen(y, x):
            rechts, rand = x + breite, x + len(name) + 2
            for text, stil in reversed(teile):
                if rechts - len(text) < rand:
                    break
                rechts -= len(text)
                self.text(y, rechts, text, stil)
                rechts -= 3
            ende = self.text(y, x, name, curses.A_BOLD, x + breite)
            if platine and ende + 2 + len(platine) <= rechts:
                self.text(y, ende + 2, platine, self.blass)
        return zeichnen

    def _dienststand(self, geraet) -> tuple:
        """(text, colour) at the right end of a device header"""
        if not self._kuehl_verwaltet(geraet.id):
            frei = geraet.lcd or any(not self._kuehl_grund(geraet, k) for k in geraet.kanaele)
            return (_("not managed") if frei else _("monitoring only")), self.blass
        if any(gid == geraet.id for gid, _name in self.kuehl_neu):
            return _("service: applying…"), self.blass
        if self.werte.dienst is None:
            return _("service: not running"), self.warm
        eintrag = self.werte.dienst["devices"].get(geraet.id) or {}
        kanaele = eintrag.get("channels")
        alle = [*(kanaele.values() if isinstance(kanaele, dict) else ()), eintrag.get("lcd"), eintrag.get("error")]
        if any(isinstance(e, dict) and e.get("state") not in (None, "ok") for e in alle):
            return _("service: fault"), self.warm
        return _("service: ok"), self.blass

    def _kuehl_reihe(self, zeile, gewaehlt, spalten, breite):
        if zeile.art == "mehr":
            text = n_("{n} more connector, U shows it", "{n} more connectors, U shows them", zeile.kid)
            stil = self.auf(curses.A_BOLD, "wahl") if gewaehlt else self.blass
            return lambda y, x: self._kuehl_klickbar(y, x, breite, "u") or self.text(y, x + 1, f" {text} ", stil)
        name, wert = self._kuehl_zeilenname(zeile), "" if zeile.art in ("wert", "fehlt") else self._kuehl_wert(zeile)
        aenderbar = zeile.art not in ("wert", "fehlt") and wert != "" and not self._kuehl_nur_lesen()
        links = spalten["name"] if zeile.art != "fehlt" else max(spalten["name"], min(len(name), breite - 24))
        stoerung = bool(self._kuehl_stoerungen(zeile))
        wahl = zeile.gid, zeile.art, zeile.kid

        def zeichnen(y, x):
            grund = self.auf(curses.A_BOLD, "wahl") if gewaehlt else 0
            if zeile.art in WAEHLBAR:
                self._kuehl_klickbar(y, x, breite, ("kanal", wahl, 0))
            self.text(y, x, "!" if stoerung else " ", self.warm | curses.A_BOLD)
            pfeile = "◂▸" if gewaehlt and aenderbar else "  "
            kurz = name if len(name) <= links else name[:links - 1] + "…"
            anfang = self.text(y, x + 1, f" {kurz:<{links}}  ", grund or (0 if aenderbar else self.blass))
            ende = self.text(y, anfang, f"{pfeile[0]} {wert:<{spalten['wert']}} {pfeile[1]} ", grund)
            if gewaehlt and aenderbar:
                self.felder.append((y, anfang, 1, 2, ("kanal", wahl, -1)))
                self.felder.append((y, ende - 3, 1, 3, ("kanal", wahl, 1)))
            if zeile.art in ("kanal", "wert"):
                self._kuehl_messspalten(zeile, y, x, ende, spalten, breite)
            elif zeile.art == "fehlt":
                self.text(y, ende, status.text("not_found"), self.warm, x + breite)
        return zeichnen

    def _kuehl_klickbar(self, y, x, breite, ziel) -> None:
        self.felder.append((y, x, 1, breite, ziel))

    def _kuehl_messspalten(self, zeile, y, x, ende, spalten, breite):
        """Source, speed, duty and a remark, each right where the other lines have theirs."""
        geraet, kanal = zeile.geraet, zeile.kanal
        einst = self._kuehl_einst(geraet, kanal) if kanal else AUTO
        rpm, duty = self._kuehl_messwerte(geraet, kanal) if kanal else self._abgelesen(geraet, zeile.kid)
        if "quelle" in spalten:
            if einst["mode"] in config.VERWALTET:
                quelle = self._kuehl_quelle(geraet, kanal, einst)
                self.text(y, ende, uebersetze(QUELLEN[quelle]) if quelle else "", self.blass)
            ende += spalten["quelle"]
        einheit = _("RPM") if kanal is None or kanal.rolle != "flow" else kanal.einheit or ""
        self.zahlen(y, ende, f"{'--' if rpm is None else rpm} {einheit}".rstrip().rjust(spalten["rpm"]))
        ende += spalten["rpm"]
        if "duty" in spalten:
            self.zahlen(y, ende, ("" if duty is None else f"{duty:.0f} %").rjust(spalten["duty"]))
            ende += spalten["duty"]
        if "rest" in spalten and kanal is not None:
            bemerkung = passend([self._kuehl_bemerkung(geraet, kanal, einst)], x + breite - ende - 2)
            self.text(y, ende + 2, bemerkung, self.blass)

    def _kuehl_bemerkung(self, geraet, kanal, einst) -> str:
        if (geraet.id, kanal.id) in self.kuehl_neu:
            return _("applying…")
        if self._kuehl_grund(geraet, kanal):
            return _("read-only")
        rolle = einst.get("role") if einst.get("role_confirmed") else None
        if rolle in ROLLEN and kanal.id not in ("pump", "fan"):
            return f"({uebersetze(ROLLEN[rolle])})"
        return ""

    # ------------------------------------------------------------ overview and page

    def _drehzahlpaare(self) -> list:
        """(name, speed, duty) of the pumps, then of the fans that turned at some time"""
        kuehlung = self.werte.kuehlung
        paare, mehrere = [], len(kuehlung.geraete) > 1
        for geraet, kanal in kuehlung.pumpen() + kuehlung.luefter():
            rpm, duty = self._kuehl_messwerte(geraet, kanal)
            name = kanal.anzeige()
            if mehrere and geraet.klasse == "board" and not kanal.eigenname and not kanal.label:
                name = _("Board fan {n}", n=kanal.nr)
            paare.append((name, "" if rpm is None else f"{rpm:4} {_('RPM')}", "" if duty is None else f"{duty:.0f} %"))
        return paare

    def _sensorgruppen(self) -> list:
        """[(name, lowest, highest, limits or None, belongs to the storage)] of the board and drive temperatures"""
        gruppen = {}
        for sensor in self.werte.system.sensoren:
            if sensor.art == "temp" and sensor.wert is not None:
                gruppen.setdefault(sensor.name, []).append(sensor)
        liste = []
        for name, sensoren in gruppen.items():
            heissester = max(sensoren, key=lambda s: s.wert)
            warm = heissester.warm
            grenzen = None if warm is None else (warm, heissester.kritisch or warm + 10)
            liste.append((name, min(s.wert for s in sensoren), heissester.wert, grenzen,
                          heissester.laufwerk is not None or heissester.rolle in ("ram", "nvme", "ssd", "hdd")))
        return liste

    def kuehlung_kasten(self, breite):
        fluessig = self._fluessig_alle()
        paare = self._drehzahlpaare()
        for name, von, bis, _grenzen, _speicher in self._sensorgruppen():
            von, bis = round(von), round(bis)
            paare.append((name, f"{bis:4} °C" if von == bis else f"{von:4}-{bis} °C"))
        spalten = 3 if breite >= 76 else 2 if breite >= 60 else 1
        kurven_ = [] if fluessig is None or spalten == 1 else [self.temperaturkurve("liquid", "kühlung", WASSER)]
        angaben = [] if fluessig is None else [
            (f"{_('Liquid')} {zahl(fluessig)} °C", self.farbe(fluessig, WASSER))]
        return Kasten(("kühlung",), _("Cooling"), angaben, kurven_, self.raster(breite, spalten, paare), "5")

    def kuehlung_plan(self, platz):
        if self.kuehl_test is not None and self.menue is not self.kuehl_test["menue"]:
            self._identify_ende()           # Esc closed the window of the test run
        zeilen = self._kuehl_zeilen()
        liste = [lambda breite: self._geraetekasten(breite, platz)] if zeilen else []
        plan, fluessig = [], self._fluessig_alle()
        if liste and self.mass[1] < 150:    # one above the other: the list is what remains in a small window
            plan = [(0, *liste), (1, self.temperaturen_kasten)]
        else:
            plan = [(0, *liste, self.temperaturen_kasten)]
        plan.append((2, self.temperaturkasten()))
        if fluessig is not None:
            plan.append((2, self.kurvenkasten("kühlung", _("Liquid"), [
                (f"{zahl(fluessig)} °C", self.farbe(fluessig, WASSER))],
                self.temperaturkurve("liquid", "kühlung", WASSER))))
        return plan, [*self._kuehl_fuss(zeilen), ("l", "L", _("Full load"), 8), ("r", "R", _("Reset"), 9)]

    def _kuehl_fuss(self, zeilen) -> list:
        """The keys that do something for the selected line."""
        waehlbar = [z for z in zeilen if z.art in WAEHLBAR]
        if not waehlbar:
            return []
        wahl = waehlbar[self._kuehl_stelle(waehlbar)]
        tasten = [(curses.KEY_DOWN, "↑↓", _("Select"), 1)]
        mehr = [("u", "U", _("fewer") if self.kuehl_alle else _("all"), 6)] * (
            self.kuehl_alle or any(z.art == "mehr" for z in zeilen))
        if self._kuehl_nur_lesen():
            return tasten + mehr
        if wahl.art == "fehlt":
            return tasten + [("a", "A", _("Forget"), 1)] + mehr
        if wahl.art == "mehr":
            return tasten + mehr
        frei = wahl.art != "kanal" or not self._kuehl_grund(wahl.geraet, wahl.kanal)
        if frei:
            tasten += [(curses.KEY_RIGHT, "←→", _("Change"), 1), ("a", "A", _("auto"), 2)]
        if wahl.art == "kanal":
            if frei and wahl.kanal.art != "kurve_geraet":
                tasten += [("s", "S", _("Source"), 3), ("p", "P", _("Pump or fan"), 4), ("i", "I", _("Identify"), 5)]
            tasten.append(("n", "N", _("Name"), 6))
        return tasten + mehr

    def temperaturen_kasten(self, breite):
        """All temperatures side by side"""
        m, w = self.monitor, self.werte
        werte = [("CPU", m.temp, m.temp, "cpu", self.cpu_grenzen)]
        werte += [(f"GPU {nummer}" if len(w.gpus) > 1 else "GPU", g.temp, g.temp, "gpu",
                   None if g.heiss is None else (g.heiss - 10, g.heiss)) for nummer, g in enumerate(w.gpus)]
        fluessig = self._fluessig_alle()
        werte.append((_("Liquid"), fluessig, fluessig, "kühlung", WASSER))
        werte += [(name, von, bis, "speicher" if speicher else "kühlung", grenzen)
                  for name, von, bis, grenzen, speicher in self._sensorgruppen()]
        werte = [wert for wert in werte if wert[2] is not None]
        texte = [f"{grad(bis)} °C" + ("" if round(von) == round(bis) else "  " + _("from {temp}", temp=f"{von:.0f}"))
                 for _name, von, bis, _thema, _grenzen in werte]
        links = max([len(name) for name, *_rest in werte] or [0]) + 2
        rechts = max([len(text) for text in texte] or [0]) + 1

        def zeile(name, bis, thema, grenzen, text):
            stil = self.farbe(bis, grenzen or (999, 999))
            return lambda y, x: self.messzeile(y, x, breite, name, ((bis / 100, stil or self.stil(thema)),),
                                               text.ljust(rechts - 1), rechts, links)

        zeilen = [zeile(name, bis, thema, grenzen, text)
                  for (name, _von, bis, thema, grenzen), text in zip(werte, texte)]
        if not zeilen:
            return self.leerer_kasten("kühlung", _("Temperatures"), _("no temperature sensor"))(breite)
        return Kasten(("kühlung",), _("Temperatures"), [], [], zeilen)
