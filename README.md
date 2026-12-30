English | [Deutsch](README.de.md)

# cpuinfo

A system monitor for the Linux terminal: CPU, graphics cards, memory, power draw, temperatures, fans and
processes on one screen. If you want it to, it also controls fans and liquid coolers.

Install it with one line (Linux, Python 3.8 or newer, no sudo):

```sh
curl -fL -o cpuinfo.pyz https://github.com/MD220411/cpuinfo/releases/latest/download/cpuinfo.pyz && python3 cpuinfo.pyz --install
```

Then open a new terminal and type `cpuinfo`.

<!-- screen: overview -->
```text
  203 W CPU+GPU   Load average 1.0 1.1 1.2   Uptime 6:03 h   376 processes            13:48:59
─ ■ CPU i7-12700KF ─ 18 % ─ 46 °C ─ 58 W ─ max 46 °C ──────────────────────────────────── ▂  1 ─
 P0 ━━━━───────  38 %  4.7G 31°  P4 ━━─────────  19 %  4.7G 46°  E0 ━╾─────────  15 %  3.6G 32°
 P1 ━━╾────────  23 %  4.7G 30°  P5 ━──────────  10 %  4.7G 31°  E1 ━──────────   7 %  3.5G 32°
 P2 ━━━━╾──────  43 %  4.7G 33°  P6 ━──────────   7 %  4.7G 36°  E2 ━──────────  11 %  3.6G 32°
 P3 ━╾─────────  14 %  4.7G 31°  P7 ╾──────────   5 %  4.7G 36°  E3 ╾──────────   5 %  3.6G 32°
─ ■ GPU RTX 3060 ─ 89 % ─ 64 °C ─ 145 W ─ Fan 64 % ────────────────────────────────────── █  2 ─
 Load ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━────  89 %  VRAM ━━━━━━━━━━━━━━━━━━━━━━━━━━─ 11.5G / 12.0G
 1935 MHz   PCIe ↓     0/s  ↑     0/s   VRAM 7301 MHz   P2   Encoder 0 %   Decoder 0 %
─ ■ LLM example ─ 1 of 2 slots active ─ context 2.0k / 16.4k ──────────────────────────── ▁  3 ─
─ ■ Memory ───────────────────────────────────────────────────────────────────────────────── 6 ─
 RAM  ━━━━━━━━━━━━━━━━━━━━━━━━━╾─  7.7G / 45.7G  Swap ───────────────────────────    0K / 4.0G
 sda reads 0/s writes 0/s   / 149G / 225G   enp3s0 ↓ 0/s ↑ 0/s
─ Processes ─ Sort: CPU ─ 1 of 121 ─────────────────────────────────────────────────────────────
    PID USER      NI   RAM S  CPU% GPU%  VRAM  WATT COMMAND
   4489 user       0 34.6G R 148.4   90 10.9G 147.5 llama-server --model /models/example-model-q
   2994 user       0 65.2M S  31.5              3.6 app
   2741 user       0  452M S   7.0    0  526M   0.8 gnome-shell
   3192 user       0 43.7M S   4.0              0.5 app
   1975 root       0 45.9M S   1.0              0.1 snapd
      1 root       0 17.0M S   0.0                  systemd
    573 root      -1 20.5M S   0.0                  systemd-journald
    618 systemd-   0  7.3M S   0.0                  systemd-oomd
    621 root       0 15.3M S   0.0                  systemd-udevd
    625 systemd-   0 14.2M S   0.0                  systemd-resolved
   1941 avahi      0  4.7M S   0.0                  avahi-daemon:
   1942 root       0  1.9M S   0.0                  sh
   1943 messageb   0  8.5M S   0.0                  @dbus-daemon
   1958 root       0 29.1M S   0.0                  python3
  ? Help  1-6 Open box  <> Time span  Enter Details  / Filter  S Sort  X End process  Q Quit
```

This is the real program on a recorded machine with a simulated load. In a terminal it has colors, and you can click
on everything.

## What it shows

