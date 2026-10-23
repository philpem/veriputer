"""Explicit HDL inventories shared by runners, evidence and regression builds."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GROUPS = {
    'fpu': ('t805_fp_stack', 't805_fp_arith', 't805_fp_convert', 't805_fp_special'),
    'core': ('t425_core', 'core_regs'),
    'arithmetic': ('t425_mul', 't425_div', 't425_shift', 't425_longshift',
                   't425_norm', 't425_bitcnt', 't425_crc'),
    'memory': ('mem_arb', 'mem_bram', 'mem_tdp_byte', 'mem_core', 'mem_ext', 'mem_t425bus',
               'mem_t425_bridge', 't425_memory'),
    'links': ('link_boot', 'link_port', 'link_engine', 'link_serial'),
    'wrappers': ('t425_top', 't425_hw', 't425_memory_top'),
    'adapters': ('c011_mode1', 'c011_mode2', 'c011_serial', 'c012', 'c012_parallel'),
    'simulation': ('soc2', 'ispy2', 'ispy_net'),
}
PATHS = {name + '.v': ('rtl/t805/fpu' if group == 'fpu' else
                      'rtl/' + group if group in ('adapters', 'simulation')
                       else 'rtl/t425/' + group) + '/' + name + '.v'
         for group, names in GROUPS.items() for name in names}
HEADERS = ('rtl/t425/t425_algorithms.vh', 'rtl/t425/t425_memory_presets.vh',
           'rtl/t425/t425_device_ids.vh')
CORE = (*GROUPS['arithmetic'], *GROUPS['fpu'], *GROUPS['core'], 'mem_arb', 'mem_bram',
        'mem_tdp_byte', 'mem_core', 'mem_ext', *GROUPS['links'], 't425_top')
ALIASES = {'ispy': 't425_top', 'boot': 't425_top', 'timer': 't425_top',
           'boot_serial': 't425_top', 'soc2_boot': 'soc2'}


def source_path(name, root=ROOT):
    """Resolve a module basename without relying on the caller's directory."""
    return Path(root) / PATHS[name]


def all_sources(root=ROOT, headers=False):
    """Return the complete current HDL source inventory."""
    paths = [Path(root) / path for path in PATHS.values()]
    if headers:
        paths.extend(Path(root) / path for path in HEADERS)
    return sorted(paths)


def sources_for(top, root=ROOT):
    """Return the exact processor inventory for a runner or hardware top."""
    if top in ('rom_boot', 'cpu_link_boot'):
        return sources_for('t425_top', root) + [
            Path(root) / 'tb/sim_rom.v', Path(root) / 'tb/cpu_boot.v']
    top = ALIASES.get(top, top)
    if top == 't425_top':
        names = CORE
    elif top == 't425_hw':
        names = (*CORE, top)
    elif top == 't425_memory_top':
        names = (*CORE, 'mem_t425bus', 'mem_t425_bridge', 't425_memory', top)
    elif top in ('soc2', 'ispy2', 'ispy_net'):
        names = (*CORE, top)
    elif top == 'mem_core':
        names = ('mem_tdp_byte', 'mem_core')
    elif top == 't425_memory':
        names = ('mem_t425bus', 'mem_t425_bridge', top)
    elif top in ('c011_serial', 'c012'):
        names = ('link_serial', 'c011_mode1', 'c011_mode2', 'c011_serial')
        if top == 'c012':
            names = (*names, top)
    elif top == 'c012_parallel':
        names = ('c011_mode2', top)
    elif top == 't425_core':
        names = (*GROUPS['arithmetic'], *GROUPS['fpu'], *GROUPS['core'])
    elif top == 'link_engine':
        names = ('link_boot', 'link_port', top)
    elif top in (*GROUPS['arithmetic'], *GROUPS['fpu'], 'core_regs', 'mem_arb', 'mem_bram', 'mem_tdp_byte',
                 'mem_core', 'mem_ext', 'mem_t425bus', 'mem_t425_bridge',
                 'link_boot', 'link_port', 'link_serial', 'c011_mode1',
                 'c011_mode2'):
        names = (top,)
    else:
        raise ValueError(f'unknown HDL top: {top}')
    return [source_path(name + '.v', root) for name in names]
