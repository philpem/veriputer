import unittest
from golden import Machine
from tpasm import assemble
from tests.core_edge_utils import BaseCoreRtl, ROOT

class TestRtl(BaseCoreRtl):
    BOOT_LINK = True

    def test_store_on_prefetch_completion(self):
        # Store before adoption, on completion and after completion. A last
        # byte store must not adopt the very successor word it changes.
        for position in (1, 2, 3):
            with self.subTest(store_byte=position):
                for padding in range(8):
                    body = 'adc 0\n' * position + 'stl 0\n'
                    body += 'ldc 0\n' * (3 - position)
                    source = ('ldc successor+0x80000070\ngajw\n'
                              'ldc 0x40f52142\nj target\n' +
                              ('.byte ' + ','.join(['0'] * padding) +
                               '\n' if padding else '') + 'target: ' + body +
                              'successor: ldc 1\nstopp\nldc 0\n')
                    _, labels = assemble(source)
                    if labels['target'] % 4 == 0:
                        break
                records = self.run_source(source, 10)
                self.assertEqual(records[8]['A'], 2)
