#!/usr/bin/env python3
"""Bounded xc7 BRAM gate, not a placed/routed design or LUT resource estimate."""
import argparse
from collections import Counter
import json
import re
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.rtl_sources import source_path

ROOT = Path(__file__).resolve().parents[1]
CORE = (
    "t425_div t425_mul t425_shift t425_longshift t425_norm t425_bitcnt t425_crc t805_fp_stack t805_fp_arith t805_fp_convert t805_fp_special core_regs mem_arb mem_bram mem_core mem_ext "
    "link_boot link_port link_engine link_serial t425_core t425_top t425_hw"
).split()
# Representative zero, odd and power-of-two RAM geometries.
RAM_SIZES = (0, 1, 29, 257, 1001, 1024, 1537, 4097)
MAX_RAM_WORDS = 536870911


def ram_words(value):
    """Reject depths whose exclusive end wraps the 32-bit memory map."""
    words = int(value)
    if not 0 <= words <= MAX_RAM_WORDS:
        raise argparse.ArgumentTypeError("RAM words must be in 0..536870911")
    return words
CONFIGS = {
    "default": (1, 0, 0, 0),
    "optional": (0, 1, 1, 0),
    "sync-tick": (1, 0, 0, 1),
}


def resources(design):
    """Count only reachable instances (never library cell definitions)."""
    modules = design["modules"]
    totals = Counter()

    def visit(name, stack):
        if name in stack:
            raise ValueError("recursive module hierarchy")
        for cell in modules[name].get("cells", {}).values():
            kind = cell["type"]
            module = modules.get(kind, {})
            attrs = module.get("attributes", {})
            if module and not any(int(str(attrs.get(a, "0")), 2)
                                  for a in ("blackbox", "whitebox")):
                visit(kind, stack + (name,))
            else:
                totals[kind] += 1
    visit("t425_hw", ())
    return totals


def validate_resources(counts, words):
    brams = sum(n for kind, n in counts.items()
                if kind.startswith(("RAMB18", "RAMB36")))
    if words >= 256 and not brams:
        raise ValueError("internal RAM did not infer Xilinx block RAM")
    capacity = sum(n * (36864 if kind.startswith("RAMB36") else 18432)
                   for kind, n in counts.items()
                   if kind.startswith(("RAMB18", "RAMB36")))
    if brams and capacity < words * 32:
        raise ValueError("inferred BRAM capacity is smaller than internal RAM")
    if not words and brams:
        raise ValueError("zero-RAM configuration unexpectedly retained BRAM")
    if any(kind.startswith(("$mem", "$__XILINX")) for kind in counts):
        raise ValueError("unmapped memory remains after map_ffram")
    return brams


def memory_wrapper(words):
    """Focused RAM geometry probe; reset and every real memory port stay live."""
    source = (ROOT / "rtl/t425/memory/mem_core.v").read_text()
    header = source[source.index("module mem_core"):source.index("\n);")]
    ports = re.findall(r"(input|output)\s+wire\s*(\[[^]]+\])?\s*(\w+)", header)
    ports = [(direction, (f"[{max(12, (words - 1).bit_length()) - 1}:0]"
                          if name == "load_widx_i" else width), name)
             for direction, width, name in ports]
    constants = {"load_en_i": "1'b0", "load_widx_i": "0",
                 "load_data_i": "32'b0"}
    declarations = [f"    {direction} wire {width} {name}"
                    for direction, width, name in ports if name not in constants]
    connections = [f"        .{name}({constants.get(name, name)})"
                   for _, _, name in ports]
    return ("\x60default_nettype none\nmodule t425_hw(\n"
            + ",\n".join(declarations) + "\n);\n"
            + f"mem_core #(.INT_RAM_WORDS({words})) ram (\n"
            + ",\n".join(connections) + "\n);\nendmodule\n")


