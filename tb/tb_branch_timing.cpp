#include "Vt425_top.h"
#include "Vt425_top__Syms.h"
#include "Vt425_top___024root.h"
#include "verilated.h"
#include "parallel_boot.h"
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <fstream>
#include <iterator>
#include <vector>
#define CHECK(x)                                                               \
  do {                                                                         \
    if (!(x)) {                                                                \
      fprintf(stderr, "FAIL line%d %s\n", __LINE__, #x);                       \
      return 2;                                                                \
    }                                                                          \
  } while (0)
int main(int argc, char **argv) {
  Verilated::commandArgs(argc, argv);
  CHECK(argc == 4 || (argc == 5 && std::string(argv[4]) == "--link-boot"));
  const bool link_mode = true;
  ParallelBoot boot(3);
  int kind = atoi(argv[2]), left = atoi(argv[3]);
  std::ifstream f(argv[1], std::ios::binary);
  std::vector<uint8_t> b((std::istreambuf_iterator<char>(f)), {});
  Vt425_top m;
  m.memory_init_hold_i = 0;
  auto edge = [&]() {
    m.clk_i = 1;
    m.eval();
    m.clk_i = 0;
    m.eval();
    if (link_mode && !m.rst_i) boot.observe(m);
  };
  if (link_mode) {
    boot.load(argv[1]);
    m.rst_i = 1;
    boot.reset_inputs(m);
    m.eval();
    edge();
    CHECK(!m.trace_valid_o && !m.wr_valid_o && !m.e_we_o);
    m.rst_i = 0;
    m.eval();
    boot.run(m, edge, 0x80000800u, kind == 4 ? 0x80000400u : 0x80000000u,
             (kind == 3 || kind == 4 || kind == 7) ? 0x80000b00u : 0,
             (kind == 3 || kind == 4 || kind == 7) ? 0x80000b40u : 0);
    if (kind == 4) {
      CHECK(m.rootp->t425_top->core__DOT__ten0_r);
      CHECK(m.rootp->t425_top->core__DOT__tnext0_r == 1);
    }
    if (kind == 10) {
      // The loader's final jump already has a fetch in flight. Hold the
      // CPU through its response, then discard that speculative buffer.
      // The loop below injects the same stale sequential marker into an
      // idle FETCH as the original pipeline fault fixture.
      m.memory_init_hold_i = 1;
      m.eval();
      for (unsigned guard = 0; m.rootp->t425_top->core__DOT__mem_busy && guard < 16; ++guard)
        edge();
      CHECK(m.rootp->t425_top->core__DOT__state == 0);
      CHECK(!m.rootp->t425_top->core__DOT__mem_busy);
      m.rootp->t425_top->core__DOT__pf_valid = 0;
      m.memory_init_hold_i = 0;
      m.eval();
    }
  }
  bool injected = false;
  unsigned branch = 0, other = 0;
  int ready_hold = 0;
  unsigned offered_ticks = 0;
  if (kind == 2 || kind == 9 || kind == 10 || kind == 11)
    puts("MICROFAULT frontend: deliberate stale marker/backend response or mid-instruction engine request");
  std::vector<int> branch_cycles;
  for (int t = 0; t < 50000; t++) {
    m.tick_i = kind == 6;
    m.eval();
    auto *r = m.rootp->t425_top;
    bool dec = r->core__DOT__state == 1 && r->core__DOT__body_en &&
               r->core__DOT__dec_op_ok &&
               (r->core__DOT__dfn == 0 || r->core__DOT__dfn == 10 ||
                (r->core__DOT__dfn == 15 && r->core__DOT__op_now == 6));
    if (kind == 10 && !injected && r->core__DOT__state == 0 &&
        !r->core__DOT__mem_busy) {
      // A sequential marker can outlive its discarded speculative word.
      injected = true;
      r->core__DOT__seq_pf_wait = 1;
      m.eval();
    }
    if ((kind == 9 || kind == 11) && !injected &&
        (r->core__DOT__state == 127 || (r->core__DOT__state == 0 && branch)) &&
        r->core__DOT__mem_busy && r->core__DOT__mem_pf &&
        r->core__DOT__ready_xfer) {
      injected = true;
      if (kind == 11)
        ready_hold = 6;
      else {
        r->engine__DOT__g_link__BRA__0__KET____DOT__u_port__DOT__o_req = 1;
        r->engine__DOT__g_link__BRA__0__KET____DOT__u_port__DOT__o_rdy = 0;
      }
      m.eval();
    }
    if (ready_hold > 0) {
      // Hold the memory backend's registered response, not the core's FSM.
      r->bram->b_pend = 0;
      m.eval();
      ready_hold--;
      CHECK(!r->core__DOT__ready_xfer);
      CHECK(r->core__DOT__state != 1);
    }
    if ((kind == 9 || kind == 10 || kind == 11) && injected &&
        r->core__DOT__state == 1 && r->core__DOT__body_en &&
        r->core__DOT__dec_op_ok &&
        r->core__DOT__pc_now == 0x80000070u + unsigned(left)) {
      CHECK(unsigned(left) < b.size());
      CHECK(r->core__DOT__dfn == (b[left] >> 4));
      CHECK((r->core__DOT__op_now & 15) == (b[left] & 15));
      unsigned base = unsigned(left) & ~3u;
      uint32_t expected = 0;
      for (unsigned n = 0; n < 4 && base + n < b.size(); n++)
        expected |= uint32_t(b[base + n]) << (8 * n);
      CHECK(r->core__DOT__ireg == expected);
      printf("TARGET_OK pc=%08x word=%08x fn=%x op=%x\n", r->core__DOT__pc_now,
             r->core__DOT__ireg, r->core__DOT__dfn, r->core__DOT__op_now);
      return 0;
    }
    bool pad = r->core__DOT__state == 127 &&
               (left == 0 || r->core__DOT__control_pad_r == left);
    if (!injected && kind < 9 && ((kind <= 2 || kind >= 7) ? pad : (dec && (kind != 6 || r->core__DOT__dfn == 0)))) {
      injected = true;
      other = 0;
      if (kind == 0) {
        m.rst_i = 1;
        m.eval();
        edge();
        CHECK(!m.trace_valid_o);
        CHECK(!m.wr_valid_o);
        for (int n = 0; n < 4; n++) {
          edge();
          CHECK(!m.trace_valid_o);
          CHECK(!m.wr_valid_o);
        }
        puts("RESET_OK");
        return 0;
      }
      if (kind == 1)
        m.analyse_i = 1;
      if (kind == 3 || kind == 7) {
        CHECK(r->core__DOT__event_waiting_r && !r->core__DOT__event_pri_r);
        m.eventreq_i = 1;
      }
      if (kind == 4) {
        CHECK(offered_ticks == 0 && m.timer_hi_o == 0);
        m.tick_i = 1; // One external pulse makes the genuine TIN(0) due now.
      }
      if (kind == 5) CHECK(r->core__DOT__j0break_r);
      if (kind == 6) {
        CHECK(offered_ticks >= 2048 && m.timer_hi_o == offered_ticks);
        CHECK(r->core__DOT__slice_count_r >= 2);
      }
      if (kind == 2) {
        r->engine__DOT__g_link__BRA__0__KET____DOT__u_port__DOT__o_req = 1;
        r->engine__DOT__g_link__BRA__0__KET____DOT__u_port__DOT__o_rdy = 0;
      }
      m.eval();
      if (kind >= 3 && kind <= 6) {
        CHECK(!r->core__DOT__dec_br);
        CHECK(!r->core__DOT__pf_issue);
        edge();
        CHECK(!m.trace_valid_o);
        if (kind == 4) CHECK(m.timer_hi_o == 1);
        CHECK(r->core__DOT__state == (kind == 3   ? 69
                                      : kind == 4 ? 19
                                      : kind == 5 ? 85
                                                  : 107));
        puts("DIVERSION_OK");
        return 0;
      }
    }
    edge();
    if (m.tick_i) ++offered_ticks;
    if (m.trace_valid_o) {
      if (m.trace_fn_o == 0 || m.trace_fn_o == 10 ||
          (m.trace_fn_o == 15 && m.trace_op_o == 6)) {
        branch++;
        branch_cycles.push_back(t);
      } else
        other++;
      if (kind == 2 && injected && branch) {
        CHECK(branch == 1);
        r->engine__DOT__g_link__BRA__0__KET____DOT__u_port__DOT__o_req = 0;
        m.eval();
        puts("BUSY_PAD_OK");
        return 0;
      }
    }
    if (kind == 8 && branch == 100) {
      printf("LOOP_CLOCKS %d\n", branch_cycles[99] - branch_cycles[49]);
      return 0;
    }
    if (injected && kind == 7 && r->core__DOT__state == 69) {
      CHECK(branch == 1);
      CHECK(other == 0);
      puts("EVENT_PAD_OK");
      return 0;
    }
    if (injected && m.halted_o) {
      CHECK(kind == 1);
      CHECK(branch == 1);
      CHECK(other == 0);
      puts("ANALYSE_OK");
      return 0;
    }
  }
  return 3;
}
