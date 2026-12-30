"""Graphics use per process, from the fdinfo files of DRM clients (Documentation/gpu/drm-usage-stats.rst)."""
# i18n: done

from __future__ import annotations

import os

from .. import host, paths
from ..sysfs import ZAEHLER
from . import basis


NEU_SUCHEN = 10.0       # seconds after which the open files of a known client are listed again
NICHTS_GEFUNDEN = 60.0  # … and those of a process without any graphics file
PUFFER = 8192           # one read returns the whole text
EINHEIT = {b"KiB": 1024, b"MiB": 1048576, b"GiB": 1073741824}


def lies_text(roh):
    """Parsed fdinfo of a DRM client, None when the file is not one.

    {'pdev': str or None, 'client': str or None, 'ns': {engine: ns}, 'zyklen': {engine: (busy, total)},
     'anzahl': {engine: capacity}, 'speicher': {region: resident bytes}}"""
    if b"drm-driver:" not in roh:
        return None
    pdev = client = None
    ns, belegt, gesamt, anzahl, speicher, alt = {}, {}, {}, {}, {}, {}
    for zeile in roh.split(b"\n"):
        if not zeile.startswith(b"drm-"):
            continue
        name, _, wert = zeile[4:].partition(b":")
        if name == b"pdev":
            pdev = wert.strip().decode("ascii", "replace")
            continue
        if name == b"client-id":
            client = wert.strip().decode("ascii", "replace")
            continue
        teile = wert.split()
        if not teile or not teile[0].isdigit():
            continue
        zahl, name = int(teile[0]), name.decode("ascii", "replace")
        if name.startswith("engine-capacity-"):
            anzahl[name[16:]] = max(1, zahl)
        elif name.startswith("engine-"):
            ns[name[7:]] = zahl
        elif name.startswith("cycles-"):
            belegt[name[7:]] = zahl
        elif name.startswith("total-cycles-"):
            gesamt[name[13:]] = zahl
        elif name.startswith(("resident-", "memory-")):
            art, _, region = name.partition("-")
            ziel = speicher if art == "resident" else alt
            ziel[region] = zahl * EINHEIT.get(teile[1] if len(teile) > 1 else b"", 1)
    alt.update(speicher)            # drm-memory-* is the older name of drm-resident-*
    return {"pdev": pdev, "client": client, "ns": ns, "anzahl": anzahl, "speicher": alt,
            "zyklen": {m: (n, gesamt[m]) for m, n in belegt.items() if m in gesamt}}


class _Pid:
    """What is known about one process."""
    __slots__ = ("start", "fds", "naechstes")

    def __init__(self, start, fds, naechstes):
        self.start, self.fds, self.naechstes = start, fds, naechstes    # fds: [(fd, Gpu)]


class _Client:
    """Counters of one DRM client at its last reading."""
    __slots__ = ("pid", "zeit", "ns", "zyklen", "prozent")

    def __init__(self):
        self.pid, self.zeit, self.ns, self.zyklen, self.prozent = None, None, {}, {}, {}


