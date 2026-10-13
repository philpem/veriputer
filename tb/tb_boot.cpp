// tb_boot.cpp - Verilator harness for boot-from-link (Phase 4d).
//
//   ./t425_top_sim --boot-prog prog.bin --entry 0x80000070
//                  --poke 0x80000F00:0xDEADBEEF [--poke ...]
//                  --peek 0x80000F00 [--peek ...] --peek-out peeks.json
//                  --steps N --max-cycles M --trace-out rtl.jsonl
//                  [--mem-out mem.json] [--link N]
//
// Acts as the iserver-like host peer on the parallel link interface: it
// drives the RX lane (data + valid, waiting for the engine's in_ack), the
// peek reply TX lane (waiting for out_valid, asserting out_ack), and
// performs the t425.pdf 3.5/3.6 control-byte protocol. No image is loaded
// via the RAM load port (only the reset-convention timer-queue heads);
// after the count-load the engine releases the CPU hold and the core runs
// from MemStart. Commit records + CPU writes are collected exactly as in
// tb_t425.
//
// Exit codes: 0 = reached the instruction budget / scheduler idle / host
//                 sequence complete with no program to run,
//             3 = cycle timeout, 5 = core fatal error.

#include "Vt425_top.h"
#include "verilated.h"
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <map>
#include <string>
#include <vector>
#include <cstdint>

// ---- per-link lane accessors (flat ports) ------------------------------
static void set_in(Vt425_top *m, int n, uint8_t d, bool v) {
    switch (n) {
    case 0: m->link0_in_d_i = d; m->link0_in_valid_i = v; break;
    case 1: m->link1_in_d_i = d; m->link1_in_valid_i = v; break;
    case 2: m->link2_in_d_i = d; m->link2_in_valid_i = v; break;
    default: m->link3_in_d_i = d; m->link3_in_valid_i = v; break;
    }
}
static bool in_ack(Vt425_top *m, int n) {
    switch (n) {
    case 0: return m->link0_in_ack_o; case 1: return m->link1_in_ack_o;
    case 2: return m->link2_in_ack_o; default: return m->link3_in_ack_o;
    }
}
static bool out_valid(Vt425_top *m, int n) {
    switch (n) {
    case 0: return m->link0_out_valid_o; case 1: return m->link1_out_valid_o;
    case 2: return m->link2_out_valid_o; default: return m->link3_out_valid_o;
    }
}
static uint8_t out_d(Vt425_top *m, int n) {
    switch (n) {
    case 0: return m->link0_out_d_o; case 1: return m->link1_out_d_o;
    case 2: return m->link2_out_d_o; default: return m->link3_out_d_o;
    }
}
static void set_out_ack(Vt425_top *m, int n, bool a) {
    switch (n) {
    case 0: m->link0_out_ack_i = a; break;
    case 1: m->link1_out_ack_i = a; break;
    case 2: m->link2_out_ack_i = a; break;
    default: m->link3_out_ack_i = a; break;
    }
}

// ---- host peer ---------------------------------------------------------
struct Host {
    Vt425_top *m;
    int link;
    long cycles;
    long max_cycles;

    void rise() { m->clk_i = 1; m->eval(); }
    void fall() { m->clk_i = 0; m->eval(); }
    void clock() { rise(); fall(); cycles++; }

    void send_byte(uint8_t b) {
        set_in(m, link, b, true);
        m->eval();
        while (!in_ack(m, link) && cycles < max_cycles) { rise(); fall(); cycles++; }
        // consume on the next rising edge (ack is combinational)
        rise(); fall(); cycles++;
        set_in(m, link, 0, false);
        m->eval();
    }

    uint32_t recv_word() {
        uint32_t w = 0;
        for (int i = 0; i < 4; i++) {
            while (!out_valid(m, link) && cycles < max_cycles) clock();
            w |= (uint32_t)out_d(m, link) << (8 * i);
            set_out_ack(m, link, true);
            m->eval();
            rise(); fall(); cycles++;
            set_out_ack(m, link, false);
            m->eval();
        }
        return w;
    }

    void count_load(const std::vector<uint8_t> &prog) {
        send_byte((uint8_t)prog.size());
        for (uint8_t b : prog) send_byte(b);
    }
    void poke(uint32_t addr, uint32_t word) {
        send_byte(0);
        for (int i = 0; i < 4; i++) send_byte((addr >> (8 * i)) & 0xFF);
        for (int i = 0; i < 4; i++) send_byte((word >> (8 * i)) & 0xFF);
    }
    uint32_t peek(uint32_t addr) {
        send_byte(1);
        for (int i = 0; i < 4; i++) send_byte((addr >> (8 * i)) & 0xFF);
        return recv_word();
    }
};

