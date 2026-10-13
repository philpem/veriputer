#include "Vt425_top.h"
#include "Vt425_top__Syms.h"
#include "Vt425_top___024root.h"
#include "verilated.h"
#include <cstdio>
#include <cstdlib>
#include <map>

void edge(Vt425_top &d) {
  d.clk_i = 1;
  d.eval();
  d.clk_i = 0;
  d.eval();
}
void word(Vt425_top &d, unsigned a, unsigned v) {
  d.load_en_i = 1;
  d.load_widx_i = a / 4;
  d.load_data_i = v;
  edge(d);
  d.load_en_i = 0;
}
static void require(bool good, const char *what) {
  if (!good) {
    fprintf(stderr, "FAIL %s\n", what);
    exit(1);
  }
}

// STOPP from the high process restores all six slots, including zero ABC.
// Observe decode before the restored instruction can alter its registers.
static void check_restore(unsigned flags) {
  Vt425_top d;
  d.memory_init_hold_i = 0;
  d.rst_i = 1;
  d.boot_iptr_i = 0x80000070;
  edge(d);
  word(d, 0x80000070, 0xf521); // stopp
  word(d, 0x80000170, 0x40404040);
  word(d, 0x8000002c, 0x80000601);
  word(d, 0x80000030, 0x80000170);
  word(d, 0x80000034, 0);
  word(d, 0x80000038, 0);
  word(d, 0x8000003c, 0);
  word(d, 0x80000040, flags);
  d.rst_i = 0;
  d.eval();
  auto *r = d.rootp->t425_top;
  r->core__DOT__wdesc = 0x80000600;
  r->core__DOT__areg = 0x11111111;
  r->core__DOT__breg = 0x22222222;
  r->core__DOT__creg = 0x33333333;
  bool restored = false;
  for (int tick = 0; tick < 100; ++tick) {
    d.eval();
    if (r->core__DOT__body_en && r->core__DOT__state == 1 &&
        r->core__DOT__pc_now == 0x80000170) {
      require(r->core__DOT__wdesc == 0x80000601 && r->core__DOT__areg == 0 &&
                  r->core__DOT__breg == 0 && r->core__DOT__creg == 0 &&
                  r->core__DOT__status_reg == flags,
              "restore descriptor, continuation, zero registers and flags");
      restored = true;
      break;
    }
    edge(d);
  }
  require(restored, "restore reaches saved continuation");
  printf("Restore flags=%08x\n", flags);
}

