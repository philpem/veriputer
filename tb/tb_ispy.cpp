// tb_ispy.cpp - Unix-socket host-link transport for the simulated T425
// (Phase 7f step 1).
//
// Exposes the core's Link0 parallel byte lane (the same lane tb_boot drives
// directly, NOT the bit-serial link_serial layer) over an AF_UNIX
// SOCK_STREAM socket so a host-side client can reset the core, poke/peek
// through the boot receiver, count-load a program and observe it boot. This
// is the transport an ispy built with LINKMODULE=verilatorlink will speak
// (see tb/verilatorlink.c); step 1 exercises it with a plain socket client.
//
//   ./ispy_sim --socket /tmp/t425-ispy.sock [--entry 0x80000070]
//              [--steps 400] [--max-cycles 20000000]
//              [--trace-out rtl.jsonl] [--mem-out mem.json]
//              [--timeout-secs 10]
//
// Protocol (AF_UNIX SOCK_STREAM, multi-byte fields little-endian):
//   'D' 0x44 host->DUT  u16 length + payload: bytes fed to Link0's input lane
//   'd' 0x64 DUT->host  u16 length + payload: bytes read from Link0's output
//   'R' 0x52 host->DUT  reset (rst high 32 cycles, timer heads re-init)
//   'A' 0x41 host->DUT  pulse Analyse for one cycle
//   'E' 0x45 host->DUT  query Error pin -> 'e' 0x65 u16 1 + byte
//   'Q' 0x51 host->DUT  quit; harness exits 0
//
// Readiness: prints "LISTEN <socket-path>\n" (flushed) before accept().
// Optional demand reads: first command 'V' -> framed 'v' version 1.
// 'r' + u32 count + u64 microseconds requests bytes up to one simulated
// deadline; framed 'd' payloads end with 't' status 0 (full) or 1 (expired).
// 'P' -> framed 'p' readiness byte; excess output remains queued.
// --clock-mhz sets nominal read time independently of RTL timer policy.
// Exit codes: 0 = 'Q'/client close, 2 = usage error, 3 = max-cycles,
//             4 = accept timeout, 5 = core fatal error.

#include "Vt425_top.h"
#include "verilated.h"
#include "ispy_read_protocol.h"
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <cstdint>
#include <chrono>
#include <csignal>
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

// ---- CPU write mirror + commit trace (same contract as tb_t425) ---------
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

// ---- link-lane driver + socket server -----------------------------------
struct Ispy {
    Vt425_top *m;
    long entry;
    long max_cycles;
    long cycles = 0;
    uint64_t read_cycles = 0;  // Includes every reset/load rising edge.
    uint64_t clock_mhz = 20;
    IspyReadProtocol reads;
    bool command_seen = false;
    bool protocol_error = false;
    // timer tick source: 0 = fast (feed the core's own tmr_step_o pulse back,
    // one cycle late); >0 = model an N-MHz processor, tick_i high one cycle in
    // every N (so 1 tick = 1 us when N = the processor MHz).
    long clk_mhz = 0;
    bool last_tmr = false;

    // Link0 input lane: present a byte (valid high) until the core acks it.
    std::deque<uint8_t> in_fifo;
    bool    in_present = false;
    uint8_t in_byte = 0;

    // Link0 output lane: bytes captured from the core, framed out as 'd'.
    std::vector<uint8_t> out_fifo;

    // socket framing
    int cfd = -1;
    std::vector<uint8_t> rxbuf;    // received, not yet parsed
    std::vector<uint8_t> outbuf;   // queued to send
    bool client_closed = false;

    // control flags raised by frame parsing
    bool reset_requested = false;
    bool analyse_pulse = false;
    bool error_query = false;
    bool quit = false;

    Trace *tr = nullptr;

    // ---- socket framing helpers -----------------------------------------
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

    // drain the socket, parse every complete frame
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