def run_case(yosys, config, words, timeout, directory, memory_only=False):
    test, t800, self_tick, sync = CONFIGS[config]
    stem = directory / f"{config}-{words}"
    if memory_only:
        stem = directory / f"memory-{words}"
    netlist = stem.with_suffix(".json")
    log = stem.with_suffix(".log")
    script = stem.with_suffix(".ys")
    if memory_only:
        wrapper = directory / "memory_hw.v"
        wrapper.write_text(memory_wrapper(words))
        read = f'read_verilog -Irtl/t425 rtl/t425/memory/mem_core.v "{wrapper}";\n'
        parameters = ""
    else:
        read = "read_verilog -Irtl/t425 " + " ".join(str(source_path(n + ".v").relative_to(ROOT)) for n in CORE) + ";\n"
        parameters = (
            f"chparam -set INT_RAM_WORDS {words} -set INCLUDE_TEST_OPS {test} "
            f"-set INCLUDE_T800_OPS {t800} -set INCLUDE_T805_FPU 0 -set SELF_TICK {self_tick} "
            f"-set SYNC_TICK {sync} t425_hw;\n")
    script.write_text(
        read + parameters +
        # Yosys -run's stop label is exclusive. Load the xc7 library,
        # then lower/flatten the complete design so loader constants reach
        # the RAM. This gate deliberately omits FSM, DSP/ALU and SAT share
        # optimizations: it reports generic logic, not final device usage.
        "synth_xilinx -top t425_hw -family xc7 -run begin:prepare;\n"
        "proc; flatten; opt; memory -nomap; opt_clean;\n"
        # Include map_ffram (stop at fine) to lower non-BRAM register banks.
        "synth_xilinx -top t425_hw -family xc7 -noiopad "
        "-run map_memory:fine;\n"
        # Clean memory_map padding before checking detailed RTL connectivity.
        "opt -full;\n"
        "check -assert -force-detailed-loop-check;\n"
        # Export the selected design; newer device-library models contain processes.
        f'write_json -selected "{netlist}";\n'
    )
    with log.open("w") as output:
        subprocess.run([yosys, "-Q", "-T", "-s", str(script)], cwd=ROOT,
                       stdout=output, stderr=subprocess.STDOUT,
                       check=True, timeout=timeout)
    counts = resources(json.loads(netlist.read_text()))
    brams = validate_resources(counts, words)
    report = {"scope": "mem_core" if memory_only else "t425_hw",
              "config": config, "ram_words": words, "family": "xc7",
              "stage": "map_ffram (before ABC; logic cells are unmapped)",
              "bram_cells": brams, "cells": dict(sorted(counts.items()))}
    stem.with_suffix(".resources.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report), flush=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--yosys", default="yosys")
    parser.add_argument("--memory-only", action="store_true",
                        help="cheap RAM inference probe, not full hardware synthesis")
    parser.add_argument("--ram-words", nargs="+", type=ram_words,
                        default=None)
    parser.add_argument("--configs", nargs="+", choices=CONFIGS,
                        default=None)
    parser.add_argument("--timeout", type=int, default=300,
                        help="maximum seconds per configuration (default: 300)")
    parser.add_argument("--output-dir", type=Path,
                        default=ROOT / "sim/build/fpga")
    args = parser.parse_args(argv)
    if args.timeout <= 0:
        parser.error("--timeout must be positive")
    yosys = shutil.which(args.yosys)
    if yosys is None:
        parser.error(f"required synthesis tool missing: {args.yosys}")
    args.output_dir = args.output_dir.resolve()
    args.output_dir.mkdir(parents=True, exist_ok=True)
    try:
        # Temporary scripts/netlists avoid stale results; retain reports/logs.
        with tempfile.TemporaryDirectory(prefix="fpga-", dir=args.output_dir) as tmp:
            work = Path(tmp)
            for config in args.configs or (("default",) if args.memory_only else CONFIGS):
                # Full hardware default and optional branches run once each.
                # Geometry uses focused RAM probes, not repeated core synth.
                # Explicit --ram-words requests a Cartesian hardware matrix.
                sizes = args.ram_words or (
                    RAM_SIZES if args.memory_only else (1024,))
                for words in sizes:
                    try:
                        run_case(yosys, config, words, args.timeout, work, args.memory_only)
                    finally:
                        for artifact in work.glob("*.log"):
                            shutil.copy2(artifact, args.output_dir / artifact.name)
                        for artifact in work.glob("*.resources.json"):
                            shutil.copy2(artifact, args.output_dir / artifact.name)
            if not args.memory_only and args.ram_words is None:
                for words in RAM_SIZES:
                    if words == 1024:
                        continue  # already covered by the full hardware run
                    try:
                        run_case(yosys, "default", words, args.timeout, work, True)
                    finally:
                        for artifact in work.glob("*.log"):
                            shutil.copy2(artifact, args.output_dir / artifact.name)
                        for artifact in work.glob("*.resources.json"):
                            shutil.copy2(artifact, args.output_dir / artifact.name)
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired,
            ValueError, OSError) as exc:
        print(f"FPGA gate FAILED: {exc}; logs: {args.output_dir}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
