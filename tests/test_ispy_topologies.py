"""Parameterised ispy topology regression harness.

`rtl/simulation/ispy_net.v` instantiates 1..3 ``t425_top`` cores and cross-wires
their link lanes per a build-time ``TOPOLOGY``; `tb/tb_ispy_net.cpp` exposes
node 0's Link0 over the same AF_UNIX host-link socket `tb/tb_ispy.cpp` uses.
This module builds one model per topology, runs INMOS-ispy's ``check`` against
it (speaking the socket through `tb/verilatorlink.c`), and asserts the final
network map.

Topologies (host is always node0.Link0)::

    single  one node, no network links
    line    n0.L1 <-> n1.L1
    ring    n0.L1 <-> n1.L2, n0.L2 <-> n1.L1
    ring3   n0.L1 <-> n1.L2, n1.L1 <-> n2.L2, n2.L1 <-> n0.L2
    all     n0.L1 <-> n1.L3, n0.L2 <-> n1.L2, n0.L3 <-> n1.L1

Assertion policy
----------------
All five topologies require full discovery: the exact number of T425a
rows and exact link-map tokens. Correct ALT State.s notification, soft-input
wake handling and START polling are required for cyclic discovery.
``TestIspyLinkRouting`` independently checks data, valid and ACK routing on
unequal-index edges without involving ISPY or the core's boot/scheduler paths.

The three multi-link checks are run concurrently. They are fully independent (own socket,
own object directory, own process). Full module discovery also overlaps line
and single through a fixed process coordinator. unittest methods and class
fixtures remain serial; direct or partial selections keep their original work.
"""

from concurrent.futures import ThreadPoolExecutor, wait
from contextlib import ExitStack
import os
import threading
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ISPY_SRC = os.path.join(ROOT, 'third_party', 'INMOS-ispy')

TOPOLOGIES = ('single', 'line', 'ring', 'ring3', 'all')

# What each multi-link topology SHOULD report once discovery completes. Keys
# are node numbers; each value is the four Link0..Link3 tokens. `a:b` means
# "connected to node a's link b"; `...` means probed and empty.
EXPECTED_FULL = {
    'ring': {
        0: ['HOST', '1:2', '1:1', '...'],
        1: ['...', '0:2', '0:1', '...'],
    },
    'ring3': {
        0: ['HOST', '1:2', '2:1', '...'],
        1: ['...', '2:2', '0:1', '...'],
        2: ['...', '0:2', '1:1', '...'],
    },
    'all': {
        0: ['HOST', '1:3', '1:2', '1:1'],
        1: ['...', '0:3', '0:2', '0:1'],
    },
}

# Placeholder compiled into check; the real socket path comes from the
# TRANSPUTER environment variable (check.c getenv("TRANSPUTER")).
_DEFAULT_SOCK = '/tmp/t425-ispy-net-default.sock'


def have(tool):
    return shutil.which(tool) is not None


def have_ispy():
    return os.path.exists(os.path.join(ISPY_SRC, 'check.c'))


def build_ispy_check(out_dir):
    """Build ispy's `check` against the Phase 7f socket transport."""
    out = os.path.join(out_dir, 'ispy_check')
    cmd = ['gcc', '-O2', '-o', out,
           os.path.join(ISPY_SRC, 'check.c'),
           os.path.join(ISPY_SRC, 'cklib.c'),
           os.path.join(ROOT, 'tb', 'verilatorlink.c'),
           '-I' + ISPY_SRC,
           '-DDEFAULTLINK="%s"' % _DEFAULT_SOCK]
    subprocess.run(cmd, check=True, cwd=ROOT)
    return out


def parse_map(out):
    """Parse the final ispy network map into {node: part + link tokens}.

    Intermediate probe snapshots are printed with a leading '#'; the final map
    rows are not, so only those are collected. The last row for a node wins.
    """
    rows = {}
    for line in out.splitlines():
        if line.lstrip().startswith('#'):
            continue
        m = re.match(r'\s*(\d+)\s+(\S+-\s+\d+|\S+)\s+\S+\s+\d+\s+\[([^]]*)\]', line)
        if not m:
            continue
        rows[int(m.group(1))] = {
            'part': m.group(2),
            'links': m.group(3).split(),
        }
    return rows


