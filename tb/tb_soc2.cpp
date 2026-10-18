// Two real T425s joined by the existing parallel Link1/Link2 network.
// --link-stream boots core0 through its unused public Link0 endpoint;
// --link-stream2 does the same for core1, or --boot-core1 leaves core1's
// boot receiver waiting for core0's original raw count-load over the network.
// No RAM, timer or architectural-register preload occurs in this harness.

#include "Vsoc2.h"
#include "verilated.h"
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <map>
#include <string>
#include <vector>
#include <cstdint>
#include <cerrno>
#include <climits>

// one core's software RAM mirror + pending write-channel queue
struct CoreIo {
    std::map<uint32_t, uint32_t> mirror;
    std::vector<uint32_t> wr_addr, wr_old, wr_new;
    FILE *tr = nullptr;
    long records = 0;

    void note_word(uint32_t a, uint32_t nv) {
        uint32_t ov = 0;
        uint32_t base = a & ~3u;
        auto it = mirror.find(base);
        if (it != mirror.end()) ov = it->second;
        mirror[base] = nv;
        wr_addr.push_back(a); wr_old.push_back(ov); wr_new.push_back(nv);
    }
    void note_byte(uint32_t addr, uint32_t be, uint32_t data) {
        uint32_t base = addr & ~3u;
        for (unsigned lane = 0; lane < 4; ++lane) {
            if (!(be & (1u << lane))) continue;
            uint32_t shift = 8u * lane;
            uint32_t oldw = mirror[base];
            uint32_t oldb = (oldw >> shift) & 0xff;
            uint32_t newb = (data >> shift) & 0xff;
            mirror[base] = (oldw & ~(0xffu << shift)) | (newb << shift);
            wr_addr.push_back(base + lane); wr_old.push_back(oldb); wr_new.push_back(newb);
        }
    }
    // Engine RAM-port write (link DMA): update the mirror but emit no record
    // (it is transport-internal, like the golden model's mem.w8 calls).
    void note_engine(uint32_t we, uint32_t addr, uint32_t be, uint32_t data) {
        if (!we) return;
        if (be == 0xF) { mirror[addr & ~3u] = data; return; }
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
        if (fflush(tr) || ferror(tr)) { fprintf(stderr, "CPU trace write failed\n"); exit(2); }
        wr_addr.clear(); wr_old.clear(); wr_new.clear();
    }
};

struct HostInput {
    std::vector<uint8_t> bytes;
    size_t sent = 0;
    uint32_t entry = 0x80000070u, workspace = 0x80001000u;
    bool loader_exit = false, entered = false;
    long body_records = 0;

    void load(const char *path) {
        FILE *file = fopen(path, "rb");
        if (!file) { perror(path); exit(2); }
        uint8_t buffer[4096]; size_t count;
        while ((count = fread(buffer, 1, sizeof buffer, file)))
            bytes.insert(bytes.end(), buffer, buffer + count);
        bool failed = ferror(file); fclose(file);
        if (failed || bytes.empty() || bytes[0] < 2 || bytes.size() < 1u + bytes[0]) {
            fprintf(stderr, "incomplete primary count-load: %s\n", path); exit(2);
        }
    }
    bool valid() const { return sent < bytes.size(); }
    uint8_t data() const { return valid() ? bytes[sent] : 0; }
    void observe(uint32_t pc, uint32_t fn, uint32_t a, uint32_t b, uint32_t c,
                 uint32_t wptr, CoreIo &io, bool raw) {
        if (!raw && pc >= 0x80000f00u && pc < 0x80000fc0u && fn == 0) {
            if (a || b || c || wptr != workspace || valid() ||
                io.mirror[0x80000024u] != 0x80000000u ||
                io.mirror[0x80000028u] != 0x80000000u) {
                fprintf(stderr, "incorrect canonical loader exit\n"); exit(3);
            }
            loader_exit = true;
        }
        if (!entered && pc == entry && (raw || loader_exit)) entered = true;
        if (entered) ++body_records;
    }
};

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

static uint64_t parse_unsigned(const char *value, uint64_t maximum) {
    errno = 0; char *end = nullptr;
    unsigned long long number = strtoull(value, &end, 0);
    if (!*value || *value == '-' || errno || *end || number > maximum) {
        fprintf(stderr, "invalid unsigned argument: %s\n", value); exit(2);
    }
    return number;
}

