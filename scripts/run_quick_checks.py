#!/usr/bin/env python3
"""Select PR instruction checks while keeping full TVS and ISPY as release gates."""
import argparse
from contextlib import contextmanager, nullcontext
import hashlib
import json
import os
import re
from pathlib import Path
import shutil
import subprocess
import sys
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))
from tests import test_sim_t425 as corpus
from scripts.rtl_sources import PATHS
from scripts import verilator_cache

SMOKE = ('asm/smoke_direct.asm', 'asm/sec_alu.asm', 'asm/read_after_write.asm')
CORE_EDGE_TESTS = tuple('tests.test_' + name for name in (
    'div_edges', 'mul_edges', 'shr_edges', 'lsum_edges', 'xword', 'longshift',
    'lmul_tail', 'fetch_coherence', 'ldinf', 'unpacksn', 'cflerr', 'roundsn',
    'postnormsn_edges', 'fmul_edges', 'division_tail_edges', 'tvs2_register_tails',
    'taltwt_ready', 'timer_delete_deadline', 'timer_rollover',
    'soft_channel_alt', 'link_register_bytes'))
CONTROL_BOOT_TESTS = (
    'tests.test_scheduler_matrix', 'tests.test_scheduler_alias',
    'tests.test_scheduler_timing', 'tests.test_scheduler_safety',
    'tests.test_scheduler_overhead', 'tests.test_scheduler_resume_timing',
    'tests.test_timer_rate', 'tests.test_debug_timers', 'tests.test_debug_break_rtl',
    'tests.test_event_alt', 'tests.test_engine_wake_pc', 'tests.test_analyse_bootstrap')
FP_SHARED_BOOT_TESTS = tuple('tests.test_' + name for name in (
    'fpu_stack_rtl', 'fp_numeric_rtl', 'fp_predicates', 'fp_sequences_rtl',
    'fp_preemption_rtl', 't805_fpu_rtl'))
FP_SV_BOOT_TESTS = tuple('tests.test_' + name for name in (
    'fp_overlap', 'fp_lifecycle', 'fp_interrupt', 'fpu_memory'))
FP_BOOT_TESTS = FP_SHARED_BOOT_TESTS + FP_SV_BOOT_TESTS + (
    'tests.test_fp_activation_rtl', 'tests.test_fpu_observation',
    'tests.test_fp_boot_harness')
BLOCKS = {
    't425_mul.v': (('tests.test_mul_block',), ('asm/sec_alu.asm', 'asm/sec_long.asm')),
    't425_div.v': (('tests.test_div_block',), ('asm/sec_div.asm',)),
    't425_shift.v': (('tests.test_shift',), ('asm/sec_alu.asm',)),
    't425_longshift.v': (('tests.test_longshift_algorithms',), ('asm/sec_long.asm',)),
    't425_norm.v': (('tests.test_norm',), ('asm/sec_move.asm',)),
    't425_bitcnt.v': (('tests.test_bitcnt',), ('asm/sec_t800_alu.asm',)),
    't425_crc.v': (('tests.test_crc_block',), ('asm/sec_t800_alu.asm',)),
}
# The assembly trace corpus exercises the default, FPU-disabled processor.
# Select enabled-core witnesses explicitly for FP changes; broadening that
# corpus alone would leave all of these parameter-gated paths untested.
FPU_INTEGRATION = ('tests.test_fp_numeric_rtl', 'tests.test_fp_overlap')
FPU_SOURCES = {
    'rtl/t805/fpu/t805_fp_arith.v': ('tests.test_fp_arith', 'tests.test_fp_sequences_rtl'),
    'rtl/t805/fpu/t805_fp_convert.v': ('tests.test_fp_convert', 'tests.test_fp_sequences_rtl'),
    'rtl/t805/fpu/t805_fp_special.v': ('tests.test_fp_special',),
    'rtl/t805/fpu/t805_fp_stack.v': ('tests.test_fpu_stack_rtl', 'tests.test_fp_preemption_rtl'),
    'tools/fp_ieee.py': ('tests.test_fp_ieee', 'tests.test_fp_arith', 'tests.test_fp_convert'),
    'tools/fp_ops.py': ('tests.test_fp_ops', 'tests.test_fp_sequences_rtl'),
    'tools/fpu.py': ('tests.test_fpu_state', 'tests.test_fp_preemption_rtl'),
}
RUNNER_TESTS = ('tests.test_arithmetic_cli', 'tests.test_tvs1_timing',
                'tests.test_release_qualification', 'tests.test_tvs1_runner.Tvs1Runner')