class _TopologyOverlap:
    """Share only the five independent process runs; unittest stays serial."""
    OWNERS = {'single': 'test_single', 'line': 'test_line',
              'ring': 'test_multi_link_topologies',
              'ring3': 'test_multi_link_topologies',
              'all': 'test_multi_link_topologies'}

    def __init__(self, cases):
        self.cases = {case.id().rsplit('.', 1)[1]: case for case in cases}
        self.start_lock = threading.Lock()
        self.futures = {}
        self.executor = None
        self.closed = False
        self.cleanups = {top: ExitStack() for top in TOPOLOGIES}

    def _work(self, top):
        case = self.cases[self.OWNERS[top]]
        # Each worker owns its cleanup stack. Startup stays serial, while
        # the independent simulator/client lifetimes and collection overlap.
        register = self.cleanups[top].callback
        with self.start_lock:
            proc, sock, temporary = case._start_server(top, add_cleanup=register)
            client = case._start_check(sock, add_cleanup=register)
        out, returncode = case._finish(top, proc, client, temporary)
        return out, returncode, temporary

    def result(self, top):
        if not self.futures:
            type(self.cases[self.OWNERS[top]]).addClassCleanup(self.close)
            self.executor = ThreadPoolExecutor(max_workers=5)
            self.futures = {name: self.executor.submit(self._work, name)
                            for name in TOPOLOGIES}
        # Only the owning assertion method observes its worker exception.
        return self.futures[top].result()

    def drain(self):
        if self.executor is not None:
            wait(self.futures.values())
            self.executor.shutdown(wait=True)
            self.executor = None

    def _close_stacks(self, topologies):
        errors = []
        for top in topologies:
            try:
                self.cleanups[top].close()
            except Exception as error:
                errors.append((top, error))
        if errors:
            detail = '; '.join(f'{top}: {error!r}' for top, error in errors)
            raise RuntimeError('ISPY topology cleanup failed: ' + detail) from errors[0][1]

    def close_case(self, case):
        # Ordinary case cleanup runs after its assertions and later callbacks.
        # Preserve other cases' traces until their assertions have run.
        name = case.id().rsplit('.', 1)[1]
        self._close_stacks(top for top, owner in self.OWNERS.items() if owner == name)

    def close(self):
        if self.closed:
            return
        self.closed = True
        self.drain()
        # ExitStack attempts every callback even after an earlier one raises.
        # Cover owners left unrun by failfast, skips or instance setup errors.
        self._close_stacks(TOPOLOGIES)


@unittest.skipUnless(have('verilator') and have('gcc') and have_ispy(),
                     'verilator/gcc/ispy sources not installed')
