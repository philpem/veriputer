// Original batch host-link transport for external TVS1 boot streams.
// Link handshakes follow tb_ispy: sample output before the active edge,
// acknowledge on that edge, and keep each input byte stable until ACK.
// No suite payload, reference output, or floating-point emulation lives here.
#include "Vt425_top.h"
#include "verilated.h"
#include <cstdio>
#include <cstdlib>
#include <cstdint>
#include <cstring>
#include <cerrno>
#include <map>
#include <string>
#include <vector>
#include <fstream>
#include <limits>

struct Trace {
    std::map<uint32_t, uint32_t> mirror;   // software RAM image (old values)
    std::vector<uint32_t> wa, wo, wn;      // pending writes since last commit
    FILE *tr = nullptr;
    long records = 0;
    long steps = 400;

    void note_word(uint32_t a, uint32_t nv) {
        uint32_t ov = 0;
        auto it = mirror.find(a);
        if (it != mirror.end()) ov = it->second;
        mirror[a] = nv;
        wa.push_back(a); wo.push_back(ov); wn.push_back(nv);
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
    }
    // engine DMA writes (boot load / hard-channel in) never reach the CPU
    // write channel, but the mirror must track them so a later CPU store over
    // a DMA-received address reports the right old value.
    void note_engine(uint32_t addr, uint32_t be, uint32_t data) {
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
        fflush(tr);   // let the host poll the trace while the run continues
        wa.clear(); wo.clear(); wn.clear();
    }
};

static bool read_binary(const char *path, std::vector<uint8_t> &data) {
    std::ifstream f(path, std::ios::binary | std::ios::ate);
    if (!f) return false;
    auto size = f.tellg();
    // Bound allocation for malformed inputs; ordinary TVS vectors are small.
    if (size < 0 || size > 256 * 1024 * 1024) return false;
    data.resize(static_cast<size_t>(size));
    f.seekg(0);
    return data.empty() || bool(f.read(reinterpret_cast<char *>(data.data()), size));
}

static bool number(const char *s, uint64_t &n) {
    if (!*s || *s == '-') return false;
    char *end = nullptr;
    errno = 0;
    auto value = strtoull(s, &end, 0);
    if (errno || *end) return false;
    n = value;
    return true;
}

