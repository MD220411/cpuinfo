#!/usr/bin/env python3
"""Checks everything, builds the release files and prints the commands that publish them.

It publishes nothing itself: no network, no gh, no git command that changes anything.

    python3 tools/release.py [--skip-remote]    all checks, dist/, and the commands to paste
    python3 tools/release.py --support          only rewrite docs/SUPPORT.md from the tables of the program
    python3 tools/release.py --screens          only redraw the screens in README.md and README.de.md"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import io
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

WURZEL = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _ordner in (os.path.join(WURZEL, "src"), WURZEL, os.path.join(WURZEL, "tools")):
    if _ordner not in sys.path:
        sys.path.insert(0, _ordner)

import build  # noqa: E402  (tools/build.py)

README = "README.md", "README.de.md"
SUPPORT = "docs/SUPPORT.md"
DOKUMENTE = README + ("CHANGELOG.md", "docs/PERFORMANCE.md", SUPPORT)
PFLICHT = DOKUMENTE + ("LICENSE", ".github/workflows/test.yml")
OFFEN = "TODO-PERF"             # stands where a measured number is still missing
ERPROBT = ("Tested on: NZXT Kraken 2023 (pump and display), Intel 12th gen, NVIDIA RTX 30. Everything else (AMD, other AIOs, fan hubs, "
           "mainboard fans, laptops) is monitoring first; fan control there is new and untested, see docs/SUPPORT.md")
MASCHINE = "intel_nvidia_kraken"


class Halt(Exception):
    """The release cannot be made; every argument is one problem."""


# ---------------------------------------------------------------- what the repository says

def lies(wurzel, datei) -> str:
    with open(os.path.join(wurzel, datei), encoding="utf-8", newline="") as offen:
        return offen.read()


def lies_repo(wurzel) -> str:
    """The value of REPO, read as text: src/cpuinfo/_version.py is the one place that names the repository."""
    treffer = build.REPO_ZEILE.findall(lies(wurzel, "src/" + build.VERSIONSDATEI))
    if len(treffer) != 1 or not build.REPO_MUSTER.match(treffer[0]):
        raise Halt(f"src/{build.VERSIONSDATEI}: no usable REPO line")
    return treffer[0]


def lies_version(wurzel) -> str:
    version = build.lies_version(wurzel)
    if not re.fullmatch(r"\d+\.\d+\.\d+", version):
        raise Halt(f"VERSION holds {version!r}, a release needs N.N.N")
    return version


def neuester_eintrag(text) -> tuple:
    """(version, text below the heading) of the first '## ' entry of the changelog."""
    teile = re.split(r"^## +(.*)$", text, flags=re.M)
    if len(teile) < 3:
        return "", ""
    return teile[1].split()[0] if teile[1].split() else "", teile[2].strip()


def git(wurzel, *befehl):
    """Output of a git command that only reads, None when it fails or this is no repository."""
    if not os.path.exists(os.path.join(wurzel, ".git")):
        return None         # never answer for a repository further up
    try:
        lauf = subprocess.run(["git", *befehl], cwd=wurzel, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, timeout=120)
    except (OSError, subprocess.SubprocessError):
        return None
    return lauf.stdout.decode("utf-8", "replace").strip() if lauf.returncode == 0 else None


def pruefe_stand(wurzel, version) -> list:
    """Problems of the work tree, the version number and the changelog."""
    fehler = []
    eintrag, inhalt = neuester_eintrag(lies(wurzel, "CHANGELOG.md"))
    if eintrag != version:
        fehler.append(f"VERSION is {version}, but the top entry of CHANGELOG.md is {eintrag or 'missing'}")
    elif not re.search(r"^- ", inhalt, re.M):
        fehler.append(f"CHANGELOG.md: the entry {version} has no bullets")
    if not os.path.exists(os.path.join(wurzel, ".git")):
        print("warning: no git repository here, so nobody checks that this is what will be tagged")
        return fehler
    aenderungen = git(wurzel, "status", "--porcelain")
    kopf = git(wurzel, "rev-parse", "--verify", "--quiet", "HEAD")
    if aenderungen is None:
        fehler.append("git status failed")
    elif not kopf:
        fehler.append("the repository has no commit yet")
    elif aenderungen:
        zeilen = aenderungen.splitlines()
        fehler.append(f"the work tree is not clean: {len(zeilen)} files, for example {zeilen[0].split()[-1]}")
    marke = git(wurzel, "rev-parse", "--verify", "--quiet", f"refs/tags/v{version}^{{commit}}")
    if marke and marke != kopf:
        fehler.append(f"the tag v{version} exists and points to another commit; a fix needs a new version number")
    return fehler


# ---------------------------------------------------------------- documentation

def installationsbefehle(repo) -> tuple:
    """The one-line installation with curl and with wget."""
    url = f"https://github.com/{repo}/releases/latest/download/cpuinfo.pyz"
    return tuple(f"{laden} cpuinfo.pyz {url} && python3 cpuinfo.pyz --install" for laden in ("curl -fL -o", "wget -O"))


def codezeilen(text) -> list:
    """Every line of the code blocks and every piece of inline code of a Markdown text."""
    zeilen, im_block, prosa = [], False, []
    for zeile in text.splitlines():
        if zeile.lstrip().startswith("```"):
            im_block = not im_block
        elif im_block:
            zeilen.append(zeile.strip())
        else:
            prosa.append(zeile)
    return zeilen + [stueck.replace("\n", " ") for stueck in re.findall(r"`([^`]+)`", "\n".join(prosa))]


def genannte_flaggen(text) -> set:
    """The options that a text shows for cpuinfo: behind the command, or alone in inline code."""
    flaggen = set()
    for zeile in codezeilen(text):
        for befehl in re.split(r"&&|\|\|?|;", zeile):
            treffer = re.match(r"\s*(?:python3 +)?(?:\S*/)?cpuinfo(?:-[\w.]+)?(?:\.pyz)?(\s.*)$", befehl)
            rest = treffer[1] if treffer else befehl if befehl.lstrip().startswith("-") else ""
            flaggen.update(re.findall(r"(?<![\w-])--?[A-Za-z][\w-]*", rest))
    return flaggen


def bekannte_flaggen(wurzel) -> set:
    """The options in the help of the program."""
    with tempfile.TemporaryDirectory(prefix="cpuinfo-release-") as heim:
        lauf = subprocess.run([sys.executable, "-m", "cpuinfo", "--help", "--lang", "en"], stdin=subprocess.DEVNULL,
                              env=umgebung(heim, COLUMNS="400", PYTHONPATH=os.path.join(wurzel, "src")),
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
    if lauf.returncode:
        raise Halt("cpuinfo --help failed: " + lauf.stderr.decode("utf-8", "replace").strip()[-400:])
    return set(re.findall(r"(?<![\w-])--?[A-Za-z][\w-]*", lauf.stdout.decode("utf-8", "replace")))


def pruefe_readme(name, text, repo, flaggen) -> list:
    """Problems of one README: foreign repository names, install commands, unknown options."""
    fehler = []
    genannt = {f"{a}/{b}".rstrip(".") for a, b in re.findall(r"github\.com/([\w.-]+)/([\w.-]+)", text)}
    for fremd in sorted(genannt - {repo}):
        fehler.append(f"{name}: names github.com/{fremd}, but REPO is {repo}")
    zeilen = codezeilen(text)
    for befehl in installationsbefehle(repo) + ("python3 cpuinfo.pyz --install",):
        if befehl not in zeilen:
            fehler.append(f"{name}: this command is missing in a code block: {befehl}")
    if f"https://github.com/{repo}/releases)" not in text:
        fehler.append(f"{name}: no link to the releases page for the manual download")
    for flagge in sorted(genannte_flaggen(text) - flaggen):
        fehler.append(f"{name}: shows the option {flagge}, which cpuinfo --help does not know")
    return fehler


def pruefe_verweise(wurzel, name, text) -> list:
    """Relative links that lead nowhere."""
    fehler = []
    for ziel in re.findall(r"\]\(([^)\s]+)\)", text):
        pfad = ziel.partition("#")[0]
        if pfad and "://" not in pfad and not os.path.exists(
                os.path.join(wurzel, os.path.dirname(name), *pfad.split("/"))):
            fehler.append(f"{name}: link to {ziel}, which does not exist")
    return fehler


def pruefe_doku(wurzel, repo) -> list:
    fehler = [f"{name} is missing" for name in PFLICHT if not os.path.isfile(os.path.join(wurzel, name))]
    if fehler:
        return fehler
    flaggen = bekannte_flaggen(wurzel)
    for name in DOKUMENTE:
        text = lies(wurzel, name)
        if name in README:
            fehler += pruefe_readme(name, text, repo, flaggen)
        fehler += pruefe_verweise(wurzel, name, text)
        offen = text.count(OFFEN)
        if offen:
            fehler.append(f"{name}: {offen} values are still {OFFEN}; measure them and write them down")
    if lies(wurzel, SUPPORT) != support_text():
        fehler.append(f"{SUPPORT} differs from the tables of the program; run: python3 tools/release.py --support")
    return fehler


# ---------------------------------------------------------------- docs/SUPPORT.md

KOPF_SUPPORT = """\
# Hardware support