    // ---- reset (same convention as tb_boot/tb_t425) ---------------------
    void do_reset() {
        m->rst_i = 1;
        m->boot_en_i = 1;
        m->boot_iptr_i = (uint32_t)entry;
        m->load_en_i = 0;
        m->link0_in_valid_i = 0;
        m->link0_out_ack_i = 0;
        for (int c = 0; c < 32; c++) {
            m->clk_i = 0; m->eval();
            if (!m->clk_i) read_cycles++;
            m->clk_i = 1; m->eval();
            progress_reads();
        }
        // timer-queue heads at NotProcess.p, written before the load
        for (int ti = 0; ti < 2; ti++) {
            m->load_en_i = 1;
            m->load_widx_i = (int)((0x80000024u / 4) + ti);
            m->load_data_i = 0x80000000u;
            if (!m->clk_i) read_cycles++;
            m->clk_i = 1; m->eval();
            progress_reads();
            m->clk_i = 0; m->eval();
            if (tr) tr->mirror[(uint32_t)(0x80000024u + 4 * ti)] = 0x80000000u;
        }
        m->load_en_i = 0;
        m->rst_i = 0;
        in_present = false;
        in_byte = 0;
        m->clk_i = 0; m->eval();
    }

    // ---- one reference-clock cycle --------------------------------------
    void tick() {
        // drive the reference-clock timer tick (see clk_mhz above)
        if (clk_mhz > 0) m->tick_i = ((cycles % clk_mhz) == 0) ? 1 : 0;
        else             m->tick_i = last_tmr ? 1 : 0;

        m->clk_i = 0; m->eval();

        // sample the out lane (combinational; based on state from the last
        // posedge and the inputs we drove last cycle)
        bool ov = m->link0_out_valid_o != 0;
        uint8_t od = (uint8_t)m->link0_out_d_o;

        // drive the in lane for this cycle
        if (in_present) {
            m->link0_in_d_i = in_byte;
            m->link0_in_valid_i = 1;
        } else if (!in_fifo.empty()) {
            in_byte = in_fifo.front(); in_fifo.pop_front();
            in_present = true;
            m->link0_in_d_i = in_byte;
            m->link0_in_valid_i = 1;
        } else {
            m->link0_in_valid_i = 0;
        }
        m->link0_out_ack_i = ov ? 1 : 0;
        m->eval();

        // the core's in_ack is combinational: a byte is consumed at the
        // upcoming posedge when it is high
        bool ack = m->link0_in_ack_o != 0;

        m->clk_i = 1; m->eval();
        last_tmr = (m->tmr_step_o != 0);  // for the fast-mode feedback tick

        if (tr) {
            if (m->e_we_o) tr->note_engine(m->e_waddr_o, m->e_wbe_o, m->e_wdata_o);
            if (m->wr_valid_o) {
                if (m->wr_copy_word_o) {
                    for (int lane = 0; lane < 4; lane++) tr->note_byte(m->wr_addr_o, 1u << lane, m->wr_data_o);
                } else if (m->wr_be_o == 0xF) tr->note_word(m->wr_addr_o, m->wr_data_o);
                else                   tr->note_byte(m->wr_addr_o, m->wr_be_o, m->wr_data_o);
            }
            if (m->trace_valid_o && tr->records < tr->steps) {
                tr->emit(m->trace_pc_o, m->trace_fn_o, m->trace_op_o,
                         m->trace_a_o, m->trace_b_o, m->trace_c_o, m->trace_wptr_o);
                tr->records++;
            }
        }

        if (ov) {
            if (reads.demand()) reads.capture(od, read_cycles + 1);
            else out_fifo.push_back(od);
        }
        if (in_present && ack) in_present = false;   // latched this posedge

        m->clk_i = 0; m->eval();
        m->link0_out_ack_i = 0;
        m->eval();
        cycles++;
        read_cycles++;
    }
};