TRANSPORT_TESTS = ('tests.test_verilatorlink_read_timeout.TestReadLinkTimeout',
                   'tests.test_verilatorlink_read_timeout.TestSimulatorReadProtocol')
CASES = SMOKE

# Optional attachment checks use short pin/ownership witnesses, not release matrices.
MEMORY_FOCUSED = (
    'tests.test_mem_t425_refresh', 'tests.test_t425_config_scan',
    'tests.test_t425_memory_boot', 'tests.test_t425_memory_boot_boundary',
    'tests.test_memory_startup_hold', 'tests.test_analyse_startup_slice',
    'tests.test_mem_t425_programmable', 'tests.test_mem_t425_dma',
    'tests.test_t425_memory_dma',
)
MEMORY_OPTIONAL_FILES = {
    'rtl/t425/memory/mem_t425bus.v', 'rtl/t425/memory/mem_t425_bridge.v',
    'rtl/t425/t425_memory_presets.vh', 'rtl/t425/memory/t425_memory.v',
    'rtl/t425/wrappers/t425_memory_top.v',
}
MEMORY_SHORT_FIXTURES = {
    'tb/tb_mem_t425_refresh.sv', 'tb/tb_t425_config_scan.sv',
    'tb/tb_memory_boot.sv', 'tb/tb_memory_boot_boundary.sv',
    'tb/tb_memory_startup_hold.sv', 'tb/config_board_model.sv',
    'tb/native_memory_model.sv', 'tb/tb_analyse_startup_slice.sv',
}

# Explicit edits retain the full assertions, even when these modules are slower.
MEMORY_FULL_FIXTURES = {
    'tb/tb_mem_t425_dma.sv': 'tests.test_mem_t425_dma',
    'tb/tb_memory_dma_boot.sv': 'tests.test_t425_memory_dma',
    'tb/tb_programmable.sv': 'tests.test_mem_t425_programmable',
    'tb/tb_burst.sv': 'tests.test_mem_t425_programmable',
    'tb/tb_mem_t425_wait.sv': 'tests.test_mem_t425_wait',
    'tb/tb_mem_t425_zero.sv': 'tests.test_mem_t425_zero',
    'tb/mem_t425_zero_case.sv': 'tests.test_mem_t425_zero',
    'tb/tb_mem_t425_presets.sv': 'tests.test_mem_t425_presets',
    'tb/mem_t425_preset_case.sv': 'tests.test_mem_t425_presets',
    'tb/tb_mem_t425bus.sv': 'tests.test_mem_t425bus',
    'tb/tb_mem_t425_bridge.sv': 'tests.test_mem_t425_bridge',
    'tb/tb_mem_t425_bridge_latency.sv': 'tests.test_mem_t425_bridge',
}



def parse_changes(data):
    """Include both sides of renames/copies and retain deleted paths."""
    tokens = data.decode().rstrip('\0').split('\0') if data else []
    paths = []
    cursor = 0
    while cursor < len(tokens):
        status = tokens[cursor]
        count = 2 if status.startswith(('R', 'C')) else 1
        paths.extend(tokens[cursor + 1:cursor + 1 + count])
        cursor += count + 1
    return paths


def changed_paths(base):
    if not base or set(base) == {'0'}:
        return None
    try:
        subprocess.run(['git', 'rev-parse', '--verify', base + '^{commit}'],
                       cwd=ROOT, check=True, capture_output=True)
        data = subprocess.check_output(['git', 'diff', '--name-status', '-z',
                                        '--find-renames', base + '...HEAD'], cwd=ROOT)
        return parse_changes(data)
    except subprocess.CalledProcessError:
        return None


def require_base(base):
    """Resolve an explicit comparison base, refusing the broad fallback."""
    if not base or set(base) == {'0'}:
        raise ValueError('--require-base needs a valid explicit --base commit')
    try:
        return subprocess.check_output(
            ['git', 'rev-parse', '--verify', base + '^{commit}'],
            cwd=ROOT, text=True, stderr=subprocess.PIPE).strip()
    except subprocess.CalledProcessError as error:
        raise ValueError('--base must resolve to a commit') from error


