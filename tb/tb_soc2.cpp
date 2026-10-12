// tb_soc2.cpp - Verilator harness for the two-core SoC (Phase 4b gate).
//
//   ./soc2_sim --mem-load c0.bin --mem-base 0x80000070
//              --mem-load2 c1.bin --mem-base2 0x80000070
//              --max-instructions N --max-cycles M
//              --trace-out c0.jsonl --trace-out2 c1.jsonl
//              [--mem-out m0.json --mem-out2 m1.json]
//              [--boot-core1]
//
// Loads one image into each core's on-chip RAM via that core's load port
// (both cores held in reset), then runs the pair on a shared clock and
// records one commit trace per core, in the same JSONL format as tb_t425.
// The BSP/scheduler allocation is written into each core BEFORE its image,
// matching the single-core harness and the golden loader.
//
// With --boot-core1, core1 is put in link-boot mode (boot1_en_i = 1) and no
// image is loaded into it: its engine boot receiver loads whatever core0
// sends over core0.Link1 -> core1.Link2 and starts it at MemStart. core0 is
// loaded and run normally (boot0_en_i = 0).
//
// Exit codes: 0 = both cores halted / reached the instruction budget,
//             3 = cycle timeout, 5 = either core fatal error.
//
// Cross-wiring lives entirely in soc2.v, so the harness only ticks the
// clock; there is no glue here either.

#include "Vsoc2.h"
#include "verilated.h"
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <map>
#include <string>
#include <vector>
#include <cstdint>

// one core's software RAM mirror + pending write-channel queue
struct CoreIo {
    std::map<uint32_t, uint32_t> mirror;
    std::vector<uint32_t> wr_addr, wr_old, wr_new;
    FILE *tr = nullptr;
    long records = 0;

    void note_word(uint32_t a, uint32_t nv) {
        uint32_t ov = 0;
        auto it = mirror.find(a);
        if (it != mirror.end()) ov = it->second;
        mirror[a] = nv;
        wr_addr.push_back(a); wr_old.push_back(ov); wr_new.push_back(nv);
    }
    void note_byte(uint32_t addr, uint32_t be, uint32_t data) {
        uint32_t base = addr & ~3u;
        int lane = __builtin_ctz(be);
        uint32_t byte_addr = base + (uint32_t)lane;
        uint32_t shift = (uint32_t)(8 * lane);
        uint32_t oldw = 0;
        auto it = mirror.find(base);
        if (it != mirror.end()) oldw = it->second;
        uint32_t oldb = (oldw >> shift) & 0xFF;
        uint32_t newb = (data >> shift) & 0xFF;
        mirror[base] = (oldw & ~(0xFFu << shift)) | (newb << shift);
        wr_addr.push_back(byte_addr); wr_old.push_back(oldb); wr_new.push_back(newb);
    }
    // Engine RAM-port write (link DMA): update the mirror but emit no record
    // (it is transport-internal, like the golden model's mem.w8 calls).
    void note_engine(uint32_t we, uint32_t addr, uint32_t be, uint32_t data) {
        if (!we) return;
        if (be == 0xF) { mirror[addr] = data; return; }
        uint32_t base = addr & ~3u, oldw = 0;
        auto it = mirror.find(base);
        if (it != mirror.end()) oldw = it->second;
        for (int lane = 0; lane < 4; lane++) {
            if (be & (1u << lane)) {
                uint32_t sh = 8u * (uint32_t)lane;
                oldw = (oldw & ~(0xFFu << sh)) |
                       (((data >> sh) & 0xFFu) << sh);
            }
        }
        mirror[base] = oldw;
    }
    void emit(uint32_t pc, uint32_t fn, uint32_t op, uint32_t a, uint32_t b,
              uint32_t c, uint32_t wptr) {
        if (!tr) { wr_addr.clear(); wr_old.clear(); wr_new.clear(); return; }
        std::string writes = "[";
        for (size_t i = 0; i < wr_addr.size(); i++) {
            char buf[80];
            snprintf(buf, sizeof buf, "%s[%u,%u,%u]", i ? ", " : "",
                     wr_addr[i], wr_old[i], wr_new[i]);
            writes += buf;
        }
        writes += "]";
        fprintf(tr, "{\"pc\":%u,\"fn\":%u,\"op\":%u,\"A\":%u,\"B\":%u,\"C\":%u,"
                    "\"Wptr\":%u,\"writes\":%s}\n",
                pc, fn, op, a, b, c, wptr, writes.c_str());
        wr_addr.clear(); wr_old.clear(); wr_new.clear();
    }
};