This file is generated from the tables of the program (`python3 tools/release.py --support`). Do not edit it.

What the words in the column "Tested" mean:

- **verified**: used on a real machine by the developer. There is one such machine: Intel Core i7-12700KF, NVIDIA
  RTX 3060, NZXT Kraken 2023, Ubuntu. Its Kraken accepts the fan speeds, but the fans connected to it do not change
  theirs; pump and display do what they should.
- **untested**: written from the source or documentation of the driver and tested with simulated hardware only. It
  may work, or not.
- **monitor**: cpuinfo only reads this hardware and never writes to it.

Something is missing or wrong? `cpuinfo --doctor` prints a report without host name, user name and serial numbers.
Paste it into an issue.
"""

# The keys are those of the program (CpuTemp.quelle, Strom.quelle); support_text() fails when they no longer match.
CPU_TEMP = {
    "coretemp": ("Intel Core and Xeon", "verified", "per core; warning limits from the CPU"),
    "k10temp": ("AMD Ryzen, Threadripper, EPYC and older", "untested", "one value per CPU, plus one per CCD where "
                                                                      "the driver has it; limits from a table"),
    "zenpower": ("AMD Ryzen with the zenpower module", "untested", "as k10temp"),
    "k8temp": ("AMD Athlon 64 and Opteron", "untested", ""),
    "via_cputemp": ("VIA and Zhaoxin", "untested", ""),
    "zone": ("ARM boards and others with a kernel thermal zone", "untested", "per cluster where the kernel has it"),
    "board": ("sensor of the motherboard or laptop controller", "untested", "only when the CPU has no sensor of its "
                                                                            "own"),
    "acpitz": ("ACPI zone", "untested", "last resort, treated as unreliable"),
}
CPU_WATT = {
    "rapl": ("Intel since Sandy Bridge, AMD Zen", "verified on Intel, untested on AMD",
             "readable for root only until `cpuinfo --setup`"),
    "zenergy": ("AMD Zen with the zenergy module", "untested", ""),
    "amd_energy": ("AMD Zen with the amd_energy module", "untested", ""),
    "zenpower": ("AMD Zen with the zenpower module", "untested", ""),
    "fam15h": ("AMD Bulldozer to Excavator (fam15h_power)", "untested", ""),
}
# module and class of the backend -> (cards, kernel driver, what it shows, tested, notes)
GRAFIK = {
    ("nvidia", "Gpu"): ("NVIDIA", "nvidia (needs libnvidia-ml, part of the driver)",
                        "load, video memory, temperature, power, clocks, fan, PCIe, encoder and decoder, processes",
                        "verified (RTX 3060)", ""),
    ("amd", "AmdGpu"): ("AMD Radeon and Ryzen graphics", "amdgpu",
                        "load, video memory, temperature, power, clocks, fan, processes", "untested",
                        "what is shown depends on the card and the kernel"),
    ("intel", "IntelGpu"): ("Intel integrated and Arc", "i915, xe", "clock, load, processes; for Arc also "
                            "temperature, power and fan", "untested",
                            "the load counts your own processes only, unless cpuinfo runs as root; no total of the "
                            "video memory"),
    ("generic", "GenericDrmGpu"): ("everything else", "nouveau, radeon, panfrost, panthor, msm, v3d, virtual cards",
                                   "what the standard interfaces of the kernel offer, often only the name and a "
                                   "temperature", "untested", ""),
}


def tabelle(kopf, zeilen) -> str:
    """A Markdown table."""
    def zeile(felder):
        return "| " + " | ".join(str(feld).replace("|", "\\|") for feld in felder) + " |"
    return "\n".join([zeile(kopf), "|" + "---|" * len(kopf)] + [zeile(z) for z in zeilen])


def _steuerung(zeile) -> str:
    """What the driver table says about control, in words."""
    if zeile.art == "readonly":
        return "no"
    text = {"kurve_geraet": "curve stored in the cooler, which follows it on its own",
            "auto_restore": "by the service; automatic mode restored afterwards",
            "manual_only": "by the service; no automatic mode to return to"}[zeile.art]
    if not zeile.regelbar:
        text = 'off, only with "force" in the settings file; then ' + text
    return text


def _treiber_notizen(treiber, zeile) -> str:
    bedingung = {"fan_detected": "Only connectors on which the device has detected a fan.",
                 "fan_control": "Needs the option fan_control=1 of the module thinkpad_acpi.", None: ""}[zeile.voraussetzung]
    wachhund = {"nct6687d": "If cpuinfo dies, the driver itself returns the fans to the BIOS after 30 seconds.",
                "thinkpad": "", None: ""}[zeile.wachhund]
    texte = [treiber.HINWEISE[code] for code in zeile.hinweise if code != "aquaero"] + [bedingung, wachhund]
    if "aquaero" in zeile.hinweise:
        texte.insert(0, treiber.HINWEISE["aquaero"])
    if zeile.nur_gemeinsam:
        texte.append("All fans of the device together or none.")
    return " ".join(text for text in texte if text)


def _pruefe_schluessel(klasse, tabelle_) -> None:
    """The docstring of a class lists the values of 'quelle': the table must have exactly these."""
    text = klasse.__doc__.partition("quelle ")[2].partition(" or None")[0]
    if set(re.findall(r"'(\w+)'", text)) != set(tabelle_):
        raise Halt(f"tools/release.py: the table for {klasse.__name__}.quelle does not match the program")


def support_text() -> str:
    """Content of docs/SUPPORT.md."""
    import importlib
    from cpuinfo import cpu_temp, power
    from cpuinfo.cooling import lcd, liquid, treiber
    _pruefe_schluessel(cpu_temp.CpuTemp, CPU_TEMP)
    _pruefe_schluessel(power.Strom, CPU_WATT)
    for modul, klasse in GRAFIK:
        getattr(importlib.import_module("cpuinfo.gpu." + modul), klasse)
    mit = ("Device", "Kernel name", "Monitoring", "Control", "Tested", "Notes")
    kuehler = []
    for verweise, namen, zeile in treiber.TABELLE + ((None, ("anything else with pwm files",), treiber.UNBEKANNT),):
        name = zeile.anzeige.replace(" ({chip})", "").replace(" {chip}", "").replace("{name}", "Unknown fan controller")
        namen = ", ".join(namen) + (f" (driver {', '.join(verweise)})" if verweise else "")
        kuehler.append((name, namen, "yes", _steuerung(zeile), zeile.erprobt, _treiber_notizen(treiber, zeile)))
    usb = {}
    for (hersteller, produkt), (familie, _kurz, name, _luefter) in liquid.NUR_LIQUIDCTL.items():
        usb.setdefault((familie, name), []).append(f"{hersteller:04x}:{produkt:04x}")
    ueber_usb = []
    for (familie, name), ids in usb.items():
        steuern = {"": "no", "fest": "by the service; no automatic mode to return to"}.get(
            familie.steuern, "curve or fixed speed stored in the device")
        notiz = ("Shares its USB id with the NZXT Kraken X31 to X61: shown, but never opened." if familie.modul is None
                 else "Pump and all fans together or none." if familie.steuern == "platinum" else "")
        ueber_usb.append((name, ", ".join(ids), "name only" if familie.modul is None else "yes, once selected", steuern,
                          "untested" if steuern != "no" else "monitor",
                          "" if familie.modul is None else ".".join(map(str, familie.ab)), notiz))
    bilder = [(f"NZXT {modell.name}", f"{lcd.NZXT:04x}:{pid:04x}", "{} x {}".format(*modell.aufloesung),
               ".".join(map(str, modell.ab)), "verified" if pid == 0x300E else "untested")
              for pid, modell in lcd.MODELLE.items()]
    teile = [
        KOPF_SUPPORT,
        "## CPU temperature\n\nThe first source that answers is used.\n",
        tabelle(("Source", "CPU", "Tested", "Notes"), [(k, *v) for k, v in CPU_TEMP.items()]),
        "\n## CPU power\n",
        tabelle(("Source", "CPU", "Tested", "Notes"), [(k, *v) for k, v in CPU_WATT.items()]),
        "\n## Graphics cards\n\ncpuinfo never changes anything on a graphics card.\n",
        tabelle(("Card", "Kernel driver", "Shown", "Tested", "Notes"), GRAFIK.values()),
        "\n## Coolers, fan hubs, motherboards and laptops with a kernel driver\n\n"
        "Every channel stays automatic until you change it. Where the driver on your machine does not allow writing,\n"
        "cpuinfo only monitors.\n",
        tabelle(mit, kuehler),
        "\n## Coolers and hubs without a kernel driver\n\n"
        "These need the Python package liquidctl (`cpuinfo --install-deps`). cpuinfo does not open such a device before\n"
        "you select it on the cooling page.\n",
        tabelle(("Device", "USB id", "Monitoring", "Control", "Tested", "liquidctl from", "Notes"), ueber_usb),
        "\n## Displays of coolers\n\nThese need liquidctl and Pillow (`cpuinfo --install-deps`).\n",
        tabelle(("Cooler", "USB id", "Pixels", "liquidctl from", "Tested"), bilder),
    ]
    return "\n".join(teile) + "\n"


# ---------------------------------------------------------------- tests, build, smoke test

def umgebung(heim, **zusatz) -> dict:
    """Environment for a run that must neither read nor change the files of the user."""
    werte = {name: wert for name, wert in os.environ.items() if name != "DBUS_SESSION_BUS_ADDRESS"
             and not name.startswith(("XDG_", "CPUINFO_", "PYTHON"))}
    werte.update(HOME=heim, CPUINFO_STATE_DIR=os.path.join(heim, "state"), LANG="C.UTF-8", LC_ALL="C.UTF-8",
                 PYTHONDONTWRITEBYTECODE="1")
    werte.update(zusatz)
    return werte


def starte(name, befehl, wurzel, **kw) -> str:
    """Runs a check and returns its output; raises Halt with the end of the output when it fails."""
    anfang = time.monotonic()
    try:
        lauf = subprocess.run(befehl, cwd=wurzel, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, **kw)
    except (OSError, subprocess.SubprocessError) as problem:
        raise Halt(f"{name}: {problem}")
    ausgabe = lauf.stdout.decode("utf-8", "replace")
    if lauf.returncode:
        rest = "\n".join(zeile for zeile in ausgabe.splitlines() if not zeile.startswith("ok  "))
        raise Halt(f"{name} failed (exit {lauf.returncode}):\n{rest[-6000:]}")
    print(f"ok    {name}  ({time.monotonic() - anfang:.0f} s)", flush=True)
    return ausgabe


def pruefe_tests(wurzel) -> None:
    """tools/checks.sh runs all test modules side by side, check_names, check_i18n and two builds."""
    starte("tests", ["bash", "tools/checks.sh"], wurzel)
    starte("translations", [sys.executable, "tools/check_i18n.py", "--strict"], wurzel)


def baue(wurzel, version) -> tuple:
    """Builds twice and returns (path, SHA-256). The date in the archive is that of the commit."""
    werte = dict(os.environ)
    if not werte.get("SOURCE_DATE_EPOCH", "").strip():
        werte["SOURCE_DATE_EPOCH"] = git(wurzel, "log", "-1", "--format=%ct") or str(int(time.time()))
    ziel = os.path.join(wurzel, "dist", f"cpuinfo-{version}.pyz")
    with tempfile.TemporaryDirectory(prefix="cpuinfo-release-") as ordner:
        erstes = build.baue(os.path.join(ordner, "a.pyz"), wurzel, werte)
    pfad, groesse, summe = build.baue(ziel, wurzel, werte)
    if erstes[2] != summe:
        raise Halt("two builds of the same source differ")
    print(f"ok    build  {groesse} bytes, twice the same")
    return pfad, summe


def pruefe_archiv(wurzel, archiv, version) -> None:
    """The built file starts, shows a fixture machine in both languages and would install."""
    from tests import fake
    ausgabe = starte("smoke --version", [sys.executable, archiv, "--version"], wurzel)
    if version not in ausgabe.split():
        raise Halt(f"--version does not name {version}: {ausgabe.strip()}")
    maschine = fake.baue(MASCHINE)
    try:
        for sprache in ("en", "de"):
            werte = fake.umgebung(maschine, None)
            werte.pop("PYTHONPATH", None)
            ausgabe = starte(f"smoke --once --lang {sprache}",
                             [sys.executable, archiv, "--once", "--lang", sprache], wurzel, env=werte)
            if "Kraken 2023" not in ausgabe:
                raise Halt(f"--once --lang {sprache} does not show the cooler:\n{ausgabe[-2000:]}")
    finally:
        fake.loesche(maschine)
    with tempfile.TemporaryDirectory(prefix="cpuinfo-release-") as heim:
        starte("smoke --install --dry-run", [sys.executable, archiv, "--install", "--dry-run", "--yes"], wurzel,
               env=umgebung(heim))
        reste = [name for _, _, dateien in os.walk(heim) for name in dateien]
        if reste:
            raise Halt(f"--install --dry-run wrote files: {', '.join(reste)}")


def schreibe_summen(archiv, version, summe) -> None:
    """The copy with the stable name and SHA256SUMS, read back with the code of cpuinfo --update."""
    from cpuinfo.install import update
    ordner = os.path.dirname(archiv)
    stabil = os.path.join(ordner, "cpuinfo.pyz")
    shutil.copyfile(archiv, stabil)
    os.chmod(stabil, 0o755)
    liste = os.path.join(ordner, "SHA256SUMS")
    with open(liste, "w", encoding="ascii", newline="\n") as datei:
        datei.write("".join(f"{summe}  {name}\n" for name in (os.path.basename(archiv), "cpuinfo.pyz")))

    class Antwort(io.BytesIO):
        def geturl(self):
            return "https://example.invalid/SHA256SUMS"

    def oeffne(_url, _zeitlimit):
        with open(liste, "rb") as datei:
            return Antwort(datei.read())
    try:
        gelesen = update.neueste(oeffne)
    except update.Fehler as problem:
        raise Halt(f"cpuinfo --update could not read SHA256SUMS: {problem}")
    if gelesen != (version, summe):
        raise Halt(f"cpuinfo --update reads SHA256SUMS as {gelesen}")
    for name in (archiv, stabil):
        with open(name, "rb") as datei:
            if hashlib.sha256(datei.read()).hexdigest() != summe:
                raise Halt(f"{name} is not the file that was checked")
    print("ok    checksums")


def schreibe_notizen(wurzel, repo, version, summe) -> None:
    curl, wget = installationsbefehle(repo)
    text = f"""\
{neuester_eintrag(lies(wurzel, "CHANGELOG.md"))[1]}

