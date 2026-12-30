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

## CPU temperature

The first source that answers is used.

| Source | CPU | Tested | Notes |
|---|---|---|---|
| coretemp | Intel Core and Xeon | verified | per core; warning limits from the CPU |
| k10temp | AMD Ryzen, Threadripper, EPYC and older | untested | one value per CPU, plus one per CCD where the driver has it; limits from a table |
| zenpower | AMD Ryzen with the zenpower module | untested | as k10temp |
| k8temp | AMD Athlon 64 and Opteron | untested |  |
| via_cputemp | VIA and Zhaoxin | untested |  |
| zone | ARM boards and others with a kernel thermal zone | untested | per cluster where the kernel has it |
| board | sensor of the motherboard or laptop controller | untested | only when the CPU has no sensor of its own |
| acpitz | ACPI zone | untested | last resort, treated as unreliable |

## CPU power

| Source | CPU | Tested | Notes |
|---|---|---|---|
| rapl | Intel since Sandy Bridge, AMD Zen | verified on Intel, untested on AMD | readable for root only until `cpuinfo --setup` |
| zenergy | AMD Zen with the zenergy module | untested |  |
| amd_energy | AMD Zen with the amd_energy module | untested |  |
| zenpower | AMD Zen with the zenpower module | untested |  |
| fam15h | AMD Bulldozer to Excavator (fam15h_power) | untested |  |

## Graphics cards

cpuinfo never changes anything on a graphics card.

| Card | Kernel driver | Shown | Tested | Notes |
|---|---|---|---|---|
| NVIDIA | nvidia (needs libnvidia-ml, part of the driver) | load, video memory, temperature, power, clocks, fan, PCIe, encoder and decoder, processes | verified (RTX 3060) |  |
| AMD Radeon and Ryzen graphics | amdgpu | load, video memory, temperature, power, clocks, fan, processes | untested | what is shown depends on the card and the kernel |
| Intel integrated and Arc | i915, xe | clock, load, processes; for Arc also temperature, power and fan | untested | the load counts your own processes only, unless cpuinfo runs as root; no total of the video memory |
| everything else | nouveau, radeon, panfrost, panthor, msm, v3d, virtual cards | what the standard interfaces of the kernel offer, often only the name and a temperature | untested |  |

## Coolers, fan hubs, motherboards and laptops with a kernel driver

Every channel stays automatic until you change it. Where the driver on your machine does not allow writing,
cpuinfo only monitors.

