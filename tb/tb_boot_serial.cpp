// tb_boot_serial.cpp - top-level serial boot integration harness (Phase 4d-2).
//
// Drives the host side of tb/tb_boot_serial.v: the host peer's parallel lane
// is fed to a link_serial, whose serial pins are cross-wired to the link_serial
// that feeds physical Link0 of the real t425_top. The bytes therefore cross
// the wire as real Inmos start/data/stop frames in both directions. The host
// implements the same t425.pdf 3.5/3.6 control-byte protocol as tb_boot.cpp
// (count-load / poke / peek), so the CPU trace must equal the golden boot
// model's trace exactly - the only difference from tb_boot being the physical
// transport.
//
//   ./boot_serial_sim --boot-prog prog.bin --entry 0x80000070
//                     [--poke addr:word] [--peek addr] --peek-out peeks.json
//                     [--steps N] [--max-cycles M]
//                     --trace-out rtl.jsonl [--mem-out mem.json]
//
// Exit codes: 0 = program finished / scheduler idle, 3 = cycle timeout,
//             5 = core fatal error.

#include "Vtb_boot_serial.h"
// Include actual parameter-specialized child classes for memory inspection.
// Their generated names vary with the selected processor algorithms.
#include "Vtb_boot_serial__Syms.h"
#include "verilated.h"
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <deque>
#include <map>
#include <string>
#include <vector>
#include <cstdint>

// ---- CPU write mirror + trace (same contract as tb_t425/tb_boot) --------
struct Trace {
    std::map<uint32_t, uint32_t> mirror;
    std::vector<uint32_t> wa, wo, wn;
    std::vector<uint32_t> news;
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

// ---- host peer: drives the parallel lane of the host-side link_serial ----
struct Host {
    Vtb_boot_serial *m;
    long cycles = 0;
    long max_cycles;

    std::deque<uint8_t> txq;      // bytes waiting to be framed out
    std::vector<uint8_t> rx;      // bytes received (peek replies)
    long acks = 0;                // bytes the peer acknowledged
    int  gap = 0;                 // one-cycle valid gap after each ack
    bool timeout = false;

    // commit-trace recording (armed once the count-load is queued, so a
    // commit during the final ACK exchange is never lost)
    Trace *tr = nullptr;
    long steps = 0;
    long recs = 0;
    int  exit_code = 3;
    bool record = false;
    bool done = false;

    // one reference-clock cycle: sample pre-edge, drive inputs, posedge, settle
    void tick() {
        m->clk_i = 0; m->eval();
        int ta = m->host_ta_o;
        int rv = m->host_rv_o;
        int rd = m->host_rd_o;

        if (gap) { m->host_tv_i = 0; gap = 0; }
        else if (ta) { m->host_tv_i = 0; gap = 1; acks++; }
        else if (!txq.empty() && !m->host_tv_i) {
            m->host_tv_i = 1; m->host_td_i = txq.front();
            txq.pop_front();     // byte handed to the serializer
        }
        m->host_ra_i = rv ? 1 : 0;
        if (rv) rx.push_back((uint8_t)rd);

        m->clk_i = 1; m->eval();
        if (record && tr) {
            if (m->wr_valid_o) {
                if (m->wr_copy_word_o) {
                    for (int lane = 0; lane < 4; lane++) tr->note_byte(m->wr_addr_o, 1u << lane, m->wr_data_o);
                } else if (m->wr_be_o == 0xF) tr->note_word(m->wr_addr_o, m->wr_data_o);
                else                   tr->note_byte(m->wr_addr_o, m->wr_be_o, m->wr_data_o);
            }
            if (m->trace_valid_o) {
                tr->emit(m->trace_pc_o, m->trace_fn_o, m->trace_op_o,
                         m->trace_a_o, m->trace_b_o, m->trace_c_o, m->trace_wptr_o);
                if (++recs >= steps) { exit_code = 0; done = true; }
            }
        }
        m->clk_i = 0; m->eval();
        cycles++;
        if (cycles >= max_cycles) timeout = true;
        if (m->error_o) { exit_code = 5; done = true; }
        else if (m->halted_o) { exit_code = 0; done = true; }
    }

    void queue_byte(uint8_t b) { txq.push_back(b); }
    void queue_bytes(const std::vector<uint8_t> &v) {
        for (uint8_t b : v) txq.push_back(b);
    }

    bool until_acks(long target) {
        while (acks < target && !timeout) tick();
        return !timeout;
    }
    bool until_rx(size_t n) {
        while (rx.size() < n && !timeout) tick();
        return !timeout;
    }