int main(int argc, char **argv) {
    Verilated::commandArgs(argc, argv);

    HostInput host0, host1;
    long max_instructions = 1000, max_cycles = 1000000;
    const char *stream0 = nullptr, *stream1 = nullptr;
    bool invalid_option = false, core1_metadata_given = false;
    const char *tr0 = nullptr, *tr1 = nullptr;
    const char *mo0 = nullptr, *mo1 = nullptr;
    bool boot_core1 = false;

    for (int i = 1; i < argc; i++) {
        if (!strcmp(argv[i], "--link-stream") && i + 1 < argc) stream0 = argv[++i];
        else if (!strcmp(argv[i], "--link-stream2") && i + 1 < argc) stream1 = argv[++i];
        else if (!strcmp(argv[i], "--entry0") && i + 1 < argc) host0.entry = uint32_t(parse_unsigned(argv[++i], UINT32_MAX));
        else if (!strcmp(argv[i], "--entry1") && i + 1 < argc) {
            core1_metadata_given = true; host1.entry = uint32_t(parse_unsigned(argv[++i], UINT32_MAX));
        }
        else if (!strcmp(argv[i], "--wptr0") && i + 1 < argc) host0.workspace = uint32_t(parse_unsigned(argv[++i], UINT32_MAX));
        else if (!strcmp(argv[i], "--wptr1") && i + 1 < argc) {
            core1_metadata_given = true; host1.workspace = uint32_t(parse_unsigned(argv[++i], UINT32_MAX));
        }
        else if (!strcmp(argv[i], "--max-instructions") && i + 1 < argc) max_instructions = long(parse_unsigned(argv[++i], LONG_MAX));
        else if (!strcmp(argv[i], "--max-cycles") && i + 1 < argc) max_cycles = long(parse_unsigned(argv[++i], LONG_MAX));
        else if (!strcmp(argv[i], "--trace-out") && i + 1 < argc) tr0 = argv[++i];
        else if (!strcmp(argv[i], "--trace-out2") && i + 1 < argc) tr1 = argv[++i];
        else if (!strcmp(argv[i], "--mem-out") && i + 1 < argc) mo0 = argv[++i];
        else if (!strcmp(argv[i], "--mem-out2") && i + 1 < argc) mo1 = argv[++i];
        else if (!strcmp(argv[i], "--boot-core1")) boot_core1 = true;
        else invalid_option = true;
    }

    auto valid_metadata = [](const HostInput &host) {
        return (host.entry == 0x80000070u || host.entry == 0x80000080u) &&
            !(host.workspace & 3u) && host.workspace >= 0x80000090u &&
            host.workspace <= 0x80001000u;
    };
    if (invalid_option || !stream0 || (boot_core1 ? stream1 != nullptr : stream1 == nullptr) ||
        max_instructions < 1 || max_cycles < 1 || !valid_metadata(host0) ||
        !valid_metadata(host1) || (boot_core1 && core1_metadata_given)) {
        fprintf(stderr, "require canonical streams for both cores or --boot-core1, supported entry/workspace and positive limits\n");
        return 2;
    }
    host0.load(stream0);
    if (!boot_core1) host1.load(stream1);
    auto *m = new Vsoc2;
    CoreIo io0, io1;
    m->boot0_iptr_i = m->boot1_iptr_i = 0;
    m->boot0_en_i = m->boot1_en_i = 1;
    m->load0_en_i = m->load1_en_i = 0;
    m->load0_widx_i = m->load1_widx_i = 0;
    m->load0_data_i = m->load1_data_i = 0;
    m->host0_in_d_i = m->host1_in_d_i = 0;
    m->host0_in_valid_i = m->host1_in_valid_i = 0;
    m->clk_i = 0; m->rst_i = 1; m->eval();
    m->clk_i = 1; m->eval(); m->clk_i = 0; m->eval();
    if (m->trace0_valid_o || m->trace1_valid_o || m->wr0_valid_o || m->wr1_valid_o) {
        fprintf(stderr, "reset emitted architectural observation\n"); return 3;
    }
    m->rst_i = 0;
    if (tr0) io0.tr = fopen(tr0, "w");
    if (tr1) io1.tr = fopen(tr1, "w");
    if ((tr0 && !io0.tr) || (tr1 && !io1.tr)) { perror("CPU trace"); return 2; }

    int exit_code = 3;
    long cyc = 0;
    for (; cyc < max_cycles; cyc++) {
        m->host0_in_valid_i = host0.valid(); m->host0_in_d_i = host0.data();
        m->host1_in_valid_i = host1.valid(); m->host1_in_d_i = host1.data();
        m->eval();
        bool accepted0 = host0.valid() && m->host0_in_ack_o;
        bool accepted1 = m->host1_in_valid_i && m->host1_in_ack_o;
        m->clk_i = 1; m->eval();
        if (accepted0) ++host0.sent;
        if (accepted1) ++host1.sent;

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
            host0.observe(m->trace0_pc_o, m->trace0_fn_o, m->trace0_a_o,
                          m->trace0_b_o, m->trace0_c_o, m->trace0_wptr_o, io0, false);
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
            host1.observe(m->trace1_pc_o, m->trace1_fn_o, m->trace1_a_o,
                          m->trace1_b_o, m->trace1_c_o, m->trace1_wptr_o, io1, boot_core1);
            io1.records++;
        }

        m->clk_i = 0; m->eval();

        if (m->error0_o || m->error1_o) {
            fprintf(stderr, "CORE ERROR (fatal halt) core%d\n", m->error0_o ? 0 : 1);
            exit_code = 5; break;
        }
        if (m->halted0_o && m->halted1_o) {
            if (host0.entered && host1.entered && !host0.valid() && !host1.valid()) exit_code = 0;
            break;
        }
        if (host0.body_records >= max_instructions && host1.body_records >= max_instructions &&
            !host0.valid() && !host1.valid()) {
            exit_code = 0; break;
        }
    }

    if (exit_code == 3) fprintf(stderr, "SoC boot/execution timeout: host0=%zu/%zu host1=%zu/%zu body0=%ld body1=%ld\n",
        host0.sent, host0.bytes.size(), host1.sent, host1.bytes.size(), host0.body_records, host1.body_records);
    if (io0.tr) fclose(io0.tr);
    if (io1.tr) fclose(io1.tr);
    dump_mem(mo0, io0.mirror);
    dump_mem(mo1, io1.mirror);

    delete m;
    return exit_code;
}
