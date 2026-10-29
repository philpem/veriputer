#!/usr/bin/env python3
"""Snapshot the repository's production HDL inventory for both vendor tools."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import runpy
import shutil
import subprocess

RECIPE_DIR = Path(__file__).resolve().parent
HERE = RECIPE_DIR
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--source", type=Path, default=RECIPE_DIR.parents[1])
parser.add_argument("--revision", help="Snapshot a Git revision instead of the working-tree RTL")
parser.add_argument("--output", type=Path, required=True)
args = parser.parse_args()
root = args.source.resolve()
def git(*arguments):
    return subprocess.check_output(["git", "-C", str(root), *arguments], text=True).strip()
revision = git("rev-parse", args.revision or "HEAD")
inventory_file = root / "scripts/rtl_sources.py"
if args.revision:
    inventory_text = git("show", revision + ":scripts/rtl_sources.py") + "\n"
    inventory = {"__file__": str(inventory_file), "__name__": "rtl_sources_snapshot"}
    exec(compile(inventory_text, str(inventory_file), "exec"), inventory)
else:
    inventory_text = inventory_file.read_text()
    inventory = runpy.run_path(str(inventory_file))
sources = inventory["sources_for"]("t425_hw", root)
headers = [root / name for name in inventory["HEADERS"]]
HERE = args.output.resolve()
HERE.mkdir(parents=True, exist_ok=True)
snapshot = HERE / "snapshot"
if snapshot.exists():
    parser.error("snapshot already exists; use a fresh work area for a new source revision")
records = []
for source in [*sources, *headers]:
    relative = source.relative_to(root)
    destination = snapshot / relative
    destination.parent.mkdir(parents=True, exist_ok=True)
    if args.revision:
        destination.write_bytes(subprocess.check_output(
            ["git", "-C", str(root), "show", revision + ":" + relative.as_posix()]))
    else:
        shutil.copy2(source, destination)
    records.append({"path": relative.as_posix(), "sha256": hashlib.sha256(destination.read_bytes()).hexdigest()})
(snapshot / "rtl_sources.py").write_text(inventory_text)
(HERE / "source-list.txt").write_text("".join("snapshot/" + p.relative_to(root).as_posix() + "\n" for p in sources))
header = (snapshot / "rtl/t425/wrappers/t425_hw.v").read_text().split("\n);", 1)[0]
ports = re.findall(r"\b(input|output)\s+wire\s*(\[[^]]+\])?\s*(\w+)", header)
virtual = []
bits = {"input": 0, "output": 0}
for direction, width, name in ports:
    bounds = [int(n) for n in re.findall(r"\d+", width)]
    bits[direction] += abs(bounds[0] - bounds[1]) + 1 if bounds else 1
    if name != "clk_i":
        target = name + ("[*]" if width else "")
        virtual.append("set_instance_assignment -name VIRTUAL_PIN ON -to {" + target + "}\n")
(HERE / "virtual-pins.tcl").write_text("".join(virtual))
report = {
    "source_directory": str(root),
    "git_head": revision,
    "source_mode": "git revision" if args.revision else "working tree",
    "rtl_worktree_status": None if args.revision else git("status", "--short", "--", "rtl", "scripts/rtl_sources.py"),
    "top": "t425_hw", "port_bits": bits,
    "profile": "Unmodified t425_hw defaults: 1024 RAM words, native memory, observation off, test ops on, T800/FPU off, external tick, serial algorithms, accurate timing off.",
    "sources": records,
}
(HERE / "provenance.json").write_text(json.dumps(report, indent=2) + "\n")
(snapshot / "SHA256SUMS").write_text("".join(r["sha256"] + "  " + r["path"] + "\n" for r in records))
for recipe in ("ise.sh", "quartus.tcl", "core.sdc"):
    shutil.copy2(RECIPE_DIR / recipe, HERE / recipe)
print("Prepared " + str(snapshot) + " at " + revision)