- **CPU**: load, clock and temperature of every core, and the reason when it slows down.
- **Graphics cards**: load, video memory, temperature, power, clocks, fan. NVIDIA, AMD, Intel and others.
- **Power**: what CPU and graphics cards draw, energy since the start, the battery of a laptop.
- **Cooling**: fans, pumps, liquid temperature, sensors of the motherboard.
- **Memory**: RAM, swap, disks, network.
- **Processes**: sort, filter, tree view, end, change priority. With GPU load, video memory and estimated power per
  process where the hardware allows it.
- **LLM**: slots, speed and requests of a llama.cpp server on the same machine.

The keys `1` to `6` open the boxes in full, `?` shows all keys. `cpuinfo --once` prints all values once and exits.
Boxes for hardware you do not have are not shown. The program speaks English and German; it follows your system, or
choose with `cpuinfo --lang en`.

## Supported hardware

"Verified" means: used on a real machine by the developer. There is only one such machine. Everything else is written
from the source and documentation of the Linux drivers and tested with recorded or simulated hardware only.

| Hardware | Reading values | Fan control |
|---|---|---|
| NZXT Kraken 2023 | verified | pump and display verified; fan: see below |
| Intel CPU (Core i7-12700KF) | verified | |
| NVIDIA graphics card (RTX 3060) | verified | not offered |
| Other Intel CPUs, AMD CPUs, ARM boards | implemented, untested | |
| AMD, Intel and other graphics cards | implemented, untested | not offered |
| Other NZXT Kraken, Corsair, Aquacomputer, ARCTIC, Lian Li and more | implemented, untested | implemented, untested |
| Motherboard fans (Nuvoton, ITE, Fintek chips) | implemented, untested | implemented, untested |
| Laptop fans (ThinkPad, Dell, Chromebook) | implemented, untested | off; only through the settings file, untested |

The cooler in that machine accepts every fan speed from cpuinfo and reports it back, but the fans connected to it keep
their speed whatever they are told. So a fan that follows a Kraken curve has not been seen yet.

The full list with every device, driver and restriction: [docs/SUPPORT.md](docs/SUPPORT.md).

