// Scheduler subcase measurement through real decode, ports and dispatcher.
// Prefix acceptance, final-opcode acceptance, trace commit, and first successor
// BYTE acceptance are separate clocks. Successor code deliberately starts with
// pfix0: measuring its final instruction would add another two prefix clocks.
#include "Vt425_top.h"
#include "Vt425_top__Syms.h"
#include "Vt425_top___024root.h"
#include "verilated.h"
#include "scheduler_boot.h"
#include <cstdio>
#include <cstdlib>
#include <map>
#include <string>
#include <vector>

using U32 = unsigned;
constexpr U32 kCode = 0x80000070, kTarget = 0x80000200;
constexpr U32 kNone = 0x80000000, kMain = 0x80000600;
constexpr U32 kChild = 0x80000700, kRecord = 0x80000300;
constexpr U32 kSavedLow = 0x80000a01, kFlags = 0x80000080;
constexpr U32 kFirst[2] = {0x80000400, 0x80000800};
constexpr U32 kSecond[2] = {0x80000500, 0x80000900};

void require(bool ok, const char *message) {
  if (!ok) {
    std::fprintf(stderr, "FAIL %s\n", message);
    std::exit(1);
  }
}
void edge(Vt425_top &d) {
  d.clk_i = 1;
  d.eval();
  d.clk_i = 0;
  d.eval();
}
struct Case {
  const char *op;
  int priority, target_priority, queue, low_queue, count;
  bool saved_none, idle;
};
struct Write {
  U32 addr, old_value, new_value;
};
struct Trace {
  U32 pc, fn, op, a, b, c, wptr;
};
void put_byte(std::map<U32, U32> &image, U32 addr, U32 byte) {
  U32 word = addr & ~3u, shift = (addr & 3u) * 8;
  image[word] = (image[word] & ~(255u << shift)) | (byte << shift);
}
void seed_queue(std::map<U32, U32> &image, int priority, int count) {
  image[kFirst[priority] - 4] = kTarget;
  image[kSecond[priority] - 4] = kTarget;
  image[kFirst[priority] - 8] = kSecond[priority];
}
void print_trace(const Trace &t, const std::vector<Write> &writes) {
  std::printf("\"trace\":{\"pc\":%u,\"fn\":%u,\"op\":%u,\"A\":%u,\"B\":%u,"
              "\"C\":%u,\"Wptr\":%u,\"writes\":[",
              t.pc, t.fn, t.op, t.a, t.b, t.c, t.wptr);
  bool first = true;
  for (const auto &w : writes) {
    std::printf("%s[%u,%u,%u]", first ? "" : ",", w.addr, w.old_value,
                w.new_value);
    first = false;
  }
  std::printf("]}");
}
void run_case(const Case &test, int mode, int alignment, int extra_prefixes,
              U32 flags, int alias) {
  const std::string op(test.op);
  const bool start = op == "STARTP", run = op == "RUNP";
  const bool stop = op == "STOPP", end = op == "ENDP";
  const U32 secondary = start ? 0x0d : run ? 0x39 : stop ? 0x15 : 0x03;
  std::vector<U32> bytes(extra_prefixes, 0x20);
  if (secondary >= 16)
    bytes.push_back(0x20 | (secondary >> 4));
  bytes.push_back(0xf0 | (secondary & 15));
  const U32 final_pc = kCode + 4 + alignment;
  const U32 instruction_pc = final_pc + 1 - bytes.size();
  const U32 next_pc = final_pc + 1;
  const U32 descriptor = test.idle ? kNone | 1 : kMain | test.priority;
  const U32 record = alias == 1 ? (final_pc & ~3u) - 4 : (final_pc & ~3u);
  const U32 target = alias == 2   ? (final_pc & ~3u) + 4
                     : alias == 3 ? 0x800002f3
                                  : kTarget;
  const U32 input_a = start ? kChild
                      : run ? kChild | test.target_priority
                      : end ? record
                            : 0x10203040;
  const U32 input_b = start ? kTarget - next_pc : 0x11223344;
  const U32 input_c = 0x55667788;
  int queue_sizes[2] = {0, 0};
  const int queue_priority = run ? test.target_priority : test.priority;
  queue_sizes[queue_priority] = test.queue;
  if (test.priority == 0 && !run && !start)
    queue_sizes[1] = test.low_queue;
  U32 fronts[2], backs[2];
  std::map<U32, U32> image;
  image[kCode] = image[kCode + 4] = image[kCode + 8] = image[kCode + 12] =
      0x80808080;
  for (unsigned i = 0; i < bytes.size(); ++i)
    put_byte(image, instruction_pc + i, bytes[i]);
  put_byte(image, next_pc, 0x20);
  put_byte(image, next_pc + 1, 0x20);
  put_byte(image, next_pc + 2, 0x80);
  image[kTarget] = 0x80802020;
  image[kChild - 4] = kTarget;
  image[kMain - 4] = 0xabcdef01;
  // ENDP nonlast count aliases the executing word (1), or its prefetched
  // successor word (2). Last ENDP Iptr aliases the opcode word (3).
  if (alias == 1) {
    image[record] = target;
  } else if (alias == 2) {
    image[record + 4] = 0x80802020;
  } else {
    image[record] = target; // target low byte F3 is the accepted ENDP opcode.
    image[record + 4] = 1;
    put_byte(image, target, 0x20);
    put_byte(image, target + 1, 0x20);
    put_byte(image, target + 2, 0x80);
  }
  image[kFirst[test.priority] - 4] = target;
  image[0x8000002c] = test.saved_none ? kNone | 1 : kSavedLow;
  image[0x80000030] = kTarget;
  image[0x80000034] = image[0x80000038] = image[0x8000003c] = 0;
  image[0x80000040] = flags;
  for (int pri = 0; pri < 2; ++pri) {
    seed_queue(image, pri, queue_sizes[pri]);
    fronts[pri] = queue_sizes[pri] ? kFirst[pri] : kNone;
    backs[pri] = queue_sizes[pri] == 2 ? kSecond[pri] : fronts[pri];
  }
  image[kFirst[test.priority] - 4] = target;
  const auto initial_image = image;
  const U32 entry_pc = alias == 2 ? kCode : instruction_pc;
  const auto fixture_path=scheduler_fixture::image(initial_image,descriptor,input_a,input_b,input_c,
                                                   flags,fronts,backs,entry_pc);
  Vt425_top d;
  ParallelBoot boot;
  boot.load(fixture_path.c_str());d.rst_i=1;boot.reset_inputs(d);edge(d);
  d.rst_i=0;d.eval();
  auto clock=[&](){edge(d);if(!d.rst_i)boot.observe(d);};
  boot.run(d,clock);
  auto *r=d.rootp->t425_top;
  bool ready=false, saw_setup=false;
  for(unsigned guard=0;guard<10000;guard++) {
    d.eval();
    if(r->core__DOT__state==1 && r->core__DOT__pc_now>=0x80000c00u &&
       r->core__DOT__pc_now<0x80000f00u)saw_setup=true;
    if(saw_setup && r->core__DOT__state==1 && r->core__DOT__body_en &&
       r->core__DOT__dec_op_ok && r->core__DOT__pc_now==entry_pc){ready=true;break;}
    clock();require(!d.error_o,"software scheduler setup must execute");
  }
  require(ready,"setup reaches exact measured entry");
  require(r->core__DOT__wdesc==descriptor && r->core__DOT__areg==input_a &&
          r->core__DOT__breg==input_b && r->core__DOT__creg==input_c,
          "software establishes scheduler input registers");
  require(r->core__DOT__status_reg==flags && r->core__DOT__fptr0==fronts[0] &&
          r->core__DOT__bptr0==backs[0] && r->core__DOT__fptr1==fronts[1] &&
          r->core__DOT__bptr1==backs[1],"software establishes flags and queues");
  const bool activate =
      (run && test.priority == 1 && (!test.target_priority || test.idle)) ||
      (start && test.idle);
  const bool own_successor = start && !test.idle || run && !activate;
  const bool restores = (stop || end && test.count != 1) &&
                        test.priority == 0 && test.queue == 0 &&
                        !test.saved_none;
  const bool no_successor =
      (stop || end && test.count != 1) && test.queue == 0 &&
      (test.priority == 1 || test.saved_none && test.low_queue == 0);
  const U32 successor_pc = own_successor ? next_pc : target;
  int first_byte = -1, accepted = -1, commit = -1, successor = -1,
      terminal = -1;
  int prefixes = 0, opcode_records = 0;
  bool overlapping_prefetch = false;
  Trace trace{};
  std::vector<Write> writes;
  for (int tick = 0; tick < 1000; ++tick) {
    d.eval();
    const bool byte_accepted = r->core__DOT__body_en &&
                               r->core__DOT__state == 1 &&
                               r->core__DOT__dec_op_ok;
    if (byte_accepted && r->core__DOT__pc_now == instruction_pc &&
        first_byte < 0)
      first_byte = tick;
    if (byte_accepted && r->core__DOT__pc_now >= instruction_pc &&
        r->core__DOT__pc_now < final_pc)
      ++prefixes;
    if (byte_accepted && r->core__DOT__pc_now == final_pc && accepted < 0)
      accepted = tick;
    if (accepted >= 0 && byte_accepted &&
        r->core__DOT__pc_now == successor_pc) {
      successor = tick;
      const U32 expected_byte =
          (image[successor_pc & ~3u] >> ((successor_pc & 3u) * 8)) & 255u;
      require(r->core__DOT__dbyte == expected_byte,
              "successor accepts updated memory byte, not stale cached data");
      break;
    }
    if (accepted >= 0 && d.halted_o) {
      terminal = tick;
      break;
    }
    const bool has_prefetch =
        (r->core__DOT__pf_valid && r->core__DOT__pf_addr == (target & ~3u)) ||
        (r->core__DOT__mem_busy && r->core__DOT__mem_pf &&
         r->core__DOT__mem_xaddr == (target & ~3u));
    clock();
    if (accepted >= 0 && d.wr_valid_o) {
      const U32 address = d.wr_addr_o;
      if (address == (target & ~3u))
        overlapping_prefetch |= has_prefetch;
      writes.push_back({address, image[address], d.wr_data_o});
      image[address] = d.wr_data_o;
    }
    if (d.trace_valid_o && d.trace_pc_o == instruction_pc) {
      ++opcode_records;
      commit = tick;
      trace = {d.trace_pc_o, d.trace_fn_o, d.trace_op_o,  d.trace_a_o,
               d.trace_b_o,  d.trace_c_o,  d.trace_wptr_o};
    }
  }
  require(first_byte >= 0 && accepted >= first_byte &&
              prefixes == int(bytes.size()) - 1,
          "every prefix and final opcode accepted once");
  require(opcode_records == 1 && commit >= accepted,
          "exactly one architectural scheduler trace record");
  require(no_successor ? terminal >= accepted && successor < 0
                       : successor > accepted && terminal < 0,
          "expected successor byte or genuine no-process halt");
  require(trace.fn == 15 && trace.op == secondary,
          "trace identifies scheduling opcode");
  require(trace.a == input_a && trace.b == input_b && trace.c == input_c,
          "scheduler trace preserves ABC");
  if (restores)
    require(r->core__DOT__areg == 0 && r->core__DOT__breg == 0 &&
                r->core__DOT__creg == 0,
            "six-slot restore installs zero registers");
  else
    require(r->core__DOT__areg == input_a && r->core__DOT__breg == input_b &&
                r->core__DOT__creg == input_c,
            "non-restore scheduler path preserves ABC");
  require(r->core__DOT__status_reg == flags,
          "Error/Halt flags survive scheduler dispatch");
  std::printf("{\"alias\":%d,\"overlapping_prefetch\":%d,\"op\":\"%s\","
              "\"mode\":%d,\"priority\":%d,\"target_priority\":%"
              "d,\"queue\":%d,\"low_queue\":%d,\"count\":%d,\"saved_none\":%d,"
              "\"synthetic_idle\":%d,\"alignment\":%d,\"extra_prefixes\":%d,"
              "\"instruction_pc\":%u,\"final_pc\":%u,\"successor_pc\":%u,"
              "\"first_byte\":%d,\"accepted\":%d,\"commit\":%d,\"successor\":%"
              "d,\"terminal\":%d,\"prefixes\":%d,\"input\":[%u,%u,%u,%u,%u],"
              "\"queues\":[[%u,%u],[%u,%u]],\"final\":[%u,%u,%u,%u,%u],\"final_"
              "queues\":[[%u,%u],[%u,%u]],\"seed\":[",
              alias, overlapping_prefetch, test.op, mode, test.priority,
              test.target_priority, test.queue, test.low_queue, test.count,
              test.saved_none, test.idle, alignment, extra_prefixes,
              instruction_pc, final_pc, successor_pc, first_byte, accepted,
              commit, successor, terminal, prefixes, input_a, input_b, input_c,
              descriptor, flags, fronts[0], backs[0], fronts[1], backs[1],
              r->core__DOT__areg, r->core__DOT__breg, r->core__DOT__creg,
              r->core__DOT__wdesc, r->core__DOT__status_reg,
              r->core__DOT__fptr0, r->core__DOT__bptr0, r->core__DOT__fptr1,
              r->core__DOT__bptr1);
  bool first = true;
  for (const auto &word : initial_image) {
    std::printf("%s[%u,%u]", first ? "" : ",", word.first, word.second);
    first = false;
  }
  std::printf("],");
  print_trace(trace, writes);
  std::printf("}\n");
}
int main(int argc, char **argv) {
  const int mode = argc > 1 ? std::atoi(argv[1]) : 0;
  for (int alias = 1; alias <= 3; ++alias)
    for (int alignment = 0; alignment < (alias == 3 ? 1 : 4); ++alignment)
      for (U32 flags : {0u, kFlags}) {
        Case test{"ENDP", 1, 1, 1, 0, alias == 3 ? 1 : 2, false, false};
        run_case(test, mode, alignment, 0, flags, alias);
      }
  return 0;
}
