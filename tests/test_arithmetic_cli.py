"""Arithmetic selector propagation and executable provenance without RTL builds."""
import contextlib
import importlib.util
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


sim = load('arithmetic_sim', 'scripts/run_sim.py')
tvs = load('arithmetic_tvs', 'scripts/run_tvs1.py')


@contextlib.contextmanager
def capture_sim_build():
    """Capture the cache request without publishing fake named executables."""
    with mock.patch.object(sim.verilator_cache, 'build_model',
                           return_value=Path('/fixture/cached/sim')) as request, \
         mock.patch.object(sim, 'publish_executable'):
        yield request


class ArithmeticCli(unittest.TestCase):
    def test_ispy_observer_node_count_matches_elaborated_topology(self):
        for nodes in (1, 2, 3):
            with self.subTest(nodes=nodes), capture_sim_build() as request, \
                    contextlib.redirect_stdout(io.StringIO()):
                sim.build('ispy_net', genvars=[f'-GNODES={nodes}'])
            command = request.call_args.args[0]
            self.assertIn(f'-GNODES={nodes}', command)
            self.assertIn(f'-DISPY_NODES={nodes}', command[command.index('-CFLAGS') + 1])
            self.assertIn(str(ROOT / 'tb/ispy_observation.vlt'), command)
            self.assertNotIn('--public-flat-rw', command)

    def test_cli_reports_only_typed_cache_misses_with_reserved_status(self):
        missing = sim.verilator_cache.CacheMiss('a' * 64, ROOT)
        output = io.StringIO()
        with mock.patch.object(sim, 'main', side_effect=missing), contextlib.redirect_stderr(output):
            self.assertEqual(sim.cli(), 75)
        line = output.getvalue().strip()
        self.assertTrue(line.startswith(sim.CACHE_MISS_PREFIX))
        self.assertEqual(json.loads(line[len(sim.CACHE_MISS_PREFIX):]),
                         {'key': 'a' * 64, 'root': str(ROOT)})
        for error in (RuntimeError('semantic failure'), SystemExit(2)):
            output = io.StringIO()
            with mock.patch.object(sim, 'main', side_effect=error), contextlib.redirect_stderr(output):
                with self.assertRaises(type(error)):
                    sim.cli()
            self.assertEqual(output.getvalue(), '')

    def test_sim_propagates_selector_for_each_processor_harness(self):
        for top in ('t425_top', 'rom_boot', 'cpu_link_boot', 'ispy', 'ispy2', 'ispy_net', 'boot',
                    'timer', 'soc2', 'soc2_boot', 'boot_serial'):
            paths = []
            for algorithm, value in (('serial', 0), ('booth', 1), ('dsp', 2)):
                with self.subTest(top=top, algorithm=algorithm), \
                     capture_sim_build() as compile_call, \
                     contextlib.redirect_stdout(io.StringIO()):
                    paths.append(sim.build(top, mul_algorithm=algorithm))
                    self.assertEqual(Path(paths[-1]).parent.parent, ROOT / 'obj')
                    self.assertIn(f'-GMUL_ALGORITHM={value}',
                                  compile_call.call_args.args[0])
                    self.assertEqual(str(ROOT / 'tb/ispy_observation.vlt') in compile_call.call_args.args[0],
                                     top in ('ispy', 'ispy2', 'ispy_net'))
            self.assertNotIn('_booth', paths[0])
            self.assertIn('_booth', paths[1])
            self.assertIn('_dsp', paths[2])
            self.assertEqual(len(set(paths)), 3)

    def test_sim_creates_build_parent_before_compilation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            def compile_fixture(command, **kwargs):
                directory = Path(command[command.index('--Mdir') + 1])
                self.assertEqual(directory.parent, root / 'obj')
                self.assertTrue(directory.parent.is_dir())
                cached = root / 'cached'
                cached.write_text('cached executable')
                return cached
            with mock.patch.object(sim, 'ROOT', str(root)), \
                 mock.patch.object(sim.verilator_cache, 'build_model', side_effect=compile_fixture), \
                 contextlib.redirect_stdout(io.StringIO()):
                executable = Path(sim.build('t425_top'))
            self.assertEqual(executable, root / 'obj' / 't425_top' / 't425_top_sim')
            self.assertTrue(executable.is_symlink())
            self.assertFalse(Path(sim.os.readlink(executable)).is_absolute())
            self.assertEqual(executable.read_text(), 'cached executable')
            relocated = root / 'relocated'
            relocated.mkdir()
            for name in ('cached', 'obj'):
                (root / name).rename(relocated / name)
            self.assertEqual((relocated / 'obj/t425_top/t425_top_sim').read_text(),
                             'cached executable')

    def test_cached_replacement_preserves_named_path_and_running_image(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            ordinary, traced = root / 'ordinary', root / 'traced'
            ordinary.write_bytes(b'ordinary model')
            traced.write_bytes(b'traced model')
            with mock.patch.object(sim, 'ROOT', str(root)), \
                 mock.patch.object(sim.verilator_cache, 'build_model',
                                   side_effect=[ordinary, traced, RuntimeError('compile failed')]) as request, \
                 mock.patch.dict(sim.os.environ, {}, clear=True), \
                 contextlib.redirect_stdout(io.StringIO()):
                named = Path(sim.build('t425_top'))
                self.assertEqual(named, root / 'obj/t425_top/t425_top_sim')
                self.assertIsNone(request.call_args.kwargs['timeout'])
                self.assertEqual(request.call_args.kwargs['root'], root)
                with named.open('rb') as running:
                    with mock.patch.dict(sim.os.environ, {'SIM_WAVES': '1'}):
                        self.assertEqual(Path(sim.build('t425_top')), named)
                    traced_command = request.call_args.args[0]
                    self.assertIn('--trace-fst', traced_command)
                    self.assertIn('-DTRACE_FST', traced_command)
                    self.assertEqual(named.read_bytes(), b'traced model')
                    self.assertEqual(running.read(), b'ordinary model')
                with self.assertRaisesRegex(RuntimeError, 'compile failed'):
                    sim.build('t425_top')
                self.assertEqual(named.read_bytes(), b'traced model')
            self.assertEqual(ordinary.read_bytes(), b'ordinary model')
            self.assertFalse(list(named.parent.glob('.executable-*')))

    def test_sim_cli_selects_booth(self):
        argv = ['run_sim.py', '--top', 'ispy_net', '--build-only',
                '--mul-algorithm', 'booth']
        with mock.patch.object(sys, 'argv', argv), \
             mock.patch.object(sim, 'build', return_value='/fixture/simulator') as build, \
             contextlib.redirect_stdout(io.StringIO()):
            sim.main()
        self.assertEqual(build.call_args.kwargs['mul_algorithm'], 'booth')

    def test_sim_cli_selects_dsp(self):
        argv = ['run_sim.py', '--top', 'ispy_net', '--build-only',
                '--mul-algorithm', 'dsp']
        with mock.patch.object(sys, 'argv', argv), \
             mock.patch.object(sim, 'build', return_value='/fixture/simulator') as build, \
             contextlib.redirect_stdout(io.StringIO()):
            sim.main()
        self.assertEqual(build.call_args.kwargs['mul_algorithm'], 'dsp')

    def test_default_build_only_selects_real_cpu(self):
        with tempfile.TemporaryDirectory() as directory:
            argv = ['run_sim.py', '--build-only', '--workdir', directory]
            with mock.patch.object(sys, 'argv', argv), \
                    mock.patch.object(sim, 'build', return_value='/fixture/simulator') as build, \
                    contextlib.redirect_stdout(io.StringIO()):
                sim.main()
            self.assertEqual(build.call_args.args[0], 't425_top')

    def test_retired_stub_top_is_rejected_before_compilation(self):
        with capture_sim_build() as compile_call:
            with self.assertRaises(SystemExit):
                sim.build('tb_stub')
            compile_call.assert_not_called()

    def test_invalid_selectors_fail_before_compilation(self):
        with capture_sim_build() as compile_call:
            with self.assertRaises(ValueError):
                sim.build('t425_top', mul_algorithm='unknown')
            with self.assertRaises(SystemExit):
                sim.build('c011_mode1', mul_algorithm='booth')
            compile_call.assert_not_called()
        for module, argv in ((sim, ['run_sim.py', '--mul-algorithm', 'unknown']),
                             (tvs, ['run_tvs1.py', '--mul-algorithm', 'unknown'])):
            with mock.patch.object(sys, 'argv', argv), \
                 contextlib.redirect_stderr(io.StringIO()), \
                 self.assertRaises(SystemExit) as caught:
                module.main()
            self.assertEqual(caught.exception.code, 2)
        with self.assertRaises(ValueError):
            tvs.model_parameters(mul_algorithm='unknown')

    def test_tvs_build_cache_and_provenance_distinguish_algorithms(self):
        self.assertEqual(tvs.build_directory(), ROOT / 'obj' / 'tvs1')
        self.assertEqual(tvs.build_directory(1, 'booth'),
                         ROOT / 'obj' / 'tvs1_booth_accurate')
        self.assertEqual(tvs.build_directory(1, 'dsp', 'two-bit'),
                         ROOT / 'obj' / 'tvs1_dsp_div2bit_accurate')
        self.assertEqual(len({tvs.build_directory(mul_algorithm=a)
                              for a in ('serial', 'booth', 'dsp')}), 3)
        with tempfile.TemporaryDirectory() as tmp:
            for algorithm, value in (('serial', 0), ('booth', 1), ('dsp', 2)):
                directory = Path(tmp) / algorithm

                def compile_fixture(command, **kwargs):
                    (directory / 'tvs1_sim').write_bytes(b'independent simulator fixture')

                with mock.patch.object(tvs, 'model_sources', return_value={}), \
                     mock.patch.object(tvs.subprocess, 'run', side_effect=compile_fixture) as compile_call, \
                     mock.patch.object(tvs.subprocess, 'check_output', return_value='fixture'):
                    exe = tvs.build(directory, mul_algorithm=algorithm)
                    self.assertIn(f'-GMUL_ALGORITHM={value}', compile_call.call_args.args[0])
                    stamp = tvs.verify_executable(exe, mul_algorithm=algorithm)
                    self.assertEqual(stamp['parameters']['MUL_ALGORITHM'], value)
                    for other in ('serial', 'booth', 'dsp'):
                        if other != algorithm:
                            with self.assertRaisesRegex(ValueError, 'parameters'):
                                tvs.verify_executable(exe, mul_algorithm=other)

    def test_tvs_cli_records_and_verifies_selected_algorithm(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            exe = root / 'simulator'
            exe.write_bytes(b'fixture')
            argv = ['--tvs-dir', str(root / 'external'), '--output-dir', str(root / 'out'),
                    '--executable', str(exe), '--mul-algorithm', 'booth']
            with mock.patch.object(tvs, 'inventory', return_value=[{'name': 'fixture'}]), \
                 mock.patch.object(tvs, 'run_case', return_value={
                     'case': 'fixture', 'coverage': 'full', 'status': 'pass',
                     'input_packets_tested': 1, 'input_packets_total': 1, 'seconds': 0}), \
                 mock.patch.object(tvs, 'verify_executable',
                                   side_effect=lambda executable, *configuration, **options:
                                   {'parameters': tvs.model_parameters(*configuration, **options)}) as verify, \
                 mock.patch.object(tvs, 'digest', return_value='fixture'), \
                 mock.patch.object(tvs.subprocess, 'check_output', return_value='fixture'):
                self.assertEqual(tvs.main(argv), 0)
            verify.assert_called_once_with(exe.resolve(), 0, 'booth', 'serial', 'serial', 'serial', 'serial', 't425', 'serial', 0)
            report = json.loads((root / 'out/results.json').read_text())
            self.assertEqual(report['mul_algorithm'], 'booth')
            self.assertIn('MUL_ALGORITHM=1', (root / 'out/results.md').read_text())

    def test_tvs_cli_records_and_verifies_dsp_algorithm(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            exe = root / 'simulator'
            exe.write_bytes(b'fixture')
            argv = ['--tvs-dir', str(root / 'external'), '--output-dir', str(root / 'out'),
                    '--executable', str(exe), '--mul-algorithm', 'dsp']
            with mock.patch.object(tvs, 'inventory', return_value=[{'name': 'fixture'}]), \
                 mock.patch.object(tvs, 'run_case', return_value={
                     'case': 'fixture', 'coverage': 'full', 'status': 'pass',
                     'input_packets_tested': 1, 'input_packets_total': 1, 'seconds': 0}), \
                 mock.patch.object(tvs, 'verify_executable',
                                   side_effect=lambda executable, *configuration, **options:
                                   {'parameters': tvs.model_parameters(*configuration, **options)}) as verify, \
                 mock.patch.object(tvs, 'digest', return_value='fixture'), \
                 mock.patch.object(tvs.subprocess, 'check_output', return_value='fixture'):
                self.assertEqual(tvs.main(argv), 0)
            verify.assert_called_once_with(exe.resolve(), 0, 'dsp', 'serial', 'serial', 'serial', 'serial', 't425', 'serial', 0)
            report = json.loads((root / 'out/results.json').read_text())
            self.assertEqual(report['mul_algorithm'], 'dsp')
            self.assertIn('MUL_ALGORITHM=2', (root / 'out/results.md').read_text())

    def test_tvs_cli_builds_dsp_with_other_selected_parameters(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            exe = root / 'simulator'
            exe.write_bytes(b'fixture')
            argv = ['--tvs-dir', str(root / 'external'), '--output-dir', str(root / 'out'),
                    '--mul-algorithm', 'dsp', '--div-algorithm', 'two-bit',
                    '--accurate-instruction-timing', '1']
            with mock.patch.object(tvs, 'inventory', return_value=[]), \
                 mock.patch.object(tvs, 'build', return_value=exe) as build, \
                 mock.patch.object(tvs, 'verify_executable',
                                   side_effect=lambda executable, *configuration, **options:
                                   {'parameters': tvs.model_parameters(*configuration, **options)}) as verify, \
                 mock.patch.object(tvs, 'digest', return_value='fixture'), \
                 mock.patch.object(tvs.subprocess, 'check_output', return_value='fixture'):
                self.assertEqual(tvs.main(argv), 0)
            build.assert_called_once_with(ROOT / 'obj' / 'tvs1_dsp_div2bit_accurate',
                                          1, 'dsp', 'two-bit', 'serial', 'serial', 'serial', 't425', 'serial', 0)
            verify.assert_called_once_with(exe, 1, 'dsp', 'two-bit', 'serial', 'serial', 'serial', 't425', 'serial', 0)

    def test_divide_build_propagation_and_default_cache_preservation(self):
        for top in ('t425_top', 'rom_boot', 'cpu_link_boot', 'ispy', 'ispy2', 'ispy_net', 'boot',
                    'timer', 'soc2', 'soc2_boot', 'boot_serial'):
            paths = []
            for algorithm, value in (('serial', 0), ('two-bit', 1), ('four-bit', 2)):
                with self.subTest(top=top, algorithm=algorithm), \
                     capture_sim_build() as compile_call, \
                     contextlib.redirect_stdout(io.StringIO()):
                    paths.append(sim.build(top, div_algorithm=algorithm))
                    self.assertIn(f'-GDIV_ALGORITHM={value}', compile_call.call_args.args[0])
            self.assertNotIn('_div2bit', paths[0])
            self.assertIn('_div2bit', paths[1])
            self.assertIn('_div_four_bit', paths[2])
            self.assertEqual(len(set(paths)), 3)

    def test_divide_cli_selects_two_bit_and_rejects_invalid_choices(self):
        argv = ['run_sim.py', '--top', 'ispy_net', '--build-only',
                '--div-algorithm', 'two-bit']
        with mock.patch.object(sys, 'argv', argv), \
             mock.patch.object(sim, 'build', return_value='/fixture/simulator') as build, \
             contextlib.redirect_stdout(io.StringIO()):
            sim.main()
        self.assertEqual(build.call_args.kwargs['div_algorithm'], 'two-bit')
        for module, argv in ((sim, ['run_sim.py', '--div-algorithm', 'unknown']),
                             (tvs, ['run_tvs1.py', '--div-algorithm', 'unknown'])):
            with mock.patch.object(sys, 'argv', argv), \
                 contextlib.redirect_stderr(io.StringIO()), \
                 self.assertRaises(SystemExit) as caught:
                module.main()
            self.assertEqual(caught.exception.code, 2)
        with self.assertRaises(ValueError):
            tvs.model_parameters(div_algorithm='unknown')
        with capture_sim_build() as compile_call:
            with self.assertRaises(ValueError):
                sim.build('t425_top', div_algorithm='unknown')
            with self.assertRaises(SystemExit):
                sim.build('c011_mode1', div_algorithm='two-bit')
            compile_call.assert_not_called()

    def test_divide_cli_selects_four_bit(self):
        argv = ['run_sim.py', '--top', 'soc2', '--build-only',
                '--div-algorithm', 'four-bit']
        with mock.patch.object(sys, 'argv', argv), \
             mock.patch.object(sim, 'build', return_value='/fixture/simulator') as build, \
             contextlib.redirect_stdout(io.StringIO()):
            sim.main()
        self.assertEqual(build.call_args.kwargs['div_algorithm'], 'four-bit')
        self.assertEqual(tvs.build_directory(1, 'booth', 'four-bit'),
                         ROOT / 'obj' / 'tvs1_booth_div_four_bit_accurate')

    def test_tvs_divide_cache_build_and_replay_provenance(self):
        self.assertEqual(tvs.build_directory(div_algorithm='two-bit'),
                         ROOT / 'obj' / 'tvs1_div2bit')
        self.assertEqual(tvs.build_directory(1, 'booth', 'two-bit'),
                         ROOT / 'obj' / 'tvs1_booth_div2bit_accurate')
        with tempfile.TemporaryDirectory() as tmp:
            for algorithm, value in (('serial', 0), ('two-bit', 1), ('four-bit', 2)):
                directory = Path(tmp) / algorithm

                def compile_fixture(command, **kwargs):
                    (directory / 'tvs1_sim').write_bytes(b'independent divide fixture')

                with mock.patch.object(tvs, 'model_sources', return_value={}), \
                     mock.patch.object(tvs.subprocess, 'run', side_effect=compile_fixture) as compile_call, \
                     mock.patch.object(tvs.subprocess, 'check_output', return_value='fixture'):
                    exe = tvs.build(directory, div_algorithm=algorithm)
                    self.assertIn(f'-GDIV_ALGORITHM={value}', compile_call.call_args.args[0])
                    stamp = tvs.verify_executable(exe, div_algorithm=algorithm)
                    self.assertEqual(stamp['parameters']['DIV_ALGORITHM'], value)
                    with self.assertRaisesRegex(ValueError, 'parameters'):
                        tvs.verify_executable(exe, div_algorithm=('four-bit' if value != 2 else 'two-bit'))

    def test_tvs_cli_records_and_verifies_divide_selector(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            exe = root / 'simulator'
            exe.write_bytes(b'fixture')
            argv = ['--tvs-dir', str(root / 'external'), '--output-dir', str(root / 'out'),
                    '--executable', str(exe), '--div-algorithm', 'two-bit']
            with mock.patch.object(tvs, 'inventory', return_value=[{'name': 'fixture'}]), \
                 mock.patch.object(tvs, 'run_case', return_value={
                     'case': 'fixture', 'coverage': 'full', 'status': 'pass',
                     'input_packets_tested': 1, 'input_packets_total': 1, 'seconds': 0}), \
                 mock.patch.object(tvs, 'verify_executable',
                                   side_effect=lambda executable, *configuration, **options:
                                   {'parameters': tvs.model_parameters(*configuration, **options)}) as verify, \
                 mock.patch.object(tvs, 'digest', return_value='fixture'), \
                 mock.patch.object(tvs.subprocess, 'check_output', return_value='fixture'):
                self.assertEqual(tvs.main(argv), 0)
            verify.assert_called_once_with(exe.resolve(), 0, 'serial', 'two-bit', 'serial', 'serial', 'serial', 't425', 'serial', 0)
            report = json.loads((root / 'out/results.json').read_text())
            self.assertEqual(report['div_algorithm'], 'two-bit')
            self.assertIn('DIV_ALGORITHM=1', (root / 'out/results.md').read_text())


    def test_tvs_cli_records_and_verifies_four_bit_selector(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            exe = root / 'simulator'
            exe.write_bytes(b'fixture')
            argv = ['--tvs-dir', str(root / 'external'), '--output-dir', str(root / 'out'),
                    '--executable', str(exe), '--div-algorithm', 'four-bit']
            with mock.patch.object(tvs, 'inventory', return_value=[{'name': 'fixture'}]), \
                 mock.patch.object(tvs, 'run_case', return_value={
                     'case': 'fixture', 'coverage': 'full', 'status': 'pass',
                     'input_packets_tested': 1, 'input_packets_total': 1, 'seconds': 0}), \
                 mock.patch.object(tvs, 'verify_executable',
                                   side_effect=lambda executable, *configuration, **options:
                                   {'parameters': tvs.model_parameters(*configuration, **options)}) as verify, \
                 mock.patch.object(tvs, 'digest', return_value='fixture'), \
                 mock.patch.object(tvs.subprocess, 'check_output', return_value='fixture'):
                self.assertEqual(tvs.main(argv), 0)
            verify.assert_called_once_with(exe.resolve(), 0, 'serial', 'four-bit', 'serial', 'serial', 'serial', 't425', 'serial', 0)
            report = json.loads((root / 'out/results.json').read_text())
            self.assertEqual(report['div_algorithm'], 'four-bit')
            self.assertIn('DIV_ALGORITHM=2', (root / 'out/results.md').read_text())


class NormCli(unittest.TestCase):
    def test_forwarding_and_cache_for_every_processor_harness_and_timing_mode(self):
        for top in ('t425_top', 'rom_boot', 'cpu_link_boot', 'ispy', 'ispy2', 'ispy_net', 'boot',
                    'timer', 'soc2', 'soc2_boot', 'boot_serial'):
            caches = set()
            for mode in (0, 1):
                for algorithm in ('serial', 'parallel'):
                    with capture_sim_build() as compile_call, \
                         contextlib.redirect_stdout(io.StringIO()):
                        exe = sim.build(top, accurate_instruction_timing=mode, norm_algorithm=algorithm)
                    self.assertNotIn(exe, caches)
                    caches.add(exe)
                    self.assertEqual('_norm_parallel' in exe, algorithm == 'parallel')
                    self.assertIn(f'-GNORM_ALGORITHM={int(algorithm == "parallel")}', compile_call.call_args.args[0])
                    self.assertIn(f'-GACCURATE_INSTRUCTION_TIMING={mode}', compile_call.call_args.args[0])

    def test_cli_forwarding_and_invalid_choice(self):
        with mock.patch.object(sys, 'argv', ['run_sim.py', '--top', 'ispy_net', '--build-only',
                                             '--norm-algorithm', 'parallel']), \
             mock.patch.object(sim, 'build', return_value='/fixture/simulator') as build, \
             contextlib.redirect_stdout(io.StringIO()):
            sim.main()
        self.assertEqual(build.call_args.kwargs['norm_algorithm'], 'parallel')
        with capture_sim_build() as compile_call:
            with self.assertRaises(ValueError):
                sim.build('t425_top', norm_algorithm='unknown')
            with self.assertRaises(SystemExit):
                sim.build('c011_mode1', norm_algorithm='parallel')
            compile_call.assert_not_called()
        for module, argv in ((sim, ['run_sim.py', '--norm-algorithm', 'unknown']),
                             (tvs, ['run_tvs1.py', '--norm-algorithm', 'unknown'])):
            with mock.patch.object(sys, 'argv', argv), contextlib.redirect_stderr(io.StringIO()), \
                 self.assertRaises(SystemExit) as caught:
                module.main()
            self.assertEqual(caught.exception.code, 2)


class BitcntCli(unittest.TestCase):
    def test_forwarding_and_cache_for_every_processor_harness_and_timing_mode(self):
        for top in ('t425_top', 'rom_boot', 'cpu_link_boot', 'ispy', 'ispy2', 'ispy_net', 'boot',
                    'timer', 'soc2', 'soc2_boot', 'boot_serial'):
            caches = set()
            for mode in (0, 1):
                for algorithm in ('serial', 'parallel'):
                    with capture_sim_build() as compile_call, \
                         contextlib.redirect_stdout(io.StringIO()):
                        exe = sim.build(top, accurate_instruction_timing=mode, bitcnt_algorithm=algorithm)
                    self.assertNotIn(exe, caches)
                    caches.add(exe)
                    self.assertEqual('_bitcnt_parallel' in exe, algorithm == 'parallel')
                    self.assertIn(f'-GBITCNT_ALGORITHM={int(algorithm == "parallel")}', compile_call.call_args.args[0])
                    self.assertIn(f'-GACCURATE_INSTRUCTION_TIMING={mode}', compile_call.call_args.args[0])

    def test_cli_forwarding_and_invalid_choice(self):
        with mock.patch.object(sys, 'argv', ['run_sim.py', '--top', 'ispy_net', '--build-only',
                                             '--bitcnt-algorithm', 'parallel']), \
             mock.patch.object(sim, 'build', return_value='/fixture/simulator') as build, \
             contextlib.redirect_stdout(io.StringIO()):
            sim.main()
        self.assertEqual(build.call_args.kwargs['bitcnt_algorithm'], 'parallel')
        with capture_sim_build() as compile_call:
            with self.assertRaises(ValueError):
                sim.build('t425_top', bitcnt_algorithm='unknown')
            with self.assertRaises(SystemExit):
                sim.build('c011_mode1', bitcnt_algorithm='parallel')
            compile_call.assert_not_called()
        for module, argv in ((sim, ['run_sim.py', '--bitcnt-algorithm', 'unknown']),
                             (tvs, ['run_tvs1.py', '--bitcnt-algorithm', 'unknown'])):
            with mock.patch.object(sys, 'argv', argv), contextlib.redirect_stderr(io.StringIO()), \
                 self.assertRaises(SystemExit) as caught:
                module.main()
            self.assertEqual(caught.exception.code, 2)


class Move2dCli(unittest.TestCase):
    def test_forwarding_and_cache_for_every_processor_harness_and_timing_mode(self):
        for top in ('t425_top', 'rom_boot', 'cpu_link_boot', 'ispy', 'ispy2', 'ispy_net', 'boot',
                    'timer', 'soc2', 'soc2_boot', 'boot_serial'):
            caches = set()
            for mode in (0, 1):
                for algorithm in ('t425', 'fast'):
                    with capture_sim_build() as compile_call, \
                         contextlib.redirect_stdout(io.StringIO()):
                        exe = sim.build(top, accurate_instruction_timing=mode, move2d_algorithm=algorithm)
                    self.assertNotIn(exe, caches)
                    caches.add(exe)
                    self.assertEqual('_move2d_fast' in exe, algorithm == 'fast')
                    self.assertIn(f'-GMOVE2D_ALGORITHM={int(algorithm == "fast")}', compile_call.call_args.args[0])
                    self.assertIn(f'-GACCURATE_INSTRUCTION_TIMING={mode}', compile_call.call_args.args[0])

    def test_cli_forwarding_and_invalid_choice(self):
        with mock.patch.object(sys, 'argv', ['run_sim.py', '--top', 'ispy_net', '--build-only',
                                             '--move2d-algorithm', 'fast']), \
             mock.patch.object(sim, 'build', return_value='/fixture/simulator') as build, \
             contextlib.redirect_stdout(io.StringIO()):
            sim.main()
        self.assertEqual(build.call_args.kwargs['move2d_algorithm'], 'fast')
        with capture_sim_build() as compile_call:
            with self.assertRaises(ValueError):
                sim.build('t425_top', move2d_algorithm='unknown')
            with self.assertRaises(SystemExit):
                sim.build('c011_mode1', move2d_algorithm='fast')
            compile_call.assert_not_called()
        for module, argv in ((sim, ['run_sim.py', '--move2d-algorithm', 'unknown']),
                             (tvs, ['run_tvs1.py', '--move2d-algorithm', 'unknown'])):
            with mock.patch.object(sys, 'argv', argv), contextlib.redirect_stderr(io.StringIO()), \
                 self.assertRaises(SystemExit) as caught:
                module.main()
            self.assertEqual(caught.exception.code, 2)


class CombinedNormalizerBitcounterCache(unittest.TestCase):
    def test_independent_selectors_and_suffix_order(self):
        sim_caches, tvs_caches = set(), set()
        for mode in (0, 1):
            for norm in ('serial', 'parallel'):
                for bitcnt in ('serial', 'parallel'):
                    with capture_sim_build() as compile_call, contextlib.redirect_stdout(io.StringIO()):
                        exe = sim.build('t425_top', accurate_instruction_timing=mode,
                                        norm_algorithm=norm, bitcnt_algorithm=bitcnt)
                    self.assertNotIn(exe, sim_caches)
                    sim_caches.add(exe)
                    cmd = compile_call.call_args.args[0]
                    self.assertIn(f'-GNORM_ALGORITHM={int(norm == "parallel")}', cmd)
                    self.assertIn(f'-GBITCNT_ALGORITHM={int(bitcnt == "parallel")}', cmd)
                    cache = tvs.build_directory(mode, 'serial', 'serial', 'serial', norm, bitcnt)
                    self.assertNotIn(cache, tvs_caches)
                    tvs_caches.add(cache)
                    if mode and bitcnt == 'parallel':
                        self.assertIn('_bitcnt_parallel_accurate', exe)
                        self.assertIn('_bitcnt_parallel_accurate', cache.name)
                    params = tvs.model_parameters(mode, 'serial', 'serial', 'serial', norm, bitcnt)
                    self.assertEqual(params['NORM_ALGORITHM'], int(norm == 'parallel'))
                    self.assertEqual(params['BITCNT_ALGORITHM'], int(bitcnt == 'parallel'))
