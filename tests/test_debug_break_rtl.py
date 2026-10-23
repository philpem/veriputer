"""TN61 section 5: independent bank/stack/write scoreboard with response stalls."""

import json
from pathlib import Path
import shutil
import struct
import subprocess
import unittest

from scripts.rtl_sources import sources_for
from scripts.verilator_cache import build_model
from tests import test_control_records as harness
from tpasm import assemble
from tp_isa import F, encode_rel
from cpu_boot import MEM_START, build_link_image


def software_fixture(body, priority, *, banks=None, debug=False):
    """Place unchanged measured bytes at 0x80 and execute architectural setup."""
    image = bytearray(0x300)
    image[0x80:0x80 + len(body)] = body
    setup_pc = 0x80000300
    stores = ''
    for bank, (workspace, pc) in enumerate(banks or ()):
        for offset, value in ((0, workspace), (4, pc)):
            stores += f'ldc {value}\nldc {0x80000070 + bank * 8 + offset}\nstnl 0\n'
    enter = ('ldc launch\nldc 0x800007fc\nstnl 0\n'
             'ldc 0x80000800\nrunp\nstopp\n' if priority == 0 else
             'ldc 0x80000800\ngajw\nj launch\n')
    registers = ('ldc 0x99aabbcc\nldc 0x55667788\nldc 0x11223344\n'
                 if debug else 'ldc 0\nldc 0\nldc 0\n')
    # Encode the final jump using its real final-byte address, independent
    # of prefix lengths and of the selected priority's setup sequence.
    setup, _ = assemble(stores + enter +
                        'launch: ldc 0x80000001\nldc 0x8000002c\nstnl 0\n' +
                        registers, org=setup_pc - 2**32)
    setup += encode_rel(F['j'], setup_pc - 2**32 + len(setup), 0x80000080 - 2**32)
    image.extend(setup)
    vector = encode_rel(F['j'], MEM_START - 2**32, setup_pc - 2**32)
    image[0x70:0x70 + len(vector)] = vector
    return image


def write_boot_fixture(path, image):
    payload = bytes(image[0x70:])
    path.write_bytes(payload)
    path.with_name(path.name + '.boot').write_bytes(
        build_link_image(payload, workspace=0x80000800).stream)


