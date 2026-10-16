"""The narrow topology coordinator preserves normal unittest ownership."""
import io
from pathlib import Path
import shutil
import tempfile
import threading
import unittest
from unittest import mock

from tests import test_ispy_topologies as topology


class FakeProcess:
    def __init__(self):
        self.returncode = None
        self.stdout = io.StringIO()
        self.stderr = None
        self.killed = False
        self.waited = False

    def poll(self):
        return self.returncode

    def kill(self):
        self.killed = True
        self.returncode = -9

    def wait(self, timeout):
        self.waited = True
        return self.returncode


class World:
    def __init__(self, expected=5, fail=None):
        self.expected, self.fail = expected, fail
        self.lock = threading.Lock()
        self.ready = threading.Event()
        self.started, self.finished, self.cleaned = [], [], []
        self.processes = []
        self.live, self.maximum = 0, 0
        self.cleanup_failure = None
        self.setup, self.teardown = 0, 0
        self.temporary = tempfile.TemporaryDirectory(prefix='ispy-lifecycle-')

    def start(self, case, top, add_cleanup=None):
        add_cleanup = case.addCleanup if add_cleanup is None else add_cleanup
        temporary = tempfile.mkdtemp(dir=self.temporary.name, prefix=top + '-')
        Path(temporary, 'rtl1.jsonl').write_text('booted\n')
        process = FakeProcess()
        with self.lock:
            self.started.append(top)
            self.processes.append(process)
            self.live += 1
            self.maximum = max(self.maximum, self.live)
            if len(self.started) == self.expected:
                self.ready.set()
        def cleanup():
            with self.lock:
                self.cleaned.append((top, len(self.finished)))
            if process.poll() is None:
                process.kill()
            process.wait(timeout=5)
            if self.cleanup_failure == top:
                raise RuntimeError('cleanup sentinel')
        add_cleanup(shutil.rmtree, temporary)
        add_cleanup(cleanup)
        return process, str(Path(temporary, 'ispy.sock')), temporary

    def finish(self, case, top, process, client, temporary):
        if not self.ready.wait(3):
            raise RuntimeError('Expected workers never all started')
        try:
            if self.fail == top:
                raise RuntimeError('worker failed: ' + top)
            links = ({0: ['HOST', '...', '...', '...']} if top == 'single' else
                     {0: ['HOST', '1:1', '...', '...'],
                      1: ['...', '0:1', '...', '...']} if top == 'line' else
                     topology.EXPECTED_FULL[top])
            output = '\n'.join(f'{node} T425a-20 20 0 [{" ".join(row)}]'
                               for node, row in links.items())
            process.returncode = client.returncode = 0
            return output, 0
        finally:
            with self.lock:
                self.finished.append(top)
                self.live -= 1

    def popen(self, *arguments, **kwargs):
        client = FakeProcess()
        self.processes.append(client)
        return client

    def class_setup(self, cls):
        self.setup += 1
        cls.check = 'fake-native-client'

    def class_teardown(self, cls):
        self.teardown += 1
        if self.finished:
            assert len(self.finished) == self.expected