int semantic_main() {
  check_restore(0);
  check_restore(0x80000080);
  for (int kind = 0; kind < 4; ++kind) {
    for (int queue = 0; queue < 4; ++queue) {
      Vt425_top d;
      d.memory_init_hold_i = 0;
      d.rst_i = 1;
      d.boot_iptr_i = 0x80000070;
      edge(d);
      // Prefix plus final opcode: DIV, MUL, SHL, MOVE.
      unsigned code = kind == 0   ? 0xfc22
                      : kind == 1 ? 0xf325
                      : kind == 2 ? 0xf124
                                  : 0xfa24;
      word(d, 0x80000070, code);
      word(d, 0x80000170, 0x40404040);
      word(d, 0x800003fc, 0x80000170);
      word(d, 0x80000020, 0x80000400);
      word(d, 0x80000800, 0x12345678);
      word(d, 0x80000804, 0x9abcdef0);
      word(d, 0x80000808, 0x01234567);
      word(d, 0x8000080c, 0x89abcdef);
      d.rst_i = 0;
      d.eval();
      auto *r = d.rootp->t425_top;
      r->core__DOT__wdesc = 0x80000601;
      r->core__DOT__status_reg = 0x80000080;
      r->core__DOT__areg = kind == 2 ? 32 : kind == 3 ? 16 : 3;
      r->core__DOT__breg = kind == 2 ? 1 : kind == 3 ? 0x80000900 : 100;
      r->core__DOT__creg = kind == 3 ? 0x80000800 : 0x13579bdf;
      if (queue) {
        r->core__DOT__fptr1 = 0x80000500;
        r->core__DOT__bptr1 = queue == 1 ? 0x80000500 : 0x80000700;
      }
      // tick is sampled before the active edge; commits immediately after.
      // A request one cycle after decode tests in-flight atomic arithmetic.
      bool reset_during_save = false;
      int decode = -1, commit = -1, req = -1, handler = -1, ack = -1;
      unsigned a = 0, b = 0, c = 0;
      std::map<unsigned, unsigned> saved;
      for (int tick = 0; tick < 250; tick++) {
        d.eval();
        // A fetched byte held for timing is not yet accepted by decode.
        bool dec = r->core__DOT__body_en && r->core__DOT__state == 1 &&
                   r->core__DOT__dec_op_ok;
        if (dec && r->core__DOT__pc_now == 0x80000071 && decode < 0)
          decode = tick;
        if (decode >= 0 && req < 0 && tick > decode) {
          req = tick;
          r->core__DOT__event_arm_r = 1;
          r->core__DOT__event_waiting_r = 1;
          r->core__DOT__event_pri_r = 0;
          d.eventreq_i = 1;
          d.eval();
        }
        if (dec && r->core__DOT__pc_now == 0x80000170) {
          handler = tick;
          break;
        }
        if (queue == 3 && r->core__DOT__state == 14 &&
            r->core__DOT__save_cnt == 2) {
          d.rst_i = 1;
          edge(d);
          require(
              r->core__DOT__state == 0 && r->core__DOT__save_cnt == 0 &&
                  !d.wr_valid_o && !r->core__DOT__ram_wr_o &&
                  !r->core__DOT__event_waiting_r,
              "reset during SaveRegisters clears control and write enables");
          reset_during_save = true;
          printf("ResetDuringSave kind=%d\n", kind);
          break;
        }
        edge(d);
        if (d.wr_valid_o && d.wr_addr_o >= 0x8000002c &&
            d.wr_addr_o <= 0x80000050)
          saved[d.wr_addr_o] = d.wr_data_o;
        if (d.eventack_o && ack < 0)
          ack = tick;
        if (d.trace_valid_o && d.trace_pc_o == 0x80000070 && commit < 0) {
          commit = tick;
          a = d.trace_a_o;
          b = d.trace_b_o;
          c = d.trace_c_o;
        }
      }
      if (queue == 3) {
        require(reset_during_save && handler == -1,
                "mid-save reset must precede handler entry");
        continue;
      }
      require(decode >= 0 && req == decode + 1 && handler > req && ack >= req,
              "event accepted and handler reached");
      require(r->core__DOT__wdesc == 0x80000400, "handler workspace installed");
      require(r->core__DOT__status_reg == 0x80000080,
              "handler retains error/halt flags only");
      // Missing writes must fail even when their expected register value is
      // zero.
      for (unsigned slot = 0x8000002c; slot <= 0x80000040; slot += 4) {
        require(saved.count(slot) == 1, "every base save slot written");
      }
      if (kind == 3) {
        for (unsigned slot = 0x80000044; slot <= 0x80000050; slot += 4) {
          require(saved.count(slot) == 1,
                  "every move cursor save slot written");
        }
      }
      require(saved[0x8000002c] == 0x80000601, "saved workspace descriptor");
      if (kind != 3) {
        require(commit > decode && commit < handler,
                "arithmetic commit before handler");
        require(a == (kind == 0   ? 33u
                      : kind == 1 ? 300u
                                  : 0u) &&
                    b == 0x13579bdf && c == (kind == 0 ? 1u : 0x13579bdf),
                "arithmetic architectural result");
        require(saved[0x80000030] == 0x80000072 && saved[0x80000034] == a &&
                    saved[0x80000038] == b && saved[0x8000003c] == c,
                "saved arithmetic continuation and atomic registers");
        require(saved[0x80000040] == 0x80000080, "saved flags");
      } else {
        require(saved[0x80000040] & 8, "move bit saved");
        require(saved[0x8000004c] >= 0x80000900 &&
                    saved[0x8000004c] <= 0x80000910,
                "saved move destination cursor");
        require(saved[0x80000048] - 0x80000800 ==
                    saved[0x8000004c] - 0x80000900,
                "move cursors agree");
        require(saved[0x80000050] + saved[0x80000048] - 0x80000800 == 16,
                "move remaining length");
      }
      printf("Event%s queue=%d decode=%d commit=%d request=%d ack=%d "
             "handler=%d response=%d\n",
             kind == 0   ? "DIV"
             : kind == 1 ? "MUL"
             : kind == 2 ? "SHL32"
                         : "MOVE",
             queue, decode, commit, req, ack, handler, handler - req);
      d.rst_i = 1;
      edge(d);
      require(r->core__DOT__event_waiting_r == 0 && r->core__DOT__save_cnt == 0,
              "reset clears event/save controller");
    }
  }
  return 0;
}

