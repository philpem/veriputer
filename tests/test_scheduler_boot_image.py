"""Keep dynamic C++ fixture boot streams consistent with the Python builder."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from cpu_boot import build_link_image

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which('g++'), 'C++ compiler required')
class TestSchedulerBootImage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory(prefix='scheduler-image-')
        cls.addClassCleanup(cls.temporary.cleanup)
        directory = Path(cls.temporary.name)
        source = directory / 'image.cpp'
        source.write_text('''#include "scheduler_image.h"
int main(int argc, char **argv) {
    if (argc != 2) return 3;
    const size_t length = std::strtoul(argv[1], nullptr, 0);
    scheduler_fixture::Bytes payload(length);
    for (size_t i = 0; i < length; ++i) payload[i] = (i * 31 + 7) & 255;
    try {
        const auto stream = scheduler_fixture::link_stream(payload);
        return std::fwrite(stream.data(), 1, stream.size(), stdout) == stream.size() ? 0 : 4;
    } catch (const std::runtime_error &) { return 2; }
}
''')
        cls.executable = directory / 'image'
        result = subprocess.run(['g++', '-std=c++17', '-I' + str(ROOT / 'tb'),
                                 str(source), '-o', str(cls.executable)],
                                capture_output=True, text=True)
        if result.returncode:
            raise RuntimeError('scheduler image builder compile failed:\n' + result.stderr)

    def test_protocol_matches_canonical_builder_at_transfer_boundaries(self):
        for length in (1, 2, 15, 16, 255, 256, 257, 3728):
            with self.subTest(length=length):
                payload = bytes((i * 31 + 7) & 255 for i in range(length))
                result = subprocess.run([str(self.executable), str(length)],
                                        capture_output=True, check=True)
                self.assertEqual(result.stdout, build_link_image(payload).stream)

    def test_out_of_range_images_are_rejected(self):
        for length in (0, 3729):
            with self.subTest(length=length):
                result = subprocess.run([str(self.executable), str(length)],
                                        capture_output=True)
                self.assertEqual(result.returncode, 2)
                self.assertEqual(result.stdout, b'')