class TopologyOverlapLifecycle(unittest.TestCase):
    def cases(self):
        return list(unittest.defaultTestLoader.loadTestsFromTestCase(topology.TestIspyTopologies))

    def run_cases(self, cases, world, *, failfast=False, setup_failure=False, opt_in=True):
        cls = topology.TestIspyTopologies
        suite = unittest.TestSuite(cases)
        def setup(klass):
            if setup_failure:
                raise RuntimeError('class setup failed')
            world.class_setup(klass)
        with mock.patch.object(cls, '__unittest_skip__', False, create=True), \
             mock.patch.object(cls, 'setUpClass', classmethod(setup)), \
             mock.patch.object(cls, 'tearDownClass', classmethod(world.class_teardown)), \
             mock.patch.object(cls, '_start_server', lambda case, top, **kwargs: world.start(case, top, **kwargs)), \
             mock.patch.object(cls, '_finish', lambda case, *args: world.finish(case, *args)), \
             mock.patch.object(topology.subprocess, 'Popen', side_effect=world.popen):
            if opt_in:
                self.assertIs(topology.load_tests(unittest.defaultTestLoader, suite, None), suite)
            result = unittest.TextTestRunner(stream=io.StringIO(), failfast=failfast).run(suite)
        return result

    def world(self, **kwargs):
        value = World(**kwargs)
        self.addCleanup(value.temporary.cleanup)
        return value

    def test_complete_selection_keeps_ids_one_class_setup_and_five_pairs(self):
        cases = self.cases()
        ids = [case.id() for case in cases]
        world = self.world()
        result = self.run_cases(cases, world)
        self.assertTrue(result.wasSuccessful(), result.errors + result.failures)
        self.assertEqual(result.testsRun, 3)
        self.assertEqual([case.id() for case in cases], ids)
        self.assertEqual((world.setup, world.teardown, world.maximum), (1, 1, 5))
        self.assertCountEqual(world.started, topology.TOPOLOGIES)
        self.assertEqual(len(world.cleaned), 5)
        self.assertTrue(all(count == 5 for _, count in world.cleaned))
        self.assertTrue(all(process.waited for process in world.processes))
        self.assertFalse(any(Path(world.temporary.name).iterdir()))

    def test_partial_and_duplicate_selections_do_not_attach_coordinator(self):
        for count in (1, 2, 3, 4, 6):
            with self.subTest(count=count), mock.patch.object(topology.TestIspyTopologies, '__unittest_skip__', False, create=True):
                cases = (self.cases() * 2)[:count]
                if count == 3:
                    cases[2] = topology.TestIspyTopologies('test_line')
                suite = unittest.TestSuite(cases)
                topology.load_tests(unittest.defaultTestLoader, suite, None)
                self.assertTrue(all(not hasattr(case, '_topology_overlap') for case in cases))

    def test_case_callbacks_run_before_owned_resources_close(self):
        world = self.world()
        cases = self.cases()
        line = next(case for case in cases if case.id().endswith('.test_line'))
        original = line.test_line
        observed = []
        def with_later_cleanup():
            line.addCleanup(lambda: observed.append(list(world.cleaned)))
            original()
        line.test_line = with_later_cleanup
        result = self.run_cases(cases, world)
        self.assertTrue(result.wasSuccessful(), result.errors + result.failures)
        self.assertEqual(observed, [[]])
        coordinator = line._topology_overlap
        coordinator.close()
        coordinator.close()
        self.assertEqual(len(world.cleaned), 5)

    def test_direct_single_case_runs_only_its_original_work(self):
        world = self.world(expected=1)
        case = topology.TestIspyTopologies('test_single')
        result = self.run_cases([case], world, opt_in=False)
        self.assertTrue(result.wasSuccessful(), result.errors + result.failures)
        self.assertEqual(world.started, ['single'])
        self.assertEqual(world.maximum, 1)

    def test_direct_partial_multilink_keeps_original_three_cases(self):
        world = self.world(expected=3)
        case = topology.TestIspyTopologies('test_multi_link_topologies')
        result = self.run_cases([case], world, opt_in=False)
        self.assertTrue(result.wasSuccessful(), result.errors + result.failures)
        self.assertEqual(world.started, ['ring', 'ring3', 'all'])
        self.assertEqual(world.maximum, 3)

    def test_worker_error_is_reported_by_owning_original_method(self):
        for top, method in (('line', 'test_line'), ('ring3', 'test_multi_link_topologies'), ('single', 'test_single')):
            with self.subTest(top=top):
                world = self.world(fail=top)
                result = self.run_cases(self.cases(), world)
                self.assertEqual(len(result.errors), 1)
                self.assertTrue(result.errors[0][0].id().endswith('.' + method))
                self.assertIn('worker failed: ' + top, result.errors[0][1])
                self.assertEqual(len(world.cleaned), 5)

    def test_failfast_drains_and_cleans_cases_that_never_run(self):
        world = self.world(fail='line')
        result = self.run_cases(self.cases(), world, failfast=True)
        self.assertEqual(result.testsRun, 1)
        self.assertEqual(len(result.errors), 1)
        self.assertEqual(len(world.cleaned), 5)
        self.assertTrue(all(count == 5 for _, count in world.cleaned))
        self.assertTrue(all(process.waited for process in world.processes))
        self.assertFalse(any(Path(world.temporary.name).iterdir()))

    def test_class_setup_failure_starts_no_workers(self):
        world = self.world()
        result = self.run_cases(self.cases(), world, setup_failure=True)
        self.assertEqual(result.testsRun, 0)
        self.assertEqual(len(result.errors), 1)
        self.assertEqual(world.started, [])
        self.assertEqual(world.teardown, 0)

    def test_decorated_skip_falls_back_without_speculative_work(self):
        cls = topology.TestIspyTopologies
        for target in (cls, cls.test_single):
            with self.subTest(target=target), mock.patch.object(cls, '__unittest_skip__', False, create=True):
                with mock.patch.object(target, '__unittest_skip__', True, create=True):
                    cases = self.cases()
                    suite = unittest.TestSuite(cases)
                    topology.load_tests(unittest.defaultTestLoader, suite, None)
                    self.assertTrue(all(not hasattr(case, '_topology_overlap') for case in cases))

    def test_direct_class_selection_retains_old_peak_of_three(self):
        world = self.world()
        world.ready.set()
        cases = self.cases()
        result = self.run_cases(cases, world, opt_in=False)
        self.assertTrue(result.wasSuccessful(), result.errors + result.failures)
        self.assertEqual(world.maximum, 3)
        self.assertTrue(all(not hasattr(case, '_topology_overlap') for case in cases))
        self.assertCountEqual(world.started, topology.TOPOLOGIES)

    def test_skipped_method_does_not_launch_its_topology(self):
        world = self.world(expected=4)
        world.ready.set()
        with mock.patch.object(topology.TestIspyTopologies.test_single, '__unittest_skip__', True, create=True):
            result = self.run_cases(self.cases(), world)
        self.assertTrue(result.wasSuccessful(), result.errors + result.failures)
        self.assertEqual(len(result.skipped), 1)
        self.assertNotIn('single', world.started)
        self.assertEqual(world.maximum, 3)

    def test_instance_setup_error_leaves_unrun_owner_cleanup_to_class(self):
        world = self.world()
        cases = self.cases()
        line = next(case for case in cases if case.id().endswith('.test_line'))
        def failed_setup():
            raise RuntimeError('instance setup failed')
        line.setUp = failed_setup
        result = self.run_cases(cases, world)
        self.assertEqual(len(result.errors), 1)
        self.assertTrue(result.errors[0][0].id().endswith('.test_line'))
        self.assertEqual(len(world.cleaned), 5)
        self.assertFalse(any(Path(world.temporary.name).iterdir()))

    def test_class_cleanup_failure_is_visible_and_other_stacks_are_drained(self):
        world = self.world(fail='line')
        cases = self.cases()
        world.cleanup_failure = 'single'
        result = self.run_cases(cases, world, failfast=True)
        self.assertFalse(result.wasSuccessful())
        self.assertGreaterEqual(len(result.errors), 2)
        self.assertTrue(any('cleanup sentinel' in error for _, error in result.errors))
        self.assertEqual(len(world.cleaned), 5)
        self.assertFalse(any(Path(world.temporary.name).iterdir()))

    def test_multiple_cleanup_errors_preserve_all_stack_attempts(self):
        coordinator = topology._TopologyOverlap(self.cases())
        closed = []
        def fail(top):
            closed.append(top)
            raise RuntimeError('cleanup ' + top)
        coordinator.cleanups['single'].callback(fail, 'single')
        coordinator.cleanups['line'].callback(fail, 'line')
        coordinator.cleanups['all'].callback(closed.append, 'all')
        with self.assertRaisesRegex(RuntimeError, 'single:.*line:') as caught:
            coordinator.close()
        self.assertEqual(closed, ['single', 'line', 'all'])
        self.assertIsInstance(caught.exception.__cause__, RuntimeError)
        coordinator.close()
        self.assertEqual(len(closed), 3)

    def test_native_setup_failure_cleans_shared_binary_directory(self):
        cls = topology.TestIspyTopologies
        with tempfile.TemporaryDirectory() as parent:
            bindir = Path(parent, 'native')
            bindir.mkdir()
            with mock.patch.object(cls, '__unittest_skip__', False, create=True), \
                 mock.patch.object(topology.subprocess, 'run', return_value=mock.Mock(returncode=0)), \
                 mock.patch.object(topology.os.path, 'exists', return_value=True), \
                 mock.patch.object(topology.tempfile, 'mkdtemp', return_value=str(bindir)), \
                 mock.patch.object(topology, 'build_ispy_check', side_effect=RuntimeError('gcc failed')):
                suite = unittest.TestSuite([cls('test_single')])
                result = unittest.TextTestRunner(stream=io.StringIO()).run(suite)
            self.assertEqual(result.testsRun, 0)
            self.assertEqual(len(result.errors), 1)
            self.assertIn('gcc failed', result.errors[0][1])
            self.assertFalse(bindir.exists())

    def test_server_spawn_failure_cleans_private_directory(self):
        case = topology.TestIspyTopologies('test_single')
        case.exe = {'single': 'simulator'}
        with tempfile.TemporaryDirectory() as parent:
            temporary = Path(parent, 'private')
            temporary.mkdir()
            with mock.patch.object(topology.tempfile, 'mkdtemp', return_value=str(temporary)), \
                 mock.patch.object(topology.subprocess, 'Popen', side_effect=OSError('spawn failed')):
                with self.assertRaisesRegex(OSError, 'spawn failed'):
                    case._start_server('single')
            self.assertTrue(case.doCleanups())
            self.assertFalse(temporary.exists())

    def test_live_client_cleanup_kills_reaps_and_closes_pipe(self):
        case = topology.TestIspyTopologies('test_single')
        case.check = 'client'
        client = FakeProcess()
        with mock.patch.object(topology.subprocess, 'Popen', return_value=client) as spawn:
            self.assertIs(case._start_check('/tmp/private/ispy.sock'), client)
            self.assertTrue(case.doCleanups())
        self.assertTrue(client.killed and client.waited and client.stdout.closed)
        command = spawn.call_args.args[0]
        self.assertEqual(command, ['client', '-x', '-i'])
        self.assertEqual(spawn.call_args.kwargs['env']['TRANSPUTER'], '/tmp/private/ispy.sock')


if __name__ == '__main__':
    unittest.main()
