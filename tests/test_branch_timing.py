"""Control-flow timing includes refill and separately accounts for prefixes.

T425 tables11.9/11.17: basic J3, CJ4/2, GCALL4; each prefix adds one
clock. RET's existing read-plus-refill path remains five basic clocks.
"""

from pathlib import Path
import json
import re
import shutil
import subprocess
import unittest

import tests.test_control_records as control_records
from tpasm import assemble

BUILD = control_records.BUILD
ROOT = control_records.ROOT


@unittest.skipUnless(shutil.which("verilator"), "verilator not installed")
class BranchTimingTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Reuse the control-record harness configuration and its cached builds.
        control_records.ControlRecordsTest.setUpClass.__func__(cls)
        verilator_root = Path(
            subprocess.check_output(
                ["verilator", "--getenv", "VERILATOR_ROOT"], text=True
            ).strip()
        )
        for mode in range(3):
            obj = BUILD / f"obj{mode}"
            exe = BUILD / f"branch_probe{mode}"
            command = [
                "g++",
                "-O2",
                "-std=c++17",
                "-I" + str(obj),
                "-I" + str(verilator_root / "include"),
                "-I" + str(verilator_root / "include/vltstd"),
                str(ROOT / "tb/tb_branch_timing.cpp"),
                str(obj / "Vt425_top__ALL.a"),
                *[
                    str(obj / name)
                    for name in (
                        "verilated.o",
                        "verilated_dpi.o",
                        "verilated_threads.o",
                    )
                ],
                "-pthread",
                "-o",
                str(exe),
            ]
            subprocess.run(command, check=True)
            cls.exe[mode]["branch_probe"] = exe

    def run_case(self, name, blob, mode):
        control_records.ControlRecordsTest.run_case(
            self, name, blob, mode, timing=False
        )
        binary = BUILD / f"{name}.bin"
        result = subprocess.run(
            [str(self.exe[mode]["audit"]), str(binary)], capture_output=True, text=True
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        (BUILD / f"{name}_m{mode}.log").write_text(result.stdout + result.stderr)
        records = [
            json.loads(line[5:])
            for line in result.stdout.splitlines()
            if line.startswith("EXEC ")
        ]
        prefixes = [
            int(re.search(r"cycle=(\d+)", line)[1])
            for line in result.stdout.splitlines()
            if line.startswith("PREFIX ")
        ]
        accepted = sorted([r["accept"] for r in records] + prefixes)
        for record in records:
            if record["fn"] not in (0, 10) and not (
                record["fn"] == 15 and record["op"] == 6
            ):
                continue
            next_byte = min(t for t in accepted if t > record["commit"])
            occupancy = next_byte - record["accept"]
            if mode == 1:
                expected = (
                    3
                    if record["fn"] == 0
                    else 2 if record["fn"] == 10 and record["a_in"] else 4
                )
            else:
                expected = (
                    1
                    if record["fn"] == 10 and record["a_in"] and record["pc"] % 4 != 3
                    else 2
                )
            self.assertEqual(occupancy, expected, record)
            expected_commit = (
                (2 if record["fn"] == 0 or record["fn"] == 10 and record["a_in"] else 3)
                if mode == 1
                else 1
            )
            self.assertEqual(record["latency"], expected_commit, record)
        return records

    def test_invalidated_ready_prefetch_keeps_target_instruction(self):
        # Busy arrives on the speculative completion edge. Padding must not
        # leave a marker that consumes stale architectural read data.
        for opcode in ("j", "cj_taken", "cj_not", "gcall"):
            for align in range(4):
                lead = "ldc 0\n" if opcode == "cj_taken" else ""
                if opcode == "cj_not":
                    lead = "ldc 1\npfix 0\npfix 0\n"
                if opcode == "gcall":
                    lead = f"ldc {0x80000070 + 32 + align}\n"
                instruction = (
                    "gcall" if opcode == "gcall"
                    else "j target" if opcode == "j" else "cj target"
                )
                if opcode == "cj_not":
                    blob, symbols = assemble(
                        lead + instruction + "\ntarget:ldc 7\nstopp\n"
                    )
                else:
                    for n in range(40):
                        try:
                            blob, symbols = assemble(
                                lead + instruction + "\nstopp\n"
                                + "ldc 0\n" * n + "target:ldc 7\nstopp\n"
                            )
                        except ValueError:
                            continue
                        if symbols["target"] == 32 + align:
                            break
                    else:
                        self.fail("cannot align target")
                binary = BUILD / f"invalidated_{opcode}_{align}.bin"
                binary.write_bytes(blob)
                for mode in range(3):
                    result = subprocess.run(
                        [str(self.exe[mode]["branch_probe"]), str(binary),
                         "9", str(symbols["target"])],
                        capture_output=True, text=True,
                    )
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                    self.assertIn("TARGET_OK", result.stdout)

    def test_pending_prefetch_waits_for_response(self):
        binary = BUILD / "held_prefetch.bin"
        binary.write_bytes(bytes((
            0x07, 0x40, 0x40, 0x40, 0x40, 0x40, 0x40, 0x40,
            0x47, 0x21, 0xF5, 0,
        )))
        for mode in range(3):
            result = subprocess.run(
                [str(self.exe[mode]["branch_probe"]), str(binary), "11", "8"],
                capture_output=True, text=True,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("TARGET_OK", result.stdout)

    def test_discarded_sequential_marker_refetches(self):
        binary = BUILD / "discarded_seq_marker.bin"
        binary.write_bytes(bytes((0x47, 0x21, 0xF5, 0)))
        for mode in range(3):
            result = subprocess.run(
                [str(self.exe[mode]["branch_probe"]), str(binary), "10", "0"],
                capture_output=True, text=True,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("TARGET_OK", result.stdout)

    def test_all_opcode_and_target_alignments(self):
        for opcode in ("j", "cj_taken", "cj_not", "gcall"):
            seen = set()
            for target in range(4):
                for pad in range(4):
                    lead = (
                        "ldc 0\n"
                        if opcode == "cj_taken"
                        else "ldc 1\n" if opcode == "cj_not" else ""
                    )
                    if opcode == "gcall":
                        lead = f"ldc {0x80000070 + 32 + target}\n"
                    instruction = (
                        "gcall"
                        if opcode == "gcall"
                        else "j target" if opcode == "j" else "cj target"
                    )
                    start = lead + "pfix 0\n" * pad + instruction + "\nstopp\n"
                    for n in range(40):
                        try:
                            blob, symbols = assemble(
                                start + "ldc 0\n" * n + "target:ldc 7\nstopp\n"
                            )
                        except ValueError:
                            continue
                        if symbols["target"] == 32 + target:
                            break
                    else:
                        self.fail("cannot align branch target")
                    for mode in range(3):
                        records = self.run_case(
                            f"branch_{opcode}_p{pad}_t{target}", blob, mode
                        )
                        seen.update(
                            r["pc"] % 4
                            for r in records
                            if r["fn"] in (0, 10) or r["fn"] == 15 and r["op"] == 6
                        )
            self.assertEqual(seen, {0, 1, 2, 3})

    def test_prefix_refill_and_sustained_loops(self):
        cases = {
            "sameword": "loop:j loop\n",
            "crossword": "j loop\nldc 0\nldc 0\nloop:j loop\n",
        }
        for name, source in cases.items():
            blob, _ = assemble(source)
            for mode in range(3):
                control_records.ControlRecordsTest.run_case(
                    self, name, blob, mode, timing=False
                )
                result = subprocess.run(
                    [
                        str(self.exe[mode]["branch_probe"]),
                        str(BUILD / f"{name}.bin"),
                        "8",
                        "0",
                    ],
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                # Fifty additional encoded branches, including their NFIX.
                expected = 200 if mode == 1 or name == "crossword" else 150
                self.assertIn(f"LOOP_CLOCKS {expected}", result.stdout)

    def test_reset_analyse_engine_and_boundary_diversions(self):
        j = BUILD / "guard_j.bin"
        j.write_bytes(assemble("j 0\nldc 7\nstopp\n")[0])
        cj = BUILD / "guard_cj.bin"
        cj.write_bytes(assemble("ldc 0\ncj target\nldc 9\ntarget:ldc 7\nstopp\n")[0])
        gcall = BUILD / "guard_gcall.bin"
        gcall.write_bytes(assemble("ldc 0x8000007a\ngcall\nldc 0\nldc 7\nstopp\n")[0])
        commands = [
            (0, 1, j),
            (0, 1, cj),
            (0, 2, cj),
            (0, 1, gcall),
            (0, 2, gcall),
            (1, 0, j),
            (2, 0, j),
            (2, 0, cj),
            (2, 0, gcall),
            (3, 0, j),
            (4, 0, j),
            (5, 0, j),
            (6, 0, j),
            (7, 0, j),
            (7, 0, cj),
            (7, 0, gcall),
        ]
        for kind, left, binary in commands:
            result = subprocess.run(
                [str(self.exe[1]["branch_probe"]), str(binary), str(kind), str(left)],
                capture_output=True,
                text=True,
            )
            (BUILD / f"branch_guard_k{kind}_p{left}_{binary.stem}.log").write_text(
                result.stdout + result.stderr
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_virtual_timer_quanta(self):
        source = (
            "ldtimer\nstl 4\nldc 0\ncj target\nldc 999\ntarget:ldtimer\nstl 5\nstopp\n"
        )
        control_records.ControlRecordsTest.run_case(
            self, "branch_clock", assemble(source)[0], 2, timing=False
        )


if __name__ == "__main__":
    unittest.main()
