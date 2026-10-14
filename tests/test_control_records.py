"""Internal CALL/LEND timing, ordered writes, aliasing and boundary guards.

Datasheet tables11.9/11.17 count the basic instruction plus one per prefix.
Check both final-decode-to-commit and final-decode-to-next-byte separately.
External memory in t425_top is the read-zero stub; its fallback must not be
compared with a golden model that stores external RAM.
"""
from scripts.rtl_sources import all_sources


from pathlib import Path
import json
import re
import shutil
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "sim/build/test_control_records"
sys.path.insert(0, str(ROOT / "tools"))
from tpasm import assemble
from golden import Machine


@unittest.skipUnless(shutil.which("verilator"), "verilator not installed")
class ControlRecordsTest(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        BUILD.mkdir(parents=True, exist_ok=True)
        cls.exe = {}
        vr = Path(
            subprocess.check_output(
                ["verilator", "--getenv", "VERILATOR_ROOT"], text=True
            ).strip()
        )
        for mode in range(3):
            obj = BUILD / f"obj{mode}"
            sources = sorted(all_sources(ROOT))
            audit = ROOT / "tb/tb_control_records.cpp"
            probe = ROOT / "tb/tb_control_record_probe.cpp"
            cmd = [
                "verilator",
                "--cc",
                "--exe",
                "--build",
                "--public-flat-rw",
                "-j",
                "2",
                "-Wno-fatal",
                "-I" + str(ROOT / "rtl/t425"),
                "--top-module",
                "t425_top",
                "-GINCLUDE_T800_OPS=1",
                "-GENTRY_WPTR=2147485696",
                f"-GSELF_TICK={int(mode == 2)}",
                f"-GACCURATE_INSTRUCTION_TIMING={int(mode == 1)}",
                "--Mdir",
                str(obj),
                "-o",
                "audit_sim",
                *[str(p) for p in sources],
                str(audit),
                "-CFLAGS",
                "-O2 -std=c++17",
            ]
            with (BUILD / f"build{mode}.log").open("w") as log:
                subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT, check=True)
            cls.exe[mode] = {"audit": obj / "audit_sim"}
            for name, tb in [("trace", ROOT / "tb/tb_t425.cpp"), ("probe", probe)]:
                exe = BUILD / f"{name}{mode}"
                cmd = [
                    "g++",
                    "-O2",
                    "-std=c++17",
                    "-I" + str(obj),
                    "-I" + str(vr / "include"),
                    "-I" + str(vr / "include/vltstd"),
                    str(tb),
                    str(obj / "Vt425_top__ALL.a"),
                    *[
                        str(obj / p)
                        for p in (
                            "verilated.o",
                            "verilated_dpi.o",
                            "verilated_threads.o",
                        )
                    ],
                    "-pthread",
                    "-o",
                    str(exe),
                ]
                subprocess.run(cmd, check=True)
                cls.exe[mode][name] = exe

    def run_case(self, name, blob, mode, timing=True):
        binary = BUILD / f"{name}.bin"
        binary.write_bytes(blob)
        m = Machine(
            iptr=2147483760,
            wptr=2147485696,
            ram_range=(2147483648, 2147487744),
            include_t800_ops=True,
        )
        m.mem.load(2147483760, blob)
        m.run(20 if name == "current_word_alias" else 80)
        gold = [
            {
                k: [list(w) for w in r[k]] if k == "writes" else r[k]
                for k in ("pc", "fn", "op", "A", "B", "C", "Wptr", "writes")
            }
            for r in m.trace
        ]
        trace = BUILD / f"{name}_m{mode}.jsonl"
        p = subprocess.run(
            [
                str(self.exe[mode]["trace"]),
                "--mem-load",
                str(binary),
                "--mem-base",
                "0x80000070",
                "--max-instructions",
                str(len(gold)),
                "--max-cycles",
                "30000",
                "--trace-out",
                str(trace),
            ],
            capture_output=True,
            text=True,
        )
        self.assertEqual(p.returncode, 0, p.stderr)
        actual = [json.loads(x) for x in trace.read_text().splitlines()]
        self.assertEqual(actual, gold, name)
        if not timing:
            return []
        p = subprocess.run(
            [str(self.exe[mode]["audit"]), str(binary)], capture_output=True, text=True
        )
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        (BUILD / f"{name}_m{mode}.log").write_text(p.stdout + p.stderr)
        records = [
            json.loads(x[5:]) for x in p.stdout.splitlines() if x.startswith("EXEC ")
        ]
        accepted = sorted(
            [r["accept"] for r in records]
            + [
                int(re.search("cycle=(\\d+)", x)[1])
                for x in p.stdout.splitlines()
                if x.startswith("PREFIX ")
            ]
        )
        for r in records:
            if r["fn"] == 9 or (r["fn"] == 15 and r["op"] in (32, 33)):
                nxt = min((t for t in accepted if t > r["commit"]))
                occupancy = nxt - r["accept"]
                if r["fn"] == 9:
                    self.assertEqual((r["latency"], occupancy), (5, 7), r)
                elif r["op"] == 32:
                    self.assertEqual((r["latency"], occupancy), (3, 5), r)
                else:
                    continuing = len(actual[records.index(r)]["writes"]) == 2
                    expected = (
                        10
                        if mode == 1 and continuing
                        else (
                            5
                            if mode == 1
                            else 7 if continuing else 5 if r["pc"] % 4 == 3 else 3
                        )
                    )
                    self.assertEqual(occupancy, expected, r)
        return records

    def test_call_alignments(self):
        seen = set()
        for alignment in range(4):
            for pad in range(4):
                for mode in range(3):
                    lead = "pfix 0\n" * pad + "call target\nstopp\n"
                    for n in range(40):
                        try:
                            blob, sym = assemble(lead + "ldc 0\n" * n + "target:ret\n")
                        except ValueError:
                            continue
                        if sym["target"] == 32 + alignment:
                            break
                    else:
                        self.fail("cannot align target")
                    records = self.run_case(f"call_p{pad}_t{alignment}", blob, mode)
                    seen.update((r["pc"] % 4 for r in records if r["fn"] == 9))
        self.assertEqual(seen, {0, 1, 2, 3})

    def test_lend_alignments_and_counts(self):
        for count in (1, 2):
            for pos in range(4):
                src = f"ldc 0\nstl 0\nldc {count}\nstl 1\nldlp 0\nldc 2\n"
                head = assemble(src)[0]
                pad = (pos - len(head) - 1) % 4
                blob = assemble(src + "pfix 0\n" * pad + "lend\nstopp\n")[0]
                for mode in range(3):
                    self.run_case(f"lend_c{count}_p{pos}", blob, mode)

    def test_registers_nested_calls_and_code_alias(self):
        cases = {
            "registers": "ldc 123\nldc 456\nldc 789\ncall fn\nstopp\nfn:ret\n",
            "nested": "ldc 123\nldc 456\nldc 789\ncall fn\nstopp\nfn:call fn2\nret\nfn2:ret\n",
            "code_alias": "ldc 123\nldc 456\nldc 789\najw -475\ncall fn\nstopp\n"
            + "ldc 0\n" * 40
            + "fn:ret\n",
            "current_word_alias": "ldc 0\nldc 456\nldc 789\najw -480\ncall fn\nstopp\n"
            + "ldc 0\n" * 40
            + "fn:ret\n",
            "negative_count": "ldc 10\nstl 0\nldc -2\nstl 1\nldlp 0\nldc 2\nlend\nstopp\n",
            "lend_registers": "ldc 10\nstl 0\nldc 2\nstl 1\nldc 789\nldlp 0\nldc 2\nlend\nstopp\n",
        }
        for name, src in cases.items():
            for mode in range(3):
                self.run_case(name, assemble(src)[0], mode, False)

    def test_virtual_clock_quanta(self):
        for name, source in {
            "call_clock": "ldtimer\nstl 4\ncall fn\nldtimer\nstl 5\nstopp\nfn:ret\n",
            "lend_clock": "ldtimer\nstl 4\nldc 0\nstl 0\nldc 2\nstl 1\nldlp 0\nldc 2\nlend\nldtimer\nstl 5\nstopp\n",
        }.items():
            self.run_case(name, assemble(source)[0], 2, False)

    def test_reset_engine_guard_and_slice(self):
        call = BUILD / "probe_call.bin"
        call.write_bytes(
            assemble("ldc 123\nldc 456\nldc 789\ncall fn\nstopp\nfn:ret\n")[0]
        )
        lend = BUILD / "probe_lend.bin"
        lend.write_bytes(
            assemble("ldc 0\nstl 0\nldc 2\nstl 1\nldlp 0\nldc 2\nlend\nstopp\n")[0]
        )
        for mode in range(3):
            for kind, phase, binary in [
                (0, 117, call),
                *((0, s, lend) for s in (118, 119, 121, 122)),
                (1, 0, call),
                (1, 0, lend),
                (2, 0, lend),
                (3, 117, call),
                (3, 119, lend),
                (3, 121, lend),
            ]:
                p = subprocess.run(
                    [str(self.exe[mode]["probe"]), str(binary), str(kind), str(phase)],
                    capture_output=True,
                    text=True,
                )
                (
                    BUILD / f"probe_m{mode}_k{kind}_p{phase}_{binary.stem}.log"
                ).write_text(p.stdout + p.stderr)
                self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
                if kind == 1:
                    self.assertRegex(
                        p.stdout, "CONTROL_DONE clocks(?:8|9) writes\\d+ fast0"
                    )
                if kind == 2:
                    self.assertIn("W 2147485700 1", p.stdout)
                    self.assertIn("W 2147485696 1", p.stdout)
                    self.assertIn("W 2147485692 ", p.stdout)


if __name__ == "__main__":
    unittest.main()