// ---- CPU write mirror + trace (same contract as tb_t425) ----------------
struct Trace {
    std::map<uint32_t, uint32_t> mirror;
    std::vector<uint32_t> wa, wo, wn;
    std::vector<uint32_t> news;      // every CPU write's new value (race test)
    FILE *tr = nullptr;
    long records = 0;

    void note_word(uint32_t a, uint32_t nv) {
        uint32_t ov = 0;
        auto it = mirror.find(a);
        if (it != mirror.end()) ov = it->second;
        mirror[a] = nv;
        wa.push_back(a); wo.push_back(ov); wn.push_back(nv);
        news.push_back(nv);
    }
    void note_byte(uint32_t a, uint32_t be, uint32_t data) {
        uint32_t base = a & ~3u, lane = (uint32_t)__builtin_ctz(be);
        uint32_t shift = 8 * lane, oldw = 0;
        auto it = mirror.find(base);
        if (it != mirror.end()) oldw = it->second;
        uint32_t oldb = (oldw >> shift) & 0xFF;
        uint32_t newb = (data >> shift) & 0xFF;
        mirror[base] = (oldw & ~(0xFFu << shift)) | (newb << shift);
        wa.push_back(base + lane); wo.push_back(oldb); wn.push_back(newb);
        news.push_back(newb);
    }
    void emit(uint32_t pc, uint32_t fn, uint32_t op, uint32_t a, uint32_t b,
              uint32_t c, uint32_t wptr) {
        if (!tr) { wa.clear(); wo.clear(); wn.clear(); return; }
        std::string writes = "[";
        for (size_t i = 0; i < wa.size(); i++) {
            char buf[80];
            snprintf(buf, sizeof buf, "%s[%u,%u,%u]", i ? ", " : "",
                     wa[i], wo[i], wn[i]);
            writes += buf;
        }
        writes += "]";
        fprintf(tr, "{\"pc\":%u,\"fn\":%u,\"op\":%u,\"A\":%u,\"B\":%u,\"C\":%u,"
                    "\"Wptr\":%u,\"writes\":%s}\n",
                pc, fn, op, a, b, c, wptr, writes.c_str());
        wa.clear(); wo.clear(); wn.clear();
    }
};

