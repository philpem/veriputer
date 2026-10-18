"""Core command protocol with delayed replies and ready/response memory.

Reference: t414b.occ resetch HandShake (1524-1539), enbc Status reply before
Enable (1617-1629), disc Status reply before selection (1654-1666).
The public programmable engine endpoint delays a legal command completion;
this isolates the CPU API from transport arbitration rather than proving DMA.
An unrelated held output keeps the engine busy without pump progress, a legal
condition that prevents background prefetch from obscuring the command test.
"""
from scripts.rtl_sources import source_path
from scripts.verilator_cache import build_model

import pathlib
import shutil
import subprocess
import tempfile
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
from tests.protocol_rom import prepare, check_startup
from tests.fp_boot_artifacts import run_artifact


@unittest.skipUnless(shutil.which('verilator'), 'Verilator required')
class TestCoreLinkCommands(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.build_dir = tempfile.TemporaryDirectory(prefix='core-link-commands-')
        cls.addClassCleanup(cls.build_dir.cleanup)
        command = ['verilator', '-I' + str(ROOT) + '/rtl/t425', '--cc', '--exe', '--build', '-j', '1',
                   '-Wno-fatal', '--top-module', 'core_link_commands_dut',
                   '--Mdir', cls.build_dir.name,
                   str(ROOT / 'tb/core_link_commands_dut.v'),
                   *[str(source_path(name + ".v", ROOT))
                     for name in ('t425_core', 'core_regs', 't425_div', 't425_mul', 't425_shift', 't425_longshift', 't425_norm', 't425_bitcnt', 't425_crc')],
                   str(ROOT / 'tb/tb_core_link_commands.cpp')]
        cls.exe = build_model(command)

    def run_case(self, mode, reply_delay, memory_delay, link):
        channel = 0x80000010 + 4 * link
        source = 'ajw -8\n'
        if mode.startswith('enbc'):
            source += f'ldc {channel}\nldc 1\nenbc\n'
        elif mode.startswith('disc'):
            source += f'ldc {channel}\nldc 1\nldc 0\ndisc\n'
        elif mode == 'reset':
            source += f'ldc {channel}\nresetch\n'
        else:
            source += f'ldc 0x80001e00\nldc {channel}\nldc 1\nin\n'
        source += 'ldc 0x1357\nstopp\n'
        setup = 'ldc 0xffffffff\nldc 0x80000fe0\nstnl 0\nldc 0x80000001\nldc 0x80000fd4\nstnl 0\n'
        for index in range(8):
            value = 0x80000d01 if index == 4 + link else 0x80000000
            setup += f'ldc {value}\nldc {0x80000000+4*index}\nstnl 0\n'
        directory, entry, expected = prepare(
            self.id() + f'/{mode}-{reply_delay}-{memory_delay}-{link}', source, setup)
        result = run_artifact([str(self.exe), str(directory / 'rom.bin'), mode,
                               str(reply_delay), str(memory_delay), str(4 + link),
                               hex(entry), str(directory / 'trace.jsonl')], directory)
        self.assertEqual(result.returncode, 0, f'{directory}: {result.stdout}{result.stderr}')
        check_startup(self, directory, entry, expected)

    def test_delayed_status_reply_and_enable_chain(self):
        for mode in ('enbc-ready', 'enbc-false', 'disc-ready', 'disc-false'):
            for link in range(4):
                with self.subTest(mode=mode, link=link):
                    self.run_case(mode, 17, 7, link)

    def test_reset_and_perform_wait_for_command_completion(self):
        for mode in ('reset', 'perform'):
            for link in range(4):
                with self.subTest(mode=mode, link=link):
                    self.run_case(mode, 17, 7, link)

    def test_memory_stalls_do_not_repeat_commands(self):
        for mode in ('enbc-false', 'disc-false', 'reset', 'perform'):
            for link in range(4):
                with self.subTest(mode=mode, link=link):
                    self.run_case(mode, 0, 11, link)