int main(int argc, char **argv) {
    Verilated::commandArgs(argc, argv);
    signal(SIGPIPE, SIG_IGN);

    const char *sock_path = nullptr;
    const char *trace_out = nullptr;
    const char *mem_out = nullptr;
    long entry = 0x80000070L;
    long steps = 400;
    long max_cycles = 20000000L;
    int timeout_secs = 10;
    long nominal_clock_mhz = 0;
    long clk_mhz = 0;   // 0 = fast; >0 = N-MHz real-time timer tick

    for (int i = 1; i < argc; i++) {
        if (!strcmp(argv[i], "--socket") && i + 1 < argc) sock_path = argv[++i];
        else if (!strcmp(argv[i], "--entry") && i + 1 < argc) entry = strtol(argv[++i], nullptr, 0);
        else if (!strcmp(argv[i], "--steps") && i + 1 < argc) steps = atol(argv[++i]);
        else if (!strcmp(argv[i], "--max-cycles") && i + 1 < argc) max_cycles = atol(argv[++i]);
        else if (!strcmp(argv[i], "--trace-out") && i + 1 < argc) trace_out = argv[++i];
        else if (!strcmp(argv[i], "--mem-out") && i + 1 < argc) mem_out = argv[++i];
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
        else if (!strcmp(argv[i], "--clk-mhz") && i + 1 < argc) clk_mhz = atol(argv[++i]);
    }
    if (!sock_path) {
        fprintf(stderr, "usage: ispy_sim --socket PATH [--entry 0x...] "
                        "[--steps N] [--max-cycles M] [--trace-out F] "
                        "[--mem-out F] [--timeout-secs S] [--clock-mhz MHz]\n");
        return 2;
    }

    Ispy h;
    h.entry = entry;
    h.max_cycles = max_cycles;
    h.clock_mhz = nominal_clock_mhz > 0 ? nominal_clock_mhz : (clk_mhz > 0 ? clk_mhz : 20);
    h.clk_mhz = clk_mhz;
    auto *m = new Vt425_top;
    m->memory_init_hold_i = 0;
    h.m = m;
    Trace tr;
    tr.tr = trace_out ? fopen(trace_out, "w") : nullptr;
    tr.steps = steps;
    h.tr = &tr;

    // ---- bring the core up held in reset, timer heads initialised -------
    m->clk_i = 0;
    m->rst_i = 1;
    m->load_en_i = 0;
    m->boot_en_i = 1;
    m->boot_iptr_i = (uint32_t)entry;
    m->bootfromrom_i = 0;
    m->analyse_i = 0;
    m->errorin_i = 0;
    m->eventreq_i = 0;
    m->tick_i = 0;
    // Link0 inputs idle; links 1..3 tied off.
    m->link0_in_d_i = 0; m->link0_in_valid_i = 0; m->link0_out_ack_i = 0;
    m->link1_in_d_i = 0; m->link1_in_valid_i = 0; m->link1_out_ack_i = 0;
    m->link2_in_d_i = 0; m->link2_in_valid_i = 0; m->link2_out_ack_i = 0;
    m->link3_in_d_i = 0; m->link3_in_valid_i = 0; m->link3_out_ack_i = 0;
    m->eval();

    for (int ti = 0; ti < 2; ti++) {
        m->load_en_i = 1;
        m->load_widx_i = (int)((0x80000024u / 4) + ti);
        m->load_data_i = 0x80000000u;
        m->clk_i = 1; m->eval();
        m->clk_i = 0; m->eval();
        tr.mirror[(uint32_t)(0x80000024u + 4 * ti)] = 0x80000000u;
    }
    m->load_en_i = 0;
    m->rst_i = 0;   // release; CPU held until the boot count-load completes
    m->clk_i = 0; m->eval();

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
            uint8_t v = m->errorpin_o ? 1 : 0;
            h.queue_frame('e', &v, 1);
        }
        m->analyse_i = an ? 1 : 0;

        h.tick();
        m->analyse_i = 0;

        if (!h.out_fifo.empty()) {
            h.queue_frame('d', h.out_fifo.data(), (int)h.out_fifo.size());
            h.out_fifo.clear();
        }
        h.progress_reads();
        h.flush_out();

        if (m->error_o) {
            fprintf(stderr, "CORE ERROR (fatal halt)\n");
            exit_code = 5;
            break;
        }
    }

    if (tr.tr) fclose(tr.tr);
    close(cfd);
    unlink(sock_path);

    // Effective core-clock diagnostic: how fast the model actually ran.  This
    // is a performance metric only - the emulated processor rate is set by the
    // SoC clock/tick, not by this number.
    {
        double secs = std::chrono::duration<double>(
            std::chrono::steady_clock::now() - wall_start).count();
        double mhz = secs > 0.0 ? (double)h.cycles / secs / 1e6 : 0.0;
        fprintf(stderr,
                "effective core clock: %.3f MHz (%ld cycles, %.3f Mcyc/s, "
                "%.2f s wall)\n", mhz, h.cycles, mhz, secs);
    }

    if (mem_out) {
        // software RAM mirror (CPU writes + engine DMA), same as tb_boot.
        FILE *mf = fopen(mem_out, "w");
        if (mf) {
            fprintf(mf, "{");
            bool first = true;
            for (auto &kv : tr.mirror) {
                fprintf(mf, "%s\"%08x\": %u", first ? "" : ", ", kv.first, kv.second);
                first = false;
            }
            fprintf(mf, "}\n");
            fclose(mf);
        }
    }

    delete m;
    return exit_code;
}
