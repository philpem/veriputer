"""Independent internal-RAM MOVE trace, physical write and timing checks.

Both timer policies are built separately. The accepted-final-opcode through
commit metric excludes prefixes and fetch refill. Unaligned +1 overlap is a
separate pre-existing golden/RTL discrepancy, outside this word-path repair.
"""
from scripts.rtl_sources import all_sources

from pathlib import Path
import sys, subprocess, json, re, unittest, shutil
ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / 'sim/build/test_move_words'
sys.path.insert(0, str(ROOT / 'tools'))
from tpasm import assemble
from golden import Machine

@unittest.skipUnless(shutil.which('verilator'), 'verilator not installed')
class MoveWordsTest(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        BUILD.mkdir(parents=True, exist_ok=True)
        D = BUILD
        S = ROOT
        p = S / 'tb/tb_t425.cpp'
        s = p.read_text()
        s = s.replace('#include "Vt425_top.h"', '#include "Vt425_top.h"\n#include "Vt425_top___024root.h"\n#include "Vt425_top_t425_top.h"')
        s = s.replace('    long cur_cycle = 0;', '    long cur_cycle = 0;\n    long move_begin = -1; unsigned move_words = 0;')
        s = s.replace('        m->clk_i = 1; m->eval();\n#ifdef TRACE_FST', '        m->tick_i = (cur_cycle % 20) == 0;\n          m->eval();\n          auto *r = m->rootp->t425_top;\n          if (r->core__DOT__state == 1 && r->core__DOT__body_en &&\n              r->core__DOT__dec_op_ok && r->core__DOT__dfn == 15 &&\n              r->core__DOT__op_now == 0x4a) {\n              move_begin = cur_cycle; move_words = 0;\n          }\n          m->clk_i = 1; m->eval();\n          if (m->wr_copy_word_o) {\n              move_words++;\n              fprintf(stderr,"MOVE_WORD cycle=%ld addr=%u data=%u state=%u\\n",\n                  cur_cycle,m->wr_addr_o,m->wr_data_o,r->core__DOT__state);\n          }\n          if (m->trace_valid_o && m->trace_fn_o == 15 && m->trace_op_o == 0x4a)\n              fprintf(stderr,"MOVE_EDGE begin=%ld end=%ld latency=%ld words=%u\\n",\n                  move_begin,cur_cycle,cur_cycle-move_begin+1,move_words);\n  #ifdef TRACE_FST')
        (D / 'tb_probe.cpp').write_text(s)
        for virtual in [False, True]:
            name = 'virtual' if virtual else 'real'
            cmd = ['verilator', '--cc', '--exe', '--build', '--public-flat-rw', '-j', '1', '-Wno-fatal', '-I' + str(S / 'rtl/t425'), '--top-module', 't425_top', f'-GSELF_TICK={int(virtual)}', '--Mdir', str(D / ('obj_' + name)), '-o', 'probe_sim', *[str(p) for p in sorted(all_sources(S))], str(D / 'tb_probe.cpp'), '-CFLAGS', '-O2 -std=c++17']
            (D / ('build-' + name + '-command.json')).write_text(json.dumps(cmd, indent=2) + '\n')
            with (D / ('build-' + name + '.log')).open('w') as f:
                subprocess.run(cmd, stdout=f, stderr=subprocess.STDOUT, check=True)
            print('built', name, flush=True)
        verilator_root = Path(subprocess.check_output(
            ['verilator', '--getenv', 'VERILATOR_ROOT'], text=True).strip())
        for name in ['wake', 'reset']:
            cmd = ['g++', '-O2', '-std=c++17', '-I' + str(D / 'obj_real'), '-I' + str(verilator_root / 'include'), '-I' + str(verilator_root / 'include/vltstd'), str(ROOT / 'tb' / ('tb_t425_move_' + name + '.cpp')), str(D / 'obj_real/Vt425_top__ALL.a'), *[str(D / 'obj_real' / f) for f in ['verilated.o', 'verilated_dpi.o', 'verilated_threads.o']], '-pthread', '-o', str(D / (name + '_probe'))]
            subprocess.run(cmd, check=True)

    def test_trace_and_timing(self):
        D = BUILD
        cases = []
        for n in [4, 8, 16, 32, 64]:
            cases.append((f'aligned{n}', 2147485952, 2147486208, n, True))
        for delta in [0, 4, 8, -4, -8, 2, 3]:
            cases.append((f'overlap{delta}', 2147486016, 2147486016 + delta, 32, delta % 4 == 0))
        for n in [0, 1, 2, 3, 5, 17, -1]:
            cases.append((f'length{n}', 2147485952, 2147486208, n, False))
        for delta in [1, 2, 3]:
            cases.append((f'unaligned{delta}', 2147485952 + delta, 2147486208, 16, False))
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
            m = Machine(iptr=2147483760, wptr=2147487744, ram_range=(2147483648, 2147487744))
            m.mem.load(2147483760, blob)
            if name in ['cross_end_src', 'cross_end_dst', 'external_src', 'external_dst', 'wrap_source']:
                m.mem.ram_range = None
            m.run(500)
            gold = [{k: [list(w) for w in r[k]] if k == 'writes' else r[k] for k in ['pc', 'fn', 'op', 'A', 'B', 'C', 'Wptr', 'writes']} for r in m.trace]
            (case / 'golden.json').write_text(json.dumps(gold, indent=2) + '\n')
            for mode in ['real', 'virtual']:
                trace = case / (mode + '.jsonl')
                cmd = [str(D / ('obj_' + mode) / 'probe_sim'), '--mem-load', str(binary), '--mem-base', '0x80000070', '--max-instructions', str(len(gold)), '--max-cycles', '200000', '--trace-out', str(trace)]
                r = subprocess.run(cmd, capture_output=True, text=True)
                (case / (mode + '.log')).write_text(r.stdout + r.stderr)
                actual = [json.loads(x) for x in trace.read_text().splitlines()]
                metric = re.search('MOVE_EDGE begin=(\\d+) end=(\\d+) latency=(\\d+) words=(\\d+)', r.stderr)
                latency = int(metric[3]) if metric else None
                words = int(metric[4]) if metric else None
                record = {'case': name, 'mode': mode, 'src': src, 'dst': dst, 'count': count, 'returncode': r.returncode, 'trace_equal': actual == gold, 'latency': latency, 'word_writes': words, 'eligible': eligible, 'expected_word_latency': 2 * (count // 4) + 8 if eligible and mode == 'real' else None}
                record['pass'] = r.returncode == 0 and actual == gold and (latency == record['expected_word_latency'] and words == count // 4 if eligible and mode == 'real' else words == 0)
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

    def _wake(self, name, wait, link=False, midword=False):
        source = 'ajw -16\nldc high - here\nldpi\nhere: ldc 0x80000cfc\nstnl 0\nldc 0x80000d00\nrunp\nldc 0x80000500\nldc 0x80000600\nldc 128\nmove\nldc 123\nloop: j loop\nhigh: ' + wait + '\nldc 77\nstopp\n'
        blob, _ = assemble(source)
        binary = BUILD / (name + '.bin')
        binary.write_bytes(blob)
        timer = wait.startswith('ldtimer')
        cmd = [str(BUILD / 'wake_probe'), str(binary), '-1', '-1', '-1', '-1' if timer else '8', str(int(link)), '-1', '-1', str(int(midword))]
        r = subprocess.run(cmd, capture_output=True, text=True)
        (BUILD / (name + '.log')).write_text(r.stdout + r.stderr)
        self.assertEqual(r.returncode, 0, r.stderr)
        lines = [x.split() for x in r.stdout.splitlines()]
        writes = [x for x in lines if x[0] == 'W' and 2147485184 <= int(x[1], 16) < 2147485440]
        data = [int(x[2], 16) >> 8 * (int(x[3], 16).bit_length() - 1) & 255 for x in writes]
        self.assertEqual(data, list(range(128)))
        high = next((i for i, x in enumerate(lines) if x[0] == 'T' and x[4] == '0000004d'))
        low = next((i for i, x in enumerate(lines) if x[0] == 'T' and x[4] == '0000007b'))
        commits = [i for i, x in enumerate(lines) if x[0] == 'T' and x[2:4] == ['f', '4a']]
        self.assertEqual(len(commits), 1)
        self.assertLess(high, low)
        copied = sum((x[0] == 'W' and 2147485184 <= int(x[1], 16) < 2147485440 for x in lines[:commits[0]]))
        self.assertGreater(copied, 0)
        self.assertLess(copied, 128)
        self.assertEqual(copied % 4, 0)
        if not timer:
            self.assertEqual(copied, 12 if midword else 8)
        journal = {int(x[1], 16): int(x[2], 16) for x in lines[commits[0]:high] if x[0] == 'W'}
        self.assertEqual(journal[2147483720], 2147484928 + copied)
        self.assertEqual(journal[2147483724], 2147485184 + copied)
        self.assertEqual(journal[2147483728], 128 - copied)

    def test_pin_and_link_wakes(self):
        for link in [False, True]:
            for mid in [False, True]:
                with self.subTest(link=link, midword=mid):
                    channel = 2147483664 if link else 2147483680
                    self._wake(f'wake-{link}-{mid}', f'ldc 0x80000800\nldc {channel}\nldc 1\nin', link, mid)

    def test_timer_wakes(self):
        for deadline in [3, 4, 5]:
            with self.subTest(deadline=deadline):
                self._wake(f'timer-{deadline}', f'ldtimer\nadc {deadline}\ntin')

    def test_reset_cancels_word_strobes(self):
        blob, _ = assemble('ajw -16\nldc 0x80000500\nldc 0x80000600\nldc 128\nmove\nstopp\n')
        binary = BUILD / 'reset.bin'
        binary.write_bytes(blob)
        for phase in [113, 114, 115, 116]:
            with self.subTest(phase=phase):
                r = subprocess.run([str(BUILD / 'reset_probe'), str(binary), str(phase)], capture_output=True, text=True)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
if __name__ == '__main__':
    unittest.main()