// load one image plus the timer-queue heads into a core while it is in reset
static void load_core(Vsoc2 *m, bool core1, const char *path, long base,
                      std::map<uint32_t, uint32_t> &mirror) {
    // timer queue heads start at NotProcess.p (0x80000000) - reset convention
    for (int ti = 0; ti < 2; ti++) {
        uint32_t a = 0x80000024u + 4u * (uint32_t)ti;
        if (core1) { m->load1_en_i = 1; m->load1_widx_i = (int)(a / 4); m->load1_data_i = 0x80000000u; }
        else       { m->load0_en_i = 1; m->load0_widx_i = (int)(a / 4); m->load0_data_i = 0x80000000u; }
        m->clk_i = 1; m->eval();
        m->clk_i = 0; m->eval();
        mirror[a] = 0x80000000u;
    }
    if (core1) m->load1_en_i = 0; else m->load0_en_i = 0;

    if (!path) return;
    FILE *f = fopen(path, "rb");
    if (!f) { fprintf(stderr, "cannot open %s\n", path); exit(2); }
    std::vector<uint8_t> bytes;
    uint8_t buf[4096];
    size_t n;
    while ((n = fread(buf, 1, sizeof buf, f)) > 0) bytes.insert(bytes.end(), buf, buf + n);
    fclose(f);
    bytes.resize((bytes.size() + 3) & ~(size_t)3, 0);
    for (size_t i = 0; i < bytes.size(); i += 4) {
        uint32_t w = (uint32_t)bytes[i] | ((uint32_t)bytes[i + 1] << 8) |
                     ((uint32_t)bytes[i + 2] << 16) | ((uint32_t)bytes[i + 3] << 24);
        uint32_t widx = (uint32_t)((base / 4) + (long)i / 4);
        if (core1) { m->load1_en_i = 1; m->load1_widx_i = (int)widx; m->load1_data_i = w; }
        else       { m->load0_en_i = 1; m->load0_widx_i = (int)widx; m->load0_data_i = w; }
        m->clk_i = 1; m->eval();
        m->clk_i = 0; m->eval();
        mirror[(uint32_t)(base + 4 * ((long)i / 4))] = w;
    }
    if (core1) m->load1_en_i = 0; else m->load0_en_i = 0;
}

static void dump_mem(const char *path, std::map<uint32_t, uint32_t> &mirror) {
    if (!path) return;
    FILE *mf = fopen(path, "w");
    if (!mf) return;
    fprintf(mf, "{");
    bool first = true;
    for (auto &kv : mirror) {
        fprintf(mf, "%s\"%08x\": %u", first ? "" : ", ", kv.first, kv.second);
        first = false;
    }
    fprintf(mf, "}\n");
    fclose(mf);
}

