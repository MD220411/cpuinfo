"""Fan and pump curve presets and their interpolation."""
# i18n: done

from __future__ import annotations


# (role, source) -> name -> [(temperature in °C, percent)], linear in between, constant outside.
_LUEFTER_LUFT = {
    "quiet": [(40, 25), (60, 40), (75, 70), (85, 100)],
    "normal": [(40, 30), (55, 45), (70, 75), (80, 100)],
    "cool": [(35, 40), (50, 60), (65, 90), (75, 100)],
}
_PUMPE_LUFT = {
    "quiet": [(40, 60), (70, 80), (80, 100)],
    "normal": [(40, 70), (65, 90), (75, 100)],
    "cool": [(40, 85), (60, 100)],
}
PRESETS = {
    ("pump", "liquid"): {
        "quiet": [(20, 40), (30, 50), (40, 80), (45, 100)],
        "normal": [(20, 60), (30, 70), (40, 100)],
        "cool": [(20, 80), (30, 90), (35, 100)],
    },
    ("fan", "liquid"): {
        "quiet": [(20, 25), (30, 30), (40, 60), (50, 100)],
        "normal": [(20, 30), (30, 45), (40, 80), (45, 100)],
        "cool": [(20, 50), (30, 70), (40, 100)],
    },
    ("fan", "cpu"): _LUEFTER_LUFT, ("fan", "gpu"): _LUEFTER_LUFT, ("fan", "max"): _LUEFTER_LUFT,
    ("pump", "cpu"): _PUMPE_LUFT, ("pump", "gpu"): _PUMPE_LUFT, ("pump", "max"): _PUMPE_LUFT,
}
VOLL_AB = 50                    # from this liquid temperature on always 100 %, also with a fixed duty
KRAKEN_GRAD = range(20, 60)     # the device stores one duty for each of these liquid temperatures


def punkte(rolle, quelle, einst) -> list:
    """Curve points of a channel. einst: its settings ({'mode': 'fixed', 'duty': 60}, {'mode': 'preset', …}),
    or just a preset name or a number. Every role except 'fan' uses the pump rows, the safer choice."""
    if isinstance(einst, dict):
        einst = einst.get("duty") if einst.get("mode") == "fixed" else einst.get("preset")
    if isinstance(einst, (int, float)):
        return [(KRAKEN_GRAD[0], einst)]
    tabelle = PRESETS[("fan" if rolle == "fan" else "pump", quelle)]
    return list(tabelle.get(einst) or tabelle["normal"])


def duty(punkte, temp) -> int:
    """Percent at a temperature: linear between the points, the first and last value outside of them."""
    if temp <= punkte[0][0]:
        return round(punkte[0][1])
    for (t1, p1), (t2, p2) in zip(punkte, punkte[1:]):
        if temp <= t2:
            return round(p1 + (p2 - p1) * (temp - t1) / (t2 - t1))
    return round(punkte[-1][1])


def voll_ab(quelle, monitor_kritisch=None) -> int:
    """Temperature from which a channel runs at 100 % whatever its curve says."""
    if quelle == "liquid":
        return VOLL_AB
    if quelle == "gpu" or monitor_kritisch is None:
        return 85
    return int(min(monitor_kritisch - 10, 85))      # 'cpu' and 'max'


def kurve_kraken(rolle, einst) -> list:
    """The 40 duties for 20 to 59 °C of liquid that the Kraken family stores and then follows on its own."""
    liste = punkte(rolle, "liquid", einst)
    return [100 if grad >= VOLL_AB else duty(liste, grad) for grad in KRAKEN_GRAD]