## Install

Linux only (not Windows or macOS), needs Python 3.8+. Do not run it with sudo.

```sh
{curl}
```

or

```sh
{wget}
```

## Update

```sh
cpuinfo --update
```

## Hardware

{ERPROBT}

## Checksum

SHA-256 of `cpuinfo.pyz` and `cpuinfo-{version}.pyz` (the same file under two names):

```
{summe}
```

To check a download, put `SHA256SUMS` next to it and run:

```sh
sha256sum -c --ignore-missing SHA256SUMS
```
"""
    with open(os.path.join(wurzel, "dist", "RELEASE_NOTES.md"), "w", encoding="utf-8", newline="\n") as datei:
        datei.write(text)


def befehle(repo, version) -> str:
    """What the owner runs to publish. Nothing here starts it."""
    return (f"git tag v{version} && git push origin v{version}\n"
            f"gh release create v{version} dist/cpuinfo.pyz dist/cpuinfo-{version}.pyz dist/SHA256SUMS \\\n"
            f"    --repo {repo} --title \"cpuinfo {version}\" --notes-file dist/RELEASE_NOTES.md --verify-tag")


def freigabe(wurzel, ohne_fern) -> None:
    """All steps of a release. Raises Halt at the first group of problems."""
    repo, version = lies_repo(wurzel), lies_version(wurzel)
    print(f"cpuinfo {version} for github.com/{repo}")
    fehler = pruefe_stand(wurzel, version) + pruefe_doku(wurzel, repo)
    if fehler:
        raise Halt(*fehler)
    print("ok    version, changelog, documentation")
    pruefe_tests(wurzel)
    if not ohne_fern and os.path.exists(os.path.join(wurzel, "tools", "remote.sh")):    # not part of the repository
        starte("tests on the reference machine", ["bash", "tools/remote.sh", "test"], wurzel)
    archiv, summe = baue(wurzel, version)
    pruefe_archiv(wurzel, archiv, version)
    schreibe_summen(archiv, version, summe)
    schreibe_notizen(wurzel, repo, version, summe)
    if ohne_fern:
        print("note: not tested on the reference machine (--skip-remote)")
    print(f"\nThe files are in dist/. Nothing has been published. To publish, run:\n\n{befehle(repo, version)}",
          flush=True)


# ---------------------------------------------------------------- the screens in the README files

BREITE = 96         # columns that fit into a code block on GitHub without scrolling
# name of the block in the README -> (lines, keys to press)
BILDER = {"overview": (30, ()), "cooling": (15, ("5",))}
# Load that is played on the recorded machine, whose counters stand still: percent per CPU thread, percent of one
# CPU per process, watts per energy counter
LAST_CPUS = (64, 12, 38, 9, 71, 15, 22, 6, 31, 8, 17, 4, 12, 3, 9, 2, 14, 7, 11, 5)
LAST_PROZESSE = {4489: 148, 2994: 31, 2741: 7, 3192: 4, 1975: 1}
LAST_WATT = {"intel-rapl:0": 58, "intel-rapl:0/intel-rapl:0:0": 41}


def spiele_last(wurzel, sekunden, stand) -> None:
    """Moves the counters of a built fixture on as if the machine had worked for that long. stand: their first
    contents, filled by the first call."""
    def ersetze(pfad, aendern):
        if pfad not in stand:
            with open(pfad, encoding="utf-8") as datei:
                stand[pfad] = datei.read()
        with open(pfad, "r+", encoding="utf-8") as datei:       # counters only grow: no moment without content
            datei.write(aendern(stand[pfad]))

    def cpus(text):
        zeilen, summe = text.split("\n"), 0
        for stelle, zeile in enumerate(zeilen):
            teile = zeile.split()
            if teile and re.fullmatch(r"cpu\d+", teile[0]):
                ticks = int(sekunden * LAST_CPUS[int(teile[0][3:]) % len(LAST_CPUS)])
                teile[1], teile[4] = str(int(teile[1]) + ticks), str(int(teile[4]) + int(sekunden * 100) - ticks)
                zeilen[stelle], summe = " ".join(teile), summe + ticks
        teile = zeilen[0].split()
        teile[1] = str(int(teile[1]) + summe)
        teile[4] = str(int(teile[4]) + int(sekunden * 100) * len(LAST_CPUS) - summe)
        return "\n".join([" ".join(teile)] + zeilen[1:])

    def prozess(prozent):
        def aendern(text):
            vorn, _, hinten = text.rpartition(")")
            teile = hinten.split()
            teile[11] = str(int(teile[11]) + int(sekunden * prozent))       # utime
            return f"{vorn}) {' '.join(teile)}\n"
        return aendern

    ersetze(f"{wurzel}/proc/stat", cpus)
    for pid, prozent in LAST_PROZESSE.items():
        ersetze(f"{wurzel}/proc/{pid}/stat", prozess(prozent))
    for zone, watt in LAST_WATT.items():
        ersetze(f"{wurzel}/sys/devices/virtual/powercap/intel-rapl/{zone}/energy_uj",
                lambda text, watt=watt: f"{int(text) + int(sekunden * watt * 1e6)}\n")


def zeichne(sprache) -> dict:
    """{name: screen text} of BILDER, drawn by the program in a terminal of its own on the recorded machine."""
    from tests import fake
    from tests.tui import Tui
    ergebnis = {}
    for name, (hoehe, tasten) in BILDER.items():
        wurzel = fake.baue(MASCHINE)
        try:
            umgeb = {"CPUINFO_ROOT": wurzel, "CPUINFO_LANG": sprache, "CPUINFO_STRICT_UI": "1", "TZ": "UTC"}
            with Tui(BREITE, hoehe, umgebung=umgeb) as tui:
                stand, anfang = {}, time.monotonic()
                spiele_last(wurzel, 0, stand)
                bild = tui.warte_auf_bild()
                tui.tasten(tasten)
                while time.monotonic() - anfang < 6:
                    tui.warte(0.1)
                    spiele_last(wurzel, time.monotonic() - anfang, stand)
                if not bild or not tui.laeuft():
                    raise Halt(f"the program did not draw the screen '{name}':\n{tui.text()[-1500:]}")
                ergebnis[name] = "\n".join(tui.schirm()).strip("\n")
        finally:
            fake.loesche(wurzel)
    return ergebnis


def setze_bilder(text, bilder) -> str:
    """Replaces the code block behind every '<!-- screen: NAME -->' line."""
    for name, bild in bilder.items():
        text, anzahl = re.subn(rf"(<!-- screen: {name} -->\n```text\n).*?(```)",
                               lambda t, bild=bild: t[1] + bild + "\n" + t[2], text, flags=re.S)
        if anzahl != 1:
            raise Halt(f"no block '<!-- screen: {name} -->' to fill")
    return text


def schreibe(wurzel, name, text) -> None:
    with open(os.path.join(wurzel, *name.split("/")), "w", encoding="utf-8", newline="\n") as datei:
        datei.write(text)
    print(f"written: {name}")


def main(argumente=None, wurzel=WURZEL) -> int:
    parser = argparse.ArgumentParser(prog="release.py", description="Check and build a release. Publishes nothing.")
    parser.add_argument("--skip-remote", action="store_true", help="do not test on the reference machine")
    nur = parser.add_mutually_exclusive_group()
    nur.add_argument("--support", action="store_true", help="only write docs/SUPPORT.md")
    nur.add_argument("--screens", action="store_true", help="only redraw the screens in the README files")
    optionen = parser.parse_args(argumente)
    if not sys.platform.startswith("linux"):
        print("release.py: cpuinfo runs on Linux only, so do its checks (WSL works)", file=sys.stderr)
        return 1
    try:
        if optionen.support:
            schreibe(wurzel, SUPPORT, support_text())
        elif optionen.screens:
            for name, sprache in zip(README, ("en", "de")):
                schreibe(wurzel, name, setze_bilder(lies(wurzel, name), zeichne(sprache)))
        else:
            freigabe(wurzel, optionen.skip_remote)
    except (Halt, build.Baufehler) as problem:
        sys.stdout.flush()
        for text in problem.args:
            print(f"release.py: {text}", file=sys.stderr)
        print("No release: fix this first.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    with contextlib.suppress(KeyboardInterrupt):
        sys.exit(main())
    sys.exit(130)