class FdinfoScanner:
    """Finds the processes that use a graphics card and measures them.

    entdecken() with the processes of every scan, then messen(). Only processes of the own user can be read
    (root: all). A client that several processes share (forked children, passed descriptors) counts once."""

    def __init__(self, gpus: list):
        self.gpus = [g for g in gpus if g.hat_fdinfo]
        self._nach_minor = {minor: g for g in self.gpus for minor in g.minoren}
        self._pids = {}         # pid -> _Pid
        self._clients = {}      # (Gpu.id, client id) -> _Client

    def noetig(self, bedarf: set) -> bool:
        """True when somebody looks at the result: the GPU columns, the GPU page ('gpu_prozesse', 'gpu_detail'),
        or a GPU box ('gpu') of a card whose utilisation depends on it."""
        if not self.gpus:
            return False
        if "gpu_prozesse" in bedarf or "gpu_detail" in bedarf:
            return True
        return "gpu" in bedarf and any(g.braucht_fdinfo and not g.schlaeft for g in self.gpus)

    # ------------------------------------------------------------ which processes

    def entdecken(self, pids) -> None:
        """pids: iterable of (pid, start time, uid) of all running processes. Lists the open files of new ones."""
        if not self.gpus:
            return
        jetzt, eigene = basis.uhr(), host.uid()
        lebend = set()
        for pid, start, uid in pids:
            if eigene not in (0, uid):
                continue
            lebend.add(pid)
            bekannt = self._pids.get(pid)
            if bekannt is not None and bekannt.start == start and jetzt < bekannt.naechstes:
                continue
            neu = bekannt is None or bekannt.start != start
            fds = self._suche(pid)
            if fds is None:                 # not ours to read (setuid, sandboxed); it stays that way
                self._pids[pid] = _Pid(start, [], float("inf"))
                continue
            # The first repetition is spread over 20 s, so that not all processes are listed in the same scan.
            warten = NEU_SUCHEN if fds else NICHTS_GEFUNDEN - (pid % 20 if neu else 0)
            self._pids[pid] = _Pid(start, fds, jetzt + warten)
            alte = set() if neu else {id(g) for _, g in bekannt.fds}
            for gpu in {id(g): g for _, g in fds}.values():
                if id(gpu) not in alte:
                    gpu.wecke_takt()        # somebody opened the card: look at it every second again
        for pid in [p for p in self._pids if p not in lebend]:
            del self._pids[pid]

    def _suche(self, pid):
        """[(fd, Gpu)] of the open DRM files of a process; None when it must not be read."""
        ordner = f"{paths.PROC}/{pid}/fd"
        try:
            fds = os.listdir(ordner)
        except PermissionError:
            return None
        except OSError:
            return []
        gefunden = []
        for fd in fds:
            try:
                # readlink first: a stat would go to the file itself and may block on a dead network mount
                if "/dri/" not in os.readlink(f"{ordner}/{fd}"):
                    continue
            except OSError:
                continue
            minor = host.ist_drm_fd(pid, fd)
            if minor in self._nach_minor:
                gefunden.append((fd, self._nach_minor[minor]))
        gefunden.sort(key=lambda paar: (len(paar[0]), paar[0]))
        return gefunden

    # ------------------------------------------------------------ measuring

    @staticmethod
    def _lies(pid, fd) -> bytes:
        ZAEHLER["open"] += 1
        griff = os.open(f"{paths.PROC}/{pid}/fdinfo/{fd}", os.O_RDONLY | os.O_CLOEXEC)
        try:
            return os.read(griff, PUFFER)
        finally:
            os.close(griff)

    def messen(self) -> None:
        """Reads every known client once and hands the result to the cards."""
        gpus = [g for g in self.gpus if g.fdinfo_erlaubt()]     # a sleeping or resting card is not touched
        for gpu in self.gpus:
            if gpu.schlaeft:
                for schluessel in [s for s in self._clients if s[0] == gpu.id]:
                    del self._clients[schluessel]
        if not gpus:
            return
        gelesen = {}                # (Gpu.id, client id) -> [(pid, parsed text, time)]
        for pid in sorted(self._pids):
            eintrag, eigene, behalten = self._pids[pid], set(), []
            for fd, gpu in eintrag.fds:
                if gpu not in gpus:
                    behalten.append((fd, gpu))
                    continue
                try:
                    daten = lies_text(self._lies(pid, fd))
                except OSError:
                    daten = None
                if daten is None:           # closed, or the number now belongs to another file
                    eintrag.naechstes = 0.0
                    continue
                schluessel = gpu.id, daten["client"] or f"{pid}/{fd}"
                if schluessel in eigene:    # a duplicate inside the process: not read again before the next search
                    continue
                eigene.add(schluessel)
                behalten.append((fd, gpu))
                gelesen.setdefault(schluessel, []).append((pid, daten, basis.uhr()))
            eintrag.fds = behalten

        je_gpu = {gpu.id: ({}, []) for gpu in gpus}         # Gpu.id -> ({pid: [share, ...]}, [share, ...])
        nach_id = {gpu.id: gpu for gpu in gpus}
        for schluessel, funde in gelesen.items():
            client = self._clients.get(schluessel)
            if client is None:
                client = self._clients[schluessel] = _Client()
            pid, daten, zeit = next((f for f in funde if f[0] == client.pid), funde[0])
            client.pid = pid
            anteil = self._anteil(nach_id[schluessel[0]], client, daten, zeit)
            je_pid, alle = je_gpu[schluessel[0]]
            je_pid.setdefault(pid, []).append(anteil)
            alle.append(anteil)
        for schluessel in [s for s in self._clients if s[0] in je_gpu and s not in gelesen]:
            del self._clients[schluessel]
        for gpu in gpus:
            je_pid, alle = je_gpu[gpu.id]
            prozesse = {pid: (_summe([a[0] for a in anteile], 100.0), _summe([a[3] for a in anteile]),
                              "+".join(sorted({art for a in anteile for art in a[4]})))
                        for pid, anteile in je_pid.items()}
            laden, decoder, encoder = (_summe([a[n] for a in alle], 100.0) for n in range(3))
            gpu.fdinfo_setzen(prozesse, *(None if w is None else round(w) for w in (laden, decoder, encoder)),
                              _summe([a[3] for a in alle]))

    @staticmethod
    def _anteil(gpu, client, daten, zeit) -> tuple:
        """(load %, decoder %, encoder %, bytes, kinds) of one client; percent is None at its first reading."""
        prozent = {}
        alt_zeit, dauer = client.zeit, None
        if alt_zeit is not None:
            dauer = zeit - alt_zeit
        for motor, zahl in daten["ns"].items():
            if motor in daten["zyklen"]:
                continue                                # the card's own clock is more exact
            vorher = client.ns.get(motor)
            zahl = max(zahl, vorher or 0)               # counters may step back for a moment; keep the larger value
            client.ns[motor] = zahl
            if dauer is not None and dauer > 0:         # an engine that appears later started from zero
                prozent[motor] = (zahl - (vorher or 0)) / 1e7 / dauer / daten["anzahl"].get(motor, 1)
        for motor, (belegt, gesamt) in daten["zyklen"].items():
            vorher = client.zyklen.get(motor)
            if vorher is not None:
                belegt = max(belegt, vorher[0])
                if gesamt > vorher[1]:
                    prozent[motor] = (100 * (belegt - vorher[0]) / (gesamt - vorher[1])
                                      / daten["anzahl"].get(motor, 1))
            client.zyklen[motor] = belegt, max(gesamt, vorher[1] if vorher else 0)
        client.zeit = zeit
        prozent = {motor: max(0.0, min(100.0, wert)) for motor, wert in prozent.items()}
        if gpu.LADEN is None:           # unknown driver: its engines work side by side, the busiest one counts
            laden = max(prozent.values()) if prozent else None
        else:
            laden = _summe([prozent.get(m) for m in gpu.LADEN], 100.0)
            if laden is None and prozent:
                laden = 0.0
        stand = dict(client.ns)
        stand.update({m: z[0] for m, z in client.zyklen.items()})
        arten = set()
        for motor, zahl in stand.items():
            if zahl and (gpu.LADEN is None or motor in gpu.LADEN):
                arten.add("C" if motor in gpu.COMPUTE else "G")
        return (laden, _summe([prozent.get(m) for m in gpu.FD_DECODER], 100.0),
                _summe([prozent.get(m) for m in gpu.FD_ENCODER], 100.0),
                gpu.fdinfo_speicher(daten["speicher"]), arten)


def _summe(werte, hoechstens=None):
    """Sum of the known values, None when there is none."""
    bekannt = [w for w in werte if w is not None]
    if not bekannt:
        return None
    return sum(bekannt) if hoechstens is None else min(hoechstens, sum(bekannt))