def write_selection(directory, plan, base):
    """Persist the chosen workload before tests can fail or time out."""
    head = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip()
    workload = {key: plan[key] for key in ('tests', 'programs', 'broad_trace')}
    digest = hashlib.sha256(json.dumps(workload, sort_keys=True).encode()).hexdigest()
    selection = dict(plan, head=head, base=base, selection_sha256=digest)
    directory.mkdir(parents=True, exist_ok=True)
    (directory / 'selection.json').write_text(json.dumps(selection, indent=2) + '\n')
    return selection


def plan_changes(paths):
    tests, programs, reasons = set(), set(SMOKE), []
    broad = paths is None
    if broad:
        reasons.append('No usable base revision: include the complete assembly trace corpus.')
    for path in paths or ():
        # Canonicalise deleted/old rename paths from the former flat tree.
        name = Path(path).name
        if path == 'rtl/t425/' + name and name in PATHS:
            path = PATHS[name]
        block = name if path.startswith('rtl/t425/') else name[3:-4] + '.v' if path.startswith('tb/tb_') and name.endswith('.cpp') else None
        if path in ('tests/network_boot_corpus.py', 'tests/soc2_utils.py',
                    'tb/four_link_pair.v', 'tb/tb_four_link_pair.cpp',
                    'tools/cpu_boot.py', 'tb/cpu_boot.v', 'tb/sim_rom.v',
                    'tb/cpu_trace.h', 'scripts/run_sim.py', 'scripts/run_link.py'):
            programs.update(('asm/four_link_concurrent.asm',
                             'channels/hard_enbc_disc.asm',
                             'channels/hard_loopback.asm', 'channels/hard_resetch.asm'))
        if path in ('rtl/simulation/soc2.v', 'tb/tb_soc2.cpp',
                    'tools/golden_trace2.py', 'tools/golden_trace_soc2_boot.py',
                    'tools/soc2_boot.py', 'tests/soc2_utils.py', 'scripts/run_sim.py', 'scripts/run_link.py', 'tools/cpu_boot.py',
                    'tb/cpu_trace.h'):
            tests.update(('tests.test_soc2', 'tests.test_soc2_boot',
                          'tests.test_hard_alt_wakeup', 'tests.test_cpu_boot_runner'))
        if path in ('tb/tb_boot.cpp', 'tb/tb_boot_serial.cpp', 'tb/tb_boot_serial.v',
                    'tools/golden_boot_trace.py'):
            tests.update(('tests.test_boot', 'tests.test_boot_serial'))
        if path in ('tb/tb_c012_parallel_boot.cpp', 'tb/c012_parallel_boot.v'):
            tests.add('tests.test_c012_parallel')
        if path in ('tb/tb_ispy.cpp', 'tb/tb_ispy2.cpp', 'tb/tb_ispy_net.cpp',
                    'tb/ispy_reserved_observer.h', 'tb/ispy_observation.vlt',
                    'tests/fixtures/ispy-reserved-reset/check.cpp',
                    'tests/test_ispy_trace_observer.py'):
            tests.update(('tests.test_ispy_trace_observer',
                          'tests.test_ispy_transport.TestIspyTransport.test_reset_retains_real_boot_pokes_and_observed_memory'))
        if path in ('tb/ispy_ram_observer.h', 'tb/ispy_observation.vlt',
                    'tb/tb_ispy.cpp', 'tb/tb_ispy2.cpp', 'tb/tb_ispy_net.cpp') or \
                path.startswith(('tests/fixtures/ispy-ram-observer/',
                                 'tests/fixtures/ispy-ram-boot/')):
            tests.add('tests.test_ispy_ram_observer')
        if path in ('tb/observation_pair.v', 'tb/tb_observation_pair.cpp',
                    'tests/observation_programs.py', 'tools/cpu_boot.py',
                    'tb/cpu_boot.v', 'tb/sim_rom.v',
                    'rtl/t425/core/t425_core.v', 'rtl/t425/wrappers/t425_top.v',
                    'tests/test_fp_preemption_rtl.py', 'tests/test_fpu_stack_rtl.py'):
            tests.add('tests.test_observation_equivalence')
        if path in ('scripts/configure_hindsight.py', 'scripts/setup_occam.py'):
            tests.add('tests.test_maintenance_setup')
        if path == 'scripts/measure_observation.py':
            tests.add('tests.test_measure_observation')
        if path in ('scripts/run_sim.py', 'scripts/run_link.py', 'tests/test_sim_t425.py'):
            tests.update(('tests.test_cpu_boot_runner', 'tests.test_cpu_boot_controls'))
        if path in ('tb/tb_t425.cpp', 'tb/cpu_trace.h', 'scripts/run_sim.py',
                    'scripts/run_link.py', 'tools/cpu_boot.py'):
            tests.update(FP_BOOT_TESTS)
        if path in ('tests/test_fpu_stack_rtl.py', 'tests/fp_boot_artifacts.py'):
            tests.update(FP_SHARED_BOOT_TESTS)
            tests.update(('tests.test_fp_activation_rtl', 'tests.test_fpu_observation',
                          'tests.test_fp_boot_harness'))
        if path in ('tb/fp_observer.h', 'tb/tb_fp_observer.cpp'):
            tests.add('tests.test_fpu_observation')
            if path == 'tb/fp_observer.h':
                tests.update(FP_BOOT_TESTS)
        if path in ('tests/protocol_rom.py', 'tb/core_link_commands_dut.v',
                    'tb/tb_core_link_commands.cpp', 'tb/postnormsn_stall_dut.v',
                    'tb/tb_postnormsn_stall.cpp'):
            tests.update(('tests.test_core_link_commands', 'tests.test_postnormsn_edges'))
        if path in ('tb/fp_parallel_boot.vh', 'tests/fp_sv_boot.py'):
            tests.update(FP_SV_BOOT_TESTS)
        if path == 'tools/cpu_boot.py':
            tests.update(CONTROL_BOOT_TESTS)
            tests.add('tests.test_scheduler_boot_image')
        if path == 'tb/tb_t425.cpp':
            tests.update(('tests.test_event_pins', 'tests.test_cpu_boot_runner'))
        if path == 'tests/control_boot_setup.py':
            tests.update(('tests.test_control_records', 'tests.test_branch_timing'))
        if path == 'tests/core_edge_utils.py':
            tests.update(CORE_EDGE_TESTS)
            tests.update(('tests.test_t805_fpu_rtl', 'tests.test_fp_boot_harness'))
            tests.add('tests.test_cpu_boot_image')
        if path in ('tb/scheduler_boot.h', 'tb/scheduler_image.h'):
            tests.update(CONTROL_BOOT_TESTS[:6])
            tests.update(('tests.test_scheduler_boot_image', 'tests.test_transport_fairness',
                          'tests.test_move2d_word'))
        if path in ('tb/cpu_setup_rom.vh', 'tb/sim_rom.v'):
            tests.update(('tests.test_timer_resume', 'tests.test_scheduler_resume_timing',
                          'tests.test_rom_entry_bytes', 'tests.test_bootfromrom'))
        if path in ('tb/parallel_boot.h', 'tb/cpu_trace.h'):
            tests.update(CONTROL_BOOT_TESTS)
            tests.update(('tests.test_cpu_boot_image', 'tests.test_mul_core',
                          'tests.test_div_core_algorithms', 'tests.test_instruction_timing',
                          'tests.test_longshift_algorithms', 'tests.test_norm_core', 'tests.test_shift_core',
                          'tests.test_bitcnt_core', 'tests.test_crc_core',
                          'tests.test_control_records', 'tests.test_branch_timing',
                          'tests.test_move_words', 'tests.test_move2d_word',
                          'tests.test_transport_fairness'))
            if path == 'tb/cpu_trace.h':
                tests.update(('tests.test_rom_boot', 'tests.test_link_boot_harness'))
            reasons.append(f'{path}: shared parallel boot/trace arithmetic consumers')
        elif path in ('tools/cpu_boot.py', 'scripts/run_rom.py', 'scripts/run_link.py', 'tb/cpu_boot.v',
                    'tb/sim_rom.v', 'tb/tb_sim_rom.sv', 'tb/tb_rom_boot.cpp', 'tb/tb_cpu_boot.cpp',
                    'tb/cpu_trace.h'):
            tests.update(('tests.test_cpu_boot_image', 'tests.test_rom_boot',
                          'tests.test_link_boot_harness'))
            tests.update(('tests.test_control_records', 'tests.test_branch_timing',
                          'tests.test_cpu_boot_controls', 'tests.test_event_alt',
                          'tests.test_engine_wake_pc', 'tests.test_analyse_bootstrap'))
            reasons.append(f'{path}: ROM/link startup, memory and full trace checks')
        elif path in FPU_SOURCES:
            tests.update(FPU_SOURCES[path])
            tests.update(FPU_INTEGRATION)
            reasons.append(f'{path}: FP unit checks plus enabled-core execution and overlap')
        elif path in MEMORY_FULL_FIXTURES:
            tests.add(MEMORY_FULL_FIXTURES[path])
            reasons.append(f'{path}: preserve full edited memory assertions')
        elif path in MEMORY_OPTIONAL_FILES or path in MEMORY_SHORT_FIXTURES:
            tests.update(MEMORY_FOCUSED)
            reasons.append(f'{path}: short optional-memory pin and startup witnesses')
        elif path == 'rtl/t425/core/t425_core.v':
            tests.update(('tests.test_memory_startup_hold',
                          'tests.test_analyse_startup_slice'))
            tests.update(FPU_INTEGRATION)
            tests.add('tests.test_fp_preemption_rtl')
            broad = True
            reasons.append(f'{path}: shared core trace coverage plus startup hold')
        elif path in ('rtl/t425/memory/mem_tdp_byte.v', 'rtl/t425/memory/mem_core.v', 'rtl/t425/wrappers/t425_top.v'):
            tests.update(MEMORY_FOCUSED)
            tests.update(FPU_INTEGRATION)
            tests.add('tests.test_memory_geometry')
            tests.add('tests.test_mem_core_protocol')
            broad = True
            reasons.append(f'{path}: shared trace, geometry and attached-memory coverage')
        elif block in BLOCKS:
            selected, cases = BLOCKS[block]
            tests.update(selected)
            programs.update(cases)
            reasons.append(f'{path}: instruction block checks')
        elif path == 'rtl/t425/t425_algorithms.vh':
            for selected, cases in BLOCKS.values():
                tests.update(selected)
                programs.update(cases)
            reasons.append(f'{path}: all selectable instruction blocks')
        elif path in ('rtl/t425/memory/mem_tdp_byte.v', 'rtl/t425/memory/mem_core.v', 'rtl/t425/wrappers/t425_top.v'):
            tests.add('tests.test_memory_geometry')
            tests.add('tests.test_mem_core_protocol')
            broad = True
            reasons.append(f'{path}: RAM geometry and shared trace coverage')
        elif path == 'tb/tb_memory_geometry_top.sv' or path == 'tb/tb_memory_geometry.sv':
            tests.add('tests.test_memory_geometry')
        elif path == 'scripts/check_fpga.py':
            tests.add('tests.test_memory_geometry.FpgaDepthArguments')
        elif (path in ('.github/workflows/ci.yml', '.github/workflows/harness-performance.yml',
                       '.github/workflows/toolchain-cache.yml', 'scripts/setup_hdl_tools.py',
                       'tests/test_setup_hdl_tools.py')
              or path.startswith('.github/actions/setup-hdl-tools/')):
            tests.update(('tests.test_quick_checks', 'tests.test_quick_ci',
                          'tests.test_memory_geometry', 'tests.test_setup_hdl_tools'))
            reasons.append('CI environment change: verify selection and RAM tool prerequisites')
        elif path in ('scripts/batch_args.py', 'tb/batch_args.h'):
            tests.update(('tests.test_mul_core', 'tests.test_div_core_algorithms',
                          'tests.test_longshift_algorithms', 'tests.test_norm_core',
                          'tests.test_bitcnt_core'))
            reasons.append(f'{path}: shared batch argument encoding and native readers')
        elif path in ('scripts/verilator_cache.py', 'tests/test_verilator_cache.py'):
            tests.update(('tests.test_verilator_cache', 'tests.test_instruction_timing',
                          'tests.test_norm_core', 'tests.test_fp_overlap',
                          'tests.test_mem_t425_refresh', 'tests.test_generated_source_cache',
                          'tests.test_engine_wake_pc', 'tests.test_current_word_coherence',
                          'tests.test_fp_activation_rtl', 'tests.test_control_build_cache',
                          'tests.test_control_bundle_integration', 'tests.test_control_records',
                          'tests.test_branch_timing', 'tests.test_debug_break_rtl'))
            reasons.append(f'{path}: build provenance, default sharing and cached RTL execution')
        elif path in ('scripts/move_build_cache.py', 'tests/test_move_build_cache.py'):
            tests.update(('tests.test_move_build_cache', 'tests.test_move_words'))
            reasons.append(f'{path}: complete MOVE bundle and native runtime assertions')
        elif path in ('scripts/control_build_cache.py', 'tests/test_control_build_cache.py'):
            tests.update(('tests.test_control_build_cache', 'tests.test_control_bundle_integration',
                          'tests.test_control_records', 'tests.test_branch_timing',
                          'tests.test_debug_break_rtl'))
            reasons.append(f'{path}: complete control bundles and native driver execution')
        elif path in ('scripts/run_quick_checks.py', 'scripts/quick_profile.py', 'tests/test_quick_checks.py'):
            tests.add('tests.test_quick_checks')
        elif path in ('scripts/quick_ci.py', 'tests/test_quick_ci.py'):
            tests.add('tests.test_quick_ci')
        elif path in ('scripts/run_sim.py', 'scripts/run_tvs1.py', 'scripts/run_release_qualification.py', 'scripts/rtl_sources.py'):
            tests.update(RUNNER_TESTS)
        elif path in ('tb/verilatorlink.c', 'tb/ispy_read_protocol.h'):
            tests.update(TRANSPORT_TESTS)
        elif path.startswith('tests/fixtures/ispy-routing/'):
            tests.add('tests.test_ispy_topologies.TestIspyLinkRouting')
            reasons.append(f'{path}: routing fixture coverage without network discovery')
        elif path.startswith('tests/fixtures/fp-convert/'):
            tests.add('tests.test_fp_convert')
        elif path.startswith('tests/fixtures/ispy-pacing/'):
            tests.add('tests.test_ispy_pacing.TestIspyPacing.test_age_reset_backpressure_and_zero_delay')
        elif path == 'tests/test_sim_stub.py':
            # The retired demonstration test has no importable module. Its
            # runner/comparator contracts live in the genuine CPU checks.
            tests.update(RUNNER_TESTS)
            tests.update(('tests.test_arithmetic_cli', 'tests.test_fpu_observation'))
            reasons.append(f'{path}: retired demo; validate retained runner contracts')
        elif path == 'tests/test_occam_btl.py':
            # The optional D7205A end-to-end suite is a release gate. Exercise
            # its shared boot harness and final-memory dump without selecting
            # tests that necessarily skip on ordinary PR runners.
            tests.add('tests.test_boot_serial')
            reasons.append(f'{path}: shared boot/dump witness; full Occam suite remains a release gate')
        elif path.startswith('tests/') and name.startswith('test_') and name.endswith('.py'):
            # Full network discovery is a release gate even when its test changes.
            if 'ispy' in name or name == 'test_verilatorlink_read_timeout.py':
                tests.update(TRANSPORT_TESTS)
                broad = True
                reasons.append(f'{path}: full ISPY topology qualification remains a release gate')
            else:
                tests.add(path[:-3].replace('/', '.'))
        elif path.startswith('tests/channels/soc2_boot/'):
            tests.add('tests.test_soc2_boot')
            reasons.append(f'{path}: paired cross-core bootstrap fixture')
        elif path.startswith('tests/channels/soc2_exchange/'):
            tests.add('tests.test_soc2')
            reasons.append(f'{path}: paired cross-core exchange fixture')
        elif path.startswith(('tests/asm/', 'tests/sched/', 'tests/timer/', 'tests/channels/')):
            if len(Path(path).parts) != 3:
                broad = True
                reasons.append(f'{path}: unclassified nested fixture; broaden trace corpus')
            elif (ROOT / path).is_file():
                programs.add(path.removeprefix('tests/'))
            else:
                broad = True
                reasons.append(f'{path}: removed trace program; broaden remaining corpus')
        elif path.startswith(('rtl/', 'tb/', 'tools/')):
            broad = True
            reasons.append(f'{path}: shared or unclassified implementation; broaden trace corpus')
    if broad:
        programs.update(str(p.relative_to(ROOT / 'tests'))
                        for group in ('asm', 'sched', 'timer', 'channels')
                        for p in (ROOT / 'tests' / group).glob('*.asm'))
    # Keep optional T800 programs together so the incremental build changes
    # configuration once instead of repeatedly rebuilding the same directory.
    def sort_key(name):
        source = (ROOT / 'tests' / name).read_text()
        marker = corpus.T800_RE.search(source)
        return bool(marker and marker.group(1) != '0'), name
    tests = {name for name in tests if not any(name != other and name.startswith(other + '.') for other in tests)}
    return dict(tests=sorted(tests), programs=sorted(programs, key=sort_key),
                broad_trace=broad, reasons=reasons)


