// tb_main.cpp - Verilator harness for Phase 1.
//
// Runs a DUT, records its instruction-commit trace as JSONL, optionally dumps
// the final memory image, and optionally records waves (.fst).
//
//   ./sim_main --trace-out rtl.jsonl --mem-out mem.json --max-cycles 1000 [--fst waves.fst]
//
// Exit codes: 0 = DUT signalled done, 3 = timeout.

#include "Vtb_stub.h"
#include "verilated.h"
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <map>
#include <string>
#include <cstdint>

#ifdef TRACE_FST
#include "verilated_fst.h"
#endif

static uint32_t s32(uint32_t v) { return v; }  // trace stores raw 32-bit values

int main(int argc, char **argv) {
    Verilated::commandArgs(argc, argv);

    const char *trace_out = nullptr;
    const char *mem_out = nullptr;
    const char *fst_out = nullptr;
    long max_cycles = 10000;

    for (int i = 1; i < argc; i++) {
        if (!strcmp(argv[i], "--trace-out") && i + 1 < argc) trace_out = argv[++i];
        else if (!strcmp(argv[i], "--mem-out") && i + 1 < argc) mem_out = argv[++i];
        else if (!strcmp(argv[i], "--fst") && i + 1 < argc) fst_out = argv[++i];
        else if (!strcmp(argv[i], "--max-cycles") && i + 1 < argc) max_cycles = atol(argv[++i]);
    }

    auto *m = new Vtb_stub;
#ifdef TRACE_FST
    VerilatedFstC *tfst = nullptr;
    if (fst_out) {
        tfst = new VerilatedFstC;
        m->trace(tfst, 99);
        tfst->open(fst_out);
    }
#endif

    std::map<uint32_t, uint32_t> mem;
    auto mem_read = [&](uint32_t a) -> uint32_t {
        auto it = mem.find(a);
        return it == mem.end() ? 0 : it->second;
    };

    m->clk = 0;
    m->reset = 1;
    m->mem_rdata = 0;
    m->eval();
    m->clk = 1;
    m->eval();      // posedge under reset
    m->reset = 0;   // release reset; DUT starts next cycle
#ifdef TRACE_FST
    if (tfst) tfst->dump(0);
#endif

    FILE *tr = trace_out ? fopen(trace_out, "w") : nullptr;
    bool timed_out = true;

    for (long cyc = 0; cyc < max_cycles; cyc++) {
        m->mem_rdata = mem_read(m->mem_addr);
#ifdef TRACE_FST
        if (tfst) tfst->dump(cyc + 1);
#endif
        m->clk = 1;
        m->eval();
        if (m->trace_valid && tr) {
            // a write committed this cycle: record it with old value
            std::string writes = "[]";
            char buf[128];
            if (m->mem_wr) {
                snprintf(buf, sizeof buf, "[[%u,%u,%u]]", s32(m->mem_addr),
                         mem_read(m->mem_addr), s32(m->mem_wdata));
                writes = buf;
            }
            fprintf(tr,
                    "{\"pc\":%u,\"fn\":%u,\"op\":%u,\"A\":%u,\"B\":%u,\"C\":%u,"
                    "\"Wptr\":%u,\"writes\":%s}\n",
                    s32(m->trace_pc), (unsigned)m->trace_fn, s32(m->trace_op),
                    s32(m->trace_a), s32(m->trace_b), s32(m->trace_c),
                    s32(m->trace_wptr), writes.c_str());
        }
        if (m->mem_wr) mem[m->mem_addr] = m->mem_wdata;
        if (m->done) { timed_out = false; break; }
        m->clk = 0;
        m->eval();
    }

    if (tr) fclose(tr);

    if (mem_out) {
        FILE *mf = fopen(mem_out, "w");
        if (mf) {
            fprintf(mf, "{");
            bool first = true;
            for (auto &kv : mem) {
                fprintf(mf, "%s\"%08x\": %u", first ? "" : ", ", kv.first, kv.second);
                first = false;
            }
            fprintf(mf, "}\n");
            fclose(mf);
        }
    }

#ifdef TRACE_FST
    if (tfst) { tfst->close(); delete tfst; }
#endif
    delete m;
    return timed_out ? 3 : 0;
}