int measured_cases(int accurate) {
  for (int k = 0; k < 14; k++) {
    Vt425_top d;
    d.memory_init_hold_i = 0;
    d.rst_i = 1;
    d.boot_iptr_i = 0x80000070;
    edge(d);
    unsigned op = k >= 10  ? 0xf923
                  : k == 9 ? 0xf124
                  : k == 8 ? 0xfc22
                  : k == 7 ? 0x40404040
                  : k == 3 ? 0xf923
                  : k == 4 ? 0xfd
                  : k >= 5 ? 0xf3
                           : 0xf521;
    word(d, 0x80000070, op);
    word(d, 0x80000170, 0x40404040);
    word(d, 0x800003fc, 0x80000170);
    word(d, 0x800003f8, 0x80000500);
    word(d, 0x800005fc, 0x80000170);
    word(d, 0x80000300, 0x80000170);
    word(d, 0x80000304, k == 5 ? 2 : 1);
    word(d, 0x80000020, 0x80000400);
    word(d, 0x8000002c, 0x80000601);
    word(d, 0x80000030, 0x80000170);
    word(d, 0x80000034, 1);
    word(d, 0x80000038, 2);
    word(d, 0x8000003c, 3);
    word(d, 0x80000040, 0);
    d.rst_i = 0;
    d.eval();
    auto *r = d.rootp->t425_top;
    r->core__DOT__wdesc = k == 2 || k >= 12 ? 0x80000600 : 0x80000601;
    r->core__DOT__areg = k >= 10  ? (k < 12 ? 0x80000401 : 0x80000400)
                         : k == 9 ? 32
                         : k == 8 ? 3
                         : k >= 5 ? 0x80000300
                                  : 0x80000400;
    r->core__DOT__breg = k == 9 ? 1 : k == 8 ? 100 : 0xff;
    if (k == 0 || k == 1 || k == 5) {
      r->core__DOT__fptr1 = 0x80000400;
      r->core__DOT__bptr1 = k == 1 ? 0x80000500 : 0x80000400;
    }
    if (k == 11) {
      r->core__DOT__fptr1 = 0x80000500;
      r->core__DOT__bptr1 = 0x80000500;
    }
    if (k == 13) {
      r->core__DOT__fptr0 = 0x80000500;
      r->core__DOT__bptr0 = 0x80000500;
    }
    long begin = -1, commit = -1, target = -1, ack = -1, req = -1;
    for (int c = 0; c < 120; c++) {
      d.eval();
      if ((k == 8 || k == 9) && begin >= 0 && req < 0 &&
          r->core__DOT__state != 1) {
        req = c;
        r->core__DOT__event_arm_r = 1;
        r->core__DOT__event_waiting_r = 1;
        r->core__DOT__event_pri_r = 0;
        d.eventreq_i = 1;
        d.eval();
      }
      if (k == 7 && r->core__DOT__state == 1 && begin < 0) {
        begin = c;
        req = c;
        r->core__DOT__event_arm_r = 1;
        r->core__DOT__event_waiting_r = 1;
        r->core__DOT__event_pri_r = 0;
        d.eventreq_i = 1;
        d.eval();
      }
      // A fetched byte held for timing is not yet accepted by decode.
      bool dec = r->core__DOT__body_en && r->core__DOT__state == 1 &&
                 r->core__DOT__dec_op_ok;
      if (dec &&
          r->core__DOT__pc_now ==
              (k >= 8 || k == 3 || k < 3 ? 0x80000071 : 0x80000070) &&
          begin < 0)
        begin = c;
      if (dec && r->core__DOT__pc_now == (k == 4    ? 0x80000071
                                          : k >= 10 ? 0x80000072
                                                    : 0x80000170)) {
        target = c;
        break;
      }
      edge(d);
      if (d.eventack_o && ack < 0)
        ack = c;
      if (d.trace_valid_o && commit < 0)
        commit = c;
    }
    // Recovered Rev-C paths: active preemption and ordinary low restore
    // are both 18 periods; native mode retains accelerated 10/11 costs.
    if (k == 2 || k == 3) {
      require(target - begin == (accurate ? 18 : (k == 2 ? 11 : 10)),
              "STOPP restore / RUNP preemption match their selected path budgets");
    }
    if (k == 2)
      require(r->core__DOT__wdesc == 0x80000601 && r->core__DOT__areg == 1 &&
                  r->core__DOT__breg == 2 && r->core__DOT__creg == 3,
              "STOPP high restores low saved context");
    if (k == 3)
      require(r->core__DOT__wdesc == 0x80000400, "RUNP activates high process");
    if (k == 4)
      require(r->core__DOT__fptr1 == 0x80000400 &&
                  r->core__DOT__bptr1 == 0x80000400,
              "STARTP queues child");
    if (k == 5)
      require(r->core__DOT__wdesc == 0x80000401, "ENDP count2 switches queue");
    if (k == 6)
      require(r->core__DOT__wdesc == 0x80000301, "ENDP count1 joins parent");
    if (k == 0 || k == 1) {
      require(r->core__DOT__wdesc == 0x80000401,
              "STOPP dequeues low successor");
      require(r->core__DOT__fptr1 == (k == 0 ? 0x80000000u : 0x80000500u),
              "STOPP preserves remaining queue link");
    }
    if (k >= 10) {
      const unsigned expected_front =
          (k == 11 || k == 13) ? 0x80000500 : 0x80000400;
      require((k < 12 ? r->core__DOT__fptr1 : r->core__DOT__fptr0) ==
                      expected_front &&
                  (k < 12 ? r->core__DOT__bptr1 : r->core__DOT__bptr0) ==
                      0x80000400,
              "RUNP enqueue preserves front and replaces back");
    }
    if (k >= 10)
      require(r->core__DOT__areg == (k < 12 ? 0x80000401 : 0x80000400),
              "RUNP enqueue preserves registers");
    printf("k%d accepted=%ld commit=%ld first-target-decode=%ld "
           "inclusive-latency=%ld gap=%ld ack=%ld boundary-to-target=%ld "
           "request=%ld request-to-target=%ld\n",
           k, begin, commit, target, commit - begin + 1, target - commit, ack,
           target - begin, req, target - req);
  }
  return 0;
}

