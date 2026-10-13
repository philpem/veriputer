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
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <vector>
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

    auto *m = new Vt425_top;
    m->memory_init_hold_i = 0;

    m->boot_iptr_i = (uint32_t)entry;
    m->boot_en_i = 0;
    m->bootfromrom_i = 0;
    m->analyse_i = 0;
    m->errorin_i = 0;
    m->eventreq_i = 0;
    m->tick_i = 0;

    // ---- load image via the load port (core held in reset) ----
    std::vector<uint32_t> image;
    if (prog) {
        FILE *f = fopen(prog, "rb");
        if (!f) { fprintf(stderr, "cannot open %s\n", prog); return 2; }
        std::vector<uint8_t> bytes;
        uint8_t buf[4096];
        size_t n;
        while ((n = fread(buf, 1, sizeof buf, f)) > 0) bytes.insert(bytes.end(), buf, buf + n);
        fclose(f);
        bytes.resize((bytes.size() + 3) & ~(size_t)3, 0);
        for (size_t i = 0; i < bytes.size(); i += 4)
            image.push_back((uint32_t)bytes[i] | ((uint32_t)bytes[i + 1] << 8) |
                            ((uint32_t)bytes[i + 2] << 16) | ((uint32_t)bytes[i + 3] << 24));
    }
    m->clk_i = 0;
    m->rst_i = 1;
    m->load_en_i = 0;
    m->eval();
    // timer queue heads -> NotProcess.p before the image, as tb_t425 does
    for (int ti = 0; ti < 2; ti++) {
        m->load_en_i = 1;
        m->load_widx_i = (int)((0x80000024u / 4) + ti);
        m->load_data_i = 0x80000000u;
        m->clk_i = 1; m->eval();
        m->clk_i = 0; m->eval();
    }
    m->load_en_i = 0;
    for (size_t i = 0; i < image.size(); i++) {
        m->load_en_i = 1;
        m->load_widx_i = (int)((mem_base / 4) + i);
        m->load_data_i = image[i];
        m->clk_i = 1; m->eval();
        m->clk_i = 0; m->eval();
    }
    m->load_en_i = 0;
    m->rst_i = 0;   // release reset; core fetches from entry next cycle

    // ---- run: one external tick pulse every tick_period reference cycles --
    long ticks = 0;
    uint32_t last_wptr = 0;
    bool have_wptr = false;
    unsigned long long commits = 0;
    for (long c = 0; c < cycles; c++) {
        int tick = ((c % tick_period) == 0) ? 1 : 0;
        m->tick_i = tick;
        if (tick) ticks++;
        m->clk_i = 1; m->eval();
        m->clk_i = 0; m->eval();
        if (m->trace_valid_o) {
            ++commits;
            // Scheduling itself has no trace record. Observe the first
            // committed instruction in each workspace through public ports.
            if (!have_wptr || last_wptr != m->trace_wptr_o) {
                printf("SWITCH cycle=%ld ticks=%ld hi=%llu commits=%llu "
                       "wptr=%08x pc=%08x fn=%x op=%08x a=%08x\n",
                       c, ticks, (unsigned long long)m->timer_hi_o, commits,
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