class QuickCorpus(corpus.TestT425Golden):
    @classmethod
    def setUpClass(cls):
        # A child run_sim miss becomes an assertion in corpus.check. Resolve
        # every selected variant here so routing sees the original CacheMiss.
        if verilator_cache.is_cache_only():
            from scripts import run_sim
            variants = set()
            for name in CASES:
                marker = corpus.T800_RE.search((ROOT / 'tests' / name).read_text())
                top = 'cpu_link_boot' if corpus.uses_link_boot(ROOT / 'tests' / name) else 't425_top'
                variants.add((top, bool(marker and marker.group(1) != '0')))
            for top, enabled in sorted(variants):
                run_sim.build(top, genvars=['-GINCLUDE_T800_OPS=1'] if enabled else [])

    def test_corpus(self):
        for name in CASES:
            with self.subTest(assembly=name):
                self.check(str(ROOT / 'tests' / name))


@contextmanager
def cache_only(enabled):
    previous = os.environ.get(verilator_cache.CACHE_ONLY_ENV)
    if enabled:
        os.environ[verilator_cache.CACHE_ONLY_ENV] = '1'
    try:
        yield
    finally:
        if previous is None:
            os.environ.pop(verilator_cache.CACHE_ONLY_ENV, None)
        else:
            os.environ[verilator_cache.CACHE_ONLY_ENV] = previous