class TestIspyTopologies(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.exe = {}
        for top in TOPOLOGIES:
            r = subprocess.run(
                [sys.executable, os.path.join(ROOT, 'scripts', 'run_sim.py'),
                 '--top', 'ispy_net', '--topology', top,
                 '--ispy-timer', 'external', '--build-only'],
                capture_output=True, text=True, cwd=ROOT)
            if r.returncode != 0:
                raise RuntimeError(f'ispy_net {top} build failed:\n'
                                   f'{r.stdout}\n{r.stderr}')
            exe = os.path.join(ROOT, 'obj', f'ispy_net_{top}_external_tick', 'ispy_net_sim')
            assert os.path.exists(exe), f'missing {exe}'
            cls.exe[top] = exe
        cls.bindir = tempfile.mkdtemp(prefix='ispy_net_bin_')
        cls.addClassCleanup(shutil.rmtree, cls.bindir, ignore_errors=True)
        cls.check = build_ispy_check(cls.bindir)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.bindir, ignore_errors=True)

    def tearDown(self):
        overlap = getattr(self, '_topology_overlap', None)
        if overlap is not None:
            # Finish every registration/worker before unittest calls any case
            # cleanup, and before class teardown removes the shared client.
            overlap.drain()

    # ---- process plumbing ------------------------------------------------
    def _start_server(self, top, add_cleanup=None):
        """Spawn the topology harness; return (proc, sock, tmp) after LISTEN."""
        add_cleanup = self.addCleanup if add_cleanup is None else add_cleanup
        tmp = tempfile.mkdtemp(prefix=f'ispy_net_{top}_')
        add_cleanup(shutil.rmtree, tmp, ignore_errors=True)
        sock = os.path.join(tmp, 'ispy.sock')
        proc = subprocess.Popen(
            [self.exe[top], '--socket', sock, '--entry', '0x80000070',
             '--steps', '800000', '--max-cycles', '200000000',
             '--trace-out', os.path.join(tmp, 'rtl0.jsonl'),
             '--trace-out2', os.path.join(tmp, 'rtl1.jsonl'),
             '--trace-out3', os.path.join(tmp, 'rtl2.jsonl'),
             '--timeout-secs', '30'],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

        def _kill():
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=5)
            for pipe in (proc.stdout, proc.stderr):
                if pipe:
                    pipe.close()
        add_cleanup(_kill)

        line = proc.stdout.readline()
        self.assertTrue(line.startswith('LISTEN '),
                        f'unexpected readiness line: {line!r}')
        self.assertEqual(line.split()[1], sock)
        return proc, sock, tmp

    def _start_check(self, sock, add_cleanup=None):
        add_cleanup = self.addCleanup if add_cleanup is None else add_cleanup
        env = {**os.environ, 'TRANSPUTER': sock}
        client = subprocess.Popen(
            [self.check, '-x', '-i'],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, text=True, env=env, cwd=ROOT)

        def close_client():
            try:
                if client.poll() is None:
                    client.kill()
                client.wait(timeout=5)
            finally:
                for pipe in (client.stdout, client.stderr):
                    if pipe:
                        pipe.close()
        add_cleanup(close_client)
        return client

    def _finish(self, top, proc, checkproc, tmp):
        """Collect a check's output/rc, then require the harness to exit 0."""
        out, _ = checkproc.communicate(timeout=180)
        try:
            proc.wait(timeout=30)
        except subprocess.TimeoutExpired:
            self.fail(f'ispy_net {top} harness did not exit after check closed '
                      f'the socket\n--- check output ---\n{out}')
        self.assertEqual(proc.returncode, 0,
                         f'ispy_net {top} harness exit {proc.returncode}\n{out}')
        return out, checkproc.returncode

    def _run(self, top):
        """Collect this case's run, preserving its private trace directory."""
        overlap = getattr(self, '_topology_overlap', None)
        if overlap is not None:
            out, rc, self.tmp = overlap.result(top)
            return out, rc
        proc, sock, tmp = self._start_server(top)
        checkproc = self._start_check(sock)
        out, rc = self._finish(top, proc, checkproc, tmp)
        self.tmp = tmp
        return out, rc

    # ---- full-discovery topologies --------------------------------------
    def test_single(self):
        out, _rc = self._run('single')
        rows = parse_map(out)
        self.assertEqual(sorted(rows), [0], f'single map:\n{out}')
        self.assertIn('T425a', rows[0]['part'], f'single map:\n{out}')
        self.assertEqual(rows[0]['links'], ['HOST', '...', '...', '...'],
                         f'single map:\n{out}')
        self.assertFalse(any(':' in t for t in rows[0]['links']),
                         f'single has a network link:\n{out}')

    def test_line(self):
        out, _rc = self._run('line')
        rows = parse_map(out)
        self.assertEqual(sorted(rows), [0, 1], f'line map:\n{out}')
        self.assertIn('T425a', rows[0]['part'], f'line map:\n{out}')
        self.assertIn('T425a', rows[1]['part'], f'line map:\n{out}')
        self.assertEqual(rows[0]['links'][0], 'HOST', f'line map:\n{out}')
        self.assertEqual(rows[0]['links'][1], '1:1',
                         f'node0 did not link to node1:\n{out}')
        self.assertEqual(rows[1]['links'][1], '0:1',
                         f'node1 did not link back to node0:\n{out}')
        # node 1 actually booted and executed code: its commit trace exists.
        t1 = os.path.join(self.tmp, 'rtl1.jsonl')
        self.assertTrue(os.path.exists(t1) and os.path.getsize(t1) > 0,
                        'node1 produced no commit trace (never booted)')

    # ---- multi-link topologies (known ISPY-probe limitation) -------------
    def _assert_full(self, top, out, rc):
        self.assertEqual(rc, 0, f'{top}: check did not complete:\n{out}')
        rows = parse_map(out)
        expected = EXPECTED_FULL[top]
        self.assertEqual(sorted(rows), sorted(expected), f'{top} map:\n{out}')
        for node, links in expected.items():
            self.assertIn('T425a', rows[node]['part'], f'{top} node {node}:\n{out}')
            self.assertEqual(rows[node]['links'], links, f'{top} node {node}:\n{out}')

    def _multi_link_results(self):
        if getattr(self, '_topology_overlap', None) is not None:
            for top in ('ring', 'ring3', 'all'):
                yield top, self._run(top)
            return
        # Partial/direct selections retain their existing three-case work.
        started = {}
        for top in ('ring', 'ring3', 'all'):
            proc, sock, tmp = self._start_server(top)
            started[top] = (proc, sock, tmp, self._start_check(sock))
        for top, (proc, sock, tmp, checkproc) in started.items():
            yield top, self._finish(top, proc, checkproc, tmp)

    def test_multi_link_topologies(self):
        for top, (out, rc) in self._multi_link_results():
            with self.subTest(topology=top):
                self._assert_full(top, out, rc)


