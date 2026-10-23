"""Independent byte-level MOVE2D results and selector/timing cross-product.

The timing claim covers complete aligned internal rows only (T425 table 11.21).
FAST removes MOVE2D padding even with accurate instruction timing enabled.
Partial, overlapping and external rows retain the existing forward byte semantics.
"""
from scripts.rtl_sources import all_sources

from pathlib import Path
import json
import shutil
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from tpasm import assemble

BASE = 0x80000000
MASK = 0xffffffff
VARIANTS = ("all", "nonzero", "zero")


@unittest.skipUnless(shutil.which("verilator"), "verilator not installed")
class Move2DWordTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.work = ROOT / "sim/build/test_move2d_word"
        cls.work.mkdir(parents=True, exist_ok=True)
        cls.executables = {}
        for mode, algorithm in ((0, 0), (0, 1), (1, 0), (1, 1)):
            obj = cls.work / f"obj{mode}_algorithm{algorithm}"
            command = ["verilator", "--cc", "--exe", "--build", "-j", "2",
                       "-Wno-fatal", "--public-flat-rw",
                       "-I" + str(ROOT / "rtl/t425"), "--top-module", "t425_top", "-GENABLE_OBSERVATION=1",
                       "-GINCLUDE_T800_OPS=1", "-GSELF_TICK=0", "-GMEMORY_BACKEND=1",
                       f"-GACCURATE_INSTRUCTION_TIMING={mode}",
                       f"-GMOVE2D_ALGORITHM={algorithm}",
                       "--Mdir", str(obj), "-o", "move2d_word_sim",
                       "-CFLAGS", "-std=c++17",
                       *map(str, sorted(all_sources(ROOT))),
                       str(ROOT / "tb/tb_t425_move2d_word.cpp")]
            result = subprocess.run(command, capture_output=True, text=True)
            if result.returncode:
                raise RuntimeError(result.stdout + result.stderr)
            cls.executables[mode, algorithm] = obj / "move2d_word_sim"

    def run_case(self, width, rows, variant, src=BASE+0x600, dst=BASE+0xa00,
                 sstride=None, dstride=None, zero_mask=5, old_error=False,
                 timed=False, reset_kind=0):
        sstride = width+4 if sstride is None else sstride
        dstride = width+8 if dstride is None else dstride
        image = bytearray(4096)
        # Patterned data and guards make skipped lanes and excess writes visible.
        for a in range(0x400, 4096):
            image[a] = (a*29+17) % 255+1
        def internal(a):
            return BASE <= a < BASE+4096
        def putword(a, value):
            image[a-BASE:a-BASE+4] = (value & MASK).to_bytes(4, "little")
        for a in range(0x24, 0x40, 4):
            putword(BASE+a, BASE)
        if 0 < width < 256 and 0 < rows < 8:
            for y in range(rows):
                for x in range(width):
                    a = (src+y*sstride+x) & MASK
                    if internal(a):
                        image[a-BASE] = 0 if zero_mask & (1 << (x % 4)) else (x+7*y)%255+1
        setup = "ajw -128\n" + ("seterr\n" if old_error else "")
        setup += f"ldc {sstride & MASK}\nldc {dstride & MASK}\nldc {rows & MASK}\nmove2dinit\n"
        setup += f"ldc {src}\nldc {dst}\nldc {width & MASK}\n"
        program, _ = assemble(setup+f"move2d{variant}\nstopp\n")
        image[0x70:0x70+len(program)] = program
        expected = bytearray(image)
        # Initial process is high priority; MOVE2DINIT uses its fixed parameter area.
        for offset, value in ((0x64, rows), (0x68, dstride), (0x6c, sstride)):
            expected[offset:offset+4] = (value & MASK).to_bytes(4, "little")
        writes = []
        if 0 < width < 256 and 0 < rows < 8:
            for y in range(rows):
                for x in range(width):
                    source = (src+y*sstride+x) & MASK
                    destination = (dst+y*dstride+x) & MASK
                    value = expected[source-BASE] if internal(source) else 0
                    if variant == "all" or (variant == "nonzero" and value) or (variant == "zero" and not value):
                        previous = expected[destination-BASE] if internal(destination) else 0
                        writes.append([destination, previous, value])
                        if internal(destination):
                            expected[destination-BASE] = value
        path = self.work / "program.bin"
        path.write_bytes(image)
        for (mode, algorithm), exe in self.executables.items():
            reference_timing = mode == 1 and algorithm == 0
            if reset_kind == 3 and not reference_timing:
                continue
            with self.subTest(width=width, rows=rows, variant=variant,
                              mode=mode, algorithm=algorithm,
                              src=hex(src), dst=hex(dst), strides=(sstride, dstride), mask=zero_mask):
                command = [str(exe), str(path)]
                if reset_kind:
                    command.append(str(reset_kind))
                run = subprocess.run(command, capture_output=True, text=True)
                self.assertEqual(run.returncode, 0, run.stderr)
                result = json.loads(run.stdout)
                self.assertEqual(result["writes"], writes)
                # ROM software restores the complete fixture image before
                # entry; body effects below MemStart are checked separately.
                self.assertEqual(result["memory"][0x70:], list(expected[0x70:]))
                self.assertEqual(result["regs"], [width & MASK, dst, src])
                self.assertEqual(result["error"], int(old_error))
                self.assertEqual(result["init_latency"], 8 if reference_timing else 6)
                if timed:
                    target = (2*(width//4)+23)*rows
                    if reference_timing:
                        self.assertEqual(result["latency"], target)
                    else:
                        # Every aligned word takes one read and one mask/write
                        # state, even if the filter skips every lane. Each row
                        # adds a cursor state, plus fixed setup/commit work.
                        native = 2*(width//4)*rows + rows + 9
                        self.assertEqual(result["latency"], native)
                        self.assertLessEqual(native, target)
                    if width >= 16 and variant == "all":
                        self.assertGreater(result["words"], 0)

    def test_aligned_rows_timing_and_filters(self):
        for variant in VARIANTS:
            for width in (4, 8, 16, 32, 64, 128):
                for rows in (1, 3):
                    self.run_case(width, rows, variant, timed=True, old_error=rows==3)

    def test_every_zero_lane_mask(self):
        for variant in VARIANTS:
            for mask in range(16):
                self.run_case(16, 2, variant, zero_mask=mask, timed=True)

    def test_partial_unaligned_and_row_strides(self):
        for variant in VARIANTS:
            for width in (1, 2, 3, 5, 7, 9, 15, 17):
                for alignment in range(4):
                    self.run_case(width, 3, variant, src=BASE+0x680+alignment,
                                  dst=BASE+0xa81+(alignment%3), sstride=width+3,
                                  dstride=width+5)
            for stride in (0, -20, 8):
                self.run_case(16, 3, variant, src=BASE+0x680, dst=BASE+0xa80,
                              sstride=stride, dstride=stride)

    def test_forward_overlap_and_executed_code_alias(self):
        for variant in VARIANTS:
            # ACWG leaves overlap undefined. Aligned overlap agrees with the
            # repository's forward-copy convention; unaligned overlap has
            # read-before-pending-write effects and needs a parent RTL oracle.
            for delta in (-4, 0, 4):
                self.run_case(16, 2, variant, src=BASE+0x680, dst=BASE+0x680+delta,
                              sstride=24, dstride=24)
            self.run_case(16, 1, variant, dst=BASE+0x70)
            self.run_case(16, 1, variant, src=BASE+0x70)

    def test_internal_boundary_and_external_stub(self):
        for variant in VARIANTS:
            self.run_case(16, 2, variant, src=BASE+0xff8, dst=BASE+0xa00)
            self.run_case(16, 2, variant, src=BASE+0x680, dst=BASE+0xff8)
            self.run_case(16, 2, variant, src=0x2000, dst=BASE+0xa00)
            self.run_case(16, 2, variant, src=BASE+0x680, dst=0x2000)

    def test_nonpositive_dimensions(self):
        for variant in VARIANTS:
            for width, rows in ((0, 2), (-1, 2), (4, 0), (4, -1)):
                self.run_case(width, rows, variant, old_error=True)

    def test_reset_cancels_read_write_and_row_overhead(self):
        for reset_kind in (1, 2, 3):
            for variant in VARIANTS:
                self.run_case(16, 3, variant, old_error=True,
                              timed=True, reset_kind=reset_kind)
