"""Self-update from the GitHub releases; the only module that uses the network, and only when the user asks."""
# i18n: done

from __future__ import annotations

import hashlib
import io
import os
import re
import shutil
import sys
import tempfile
import time

from .. import host, i18n, paths
from .._version import REPO, __version__
from ..i18n import _
from . import gemein
from .gemein import frage, option, vergleiche, zeige

GRENZE_SUMMEN = 64 * 1024            # SHA256SUMS is a few hundred bytes
GRENZE_ARCHIV = 32 * 1024 * 1024     # the archive is well below 2 MiB
ZEITLIMIT = 15                       # seconds per connection and per read
BLOCK = 64 * 1024

_ZEILE = re.compile(r"([0-9a-f]{64}) [ *](cpuinfo\.pyz|cpuinfo-([0-9]+(?:\.[0-9]+){1,3})\.pyz)")
_VERSION = re.compile(rb"^__version__\s*=\s*[\"']([^\"'\r\n]{1,64})[\"']\s*$", re.M)


class Fehler(Exception):
    """code: 'offline', 'no_release', 'bad_sums', 'too_large', 'insecure', 'mismatch' or 'bad_archive'."""

    def __init__(self, code, detail=""):
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code, self.detail = code, detail

    def text(self) -> str:
        if self.code == "no_release":
            return _("No release has been published yet.")
        if self.code == "bad_sums":
            return _("The checksum list of the release is damaged or incomplete.")
        if self.code == "too_large":
            return _("The download is larger than expected and was stopped.")
        if self.code == "insecure":
            return _("The server redirected to an address without HTTPS. Nothing was downloaded from there.")
        if self.code == "mismatch":
            return _("The downloaded file does not match its checksum and was deleted. {detail}", detail=self.detail)
        if self.code == "bad_archive":
            return _("The downloaded file is not the expected cpuinfo release and was deleted.")
        return _("The release page cannot be reached: {detail}", detail=self.detail)


# ---------------------------------------------------------------- addresses

def basis() -> str:
    return "https://github.com/" + REPO + "/releases"


def _summen_url() -> str:
    return basis() + "/latest/download/SHA256SUMS"      # GitHub redirects to the newest release


def _archiv_url(version) -> str:
    """The archive of exactly the release whose checksum list was read."""
    return f"{basis()}/download/v{version}/cpuinfo-{version}.pyz"


def installationsbefehl() -> str:
    """The one-line installation of the README, for the download program that is there."""
    url = basis() + "/latest/download/cpuinfo.pyz"
    laden = "wget -O" if shutil.which("wget") and not shutil.which("curl") else "curl -fL -o"
    return f"{laden} cpuinfo.pyz {url} && python3 cpuinfo.pyz --install"


# ---------------------------------------------------------------- transport

