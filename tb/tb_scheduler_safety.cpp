#include "Vt425_top.h"
#include "Vt425_top__Syms.h"
#include "Vt425_top___024root.h"
#include "verilated.h"
#include "scheduler_boot.h"
#include <cassert>
#include <cstdio>
#include <map>
static ParallelBoot *active_boot_observer = nullptr;
void edge(Vt425_top &d) {
  d.clk_i = 1;
  d.eval();
  d.clk_i = 0;
  d.eval();
  if (!d.rst_i && active_boot_observer) active_boot_observer->observe(d);
}

void boot_case(Vt425_top &d, ParallelBoot &boot,
               const std::map<unsigned, unsigned> &initial,
               unsigned descriptor, unsigned a, unsigned b, unsigned c,
               unsigned flags = 0, unsigned front = 0x80000000u,
               unsigned back = 0x80000000u,
               const scheduler_fixture::Bytes &preparation = {}) {
  const unsigned fronts[2] = {0x80000000u, front};
  const unsigned backs[2] = {0x80000000u, back};
  const auto path = scheduler_fixture::image(initial, descriptor, a, b, c,
      flags, fronts, backs, 0x80000070u, preparation);
  boot.load(path.c_str());
  active_boot_observer = &boot;
  d.clk_i = 0; d.rst_i = 1;
  boot.reset_inputs(d);
  edge(d);
  d.rst_i = 0;
  boot.run(d, [&]() { edge(d); });
  bool setup_seen = false;
  for (unsigned guard = 0; guard < 10000; ++guard) {
    d.eval();
    auto *r = d.rootp->t425_top;
    if (setup_seen && r->core__DOT__body_en && r->core__DOT__state == 1 &&
        r->core__DOT__dec_op_ok && r->core__DOT__pc_now == 0x80000070u) {
      if (r->core__DOT__wdesc != descriptor || r->core__DOT__areg != a ||
          r->core__DOT__breg != b || r->core__DOT__creg != c ||
          r->core__DOT__status_reg != flags ||
          r->core__DOT__fptr0 != fronts[0] || r->core__DOT__bptr0 != backs[0] ||
          r->core__DOT__fptr1 != fronts[1] || r->core__DOT__bptr1 != backs[1])
        throw std::runtime_error("incorrect scheduler software entry state");
      return;
    }
    edge(d);
    if (d.trace_valid_o && d.trace_pc_o == 0x80000c00u) setup_seen = true;
    if (d.error_o) throw std::runtime_error("scheduler setup CPU error");
  }
  throw std::runtime_error("scheduler setup did not reach measured entry");
}

void word(std::map<unsigned, unsigned> &initial, unsigned address, unsigned value) {
  initial[address] = value;
}
int main(int argc, char **argv) {
  Verilated::commandArgs(argc, argv);
  for (int op = 0; op < 3; op++)
    for (int pulse = 0; pulse < (op == 0 ? 11 : op == 1 ? 11 : 7); pulse++) {
      Vt425_top d;
  ParallelBoot boot;
  std::map<unsigned, unsigned> initial;
      for (unsigned a = 0x80000000; a < 0x80000070; a += 4)
        word(initial, a, 0x80000000);
      word(initial, 0x80000070, op == 0 ? 0x404040fd : 0x404040f3);
      word(initial, 0x80000200, 0x40404040);
      word(initial, 0x80000300, 0x80000200);
      word(initial, 0x80000304, op == 2 ? 1 : 2);
      word(initial, 0x800003fc, 0x80000200);
      boot_case(d, boot, initial, 0x80000601u, 0x80000300u,
                0x80000200u - 0x80000071u, 0, 0,
                op == 1 ? 0x80000400u : 0x80000000u,
                op == 1 ? 0x80000400u : 0x80000000u);
      auto *r = d.rootp->t425_top;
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
  ParallelBoot boot;
  std::map<unsigned, unsigned> initial;
    word(initial, 0x80000070, 0x404040f3);
    word(initial, 0x80000304, 2);
    boot_case(d, boot, initial, 0x80000601u, 0x80000300u, 0, 0);
    auto *r = d.rootp->t425_top;
    bool reset = false;
    for (int c = 0; c < 30; c++) {
      d.eval();
      if (r->core__DOT__endp_count_write) {
        // Deliberate internal reset-collision fault injection. Software
        // START cannot coincide with another instruction's selected write.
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
  ParallelBoot boot;
  std::map<unsigned, unsigned> initial;
    for (unsigned a = 0x80000000; a < 0x80000070; a += 4)
      word(initial, a, 0x80000000);
    word(initial, 0x80000070, 0x404040fd);
    boot_case(d, boot, initial, 0x80000600u, 0x80000300u, 0, 0);
    auto *r = d.rootp->t425_top;
    int stalled = -1, commits = 0;
    bool successor = false;
    for (int c = 0; c < 160; c++) {
      d.eval();
      if (stalled < 0 && r->core__DOT__sched_hold_decode) {
        stalled = c;
        // Deliberate microarchitectural stall fault, not CPU-state setup.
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