@unittest.skipUnless(shutil.which("verilator"), "verilator not installed")
class DebugBreakRTL(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        harness.ControlRecordsTest.setUpClass.__func__(cls)
        cls.controls_exe = cls.exe[1]["debug_controls"]
        obj = harness.BUILD / "obj_native_debug"
        sources = sources_for("t425_top", harness.ROOT)
        command = [
            "verilator", "--cc", "--exe", "--build", "--public-flat-rw",
            "-j", "2", "-Wno-fatal", "-I" + str(harness.ROOT / "rtl/t425"),
            "--top-module", "t425_top", "-GENABLE_OBSERVATION=1", "-GINT_RAM_WORDS=0",
            "-GMEMORY_BACKEND=1", "--Mdir", str(obj), "-o", "native_debug",
            *[str(p) for p in sources],
            str(harness.ROOT / "tb/tb_debug_break.cpp"),
            "-CFLAGS", "-O2 -std=c++17",
        ]
        with (harness.BUILD / "build_native_debug.log").open("w") as log:
            try:
                cls.native_exe = build_model(command, timeout=None)
            except RuntimeError as error:
                log.write(str(error))
                raise
            log.write(f"Managed executable: {cls.native_exe}\n")

    def test_banks_offsets_disabled_j0_and_response_delays(self):
        for pri in range(2):
            for offset in range(4):
                for target_offset in range(4):
                    for enabled in (False, True):
                        source = (
                            "setj0break\n" if enabled else "clrj0break\nj 0\n"
                        )
                        # Align the final breakpoint byte, regardless of prefixes.
                        lead = assemble(source)[0]
                        instruction = assemble("j 0\n" if enabled else "break\n")[0]
                        pad = (offset - len(lead) - len(instruction) + 1) % 4
                        code = lead + bytes([0x20]) * pad + instruction + bytes([0x47])
                        next_pc = 0x80000080 + len(code) - 1
                        handler = 0x80000100 + target_offset
                        image = bytearray(0x120)
                        image[0x80:0x80 + len(code)] = code
                        handler_offset = handler - 0x80000000
                        image[handler_offset:handler_offset + 2] = assemble("break\n")[0]
                        # A wrong bank selects a distinct, deliberately invalid target.
                        for bank in range(2):
                            struct.pack_into(
                                "<II", image, 0x70 + 8 * bank,
                                0x80000900 if bank == pri else 0x80000A00,
                                handler if bank == pri else 0x80000B00,
                            )
                        binary = harness.BUILD / f"debug_p{pri}_o{offset}_t{target_offset}_e{int(enabled)}.bin"
                        measured = bytes(image[0x80:0x80 + len(code)])
                        banks = [struct.unpack_from('<II', image, 0x70 + 8 * bank)
                                 for bank in range(2)]
                        fixture = software_fixture(measured, pri, banks=banks, debug=True)
                        fixture[handler_offset:handler_offset + 2] = assemble('break\n')[0]
                        write_boot_fixture(binary, fixture)
                        for delay in (0, 4):
                            result = subprocess.run([
                                str(self.native_exe), str(binary), str(pri),
                                str(next_pc), str(handler), str(next_pc), "0", str(delay),
                            ], text=True, capture_output=True)
                            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                            self.assertIn("NATIVE_BUS_OK reads=4 writes=4", result.stdout)
                        for mode in range(3):
                            for stall in (0,):
                                result = subprocess.run([
                                    str(self.exe[mode]["debug_break"]), str(binary),
                                    str(pri), str(next_pc), str(handler), str(next_pc),
                                    str(stall),
                                ], text=True, capture_output=True)
                                self.assertEqual(
                                    result.returncode, 0, result.stdout + result.stderr
                                )
                                self.assertIn("ROUNDTRIP_OK", result.stdout)
                                if mode == 1 and not stall:
                                    self.check_exchange_timing(result.stdout, pri, enabled)

    def check_exchange_timing(self, output, pri, enabled):
        accepts = [
            list(map(int, line.split()[1:]))
            for line in output.splitlines() if line.startswith("ACCEPT ")
        ]
        records = [
            list(map(int, line.split()[1:]))
            for line in output.splitlines() if line.startswith("EXEC ")
        ]
        for begin, commit, pc, fn, op in records:
            if (op == 0xB1 and fn == 15) or (enabled and fn == 0 and op == 0):
                following = min(a[0] for a in accepts if a[0] > commit)
                expected = (11 if pri else 9) + (2 if fn == 0 else 0)
                self.assertEqual(
                    following - begin, expected, (pri, pc, fn, op, output)
                )

    def test_debug_control_execution_clocks(self):
        # Table 11.20 basic clocks exclude PFIX/NFIX and sequential refill.
        expected = {
            0xB2: 1, 0xB3: 1, 0xB4: 2, 0x7A: 1,
            0x7B: 1, 0x7C: 6, 0x7D: 6,
        }
        for pad in range(4):
            source = "pfix 0\n" * pad + (
                "setj0break\ntestj0break\nclrj0break\ntestj0break\n"
                "timerdisableh\ntimerdisablel\ntimerenableh\ntimerenablel\nstopp\n"
            )
            binary = harness.BUILD / f"debug_controls_{pad}.bin"
            for pri in range(2):
                write_boot_fixture(binary, software_fixture(assemble(source)[0], pri))
                result = subprocess.run(
                    [str(self.controls_exe), str(binary), str(pri)],
                    capture_output=True, text=True,
                )
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                records = [
                    json.loads(line[5:]) for line in result.stdout.splitlines()
                    if line.startswith("EXEC ")
                ]
                for record in records:
                    if record["op"] in expected:
                        self.assertEqual(record["latency"], expected[record["op"]], record)
                self.assertEqual([r["a_out"] for r in records if r["op"] == 0xB4], [1, 0])

    def test_eqc_operands_do_not_enable_timers(self):
        # EQC and OPR share StPad, but an EQC operand is not a secondary opcode.
        binary = harness.BUILD / "eqc_debug_namespace.bin"
        body = assemble(
            "timerdisableh\ntimerdisablel\nldc 124\neqc 124\n"
            "ldc 125\neqc 125\nstopp\n"
        )[0]
        for pri in range(2):
            write_boot_fixture(binary, software_fixture(body, pri))
            result = subprocess.run(
                [str(self.controls_exe), str(binary), str(pri), "disabled"],
                capture_output=True, text=True,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
