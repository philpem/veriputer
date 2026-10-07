// tb_t425.cpp - Verilator harness for the Phase 2a core (t425_top).
//
//   ./t425_top_sim --mem-load prog.bin --mem-base 0x80000000
//                  --max-instructions N --max-cycles M
//                  --trace-out rtl.jsonl --mem-out mem.json [--fst waves.fst]
//
// Loads the program image into on-chip RAM via the load port, runs the core,
// and records the commit trace. Write-channel pulses are collected between
// commits; old values come from a software mirror of the RAM (kept in lockstep
// with every write the core issues).
//
// Exit codes: 0 = N instructions committed, 3 = cycle timeout,
//             5 = core fatal error (unimplemented op / bad address).

#include "Vt425_top.h"
#include "verilated.h"
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <map>
#include <string>
#include <vector>
#include <cstdint>

#ifdef TRACE_FST
#include "verilated_fst.h"
#endif

int main(int argc, char **argv) {
    Verilated::commandArgs(argc, argv);

    const char *mem_load = nullptr;
    const char *trace_out = nullptr;
    const char *mem_out = nullptr;
    const char *fst_out = nullptr;
    long mem_base = 0x80000000L;
    long max_instructions = 100;
    long max_cycles = 100000;

    for (int i = 1; i < argc; i++) {
        if (!strcmp(argv[i], "--mem-load") && i + 1 < argc) mem_load = argv[++i];
        else if (!strcmp(argv[i], "--mem-base") && i + 1 < argc) mem_base = strtol(argv[++i], nullptr, 0);
        else if (!strcmp(argv[i], "--max-instructions") && i + 1 < argc) max_instructions = atol(argv[++i]);
        else if (!strcmp(argv[i], "--max-cycles") && i + 1 < argc) max_cycles = atol(argv[++i]);
        else if (!strcmp(argv[i], "--trace-out") && i + 1 < argc) trace_out = argv[++i];
        else if (!strcmp(argv[i], "--mem-out") && i + 1 < argc) mem_out = argv[++i];
        else if (!strcmp(argv[i], "--fst") && i + 1 < argc) fst_out = argv[++i];
    }

    auto *m = new Vt425_top;
#ifdef TRACE_FST
    VerilatedFstC *tfst = nullptr;
    if (fst_out) {
        tfst = new VerilatedFstC;
        m->trace(tfst, 99);
        tfst->open(fst_out);
    }
#endif

    // software mirror of the on-chip RAM (old values + final image)
    std::map<uint32_t, uint32_t> mirror;

    // ---- load image via the load port (core held in reset) ----
    std::vector<uint32_t> image;
    if (mem_load) {
        FILE *f = fopen(mem_load, "rb");
        if (!f) { fprintf(stderr, "cannot open %s\n", mem_load); return 2; }
        std::vector<uint8_t> bytes;
        uint8_t buf[4096];
        size_t n;
        while ((n = fread(buf, 1, sizeof buf, f)) > 0) bytes.insert(bytes.end(), buf, buf + n);
        fclose(f);
        bytes.resize((bytes.size() + 3) & ~(size_t)3, 0);   // pad final word
        for (size_t i = 0; i < bytes.size(); i += 4)
            image.push_back((uint32_t)bytes[i] | ((uint32_t)bytes[i + 1] << 8) |
                            ((uint32_t)bytes[i + 2] << 16) | ((uint32_t)bytes[i + 3] << 24));
    }
    m->clk = 0;
    m->reset = 1;
    m->load_en = 0;
    m->eval();
    for (size_t i = 0; i < image.size(); i++) {
        m->load_en = 1;
        m->load_widx = (int)((mem_base / 4) + i);
        m->load_data = image[i];
        m->clk = 1; m->eval();
        m->clk = 0; m->eval();
        mirror[(uint32_t)(mem_base + 4 * i)] = image[i];
    }
    m->load_en = 0;
    m->reset = 0;   // release reset; core fetches from ENTRY next cycle

    // ---- run ----
    FILE *tr = trace_out ? fopen(trace_out, "w") : nullptr;
    int exit_code = 3;
    long records = 0;
    std::vector<uint32_t> wr_addr_q, wr_old_q, wr_new_q;

    auto tick = [&]() {
        m->clk = 1; m->eval();
#ifdef TRACE_FST
        if (tfst) tfst->dump(records + 1);
#endif
        if (m->wr_valid) {
            uint32_t be = m->wr_be;
            if (be == 0xF) {
                uint32_t a = m->wr_addr, nv = m->wr_data;
                uint32_t ov = 0;
                auto it = mirror.find(a);
                if (it != mirror.end()) ov = it->second;
                mirror[a] = nv;
                wr_addr_q.push_back(a); wr_old_q.push_back(ov); wr_new_q.push_back(nv);
            } else {
                // byte-lane write: record at byte granularity (one record)
                uint32_t base = m->wr_addr & ~3u;
                int lane = __builtin_ctz(be);
                uint32_t byte_addr = base + (uint32_t)lane;
                uint32_t shift = (uint32_t)(8 * lane);
                uint32_t oldw = 0, a = base;
                auto it = mirror.find(base);
                if (it != mirror.end()) oldw = it->second;
                uint32_t oldb = (oldw >> shift) & 0xFF;
                uint32_t newb = (m->wr_data >> shift) & 0xFF;
                uint32_t neww = (oldw & ~(0xFFu << shift)) | (newb << shift);
                mirror[base] = neww;
                wr_addr_q.push_back(byte_addr); wr_old_q.push_back(oldb); wr_new_q.push_back(newb);
                (void)a;
            }
        }
        if (m->trace_valid && tr) {
            std::string writes = "[";
            for (size_t i = 0; i < wr_addr_q.size(); i++) {
                char buf[80];
                snprintf(buf, sizeof buf, "%s[%u,%u,%u]", i ? ", " : "",
                         wr_addr_q[i], wr_old_q[i], wr_new_q[i]);
                writes += buf;
            }
            writes += "]";
            fprintf(tr,
                    "{\"pc\":%u,\"fn\":%u,\"op\":%u,\"A\":%u,\"B\":%u,\"C\":%u,"
                    "\"Wptr\":%u,\"writes\":%s}\n",
                    m->trace_pc, (unsigned)m->trace_fn, m->trace_op,
                    m->trace_a, m->trace_b, m->trace_c, m->trace_wptr,
                    writes.c_str());
            wr_addr_q.clear(); wr_old_q.clear(); wr_new_q.clear();
            if (++records >= max_instructions) exit_code = 0;
        }
        m->clk = 0; m->eval();
    };

    for (long cyc = 0; cyc < max_cycles; cyc++) {
        tick();
        if (m->error) { fprintf(stderr, "CORE ERROR (fatal halt)\n"); exit_code = 5; break; }
        if (records >= max_instructions) { exit_code = 0; break; }
    }

    if (tr) fclose(tr);

    if (mem_out) {
        FILE *mf = fopen(mem_out, "w");
        if (mf) {
            fprintf(mf, "{");
            bool first = true;
            for (auto &kv : mirror) {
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
    return exit_code;
}
