// Independent core timing scoreboard: sample accepted decode before the edge
// and the architectural commit after it. Prefixes and fetch waits are excluded.
#include "Vt425_top.h"
#include "Vt425_top__Syms.h"
#include "Vt425_top___024root.h"
#include "verilated.h"
#include "parallel_boot.h"
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <vector>
#define CHECK(c)                                                               \
  do {                                                                         \
    if (!(c)) {                                                                \
      std::fprintf(stderr, "line %d: %s\n", __LINE__, #c);                     \
      std::exit(2);                                                            \
    }                                                                          \
  } while (0)
struct Sim {
  Vt425_top d;
  ParallelBoot boot;
  bool link_mode = false;
  Sim() { d.memory_init_hold_i = 0; }
  uint64_t cycle = 0, ticks = 0;
  void edge() {
    d.clk_i = 1;
    d.eval();
    d.clk_i = 0;
    d.eval();
    if (link_mode && !d.rst_i) boot.observe(d);
  }
  void load(const char *path, bool through_link = false) {
    link_mode = through_link;
    if (link_mode) {
      boot.load(path);
      d.rst_i = 1;
      boot.reset_inputs(d);
      d.eval();
      edge();
      CHECK(!d.trace_valid_o && !d.wr_valid_o && !d.e_we_o);
      d.rst_i = 0;
      d.eval();
      boot.run(d, [&]() {
        d.tick_i = (cycle % 20) == 0;
        d.eval();
        edge();
        ++cycle;
      }, 0x80000800u);
      return;
    }
    d.rst_i = 1;
    d.tick_i = 0;
    d.load_en_i = 0;
    d.boot_en_i = 0;
    d.boot_iptr_i = 0x80000070;
    d.eval();
    edge();
    FILE *f = std::fopen(path, "rb");
    CHECK(f);
    std::vector<uint8_t> bytes;
    int byte;
    while ((byte = std::fgetc(f)) != EOF)
      bytes.push_back(byte);
    std::fclose(f);
    bytes.resize((bytes.size() + 3) & ~size_t(3), 0);
    for (unsigned i = 0; i < bytes.size(); i += 4) {
      d.load_en_i = 1;
      d.load_widx_i = (0x80000070 + i) / 4;
      d.load_data_i = uint32_t(bytes[i]) | (uint32_t(bytes[i + 1]) << 8) |
                      (uint32_t(bytes[i + 2]) << 16) |
                      (uint32_t(bytes[i + 3]) << 24);
      edge();
    }
    d.load_en_i = 0;
    d.rst_i = 0;
    cycle = ticks = 0;
    d.eval();
  }
  void run() {
    bool pending = false;
    uint64_t begin = 0;
    uint32_t pc = 0, fn = 0, op = 0, a = 0, b = 0, c = 0;
    for (unsigned guard = 0; guard < 20000; guard++, cycle++) {
      d.tick_i = (cycle % 20) == 0;
      d.eval();
      auto *r = d.rootp->t425_top;
      if (r->core__DOT__state == 1 && r->core__DOT__body_en &&
          r->core__DOT__dec_op_ok) {
        if (r->core__DOT__dfn == 2 || r->core__DOT__dfn == 6) {
          std::printf("PREFIX cycle=%llu pc=%u fn=%u op=%u\n",
                      (unsigned long long)cycle, r->core__DOT__pc_now,
                      r->core__DOT__dfn, r->core__DOT__op_now);
        } else {
          CHECK(!pending);
          pending = true;
          begin = cycle;
          pc = r->core__DOT__pc_now;
          fn = r->core__DOT__dfn;
          op = r->core__DOT__op_now;
          a = r->core__DOT__areg;
          b = r->core__DOT__breg;
          c = r->core__DOT__creg;
        }
      }
      edge();
      if (d.trace_valid_o) {
        CHECK(pending);
        std::printf("EXEC "
                    "{\"pc\":%u,\"fn\":%u,\"op\":%u,\"a_in\":%u,\"b_in\":%u,"
                    "\"c_in\":%u,\"accept\":%llu,\"commit\":%llu,\"latency\":%"
                    "llu,\"a_out\":%u,\"b_out\":%u,\"c_out\":%u}\n",
                    pc, fn, op, a, b, c, (unsigned long long)begin,
                    (unsigned long long)cycle,
                    (unsigned long long)(cycle - begin + 1), d.trace_a_o,
                    d.trace_b_o, d.trace_c_o);
        pending = false;
      }
      CHECK(!d.error_o);
      if (d.halted_o)
        return;
    }
    CHECK(false);
  }
};
int main(int argc, char **argv) {
  Verilated::commandArgs(argc, argv);
  CHECK(argc == 2 || (argc == 3 && std::string(argv[2]) == "--link-boot"));
  Sim s;
  s.load(argv[1], argc == 3);
  s.run();
}