| Device | Kernel name | Monitoring | Control | Tested | Notes |
|---|---|---|---|---|---|
| NZXT Kraken 2023 | kraken2023 | yes | curve stored in the cooler, which follows it on its own | verified |  |
| NZXT Kraken 2023 Elite | kraken2023elite | yes | curve stored in the cooler, which follows it on its own | untested |  |
| NZXT Kraken 2024 Elite | kraken2024elite | yes | curve stored in the cooler, which follows it on its own | untested |  |
| NZXT Kraken Z | z53 | yes | curve stored in the cooler, which follows it on its own | untested |  |
| NZXT Kraken X | x53 | yes | curve stored in the cooler, which follows it on its own | untested |  |
| NZXT Kraken X (2017) | kraken2 | yes | no | monitor |  |
| Gigabyte AORUS Waterforce | waterforce | yes | no | monitor |  |
| Power supply (Corsair) | corsairpsu | yes | no | monitor |  |
| Motherboard sensors | asusec, asus_wmi_sensors, gigabyte_wmi | yes | no | monitor |  |
| Aquacomputer | aquastreamxt, aquastreamultimate, leakshield, highflownext, highflow, farbwerk, farbwerk360 | yes | no | monitor |  |
| ASUS ROG Ryujin | rog_ryujin | yes | by the service; automatic mode restored afterwards | untested |  |
| NZXT Smart Device V2 / RGB & Fan Controller | nzxtsmart2 | yes | by the service; no automatic mode to return to | untested | Only connectors on which the device has detected a fan. |
| Corsair Commander Pro | corsaircpro | yes | by the service; no automatic mode to return to | untested | The hub currently runs its own fan curve. After cpuinfo that curve is gone until the hub is power-cycled. |
| Aquacomputer D5 Next | d5next | yes | by the service; no automatic mode to return to | untested | This overwrites the fan configuration stored in the device (as set with aquasuite). It is not reverted. |
| Aquacomputer Octo | octo | yes | by the service; no automatic mode to return to | untested | This overwrites the fan configuration stored in the device (as set with aquasuite). It is not reverted. |
| Aquacomputer Quadro | quadro | yes | by the service; no automatic mode to return to | untested | This overwrites the fan configuration stored in the device (as set with aquasuite). It is not reverted. |
| Aquacomputer Aquaero | aquaero | yes | off, only with "force" in the settings file; then by the service; no automatic mode to return to | untested | The Aquaero assigns its fans to controllers of its own. Writing a speed replaces that assignment. This overwrites the fan configuration stored in the device (as set with aquasuite). It is not reverted. |
| ARCTIC Fan Controller | arctic_fan | yes | by the service; no automatic mode to return to | untested | All fans of the device together or none. |
| Motherboard | nct6* (driver nct6775-i2c) | yes | no | monitor |  |
| Motherboard | nct6* (driver nct6775) | yes | by the service; automatic mode restored afterwards | untested |  |
| Motherboard | nct6687, nct6686, nct6683 (driver nct6687) | yes | by the service; automatic mode restored afterwards | untested | If cpuinfo dies, the driver itself returns the fans to the BIOS after 30 seconds. |
| Motherboard | nct6683, nct6686, nct6687 | yes | by the service; automatic mode restored afterwards | untested |  |
| Motherboard | it8* (driver it87) | yes | by the service; automatic mode restored afterwards | untested |  |
| Motherboard | f71*, f81*, f8000 (driver f71882fg) | yes | by the service; automatic mode restored afterwards | untested |  |
| Fan (pwm-fan) | pwmfan | yes | by the service; no automatic mode to return to | untested |  |
| Laptop fan (Dell) | dell_smm | yes | off, only with "force" in the settings file; then by the service; automatic mode restored afterwards | untested | Laptop fan control through the BIOS interface can cause short freezes, switches all fans at once and knows only a few speed steps. All fans of the device together or none. |
| Laptop fan (ThinkPad) | thinkpad | yes | off, only with "force" in the settings file; then by the service; automatic mode restored afterwards | untested | Needs the option fan_control=1 of the module thinkpad_acpi. |
| Laptop fan (Chromebook) | cros_ec | yes | off, only with "force" in the settings file; then by the service; automatic mode restored afterwards | untested |  |
| Unknown fan controller | anything else with pwm files | yes | off, only with "force" in the settings file; then by the service; automatic mode restored afterwards | untested |  |

## Coolers and hubs without a kernel driver

These need the Python package liquidctl (`cpuinfo --install-deps`). cpuinfo does not open such a device before
you select it on the cooling page.

