# TN27 comparative benchmark

Use `scripts/benchmark_tn27.py` to build and run the historical occam Dhrystone
workload described by INMOS Technical Note 27 (INMOS, 1988). This is a comparative
workload, not C Dhrystone 2.1 DMIPS or proof of stock-T805 performance.

## Prepare and run

Install the INMOS D7205A occam tools, Verilator, a C++ compiler and Python 3.
Make `oc`, `ilink`, `occonf`, `icollect` and `ilist` available on `PATH`.
Run these commands from the repository root:

```sh
python3 scripts/benchmark_tn27.py prepare --output sim/build/tn27
python3 scripts/benchmark_tn27.py simulate --output sim/build/tn27
python3 scripts/benchmark_tn27.py simulate --output sim/build/tn27 --reference
```

Preparation downloads a pinned, SHA-256-checked source. For offline use, supply
that file with `--source FILE`. Generated output stays outside tracked source.
Keep the manifest, all compiler logs, maps, source adaptations and boot images.
The manifest records the compiler commands and argument environment. The checked
image uses default run-time checks; `range-off` uses `-K`, and `checks-off` uses
`-U`. These change error checking, not an optimisation-level setting.

Simulation link-boots each image into a T805-enabled core with 4 KiB internal
RAM and a writable external-memory model. The default clock is 20 MHz, with one
`tick_i` pulse every 20 clocks: the high timer advances every microsecond and the
low timer every 64 microseconds. `--cpu-mhz N` changes both simulated clock rate
and the pulse interval. `--frozen-timers` is an explicit diagnostic and must not
be labelled a real-time result. A source mismatch against a cached snapshot
requires a fresh output directory.

Every run validates the numerical result vector. It retains raw body and
empty-loop cycles, net cycles, instruction count, retirement hash, boot-image
hash and configuration. Net time subtracts only the measured outer empty loop,
following TN27; internal branches, calls and checks remain part of the workload.
The hot-code image keeps the original placed arrays and moves live code and
workspace away from them. The full arrays exceed 4 KiB; hot reads fit internally
but one repeated array store is external. External-memory timing remains part
of the test configuration.

## Prepare the hardware comparison

Preparation also builds three `hardware/` images and a hardware README and
capture template. Run the same hardware images on RTL before using the board:

```sh
python3 scripts/benchmark_tn27.py simulate --output sim/build/tn27 --hardware-image
python3 scripts/benchmark_tn27.py simulate --output sim/build/tn27 --reference --hardware-image
```

These images use a high-priority `TIMER` wrapper. Live application code and
workspace are above the fixed arrays to avoid overlap; consequently these are
not the hot-code simulation layout. Compare identical image hashes and record
the real board's clock and external-memory settings. No A5000 transport adapter
is supplied: use a validated board loader and post-run RAM reader. Host I/O is
outside both measured windows.

After completion, capture all twelve 32-bit check words at `0x80020000` and raw
body/null microseconds at `0x80020030` and `0x80020034`. Confirm the complete check
vector, not merely the initial completion marker. Fill the generated capture
template with the raw values, image hash, processor marking, clock, RAM settings
and capture method, then validate it:

```sh
python3 scripts/benchmark_tn27.py hardware-result --output sim/build/tn27 --capture capture.json
```

Reset for every run, retain all raw captures and repeat at least five times per
variant. Report median and range alongside the individual results. Checked,
`-K` and `-U` scores have different error-checking contracts. RTL execution of a
hardware image validates that image's protocol; it is not a measurement of an
A5000 or T805 chip.

Reset does not necessarily erase RAM. Clear the result and timing area before
launch, or observe the new image clear its final check word to zero before
accepting the subsequent value 66. This prevents a prior run's completed result
from being mistaken for a new capture.

## Reference

INMOS (1988), *Benchmarking the transputer*, Technical Note 27, document
72-TCH-027-00. [Published text and occam listing](https://www.transputer.net/tn/27/tn27.html).
The published T800 score does not identify an exact compiler build or all build
options, and is not an independently established T805 score.