    void send_byte(uint8_t b) { queue_byte(b); until_acks(acks + 1); }
    void count_load(const std::vector<uint8_t> &prog) {
        queue_byte((uint8_t)prog.size());
        queue_bytes(prog);
        until_acks((long)prog.size() + 1);
    }
    void poke(uint32_t addr, uint32_t word) {
        long target = acks + 9;
        queue_byte(0);
        for (int i = 0; i < 4; i++) queue_byte((addr >> (8 * i)) & 0xFF);
        for (int i = 0; i < 4; i++) queue_byte((word >> (8 * i)) & 0xFF);
        until_acks(target);
    }
    uint32_t peek(uint32_t addr) {
        long target = acks + 5;
        queue_byte(1);
        for (int i = 0; i < 4; i++) queue_byte((addr >> (8 * i)) & 0xFF);
        until_acks(target);
        size_t base = rx.size();
        until_rx(base + 4);
        uint32_t w = 0;
        for (size_t i = 0; i < 4 && base + i < rx.size(); i++)
            w |= (uint32_t)rx[base + i] << (8 * i);
        return w;
    }
};

int main(int argc, char **argv) {
    Verilated::commandArgs(argc, argv);

    const char *prog_path = nullptr, *trace_out = nullptr, *mem_out = nullptr;
    const char *peek_out = nullptr, *raw_path = nullptr;
    long entry = 0x80000070L, steps = 100, max_cycles = 2000000;
    std::vector<std::pair<uint32_t, uint32_t>> pokes;
    std::vector<uint32_t> peeks;

    for (int i = 1; i < argc; i++) {
        if (!strcmp(argv[i], "--boot-prog") && i + 1 < argc) prog_path = argv[++i];
        else if (!strcmp(argv[i], "--raw-prog") && i + 1 < argc) raw_path = argv[++i];
        else if (!strcmp(argv[i], "--entry") && i + 1 < argc) entry = strtol(argv[++i], nullptr, 0);
        else if (!strcmp(argv[i], "--steps") && i + 1 < argc) steps = atol(argv[++i]);
        else if (!strcmp(argv[i], "--max-cycles") && i + 1 < argc) max_cycles = atol(argv[++i]);
        else if (!strcmp(argv[i], "--trace-out") && i + 1 < argc) trace_out = argv[++i];
        else if (!strcmp(argv[i], "--mem-out") && i + 1 < argc) mem_out = argv[++i];
        else if (!strcmp(argv[i], "--peek-out") && i + 1 < argc) peek_out = argv[++i];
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

    // Raw .btl stream: the whole file is pushed onto the link in order. The
    // engine consumes the leading control byte + count, then the loaded
    // bootstrap consumes the remainder as SP messages over the hard channel.
    std::vector<uint8_t> raw;
    if (raw_path) {
        FILE *f = fopen(raw_path, "rb");
        if (!f) { fprintf(stderr, "cannot open %s\n", raw_path); return 2; }
        uint8_t buf[4096]; size_t n;
        while ((n = fread(buf, 1, sizeof buf, f)) > 0) raw.insert(raw.end(), buf, buf + n);
        fclose(f);
    }

    auto *m = new Vtb_boot_serial;
    Trace tr; tr.tr = trace_out ? fopen(trace_out, "w") : nullptr;

    m->clk_i = 0; m->rst_i = 1; m->load_en_i = 0;
    m->boot_en_i = 1;
    m->boot_iptr_i = (uint32_t)entry;
    m->host_td_i = 0; m->host_tv_i = 0; m->host_ra_i = 0;
    m->eval();

    // reset convention: timer-queue heads at NotProcess.p, before the load
    for (int ti = 0; ti < 2; ti++) {
        m->load_en_i = 1;
        m->load_widx_i = (int)((0x80000024u / 4) + ti);
        m->load_data_i = 0x80000000u;
        m->clk_i = 1; m->eval();
        m->clk_i = 0; m->eval();
        tr.mirror[(uint32_t)(0x80000024u + 4 * ti)] = 0x80000000u;
    }
    m->load_en_i = 0;
    m->rst_i = 0;   // release reset; serializers idle low, engine waits

    Host host{m, 0, max_cycles};
    host.tr = &tr;
    host.steps = steps;
    host.exit_code = 3;

    int exit_code = 0;

    // host sequence: pokes/peeks, then the count-load
    for (auto &p : pokes) {
        host.poke(p.first, p.second);
        tr.mirror[p.first & ~3u] = p.second;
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

    if (!raw.empty() && !host.timeout) {
        // Stream a real .btl: byte 0 is the engine's count byte, the next
        // `count` bytes the bootstrap, and the remainder are consumed by the
        // bootstrap's SP loader. The per-byte link ack naturally throttles the
        // stream to the loader's read rate. Recording is armed up front so no
        // CPU commit is lost across the engine->loader handover.
        host.record = true;
        host.queue_bytes(raw);
        while (!host.done && !host.timeout) host.tick();
        exit_code = host.done ? host.exit_code : 3;
    } else if (!prog.empty() && !host.timeout) {
        // arm trace recording BEFORE the count-load: the core is released the
        // moment the final load byte is consumed, which can be several ACK
        // frames before the host finishes draining the wire, so recording must
        // already be live to catch the first commit.
        host.record = true;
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
        // tick until the program stops / the step budget is reached / timeout
        while (!host.done && !host.timeout) host.tick();
        exit_code = host.done ? host.exit_code : 3;
    } else if (host.timeout) {
        exit_code = 3;
    }

    if (tr.tr) fclose(tr.tr);
    if (mem_out) {
        // Real final RAM readback (not the CPU write mirror): during a raw
        // .btl boot the loader DMA-writes the program into RAM via the engine
        // in-channel path, which never touches the CPU write trace, so only
        // the actual array can reconstruct final memory for a program-level
        // diff. mem_core.mem is /*verilator public*/.
        FILE *mf = fopen(mem_out, "w");
        if (mf) {
            fprintf(mf, "{");
            bool first = true;
            for (int wi = 0; wi < 1024; wi++) {
                uint32_t v = (uint32_t)m->tb_boot_serial->dut->bram->mem[wi];
                if (v == 0) continue;
                fprintf(mf, "%s\"%08x\": %u", first ? "" : ", ",
                        0x80000000u + 4u * (uint32_t)wi, v);
                first = false;
            }
            fprintf(mf, "}\n");
            fclose(mf);
        }
    }

    delete m;
    return exit_code;
}
