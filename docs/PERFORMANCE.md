# CPU time and memory

Measured on the developer's machine (Intel Core i7-12700KF, NVIDIA RTX 3060, NZXT Kraken 2023, Python 3.14, about 375
processes) with `tools/perf.py`. 100 % is one CPU thread, not the whole CPU. Your values depend on the number of
processes, the graphics driver and the size of the terminal.

The service was measured for one minute with a real Kraken 2023 on an idle machine, and with a simulated one and moving
temperatures (without USB transfers).

<!-- The only place for measured numbers. tools/release.py refuses a release while a value is still open. -->

| What | Value |
|---|---|
| Live view, window in front, 180 x 50 characters: CPU | 1.15 % (0.74 % with `"pcie_exact": false`) |
| Live view, window in the background: CPU | 0.43 % |
| Live view: memory (RSS) | 48 MiB, about 26 MiB of it for the NVIDIA library |
| Background service, curves of a cooler and its display: CPU | 0.23 % with the real cooler, idle; 0.25 % to 0.41 % with the simulated one |
| Background service, curves of a cooler and its display: memory (RSS) | 35 MiB (13 MiB without a display) |
| Time until the first screen | 0.1 s; 1.1 s at the first start in a terminal that does not tell its background colour |
| `cpuinfo --once`: run time | 0.41 s |

The background service runs only while there is a fan, a pump or a cooler display to control.

What you can do if it is too much: `cpuinfo --interval 2` measures every two seconds.