int main(int argc, char **argv) {
    Verilated::commandArgs(argc, argv);

    long base0 = 0x80000070L, base1 = 0x80000070L;
    long max_instructions = 1000, max_cycles = 1000000;
    const char *prog0 = nullptr, *prog1 = nullptr;
    const char *tr0 = nullptr, *tr1 = nullptr;
    const char *mo0 = nullptr, *mo1 = nullptr;
    bool boot_core1 = false;

    for (int i = 1; i < argc; i++) {
        if (!strcmp(argv[i], "--mem-load") && i + 1 < argc) prog0 = argv[++i];
        else if (!strcmp(argv[i], "--mem-base") && i + 1 < argc) base0 = strtol(argv[++i], nullptr, 0);
        else if (!strcmp(argv[i], "--mem-load2") && i + 1 < argc) prog1 = argv[++i];
        else if (!strcmp(argv[i], "--mem-base2") && i + 1 < argc) base1 = strtol(argv[++i], nullptr, 0);
        else if (!strcmp(argv[i], "--max-instructions") && i + 1 < argc) max_instructions = atol(argv[++i]);
        else if (!strcmp(argv[i], "--max-cycles") && i + 1 < argc) max_cycles = atol(argv[++i]);
        else if (!strcmp(argv[i], "--trace-out") && i + 1 < argc) tr0 = argv[++i];
        else if (!strcmp(argv[i], "--trace-out2") && i + 1 < argc) tr1 = argv[++i];
        else if (!strcmp(argv[i], "--mem-out") && i + 1 < argc) mo0 = argv[++i];
        else if (!strcmp(argv[i], "--mem-out2") && i + 1 < argc) mo1 = argv[++i];
        else if (!strcmp(argv[i], "--boot-core1")) boot_core1 = true;
    }

    auto *m = new Vsoc2;
    CoreIo io0, io1;

    m->boot0_iptr_i = (uint32_t)base0;   // boot PC from the runtime boot port
    m->boot1_iptr_i = (uint32_t)base1;
    // core1 link-boot: engine loads it from core0.Link1 -> Link2 instead of
    // the RAM load port; core0 stays in normal (RAM-loaded) mode.
    m->boot0_en_i = 0;
    m->boot1_en_i = boot_core1 ? 1 : 0;

    m->clk_i = 0;
    m->rst_i = 1;
    m->load0_en_i = 0;  m->load1_en_i = 0;
    m->eval();

    load_core(m, false, prog0, base0, io0.mirror);
    load_core(m, true, boot_core1 ? nullptr : prog1, base1, io1.mirror);

    m->rst_i = 0;   // release reset; both cores fetch from their boot PC

    if (tr0) io0.tr = fopen(tr0, "w");
    if (tr1) io1.tr = fopen(tr1, "w");

    int exit_code = 3;
    long cyc = 0;
    for (; cyc < max_cycles; cyc++) {
        m->clk_i = 1; m->eval();

        // engine RAM writes (cross-core link DMA): track into each mirror so
        // a later CPU store over a received address has the right old value
        io0.note_engine(m->e0_we_o, m->e0_waddr_o, m->e0_wbe_o, m->e0_wdata_o);
        io1.note_engine(m->e1_we_o, m->e1_waddr_o, m->e1_wbe_o, m->e1_wdata_o);

        if (m->wr0_valid_o) {
            if (m->wr0_copy_word_o) {
                for (int lane = 0; lane < 4; lane++) io0.note_byte(m->wr0_addr_o, 1u << lane, m->wr0_data_o);
            } else if (m->wr0_be_o == 0xF) io0.note_word(m->wr0_addr_o, m->wr0_data_o);
            else                    io0.note_byte(m->wr0_addr_o, m->wr0_be_o, m->wr0_data_o);
        }
        if (m->trace0_valid_o) {
            io0.emit(m->trace0_pc_o, m->trace0_fn_o, m->trace0_op_o,
                     m->trace0_a_o, m->trace0_b_o, m->trace0_c_o, m->trace0_wptr_o);
            io0.records++;
        }

        if (m->wr1_valid_o) {
            if (m->wr1_copy_word_o) {
                for (int lane = 0; lane < 4; lane++) io1.note_byte(m->wr1_addr_o, 1u << lane, m->wr1_data_o);
            } else if (m->wr1_be_o == 0xF) io1.note_word(m->wr1_addr_o, m->wr1_data_o);
            else                    io1.note_byte(m->wr1_addr_o, m->wr1_be_o, m->wr1_data_o);
        }
        if (m->trace1_valid_o) {
            io1.emit(m->trace1_pc_o, m->trace1_fn_o, m->trace1_op_o,
                     m->trace1_a_o, m->trace1_b_o, m->trace1_c_o, m->trace1_wptr_o);
            io1.records++;
        }

        m->clk_i = 0; m->eval();

        if (m->error0_o || m->error1_o) {
            fprintf(stderr, "CORE ERROR (fatal halt) core%d\n", m->error0_o ? 0 : 1);
            exit_code = 5; break;
        }
        if (m->halted0_o && m->halted1_o) { exit_code = 0; break; }
        if (io0.records >= max_instructions && io1.records >= max_instructions) {
            exit_code = 0; break;
        }
    }

    if (io0.tr) fclose(io0.tr);
    if (io1.tr) fclose(io1.tr);
    dump_mem(mo0, io0.mirror);
    dump_mem(mo1, io1.mirror);

    delete m;
    return exit_code;
}
