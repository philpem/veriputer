// tb_ispy_net.cpp - Unix-socket host-link transport for a PARAMETERISED T425
// network (ispy topology regression).
//
// rtl/simulation/ispy_net.v wraps 1..3 t425_top cores selected by the build-time
// TOPOLOGY/NODES parameters. Node 0's Link0 parallel byte lane is exposed on
// the AF_UNIX socket ispy speaks; the network links are wired inside the
// wrapper. Node 0 count-loads its bootstrap from the host; nodes 1 and 2
// count-load theirs from node 0 over the network - the standard transputer
// network bring-up.
//
// The socket protocol, reset/hold convention, lane handshake, trace / RAM
// mirror and exit codes mirror tb/tb_ispy.cpp and tb/tb_ispy2.cpp exactly.
// All cores are reset together (RAM retained in each); nodes 1/2
// have no RAM image. Per-core commit traces / mirrors are written to distinct
// files (--trace-out{,2,3} / --mem-out{,2,3}); ports for a node not built into
// the current TOPOLOGY read as zero and simply produce no records.
//
//   ./ispy_net_sim --socket /tmp/t425-ispy.sock [--entry 0x80000070]
//                  [--steps 400] [--max-cycles 20000000]
//                  [--trace-out rtl0.jsonl] [--trace-out2 rtl1.jsonl]
//                  [--trace-out3 rtl2.jsonl]
//                  [--mem-out mem0.json] [--mem-out2 mem1.json]
//                  [--mem-out3 mem2.json] [--timeout-secs 10]
//
// Readiness: prints "LISTEN <socket-path>\n" (flushed) before accept().
// Optional demand reads: first command 'V' -> framed 'v' version 1.
// 'r' + u32 count + u64 microseconds requests bytes up to one simulated
// deadline; framed 'd' payloads end with 't' status 0 (full) or 1 (expired).
// 'P' -> framed 'p' readiness byte; excess output remains queued.
// --clock-mhz sets nominal read time independently of RTL timer policy.
// Exit codes: 0 = 'Q'/client close, 2 = usage error, 3 = max-cycles,
//             4 = accept timeout, 5 = core fatal error.

#ifndef ISPY_NODES
#error "ISPY_NODES must match the elaborated NODES parameter"
#endif
static_assert(ISPY_NODES >= 1 && ISPY_NODES <= 3, "invalid ISPY node count");
#include "ispy_reserved_observer.h"
#include "ispy_ram_observer.h"
#include "Vispy_net.h"
#include "verilated.h"
#include "ispy_read_protocol.h"
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <cstdint>
#include <csignal>
#include <chrono>
#include <deque>
#include <map>
#include <string>
#include <vector>
#include <sys/socket.h>
#include <sys/un.h>
#include <sys/select.h>
#include <unistd.h>
#include <fcntl.h>
#include <errno.h>

// ---- CPU write mirror + commit trace (same contract as tb_ispy) ---------
struct Trace {
    std::map<uint32_t, uint32_t> mirror;   // software RAM image (old values)
    std::vector<uint32_t> wa, wo, wn;      // pending writes since last commit
    FILE *tr = nullptr;
    long records = 0;
    long steps = 400;

    void cancel_pending() { wa.clear(); wo.clear(); wn.clear(); }

