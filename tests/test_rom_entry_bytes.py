"""ROM starts at byte FE; aligned word FC must not imply execution at FC."""
from scripts.rtl_sources import all_sources

from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
import sys

from scripts.verilator_cache import build_model

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from golden import Machine, MEM_START, ROM_ENTRY


class TestRomEntryGolden(unittest.TestCase):
    def machine(self):
        machine = Machine(iptr=0x80000070, wptr=0x80001000)
        machine.mem.w32(0x7FFFFFFC, 0x006F4E4D)
        machine.mem.w32(0x7FFFFF00, 0x0E604A22)
        return machine

    def check_rom_jump(self, machine, expected_a=0):
        record = machine.step()
        self.assertEqual((record['pc'], record['fn'], record['op']),
                         (0x7FFFFFFE, 0, 0xFFFFFF00))
        self.assertEqual(machine.Iptr, 0x7FFFFF00)
        self.assertEqual(record['Wptr'], MEM_START)
        self.assertEqual(record['A'], expected_a)

    def test_byte_entry_and_backward_jump(self):
        self.assertEqual(ROM_ENTRY, 0x7FFFFFFE)
        machine = self.machine()
        machine.reset(bootfromrom=True)
        self.check_rom_jump(machine)
        record = machine.step()
        self.assertEqual((record['pc'], record['A']), (0x7FFFFF00, 42))

    def test_reset_start_analyse_and_link_entries(self):
        machine = self.machine()
        machine.reset(bootfromrom=True, analyse=True)
        self.assertIsNone(machine.step())
        self.assertEqual(machine.Iptr, 0x7FFFFFFE)
        machine.analyse = False
        self.check_rom_jump(machine)
        machine.mem.w32(0x7FFFFF00, 0x00FF2F21)
        record = machine.step()
        self.assertEqual((record['fn'], record['op']), (15, 0x1FF))
        self.assertEqual(machine.Iptr, 0x7FFFFFFE)
        self.check_rom_jump(machine, expected_a=0x7FFFFF03)
        self.assertEqual((machine.B, machine.C), (MEM_START | 1, 0))
        machine.reset(bootfromrom=False, boot_iptr=0x80000070,
                      boot_wptr=0x80000074, boot_c=0x80000010)
        self.assertEqual((machine.Iptr, machine.Wptr, machine.C),
                         (0x80000070, 0x80000074, 0x80000010))


@unittest.skipUnless(shutil.which("verilator"), "Verilator required")
class TestRomEntryRtl(unittest.TestCase):
    def test_reset_start_analyse_link_and_algorithm_profiles(self):
        sources = sorted(all_sources(ROOT))
        executable = build_model([
            "verilator", "--binary", "--timing", "-j", "2", "-Wno-fatal",
            "-Wno-PINMISSING", "-I" + str(ROOT / "rtl/t425"),
            "--top-module", "tb_rom_entry", "--Mdir", "unused",
            str(ROOT / "tb/tb_rom_entry.sv"), str(ROOT / "tb/sim_rom.v"), *map(str, sources),
        ], dependency_scope="explicit")
        artifact_base=ROOT/'sim/build/cpu-boot-traces'
        artifact_base.mkdir(parents=True,exist_ok=True)
        directory=tempfile.mkdtemp(prefix='rom-entry-',dir=artifact_base)
        result = subprocess.run([str(executable)],
                                cwd=directory, capture_output=True, text=True)
        Path(directory,'run.log').write_text(result.stdout+result.stderr)
        self.assertEqual(result.returncode, 0,
                         result.stdout + result.stderr + '\nArtifacts: '+directory)
        for fast in (0, 1):
            for accurate in (0, 1):
                self.assertIn(f"ROM entry fast{fast} accurate{accurate}", result.stdout)
                self.assertIn(f"BootFromROM sampled pins fast{fast} accurate{accurate} PASS", result.stdout)
