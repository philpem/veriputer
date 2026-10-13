#include "Vt425_top.h"
#include "Vt425_top__Syms.h"
#include "Vt425_top___024root.h"
#include "verilated.h"
#include <cassert>
#include <cstdio>
#include <cstdlib>
#define LP(name) r->engine__DOT__g_link__BRA__0__KET____DOT__u_port__DOT__##name
static void edge(Vt425_top &d) {
  d.clk_i = 1;
  d.eval();
  d.clk_i = 0;
  d.eval();
}
static void word(Vt425_top &d, unsigned a, unsigned v) {
  d.load_en_i = 1;
  d.load_widx_i = (a / 4) & 1023;
  d.load_data_i = v;
  edge(d);
  d.load_en_i = 0;
}
int main(int argc, char **argv) {
  Verilated::commandArgs(argc, argv);
  bool real = argc < 2 || atoi(argv[1]);
  for (int kind = 0; kind < 4; kind++) {
    Vt425_top d;
    d.memory_init_hold_i = 0;
    d.rst_i = 1;
    d.boot_iptr_i = 0x80000070;
    edge(d);
    // Fixture omits CPU setup instructions, but uses actual port transport FSM,
    // RAM handshake, wire handshakes, byte DMA, and scheduler instruction path.
    for (unsigned a = 0x80000000; a < 0x80000070; a += 4)
      word(d, a, 0x80000000);
    word(d, 0x80000070,
         kind == 2 ? 0x0e60fc22 : 0x0e604040); // div/ldc0, then loop
    word(d, 0x80000170, 0xf5214e4d);           // ldc13, ldc14, stopp
    word(d, 0x800003fc, 0x80000170);
    word(d, 0x800003f0, 0x80000000);
    word(d, 0x800003f4, 0x80000002);
    word(d, 0x80000020, 0x80000400);
    word(d, 0x80000024, 0x80000400);
    for (unsigned i = 0; i < 256; i += 4) {
      unsigned v = 0;
      for (unsigned j = 0; j < 4; j++)
        v |= ((i + j) ^ 0xa5) << (j * 8);
      word(d, 0x80000500 + i, v);
      word(d, 0x80000600 + i, 0);
    }
    d.rst_i = 0;
    d.eval();
    auto *r = d.rootp->t425_top;
    r->core__DOT__wdesc = 0x80000801;
    if (kind == 2) {
      r->core__DOT__areg = 3;
      r->core__DOT__breg = 100;
    }
    // Channel priority1 denotes low priority, independently of the CPU
    // descriptor.
    LP(o_req) = 1;
    LP(o_rdy) = 1;
    LP(o_pri) = 1;
    LP(o_ptr) = 0x80000500;
    LP(o_cnt) = 256;
    LP(i_req) = 1;
    LP(i_pri) = 1;
    LP(i_ptr) = 0x80000600;
    LP(i_cnt) = 256;
    unsigned sent = 0, received = 0, writes = 0;
    unsigned burst_issues = 0, full_bursts = 0, max_issues = 0;
    int div_decode = -1, div_commit = -1;
    int first = -1, second = -1, complete = -1, inject = -1;
    bool waiting = false;
    unsigned addr = 0, data = 0, be = 0, wr = 0;
    for (int c = 0; c < 12000; c++) {
      d.link0_out_ack_i = d.link0_out_valid_o;
      d.link0_in_valid_i = received < 256;
      d.link0_in_d_i = (received ^ 0x3c) & 255;
      d.tick_i = 0;
      // Inject after the engine accepted a real send, then verify the
      // selected payload remains stable until its memory response arrives.
      if (inject < 0 && ((kind == 2 && div_decode >= 0) ||
                         (kind != 2 && r->engine__DOT__ts != 0))) {
        inject = c;
        if (kind == 0 || kind == 2) {
          r->core__DOT__event_arm_r = 1;
          r->core__DOT__event_waiting_r = 1;
          r->core__DOT__event_pri_r = 0;
          d.eventreq_i = 1;
        } else if (kind == 1) {
          r->core__DOT__ten0_r = 1;
          r->core__DOT__tint_en0_r = 1;
          r->core__DOT__tnext0_r = 0xffffffff;
        } else {
          d.rst_i = 1;
        }
      }
      d.eval();
      if (kind == 3 && inject >= 0) {
        edge(d);
        assert(r->engine__DOT__ts == 0);
        assert(!r->core__DOT__pump_credit_r);
        assert(!r->core__DOT__pump_count_r);
        printf("reset in-flight safe cycle=%d\n", c);
        break;
      }
      bool req = r->eng_mem_req, ready = r->eng_mem_ready;
      if (waiting) {
        assert(req);
        assert(r->eng_mem_addr == addr && r->eng_mem_wdata == data &&
               r->eng_mem_wbe == be && r->eng_mem_wr == wr);
      }
      waiting = req && !ready;
      addr = r->eng_mem_addr;
      data = r->eng_mem_wdata;
      be = r->eng_mem_wbe;
      wr = r->eng_mem_wr;
      // The CPU may run only after the complete engine pass has retired.
      if (req) {
        assert(!r->cpu_mem_req);
        assert(!r->cpu_ram_re && !r->cpu_ram_we && !r->cpu_ram_fre &&
               !r->cpu_ram_fwe && !r->fetch_ram_re);
      }
      bool out = d.link0_out_valid_o && d.link0_out_ack_i,
           in = d.link0_in_ack_o;
      if (out) {
        assert(sent < 256);
        assert(d.link0_out_d_o == ((sent ^ 0xa5) & 255));
      }
      if (req && ready && r->eng_mem_wr) {
        unsigned lane = addr & 3;
        assert(addr == 0x80000600 + writes);
        assert(be == (1u << lane));
        assert(((data >> (lane * 8)) & 255) == ((writes ^ 0x3c) & 255));
        writes++;
      }
      // Count the registered pulse consumed on this edge, including the
      // output already armed before the budget check in the previous cycle.
      bool credit_before = r->core__DOT__pump_credit_r;
      bool issue = r->eng_step;
      bool engine_idle_before = r->engine__DOT__ts == 0;
      bool high_due_before = r->core__DOT__hi_service_due;
      if (real && issue) {
        ++burst_issues;
        if (burst_issues > max_issues)
          max_issues = burst_issues;
        assert(burst_issues <= 4);
      }
      if (kind == 2 && r->core__DOT__body_en && r->core__DOT__dec_op_ok &&
          r->core__DOT__state == 1 && r->core__DOT__dfn == 15 &&
          r->core__DOT__op_now == 0x2c && div_decode < 0) {
        // The long instruction starts while both low-priority transfers
        // remain unfinished; the next clock injects the high event.
        if (real)
          assert(sent < 256 && received < 256 && LP(o_cnt) > 0 &&
                 LP(i_cnt) > 0);
        div_decode = c;
      }
      edge(d);
      if (real && high_due_before)
        assert(!r->eng_step);
      if (real && !credit_before && r->core__DOT__pump_credit_r) {
        assert(engine_idle_before && !issue);
        assert(r->engine__DOT__ts == 0);
        assert(burst_issues <= 4);
        if (burst_issues == 4)
          ++full_bursts;
        burst_issues = 0;
      }
      if (kind == 2 && d.trace_valid_o && d.trace_op_o == 0x2c) {
        assert(d.trace_a_o == 33);
        div_commit = c;
      }
      if (out)
        sent++;
      if (in)
        received++;
      if (d.trace_valid_o && d.trace_wptr_o == 0x80000400 &&
          d.trace_pc_o == 0x80000170) {
        assert(d.trace_a_o == 13);
        if (first < 0)
          first = c;
      }
      if (d.trace_valid_o && d.trace_wptr_o == 0x80000400 &&
          d.trace_pc_o == 0x80000171) {
        assert(d.trace_a_o == 14);
        if (second < 0)
          second = c;
      }
      if (sent == 256 && received == 256 && writes == 256 && complete < 0)
        complete = c;
      if (first >= 0 && second >= 0 && complete >= 0)
        break;
    }
    if (kind < 3) {
      printf("%s mode=%s injected=%d marker1=%d marker2=%d dma_complete=%d "
             "sent=%u received=%u writes=%u\n",
             kind == 2   ? "div"
             : kind == 1 ? "timer"
                         : "event",
             real ? "real" : "virtual", inject, first, second, complete, sent,
             received, writes);
      assert(first >= 0 && second > first && complete >= 0);
      if (real) {
        assert(full_bursts > 0);
        printf("burst source=%s max_issues=%u full_bursts=%u\n",
               kind == 2   ? "div"
               : kind == 1 ? "timer"
                           : "event",
               max_issues, full_bursts);
      }
      if (kind == 2) {
        assert(inject == div_decode + 1);
        assert(div_commit > inject && div_commit < first);
      }
      if (real)
        assert(first < complete && second < complete);
      else
        assert(first > complete);
    }
  }
}