    void note_word(uint32_t a, uint32_t nv) {
        uint32_t ov = 0;
        const uint32_t base = a & ~3u;
        auto it = mirror.find(base);
        if (it != mirror.end()) ov = it->second;
        mirror[base] = nv;
        wa.push_back(a); wo.push_back(ov); wn.push_back(nv);
    }
    void note_byte(uint32_t a, uint32_t be, uint32_t data) {
        const uint32_t base = a & ~3u;
        for (unsigned lane = 0; lane < 4; ++lane) {
            if (!(be & (1u << lane))) continue;
            const unsigned shift = 8 * lane;
            const uint32_t oldw = mirror[base];
            const uint32_t oldb = (oldw >> shift) & 255;
            const uint32_t newb = (data >> shift) & 255;
            mirror[base] = (oldw & ~(255u << shift)) | (newb << shift);
            wa.push_back(base + lane); wo.push_back(oldb); wn.push_back(newb);
        }
    }
    // The pre-edge RAM observer records accepted physical engine writes.
    // Apply each capture once; do not reconstruct unobserved setup here.
    // Engine DMA writes (boot load / hard-channel in) never reach the CPU
    // write channel, but the mirror must track them so a later CPU store over
    // a DMA-received address reports the right old value.
    void note_engine(uint32_t addr, uint32_t be, uint32_t data) {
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

// ---- link-lane driver + socket server -----------------------------------
struct Ispy {
    Vispy_net *m;
    long entry;
    long max_cycles;
    long cycles = 0;
    uint64_t read_cycles = 0;  // Includes every reset/load rising edge.
    uint64_t clock_mhz = 20;
    IspyReadProtocol reads;
    bool command_seen = false;
    bool protocol_error = false;
    long tick_period = 20;
    FILE *link_trace = nullptr;
    long link_events = 0;
    long max_link_events = 100000;

    void link_event(int node, int link, const char *direction, uint8_t byte) {
        if (link_trace && link_events < max_link_events) {
            fprintf(link_trace, "{\"cycle\":%ld,\"node\":%d,\"link\":%d,"
                    "\"direction\":\"%s\",\"byte\":%u}\n",
                    cycles, node, link, direction, (unsigned)byte);
            ++link_events;
        }
    }

    // node0 host (Link0) input lane: present a byte until the core acks it.
    std::deque<uint8_t> in_fifo;
    bool    in_present = false;
    uint8_t in_byte = 0;

    // node0 Link0 output lane: bytes captured from the core, framed as 'd'.
    std::vector<uint8_t> out_fifo;

    // socket framing
    int cfd = -1;
    std::vector<uint8_t> rxbuf;
    std::vector<uint8_t> outbuf;
    bool client_closed = false;

    // control flags raised by frame parsing
    bool reset_requested = false;
    bool analyse_pulse = false;
    bool error_query = false;
    bool quit = false;

    Trace *tr0 = nullptr;
    Trace *tr1 = nullptr;
    Trace *tr2 = nullptr;

    void queue_frame(uint8_t type, const uint8_t *payload, int len) {
        outbuf.push_back(type);
        outbuf.push_back((uint8_t)(len & 0xFF));
        outbuf.push_back((uint8_t)((len >> 8) & 0xFF));
        for (int i = 0; i < len; i++) outbuf.push_back(payload[i]);
    }

    void progress_reads() {
        reads.progress(read_cycles, [&](uint8_t type, const uint8_t *data, int len) {
            queue_frame(type, data, len);
        });
    }

    void flush_out() {
        while (!outbuf.empty()) {
            ssize_t n = send(cfd, outbuf.data(), outbuf.size(), MSG_NOSIGNAL);
            if (n > 0) {
                outbuf.erase(outbuf.begin(), outbuf.begin() + n);
            } else if (n < 0 && (errno == EAGAIN || errno == EWOULDBLOCK)) {
                break;
            } else {
                client_closed = true;
                break;
            }
        }
    }

    void service() {
        uint8_t buf[4096];
        for (;;) {
            ssize_t n = recv(cfd, buf, sizeof buf, 0);
            if (n > 0) {
                rxbuf.insert(rxbuf.end(), buf, buf + n);
            } else if (n == 0) {
                client_closed = true;
                return;
            } else if (errno == EAGAIN || errno == EWOULDBLOCK) {
                break;
            } else {
                client_closed = true;
                return;
            }
        }
        size_t i = 0;
        while (i < rxbuf.size()) {
            uint8_t t = rxbuf[i];
            if (t != 'V') command_seen = true;
            if (t == 'V') {
                if (command_seen || !reads.negotiate()) {
                    protocol_error = true; client_closed = true; return;
                }
                command_seen = true;
                const uint8_t version = 1;
                queue_frame('v', &version, 1);
                i++;
            } else if (t == 'r') {
                if (rxbuf.size() - i < 13) break;
                uint32_t count = 0;
                uint64_t timeout_us = 0;
                for (int k = 0; k < 4; k++)
                    count |= uint32_t(rxbuf[i + 1 + k]) << (8 * k);
                for (int k = 0; k < 8; k++)
                    timeout_us |= uint64_t(rxbuf[i + 5 + k]) << (8 * k);
                if (!reads.start(count, timeout_us, clock_mhz, read_cycles)) {
                    protocol_error = true; client_closed = true; return;
                }
                progress_reads();
                command_seen = true;
                i += 13;
            } else if (t == 'P' && reads.demand()) {
                const uint8_t ready = reads.ready() ? 1 : 0;
                queue_frame('p', &ready, 1);
                i++;
            } else if (t == 'D' || t == 'd') {
                if (rxbuf.size() - i < 3) break;
                int len = rxbuf[i + 1] | (rxbuf[i + 2] << 8);
                if (rxbuf.size() - i < (size_t)(3 + len)) break;
                if (t == 'd' && reads.demand()) {
                    protocol_error = true; client_closed = true; return;
                }
                if (t == 'D')
                    for (int k = 0; k < len; k++)
                        in_fifo.push_back(rxbuf[i + 3 + k]);
                if (getenv("ISPYSOCK_DEBUG")) {
                    fprintf(stderr, "RX %c len=%d:", t, len);
                    for (int k = 0; k < len; k++)
                        fprintf(stderr, " %02x", rxbuf[i + 3 + k]);
                    fprintf(stderr, "\n");
                }
                i += (size_t)(3 + len);
            } else if (t == 'R') { reset_requested = true; i += 1; }
            else if (t == 'A') { analyse_pulse = true; i += 1; }
            else if (t == 'Q') { quit = true; i += 1; }
            else if (t == 'E') { error_query = true; i += 1; }
            else {
                if (reads.demand()) { protocol_error = true; client_closed = true; return; }
                i++;  // Preserve legacy handling of unknown commands.
            }
        }
        rxbuf.erase(rxbuf.begin(), rxbuf.begin() + i);
    }

    // Physical reset retains RAM and its observed mirror.
    IspyReservedObserver reserved0, reserved1, reserved2;
    IspyRamObserver ram0, ram1, ram2;

    void do_reset() {
        m->rst_i = 1;

        m->host_in_valid_i = 0;
        m->host_out_ack_i = 0;
        for (int c = 0; c < 32; c++) {
            m->tick_i = (cycles % tick_period) == 0;
            m->clk_i = 0; m->eval();
            reserved0.capture(true);
            ram0.capture(m->rst_i);
            reserved1.capture(true);
            ram1.capture(m->rst_i);
            reserved2.capture(true);
            ram2.capture(m->rst_i);
            m->clk_i = 1; m->eval();
            ram0.apply(tr0);
            reserved0.apply(tr0);
            ram1.apply(tr1);
            reserved1.apply(tr1);
            ram2.apply(tr2);
            reserved2.apply(tr2);

            cycles++; read_cycles++;
            progress_reads();
        }
        if (tr0) tr0->cancel_pending();
        if (tr1) tr1->cancel_pending();
        if (tr2) tr2->cancel_pending();
        m->rst_i = 0;
        in_present = false;
        in_byte = 0;
        m->clk_i = 0; m->eval();
    }

    // one reference-clock cycle
    void tick() {
        m->tick_i = (cycles % tick_period) == 0;
        m->clk_i = 0; m->eval();

        // sample node0's Link0 out lane (combinational)
        bool ov = m->host_out_valid_o != 0;
        uint8_t od = (uint8_t)m->host_out_d_o;

        // drive node0's Link0 in lane
        if (in_present) {
            m->host_in_d_i = in_byte;
            m->host_in_valid_i = 1;
        } else if (!in_fifo.empty()) {
            in_byte = in_fifo.front(); in_fifo.pop_front();
            in_present = true;
            m->host_in_d_i = in_byte;
            m->host_in_valid_i = 1;
        } else {
            m->host_in_valid_i = 0;
        }
        m->host_out_ack_i = ov ? 1 : 0;
        m->eval();

        bool ack = m->host_in_ack_o != 0;
        // Sample handshakes before the edge: each record is one consumed byte.
        if (ack && in_present) link_event(0, 0, "host_to_node", in_byte);
        if (ov) link_event(0, 0, "node_to_host", od);
        for (int lane = 0; lane < 9; ++lane) {
            if (m->link_transfer_o & (1u << lane)) {
                uint8_t byte = (m->link_data_o[lane / 4] >> (8 * (lane % 4))) & 255;
                link_event(lane / 3, lane % 3 + 1, "node_to_node", byte);
            }
        }

        reserved0.capture();

        ram0.capture(m->rst_i);
        reserved1.capture();
        ram1.capture(m->rst_i);
        reserved2.capture();
        ram2.capture(m->rst_i);
        m->clk_i = 1; m->eval();

        // ---- node0 trace / mirror ----
        if (tr0) {
            ram0.apply(tr0);
            if (m->wr0_valid_o) {
                if (m->wr0_copy_word_o) {
                    for (int lane = 0; lane < 4; lane++) tr0->note_byte(m->wr0_addr_o, 1u << lane, m->wr0_data_o);
                } else if (m->wr0_be_o == 0xF) tr0->note_word(m->wr0_addr_o, m->wr0_data_o);
                else                    tr0->note_byte(m->wr0_addr_o, m->wr0_be_o, m->wr0_data_o);
            }
            reserved0.apply(tr0);
            if (m->trace0_valid_o && tr0->records < tr0->steps) {
                tr0->emit(m->trace0_pc_o, m->trace0_fn_o, m->trace0_op_o,
                          m->trace0_a_o, m->trace0_b_o, m->trace0_c_o, m->trace0_wptr_o);
                tr0->records++;
            }
        }
        // ---- node1 trace / mirror ----
        if (tr1) {
            ram1.apply(tr1);
            if (m->wr1_valid_o) {
                if (m->wr1_copy_word_o) {
                    for (int lane = 0; lane < 4; lane++) tr1->note_byte(m->wr1_addr_o, 1u << lane, m->wr1_data_o);
                } else if (m->wr1_be_o == 0xF) tr1->note_word(m->wr1_addr_o, m->wr1_data_o);
                else                    tr1->note_byte(m->wr1_addr_o, m->wr1_be_o, m->wr1_data_o);
            }
            reserved1.apply(tr1);
            if (m->trace1_valid_o && tr1->records < tr1->steps) {
                tr1->emit(m->trace1_pc_o, m->trace1_fn_o, m->trace1_op_o,
                          m->trace1_a_o, m->trace1_b_o, m->trace1_c_o, m->trace1_wptr_o);
                tr1->records++;
            }
        }
        // ---- node2 trace / mirror ----
        if (tr2) {
            ram2.apply(tr2);
            if (m->wr2_valid_o) {
                if (m->wr2_copy_word_o) {
                    for (int lane = 0; lane < 4; lane++) tr2->note_byte(m->wr2_addr_o, 1u << lane, m->wr2_data_o);
                } else if (m->wr2_be_o == 0xF) tr2->note_word(m->wr2_addr_o, m->wr2_data_o);
                else                    tr2->note_byte(m->wr2_addr_o, m->wr2_be_o, m->wr2_data_o);
            }
            reserved2.apply(tr2);
            if (m->trace2_valid_o && tr2->records < tr2->steps) {
                tr2->emit(m->trace2_pc_o, m->trace2_fn_o, m->trace2_op_o,
                          m->trace2_a_o, m->trace2_b_o, m->trace2_c_o, m->trace2_wptr_o);
                tr2->records++;
            }
        }

        if (ov) {
            if (reads.demand()) reads.capture(od, read_cycles + 1);
            else out_fifo.push_back(od);
        }
        if (in_present && ack) in_present = false;

        m->clk_i = 0; m->eval();
        m->host_out_ack_i = 0;
        m->eval();
        cycles++;
        read_cycles++;
    }
};

static void dump_mem(const char *path, Trace &tr) {
    if (!path) return;
    FILE *mf = fopen(path, "w");
    if (!mf) return;
    fprintf(mf, "{");
    bool first = true;
    for (auto &kv : tr.mirror) {
        fprintf(mf, "%s\"%08x\": %u", first ? "" : ", ", kv.first, kv.second);
        first = false;
    }
    fprintf(mf, "}\n");
    fclose(mf);
}

int main(int argc, char **argv) {
    Verilated::commandArgs(argc, argv);
    signal(SIGPIPE, SIG_IGN);

    const char *sock_path = nullptr;
    const char *trace_out = nullptr, *trace_out2 = nullptr, *trace_out3 = nullptr;
    const char *mem_out = nullptr, *mem_out2 = nullptr, *mem_out3 = nullptr;
    long entry = 0x80000070L;
    long steps = 400;
    long max_cycles = 20000000L;
    int timeout_secs = 10;
    long nominal_clock_mhz = 0;
    long link_delay = 0, tick_period = 20, max_link_events = 100000;
    const char *link_trace_path = nullptr;
    const char *progress_path = nullptr;

    for (int i = 1; i < argc; i++) {
        if (!strcmp(argv[i], "--socket") && i + 1 < argc) sock_path = argv[++i];
        else if (!strcmp(argv[i], "--entry") && i + 1 < argc) entry = strtol(argv[++i], nullptr, 0);
        else if (!strcmp(argv[i], "--steps") && i + 1 < argc) steps = atol(argv[++i]);
        else if (!strcmp(argv[i], "--max-cycles") && i + 1 < argc) max_cycles = atol(argv[++i]);
        else if (!strcmp(argv[i], "--trace-out") && i + 1 < argc) trace_out = argv[++i];
        else if (!strcmp(argv[i], "--trace-out2") && i + 1 < argc) trace_out2 = argv[++i];
        else if (!strcmp(argv[i], "--trace-out3") && i + 1 < argc) trace_out3 = argv[++i];
        else if (!strcmp(argv[i], "--mem-out") && i + 1 < argc) mem_out = argv[++i];
        else if (!strcmp(argv[i], "--mem-out2") && i + 1 < argc) mem_out2 = argv[++i];
        else if (!strcmp(argv[i], "--mem-out3") && i + 1 < argc) mem_out3 = argv[++i];
        else if (!strcmp(argv[i], "--link-delay") && i + 1 < argc) link_delay = atol(argv[++i]);
        else if (!strcmp(argv[i], "--tick-period") && i + 1 < argc) tick_period = atol(argv[++i]);
        else if (!strcmp(argv[i], "--link-trace-out") && i + 1 < argc) link_trace_path = argv[++i];
        else if (!strcmp(argv[i], "--max-link-events") && i + 1 < argc) max_link_events = atol(argv[++i]);
        else if (!strcmp(argv[i], "--progress-out") && i + 1 < argc) progress_path = argv[++i];
        else if (!strcmp(argv[i], "--clock-mhz")) {
            if (i + 1 >= argc) {
                fprintf(stderr, "--clock-mhz requires a positive integer\n");
                return 2;
            }
            char *end = nullptr;
            errno = 0;
            nominal_clock_mhz = strtol(argv[++i], &end, 10);
            if (end == argv[i] || *end || errno == ERANGE || nominal_clock_mhz <= 0) {
                fprintf(stderr, "--clock-mhz requires a positive integer\n");
                return 2;
            }
        }
        else if (!strcmp(argv[i], "--timeout-secs") && i + 1 < argc) timeout_secs = atoi(argv[++i]);
    }
    if (!sock_path || link_delay < 0 || (unsigned long)link_delay > UINT32_MAX ||
        tick_period <= 0 || max_link_events < 0) {
        fprintf(stderr, "usage: ispy_net_sim --socket PATH [--entry 0x...] "
                        "[--steps N] [--max-cycles M] "
                        "[--trace-out F] [--trace-out2 F] [--trace-out3 F] "
                        "[--mem-out F] [--mem-out2 F] [--mem-out3 F] "
                        "[--timeout-secs S] [--clock-mhz MHz] [--link-delay CLOCKS] [--tick-period CLOCKS] "
                        "[--link-trace-out PATH] [--max-link-events N] [--progress-out PATH]\n");
        return 2;
    }

    if (entry != 0x80000070L) {
        fprintf(stderr, "raw link bootstrap entry is fixed at MemStart (0x80000070)\n");
        return 2;
    }
    Ispy h;
    h.entry = entry;
    h.max_cycles = max_cycles;
    h.clock_mhz = nominal_clock_mhz > 0 ? nominal_clock_mhz : tick_period;
    h.tick_period = tick_period;
    h.max_link_events = max_link_events;
    if (link_trace_path) {
        h.link_trace = fopen(link_trace_path, "w");
        if (!h.link_trace) { perror(link_trace_path); return 2; }
    }
    auto *m = new Vispy_net;
    m->eval();  // Settle the constant timer-policy output before opening a socket.
    if (!m->self_tick_o && nominal_clock_mhz > 0 &&
        nominal_clock_mhz != tick_period) {
        fprintf(stderr, "external timers require --clock-mhz to equal --tick-period "
                        "for a 1us tick\n");
        if (h.link_trace) fclose(h.link_trace);
        delete m;
        return 2;
    }
    h.m = m;
    Trace tr0, tr1, tr2;
    tr0.tr = trace_out ? fopen(trace_out, "w") : nullptr;
    tr1.tr = trace_out2 ? fopen(trace_out2, "w") : nullptr;
    tr2.tr = trace_out3 ? fopen(trace_out3, "w") : nullptr;
    tr0.steps = steps;
    tr1.steps = steps;
    tr2.steps = steps;
    h.tr0 = &tr0;
    h.tr1 = &tr1;
    h.tr2 = &tr2;

    // ---- bring all cores up held in reset, no private RAM setup ------
    m->link_delay_i = (uint32_t)link_delay;
    m->tick_i = 0;
    m->clk_i = 0;
    m->rst_i = 1;

    m->analyse0_i = 0;
    m->host_in_d_i = 0; m->host_in_valid_i = 0; m->host_out_ack_i = 0;
    m->eval();
    h.reserved0.resolve("TOP.ispy_net.u_node0");
    h.ram0.resolve("TOP.ispy_net.u_node0");
    if (ISPY_NODES > 1) h.reserved1.resolve("TOP.ispy_net.g_node1.u_node1");
    if (ISPY_NODES > 1) h.ram1.resolve("TOP.ispy_net.g_node1.u_node1");
    if (ISPY_NODES > 2) h.reserved2.resolve("TOP.ispy_net.g_node2.u_node2");
    if (ISPY_NODES > 2) h.ram2.resolve("TOP.ispy_net.g_node2.u_node2");
    h.do_reset();

    // ---- create / bind / listen the Unix socket -------------------------
    unlink(sock_path);
    int lfd = socket(AF_UNIX, SOCK_STREAM, 0);
    if (lfd < 0) { perror("socket"); return 2; }
    struct sockaddr_un addr;
    memset(&addr, 0, sizeof addr);
    addr.sun_family = AF_UNIX;
    strncpy(addr.sun_path, sock_path, sizeof(addr.sun_path) - 1);
    if (bind(lfd, (struct sockaddr *)&addr, sizeof addr) < 0) {
        perror("bind"); close(lfd); return 2;
    }
    if (listen(lfd, 1) < 0) { perror("listen"); close(lfd); return 2; }

    printf("LISTEN %s\n", sock_path);
    fflush(stdout);

    fd_set rfds;
    FD_ZERO(&rfds);
    FD_SET(lfd, &rfds);
    struct timeval tv;
    tv.tv_sec = timeout_secs;
    tv.tv_usec = 0;
    int sel = select(lfd + 1, &rfds, nullptr, nullptr, &tv);
    if (sel <= 0) {
        fprintf(stderr, "accept timeout\n");
        close(lfd); unlink(sock_path);
        printf("TIMING {\"cycles\":%ld,\"link_delay\":%ld,\"tick_period\":%ld,"
               "\"link_events\":%ld,\"timer_policy\":\"%s\"}\n", h.cycles, link_delay,
               tick_period, h.link_events, m->self_tick_o ? "self" : "external");
        if (h.link_trace) fclose(h.link_trace);
        delete m;
        return 4;
    }
    int cfd = accept(lfd, nullptr, nullptr);
    close(lfd);
    if (cfd < 0) { perror("accept"); unlink(sock_path); delete m; return 2; }
    int fl = fcntl(cfd, F_GETFL, 0);
    fcntl(cfd, F_SETFL, fl | O_NONBLOCK);
    h.cfd = cfd;

    // ---- service loop ---------------------------------------------------
    // Optional host-watchdog heartbeat. This reports actual clock progress,
    // including idle cycles, without changing trace records or read deadlines.
    FILE *progress = progress_path ? fopen(progress_path, "w") : nullptr;
    if (progress_path && !progress) {
        perror(progress_path);
        close(cfd); unlink(sock_path); delete m;
        return 2;
    }
    if (progress) { fprintf(progress, "%ld\n", h.cycles); fflush(progress); }
    int exit_code = 3;
    auto wall_start = std::chrono::steady_clock::now();
    for (;;) {
        h.service();
        if (h.client_closed || h.quit) { exit_code = h.protocol_error ? 2 : 0; break; }
        if (h.cycles >= max_cycles) { exit_code = 3; break; }

        if (h.reset_requested) { h.do_reset(); h.reset_requested = false; }

        bool an = h.analyse_pulse;
        h.analyse_pulse = false;
        if (h.error_query) {
            h.error_query = false;
            uint8_t v = m->errorpin0_o ? 1 : 0;
            h.queue_frame('e', &v, 1);
        }
        m->analyse0_i = an ? 1 : 0;

        h.tick();
        m->analyse0_i = 0;

        if (!h.out_fifo.empty()) {
            h.queue_frame('d', h.out_fifo.data(), (int)h.out_fifo.size());
            h.out_fifo.clear();
        }
        h.progress_reads();
        h.flush_out();
        if (progress && (h.cycles & 65535) == 0) {
            fprintf(progress, "%ld\n", h.cycles);
            fflush(progress);
        }

        if (m->error0_o || m->error1_o || m->error2_o) {
            fprintf(stderr, "CORE ERROR (fatal halt) core%d\n",
                    m->error0_o ? 0 : (m->error1_o ? 1 : 2));
            exit_code = 5;
            break;
        }
    }

    if (tr0.tr) fclose(tr0.tr);
    if (tr1.tr) fclose(tr1.tr);
    if (tr2.tr) fclose(tr2.tr);
    if (progress) {
        fprintf(progress, "%ld\n", h.cycles);
        fclose(progress);
    }
    close(cfd);
    unlink(sock_path);

    // Effective core-clock diagnostic (performance metric only).
    {
        double secs = std::chrono::duration<double>(
            std::chrono::steady_clock::now() - wall_start).count();
        double mhz = secs > 0.0 ? (double)h.cycles / secs / 1e6 : 0.0;
        fprintf(stderr,
                "effective core clock: %.3f MHz (%ld cycles, %.3f Mcyc/s, "
                "%.2f s wall)\n", mhz, h.cycles, mhz, secs);
    }

    dump_mem(mem_out, tr0);
    dump_mem(mem_out2, tr1);
    dump_mem(mem_out3, tr2);

    printf("TIMING {\"cycles\":%ld,\"link_delay\":%ld,\"tick_period\":%ld,"
           "\"link_events\":%ld,\"timer_policy\":\"%s\"}\n", h.cycles, link_delay,
           tick_period, h.link_events, m->self_tick_o ? "self" : "external");
    if (h.link_trace) fclose(h.link_trace);
    delete m;
    return exit_code;
}
