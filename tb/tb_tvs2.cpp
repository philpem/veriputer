// Batch Link0 transport for external TVS2 bootstrap streams and memory dumps.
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
#include <filesystem>
#include <system_error>
#include <sstream>
#include <algorithm>
#include <cctype>
#include <set>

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

// Every operation, including reset and peek replies, uses the same absolute
// cycle budget. A missing ACK never becomes an invented byte or a stale reply.
struct Host {
    Vt425_top m;
    Trace trace;
    uint64_t cycles = 0, max_cycles = 0, clk_mhz = 20;
    uint64_t program_bytes = 0, predecessor_bytes = 0, recovery_bytes = 0, unexpected_output = 0;
    std::vector<uint8_t> response;
    bool capture = false, boot_seen = false, boot_rearmed = false;

    void clock() {
        if (cycles >= max_cycles) throw "cycle_limit";
        m.tick_i = cycles % clk_mhz == 0;
        m.clk_i = 0; m.eval();
        bool ov = m.link0_out_valid_o;
        uint8_t od = m.link0_out_d_o;
        m.link0_out_ack_i = ov;
        m.eval();
        m.clk_i = 1; m.eval();
        if (trace.tr) {
            if (m.e_we_o) trace.note_engine(m.e_waddr_o, m.e_wbe_o, m.e_wdata_o);
            if (m.wr_valid_o) {
                if (m.wr_copy_word_o) {
                    for (int i = 0; i < 4; ++i)
                        trace.note_byte(m.wr_addr_o, 1u << i, m.wr_data_o);
                } else if (m.wr_be_o == 15) trace.note_word(m.wr_addr_o, m.wr_data_o);
                else if (m.wr_be_o) trace.note_byte(m.wr_addr_o, m.wr_be_o, m.wr_data_o);
            }
            if (m.trace_valid_o) {
                trace.emit(m.trace_pc_o, m.trace_fn_o, m.trace_op_o,
                           m.trace_a_o, m.trace_b_o, m.trace_c_o, m.trace_wptr_o);
                ++trace.records;
            }
        }
        if (ov) {
            if (capture) response.push_back(od);
            else ++unexpected_output;
        }
        m.clk_i = 0; m.eval();
        m.link0_out_ack_i = 0; m.eval();
        ++cycles;
        if (m.boot_done_o) boot_seen = true;
        else if (boot_seen) boot_rearmed = true;
        if (Verilated::gotFinish()) throw "simulation_finished";
        if (m.error_o) throw "core_error";
    }
    void run(uint64_t count) { for (uint64_t i = 0; i < count; ++i) clock(); }
    void reset(bool analyse) {
        m.link0_in_valid_i = 0;
        m.analyse_i = analyse;
        m.rst_i = 1;
        run(32);
        m.rst_i = 0;
        m.analyse_i = 0;
        m.eval();
        trace.wa.clear(); trace.wo.clear(); trace.wn.clear();
    }
    void initialise(bool analyse) {
        m.memory_init_hold_i = 0;
        m.clk_i = 0; m.rst_i = 1; m.load_en_i = 0;
        m.boot_en_i = 1; m.boot_iptr_i = 0x80000070u; m.bootfromrom_i = 0;
        m.analyse_i = 0; m.errorin_i = 0; m.eventreq_i = 0; m.tick_i = 0;
        m.link0_in_d_i = 0; m.link0_in_valid_i = 0; m.link0_out_ack_i = 0;
        m.link1_in_d_i = 0; m.link1_in_valid_i = 0; m.link1_out_ack_i = 0;
        m.link2_in_d_i = 0; m.link2_in_valid_i = 0; m.link2_out_ack_i = 0;
        m.link3_in_d_i = 0; m.link3_in_valid_i = 0; m.link3_out_ack_i = 0;
        reset(analyse);
    }
    void send(uint8_t byte) {
        m.link0_in_d_i = byte;
        m.link0_in_valid_i = 1;
        m.eval();
        while (!m.link0_in_ack_o) clock();
        clock();
        m.link0_in_valid_i = 0;
        m.eval();
    }
    void word(uint32_t value) {
        for (int i = 0; i < 4; ++i) send(value >> (8 * i));
    }
    void poke(uint32_t address, uint32_t value) {
        send(0); word(address); word(value);
    }
    void drain_poke() {
        // The final data ACK enters BsPoke. The public engine write request
        // stays asserted until mem_ready completes that write (link_boot).
        if (!m.e_we_o || m.e_waddr_o != 0x800001fcu) throw "poke_drain_missing";
        while (m.e_we_o) clock();
    }
    void prefill(uint32_t fill) {
        for (uint32_t a = 0x80000000u; a < 0x80000200u; a += 4) poke(a, fill);
        drain_poke();
    }
    void dump(FILE *out) {
        capture = true;
        for (uint32_t address = 0x80000000u; address < 0x80000200u; address += 4) {
            response.clear();
            send(1); word(address);
            while (response.size() < 4) clock();
            if (response.size() != 4) throw "extra_output";
            if (fwrite(response.data(), 1, 4, out) != 4) throw "output_error";
        }
        capture = false;
    }
    void wait_rearm(uint64_t budget) {
        for (uint64_t i = 0; i < budget && !boot_rearmed; ++i) clock();
        if (!boot_rearmed) throw "run_limit";
    }
    void load(const std::vector<uint8_t> &bytes, uint64_t &sent) {
        boot_seen = false; boot_rearmed = false;
        for (uint8_t byte : bytes) { send(byte); ++sent; }
    }
};