// Reserved-bank targets retain the ordinary routed memory handshake.
static void check_fallback(bool activating) {
  Vt425_top d;
  d.memory_init_hold_i = 0;
  d.rst_i = 1;
  d.boot_iptr_i = 0x80000070;
  edge(d);
  word(d, 0x80000070, activating ? 0xf923 : 0xf521);
  word(d, 0x8000005c, 0x80000170);
  word(d, 0x80000170, 0x40404040);
  word(d, 0x8000002c, 0x80000601);
  word(d, 0x80000030, 0x80000170);
  word(d, 0x80000034, 0);
  word(d, 0x80000038, 0);
  word(d, 0x8000003c, 0);
  word(d, 0x80000040, 0x80000080);
  d.rst_i = 0;
  d.eval();
  auto *r = d.rootp->t425_top;
  r->core__DOT__wdesc = activating ? 0x80000601 : 0x80000060;
  r->core__DOT__areg = 0x80000060;
  r->core__DOT__breg = 0x12345678;
  r->core__DOT__creg = 0x87654321;
  r->core__DOT__status_reg = 0x80000080;
  bool reached = false, saw_fallback = false;
  for (int tick = 0; tick < 120; ++tick) {
    d.eval();
    if (activating && r->core__DOT__state == 14 &&
        r->core__DOT__save_cnt == 5) {
      require(!r->core__DOT__act_fast_read,
              "bank Iptr cannot use user-RAM fast read");
      saw_fallback = true;
    }
    if (!activating && r->core__DOT__state == 1 &&
        r->core__DOT__pc_now == 0x80000071) {
      require(!r->core__DOT__stop_fast_write,
              "bank workspace cannot use user-RAM fast write");
      saw_fallback = true;
    }
    if (r->core__DOT__body_en && r->core__DOT__state == 1 &&
        r->core__DOT__pc_now == 0x80000170) {
      require(r->core__DOT__wdesc == (activating ? 0x80000060u : 0x80000601u),
              "fallback installs expected workspace");
      require(r->core__DOT__status_reg == 0x80000080,
              "fallback preserves flags");
      require(r->core__DOT__areg == (activating ? 0x80000060u : 0u) &&
                  r->core__DOT__breg == (activating ? 0x12345678u : 0u) &&
                  r->core__DOT__creg == (activating ? 0x87654321u : 0u),
              "fallback preserves activation or restores zero registers");
      reached = true;
      break;
    }
    edge(d);
  }
  require(reached && saw_fallback, "routed fallback reaches continuation");
  printf("Fallback %s PASS\n", activating ? "RUNP" : "STOPP");
}