int main(int argc, char **argv) {
    Verilated::commandArgs(argc, argv);
    const char *program = nullptr, *input = nullptr, *output = nullptr;
    const char *trace_path = nullptr;
    uint64_t expected = 0, max_cycles = 200000000, idle_cycles = 20000000;
    uint64_t clk_mhz = 20, max_trace = 2048, drain_cycles = 10000;
    bool have_expected = false;
    for (int i = 1; i < argc; ++i) {
        if (i + 1 >= argc) { fprintf(stderr, "missing option value\n"); return 2; }
        const char *arg = argv[i], *value = argv[++i];
        if (!strcmp(arg, "--program")) program = value;
        else if (!strcmp(arg, "--input")) input = value;
        else if (!strcmp(arg, "--output")) output = value;
        else if (!strcmp(arg, "--trace-out")) trace_path = value;
        else {
            uint64_t *dest = nullptr;
            if (!strcmp(arg, "--expected-bytes")) { dest = &expected; have_expected = true; }
            else if (!strcmp(arg, "--max-cycles")) dest = &max_cycles;
            else if (!strcmp(arg, "--idle-cycles")) dest = &idle_cycles;
            else if (!strcmp(arg, "--clk-mhz")) dest = &clk_mhz;
            else if (!strcmp(arg, "--max-trace")) dest = &max_trace;
            else if (!strcmp(arg, "--drain-cycles")) dest = &drain_cycles;
            if (!dest || !number(value, *dest)) {
                fprintf(stderr, "invalid option: %s %s\n", arg, value); return 2;
            }
        }
    }
    if (!program || !output || !have_expected || !max_cycles || !idle_cycles ||
        !clk_mhz || max_trace > static_cast<uint64_t>(std::numeric_limits<long>::max())) {
        fprintf(stderr, "usage: tvs1_sim --program PATH [--input PATH] --output PATH "
                        "--expected-bytes N [--max-cycles N] [--idle-cycles N] "
                        "[--clk-mhz N] [--trace-out PATH] [--max-trace N]\n");
        return 2;
    }
    if (!strcmp(program, output) || (input && !strcmp(input, output)) ||
        (trace_path && (!strcmp(trace_path, output) || !strcmp(trace_path, program) ||
                        (input && !strcmp(trace_path, input))))) {
        fprintf(stderr, "input/output paths must be distinct\n"); return 2;
    }
    std::vector<uint8_t> boot, payload;
    if (!read_binary(program, boot) || boot.empty() ||
        (input && !read_binary(input, payload))) {
        fprintf(stderr, "cannot read binary input (empty boot or invalid size)\n"); return 2;
    }
    FILE *out = fopen(output, "wb");
    if (!out) { perror(output); return 2; }
    Trace trace;
    trace.steps = static_cast<long>(max_trace);
    if (trace_path) {
        trace.tr = fopen(trace_path, "w");
        if (!trace.tr) { perror(trace_path); fclose(out); return 2; }
    }
    Vt425_top m;
    m.memory_init_hold_i = 0;
    m.clk_i = 0; m.rst_i = 1; m.load_en_i = 0;
    m.boot_en_i = 1; m.boot_iptr_i = 0x80000070u; m.bootfromrom_i = 0;
    m.analyse_i = 0; m.errorin_i = 0; m.eventreq_i = 0; m.tick_i = 0;
    m.link0_in_d_i = 0; m.link0_in_valid_i = 0; m.link0_out_ack_i = 0;
    m.link1_in_d_i = 0; m.link1_in_valid_i = 0; m.link1_out_ack_i = 0;
    m.link2_in_d_i = 0; m.link2_in_valid_i = 0; m.link2_out_ack_i = 0;
    m.link3_in_d_i = 0; m.link3_in_valid_i = 0; m.link3_out_ack_i = 0;
    for (int i = 0; i < 32; ++i) {
        m.clk_i = 0; m.eval(); m.clk_i = 1; m.eval();
    }
    // As in tb_ispy, seed both timer queue heads to NotProcess before boot.
    for (int i = 0; i < 2; ++i) {
        m.clk_i = 0; m.eval(); m.load_en_i = 1;
        m.load_widx_i = (0x80000024u / 4) + i;
        m.load_data_i = 0x80000000u;
        m.clk_i = 1; m.eval();
        trace.mirror[0x80000024u + 4 * i] = 0x80000000u;
    }
    m.load_en_i = 0; m.rst_i = 0; m.clk_i = 0; m.eval();
    uint64_t cycles = 0, sent = 0, received = 0, commits = 0, idle = 0;
    const uint64_t total = boot.size() + payload.size();
    const char *status = "ok";
    int result = 0;
    // After the requested response, observe a bounded quiet period so an
    // immediately duplicated/extra output fails rather than being truncated.
    uint64_t drained = 0;
    while (received < expected || drained < drain_cycles) {
        const bool response_complete = received >= expected;
        if (cycles >= max_cycles) { status = "cycle_limit"; result = 3; break; }
        m.tick_i = (cycles % clk_mhz) == 0;
        m.clk_i = 0; m.eval();
        const bool ov = m.link0_out_valid_o;
        const uint8_t od = m.link0_out_d_o;
        // sent advances only after ACK, preserving the byte through the edge.
        m.link0_in_valid_i = sent < total;
        if (sent < total)
            m.link0_in_d_i = sent < boot.size() ? boot[sent] : payload[sent - boot.size()];
        m.link0_out_ack_i = ov;
        m.eval();
        const bool ack = m.link0_in_valid_i && m.link0_in_ack_o;
        m.clk_i = 1; m.eval();
        if (trace.tr) {
            if (m.e_we_o) trace.note_engine(m.e_waddr_o, m.e_wbe_o, m.e_wdata_o);
            if (m.wr_valid_o) {
                if (m.wr_copy_word_o) {
                    for (int lane = 0; lane < 4; lane++) trace.note_byte(m.wr_addr_o, 1u << lane, m.wr_data_o);
                } else if (m.wr_be_o == 0xF) trace.note_word(m.wr_addr_o, m.wr_data_o);
                else if (m.wr_be_o) trace.note_byte(m.wr_addr_o, m.wr_be_o, m.wr_data_o);
            }
        }
        const bool commit = m.trace_valid_o;
        if (commit) {
            ++commits;
            if (trace.records < trace.steps) {
                trace.emit(m.trace_pc_o, m.trace_fn_o, m.trace_op_o,
                           m.trace_a_o, m.trace_b_o, m.trace_c_o, m.trace_wptr_o);
                ++trace.records;
            } else { trace.wa.clear(); trace.wo.clear(); trace.wn.clear(); }
        }
        if (ack) ++sent;
        if (ov) {
            if (fputc(od, out) == EOF) { status = "output_error"; result = 2; break; }
            ++received;
            if (received > expected) { status = "extra_output"; result = 6; break; }
        }
        m.clk_i = 0; m.eval(); m.link0_out_ack_i = 0; m.eval();
        ++cycles;
        if (response_complete) ++drained;
        // Commits count as forward progress, so long computations are allowed.
        idle = (ack || ov || commit) ? 0 : idle + 1;
        if (m.error_o) { status = "core_error"; result = 5; break; }
        if (Verilated::gotFinish()) { status = "simulation_finished"; result = 5; break; }
        if (idle >= idle_cycles && received < expected) {
            status = "idle_limit"; result = 4; break;
        }
    }
    m.final();
    if (fclose(out) != 0) { status = "output_error"; result = 2; }
    if (trace.tr && fclose(trace.tr) != 0) { status = "trace_error"; result = 2; }
    printf("{\"status\":\"%s\",\"cycles\":%llu,\"program_bytes\":%llu,"
           "\"input_bytes\":%llu,\"output_bytes\":%llu,\"commits\":%llu,\"drain_cycles\":%llu}\n",
           status, (unsigned long long)cycles,
           (unsigned long long)(sent < boot.size() ? sent : boot.size()),
           (unsigned long long)(sent > boot.size() ? sent - boot.size() : 0),
           (unsigned long long)received, (unsigned long long)commits,
           (unsigned long long)drained);
    return result;
}