// Compare lexical aliases even when an output does not exist yet, and
// existing inode aliases (hardlinks) before any fopen can truncate an input.
static bool same_path(const char *a, const char *b) {
    if (!a || !b) return false;
    std::error_code error_a, error_b;
    auto canonical_a = std::filesystem::weakly_canonical(a, error_a);
    auto canonical_b = std::filesystem::weakly_canonical(b, error_b);
    if (error_a || error_b) throw "cannot normalise input/output paths";
    if (canonical_a == canonical_b) return true;
    std::error_code equivalent_error;
    return std::filesystem::equivalent(a, b, equivalent_error) && !equivalent_error;
}

struct SessionCase {
    std::string name, program, output, recovery, metadata;
    uint64_t fill = 0, analyse = 0, selected = 0;
    std::vector<uint8_t> boot, recovery_boot;
};

static bool read_plan(const char *path, std::vector<SessionCase> &cases) {
    std::ifstream file(path);
    if (!file) return false;
    std::string line;
    while (std::getline(file, line)) {
        if (line.empty() || line.find('\r') != std::string::npos) return false;
        std::vector<std::string> fields;
        std::istringstream row(line);
        std::string field;
        while (std::getline(row, field, '\t')) fields.push_back(field);
        if (fields.size() != 8) return false;
        SessionCase c;
        c.name = fields[0]; c.program = fields[1]; c.output = fields[2];
        c.recovery = fields[5] == "-" ? "" : fields[5]; c.metadata = fields[6];
        if (c.name.empty() || !std::all_of(c.name.begin(), c.name.end(),
            [](unsigned char ch) { return std::isalnum(ch) || ch == '_'; }) ||
            c.program.empty() || c.output.empty() || c.metadata.empty() ||
            !number(fields[3].c_str(), c.fill) || (c.fill != 0 && c.fill != 0xffffffffu) ||
            !number(fields[4].c_str(), c.analyse) || c.analyse > 1 ||
            !number(fields[7].c_str(), c.selected) || c.selected > 1 ||
            !read_binary(c.program.c_str(), c.boot) || c.boot.empty() ||
            (!c.recovery.empty() && (!read_binary(c.recovery.c_str(), c.recovery_boot) || c.recovery_boot.empty())))
            return false;
        for (const auto &previous : cases) if (previous.name == c.name) return false;
        cases.push_back(std::move(c));
    }
    return !cases.empty();
}

