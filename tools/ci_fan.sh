#!/usr/bin/env bash
# Fan control for real, on a fan that does not exist: kernel module, sudo, udev rules, systemd service, crash, removal.
# Only for machines that are thrown away afterwards (CI).
#
#   CPUINFO_CI=1 bash tools/ci_fan.sh ARCHIVE
set -eu
[ "${CPUINFO_CI:-}" = 1 ] || { echo "This changes the machine. Set CPUINFO_CI=1 if it is a throw-away one." >&2; exit 2; }
archiv="$(realpath "$1")"
starter="$HOME/.local/bin/cpuinfo"
hier="$(cd "$(dirname "$0")" && pwd)"

abschnitt() { printf '\n--- %s\n' "$*"; }
fehler() {
    echo "FAILED: $*" >&2
    "$starter" --doctor || true
    systemctl --user status cpuinfo.service --no-pager || true
    journalctl --user -u cpuinfo.service --no-pager | tail -40 || true
    exit 1
}
stand() { echo "enable $(cat "$chip/pwm1_enable") pwm $(cat "$chip/pwm1")"; }
grad() { echo "$(($1 * 1000))" | sudo tee /sys/module/fakefan/parameters/cpu_temp >/dev/null; }
warte() {       # SECONDS TEXT CONDITION: until the shell condition holds
    local bis=$((SECONDS + $1))
    until eval "$3"; do
        [ "$SECONDS" -lt "$bis" ] || fehler "$2 (now: $(stand))"
        sleep 0.3
    done
    echo "ok: $2 ($(stand))"
}

abschnitt "kernel module"
bau="$(mktemp -d)"
cp "$hier"/ci_kernel/* "$bau"/
make -s -C "/lib/modules/$(uname -r)/build" M="$bau" modules
if grep -q GenuineIntel /proc/cpuinfo; then
    sudo insmod "$bau/fakefan.ko" cpu_name=coretemp "cpu_label=Package"
else
    sudo insmod "$bau/fakefan.ko"
fi
chip="$(dirname "$(grep -l '^nct6798$' /sys/class/hwmon/hwmon*/name)")"
ls -l "$chip/pwm1" "$chip/pwm1_enable"
stand

abschnitt "install"
python3 "$archiv" --install --yes
"$starter" --list-devices
"$starter" --once | head -5

abschnitt "take over the fan"
"$starter" --set 0:fan1=60 --role fan --yes || echo "(exit $?)"
"$starter" --setup --yes | tee "$bau/setup.log"
sed '1,/^Setup is complete/d' "$bau/setup.log" | grep -q "Fan 1: ok" || fehler "--setup does not report success"
ls -l "$chip/pwm1" "$chip/pwm1_enable"
cat /etc/udev/rules.d/72-cpuinfo.rules
warte 20 "the fan is at 60 %" '[ "$(cat "$chip/pwm1_enable")" = 1 ] && [ "$(cat "$chip/pwm1")" = 153 ]'
"$starter" --service-ctl status
systemctl --user is-enabled cpuinfo.service

abschnitt "rules survive a new device"
echo nct6775.656 | sudo tee /sys/bus/platform/drivers/nct6775/unbind >/dev/null
sleep 3
echo nct6775.656 | sudo tee /sys/bus/platform/drivers/nct6775/bind >/dev/null
chip="$(dirname "$(grep -l '^nct6798$' /sys/class/hwmon/hwmon*/name)")"
warte 30 "the fan that was plugged in again is at 60 %" '[ "$(cat "$chip/pwm1")" = 153 ] && [ -w "$chip/pwm1" ]'

abschnitt "curve"
grad 40
"$starter" --set 0:fan1=normal@cpu --yes
warte 60 "slow when it is cool" '[ "$(cat "$chip/pwm1")" -lt 128 ]'
langsam="$(cat "$chip/pwm1")"
grad 70
warte 30 "faster when it is warm" '[ "$(cat "$chip/pwm1")" -gt "$langsam" ]'
grad 99
warte 30 "full speed when it is hot" '[ "$(cat "$chip/pwm1")" = 255 ]'
grad 45

abschnitt "crash"
"$starter" --set 0:fan1=60 --yes
warte 90 "60 % again" '[ "$(cat "$chip/pwm1")" = 153 ]'
systemctl --user kill --kill-whom=all -s KILL cpuinfo.service
warte 10 "given back after the crash" '[ "$(cat "$chip/pwm1_enable")" = 5 ]'
warte 30 "taken over again by the restarted service" '[ "$(cat "$chip/pwm1_enable")" = 1 ]'

abschnitt "stop and start"
"$starter" --service-ctl stop
warte 10 "given back when the service stops" '[ "$(cat "$chip/pwm1_enable")" = 5 ]'
"$starter" --service-ctl start
warte 20 "taken over after the start" '[ "$(cat "$chip/pwm1_enable")" = 1 ]'

abschnitt "automatic"
"$starter" --set 0:fan1=auto --yes
warte 20 "given back with auto" '[ "$(cat "$chip/pwm1_enable")" = 5 ]'
"$starter" --set 0:fan1=60 --yes
warte 20 "taken over once more" '[ "$(cat "$chip/pwm1_enable")" = 1 ]'
"$starter" --doctor

abschnitt "uninstall"
"$starter" --uninstall --purge --yes
warte 1 "given back by the uninstaller" '[ "$(cat "$chip/pwm1_enable")" = 5 ]'
[ ! -e "$starter" ] && [ ! -e "$HOME/.config/systemd/user/cpuinfo.service" ] || fehler "files left behind"
! systemctl --user is-active cpuinfo.service || fehler "the service still runs"
! ls /etc/udev/rules.d /etc/modules-load.d | grep -i cpuinfo || fehler "rules left behind in /etc"
! getent group cpuinfo || fehler "the group is left behind"
ls -l "$chip/pwm1" "$chip/pwm1_enable"
sudo rmmod fakefan
abschnitt "all good"
