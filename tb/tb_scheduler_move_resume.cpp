// A valid MoveBit save bank restores the existing cursor, never re-decodes
// or commits another MOVE. Clock counts distinguish checkpoint execution
// (inclusive microwords) from first successor-byte acceptance (elapsed delta).
#include "Vt425_top.h"
#include "Vt425_top__Syms.h"
#include "Vt425_top___024root.h"
#include "verilated.h"
#include <cassert>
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
  d.load_widx_i = (a / 4) & 1023;
  d.load_data_i = v;
  edge(d);
  d.load_en_i = 0;
}
int main(int argc, char **argv) {
  Verilated::commandArgs(argc, argv);
  bool accurate = argc < 2 || atoi(argv[1]);
  for (int end = 0; end < 2; end++)
    for (int unaligned = 0; unaligned < 3; unaligned++)
      for (unsigned carry : {0u, 0x80000080u}) {
        Vt425_top d;
        d.memory_init_hold_i = 0;
        d.rst_i = 1;
        d.boot_iptr_i = 0x80000070;
        edge(d);
        for (unsigned a = 0x80000000; a < 0x80000070; a += 4)
          word(d, a, 0x80000000);
        const unsigned src =
                           unaligned == 2 ? 0x80001000 : 0x80000700 + unaligned,
                       dst = 0x80000780 + unaligned;
        word(d, 0x80000070, end ? 0x404040f3 : 0x4040f521);
        word(d, 0x80000200, 0x80802020);
        word(d, 0x80000500, 0x80000200);
        word(d, 0x80000504, 2);
        word(d, 0x8000002c, 0x80000601);
        word(d, 0x80000030, 0x80000200);
        word(d, 0x80000034, 16);
        word(d, 0x80000038, dst);
        word(d, 0x8000003c, src);
        word(d, 0x80000040, carry | 8);
        word(d, 0x80000044, 0x80000000);
        word(d, 0x80000048, src);
        word(d, 0x8000004c, dst);
        word(d, 0x80000050, 16);
        for (unsigned offset = 0; offset < 24; offset += 4) {
          unsigned data = 0;
          for (unsigned lane = 0; lane < 4; lane++)
            data |= (offset + lane) << (8 * lane);
          word(d, 0x80000700 + offset, data);
          word(d, 0x80000780 + offset, 0xffffffff);
        }
        d.rst_i = 0;
        d.eval();
        auto *r = d.rootp->t425_top;
        r->core__DOT__wdesc = 0x80000800;
        const unsigned old_a = end ? 0x80000500 : 0x12345678;
        r->core__DOT__areg = old_a;
        r->core__DOT__breg = 0x22334455;
        r->core__DOT__creg = 0x55667788;
        r->core__DOT__status_reg = carry;
        int accepted = -1, entry = -1, read = -1, successor = -1;
        unsigned commits = 0;
        std::map<unsigned, unsigned> bytes;
        for (int c = 0; c < 300; c++) {
          d.eval();
          if (accepted < 0 && r->core__DOT__state == 1 &&
              r->core__DOT__body_en && r->core__DOT__dec_op_ok &&
              r->core__DOT__dfn == 15 && r->core__DOT__op_now == (end ? 3 : 21))
            accepted = c;
          if (accepted >= 0 && r->core__DOT__state == 7 &&
              r->core__DOT__mv_resume && entry < 0) {
            entry = c;
            if (accurate && unaligned == 2)
              assert(!r->core__DOT__sched_move_entry_r);
            if (accurate && unaligned != 2) {
              assert(r->core__DOT__sched_move_entry_r);
              assert(!r->cpu_ram_re && !r->cpu_ram_fre &&
                     d.tmr_step_o == d.trace_valid_o);
            }
          }
          if (accepted >= 0 && read < 0 &&
              ((r->cpu_ram_addr == src && (r->cpu_ram_re || r->cpu_ram_fre)) ||
               (unaligned == 2 && r->cpu_mem_req && !r->cpu_mem_wr &&
                r->cpu_mem_addr == src)))
            read = c;
          if (accepted >= 0 && r->core__DOT__state == 1 &&
              r->core__DOT__body_en && r->core__DOT__dec_op_ok &&
              r->core__DOT__pc_now == 0x80000200) {
            successor = c;
            break;
          }
          edge(d);
          if (d.trace_valid_o) {
            commits++;
            assert(d.trace_fn_o == 15 && d.trace_op_o == (end ? 3 : 21));
            assert(d.trace_pc_o == 0x80000070);
            assert(d.trace_wptr_o == 0x80000800 && d.trace_a_o == old_a &&
                   d.trace_b_o == 0x22334455 && d.trace_c_o == 0x55667788);
          }
          if (d.wr_valid_o && d.wr_addr_o >= 0x80000780 &&
              d.wr_addr_o < 0x800007a0)
            for (unsigned lane = 0; lane < 4; lane++)
              if (d.wr_be_o & (1u << lane)) {
                unsigned address = (d.wr_addr_o & ~3u) + lane;
                assert(!bytes.count(address));
                bytes[address] = (d.wr_data_o >> (8 * lane)) & 255;
              }
        }
        assert(accepted >= 0 && entry >= 0 && read >= 0 && successor >= 0 &&
               commits == 1);
        assert(bytes.size() == 16);
        for (unsigned i = 0; i < 16; i++)
          assert(bytes[dst + i] == (unaligned == 2 ? 0 : i + unaligned));
        // Completion publishes the measured T425C destroyed B/C tails,
        // independently of the private cursors restored above. Sixteen bytes
        // touch the final word at +12 when aligned and +16 at offsets one/two.
        // The external source in case two is aligned despite its destination.
        const unsigned dst_tail = dst + (unaligned != 0 ? 16u : 12u);
        const unsigned src_tail = src + (unaligned == 1 ? 16u : 12u);
        assert(r->core__DOT__wdesc == 0x80000601 && r->core__DOT__areg == 16 &&
               r->core__DOT__breg == dst_tail && r->core__DOT__creg == src_tail &&
               r->core__DOT__status_reg == carry);
        if (accurate && unaligned != 2) {
          assert(entry - accepted + 1 == 20 + end);
          assert(read - accepted + 1 == 21 + end);
        }
        printf("MOVE opcode=%s unaligned=%d carry=%08x mode=%d entryDelta=%d "
               "entryInclusive=%d readDelta=%d readInclusive=%d oneCommit "
               "copied16\n",
               end ? "ENDP" : "STOPP", unaligned, carry, accurate,
               entry - accepted, entry - accepted + 1, read - accepted,
               read - accepted + 1);
      }
}