int main(int argc, char **argv) {
    Verilated::commandArgs(argc, argv);

    const char *prog_path = nullptr, *trace_out = nullptr, *mem_out = nullptr;
    const char *peek_out = nullptr, *race_out = nullptr;
    long entry = 0x80000070L, steps = 100, max_cycles = 100000;
    int link = 0;
    int race_win = -1, race_lose = -1;
    uint32_t race_byte = 0x5A;
    std::vector<std::pair<uint32_t, uint32_t>> pokes;
    std::vector<uint32_t> peeks;

    for (int i = 1; i < argc; i++) {
        if (!strcmp(argv[i], "--boot-prog") && i + 1 < argc) prog_path = argv[++i];
        else if (!strcmp(argv[i], "--entry") && i + 1 < argc) entry = strtol(argv[++i], nullptr, 0);
        else if (!strcmp(argv[i], "--steps") && i + 1 < argc) steps = atol(argv[++i]);
        else if (!strcmp(argv[i], "--max-cycles") && i + 1 < argc) max_cycles = atol(argv[++i]);
        else if (!strcmp(argv[i], "--trace-out") && i + 1 < argc) trace_out = argv[++i];
        else if (!strcmp(argv[i], "--mem-out") && i + 1 < argc) mem_out = argv[++i];
        else if (!strcmp(argv[i], "--peek-out") && i + 1 < argc) peek_out = argv[++i];
        else if (!strcmp(argv[i], "--link") && i + 1 < argc) link = atoi(argv[++i]);
        else if (!strcmp(argv[i], "--race-win") && i + 1 < argc) race_win = atoi(argv[++i]);
        else if (!strcmp(argv[i], "--race-lose") && i + 1 < argc) race_lose = atoi(argv[++i]);
        else if (!strcmp(argv[i], "--race-byte") && i + 1 < argc) race_byte = (uint32_t)strtoul(argv[++i], nullptr, 0);
        else if (!strcmp(argv[i], "--race-out") && i + 1 < argc) race_out = argv[++i];
        else if (!strcmp(argv[i], "--poke") && i + 1 < argc) {
            char *s = argv[++i];
            char *colon = strchr(s, ':');
            if (!colon) { fprintf(stderr, "bad --poke (addr:word)\n"); return 2; }
            *colon = 0;
            pokes.push_back({(uint32_t)strtoul(s, nullptr, 0),
                             (uint32_t)strtoul(colon + 1, nullptr, 0)});
        } else if (!strcmp(argv[i], "--peek") && i + 1 < argc) {
            peeks.push_back((uint32_t)strtoul(argv[++i], nullptr, 0));
        }
    }

    std::vector<uint8_t> prog;
    if (prog_path) {
        FILE *f = fopen(prog_path, "rb");
        if (!f) { fprintf(stderr, "cannot open %s\n", prog_path); return 2; }
        uint8_t buf[4096]; size_t n;
        while ((n = fread(buf, 1, sizeof buf, f)) > 0) prog.insert(prog.end(), buf, buf + n);
        fclose(f);
        if (prog.size() > 255) { fprintf(stderr, "boot image > 255 bytes\n"); return 2; }
    }

    auto *m = new Vt425_top;
    m->memory_init_hold_i = 0;
    Trace tr; tr.tr = trace_out ? fopen(trace_out, "w") : nullptr;

    m->clk_i = 0; m->rst_i = 1; m->load_en_i = 0;
    m->boot_en_i = 1;
    m->boot_iptr_i = (uint32_t)entry;
    // link lanes idle (inputs driven, outputs ignored)
    for (int n = 0; n < 4; n++) { set_in(m, n, 0, false); set_out_ack(m, n, false); }
    m->eval();

    // reset convention: timer-queue heads at NotProcess.p (written BEFORE
    // the link load; not visible to the commit trace), matching golden.
    for (int ti = 0; ti < 2; ti++) {
        m->load_en_i = 1;
        m->load_widx_i = (int)((0x80000024u / 4) + ti);
        m->load_data_i = 0x80000000u;
        m->clk_i = 1; m->eval();
        m->clk_i = 0; m->eval();
        tr.mirror[(uint32_t)(0x80000024u + 4 * ti)] = 0x80000000u;
    }
    m->load_en_i = 0;
    m->rst_i = 0;   // release reset; CPU held, engine ready for boot bytes

    int exit_code = 0;

    // ------------------------------------------------------------------
    // Racing bootstrap (Phase 4d Stage 2): two peers present a control byte
    // on two different links. The first arrival commits the core to that
    // link; the loser's byte must be retained (latched, never acked) and
    // later consumed by a normal in-channel input from that link.
    if (race_win >= 0 && !prog.empty()) {
        Host hw{m, race_win, 0, max_cycles};
        bool loser_acked = false;

        // 1. the winner's control byte arrives first and commits the boot
        hw.send_byte((uint8_t)prog.size());

        // 2. the losing peer presents its byte for a few cycles: it must be
        //    retained with no acknowledge
        set_in(m, race_lose, (uint8_t)race_byte, true);
        m->eval();
        for (int cyc = 0; cyc < 8; cyc++) {
            if (in_ack(m, race_lose)) loser_acked = true;
            hw.rise(); hw.fall();
        }
        set_in(m, race_lose, 0, false);
        m->eval();

        // 3. the winner sends the rest of the image
        for (size_t i = 0; i < prog.size(); i++) hw.send_byte(prog[i]);
        for (size_t i = 0; i < prog.size(); i++) {
            uint32_t a = (uint32_t)(entry + (long)i);
            uint32_t base = a & ~3u, shift = 8 * (a & 3);
            uint32_t cur = 0;
            auto it = tr.mirror.find(base);
            if (it != tr.mirror.end()) cur = it->second;
            tr.mirror[base] = (cur & ~(0xFFu << shift)) | ((uint32_t)prog[i] << shift);
        }

        // 4. wait for the count-load to complete (still watching the loser)
        long guard = 0;
        while (!m->boot_done_o && guard++ < 1000) {
            if (in_ack(m, race_lose)) loser_acked = true;
            hw.clock();
        }

        // 5. run the CPU and record the commit trace + CPU writes
        exit_code = 3;
        long recs = 0;
        for (long cyc = 0; cyc < max_cycles; cyc++) {
            hw.rise();
            if (m->wr_valid_o) {
                if (m->wr_copy_word_o) {
                    for (int lane = 0; lane < 4; lane++) tr.note_byte(m->wr_addr_o, 1u << lane, m->wr_data_o);
                } else if (m->wr_be_o == 0xF) tr.note_word(m->wr_addr_o, m->wr_data_o);
                else                   tr.note_byte(m->wr_addr_o, m->wr_be_o, m->wr_data_o);
            }
            if (m->trace_valid_o) {
                tr.emit(m->trace_pc_o, m->trace_fn_o, m->trace_op_o,
                        m->trace_a_o, m->trace_b_o, m->trace_c_o, m->trace_wptr_o);
                if (++recs >= steps) { exit_code = 0; hw.fall(); break; }
            }
            hw.fall();
            if (m->error_o) { fprintf(stderr, "CORE ERROR (fatal halt)\n"); exit_code = 5; break; }
            if (m->halted_o) { exit_code = 0; break; }
        }

        if (race_out) {
            FILE *rf = fopen(race_out, "w");
            if (rf) {
                fprintf(rf, "{\"loser_acked\": %s, \"new_values\": [",
                        loser_acked ? "true" : "false");
                for (size_t i = 0; i < tr.news.size(); i++)
                    fprintf(rf, "%s%u", i ? ", " : "", tr.news[i]);
                fprintf(rf, "]}\n");
                fclose(rf);
            }
        }
    } else {
        Host host{m, link, 0, max_cycles};

        // host sequence: any pokes/peeks, then the count-load
        for (auto &p : pokes) {
            host.poke(p.first, p.second);
            tr.mirror[p.first & ~3u] = p.second;   // engine poke invisible but real
        }
        std::map<uint32_t, uint32_t> peek_results;
        for (uint32_t a : peeks) peek_results[a] = host.peek(a);

        if (peek_out) {
            FILE *pf = fopen(peek_out, "w");
            if (pf) {
                fprintf(pf, "{");
                bool first = true;
                for (auto &kv : peek_results)
                    fprintf(pf, "%s\"%08x\": %u", first ? "" : ", ", kv.first, kv.second),
                    first = false;
                fprintf(pf, "}\n");
                fclose(pf);
            }
        }

        if (!prog.empty()) {
            host.count_load(prog);
            // seed the software RAM mirror with the link-loaded bytes so the
            // write-channel's old values match the engine's real DMA writes
            for (size_t i = 0; i < prog.size(); i++) {
                uint32_t a = (uint32_t)(entry + (long)i);
                uint32_t base = a & ~3u, shift = 8 * (a & 3);
                uint32_t cur = 0;
                auto it = tr.mirror.find(base);
                if (it != tr.mirror.end()) cur = it->second;
                tr.mirror[base] = (cur & ~(0xFFu << shift)) | ((uint32_t)prog[i] << shift);
            }
            // wait for the engine to signal the count-load complete
            long guard = 0;
            while (!m->boot_done_o && guard++ < 1000) host.clock();

            // run the CPU, recording the commit trace + CPU writes
            exit_code = 3;   // timeout unless the program finishes
            long recs = 0;
            for (long cyc = 0; cyc < max_cycles; cyc++) {
                host.rise();
                if (m->wr_valid_o) {
                    if (m->wr_copy_word_o) {
                        for (int lane = 0; lane < 4; lane++) tr.note_byte(m->wr_addr_o, 1u << lane, m->wr_data_o);
                    } else if (m->wr_be_o == 0xF) tr.note_word(m->wr_addr_o, m->wr_data_o);
                    else                   tr.note_byte(m->wr_addr_o, m->wr_be_o, m->wr_data_o);
                }
                if (m->trace_valid_o) {
                    tr.emit(m->trace_pc_o, m->trace_fn_o, m->trace_op_o,
                            m->trace_a_o, m->trace_b_o, m->trace_c_o, m->trace_wptr_o);
                    if (++recs >= steps) { exit_code = 0; host.fall(); break; }
                }
                host.fall();
                if (m->error_o) { fprintf(stderr, "CORE ERROR (fatal halt)\n"); exit_code = 5; break; }
                if (m->halted_o) { exit_code = 0; break; }
            }
        }
    }

    if (tr.tr) fclose(tr.tr);
    if (mem_out) {
        FILE *mf = fopen(mem_out, "w");
        if (mf) {
            fprintf(mf, "{");
            bool first = true;
            for (auto &kv : tr.mirror)
                fprintf(mf, "%s\"%08x\": %u", first ? "" : ", ", kv.first, kv.second),
                first = false;
            fprintf(mf, "}\n");
            fclose(mf);
        }
    }

    delete m;
    return exit_code;
}
