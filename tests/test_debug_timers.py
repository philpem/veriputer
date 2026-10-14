"""TN61 section 2: disabled interrupts leave both timer clocks running.

Both queues are armed by real TIN instructions while timer interrupts are
disabled. An external event wakes the controller only after both deadlines
have passed; enabling one queue must run its waiter without releasing the other.
"""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from tpasm import assemble
from tests.test_event_alt import build_harness

BASE = 0x80000070
HIGH_MARK = 0x80000f20
LOW_MARK = 0x80000f24

SOURCE = '''
    ajw -16
    timerdisableh
    timerdisablel
    ; Primary operands must not be mistaken for secondary timer controls.
    ldc 124
    eqc 124
    ldc 125
    eqc 125
    ldc high + 0x80000070
    ldc 0x80000cfc
    stnl 0
    ldc 0x80000d00
    runp
    ldc low - child_ready
    ldc 0x80000e00
    startp
child_ready:
    ldc 0x80000f00
    ldc 0x80000020
    ldc 1
    in
    {enable}
    ldc 0x80000f00
    ldc 0x80000020
    ldc 1
    in
    stopp
high:
    ldc 3
    tin
    ldc 101
    ldc 0x80000f20
    stnl 0
    stopp
low:
    ldc 3
    tin
    ldc 202
    ldc 0x80000f24
    stnl 0
    stopp
'''


@unittest.skipUnless(shutil.which('verilator'), 'verilator not installed')
class TestDebugTimerRtl(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.executables = {
            accurate: build_harness('debug_timers',
                                   ('-GSELF_TICK=0',
                                    '-GACCURATE_INSTRUCTION_TIMING='+str(accurate)),
                                   tag='_accurate'+str(accurate))
            for accurate in (0, 1)
        }

    def check_queue(self, queue):
        for accurate, exe in self.executables.items():
            with self.subTest(queue=queue, accurate=accurate):
                source = SOURCE.format(enable='timerenable'+('h' if queue == 0 else 'l'))
                with tempfile.TemporaryDirectory() as directory:
                    image = Path(directory)/'timer.bin'
                    image.write_bytes(assemble(source)[0])
                    run = subprocess.run([exe, str(image), str(queue)],
                                         capture_output=True, text=True)
                self.assertEqual(run.returncode, 0, run.stdout+run.stderr)
                rows = [line.split() for line in run.stdout.splitlines()]
                disabled = next(row for row in rows if row[0] == 'DISABLED')
                self.assertEqual(tuple(map(int, disabled[1:])), (1024, 16))
                writes = [(int(row[1], 16), int(row[2], 16))
                          for row in rows if row[0] == 'MARK']
                self.assertEqual(writes, [(HIGH_MARK, 101)] if queue == 0
                                 else [(LOW_MARK, 202)])
                enabled = [row for row in rows if row[0] == 'ENABLE']
                self.assertEqual(len(enabled), 1)
                self.assertEqual(int(enabled[0][1], 16), 0x7c+queue)
                # The disabled peer remains linked: only the enabled head is
                # removed from the actual timer queue.
                cleared = [int(row[1], 16) for row in rows if row[0] == 'CLEAR']
                self.assertEqual(cleared, [0x80000024+4*queue])

    def test_high_enable_leaves_low_disabled(self):
        self.check_queue(0)

    def test_low_enable_leaves_high_disabled(self):
        self.check_queue(1)