@unittest.skipUnless(have('verilator'), 'verilator not installed')
class TestIspyLinkRouting(unittest.TestCase):
    """Exercise wrapper lanes without boot code, timers, or the CPU scheduler.

    A boundary stub offers bytes and independent RX acknowledgements through
    each node's load input. Its trace outputs expose the wrapper's incoming
    lanes. The real ispy_net crossbar is elaborated unchanged.
    """

    def test_asymmetric_link_ack(self):
        # Preserve the production node interface while replacing its internals.
        with open(os.path.join(ROOT, 'rtl', 't425', 'wrappers', 't425_top.v')) as f:
            source = f.read()
            header = re.split(r'(?m)^\);$', source, maxsplit=1)[0] + ');\n'
        # The public loader width depends on this module-local constant function.
        # Preserve its declaration when extracting the boundary-only stub.
        width_function = re.search(
            r'function integer load_index_width;.*?endfunction', source, re.S)
        self.assertIsNotNone(width_function, 'loader width function missing')
        outputs = re.findall(r'output\s+wire\s*(?:\[[^]]+\]\s*)?(\w+)',
                             header)
        drives = {
            'trace_a_o': "{8'h0, link3_in_d_i, link2_in_d_i, link1_in_d_i}",
            'trace_b_o': "{26'h0, link3_out_ack_i, link2_out_ack_i, "
                         "link1_out_ack_i, link3_in_valid_i, "
                         "link2_in_valid_i, link1_in_valid_i}",
        }
        for link in range(1, 4):
            drives[f'link{link}_out_d_o'] = (
                f'load_data_i[{8 * link + 7}:{8 * link}]')
            drives[f'link{link}_out_valid_o'] = f'load_data_i[{link - 1}]'
            drives[f'link{link}_in_ack_o'] = f'load_data_i[{link + 2}]'
        stub = (header + width_function.group(0) + '\n' +
                '`include "t425_algorithms.vh"\n'
                '`include "t425_device_ids.vh"\n') + '\n'.join(
            f"assign {port} = {drives.get(port, '0')};" for port in outputs)
        stub += '\nendmodule\n'
        harness = r'''
#include "Vispy_net.h"
#include "verilated.h"
#include <cstdio>
#include <cstdlib>
#include <cstdint>
#include <initializer_list>

struct Edge { int a, la, b, lb; };
static void drive(Vispy_net &m, int node, uint32_t value) {
    if (node == 0) m.load0_data_i = value;
    else if (node == 1) m.load1_data_i = value;
    else m.load2_data_i = value;
}
static uint32_t data(Vispy_net &m, int node) {
    return node == 0 ? m.trace0_a_o : node == 1 ? m.trace1_a_o : m.trace2_a_o;
}
static uint32_t lanes(Vispy_net &m, int node) {
    return node == 0 ? m.trace0_b_o : node == 1 ? m.trace1_b_o : m.trace2_b_o;
}
int main(int argc, char **argv) {
    Verilated::commandArgs(argc, argv);
    Vispy_net m;
#if NET_TOPOLOGY == 2
    Edge edges[] = {{0,1,1,2}, {0,2,1,1}};
#elif NET_TOPOLOGY == 3
    Edge edges[] = {{0,1,1,2}, {1,1,2,2}, {2,1,0,2}};
#else
    Edge edges[] = {{0,1,1,3}, {0,2,1,2}, {0,3,1,1}};
#endif
    for (auto edge : edges) for (int reverse = 0; reverse < 2; ++reverse) {
        int tx = reverse ? edge.b : edge.a, tl = reverse ? edge.lb : edge.la;
        int rx = reverse ? edge.a : edge.b, rl = reverse ? edge.la : edge.lb;
        for (uint32_t byte : {0xaau, 0x00u, 0x53u, 0x96u}) {
            for (int node = 0; node < 3; ++node) drive(m, node, 0);
            drive(m, tx, (byte << (8 * tl)) | (1u << (tl - 1)));
            // Withhold ACK, pulse an unrelated RX lane, then ACK the byte.
            for (int phase = 0; phase < 4; ++phase) {
                int ack_link = phase == 1 ? rl % 3 + 1 : rl;
                drive(m, rx, phase == 1 || phase == 2 ? 1u << (ack_link + 2) : 0);
                m.eval();
                bool valid = (lanes(m, rx) >> (rl - 1)) & 1;
                uint32_t received = (data(m, rx) >> (8 * (rl - 1))) & 255;
                bool ack = (lanes(m, tx) >> (tl + 2)) & 1;
                if (!valid || received != byte || ack != (phase == 2)) {
                    fprintf(stderr, "topology=%d n%d.L%d -> n%d.L%d byte=%02x "
                            "phase=%d received=%02x valid=%d ack=%d expected_ack=%d\n",
                            NET_TOPOLOGY, tx, tl, rx, rl, byte, phase,
                            received, valid, ack, phase == 2);
                    return 1;
                }
            }
        }
    }
    puts("bidirectional data/valid/ACK routing passed");
    return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix='ispy_link_routing_') as tmp:
            stub_path = os.path.join(tmp, 't425_top.v')
            harness_path = os.path.join(tmp, 'routing.cpp')
            with open(stub_path, 'w') as f:
                f.write(stub)
            with open(harness_path, 'w') as f:
                f.write(harness)
            for top in ('ring', 'ring3', 'all'):
                with self.subTest(topology=top):
                    code, nodes = {'ring': (2, 2), 'ring3': (3, 3),
                                   'all': (4, 2)}[top]
                    obj = os.path.join(tmp, top)
                    build = subprocess.run(
                        ['verilator', '-I' + str(ROOT) + '/rtl/t425', '--cc', '--exe', '--build', '-j', '2',
                         '-Wno-fatal', '--top-module', 'ispy_net', '--Mdir', obj,
                         f'-GTOPOLOGY={code}', f'-GNODES={nodes}',
                         os.path.join(ROOT, 'rtl', 'simulation', 'ispy_net.v'),
                         stub_path, harness_path, '-CFLAGS',
                         f'-std=c++17 -DNET_TOPOLOGY={code}'],
                        capture_output=True, text=True)
                    self.assertEqual(build.returncode, 0,
                                     build.stdout + build.stderr)
                    run = subprocess.run([os.path.join(obj, 'Vispy_net')],
                                         capture_output=True, text=True)
                    self.assertEqual(run.returncode, 0, run.stdout + run.stderr)


def load_tests(loader, tests, pattern):
    """Opt in only when the module loader selected each discovery case once."""
    def flatten(suite):
        for item in suite:
            if isinstance(item, unittest.TestSuite):
                yield from flatten(item)
            else:
                yield item

    cases = [case for case in flatten(tests) if type(case) is TestIspyTopologies]
    names = [case.id().rsplit('.', 1)[1] for case in cases]
    expected = set(_TopologyOverlap.OWNERS.values())
    if (len(cases) == len(expected) and set(names) == expected and
            not getattr(TestIspyTopologies, '__unittest_skip__', False) and
            not any(getattr(getattr(case, name), '__unittest_skip__', False)
                    for case, name in zip(cases, names))):
        overlap = _TopologyOverlap(cases)
        for case in cases:
            case._topology_overlap = overlap
            case.addCleanup(overlap.close_case, case)
    return tests


if __name__ == '__main__':
    unittest.main()
