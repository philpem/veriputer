#include "Vt425_top.h"
#include "Vt425_top__Syms.h"
#include "Vt425_top___024root.h"
#include "verilated.h"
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
  CHECK(argc == 4);
  std::ifstream f(argv[1], std::ios::binary);
  std::vector<uint8_t> b((std::istreambuf_iterator<char>(f)), {});
  int kind = atoi(argv[2]), wanted = atoi(argv[3]);
  Vt425_top m;
  m.memory_init_hold_i = 0;
  auto edge = [&]() {
    m.clk_i = 1;
    m.eval();
    m.clk_i = 0;
    m.eval();
  };
  m.rst_i = 1;
  m.boot_iptr_i = 0x80000070;
  m.eval();
  edge();
  for (unsigned i = 0; i < b.size(); i += 4) {
    uint32_t w = 0;
    for (unsigned j = 0; j < 4 && i + j < b.size(); j++)
      w |= uint32_t(b[i + j]) << (8 * j);
    m.load_en_i = 1;
    m.load_widx_i = (0x80000070 + i) / 4;
    m.load_data_i = w;
    edge();
  }
  m.load_en_i = 0;
  m.rst_i = 0;
  m.eval();
  bool injected = false, committed = false;
  unsigned records = 0, writes = 0, fastwrites = 0;
  int begin = -1;
  for (int t = 0; t < 5000; t++) {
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
      if (kind == 1 || kind == 3) {
        r->engine__DOT__g_link__BRA__0__KET____DOT__u_port__DOT__o_req = 1;
        r->engine__DOT__g_link__BRA__0__KET____DOT__u_port__DOT__o_rdy = 0;
      } else
        r->core__DOT__slice_count_r = 2;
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
          r->engine__DOT__g_link__BRA__0__KET____DOT__u_port__DOT__o_req = 0;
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