// Reset after the last SaveW edge must invalidate its fire-and-forget read.
static void check_reset_activation() {
  Vt425_top d;
  d.memory_init_hold_i = 0;
  d.rst_i = 1;
  d.boot_iptr_i = 0x80000070;
  edge(d);
  word(d, 0x80000070, 0xf923);
  word(d, 0x800003fc, 0x80000170);
  d.rst_i = 0;
  d.eval();
  auto *r = d.rootp->t425_top;
  r->core__DOT__wdesc = 0x80000601;
  r->core__DOT__areg = 0x80000400;
  bool reset = false;
  for (int tick = 0; tick < 100; ++tick) {
    d.eval();
    if (r->core__DOT__state == 13 && r->core__DOT__act_fast_r) {
      d.rst_i = 1;
      edge(d);
      require(!r->core__DOT__act_fast_r && !d.trace_valid_o && !d.wr_valid_o,
              "reset invalidates fast activation and commit metadata");
      reset = true;
      break;
    }
    edge(d);
  }
  require(reset, "reset test reaches pending fast activation");
  printf("ResetFastActivation PASS\n");
}

static void check_boot_hold() {
  Vt425_top d;
  d.memory_init_hold_i = 0;
  d.rst_i = 1;
  d.boot_en_i = 1;
  d.boot_iptr_i = 0x80000070;
  edge(d);
  word(d, 0x80000070, 0xf521);
  d.rst_i = 0;
  for (int tick = 0; tick < 20; ++tick) {
    edge(d);
    auto *r = d.rootp->t425_top;
    require(r->core__DOT__state == 0 && !d.trace_valid_o &&
                !r->core__DOT__act_fast_read &&
                !r->core__DOT__stop_fast_write && !d.wr_valid_o,
            "boot receiver ownership blocks scheduler execution and stores");
  }
  printf("BootHold PASS\n");
}
int main(int argc, char **argv) {
  check_boot_hold();
  check_reset_activation();
  check_fallback(false);
  check_fallback(true);
  semantic_main();
  return measured_cases(argc > 1 ? atoi(argv[1]) : 0);
}