def is_run_sim_command(command, cwd=None):
    """Recognise only this interpreter invoking trusted repository CLI scripts."""
    if not isinstance(command, (list, tuple)) or len(command) < 2:
        return False
    try:
        interpreter, script = map(os.fsdecode, command[:2])
        interpreter = shutil.which(interpreter) or interpreter
        directory = Path(cwd) if cwd is not None else Path.cwd()
        script = Path(script)
        return (Path(interpreter).resolve() == Path(sys.executable).resolve() and
                (script if script.is_absolute() else directory / script).resolve() in
                {verilator_cache.ROOT / 'scripts/run_sim.py',
                 verilator_cache.ROOT / 'scripts/run_rom.py',
                 verilator_cache.ROOT / 'scripts/run_link.py'})
    except (TypeError, ValueError, OSError):
        return False


def reported_cache_miss(result, merged_stderr=False):
    """Require the reserved exit status and one complete, valid stderr record."""
    if result.returncode != 75:
        return None
    from scripts.run_sim import CACHE_MISS_PREFIX
    output = result.stdout if merged_stderr else result.stderr
    if isinstance(output, bytes):
        output = output.decode('utf-8', errors='replace')
    if not isinstance(output, str):
        return None
    records = [line[len(CACHE_MISS_PREFIX):] for line in output.splitlines()
               if line.startswith(CACHE_MISS_PREFIX)]
    if len(records) != 1:
        return None
    try:
        record = json.loads(records[0])
        if not isinstance(record, dict) or set(record) != {'key', 'root'}:
            return None
        if not isinstance(record['key'], str) or not re.fullmatch('[0-9a-f]{64}', record['key']):
            return None
        root = Path(record['root'])
        if not root.is_absolute() or root.resolve() != verilator_cache.ROOT.resolve():
            return None
    except (ValueError, TypeError, OSError):
        return None
    return verilator_cache.CacheMiss(record['key'], root)