static int session_main(const char *plan, const char *trace_path, uint64_t max_cycles,
                        uint64_t run_cycles, uint64_t recovery_wait, uint64_t clk_mhz) {
    std::vector<SessionCase> cases;
    if (!read_plan(plan, cases)) { fprintf(stderr, "invalid session plan\n"); return 2; }
    std::vector<std::string> inputs{plan}, outputs;
    if (trace_path) outputs.push_back(trace_path);
    for (const auto &c : cases) {
        inputs.push_back(c.program);
        if (!c.recovery.empty()) inputs.push_back(c.recovery);
        outputs.push_back(c.output); outputs.push_back(c.metadata);
    }
    try {
        // Canonicalise once: a full plan has >1,000 destinations. Repeating
        // weakly_canonical for every pair needlessly performs millions of stats.
        std::set<std::filesystem::path> input_paths, output_paths;
        std::vector<std::string> existing_inputs, existing_outputs;
        for (const auto &input : inputs) {
            std::error_code error;
            auto normal = std::filesystem::weakly_canonical(input, error);
            if (error) throw "cannot normalise input/output paths";
            input_paths.insert(normal);
            if (std::filesystem::exists(input, error)) existing_inputs.push_back(input);
            if (error) throw "cannot inspect input/output paths";
        }
        for (const auto &output : outputs) {
            std::error_code error;
            auto normal = std::filesystem::weakly_canonical(output, error);
            if (error) throw "cannot normalise input/output paths";
            if (input_paths.count(normal) || !output_paths.insert(normal).second)
                throw "input/output paths must be distinct";
            if (std::filesystem::exists(output, error)) {
                for (const auto &input : existing_inputs)
                    if (same_path(output.c_str(), input.c_str())) throw "input/output paths must be distinct";
                for (const auto &prior : existing_outputs)
                    if (same_path(output.c_str(), prior.c_str())) throw "input/output paths must be distinct";
                existing_outputs.push_back(output);
            }
            if (error) throw "cannot inspect input/output paths";
        }
    } catch (const char *error) { fprintf(stderr, "%s\n", error); return 2; }
    if (cases.size() > std::numeric_limits<uint64_t>::max() / max_cycles) {
        fprintf(stderr, "session cycle limit overflow\n"); return 2;
    }
    const uint64_t total_limit = cases.size() * max_cycles;
    Host h; h.max_cycles = total_limit; h.clk_mhz = clk_mhz;
    if (trace_path) {
        h.trace.tr = fopen(trace_path, "w");
        if (!h.trace.tr) { perror(trace_path); return 2; }
    }
    try { h.initialise(false); }
    catch (const char *error) {
        fprintf(stderr, "%s\n", error);
        if (h.trace.tr) fclose(h.trace.tr);
        return 3;
    }
    int failed = 0;
    uint64_t completed_cases = 0;
    for (const auto &c : cases) {
        const uint64_t began = h.cycles;
        h.max_cycles = max_cycles > total_limit - began ? total_limit : began + max_cycles;
        h.program_bytes = h.recovery_bytes = h.unexpected_output = 0;
        h.capture = false; h.response.clear();
        const char *status = "ok";
        uint64_t output_bytes = 0;
        FILE *out = fopen(c.output.c_str(), "wb");
        if (!out) { perror(c.output.c_str()); failed = 2; break; }
        try {
            h.prefill(c.fill);
            // tboldr 1.1 resets normally before loading, or asserts Analyse
            // with -a. Reset does not refill RAM or invent bootstrap registers.
            h.reset(c.analyse);
            h.load(c.boot, h.program_bytes);
            if (!c.recovery.empty()) {
                h.run(recovery_wait);
                h.reset(false);
                h.load(c.recovery_boot, h.recovery_bytes);
            }
            h.wait_rearm(run_cycles);
            h.dump(out); h.run(32);
            output_bytes = 512;
            if (h.unexpected_output) throw "unexpected_link_output";
        } catch (const char *error) {
            status = error; failed = 1;
            long size = ftell(out); output_bytes = size > 0 ? size : 0;
        }
        if (fclose(out)) { status = "output_error"; failed = 1; }
        FILE *metadata = fopen(c.metadata.c_str(), "w");
        if (!metadata) { perror(c.metadata.c_str()); failed = 2; break; }
        fprintf(metadata, "{\"case\":\"%s\",\"status\":\"%s\",\"cycles\":%llu,"
            "\"program_bytes\":%llu,\"recovery_bytes\":%llu,\"output_bytes\":%llu,"
            "\"unexpected_output_bytes\":%llu,\"selected\":%llu}\n",
            c.name.c_str(), status, (unsigned long long)(h.cycles-began),
            (unsigned long long)h.program_bytes, (unsigned long long)h.recovery_bytes,
            (unsigned long long)output_bytes, (unsigned long long)h.unexpected_output,
            (unsigned long long)c.selected);
        if (fclose(metadata)) { failed = 2; break; }
        ++completed_cases;
        // A transport failure makes subsequent hardware history unqualified.
        // Stop rather than fabricating dependent snapshots after a failed row.
        if (failed) break;
    }
    h.m.final();
    if (h.trace.tr && fclose(h.trace.tr)) failed = 2;
    printf("{\"status\":\"%s\",\"session_cases\":%llu,\"planned_cases\":%llu,\"cycles\":%llu}\n",
        failed ? "error" : "ok", (unsigned long long)completed_cases,
        (unsigned long long)cases.size(), (unsigned long long)h.cycles);
    return failed;
}

