"""End-to-end test: tpasm assembles a program, the golden model executes it."""

from contextlib import redirect_stdout
import io
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from tpasm import AsmError, assemble, assemble_file
from golden import Machine, s32


PROG = """
        ; compute 6 + 7 * 3 into slot 0, then spin
        ldc 3
        ldc 7
        mul          ; A = 21
        ldc 6
        add          ; A = 27
        ajw -4       ; make a workspace slot
        stl 0        ; slot 0 = 27
        ldl 0
        adc 1        ; A = 28
        stl 0
        spin:
        j spin       ; halt loop
"""

PROG2 = """
        ; memory ops via ldnl/stnl and byte ops
        ajw -8
        ldc 0x1234
        stl 1         ; slot 1 = 0x1234
        ldlp 1
        ldnl 0        ; A = slot 1 = 0x1234  (ldlp 1 -> addr of slot 1; ldnl 0 same slot)
        adc -0x1234   ; A = 0
        cj done
        ldc 1
        stl 2         ; mark failure
        done:
        j done
"""


class TestAsmFiles(unittest.TestCase):
    def run_cli(self, source, binary, listing):
        command = [sys.executable, str(Path(__file__).resolve().parents[1] / 'tools/tpasm.py'),
                   str(source), '-o', str(binary)]
        if listing is not None:
            command += ['-l', str(listing)]
        return subprocess.run(command, capture_output=True, text=True)

    def test_file_api_matches_cli_with_optional_listing(self):
        for with_listing in (False, True):
            with self.subTest(listing=with_listing), tempfile.TemporaryDirectory() as temporary:
                directory = Path(temporary)
                source, binary = directory / 'input.asm', directory / 'output.bin'
                listing = directory / 'output.lst' if with_listing else None
                source.write_text('entry: .byte 7,255\n')
                output = io.StringIO()
                with redirect_stdout(output):
                    assemble_file(source, binary, listing)
                self.assertEqual(binary.read_bytes(), b'\x07\xff')
                if listing is not None:
                    self.assertEqual(listing.read_text(), '00000000  entry\n')
                    listing.unlink()
                binary.unlink()
                cli = self.run_cli(source, binary, listing)
                self.assertEqual(cli.returncode, 0, cli.stderr)
                self.assertEqual(cli.stdout, output.getvalue())
                self.assertEqual(cli.stdout, f'{binary}: 2 bytes, 1 labels\n')
                self.assertEqual(binary.read_bytes(), b'\x07\xff')
                if listing is not None:
                    self.assertEqual(listing.read_text(), '00000000  entry\n')

    def test_listing_orders_addresses_and_preserves_tied_label_order(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            source, binary, listing = (directory / name for name in
                                       ('input.asm', 'output.bin', 'output.lst'))
            source.write_text('.org 16\nhigh: .byte 170\n.org 0\nz_first:\na_second: .byte 1\n')
            with redirect_stdout(io.StringIO()):
                assemble_file(source, binary, listing)
            self.assertEqual(listing.read_text(),
                             '00000000  z_first\n00000000  a_second\n00000010  high\n')

    def test_input_failures_do_not_create_outputs(self):
        for malformed in (False, True):
            with self.subTest(malformed=malformed), tempfile.TemporaryDirectory() as temporary:
                directory = Path(temporary)
                source, binary, listing = (directory / name for name in
                                           ('input.asm', 'output.bin', 'output.lst'))
                if malformed:
                    source.write_text('unknown_instruction\n')
                output = io.StringIO()
                error_type = AsmError if malformed else FileNotFoundError
                with redirect_stdout(output), self.assertRaises(error_type) as raised:
                    assemble_file(source, binary, listing)
                self.assertEqual(output.getvalue(), '')
                self.assertFalse(binary.exists())
                self.assertFalse(listing.exists())
                cli = self.run_cli(source, binary, listing)
                self.assertNotEqual(cli.returncode, 0)
                self.assertIn(str(raised.exception), cli.stderr)
                self.assertEqual(cli.stdout, '')
                self.assertFalse(binary.exists())
                self.assertFalse(listing.exists())


class TestAsmGolden(unittest.TestCase):
    def run_prog(self, text, steps=100):
        blob, labels = assemble(text)
        m = Machine()
        m.mem.load(0, blob)
        for _ in range(steps):
            m.step()
        return m, labels

    def test_arithmetic(self):
        m, labels = self.run_prog(PROG)
        self.assertEqual(s32(m.A), 0)                      # drained by final stl
        self.assertEqual(s32(m.rword(m.Wptr + 0)), 28)     # slot 0
        self.assertIn('spin', labels)

    def test_spin_terminates_on_halt_loop(self):
        m, _ = self.run_prog(PROG, steps=1000)
        # all trace entries after the first spin should be the same pc
        spins = [r['pc'] for r in m.trace if r['mnem'] == 'j']
        self.assertEqual(len(set(spins[-2:])), 1)

    def test_memory_ops(self):
        m, labels = self.run_prog(PROG2)
        self.assertIn('done', labels)
        self.assertEqual(s32(m.A), 0)          # cj taken
        self.assertEqual(s32(m.rword(m.Wptr + 4)), 0x1234)   # slot 1 (Wptr already -8)
        self.assertEqual(s32(m.rword(m.Wptr + 8)), 0)        # slot 2 untouched

    def test_call_and_stack_push(self):
        # call pushes C,B,A,ret at Wptr-4..-16, Wptr := Wptr-16, A := return addr;
        # ret restores Iptr from slot 0 and Wptr += 16.
        prog = """
                ldc 1
                call sub
                stl 0          ; executes after ret: mem[Wptr] = A
                spin: j spin
                sub:
                ldc 5
                ret
        """
        blob, labels = assemble(prog)
        m = Machine()
        m.mem.load(0, blob)
        m.step()               # ldc 1   -> A=1
        m.step()               # call sub
        self.assertEqual(labels['sub'], 5)
        self.assertEqual(s32(m.A), 2)              # return address
        self.assertEqual(s32(m.Wptr), s32(-16))    # Wptr pushed by 4 words
        self.assertEqual(s32(m.rword(m.Wptr + 4)), 1)    # saved A (old) at Wptr+4
        self.assertEqual(s32(m.rword(m.Wptr + 0)), 2)    # saved return addr
        m.step()               # sub: ldc 5 -> A=5
        m.step()               # ret -> Iptr=2, Wptr restored
        self.assertEqual(s32(m.Wptr), 0)
        rec = m.step()         # stl 0 -> mem[0] = 5
        self.assertEqual(s32(m.rword(0)), 5)
        self.assertEqual(rec['pc'], 2)


class TestRemainderErratum(unittest.TestCase):
    def test_minint_remainder_negative_one(self):
        # ACWG p135 erratum: this valid remainder must not raise Error.
        for old_error in (False, True):
            m = Machine()
            m.A, m.B, m.C = 0xffffffff, 0x80000000, 0x12345678
            m.error = old_error
            m._op_rem()
            self.assertEqual((m.A, m.B), (0, 0x12345678))
            self.assertEqual(m.error, old_error)


class TestFmulGolden(unittest.TestCase):
    """Literal results guard against shared RTL/golden rounding mistakes."""
    def machine(self, text):
        blob, _ = assemble(text)
        m = Machine(iptr=0x80000070, include_test_ops=False,
                    include_t800_ops=False)
        m.mem.load(0x80000070, blob)
        return m

    def test_opcode(self):
        self.assertEqual(assemble('fmul\n')[0], b'\x27\xf2')

    def test_vectors(self):
        from tests.fmul_vectors import VECTORS, FLOORS
        for (left, right, expected, error), floor in zip(VECTORS, FLOORS):
            with self.subTest(left=left, right=right):
                m = self.machine(f'ldc 77\nldc {left}\nldc {right}\nfmul\n')
                for _ in range(4): m.step()
                self.assertEqual((m.A, m.B, m.C), (expected, 77, floor))
                self.assertEqual(m.error, error)
                self.assertEqual(m.trace[-1]['op'], 0x72)

    def test_sticky_error(self):
        m = self.machine('seterr\nldc 0x40000000\nldc 0x40000000\nfmul\n')
        for _ in range(4): m.step()
        self.assertTrue(m.error)
        self.assertEqual(m.A, 0x20000000)

    def test_halt_on_error_transition(self):
        for old_error in (False, True):
            with self.subTest(old_error=old_error):
                prefix = 'seterr\n' if old_error else ''
                m = self.machine(prefix + 'sethalterr\nldc -0x80000000\n'
                                 'ldc -0x80000000\nfmul\nldc 99\n')
                for _ in range(4 + int(old_error)): m.step()
                self.assertEqual(m.A, 0x80000000)
                self.assertTrue(m.error)
                self.assertEqual(m.halted, not old_error)
                if old_error:
                    m.step()
                    self.assertEqual(m.A, 99)


class TestPostnormsnGolden(unittest.TestCase):
    def test_vectors_and_preserved_workspace(self):
        from tests.postnormsn_vectors import VECTORS, source
        for w0, exponent, high, low, a, b, c in VECTORS:
            for sticky in (False, True):
                with self.subTest(w0=w0, exponent=exponent, sticky=sticky):
                    blob, _ = assemble(source(w0, exponent, high, low, sticky))
                    m = Machine(iptr=0x80000070, wptr=0x80001000,
                                include_test_ops=False, include_t800_ops=False)
                    m.mem.load(0x80000070, blob)
                    for _ in range(7 + int(sticky)): m.step()
                    self.assertEqual((m.A, m.B, m.C), (a, b, c))
                    self.assertEqual(m.rword(m.Wptr), w0 & 0xffffffff)
                    self.assertEqual(m.error, sticky)
                    m.step()
                    self.assertEqual(m.A, w0 & 0xffffffff)
                    m.step()
                    self.assertEqual(m.A, int(not sticky))


class TestDivisionTailsGolden(unittest.TestCase):
    def test_literal_vectors(self):
        from tests.division_tail_vectors import VECTORS, source
        for op, a, b, c, ra, rb, rc, error in VECTORS:
            for sticky in (False, True):
                with self.subTest(op=op, a=a, b=b, sticky=sticky):
                    blob, _ = assemble(source(op, a, b, c, sticky))
                    m = Machine(iptr=0x80000070)
                    m.mem.load(0x80000070, blob)
                    for _ in range(4 + int(sticky)): m.step()
                    self.assertEqual((m.A, m.B, m.C), (ra, rb, rc))
                    self.assertEqual(m.error, error or sticky)
                    m.step()
                    self.assertEqual(m.A, int(not (error or sticky)))

    def test_halt_on_error_transition(self):
        for op in ('div', 'rem', 'ldiv'):
            for sticky in (False, True):
                with self.subTest(op=op, sticky=sticky):
                    text = (('seterr\n' if sticky else '') +
                            f'sethalterr\nldc 0\nldc 7\nldc 0\n{op}\nldc 99\n')
                    blob, _ = assemble(text)
                    m = Machine(iptr=0x80000070)
                    m.mem.load(0x80000070, blob)
                    for _ in range(5 + int(sticky)): m.step()
                    self.assertTrue(m.error)
                    self.assertEqual(m.halted, not sticky)
                    if sticky:
                        m.step()
                        self.assertEqual(m.A, 99)
