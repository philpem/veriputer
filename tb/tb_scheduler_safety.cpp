#include "Vt425_top.h"
#include "Vt425_top__Syms.h"
#include "Vt425_top___024root.h"
#include "verilated.h"
#include <cassert>
#include <cstdio>
void edge(Vt425_top &d) {
  d.clk_i = 1;
  d.eval();
  d.clk_i = 0;
  d.eval();
}
void word(Vt425_top &d, unsigned a, unsigned v) {
  d.load_en_i = 1;
  d.load_widx_i = (a / 4) & 1023;
  d.load_data_i = v;
  edge(d);
  d.load_en_i = 0;
}
int main(int argc, char **argv) {
  Verilated::commandArgs(argc, argv);
  for (int op = 0; op < 3; op++)
    for (int pulse = 0; pulse < (op == 0 ? 11 : op == 1 ? 11 : 7); pulse++) {
      Vt425_top d;
      d.memory_init_hold_i = 0;
      d.rst_i = 1;
      d.boot_iptr_i = 0x80000070;
      edge(d);
      for (unsigned a = 0x80000000; a < 0x80000070; a += 4)
        word(d, a, 0x80000000);
      word(d, 0x80000070, op == 0 ? 0x404040fd : 0x404040f3);
      word(d, 0x80000200, 0x40404040);
      word(d, 0x80000300, 0x80000200);
      word(d, 0x80000304, op == 2 ? 1 : 2);
      word(d, 0x800003fc, 0x80000200);
      d.rst_i = 0;
      d.eval();
      auto *r = d.rootp->t425_top;
      r->core__DOT__wdesc = 0x80000601;
      r->core__DOT__areg = 0x80000300;
      r->core__DOT__breg = 0x80000200 - 0x80000071;
      if (op == 1) {
        r->core__DOT__fptr1 = 0x80000400;
        r->core__DOT__bptr1 = 0x80000400;
      }
      int accepted = -1, commits = 0;
      bool halted = false;
      for (int c = 0; c < 100; c++) {
        d.eval();
        if (accepted < 0 && r->core__DOT__state == 1 && r->core__DOT__body_en &&
            r->core__DOT__dec_op_ok && r->core__DOT__dfn == 15)
          accepted = c;
        d.analyse_i = accepted >= 0 && c == accepted + pulse;
        d.eval();
        edge(d);
        if (d.trace_valid_o) {
          commits++;
          assert(d.trace_op_o == (op == 0 ? 13 : 3));
        }
        if (d.halted_o) {
          halted = true;
          break;
        }
      }
      assert(halted && commits == 1);
      if (op == 1 && pulse <= 2) {
        assert(r->core__DOT__fptr1 == 0x80000400);
        assert(r->core__DOT__bptr1 == 0x80000400);
      }
      assert(r->core__DOT__analysed_r);
      assert(r->core__DOT__analyse_wdesc_r ==
             (op == 2 ? 0x80000301 : 0x80000601));
      assert(r->core__DOT__analyse_iptr_r ==
             (op == 2 ? 0x80000200 : 0x80000071));
      printf("Analyse opcode=%s path=%s pulseOffset=%d oneCommit "
             "contextPreserved\n",
             op == 0 ? "STARTP" : "ENDP", op == 2 ? "last" : "ordinary", pulse);
    }
  // Assert reset during the selected fast END count-write edge itself.
  for (int soft = 0; soft < 2; soft++) {
    Vt425_top d;
    d.memory_init_hold_i = 0;
    d.rst_i = 1;
    d.boot_iptr_i = 0x80000070;
    edge(d);
    word(d, 0x80000070, 0x404040f3);
    word(d, 0x80000304, 2);
    d.rst_i = 0;
    d.eval();
    auto *r = d.rootp->t425_top;
    r->core__DOT__wdesc = 0x80000601;
    r->core__DOT__areg = 0x80000300;
    bool reset = false;
    for (int c = 0; c < 30; c++) {
      d.eval();
      if (r->core__DOT__endp_count_write) {
        if (soft)
          r->core__DOT__start_rst_r = 1;
        else
          d.rst_i = 1;
        d.eval();
        assert(!r->cpu_ram_fwe && !r->cpu_ram_fre);
        edge(d);
        assert(!r->core__DOT__sched_live_r && !d.trace_valid_o);
        reset = true;
        break;
      }
      edge(d);
    }
    assert(reset);
    printf("ResetCountWrite soft=%d noFastStrobes noTrace\n", soft);
  }
  // Delay an already-selected opcode for more than a counter period. The
  // saturated elapsed counter must release immediately when the stall ends.
  {
    Vt425_top d;
    d.memory_init_hold_i = 0;
    d.rst_i = 1;
    d.boot_iptr_i = 0x80000070;
    edge(d);
    for (unsigned a = 0x80000000; a < 0x80000070; a += 4)
      word(d, a, 0x80000000);
    word(d, 0x80000070, 0x404040fd);
    d.rst_i = 0;
    d.eval();
    auto *r = d.rootp->t425_top;
    r->core__DOT__wdesc = 0x80000600;
    r->core__DOT__areg = 0x80000300;
    int stalled = -1, commits = 0;
    bool successor = false;
    for (int c = 0; c < 160; c++) {
      d.eval();
      if (stalled < 0 && r->core__DOT__sched_hold_decode) {
        stalled = c;
        r->core__DOT__ecmd_wait_r = 1;
      }
      if (stalled >= 0 && c == stalled + 80) {
        assert(r->core__DOT__sched_elapsed_r == 63);
        r->core__DOT__ecmd_wait_r = 0;
      }
      d.eval();
      if (stalled >= 0 && c > stalled + 80 && r->core__DOT__state == 1 &&
          r->core__DOT__dec_op_ok && r->core__DOT__pc_now == 0x80000071) {
        successor = true;
        break;
      }
      edge(d);
      if (d.trace_valid_o)
        commits++;
    }
    assert(stalled >= 0 && successor && commits == 1);
    printf("LateStall80 saturatedElapsed63 oneCommit successorReleased\n");
  }
}