@contextmanager
def child_cache_misses(enabled):
    """Restore typed misses before subprocess callers convert them to failures.

    Stream configuration and child commands are unchanged. Calls that do not
    capture stderr (or merge it into captured stdout) cannot request deferral.
    """
    if not enabled:
        yield
        return
    original = subprocess.run

    def run(*args, **kwargs):
        command = args[0] if args else kwargs.get('args', [])
        if not is_run_sim_command(command, kwargs.get('cwd')):
            return original(*args, **kwargs)
        try:
            result = original(*args, **kwargs)
        except subprocess.CalledProcessError as error:
            missing = reported_cache_miss(error, kwargs.get('stderr') == subprocess.STDOUT)
            if missing is not None:
                raise missing from None
            raise
        missing = reported_cache_miss(result, kwargs.get('stderr') == subprocess.STDOUT)
        if missing is not None:
            raise missing
        return result

    subprocess.run = run
    try:
        yield
    finally:
        subprocess.run = original


class DeferredResult(unittest.TextTestResult):
    """Keep cache deferral distinct from a semantic failure, including subtests."""
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.cache_misses = []

    def addError(self, test, error):
        if issubclass(error[0], verilator_cache.CacheMiss):
            miss = error[1]
            self.cache_misses.append(dict(key=miss.key, root=miss.root, test=str(test)))
            self.errors.append((test, str(miss)))
            self.stream.writeln('DEFERRED: ' + str(miss))
            self.stop()
        else:
            super().addError(test, error)

    def addSubTest(self, test, subtest, error):
        if error and issubclass(error[0], verilator_cache.CacheMiss):
            self.addError(subtest, error)
        else:
            super().addSubTest(test, subtest, error)

    def deferred(self):
        return bool(self.cache_misses and not self.failures and not self.skipped and
                    not self.unexpectedSuccesses and
                    len(self.errors) == len(self.cache_misses))


