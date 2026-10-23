"""Actual fast-RAM acceptance through selective read-only Verilator observation."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from scripts.rtl_sources import source_path, sources_for
from scripts.verilator_cache import build_model

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which('verilator'), 'Verilator required')
class TestIspyRamObserver(unittest.TestCase):
    def build_and_run(self, fixture, top, rtl):
        command = ['verilator', '--cc', '--exe', '--build', '-j', '2', '-Wno-fatal',
                   str(ROOT / 'tb/ispy_observation.vlt'),
                   '-I' + str(ROOT / 'rtl/t425'), '--top-module', top,
                   '--Mdir', 'unused', *map(str, rtl),
                   str(ROOT / 'tests/fixtures' / fixture / 'check.cpp'),
                   '-CFLAGS', '-std=c++17 -I' + str(ROOT / 'tb')]
        if top == 't425_top':
            command += ['-GSELF_TICK=0']
        executable = build_model(command, timeout=120)
        root = ROOT / 'sim/build/cpu-boot-traces/ispy-ram-observer' / fixture
        root.mkdir(parents=True, exist_ok=True)
        directory = Path(tempfile.mkdtemp(prefix='run-', dir=root))
        result = subprocess.run([str(executable)], capture_output=True, text=True, timeout=30)
        (directory / 'stdout.txt').write_text(result.stdout)
        (directory / 'stderr.txt').write_text(result.stderr)
        self.assertEqual(result.returncode, 0, f'{directory}: {result.stdout}{result.stderr}')
        return result.stdout

    def test_actual_ram_reset_collision_partial_held_and_identical_writes(self):
        output = self.build_and_run('ispy-ram-observer', 'ispy_ram_observer_dut', [
            source_path('mem_tdp_byte.v'), source_path('mem_core.v'),
            ROOT / 'tests/fixtures/ispy-ram-observer/dut.v'])
        self.assertIn('RAM actual acceptance/reset/collision/lanes/held/identical PASS', output)

    def test_real_boot_poke_reset_and_external_write_exclusion(self):
        output = self.build_and_run('ispy-ram-boot', 't425_top', sources_for('t425_top'))
        self.assertIn('real boot RAM POKE/PEEK/reset/external exclusion PASS', output)
