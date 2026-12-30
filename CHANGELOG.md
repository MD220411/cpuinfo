# Changelog

## 2.0.0

First public release. Version 1 was a single script for one machine.

- Live view of CPU, graphics cards, memory, power, temperatures, fans and processes in the terminal, in English and
  German.
- Graphics cards from NVIDIA, AMD and Intel, and basic values for others.
- CPU temperature and power on Intel, AMD and ARM.
- Fan and pump control for NZXT Kraken coolers, fan hubs, motherboards and some other coolers. It is off until you turn
  it on for a channel.
- Installs, updates and removes itself for one user account: `--install`, `--update`, `--rollback`, `--uninstall`.
- `--doctor` explains what is missing on a machine.
- Tested on real hardware with one machine only: Intel Core i7-12700KF, NVIDIA RTX 3060, NZXT Kraken 2023. See
  docs/SUPPORT.md.
