"""Real-clock timer insertion/deletion preemption through ordinary mem_core.

The fixture seeds valid priority-separated queues while reset is asserted,
then executes normal low and high code. Events arrive after three unsuccessful
walk comparisons. No core body enable or memory response is forced.

Real-clock trace writes may precede a high-process commit while the original
low timer instruction remains uncommitted. Virtual-clock golden traces retain
atomic timer instructions and are covered by the existing timer corpus.
"""
from scripts.rtl_sources import all_sources

from pathlib import Path
import shutil
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / 'tb' / 'tb_timer_resume.sv'
CORE = ROOT / 'rtl' / 't425' / 'core' / 't425_core.v'


@unittest.skipUnless(shutil.which('verilator'), 'verilator not installed')
class TestTimerResume(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.build = ROOT / 'sim' / 'build' / 'timer_resume_e2e'
        cls.build.mkdir(parents=True, exist_ok=True)
        rtl = [str(CORE if p.name == 't425_core.v' else p)
               for p in sorted(all_sources(ROOT))]
        result = subprocess.run([
            'verilator', '--binary', '--timing', '-j', '2', '-Wno-fatal',
            '-Wno-PINMISSING', '-I' + str(ROOT / 'rtl' / 't425'),
            '--top-module', 'timer_resume_e2e', '--Mdir', str(cls.build),
            str(FIXTURE), *rtl,
        ], cwd=ROOT, text=True, capture_output=True)
        (cls.build / 'build.log').write_text(result.stdout + result.stderr)
        if result.returncode:
            raise RuntimeError(result.stdout + result.stderr)
        cls.exe = cls.build / 'Vtimer_resume_e2e'

    def test_reset_invalidates_suspended_timer_context(self):
        result = subprocess.run([str(self.exe), '+reset'], cwd=self.build,
                                text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('PASS end-to-end reset', result.stdout)

    def test_high_handler_edit_to_saved_iptr_controls_low_successor(self):
        for deleting in (False, True):
            for event in (False, True):
                with self.subTest(deleting=deleting, event=event):
                    arguments = ['+redirect']
                    arguments += ['+delete'] if deleting else []
                    arguments += ['+event'] if event else []
                    result = subprocess.run([str(self.exe), *arguments],
                                            cwd=self.build, text=True,
                                            capture_output=True)
                    self.assertEqual(result.returncode, 0,
                                     result.stdout + result.stderr)
                    self.assertIn('PASS end-to-end', result.stdout)

    def test_low_timer_walks_resume_after_high_timer_or_event(self):
        for deleting in (False, True):
            for event in (False, True):
                with self.subTest(deleting=deleting, event=event):
                    arguments = (['+delete'] if deleting else [])
                    arguments += ['+event'] if event else []
                    result = subprocess.run([str(self.exe), *arguments],
                                            cwd=self.build, text=True,
                                            capture_output=True)
                    self.assertEqual(result.returncode, 0,
                                     result.stdout + result.stderr)
                    self.assertIn('PASS end-to-end', result.stdout)


if __name__ == '__main__':
    unittest.main()
