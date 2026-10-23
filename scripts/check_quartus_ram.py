#!/usr/bin/env python3
"""Optional Cyclone II standalone RAM inference gate; retains vendor evidence."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.rtl_sources import sources_for

ROOT = Path(__file__).resolve().parents[1]
EXPECTED_BITS = 1024 * 32
# The current controller uses 69 registers. Allow glue changes while rejecting
# storage implemented as thousands of flip-flops, even with partial RAM mapping.
MAX_REGISTERS = 256


def validate_summary(summary):
    fields = dict(re.findall(r"^\s*([^:\n]+?)\s*:\s*(.*?)\s*$", summary, re.M))
    if not fields.get("Analysis & Synthesis Status", "").startswith("Successful"):
        raise ValueError("Quartus analysis and synthesis did not succeed")
    counts = {}
    for field in ("Total memory bits", "Total registers"):
        value = fields.get(field, "")
        if not re.fullmatch(r"[0-9]+(?:,[0-9]{3})*", value):
            raise ValueError(f"missing or invalid {field}")
        counts[field] = int(value.replace(",", ""))
    if counts["Total memory bits"] != EXPECTED_BITS:
        raise ValueError(f"expected {EXPECTED_BITS} memory bits: {counts}")
    if counts["Total registers"] > MAX_REGISTERS:
        raise ValueError(f"register budget {MAX_REGISTERS} exceeded: {counts}")
    return counts


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    runner = parser.add_mutually_exclusive_group()
    runner.add_argument("--quartus-sh", default="quartus_sh", help="native Quartus executable")
    runner.add_argument("--docker-image", help="existing image providing quartus_sh")
    parser.add_argument("--output-dir", type=Path, default=ROOT / "sim/build/quartus-ram")
    parser.add_argument("--timeout", type=int, default=120, help="vendor runtime limit in seconds")
    args = parser.parse_args(argv)
    if args.timeout <= 0:
        parser.error("--timeout must be positive")
    args.output_dir.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="run-", dir=args.output_dir.resolve()))
    (work / "sources").mkdir()
    (work / "tmp").mkdir()
    hashes = {}
    staged = []
    for source in sources_for("mem_core", ROOT):
        source = Path(source)
        destination = work / "sources" / source.name
        shutil.copyfile(source, destination)
        hashes[str(source.relative_to(ROOT))] = hashlib.sha256(destination.read_bytes()).hexdigest()
        staged.append(destination.name)
    assignments = "\n".join(f"set_global_assignment -name VERILOG_FILE sources/{name}" for name in staged)
    (work / "check_ram.tcl").write_text('''package require ::quartus::project
package require ::quartus::flow
project_new ram_probe -overwrite
set_global_assignment -name FAMILY "Cyclone II"
set_global_assignment -name DEVICE EP2C35F484C8
set_global_assignment -name TOP_LEVEL_ENTITY mem_core
set_global_assignment -name VERILOG_INPUT_VERSION VERILOG_2001
set_global_assignment -name PROJECT_OUTPUT_DIRECTORY output_files
set_global_assignment -name NUM_PARALLEL_PROCESSORS 1
''' + assignments + '''
execute_module -tool map
project_close
''')
    vendor = ["timeout", "--kill-after=5s", str(args.timeout), args.quartus_sh,
              "--64bit", "-t", "check_ram.tcl"]
    command = vendor
    if args.docker_image:
        command = ["docker", "run", "--rm", "--init", "--pull=never", "--user",
                   f"{os.getuid()}:{os.getgid()}", "--env", "HOME=/tmp", "--env", "TMPDIR=/work/tmp",
                   "--mount", f"type=bind,source={work},target=/work", "--workdir", "/work",
                   args.docker_image, *vendor]
    report = {"command": command, "source_sha256": hashes,
              "git_revision": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
              "source_status": subprocess.check_output(["git", "status", "--porcelain", "--", *hashes], cwd=ROOT, text=True),
              "expected_memory_bits": EXPECTED_BITS, "max_registers": MAX_REGISTERS,
              "scope": "standalone 1024-word mem_core map; no placement, timing or whole-core qualification"}
    try:
        if args.docker_image:
            report["docker_image_id"] = subprocess.check_output(
                ["docker", "image", "inspect", "--format={{.Id}}", args.docker_image],
                text=True, stderr=subprocess.STDOUT).strip()
        env = dict(os.environ, TMPDIR=str(work / "tmp"))
        with (work / "quartus.log").open("w") as log:
            result = subprocess.run(command, cwd=work, env=env, stdout=log, stderr=subprocess.STDOUT)
        report["returncode"] = result.returncode
        if result.returncode:
            raise ValueError(f"Quartus command exited {result.returncode}")
        summary = (work / "output_files/ram_probe.map.summary").read_text()
        report["summary"] = summary
        report["resources"] = validate_summary(summary)
        report["success"] = True
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        report.update(success=False, error=str(error))
    (work / "result.json").write_text(json.dumps(report, indent=2) + "\n")
    print(f"{'PASS' if report['success'] else 'FAIL'}: {work / 'result.json'}")
    if not report["success"]:
        print(report["error"], file=sys.stderr)
    return 0 if report["success"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
