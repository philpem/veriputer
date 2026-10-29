import unittest
from golden import Machine
from tpasm import assemble
from tests.core_edge_utils import BaseCoreRtl, ROOT

class TestRtl(BaseCoreRtl):

    def test_ram_end_does_not_prefetch_external(self):
        # Both words contain LDC0; LDC0; STOPP. The native ROM backend
        # rejects any speculative read outside ROM, so the final internal
        # word distinguishes an unused external fetch from a demand read.
        for address in (0x80000ff8, 0x80000ffc):
            with self.subTest(address=hex(address)):
                source = f'''ldc 0xf5214040
                    ldc {address}
                    stnl 0
                    ldc {address}
                    gcall
                '''
                records = self.run_source(source, 8)
                self.assertEqual([r['pc'] for r in records[-3:]],
                                 [address, address + 1, address + 2])
                self.assertEqual(records[-1]['op'], 0x15)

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
