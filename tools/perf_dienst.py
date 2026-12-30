"""The service process of 'perf.py service-offline': service._laufen() with a Kraken whose USB connection is replaced.

    python3 perf_dienst.py off|cpu public|fast DIRECTORY-WITH-LIQUIDCTL        (CPUINFO_ROOT names the fixture)"""

from __future__ import annotations

import os
import sys

GERAET = "kraken2023@usb-1e71:300e#e0e3901d"
SERIE = "0"


class Hid:
    """Answers like the interface that takes the commands of a Kraken 2023 with firmware 2.x."""
    vendor_id, product_id, serial_number, address = 0x1E71, 0x300E, SERIE, "none"
    release_number, bus, port, path = 0x200, "none", None, b"none"

    def __init__(self):
        self.antwort = [0] * 64

    def open(self):
        pass

    close = clear_enqueued_reports = open

    def write(self, daten):
        self.antwort = [daten[0] + 1, daten[1], *[0] * 62]
        if daten[0] == 0x10:
            self.antwort[0x11:0x14] = [2, 0, 0]     # firmware version
        elif daten[0] == 0x30:
            self.antwort[0x18] = 60                 # brightness; the orientation is 0
        return len(daten)

    def read(self, laenge):
        return self.antwort[:laenge]


class Bulk:
    """Takes the pictures. PyUSB turns every list into an array first: that is part of the cost."""
    serial_number = SERIE

    def open(self):
        pass

    release = close = open

    def write(self, _endpunkt, daten):
        from usb import _interop
        return len(_interop.as_array(daten))


def ersetze_usb(ordner) -> None:
    """After this no function of liquidctl can reach a device."""
    sys.path.insert(0, ordner)
    from liquidctl.driver import kraken3, usb

    class Keine:
        @staticmethod
        def enumerate(*_args, **_kwargs):
            return [Bulk()]

    kraken3.PyUsbDevice = usb.PyUsbDevice = usb.HidapiDevice = Keine

    def finde(**_kwargs):
        passend = [eintrag for eintrag in kraken3.KrakenZ3._MATCHES if eintrag[1] == Hid.product_id]
        return [kraken3.KrakenZ3(Hid(), name, **werte) for _vid, _pid, name, werte in passend]

    kraken3.KrakenZ3.find_supported_devices = staticmethod(finde)


def main() -> int:
    if not os.environ.get("CPUINFO_ROOT"):
        raise SystemExit("perf_dienst: only for a fixture")
    anzeige, weg, ordner = sys.argv[1:]
    from cpuinfo import config, paths, service
    if not paths.FAKE:
        raise SystemExit("perf_dienst: only for a fixture")

    def stelle(cfg):
        cfg["cooling"]["devices"][GERAET] = {"channels": {"pump": {"mode": "preset", "preset": "cool"},
                                                          "fan": {"mode": "preset", "preset": "normal"}}}
        if anzeige != "off":
            cfg["cooling"]["devices"][GERAET]["lcd"] = {"mode": anzeige}
    config.aendern(stelle)
    if anzeige != "off":
        ersetze_usb(ordner)
        from cpuinfo.cooling import lcd
        lcd.SCHNELLWEG = weg == "fast"
    signale = service._Signale()
    return service._laufen(signale, False)


if __name__ == "__main__":
    sys.exit(main())
