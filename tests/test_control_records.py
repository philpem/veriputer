"""Internal CALL/LEND timing, ordered writes, aliasing and boundary guards.

Datasheet tables11.9/11.17 count the basic instruction plus one per prefix.
Check both final-decode-to-commit and final-decode-to-next-byte separately.
External memory in t425_top is the read-zero stub; its fallback must not be
compared with a golden model that stores external RAM.
"""
from tests.control_boot_setup import write_boot, high_wait_setup, slice_preamble
from scripts.control_build_cache import build_all
from cpu_boot import build_link_image
from scripts.run_link import golden_trace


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
        cls.exe = build_all()
        # Prewarm the genuine ROM model in setup so cache-only misses retain
        # the build runner's typed routing rather than failing inside a case.
        from scripts.run_sim import build
        cls.rom_exe = build('rom_boot')

    def run_case(self, name, blob, mode, timing=True, link_boot=True, virtual_rom=False):
        if virtual_rom:
            self.assertEqual(mode, 2)
            self.assertFalse(timing)
            return ControlRecordsTest._run_virtual_rom_case(self, name, blob)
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
        startup = 0
        expected = gold
        load_args = ['--mem-load', str(binary), '--mem-base', '0x80000070']
        if link_boot:
            program = build_link_image(blob, workspace=0x80000800)
            boot_path = binary.with_name(binary.name + '.boot')
            boot_path.write_bytes(program.stream)
            startup = len(golden_trace(program, 0, include_t800_ops=True))
            expected = golden_trace(program, 20 if name == 'current_word_alias' else 80,
                                    include_t800_ops=True)
            gold = expected[startup:]
            load_args = ['--link-stream', str(boot_path)]
        trace = BUILD / f"{name}_m{mode}.jsonl"
        p = subprocess.run(
            [
                str(self.exe[mode]["trace"]),
                *load_args,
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
        full_trace = [json.loads(x) for x in trace.read_text().splitlines()]
        self.assertEqual(full_trace, expected, name)
        if link_boot:
            self.assertEqual(full_trace[startup]['pc'], program.entry_pc)
            self.assertEqual(tuple(full_trace[startup - 1][k] for k in ('A', 'B', 'C', 'Wptr')),
                             (0, 0, 0, program.workspace))
        actual = full_trace[startup:]
        if not timing:
            return []
        p = subprocess.run(
            [str(self.exe[mode]["audit"]), str(binary),
             *(["--link-boot"] if link_boot else [])], capture_output=True, text=True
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

    def _run_virtual_rom_case(self, name, blob):
        from cpu_boot import build_rom_image
        from scripts.run_rom import golden_trace as rom_trace
        # These fixtures use relative branches/calls and workspace data only.
        # Preserve their raw body bytes when relocating to the shared ROM.
        # ROM startup has no blocking IN: its independent virtual calendar is
        # exactly one quantum per decoded retirement, with no loader idle time.
        program = build_rom_image(blob, workspace=0x80000800)
        binary = BUILD / f'{name}.bin'
        binary.write_bytes(blob)
        image = BUILD / f'{name}.rom'
        image.write_bytes(program.image)
        trace = BUILD / f'{name}_m2.jsonl'
        expected = rom_trace(program, 80)
        startup = len(rom_trace(program, 0))
        (BUILD / f'{name}_golden.jsonl').write_text(
            ''.join(json.dumps(row) + '\n' for row in expected))
        result = subprocess.run([
            str(self.rom_exe), '--rom', str(image),
            '--test-entry', hex(program.entry_pc), '--steps', '80',
            '--max-cycles', '30000', '--trace-out', str(trace),
            '--mem-out', str(BUILD / f'{name}_mem.json')],
            capture_output=True, text=True)
        (BUILD / f'{name}_m2.log').write_text(result.stdout + result.stderr)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        records = [json.loads(line) for line in trace.read_text().splitlines()]
        self.assertEqual(records, expected, name)
        self.assertEqual(records[startup]['pc'], program.entry_pc)
        reads = [(index, row) for index, row in enumerate(records)
                 if row['fn'] == 15 and row['op'] == 0x22]
        self.assertEqual(len(reads), 2)
        # No clock-setting instruction, copy quantum or descheduling occurs
        # before these reads. Low clock increments every 64 retirements from
        # reset, including the complete software startup, not just the body.
        for index, row in reads:
            self.assertEqual(row['A'], index // 64, (name, index, row))
        first, second = reads
        delta = (second[1]['A'] - first[1]['A']) & 0xffffffff
        self.assertEqual(delta, second[0] // 64 - first[0] // 64)
        self.assertEqual(delta, 1 if name.endswith('_rollover') else 0)
        return []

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
            blob = assemble(source)[0]
            self.run_case(name, blob, 2, False, virtual_rom=True)
            # Preserve the original body as an exact suffix; ordinary LDCs
            # move the first read to quantum 63 without setting either clock.
            self.run_case(name + '_rollover', bytes([0x40]) * 50 + blob,
                          2, False, virtual_rom=True)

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
                image = binary
                if kind == 2:
                    image = BUILD / 'probe_slice.bin'
                    image.write_bytes(slice_preamble() + binary.read_bytes())
                write_boot(image, high_wait_setup('out') if kind == 1 else '')
                p = subprocess.run(
                    [str(self.exe[mode]["probe"]), str(image), str(kind), str(phase),
                     *(['--virtual-tick'] if mode == 2 else [])],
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