def _nur_https():
    """Redirect handler that never leaves HTTPS."""
    import urllib.request

    class NurHttps(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            if not newurl.lower().startswith("https://"):
                raise Fehler("insecure", newurl)
            return super().redirect_request(req, fp, code, msg, headers, newurl)
    return NurHttps()


def oeffner():
    """The default opener: callable (url, timeout) -> response. Certificates are always checked."""
    if paths.FAKE:
        def gesperrt(url, timeout):
            raise Fehler("offline", "fixture root")
        return gesperrt
    try:
        import ssl
        import urllib.request
        https = urllib.request.HTTPSHandler(context=ssl.create_default_context())
    except (ImportError, AttributeError):       # a Python that was built without OpenSSL
        raise Fehler("offline", _("this Python has no HTTPS support")) from None
    bau = urllib.request.build_opener(https, _nur_https())
    bau.addheaders = [("User-Agent", f"cpuinfo/{__version__}"), ("Accept", "application/octet-stream")]

    def oeffne(url, timeout):
        if not url.startswith("https://"):
            raise Fehler("insecure", url)
        return bau.open(url, timeout=timeout)
    return oeffne


def lade(url, ziel, oeffne, grenze) -> str:
    """Streams url into the open file ziel and returns the SHA-256 of what arrived. Raises Fehler."""
    summe, menge, antwort = hashlib.sha256(), 0, None
    try:
        antwort = oeffne(url, ZEITLIMIT)
        if not str(antwort.geturl()).lower().startswith("https://"):
            raise Fehler("insecure", str(antwort.geturl()))
        while True:
            block = antwort.read(BLOCK)
            if not block:
                return summe.hexdigest()
            menge += len(block)
            if menge > grenze:
                raise Fehler("too_large", url)
            summe.update(block)
            try:
                ziel.write(block)
            except OSError as problem:          # our disk, not the network
                raise _Platte(problem) from None
    except (Fehler, _Platte):
        raise
    except Exception as problem:                # urllib, http.client, ssl and socket have many kinds
        if getattr(problem, "code", None) == 404:
            raise Fehler("offline", "HTTP 404") from None
        raise Fehler("offline", str(getattr(problem, "reason", "") or problem) or type(problem).__name__) from None
    finally:
        try:
            if antwort is not None:
                antwort.close()
        except Exception:                       # noqa: closing a broken connection
            pass


class _Platte(Exception):
    """Carries an OSError of the local disk past the handling of network errors."""


def neueste(oeffne) -> tuple:
    """(version, sha256) of the latest release. Raises Fehler."""
    puffer = io.BytesIO()
    try:
        lade(_summen_url(), puffer, oeffne, GRENZE_SUMMEN)
    except Fehler as problem:
        if problem.detail == "HTTP 404":
            raise Fehler("no_release") from None
        raise
    try:
        zeilen = puffer.getvalue().decode("ascii").split("\n")
    except UnicodeDecodeError:
        raise Fehler("bad_sums", "not ASCII") from None
    if zeilen[-1] == "":
        zeilen.pop()
    versionen, stabil = [], []
    for zeile in zeilen:
        treffer = _ZEILE.fullmatch(zeile)
        if treffer is None:
            raise Fehler("bad_sums", "unexpected line")
        if treffer[3]:
            versionen.append((treffer[3], treffer[1]))
        else:
            stabil.append(treffer[1])
    if len(versionen) != 1 or any(summe != versionen[0][1] for summe in stabil):
        raise Fehler("bad_sums", "ambiguous")
    return versionen[0]


# ---------------------------------------------------------------- --check-update

@gemein.befehl
def pruefen(opt=None, oeffne=None) -> int:
    """--check-update: 0 up to date, 3 update available, 1 error."""
    try:
        neu, _summe = neueste(oeffne or oeffner())
    except Fehler as problem:
        gemein.fehler(problem.text())
        return 1
    vergleich = vergleiche(__version__, neu)
    if vergleich == 0:
        zeige(_("cpuinfo {version} is up to date.", version=__version__))
        return 0
    if vergleich > 0:
        zeige(_("Installed version {old} is newer than the latest release {new}.", old=__version__, new=neu))
        return 0
    if _installiert():
        zeige(_("Update available: {old} → {new}. Install it with: {command} --update", old=__version__, new=neu,
                command=gemein.programm()))
    else:
        zeige(_("Update available: {old} → {new}. Install it with:", old=__version__, new=neu))
        zeige("  " + installationsbefehl())
    return 3


# ---------------------------------------------------------------- --update

def _installiert() -> bool:
    """True when this very code is the installed copy."""
    hier, daten = os.path.realpath(__file__), os.path.realpath(paths.daten_dir())
    return bool(gemein.lies_manifest()["version"]) and hier.startswith(daten + os.sep)


class _Fortschritt:
    """Passes the data on and rewrites one line of the terminal, at most four times a second."""

    def __init__(self, ziel):
        self.ziel, self.menge, self.zuletzt = ziel, 0, 0.0
        self.sichtbar = sys.stdout.isatty()

    def write(self, block):
        self.ziel.write(block)
        self.menge += len(block)
        if self.sichtbar and time.monotonic() - self.zuletzt >= 0.25:
            self.zuletzt = time.monotonic()
            sys.stdout.write(f"\r  {self.menge // 1024} KiB")
            sys.stdout.flush()

    def ende(self):
        if self.sichtbar and self.menge:
            zeige(f"\r  {self.menge // 1024} KiB")


def _pruefe_archiv(datei, version) -> None:
    """The file must be a cpuinfo archive of that version; nothing is unpacked or run. Raises Fehler."""
    import zipfile
    import zlib
    try:
        with zipfile.ZipFile(datei) as archiv:
            archiv.getinfo("__main__.py")
            eintrag = archiv.getinfo("cpuinfo/_version.py")
            if eintrag.file_size > BLOCK:
                raise Fehler("bad_archive", "_version.py")
            treffer = _VERSION.search(archiv.read(eintrag))
    except (zipfile.BadZipFile, KeyError, ValueError, EOFError, RuntimeError, NotImplementedError, zlib.error):
        raise Fehler("bad_archive", "no cpuinfo archive") from None
    if treffer is None or treffer[1].decode("ascii", "replace") != version:
        raise Fehler("bad_archive", "other version")


def _starte(argv) -> int:
    return host.starte(argv, env=dict(os.environ, CPUINFO_UPDATE="1", CPUINFO_LANG=i18n.SPRACHE)).returncode


def _interpreter() -> str:
    aufgezeichnet = gemein.lies_manifest()["python"]
    if os.path.isabs(aufgezeichnet) and os.access(aufgezeichnet, os.X_OK):
        return aufgezeichnet
    return sys.executable or "python3"


@gemein.befehl
def aktualisieren(opt=None, oeffne=None, starte=None) -> int:
    """--update: downloads and checks the latest release, then runs its --install."""
    if not _installiert():
        zeige(_("cpuinfo is not installed. Install the latest release with:"))
        zeige("  " + installationsbefehl())
        return 2
    try:
        return _aktualisieren(opt, oeffne or oeffner(), starte or _starte)
    except Fehler as problem:
        gemein.fehler(problem.text())
    except _Platte as problem:
        gemein.fehler(gemein.fehlertext(problem.args[0]))
    zeige(_("The installed version was not changed. You can also install the latest release by hand:"))
    zeige("  " + installationsbefehl())
    return 1


def _aktualisieren(opt, oeffne, starte) -> int:
    neu, summe = neueste(oeffne)
    vergleich = vergleiche(__version__, neu)
    if vergleich > 0:
        zeige(_("Installed version {old} is newer than the latest release {new}.", old=__version__, new=neu))
        return 0
    if vergleich == 0 and not option(opt, "force"):
        zeige(_("cpuinfo {version} is up to date.", version=__version__))
        return 0
    zeige(_("Update: {old} → {new}", old=__version__, new=neu))
    zeige("  " + basis() + "/tag/v" + neu)
    if option(opt, "dry_run"):
        zeige("  " + _summen_url())
        zeige("  " + _archiv_url(neu))
        return 0
    if not option(opt, "yes") and not gemein.terminal():
        zeige(_("Nothing was changed: nobody can answer here. Use --yes to install without a question."))
        return 2
    if not frage(_("Download and install it now?"), True, opt):
        zeige(_("Cancelled. Nothing was changed."))
        return 0
    ordner = tempfile.mkdtemp(dir=paths.daten_dir(), prefix=".update-")
    try:
        archiv = os.path.join(ordner, f"cpuinfo-{neu}.pyz")
        fd = os.open(archiv, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_CLOEXEC, 0o600)
        with os.fdopen(fd, "wb") as datei:
            fortschritt = _Fortschritt(datei)
            erhalten = lade(_archiv_url(neu), fortschritt, oeffne, GRENZE_ARCHIV)
            fortschritt.ende()
        if erhalten != summe:
            raise Fehler("mismatch", f"SHA256SUMS: {summe}, {neu}: {erhalten}")
        _pruefe_archiv(archiv, neu)
        schalter = [flagge for name, flagge in (("yes", "--yes"), ("no_service", "--no-service"),
                                                ("no_desktop", "--no-desktop"), ("force", "--force"))
                    if option(opt, name)]
        code = starte([_interpreter(), archiv, "--install"] + schalter)
    finally:
        shutil.rmtree(ordner, ignore_errors=True)
    if code == 0:
        zeige(_("Previous version kept; undo with: {command} --rollback", command=gemein.programm()))
    return code
