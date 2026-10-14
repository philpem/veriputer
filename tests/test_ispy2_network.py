"""Phase 7f step 2 gate: routed two-node transputer network discovery.

`rtl/simulation/ispy2.v` wires node 0's Link1 to node 1's Link1 and exposes node 0's
Link0 over the same AF_UNIX host-link socket `tb/tb_ispy.cpp` uses (harness
`tb/tb_ispy2.cpp`). Node 0 count-loads its bootstrap from the host; node 1
count-loads its bootstrap from node 0 over the network link and joins the
network. This test runs INMOS-ispy's `check` against the two-node model and
asserts that BOTH nodes appear in the final network map, with the link between
them occupied.

`check` speaks the socket through `tb/verilatorlink.c` (its LINK-API drop-in);
it is compiled here just as the manual recipe does.
"""

import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ISPY_SRC = os.path.join(ROOT, 'third_party', 'INMOS-ispy')
EXE = os.path.join(ROOT, 'obj_dir_ispy2', 'ispy2_sim')


def have(tool):
    return shutil.which(tool) is not None


def have_ispy():
    return os.path.exists(os.path.join(ISPY_SRC, 'check.c'))


def build_ispy_check(out_dir, default_sock):
    out = os.path.join(out_dir, 'ispy_check')
    cmd = ['gcc', '-O2', '-o', out,
           os.path.join(ISPY_SRC, 'check.c'),
           os.path.join(ISPY_SRC, 'cklib.c'),
           os.path.join(ROOT, 'tb', 'verilatorlink.c'),
           '-I' + ISPY_SRC,
           '-DDEFAULTLINK="%s"' % default_sock]
    subprocess.run(cmd, check=True, cwd=ROOT)
    return out


@unittest.skipUnless(have('verilator') and have('gcc') and have_ispy(),
                     'verilator/gcc/ispy sources not installed')
class TestIspy2Network(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bindir = os.path.join(ROOT, 'sim', 'build')
        os.makedirs(cls.bindir, exist_ok=True)

        r = subprocess.run(
            [sys.executable, os.path.join(ROOT, 'scripts', 'run_sim.py'),
             '--top', 'ispy2', '--build-only'],
            capture_output=True, text=True, cwd=ROOT)
        if r.returncode != 0:
            raise RuntimeError(f'ispy2 build failed:\n{r.stdout}\n{r.stderr}')
        assert os.path.exists(EXE), f'missing {EXE}'

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='ispy2_')
        self.sock_path = os.path.join(self.tmp, 'ispy.sock')
        self.ispy_check = build_ispy_check(self.tmp, self.sock_path)
        self.proc = subprocess.Popen(
            [EXE, '--socket', self.sock_path, '--entry', '0x80000070',
             '--steps', '800000', '--max-cycles', '200000000',
             '--trace-out', os.path.join(self.tmp, 'rtl0.jsonl'),
             '--trace-out2', os.path.join(self.tmp, 'rtl1.jsonl'),
             '--timeout-secs', '30'],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

    def tearDown(self):
        if self.proc.poll() is None:
            self.proc.kill()
            self.proc.wait(timeout=5)
        for pipe in (self.proc.stdout, self.proc.stderr):
            if pipe:
                pipe.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_both_nodes_discovered(self):
        # accept the socket (readiness line is flushed) before running check
        line = self.proc.stdout.readline()
        self.assertTrue(line.startswith('LISTEN '),
                        f'unexpected readiness line: {line!r}')
        self.assertEqual(line.split()[1], self.sock_path)

        env = {**os.environ, 'TRANSPUTER': self.sock_path}
        r = subprocess.run(
            [self.ispy_check, '-x', '-i'],
            stdin=subprocess.DEVNULL, capture_output=True, text=True,
            env=env, cwd=ROOT, timeout=180)
        out = r.stdout + r.stderr

        # `check` closes the socket on exit; the harness then exits 0.
        try:
            self.proc.wait(timeout=30)
        except subprocess.TimeoutExpired:
            self.fail('ispy2 harness did not exit after check closed the '
                      f'socket\n--- check output ---\n{out}')
        self.assertEqual(self.proc.returncode, 0,
                         f'harness exit {self.proc.returncode}\n{out}')

        # final network map: one row per node. Node 0's Link1 connects to
        # node 1 (shown "1:1"), and node 1's Link1 connects back ("0:1").
        rows = [ln for ln in out.splitlines()
                if re.match(r'\s*\d+\s+T\d', ln)]
        self.assertGreaterEqual(len(rows), 2, f'network map rows:\n{out}')
        row0 = [ln for ln in rows if re.match(r'\s*0\s', ln)][-1]
        row1 = [ln for ln in rows if re.match(r'\s*1\s', ln)][-1]
        self.assertIn('T425a', row0)
        self.assertIn('T425a', row1)
        self.assertIn('1:1', row0, f'node0 did not link to node1:\n{out}')
        self.assertIn('0:1', row1, f'node1 did not link back to node0:\n{out}')

        # node 1 actually booted and executed code: its commit trace exists.
        t1 = os.path.join(self.tmp, 'rtl1.jsonl')
        self.assertTrue(os.path.exists(t1) and os.path.getsize(t1) > 0,
                        'node1 produced no commit trace (never booted)')


if __name__ == '__main__':
    unittest.main()
