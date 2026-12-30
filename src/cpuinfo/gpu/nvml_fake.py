"""Fixture stand-in for the Nvml adapter of gpu/nvidia.py: answers from fake/nvml.json, without ctypes."""
# i18n: done

from __future__ import annotations

import json

# fake/nvml.json:
#   {"driver": "580.95.05", "cuda": 13000,
#    "gpus": [{"bdf": "0000:01:00.0", "name": "NVIDIA GeForce RTX 3060",
#              "clock": [gpu MHz, memory MHz], "clock_max": [..., ...],
#              "temp": 45, "temp_threshold": 93, "util": [gpu %, memory %], "memory": [used, total] (bytes),
#              "power_mw": 30000, "power_limit_mw": 170000, "power_range_mw": [min, max],
#              "power_default_mw": 170000, "pstate": 8,
#              "fans": [[rpm or null, percent or null], ...]   or   "fan_pct": 30, "fan_rpm": 1200,
#              "pcie": [generation, width], "pcie_max": [generation, width],
#              "pcie_fields": {"197": sent bytes, "198": received bytes, "94": replay count},
#              "pcie_throughput": [sent KB/s, received KB/s], "encoder": 0, "decoder": 0,
#              "throttle": bit mask, "energy_mj": 123456,
#              "processes": [{"pid": 1, "vram": bytes or null, "type": "C" | "G" | "C+G", "util": 12}]}]}
# A missing key means "this card cannot tell". Without "bdf" an entry answers for the card at the same position
# in the order of the first questions (snapshots of a single card).


def _paar(werte):
    return tuple(werte) if isinstance(werte, list) and len(werte) == 2 and None not in werte else None


class NvmlFake:
    """Same interface as nvidia.Nvml. Tests change .karten[n][key] and read .aufrufe."""

    def __init__(self, datei):
        try:
            with open(datei, encoding="utf-8") as quelle:
                daten = json.load(quelle)
        except (OSError, ValueError):
            daten = {}
        self.daten = daten if isinstance(daten, dict) else {}
        karten = self.daten.get("gpus")
        self.karten = [k for k in karten if isinstance(k, dict)] if isinstance(karten, list) else []
        self.aufrufe = 0        # every question to a card counts
        self._zugeteilt = {}    # address -> entry without "bdf"
        cuda = self.daten.get("cuda")
        self.treiber = self.daten.get("driver")
        self.cuda = f"{cuda // 1000}.{cuda % 1000 // 10}" if isinstance(cuda, int) else None

    def geraet(self, bdf):
        self.aufrufe += 1
        for karte in self.karten:
            if karte.get("bdf") == bdf:
                return NvmlGeraetFake(self, karte)
        if bdf not in self._zugeteilt:
            frei = [k for k in self.karten if "bdf" not in k and not any(k is v for v in self._zugeteilt.values())]
            if not frei:
                return None
            self._zugeteilt[bdf] = frei[0]
        return NvmlGeraetFake(self, self._zugeteilt[bdf])

    def geraete(self) -> list:
        self.aufrufe += 1
        return [NvmlGeraetFake(self, karte) for karte in self.karten]


class NvmlGeraetFake:
    """Same interface as nvidia.NvmlGeraet."""

    def __init__(self, nvml, karte):
        self._nvml, self._karte = nvml, karte

    def _hole(self, schluessel):
        self._nvml.aufrufe += 1
        return self._karte.get(schluessel)

    def _watt(self, schluessel):
        wert = self._hole(schluessel)
        return None if wert is None else wert / 1000

    def name(self):
        return self._hole("name")

    def bdf(self):
        return self._hole("bdf")

    def auslastung(self):
        return _paar(self._hole("util"))

    def speicher(self):
        return _paar(self._hole("memory"))

    def temperatur(self):
        return self._hole("temp")

    def schwelle(self):
        return self._hole("temp_threshold")

    def watt(self):
        return self._watt("power_mw")

    def watt_grenze(self):
        return self._watt("power_limit_mw")

    def watt_bereich(self):
        werte = _paar(self._hole("power_range_mw"))
        return None if werte is None else (werte[0] // 1000, werte[1] // 1000)

    def watt_standard(self):
        wert = self._hole("power_default_mw")
        return None if wert is None else wert // 1000

    def takt(self):
        return tuple((self._hole("clock") or [None, None])[:2])

    def takt_max(self):
        return tuple((self._hole("clock_max") or [None, None])[:2])

    def stufe(self):
        return self._hole("pstate")

    def luefter(self) -> list:
        liste = self._hole("fans")
        if isinstance(liste, list):
            return [tuple(einer) for einer in liste]
        rpm, prozent = self._karte.get("fan_rpm"), self._karte.get("fan_pct")
        return [] if rpm is None and prozent is None else [(rpm, prozent)]

    def pcie(self):
        return _paar(self._hole("pcie"))

    def pcie_max(self):
        return _paar(self._hole("pcie_max"))

    def pcie_felder(self, nummern=(197, 198, 94)) -> dict:
        stand = self._hole("pcie_fields") or {}
        return {n: stand[str(n)] & 0xFFFFFFFF for n in nummern if isinstance(stand.get(str(n)), int)}

    def pcie_durchsatz(self):
        werte = _paar(self._hole("pcie_throughput"))
        return None if werte is None else (werte[1] * 1024, werte[0] * 1024)

    def drossel(self):
        return self._hole("throttle")

    def video(self):
        self._nvml.aufrufe += 1
        return self._karte.get("encoder"), self._karte.get("decoder")

    def energie(self):
        return self._watt("energy_mj")

    def prozesse(self) -> dict:
        liste = self._hole("processes")
        prozesse = {}
        for p in liste if isinstance(liste, list) else []:
            if isinstance(p, dict) and isinstance(p.get("pid"), int):
                vram, prozent = p.get("vram"), p.get("util")
                prozesse[p["pid"]] = (float(prozent) if isinstance(prozent, (int, float)) else 0.0,
                                      vram if isinstance(vram, int) else None, str(p.get("type", "")))
        return prozesse