int main(int argc, char **argv) {
    Verilated::commandArgs(argc, argv);
    const char *program = nullptr, *output = nullptr, *recovery = nullptr, *trace = nullptr;
    const char *predecessor = nullptr, *session_plan = nullptr;
    uint64_t fill = 0, max_cycles = 20000000, run_cycles = 200000, clk_mhz = 20;
    uint64_t analyse_boot = 0;
    uint64_t predecessor_fill = 0, no_loader_reset = 0, recovery_wait = 0;
    for (int i = 1; i < argc; ++i) {
        if (i + 1 >= argc) { fprintf(stderr, "missing option value\n"); return 2; }
        const char *arg = argv[i], *value = argv[++i];
        if (!strcmp(arg, "--session-plan")) session_plan = value;
        else if (!strcmp(arg, "--program")) program = value;
        else if (!strcmp(arg, "--output")) output = value;
        else if (!strcmp(arg, "--recovery-program")) recovery = value;
        else if (!strcmp(arg, "--trace-out")) trace = value;
        else if (!strcmp(arg, "--predecessor-program")) predecessor = value;
        else {
            uint64_t *dest = nullptr;
            if (!strcmp(arg, "--fill")) dest = &fill;
            else if (!strcmp(arg, "--predecessor-fill")) dest = &predecessor_fill;
            else if (!strcmp(arg, "--max-cycles")) dest = &max_cycles;
            else if (!strcmp(arg, "--run-cycles")) dest = &run_cycles;
            else if (!strcmp(arg, "--clk-mhz")) dest = &clk_mhz;
            else if (!strcmp(arg, "--analyse-boot")) dest = &analyse_boot;
            else if (!strcmp(arg, "--no-loader-reset")) dest = &no_loader_reset;
            else if (!strcmp(arg, "--recovery-wait-cycles")) dest = &recovery_wait;
            if (!dest || !number(value, *dest)) {
                fprintf(stderr, "invalid option: %s %s\n", arg, value); return 2;
            }
        }
    }
    if (!recovery_wait) {
        if (clk_mhz > std::numeric_limits<uint64_t>::max() / 200000) return 2;
        recovery_wait = clk_mhz * 200000; // sleep.exe 0.2 at clocks per microsecond
    }
    if (session_plan) {
        if (program || output || recovery || predecessor || analyse_boot || no_loader_reset ||
            !max_cycles || !run_cycles || !clk_mhz) {
            fprintf(stderr, "invalid session options\n"); return 2;
        }
        return session_main(session_plan, trace, max_cycles, run_cycles, recovery_wait, clk_mhz);
    }
    if (!program || !output || !max_cycles || !run_cycles || !clk_mhz ||
        analyse_boot > 1 || no_loader_reset > 1 || (fill != 0 && fill != 0xffffffffu) ||
        (predecessor_fill != 0 && predecessor_fill != 0xffffffffu) ||
        (predecessor && analyse_boot)) {
        fprintf(stderr, "usage: tvs2_sim --program PATH --output PATH "
                        "[--fill 0|0xffffffff] [--max-cycles N] [--run-cycles N] "
                        "[--clk-mhz N] [--analyse-boot 0|1] "
                        "[--recovery-program PATH] [--trace-out PATH] "
                        "[--predecessor-program PATH] [--predecessor-fill 0|0xffffffff]\n"); return 2;
    }
    try {
        if (same_path(program, output) || same_path(recovery, output) ||
            same_path(predecessor, output) || same_path(trace, output) ||
            same_path(trace, program) || same_path(trace, recovery) ||
            same_path(trace, predecessor)) {
            fprintf(stderr, "input/output paths must be distinct\n"); return 2;
        }
    } catch (const char *failure) {
        fprintf(stderr, "%s\n", failure); return 2;
    }
    std::vector<uint8_t> boot, recovery_boot, predecessor_boot;
    if (!read_binary(program, boot) || boot.empty() ||
        (recovery && (!read_binary(recovery, recovery_boot) || recovery_boot.empty())) ||
        (predecessor && (!read_binary(predecessor, predecessor_boot) || predecessor_boot.empty()))) {
        fprintf(stderr, "cannot read boot stream\n"); return 2;
    }
    FILE *out = fopen(output, "wb");
    if (!out) { perror(output); return 2; }
    Host h;
    h.max_cycles = max_cycles; h.clk_mhz = clk_mhz;
    if (trace) {
        h.trace.tr = fopen(trace, "w");
        if (!h.trace.tr) { perror(trace); fclose(out); return 2; }
    }
    const char *status = "ok";
    int result = 0;
    uint64_t output_bytes = 0;
    try {
        h.initialise(no_loader_reset ? analyse_boot : false);
        if (predecessor) {
            h.prefill(predecessor_fill);
            if (!no_loader_reset) h.reset(false);
            h.load(predecessor_boot, h.predecessor_bytes);
            h.wait_rearm(run_cycles);
            // Replay the preceding physical-board case through its real peek
            // transactions. Its bytes are neither compared nor substituted
            // into the target output; only hardware bootstrap context survives.
            FILE *discard = tmpfile();
            if (!discard) throw "output_error";
            try { h.dump(discard); }
            catch (...) { fclose(discard); throw; }
            if (fclose(discard)) throw "output_error";
            if (h.unexpected_output) throw "unexpected_link_output";
        }
        h.prefill(fill);
        if (!no_loader_reset) h.reset(analyse_boot);
        h.load(boot, h.program_bytes);
        if (recovery) {
            // TVS2 sleeps 0.2 seconds before boot_32. Public tboldr 1.1
            // performs an ordinary reset before this recovery stream too;
            // it does not request Analyse for the HaltOnError path.
            h.run(recovery_wait);
            h.reset(false);
            h.load(recovery_boot, h.recovery_bytes);
            h.wait_rearm(run_cycles);
        } else {
            // TVS2 payloads execute START to return to the bootstrap receiver.
            // Observe that hardware event; idle/halted execution is insufficient.
            h.wait_rearm(run_cycles);
        }
        h.dump(out);
        // A bounded quiet period rejects delayed duplicate/unsolicited replies.
        h.run(32);
        output_bytes = 512;
        if (h.unexpected_output) throw "unexpected_link_output";
    } catch (const char *failure) {
        status = failure;
        result = !strcmp(failure, "cycle_limit") ? 3 : 5;
        long n = ftell(out);
        output_bytes = n > 0 ? static_cast<uint64_t>(n) : 0;
    }
    h.m.final();
    if (fclose(out)) { status = "output_error"; result = 2; }
    if (h.trace.tr && fclose(h.trace.tr)) { status = "trace_error"; result = 2; }
    printf("{\"status\":\"%s\",\"cycles\":%llu,\"program_bytes\":%llu,"
           "\"predecessor_bytes\":%llu,\"recovery_bytes\":%llu,\"output_bytes\":%llu,\"unexpected_output_bytes\":%llu}\n",
           status, (unsigned long long)h.cycles, (unsigned long long)h.program_bytes,
           (unsigned long long)h.predecessor_bytes, (unsigned long long)h.recovery_bytes,
           (unsigned long long)output_bytes,
           (unsigned long long)h.unexpected_output);
    return result;
}
