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

from scripts.verilator_cache import GeneratedSources, build_model

from concurrent.futures import ThreadPoolExecutor, wait
from contextlib import ExitStack
import os
import threading
import re
import shutil
import subprocess
import sys
import tempfile
import time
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


def _progress_cycle(path):
    """Read only complete heartbeat records; a concurrent append may be partial."""
    try:
        with open(path) as stream:
            lines = stream.read().splitlines(keepends=True)
    except FileNotFoundError:
        return -1
    for line in reversed(lines):
        if line.endswith('\n') and line.strip().isdigit():
            return int(line)
    return -1


def _wait_for_check(client, progress_path, stall_seconds=180):
    """Bound host stalls, not the duration of a progressing RTL simulation.

    The harness independently bounds execution with --max-cycles. Repeated
    communicate calls keep draining the client pipe and retain its full output.
    Only advancing simulated cycles renew this watchdog, not client chatter.
    """
    cycle = _progress_cycle(progress_path)
    last_progress = time.monotonic()
    while True:
        remaining = stall_seconds - (time.monotonic() - last_progress)
        try:
            return client.communicate(timeout=max(0, min(1, remaining)))
        except subprocess.TimeoutExpired:
            current = _progress_cycle(progress_path)
            if current > cycle:
                cycle = current
                last_progress = time.monotonic()
            elif time.monotonic() - last_progress >= stall_seconds:
                raise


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
              '--progress-out', os.path.join(tmp, 'progress.txt'),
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
        try:
            out, _ = _wait_for_check(checkproc, os.path.join(tmp, 'progress.txt'))
        except subprocess.TimeoutExpired as error:
            # Preserve raw evidence before fixture cleanup removes the socket
            # directory, including the last observed clock-progress heartbeat.
            artifact_root = os.path.join(ROOT, 'sim', 'build', 'cpu-cleanup', 'ispy-failures')
            os.makedirs(artifact_root, exist_ok=True)
            saved = tempfile.mkdtemp(prefix=top+'-', dir=artifact_root)
            for name in os.listdir(tmp):
                if name.endswith(('.json', '.jsonl')) or name == 'progress.txt':
                    shutil.copyfile(os.path.join(tmp, name), os.path.join(saved, name))
            output = error.output or ''
            if isinstance(output, bytes):
                output = output.decode(errors='replace')
            with open(os.path.join(saved, 'check-output.txt'), 'w') as stream:
                stream.write(output)
            self.fail(f'ispy_net {top} made no simulator progress for 180 seconds; '
                      f'raw artifacts: {saved}\n{output}')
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
    explicit unit stimulus inputs added only to a generated wrapper/stub. Its
    trace outputs expose incoming lanes; production crossbar logic is unchanged.
    """

    def test_asymmetric_link_ack(self):
        # Preserve the production node interface while replacing its internals.
        with open(os.path.join(ROOT, 'rtl', 't425', 'wrappers', 't425_top.v')) as f:
            source = f.read()
            header = re.split(r'(?m)^\);$', source, maxsplit=1)[0] + ');\n'
        header = header.replace(');\n', ', input wire [31:0] unit_stimulus_i);\n', 1)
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
                f'unit_stimulus_i[{8 * link + 7}:{8 * link}]')
            drives[f'link{link}_out_valid_o'] = f'unit_stimulus_i[{link - 1}]'
            drives[f'link{link}_in_ack_o'] = f'unit_stimulus_i[{link + 2}]'
        stub = (header +
                '`include "t425_algorithms.vh"\n'
                '`include "t425_device_ids.vh"\n') + '\n'.join(
            f"assign {port} = {drives.get(port, '0')};" for port in outputs)
        stub += '\nendmodule\n'
        with tempfile.TemporaryDirectory(prefix='ispy_link_routing_') as tmp:
            inputs = os.path.join(tmp, 'inputs')
            os.mkdir(inputs)
            stub_path = os.path.join(inputs, 't425_top.v')
            with open(stub_path, 'w') as f:
                f.write(stub)
            # Extend only the generated unit wrapper. Production has no test
            # stimulus ports; the exact existing link crossbar is retained.
            wrapper_path = os.path.join(inputs, 'ispy_net.v')
            with open(os.path.join(ROOT, 'rtl', 'simulation', 'ispy_net.v')) as stream:
                wrapper = stream.read()
            wrapper = wrapper.replace(')(\n', ')(\n' + ''.join(
                f'    input wire [31:0] unit{node}_data_i,\n' for node in range(3)), 1)
            node_index = iter(range(3))
            wrapper, count = re.subn(
                r'\.memory_init_hold_i\(1\'b0\),',
                lambda match: match.group(0) +
                    f' .unit_stimulus_i(unit{next(node_index)}_data_i),', wrapper)
            self.assertEqual(count, 3, 'expected three existing node bindings')
            with open(wrapper_path, 'w') as stream:
                stream.write(wrapper)
            snapshot = GeneratedSources.capture(inputs)
            for top in ('ring', 'ring3', 'all'):
                with self.subTest(topology=top):
                    code, nodes = {'ring': (2, 2), 'ring3': (3, 3),
                                   'all': (4, 2)}[top]
                    obj = os.path.join(tmp, top)
                    executable = build_model(
                        ['verilator', '-I' + str(ROOT) + '/rtl/t425', '--cc', '--exe', '--build', '-j', '2',
                         '-Wno-fatal', '--top-module', 'ispy_net', '--Mdir', obj,
                         f'-GTOPOLOGY={code}', f'-GNODES={nodes}',
                         wrapper_path, stub_path,
                         os.path.join(ROOT, 'tests', 'fixtures', 'ispy-routing', f'{top}.cpp'),
                         '-CFLAGS', '-std=c++17'],
                        generated_sources=snapshot, timeout=None)
                    run = subprocess.run([str(executable)],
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
