#!/usr/bin/env bash
# Installs, sets up and removes the program for real. Only for machines that are thrown away afterwards (CI).
#
#   CPUINFO_CI=1 bash tools/ci_install.sh ARCHIVE [host|container]
#
# host: with sudo, udev and systemd; container: only what works without them.
set -eu
[ "${CPUINFO_CI:-}" = 1 ] || { echo "This changes the machine. Set CPUINFO_CI=1 if it is a throw-away one." >&2; exit 2; }
archiv="$1"
art="${2:-host}"
starter="$HOME/.local/bin/cpuinfo"

abschnitt() { printf '\n--- %s\n' "$*"; }
fehler() { echo "FAILED: $*" >&2; exit 1; }

abschnitt "install"
python3 "$archiv" --install --yes
[ -x "$starter" ] || fehler "no launcher"
"$starter" --version
abschnitt "install once more"
python3 "$archiv" --install --yes
abschnitt "values"
"$starter" --once
"$starter" --lang de --once >/dev/null
"$starter" --list-devices
"$starter" --doctor

if [ "$art" = host ]; then
    abschnitt "setup"
    "$starter" --setup --dry-run
    "$starter" --setup --yes
    ls -l /etc/udev/rules.d /etc/modules-load.d 2>/dev/null | grep -i cpuinfo || echo "(no rules were needed here)"
    "$starter" --setup --yes
    "$starter" --doctor
    "$starter" --service-ctl status || true
fi

abschnitt "live view"
python3 - "$starter" <<'PY'
import os, pty, select, sys, time
pid, fd = pty.fork()
if pid == 0:
    os.environ["TERM"] = "xterm-256color"
    os.execv(sys.argv[1], sys.argv[1:])
import fcntl, struct, termios
fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", 40, 120, 0, 0))
daten, ende, gefragt = b"", time.time() + 20, False
while time.time() < ende:
    if select.select([fd], [], [], 0.2)[0]:
        try:
            stueck = os.read(fd, 65536)
        except OSError:
            break
        if not stueck:
            break
        daten += stueck
    if time.time() > ende - 15 and not gefragt:
        os.write(fd, b"q")
        gefragt = True
_, status = os.waitpid(pid, 0)
print(f"{len(daten)} bytes, exit status {status}")
sys.exit(0 if status == 0 and len(daten) > 1000 and b"Traceback" not in daten else 1)
PY

abschnitt "uninstall"
"$starter" --uninstall --purge --yes
for rest in "$starter" "$HOME/.local/share/cpuinfo" "$HOME/.config/cpuinfo" "$HOME/.config/systemd/user/cpuinfo.service" \
            "$HOME/.local/share/applications/cpuinfo.desktop"; do
    [ ! -e "$rest" ] || fehler "left behind: $rest"
done
if [ "$art" = host ] && ls /etc/udev/rules.d /etc/modules-load.d 2>/dev/null | grep -i cpuinfo; then
    fehler "rules left behind in /etc"
fi
abschnitt "all good"
