"""A field-width identity must not hide nodes or relax exact link checking."""
import unittest
from tests.test_ispy_topologies import parse_map, EXPECTED_FULL

# Observed final output from the controlled ring3 run, retaining identity padding.
OBSERVED = '''   0 T425a- 0 4.7M 0 [   HOST    1:2    2:1    ... ]
   1 T425a-252 2.1M 2 [    ...    2:2    0:1    ... ]
   2 T425a- 0 2.1M 1 [    ...    0:2    1:1    ... ]
'''


class TestIspyMapParser(unittest.TestCase):
    def test_padded_identity_preserves_every_node_and_link(self):
        rows = parse_map(OBSERVED)
        self.assertEqual({node:row['links'] for node,row in rows.items()}, EXPECTED_FULL['ring3'])
        self.assertIn('T425a', rows[0]['part'])
        self.assertIn('T425a', rows[2]['part'])

    def test_partial_maps_and_probe_snapshots_stay_distinct(self):
        rows = parse_map('# '+OBSERVED.splitlines()[0]+'\n'+OBSERVED)
        self.assertEqual({node:row['links'] for node,row in rows.items()}, EXPECTED_FULL['ring3'])
        partial = parse_map(OBSERVED.replace('2:1', '...'))
        self.assertNotEqual({node:row['links'] for node,row in partial.items()}, EXPECTED_FULL['ring3'])


if __name__ == '__main__':
    unittest.main()
