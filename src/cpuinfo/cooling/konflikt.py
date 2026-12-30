"""Finds other running programs that control fans or talk to the same cooler."""
# i18n: done

from __future__ import annotations

from .. import host

# Process names as in /proc/<pid>/comm, where the kernel cuts them to 15 characters ('coolercontrol-l' is
# coolercontrol-liqctld). Background services only: a tool that is started once by hand is no conflict.
FREMDE = {"fancontrol", "thinkfan", "coolercontrold", "coolercontrol-l", "liqctld", "fan2go",
          "nbfc_service", "nbfc", "openrgb"}
HWMON = FREMDE - {"openrgb"}                    # openrgb sets lights and never touches a pwm attribute
# Two programs that talk to one USB cooler at the same time break its numbered protocol.
USB = {"coolercontrold", "coolercontrol-l", "liqctld", "openrgb"}


def fremde(geraet=None, lcd=False) -> list:
    """[(pid, comm)] of running programs that may drive this device (modell.Geraet).

    None: any device. lcd=True: programs that may use the display of the device."""
    if lcd or (geraet is not None and geraet.backend == "liquidctl"):
        namen = USB
    else:
        namen = FREMDE if geraet is None else HWMON
    return host.prozesse_namens(namen)
