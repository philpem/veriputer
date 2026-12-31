"""Fault-inject the actual simulation-only core contract monitors.

This bounded unit checks the monitors, not whole-core correctness. The ordinary
CPU regressions exercise the same checks during real software execution.
"""
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which('verilator'), 'Verilator required')
class TestCoreContractMonitors(unittest.TestCase):
    def test_valid_lifecycle_and_detected_ownership_faults(self):
        source = (ROOT / 'rtl/t425/core/t425_core.v').read_text()
        start = source.index('    reg check_wait_r, check_ram_read_r, check_adopt_r;')
        monitor = source[start:source.index('`endif', start)]
        address_decode = re.search(r'function is_core_adr\b.*?endfunction', source, re.S)[0]
        selector = re.search(r'case \(a_wb_source\)(.*?)endcase', source, re.S)[1]
        guard = selector[selector.index('default:'):]
        names = re.findall(r'\b(ASrc\w+) = (6\x27d\d+)', source)
        self.assertEqual(len(names), 32)
        constants = '\n'.join(f'localparam [5:0] {name} = {value};' for name, value in names)
        labels = re.findall(r'\b(ASrc\w+):', selector)
        valid = '\n'.join(name + ': begin end' for name in labels)
        bench = r'''
module monitor_unit;
reg clk_i=0, rst_i=1, start_rst_r=0;
reg mem_busy=0, mem_gap=0, ready_xfer=0, mem_xwr=0, mem_xpf=0, mem_pf=0;
reg [31:0] mem_xaddr=32'h100, mem_xwdata=32'h1234;
reg [3:0] mem_xwbe=15;
reg ram_wr_o=0, ecmd_wait_r=0;
reg body_en=1, body_ram_bypass=0, dec_fast_ld=0, act_fast_read=0, scheduler_fast_read=0;
reg sequential_fetch_adopt=0, pf_valid=1;
reg [31:0] pf_addr=32'h80000100, pf_next_addr=32'h80000100;
reg [31:0] pf_word=32'h12345678, rdata_xfer=0, ibase=0, ireg=0;
localparam [7:0] StDecode=1, StSnpRst=11, StSnpRstN=12, StSaveW=14;
localparam [31:0] CORE_PAGE_BASE=32'h80000020;
reg [7:0] state=0;
reg [31:0] rd_addr=32'h8000002c, sched_save_addr=32'h8000002c;
reg [1:0] ibyte=3;
reg [5:0] a_wb_source=0;
integer fault, index;
CONSTANTS
ADDRESS_DECODE
MONITOR
// Actual selector labels and default guard; data expressions are irrelevant
// to this unit's invalid-selection injection.
task check_selector;
begin
case (a_wb_source)
VALID
GUARD
endcase
end
endtask
task tick;
begin #1; clk_i=1; #1; clk_i=0; end
endtask
initial begin
 if (!$value$plusargs("FAULT=%d", fault)) fault=0;
 tick(); rst_i=0; tick();
 // An owned wait keeps every payload field stable through its ready edge.
 mem_busy=1; tick(); tick();
 if (fault==1) mem_xaddr=32'h104;
 tick(); ready_xfer=1; tick(); mem_busy=0; ready_xfer=0; tick();
 // A fixed-latency bypass must have a preceding read, including reuse.
 if (fault!=2) begin dec_fast_ld=1; tick(); dec_fast_ld=0; end
 body_ram_bypass=1; tick(); body_ram_bypass=0; tick();
 // Late adoption must retain its declared precedence over ordinary fetch.
 sequential_fetch_adopt=1; tick(); sequential_fetch_adopt=0;
 state=(fault==3 ? 0 : StDecode); ibyte=0; ibase=pf_next_addr; ireg=pf_word;
 tick(); tick();
 // Scheduler ownership uses only the fixed save area in the core bank.
 // Neither restore state can be entered with an armed write or command.
 state=StSnpRst;
 if (fault==7) ram_wr_o=1;
 tick();
 state=StSnpRstN;
 rd_addr=(fault==5 ? 32'h80000070 : 32'h80000050);
 if (fault==8) ecmd_wait_r=1;
 tick();
 state=StSaveW;
 sched_save_addr=(fault==6 ? 32'h80000070 : 32'h80000068);
 tick();
 state=StDecode;
 // All valid source IDs include hold; one out-of-domain value must stop.
 for (index=0; index<32; index=index+1) begin
  a_wb_source=index[5:0]; check_selector();
 end
 if (fault==4) begin a_wb_source=63; check_selector(); end
 $display("valid core contracts PASS"); $finish;
end
endmodule
'''
        for key, text in [('CONSTANTS', constants), ('ADDRESS_DECODE', address_decode),
                          ('MONITOR', monitor), ('VALID', valid), ('GUARD', guard)]:
            bench = bench.replace(key, text)
        with tempfile.TemporaryDirectory(prefix='core-contracts-') as directory:
            base = Path(directory)
            fixture = base / 'monitor_unit.v'
            fixture.write_text(bench)
            build = subprocess.run([
                'verilator', '--binary', '--timing', '-j', '2', '-Wno-fatal',
                '--top-module', 'monitor_unit', '--Mdir', str(base / 'obj'),
                str(fixture),
            ], capture_output=True, text=True, timeout=90)
            self.assertEqual(build.returncode, 0, build.stdout + build.stderr)
            messages = (None, 'owned memory payload changed',
                        'RAM bypass consumed without an issued read',
                        'sequential fetch adoption priority was lost',
                        'invalid core writeback source',
                        'scheduler restore address outside core bank',
                        'scheduler save address outside core bank',
                        'armed write during scheduler restore',
                        'outstanding link command during scheduler restore')
            for fault, expected in enumerate(messages):
                with self.subTest(fault=fault):
                    run = subprocess.run([str(base / 'obj/Vmonitor_unit'), f'+FAULT={fault}'],
                                         cwd=base, capture_output=True, text=True, timeout=10)
                    if expected is None:
                        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
                        self.assertIn('valid core contracts PASS', run.stdout)
                    else:
                        self.assertNotEqual(run.returncode, 0)
                        self.assertIn(expected, run.stdout + run.stderr)
