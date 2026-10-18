// tb_timer.cpp - Verilator harness for the Phase 7 real-time timer clocks.
//
//   ./timer_sim --prog loop.bin --mem-base 0x80000070 --entry 0x80000070
//               --cycles 4000 --tick-period 20
//
// Built with -GSELF_TICK=0 so the core takes its timer tick from the external
// tick_i input instead of feeding back its own tmr_step_o. The harness pulses
// tick_i high for one reference-clock cycle in every `tick-period` cycles and
// runs a trivial loaded program (a tight self-loop) so the core is RUNNING,
// not idle. It then prints the exposed timer clocks:
//
//   TIMER cycles=<C> ticks=<T> hi=<H> lo=<L>
//
// tests/test_timer_rate.py asserts H ~= C/period and L ~= C/(64*period). With
// the clock advance centralised, the hi clock advances once per external tick
// regardless of the FSM state, so H == T. Before that fix the advance only
// happened on commit/move/idle cycles, so a running loop dropped most ticks
// and H fell far short - the test fails.

#include "Vt425_top.h"
#include "verilated.h"
#include "parallel_boot.h"
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <vector>
#include <map>
#include <cstdint>

int main(int argc, char **argv) {
    Verilated::commandArgs(argc, argv);

    const char *prog = nullptr;
    long mem_base = 0x80000070L;
    long entry = -1;
    long cycles = 4000;
    long tick_period = 20;

    for (int i = 1; i < argc; i++) {
        if (!strcmp(argv[i], "--prog") && i + 1 < argc) prog = argv[++i];
        else if (!strcmp(argv[i], "--mem-base") && i + 1 < argc) mem_base = strtol(argv[++i], nullptr, 0);
        else if (!strcmp(argv[i], "--entry") && i + 1 < argc) entry = strtol(argv[++i], nullptr, 0);
        else if (!strcmp(argv[i], "--cycles") && i + 1 < argc) cycles = atol(argv[++i]);
        else if (!strcmp(argv[i], "--tick-period") && i + 1 < argc) tick_period = atol(argv[++i]);
    }
    if (entry < 0) entry = mem_base;
    if (tick_period < 1) tick_period = 1;

    if (!prog || mem_base != 0x80000070L || entry != 0x80000070L || cycles < 1) {
        fprintf(stderr, "timer harness requires a MemStart program and positive cycles\n");
        return 2;
    }
    auto *m = new Vt425_top;
    ParallelBoot boot;
    boot.load(prog);
    m->clk_i = 0; m->rst_i = 1;
    boot.reset_inputs(*m);
    auto edge = [&]() {
        m->clk_i = 1; m->eval();
        m->clk_i = 0; m->eval();
        if (!m->rst_i) boot.observe(*m);
    };
    m->eval(); edge();
    m->rst_i = 0;
    long absolute_cycle = 0, ticks = 0;
    boot.run(*m, [&]() {
        m->tick_i = absolute_cycle % tick_period == 0;
        if (m->tick_i) ++ticks;
        edge();
        ++absolute_cycle;
    });
    printf("BOOT cycles=%ld ticks=%ld hi=%u lo=%u\n", absolute_cycle, ticks,
           m->timer_hi_o, m->timer_lo_o);

    // ---- run: one external tick pulse every tick_period reference cycles --
    uint32_t last_wptr = 0;
    bool have_wptr = false;
    unsigned long long commits = 0;
    std::map<uint32_t, long> worker_jump_cycles;
    for (long c = 0; c < cycles; c++) {
        int tick = ((absolute_cycle % tick_period) == 0) ? 1 : 0;
        m->tick_i = tick;
        if (tick) ticks++;
        edge();
        ++absolute_cycle;
        // These workers never explicitly store Wptr[-1]. A public write
        // there is the scheduler saving the outgoing process's Iptr. This
        // locates the timeslice itself, before next-process trace latency.
        if (m->wr_valid_o && have_wptr &&
            (last_wptr == 0x80000f00u || last_wptr == 0x80000e00u) &&
            m->wr_addr_o == last_wptr - 4) {
            printf("SLICE cycle=%ld ticks=%ld hi=%u wptr=%08x previous_jump_cycle=%ld\n",
                   absolute_cycle - 1, ticks, m->timer_hi_o, last_wptr,
                   worker_jump_cycles.count(last_wptr) ? worker_jump_cycles[last_wptr] : -1);
        }
        if (m->trace_valid_o) {
            ++commits;
            if (m->trace_fn_o == 0 &&
                (m->trace_wptr_o == 0x80000f00u || m->trace_wptr_o == 0x80000e00u))
                worker_jump_cycles[m->trace_wptr_o] = absolute_cycle - 1;
            // Scheduling itself has no trace record. Observe the first
            // committed instruction in each workspace through public ports.
            if (!have_wptr || last_wptr != m->trace_wptr_o) {
                printf("SWITCH cycle=%ld ticks=%ld hi=%llu commits=%llu "
                       "wptr=%08x pc=%08x fn=%x op=%08x a=%08x\n",
                       absolute_cycle - 1, ticks, (unsigned long long)m->timer_hi_o, commits,
                       m->trace_wptr_o, m->trace_pc_o, m->trace_fn_o,
                       m->trace_op_o, m->trace_a_o);
                last_wptr = m->trace_wptr_o;
                have_wptr = true;
            }
        }
        if (m->error_o) {
            fprintf(stderr, "CORE ERROR at cycle %ld\n", c);
            delete m;
            return 5;
        }
    }

    printf("TIMER cycles=%ld ticks=%ld hi=%llu lo=%llu\n",
           cycles, ticks,
           (unsigned long long)m->timer_hi_o,
           (unsigned long long)m->timer_lo_o);
    delete m;
    return 0;
}