**Your device is missing or shows wrong values?** Run `cpuinfo --doctor`. It explains what is missing and prints a
report without host name, user name and serial numbers. Read it, then paste it into a
[new issue](https://github.com/MD220411/cpuinfo/issues). Reports that something works help as well.

## Fan control

**Fan control is off.** cpuinfo only reads until you change a fan or pump yourself, one at a time, on the cooling page
(key `5`) or with `cpuinfo --set`. Before the first change it asks what is connected and names the risks it knows of.
For a Kraken 2023, `cpuinfo --setup` also offers to apply the recommended curves.

<!-- screen: cooling -->
```text
  1 CPU   2 GPU   3 LLM   4 Power   5 Cooling   6 Memory                              13:49:05
╭─ ■ Fans and pumps ───────────────────────────────────────────────────────────────────────────╮
│ NZXT Kraken 2023                                                Liquid 29.4 °C   not managed │
│   Pump     ◂ auto   ▸         2940 RPM   89 %                                                │
│   Fan        auto             1372 RPM   68 %                                                │
│   Display    auto                                                                            │
│ Motherboard (NCT6687)                                                        monitoring only │
│   10 more connectors, U shows them                                                           │
│ ──────────────────────────────────────────────────────────────────────────────────────────── │
│ auto: cpuinfo leaves this channel alone. A curve that was set before stays in the cooler     │
│ until it loses power.                                                                        │
╰──────────────────────────────────────────────────────────────────────────────────────────────╯


  Esc Overview  ↑↓ Select  ←→ Change  A auto  Tab Next page  <> Time span  ? Help  Q Quit
```

What cpuinfo does to keep this safe:

- Everything you did not change stays under the control of the BIOS or the device.
- When cpuinfo stops, fans return to their automatic mode. After a crash, systemd starts the cleanup.
- If a temperature sensor fails or the CPU gets close to its limit, the fans it controls go to 100 %. Coolers that
  store a curve, such as the NZXT Kraken, follow that curve on their own instead.
- A pump, or a connector you are not sure about, never runs below 50 %. On the NZXT Kraken the curves have limits of
  their own.
- It does not take over a fan while another fan control program is running.

What can still go wrong:

- **Wrong settings can overheat hardware.** If you call a pump a fan, it may run too slowly. If you are not sure what
  is connected, answer "Not sure".
- On almost all devices control has never been tried on real hardware. Watch temperatures and fan speeds after every
  change.
- Some devices have no automatic mode to return to. Their fans get their previous speed back, or full speed. Some store
  the new values permanently. The program tells you before you agree, and [docs/SUPPORT.md](docs/SUPPORT.md) lists them.
- Without systemd, if all cpuinfo processes are killed at once, fans keep their last speed until cpuinfo runs again or
  you run `cpuinfo --restore-fans`.
- A curve in an NZXT Kraken stays there until the cooler loses power, even after you go back to automatic.

cpuinfo comes without any warranty. To undo everything at once: `cpuinfo --restore-fans`.

## More ways to install

With wget:

```sh
wget -O cpuinfo.pyz https://github.com/MD220411/cpuinfo/releases/latest/download/cpuinfo.pyz && python3 cpuinfo.pyz --install
```

By hand:

1. Open the [releases page](https://github.com/MD220411/cpuinfo/releases) and download `cpuinfo.pyz`.
2. Open a terminal and go to the folder with the download, usually `cd ~/Downloads`.
3. Install it:

   ```sh
   python3 cpuinfo.pyz --install
   ```

4. Open a new terminal and type `cpuinfo`.

Do **not** run the installer with sudo. It installs for your user account only, below `~/.local`. When something needs
the administrator password, you are asked for it.

To try it without installing, download the file and run `python3 cpuinfo.pyz`.

Another program is already called `cpuinfo`, for example the one from the Python package py-cpuinfo? It is not touched.
The installer then offers the name `cpuinfo-monitor`.

### Optional: unlock more

```sh
cpuinfo --setup
```

Linux shows some values to the administrator only, and only the administrator may change fans. This command unlocks the
power draw of the CPU, more sensors and, if you select them, fans. It first shows the complete script that will run as
administrator, and asks. The displays of some coolers need two more packages: `cpuinfo --install-deps`.

## Update

```sh
cpuinfo --check-update
cpuinfo --update
```

The first command only looks, the second downloads and installs. If you do not like the new version, `cpuinfo --rollback`
goes back to the one before.

cpuinfo never contacts the internet on its own. Only these two commands do, and `cpuinfo --install-deps` when it
downloads packages after asking you. There is no telemetry.

The update compares the download with the checksum of the release. That detects damaged and incomplete files. It does not
protect you if somebody takes over this repository, because the checksum comes from the same place. To check a manual
download, get `SHA256SUMS` from the same release and run:

```sh
sha256sum -c --ignore-missing SHA256SUMS
```

## Uninstall

```sh
cpuinfo --uninstall --purge
```

This returns the fans to automatic, then removes the program, the background service and the settings. Without `--purge`
your settings stay. If you used `cpuinfo --setup`, it also offers to undo those changes; that needs the administrator
password. Packages that `cpuinfo --install-deps` installed through your distribution stay, and the command to remove
them is printed.

## Requirements

- Linux. Not Windows or macOS. In WSL2 it can only show what Windows passes on.
- Python 3.8 or newer, for example Ubuntu 20.04, Debian 11 or anything later. Nothing else. A few distributions ship the
  Python module curses as a package of its own; the installer tells you.
- A terminal with at least 80 x 24 characters and UTF-8.

How much CPU time and memory it uses: see [docs/PERFORMANCE.md](docs/PERFORMANCE.md). It reads only what is on the
screen and slows down while its window is in the background. A background service runs only while there is a fan, a pump
or a cooler display to control.

## Help and contributing

- Question or bug: open an [issue](https://github.com/MD220411/cpuinfo/issues) and include the output of
  `cpuinfo --doctor`.
- What changed: [CHANGELOG.md](CHANGELOG.md).
- To run the tests: `python3 -m unittest discover -s tests -t .` They need no special hardware and do not touch yours.

License: [MIT](LICENSE).
