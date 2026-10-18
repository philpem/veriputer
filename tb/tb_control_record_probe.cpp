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
  CHECK(argc == 4 || (argc == 5 && std::string(argv[4]) == "--virtual-tick"));
  const bool virtual_tick = argc == 5;
  std::ifstream f(argv[1], std::ios::binary);
  std::vector<uint8_t> b((std::istreambuf_iterator<char>(f)), {});
  int kind = atoi(argv[2]), wanted = atoi(argv[3]);
  ParallelBoot boot(3);
  Vt425_top m;
  unsigned body_ticks = 0, body_commits = 0;
  bool booting = true;
  m.memory_init_hold_i = 0;
  auto edge = [&]() {
    m.clk_i = 1;
    m.eval();
    m.clk_i = 0;
    m.eval();
    if (!m.rst_i) boot.observe(m);
    if (!m.rst_i && !booting) {
      body_ticks += bool(m.tick_i);
      body_commits += bool(m.trace_valid_o);
    }
  };
  boot.load(argv[1]);
  m.rst_i = 1;
  boot.reset_inputs(m);
  m.eval();edge();
  CHECK(!m.wr_valid_o && !m.trace_valid_o);
  m.rst_i = 0;m.eval();
  boot.run(m, edge, 0x80000800u, 0x80000000u,
           kind == 1 ? 0x80000b00u : 0, kind == 1 ? 0x80000b40u : 0);
  booting = false;
  m.tick_i = kind == 2;
  if (kind == 1) CHECK(m.rootp->t425_top->core__DOT__eng_busy_i);
  if (kind == 3)
    puts("MICROFAULT latched-control: forced engine request after fast transaction accepted");
  bool injected = false, committed = false;
  unsigned records = 0, writes = 0, fastwrites = 0;
  int begin = -1;
  for (int t = 0; t < 50000; t++) {
    m.eval();
    auto *r = m.rootp->t425_top;
    if (kind == 0 && r->core__DOT__state == wanted) {
      m.rst_i = 1;
      m.eval();
      CHECK(!r->core__DOT__control_fast_write);
      CHECK(!r->core__DOT__control_fast_read);
      edge();
      CHECK(!m.wr_valid_o);
      CHECK(!m.trace_valid_o);
      for (int n = 0; n < 4; n++) {
        edge();
        CHECK(!m.wr_valid_o);
      }
      printf("RESET_OK phase%d\n", wanted);
      return 0;
    }
    bool control = r->core__DOT__state == 1 && r->core__DOT__dec_op_ok &&
                   r->core__DOT__body_en &&
                   ((r->core__DOT__dfn == 9) ||
                    (r->core__DOT__dfn == 15 && r->core__DOT__op_now == 33));
    if (kind && !injected &&
        ((kind != 3 && control) ||
         (kind == 3 && r->core__DOT__state == wanted))) {
      if (kind == 3) {
        r->engine__DOT__g_link__BRA__0__KET____DOT__u_port__DOT__o_req = 1;
        r->engine__DOT__g_link__BRA__0__KET____DOT__u_port__DOT__o_rdy = 0;
      } else if (kind == 2) {
        // A counted CJ loop supplied real external ticks/retirement quanta.
        CHECK((virtual_tick ? body_commits : body_ticks) >= 2048);
        CHECK(r->core__DOT__slice_count_r >= 2);
      }
      injected = true;
      begin = t;
      m.eval();
      if (kind == 1) {
        CHECK(r->core__DOT__eng_busy_i);
        CHECK(!r->core__DOT__call_fast_decode);
        CHECK(!r->core__DOT__lend_fast_decode);
      }
    }
    if (r->core__DOT__control_fast_write)
      fastwrites++;
    edge();
    if (m.wr_valid_o) {
      writes++;
      printf("W %u %u\n", m.wr_addr_o, m.wr_data_o);
    }
    if (m.trace_valid_o) {
      records++;
      printf("T %u %u %u %u %u %u %u\n", m.trace_pc_o, m.trace_fn_o,
             m.trace_op_o, m.trace_a_o, m.trace_b_o, m.trace_c_o,
             m.trace_wptr_o);
      if (injected && !committed &&
          ((m.trace_fn_o == 9) || (m.trace_fn_o == 15 && m.trace_op_o == 33))) {
        committed = true;
        if (kind == 1 || kind == 3) {
          if (kind == 1)
            CHECK(fastwrites == 0);
          else
            CHECK(fastwrites > 0);
          if (kind == 1) m.link0_out_ack_i = 1;
          else r->engine__DOT__g_link__BRA__0__KET____DOT__u_port__DOT__o_req = 0;
          m.eval();
        }
        if (kind == 2)
          CHECK(r->core__DOT__slice_count_r == 0);
        printf("CONTROL_DONE clocks%d writes%u fast%u\n", t - begin + 1, writes,
               fastwrites);
      }
    }
    if (m.halted_o) {
      CHECK(kind && injected && committed);
      return 0;
    }
  }
  return 3;
}