def main():
    global CASES
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base', help='PR base SHA or push previous SHA; missing base broadens coverage')
    parser.add_argument('--require-base', action='store_true', help='Fail unless the explicit base resolves to a commit')
    parser.add_argument('--profile', action='store_true', help='Stream subprocess and cache-request timing diagnostics')
    parser.add_argument('--defer-cold', action='store_true', help='Run validated hits only; return 75 for an explicit cold-cache deferral')
    parser.add_argument('--selection', type=Path, help='Require the same saved head/base/workload before executing')
    parser.add_argument('--smoke-only', action='store_true', help='Explicit minimal local execution probe')
    parser.add_argument('--output-dir', type=Path, default=ROOT / 'sim/build/quick-check')
    args = parser.parse_args()
    if args.require_base:
        if args.smoke_only:
            parser.error('--require-base cannot be combined with --smoke-only')
        try:
            args.base = require_base(args.base)
        except ValueError as error:
            parser.error(str(error))
    for tool in ('verilator', 'gcc', 'g++'):
        if shutil.which(tool) is None:
            raise SystemExit(f'Quick checks require {tool}; skipped checks cannot pass CI')
    paths = [] if args.smoke_only else changed_paths(args.base)
    plan = plan_changes(paths)
    if args.require_base and paths is None:
        parser.error('Cannot compare the required base with HEAD')
    CASES = plan['programs']
    print(json.dumps(plan, indent=2), flush=True)
    saved = json.loads(args.selection.read_text()) if args.selection else None
    selection = write_selection(args.output_dir, plan, args.base)
    if args.selection:
        for key in ('head', 'base', 'selection_sha256', 'tests', 'programs', 'broad_trace'):
            if saved[key] != selection[key]:
                parser.error('Saved selection differs: ' + key)
    start = time.monotonic()
    if args.profile:
        from scripts.quick_profile import record
        profiling = record(args.output_dir / 'profile.jsonl')
    else:
        profiling = nullcontext()
    with profiling, cache_only(args.defer_cold), child_cache_misses(args.defer_cold):
        loader = unittest.defaultTestLoader
        suite = loader.loadTestsFromNames(plan['tests'])
        suite.addTests(loader.loadTestsFromTestCase(QuickCorpus))
        runner_args = dict(verbosity=2)
        if args.defer_cold:
            runner_args.update(resultclass=DeferredResult, failfast=True)
        result = unittest.TextTestRunner(**runner_args).run(suite)
    deferred = args.defer_cold and result.deferred()
    plan.update(seconds=round(time.monotonic() - start, 3), tests_run=result.testsRun,
                passed=result.wasSuccessful() and not result.skipped, base=args.base,
                head=selection['head'], selection_sha256=selection['selection_sha256'],
                deferred=deferred, cache_misses=result.cache_misses if args.defer_cold else [],
                failures=len(result.failures), errors=len(result.errors), skipped=len(result.skipped))
    plan['unexpected_successes'] = len(result.unexpectedSuccesses)
    (args.output_dir / 'results.json').write_text(json.dumps(plan, indent=2) + '\n')
    (args.output_dir / 'results.md').write_text(
        '# Targeted CI checks\n\n'
        f"Passed: {plan['passed']}. Trace programs: {len(CASES)}. Broad fallback: {plan['broad_trace']}.\n\n"
        f"Deferred to cold validation: {deferred}.\n\n"
        f"Focused suites: {', '.join(plan['tests']) or 'none'}.\n\n"
        f"Elapsed check time: {plan['seconds']} s.\n")
    return 75 if deferred else int(not plan['passed'])


if __name__ == '__main__':
    sys.exit(main())