| Device | USB id | Monitoring | Control | Tested | liquidctl from | Notes |
|---|---|---|---|---|---|---|
| NZXT Kraken Z | 1e71:3008 | yes, once selected | curve or fixed speed stored in the device | untested | 1.14 |  |
| NZXT Kraken 2023 | 1e71:300e | yes, once selected | curve or fixed speed stored in the device | untested | 1.14 |  |
| NZXT Kraken 2023 Elite | 1e71:300c | yes, once selected | curve or fixed speed stored in the device | untested | 1.14 |  |
| NZXT Kraken 2024 Elite | 1e71:3012 | yes, once selected | curve or fixed speed stored in the device | untested | 1.15 |  |
| NZXT Kraken 2024 Plus | 1e71:3014 | yes, once selected | curve or fixed speed stored in the device | untested | 1.16 |  |
| Corsair Hydro H80i GT | 1b1c:0c02 | yes, once selected | curve or fixed speed stored in the device | untested | 1.16 |  |
| Corsair Hydro H100i GTX | 1b1c:0c03 | yes, once selected | curve or fixed speed stored in the device | untested | 1.16 |  |
| Corsair Hydro H110i GTX | 1b1c:0c07 | yes, once selected | curve or fixed speed stored in the device | untested | 1.16 |  |
| Corsair Hydro H80i v2 | 1b1c:0c08 | yes, once selected | curve or fixed speed stored in the device | untested | 1.16 |  |
| Corsair Hydro H100i v2 | 1b1c:0c09 | yes, once selected | curve or fixed speed stored in the device | untested | 1.16 |  |
| Corsair Hydro H115i | 1b1c:0c0a | yes, once selected | curve or fixed speed stored in the device | untested | 1.16 |  |
| Corsair Hydro H150i Pro | 1b1c:0c12 | yes, once selected | curve or fixed speed stored in the device | untested | 1.16 |  |
| Corsair Hydro H115i Pro | 1b1c:0c13 | yes, once selected | curve or fixed speed stored in the device | untested | 1.16 |  |
| Corsair Hydro H100i Pro | 1b1c:0c15 | yes, once selected | curve or fixed speed stored in the device | untested | 1.16 |  |
| Corsair Hydro H115i Platinum | 1b1c:0c17 | yes, once selected | curve or fixed speed stored in the device | untested | 1.16 | Pump and all fans together or none. |
| Corsair Hydro H100i Platinum | 1b1c:0c18 | yes, once selected | curve or fixed speed stored in the device | untested | 1.16 | Pump and all fans together or none. |
| Corsair Hydro H100i Platinum SE | 1b1c:0c19 | yes, once selected | curve or fixed speed stored in the device | untested | 1.16 | Pump and all fans together or none. |
| Corsair Hydro H100i Pro XT | 1b1c:0c20 | yes, once selected | curve or fixed speed stored in the device | untested | 1.16 | Pump and all fans together or none. |
| Corsair Hydro H115i Pro XT | 1b1c:0c21 | yes, once selected | curve or fixed speed stored in the device | untested | 1.16 | Pump and all fans together or none. |
| Corsair Hydro H150i Pro XT | 1b1c:0c22 | yes, once selected | curve or fixed speed stored in the device | untested | 1.16 | Pump and all fans together or none. |
| Corsair Hydro H60i Pro XT | 1b1c:0c29 | yes, once selected | curve or fixed speed stored in the device | untested | 1.16 | Pump and all fans together or none. |
| Corsair iCUE H100i Elite RGB | 1b1c:0c35, 1b1c:0c40 | yes, once selected | curve or fixed speed stored in the device | untested | 1.16 | Pump and all fans together or none. |
| Corsair iCUE H115i Elite RGB | 1b1c:0c36 | yes, once selected | curve or fixed speed stored in the device | untested | 1.16 | Pump and all fans together or none. |
| Corsair iCUE H150i Elite RGB | 1b1c:0c37, 1b1c:0c41 | yes, once selected | curve or fixed speed stored in the device | untested | 1.16 | Pump and all fans together or none. |
| Lian Li Uni SL | 0cf2:7750, 0cf2:a100 | yes, once selected | by the service; no automatic mode to return to | untested | 1.16 |  |
| Lian Li Uni AL | 0cf2:a101 | yes, once selected | by the service; no automatic mode to return to | untested | 1.16 |  |
| Lian Li Uni SL-Infinity | 0cf2:a102 | yes, once selected | by the service; no automatic mode to return to | untested | 1.16 |  |
| Lian Li Uni SL V2 | 0cf2:a103, 0cf2:a105 | yes, once selected | by the service; no automatic mode to return to | untested | 1.16 |  |
| Lian Li Uni AL V2 | 0cf2:a104 | yes, once selected | by the service; no automatic mode to return to | untested | 1.16 |  |
| Corsair Commander Core | 1b1c:0c1c | yes, once selected | no | monitor | 1.16 |  |
| Corsair Commander Core XT | 1b1c:0c2a | yes, once selected | no | monitor | 1.16 |  |
| Corsair Commander ST | 1b1c:0c32 | yes, once selected | no | monitor | 1.16 |  |
| Corsair Hydro H110i | 1b1c:0c04 | yes, once selected | no | monitor | 1.16 |  |
| Asetek 690LC | 2433:b200 | name only | no | monitor |  | Shares its USB id with the NZXT Kraken X31 to X61: shown, but never opened. |

## Displays of coolers

These need liquidctl and Pillow (`cpuinfo --install-deps`).

| Cooler | USB id | Pixels | liquidctl from | Tested |
|---|---|---|---|---|
| NZXT Kraken Z53/Z63/Z73 | 1e71:3008 | 320 x 320 | 1.14 | untested |
| NZXT Kraken 2023 | 1e71:300e | 240 x 240 | 1.14 | verified |
| NZXT Kraken 2023 Elite | 1e71:300c | 640 x 640 | 1.14 | untested |
| NZXT Kraken 2024 Elite RGB | 1e71:3012 | 640 x 640 | 1.15 | untested |
| NZXT Kraken 2024 Plus | 1e71:3014 | 240 x 240 | 1.16 | untested |
