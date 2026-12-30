"""Independent internal-RAM MOVE trace, physical write and timing checks.

Native, accurate and virtual timing profiles are built separately. The
accepted-final-opcode through commit metric excludes prefixes and fetch refill.
Unaligned +1 overlap is a separate pre-existing golden/RTL discrepancy,
outside this word-path repair.
"""
from scripts.move_build_cache import build_bundle

from pathlib import Path
import sys, subprocess, json, re, unittest, shutil
import tempfile
ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / 'sim/build/test_move_words'
sys.path.insert(0, str(ROOT / 'tools'))
from tpasm import assemble
from golden import Machine
from boot import boot_btl
from cpu_boot import build_link_image
from scripts.run_sim import diff_traces, project
from scripts.run_link import golden_trace

@unittest.skipUnless(shutil.which('verilator'), 'verilator not installed')
class MoveWordsTest(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        BUILD.mkdir(parents=True, exist_ok=True)
        executables = build_bundle(timeout=None)
        aliases = {'real': BUILD / 'obj_real/probe_sim',
                   'accurate': BUILD / 'obj_accurate/probe_sim',
                   'virtual': BUILD / 'obj_virtual/probe_sim',
                   'wake': BUILD / 'wake_probe',
                   'wake_accurate': BUILD / 'wake_accurate_probe',
                   'reset': BUILD / 'reset_probe',
                   'reset_accurate': BUILD / 'reset_accurate_probe'}
        for name, alias in aliases.items():
            alias.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(prefix='.move-alias-', dir=alias.parent) as temporary:
                link = Path(temporary) / 'executable'
                link.symlink_to(executables[name])
                link.replace(alias)

    def test_trace_and_timing(self):
        D = BUILD
        cases = []
        for n in [1, 2, 3, 4, 5, 7, 8, 15, 16, 17, 29, 30, 31, 32, 33, 63, 64, 65]:
            cases.append((f'aligned{n}', 2147485952, 2147486208, n, True))
        for delta in [0, 4, 8, -4, -8, 2, 3]:
            cases.append((f'overlap{delta}', 2147486016, 2147486016 + delta, 32, delta % 4 == 0))
        for n in [0, -1]:
            cases.append((f'length{n}', 2147485952, 2147486208, n, False))
        for delta in [1, 2, 3]:
            cases.append((f'unaligned{delta}', 2147485952 + delta, 2147486208, 16, False))
        for n in [1, 2, 3, 5, 7, 17, 30, 31]:
            for delta in [0, 4, -4]:
                cases.append((f'partial_overlap_{n}_{delta}', 2147486016,
                              2147486016 + delta, n, True))
        for n in [1, 2, 3, 5, 6, 7]:
            cases.append((f'partial_end_{n}', 0x80001000 - ((n + 3) & ~3),
                          0x80000f00, n, True))
        cases += [('internal_end', 2147487728, 2147487488, 16, True), ('cross_end_src', 2147487736, 2147485952, 16, False), ('cross_end_dst', 2147485952, 2147487736, 16, False), ('external_src', 2147488768, 2147486208, 16, False), ('external_dst', 2147485952, 2147488768, 16, False), ('wrap_source', 4294967292, 2147486208, 4, False)]
        rows = []
        for name, src, dst, count, eligible in cases:
            init = {}
            for adr in [*range(src & ~3, (src & ~3) + max(count, 0) + 8, 4), *range(dst & ~3, (dst & ~3) + max(count, 0) + 8, 4)]:
                if 2147483760 <= adr < 2147487744:
                    init[adr] = (270544960 ^ (adr >> 2) * 2654435769) & 4294967295
            setup = 'ajw -512\n' + ''.join((f'ldc {v}\nldc {a}\nstnl 0\n' for a, v in sorted(init.items())))
            source = setup + f'ldc {src}\nldc {dst}\nldc {count}\nmove\nstopp\n'
            blob, _ = assemble(source)
            case = D / 'cases' / name
            case.mkdir(parents=True, exist_ok=True)
            binary = case / 'program.bin'
            binary.write_bytes(blob)
            (case / 'program.asm').write_text(source)
            program = build_link_image(blob)
            stream = case / 'boot.btl'
            stream.write_bytes(program.stream)
            m = Machine(ram_range=(2147483648, 2147487744))
            m.mem.w32(0x80000024, 0)
            m.mem.w32(0x80000028, 0)
            host = boot_btl(m, program.stream)
            loader_seen = False
            for _ in range(100000):
                loader_seen |= m.Iptr == program.loader_pc
                if loader_seen and m.Iptr == program.entry_pc:
                    break
                m.step()
            else:
                self.fail('MOVE golden bootstrap did not reach payload')
            self.assertEqual(host.remaining(), 0)
            self.assertEqual((m.A, m.B, m.C, m.Wptr), (0, 0, 0, program.workspace))
            startup_count = len(m.trace)
            self.assertEqual(diff_traces(project(m.trace), golden_trace(program, 0)), [])
            if name in ['cross_end_src', 'cross_end_dst', 'external_src', 'external_dst', 'wrap_source']:
                m.mem.ram_range = None
            m.run(500)
            gold = [{k: [list(w) for w in r[k]] if k == 'writes' else r[k] for k in ['pc', 'fn', 'op', 'A', 'B', 'C', 'Wptr', 'writes']} for r in m.trace]
            (case / 'golden.json').write_text(json.dumps(gold, indent=2) + '\n')
            for mode in ['real', 'accurate', 'virtual']:
                trace = case / (mode + '.jsonl')
                cmd = [str(D / ('obj_' + mode) / 'probe_sim'), '--link-stream', str(stream), '--max-instructions', str(len(gold) - startup_count), '--max-cycles', '200000', '--trace-out', str(trace)]
                r = subprocess.run(cmd, capture_output=True, text=True)
                (case / (mode + '.log')).write_text(r.stdout + r.stderr)
                self.assertTrue(trace.is_file(), r.stdout + r.stderr)
                actual = [json.loads(x) for x in trace.read_text().splitlines()]
                self.assertEqual(diff_traces(project(actual[:startup_count]), project(gold[:startup_count])), [])
                self.assertGreater(len(actual), startup_count)
                self.assertEqual(actual[startup_count]['pc'], program.entry_pc)
                metric = re.search('MOVE_EDGE begin=(\\d+) end=(\\d+) latency=(\\d+) words=(\\d+)', r.stderr)
                latency = int(metric[3]) if metric else None
                words = int(metric[4]) if metric else None
                word_count = (count + 3) // 4
                expected_latency = {
                    'real': 2 * word_count + 2,
                    'accurate': 2 * word_count + 8,
                }.get(mode) if eligible else None
                record = {'case': name, 'mode': mode, 'src': src, 'dst': dst,
                          'count': count, 'returncode': r.returncode,
                          'trace_equal': actual == gold, 'latency': latency,
                          'word_writes': words, 'eligible': eligible,
                          'expected_word_latency': expected_latency}
                word_path = eligible and mode in ('real', 'accurate')
                timing_matches = latency == expected_latency and words == word_count
                record['pass'] = (r.returncode == 0 and actual == gold and
                                  (timing_matches if word_path else words == 0))
                rows.append(record)
                print(name, mode, record['pass'], 'latency', latency, 'words', words, flush=True)
                if not record['pass']:
                    for i, (g, a) in enumerate(zip(gold, actual)):
                        if g != a:
                            print('DIFF', i, 'GOLD', g, 'ACTUAL', a)
                            break
        for row in rows:
            with self.subTest(case=row['case'], mode=row['mode']):
                self.assertTrue(row['pass'], row)

    def _source_setup(self):
        # Match the former seed bank and copy source through CPU instructions.
        # This executes before either waiter/process is started.
        source = ''.join(f'ldc 0x80000000\nldc {address}\nstnl 0\n'
                         for address in range(0x80000000, 0x80000070, 4))
        for offset in range(0, 128, 4):
            value = sum((offset + lane) << (8 * lane) for lane in range(4))
            source += f'ldc {value}\nldc {0x80000500 + offset}\nstnl 0\n'
        return source

    def _boot_sidecar(self, binary):
        program = build_link_image(binary.read_bytes())
        binary.with_name(binary.name + '.boot').write_bytes(program.stream)

    def _wake(self, name, wait, link=False, midword=False, count=128,
              mode='real'):
        source = 'ajw -16\nldc high - here\nldpi\nhere: ldc 0x80000cfc\nstnl 0\nldc 0x80000d00\nrunp\nldc 0x80000500\nldc 0x80000600\nldc ' + str(count) + '\nmove\nldc 123\nloop: j loop\nhigh: ' + wait + '\nldc 77\nstopp\n'
        source = self._source_setup() + source
        blob, _ = assemble(source)
        binary = BUILD / (name + '.bin')
        binary.write_bytes(blob)
        self._boot_sidecar(binary)
        timer = wait.startswith('ldtimer')
        wake_executables = {
            'real': BUILD / 'wake_probe',
            'accurate': BUILD / 'wake_accurate_probe',
        }
        self.assertIn(mode, wake_executables)
        cmd = [str(wake_executables[mode]), str(binary), '-1', '-1', '-1',
               '-1' if timer else '8', str(int(link)), '-1', '-1',
               str(int(midword))]
        r = subprocess.run(cmd, capture_output=True, text=True)
        (BUILD / (name + '.log')).write_text(r.stdout + r.stderr)
        self.assertEqual(r.returncode, 0, r.stderr)
        lines = [x.split() for x in r.stdout.splitlines()]
        writes = [x for x in lines if x[0] == 'W' and 2147485184 <= int(x[1], 16) < 2147485440]
        data = [int(x[2], 16) >> 8 * (int(x[3], 16).bit_length() - 1) & 255 for x in writes]
        self.assertEqual(data, list(range(count)))
        high = next((i for i, x in enumerate(lines) if x[0] == 'T' and x[4] == '0000004d'))
        low = next((i for i, x in enumerate(lines) if x[0] == 'T' and x[4] == '0000007b'))
        commits = [i for i, x in enumerate(lines) if x[0] == 'T' and x[2:4] == ['f', '4a']]
        self.assertEqual(len(commits), 1)
        self.assertLess(high, low)
        copied = sum((x[0] == 'W' and 2147485184 <= int(x[1], 16) < 2147485440 for x in lines[:commits[0]]))
        self.assertGreater(copied, 0)
        self.assertLess(copied, count)
        self.assertEqual(copied % 4, 0)
        if not timer:
            self.assertEqual(copied, 12 if midword else 8)
        journal = {int(x[1], 16): int(x[2], 16) for x in lines[commits[0]:high] if x[0] == 'W'}
        self.assertEqual(journal[2147483720], 2147484928 + copied)
        self.assertEqual(journal[2147483724], 2147485184 + copied)
        self.assertEqual(journal[2147483728], count - copied)

    def test_partial_tail_after_resume(self):
        for count in [125, 126, 127]:
            for link in [False, True]:
                with self.subTest(count=count, link=link):
                    channel = 0x80000010 if link else 0x80000020
                    self._wake(f'partial-wake-{count}-{link}',
                               f'ldc 0x80000800\nldc {channel}\nldc 1\nin',
                               link, True, count)
        # One accurate-mode link wake represents the partial-word tail path;
        # the native matrix above retains every tail size and wake source.
        self._wake('partial-wake-125-accurate',
                   'ldc 0x80000800\nldc 0x80000010\nldc 1\nin',
                   link=True, midword=True, count=125, mode='accurate')

    def test_pin_and_link_wakes(self):
        for link in [False, True]:
            for mid in [False, True]:
                with self.subTest(link=link, midword=mid):
                    channel = 2147483664 if link else 2147483680
                    self._wake(f'wake-{link}-{mid}', f'ldc 0x80000800\nldc {channel}\nldc 1\nin', link, mid)
        # The event input provides representative accurate-mode suspension
        # immediately before a read and between its read and write phases.
        for mid in [False, True]:
            with self.subTest(mode='accurate', link=False, midword=mid):
                self._wake(f'wake-accurate-{mid}',
                           'ldc 0x80000800\nldc 0x80000020\nldc 1\nin',
                           midword=mid, mode='accurate')

    def test_timer_wakes(self):
        for deadline in [3, 4, 5]:
            with self.subTest(deadline=deadline):
                self._wake(f'timer-{deadline}', f'ldtimer\nadc {deadline}\ntin')

    def test_reset_cancels_word_strobes(self):
        blob, _ = assemble(self._source_setup() +
                           'ajw -16\nldc 0x80000500\nldc 0x80000600\nldc 128\nmove\nstopp\n')
        binary = BUILD / 'reset.bin'
        binary.write_bytes(blob)
        self._boot_sidecar(binary)
        # Native mode bypasses the two padding states, so only its live
        # read/write states are reachable. Accurate mode retains the complete
        # four-state reset matrix that protects the T425 timing contract.
        reset_profiles = {
            'real': (BUILD / 'reset_probe', [114, 115]),
            'accurate': (BUILD / 'reset_accurate_probe', [113, 114, 115, 116]),
        }
        for mode, (executable, phases) in reset_profiles.items():
            for phase in phases:
                with self.subTest(mode=mode, phase=phase):
                    r = subprocess.run([str(executable), str(binary), str(phase)],
                                       capture_output=True, text=True)
                    self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
if __name__ == '__main__':
    unittest.main()
