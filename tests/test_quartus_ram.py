"""Validate the optional vendor gate's failure detection without Quartus."""
import unittest
from scripts.check_quartus_ram import validate_summary


def summary(bits="32,768", registers="69", status="Successful - test"):
    return (f"Analysis & Synthesis Status : {status}\n"
            f"Total memory bits : {bits}\nTotal registers : {registers}\n")


class QuartusRamSummary(unittest.TestCase):
    def test_success(self):
        self.assertEqual(validate_summary(summary()),
                         {"Total memory bits": 32768, "Total registers": 69})

    def test_faults(self):
        for text in (summary(bits="0"), summary(bits="16,384"),
                     summary(registers="32,835"), summary(status="Failed"),
                     summary(bits="N/A"), summary().replace("Total registers : 69\n", "")):
            with self.subTest(summary=text), self.assertRaises(ValueError):
                validate_summary(text)
