// tb_t425.cpp - Verilator harness for the Phase 2a core (t425_top).
//
//   ./t425_top_sim --mem-load prog.bin --mem-base 0x80000000
//                  --max-instructions N --max-cycles M
//                  --trace-out rtl.jsonl --mem-out mem.json [--fst waves.fst]
//
// Optional --link-stream boot.btl selects real parallel Link0 boot. In that
// mode there is no RAM/register preload; the stream establishes workspace
// and state. Full bootstrap trace is retained, and instruction limits apply
// from the second MemStart retirement (the two-stage loader payload).
//
// Legacy mode loads the image into on-chip RAM via the load port, runs the core,
// and records the commit trace. Write-channel pulses are collected between
// commits; old values come from a software mirror of the RAM (kept in lockstep
// with every write the core issues).
//
// Exit codes: 0 = N instructions committed or scheduler idle (halted_o),
//             3 = cycle timeout,
//             1 = FP observation protocol error,
//             5 = core fatal error (unimplemented op / bad address).

#include "Vt425_top.h"
#include "verilated.h"
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <deque>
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
    const char *link_stream = nullptr;
    const char *reboot_stream = nullptr;
    long boot_link = 0, boot_runs = 1;
    bool bootstrap_failed = false, boot_link_given = false;
    long runs = 1;
    bool mem_base_given = false;
    const char *trace_out = nullptr;
    const char *fp_trace_out = nullptr;
    const char *mem_out = nullptr;
    const char *fst_out = nullptr;
    long mem_base = 0x80000000L;
    long max_instructions = 100;
    long max_cycles = 100000;
    bool loopback = false;
    bool analyse = false;
    bool errorin = false;
    bool bootfromrom = false;
    bool eventreq = false;
    bool eventreq_from_entry = false;
    long eventreq_delay = 0;
    long eventreq_drop = -1;
    const char *pins_out = nullptr;

    for (int i = 1; i < argc; i++) {
        if (!strcmp(argv[i], "--mem-load") && i + 1 < argc) mem_load = argv[++i];
        else if (!strcmp(argv[i], "--link-stream")) {
            if (i + 1 == argc) {
                fprintf(stderr, "--link-stream requires an image path\n"); return 2;
            }
            link_stream = argv[++i];
        }
        else if (!strcmp(argv[i], "--boot-link")) {
            if (i + 1 == argc) { fprintf(stderr, "--boot-link requires a value\n"); return 2; }
            boot_link_given = true;
            char *end = nullptr; boot_link = strtol(argv[++i], &end, 0);
            if (!*argv[i] || *end || boot_link < 0 || boot_link > 3) {
                fprintf(stderr, "boot link must be 0..3\n"); return 2;
            }
        }
        else if (!strcmp(argv[i], "--boot-runs")) {
            if (i + 1 == argc) { fprintf(stderr, "--boot-runs requires a value\n"); return 2; }
            char *end = nullptr; boot_runs = strtol(argv[++i], &end, 0);
            if (!*argv[i] || *end || (boot_runs != 1 && boot_runs != 2)) {
                fprintf(stderr, "boot runs must be 1 or 2\n"); return 2;
            }
        }
        else if (!strcmp(argv[i], "--reboot-stream")) {
            if (i + 1 == argc) { fprintf(stderr, "--reboot-stream requires a path\n"); return 2; }
            reboot_stream = argv[++i];
        }
        else if (!strcmp(argv[i], "--mem-base") && i + 1 < argc) {
            mem_base = strtol(argv[++i], nullptr, 0); mem_base_given = true;
        }
        else if (!strcmp(argv[i], "--max-instructions") && i + 1 < argc) max_instructions = atol(argv[++i]);
        else if (!strcmp(argv[i], "--max-cycles") && i + 1 < argc) max_cycles = atol(argv[++i]);
        else if (!strcmp(argv[i], "--trace-out") && i + 1 < argc) trace_out = argv[++i];
        else if (!strcmp(argv[i], "--fp-trace-out") && i + 1 < argc) fp_trace_out = argv[++i];
        else if (!strcmp(argv[i], "--mem-out") && i + 1 < argc) mem_out = argv[++i];
        else if (!strcmp(argv[i], "--fst") && i + 1 < argc) fst_out = argv[++i];
        else if (!strcmp(argv[i], "--loopback")) loopback = true;
        else if (!strcmp(argv[i], "--analyse")) analyse = true;
        else if (!strcmp(argv[i], "--errorin")) errorin = true;
        else if (!strcmp(argv[i], "--bootfromrom")) bootfromrom = true;
        else if (!strcmp(argv[i], "--eventreq-from-entry")) eventreq_from_entry = true;
        else if (!strcmp(argv[i], "--eventreq")) eventreq = true;
        else if (!strcmp(argv[i], "--eventreq-delay") && i + 1 < argc) {
            eventreq = true;
            eventreq_delay = atol(argv[++i]);
        }
        else if (!strcmp(argv[i], "--eventreq-drop") && i + 1 < argc) {
            eventreq = true;
            eventreq_drop = atol(argv[++i]);
        }
        else if (!strcmp(argv[i], "--pins-out") && i + 1 < argc) pins_out = argv[++i];
    }

    const bool link_boot = link_stream != nullptr;
    if (link_boot && (mem_load || mem_base_given || loopback || analyse || errorin ||
        bootfromrom || (eventreq && !eventreq_from_entry) ||
        max_instructions < 1 || max_cycles < 1)) {
        fprintf(stderr, "--link-stream requires positive limits and excludes preload, "
                "entry overrides, loopback, service pins, event pins without an entry epoch, options\n");
        return 2;
    }
    if (eventreq_from_entry && (!link_boot || !eventreq || eventreq_delay < 0 ||
        (eventreq_drop >= 0 && eventreq_drop <= eventreq_delay))) {
        fprintf(stderr, "--eventreq-from-entry requires link boot and ordered event delay/drop\n");
        return 2;
    }
    if ((boot_runs != 1 && boot_runs != 2) || (boot_runs == 2 && !link_boot) ||
        (reboot_stream && boot_runs != 2) ||
        (boot_link_given && !link_boot)) {
        fprintf(stderr, "boot controls require a real stream; runs must be 1 or 2\n"); return 2;
    }
    std::vector<uint8_t> stream;
    if (link_boot) {
        FILE *file = fopen(link_stream, "rb");
        if (!file) { perror(link_stream); return 2; }
        uint8_t buffer[4096];
        size_t count;
        while ((count = fread(buffer, 1, sizeof buffer, file)))
            stream.insert(stream.end(), buffer, buffer + count);
        const bool failed = ferror(file);
        fclose(file);
        if (failed || stream.empty() || stream[0] < 2 || stream.size() < 1u + stream[0]) {
            fprintf(stderr, "link stream requires a complete primary count-load\n");
            return 2;
        }
    }
    size_t sent_bytes = 0;
    std::vector<uint8_t> warm_stream = stream;
    if (reboot_stream) {
        FILE *file = fopen(reboot_stream, "rb");
        if (!file) { perror(reboot_stream); return 2; }
        warm_stream.clear();
        uint8_t buffer[4096]; size_t count;
        while ((count = fread(buffer, 1, sizeof buffer, file)))
            warm_stream.insert(warm_stream.end(), buffer, buffer + count);
        const bool failed = ferror(file); fclose(file);
        if (failed) { fprintf(stderr, "reboot stream read failed\n"); return 2; }
    }
    unsigned entry_visits = 0;
    long body_records = 0, body_start_cycle = 0;
    bool entered_body = false;

    auto *m = new Vt425_top;
    m->memory_init_hold_i = 0;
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

    // boot PC = image load base (--entry); drive before reset release
    m->boot_iptr_i = link_boot ? 0 : (uint32_t)mem_base;
    m->boot_en_i = link_boot;
    if (link_boot) {
        m->tick_i = 0;
        m->link0_in_valid_i = m->link1_in_valid_i = 0;
        m->link2_in_valid_i = m->link3_in_valid_i = 0;
        m->link0_in_d_i = m->link1_in_d_i = 0;
        m->link2_in_d_i = m->link3_in_d_i = 0;
        m->link0_out_ack_i = m->link1_out_ack_i = 0;
        m->link2_out_ack_i = m->link3_out_ack_i = 0;
        m->ext_mem_ready_i = 0; m->ext_mem_rdata_i = 0;
    }
    // Phase 7 service pins: held high for the whole run when requested.
    m->analyse_i = analyse ? 1 : 0;
    m->errorin_i = errorin ? 1 : 0;
    m->bootfromrom_i = bootfromrom ? 1 : 0;
    // Phase 7c hardware event channel: EventReq must be low during reset;
    // the run loop raises it per --eventreq / --eventreq-delay.
    m->eventreq_i = 0;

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
    m->clk_i = 0;
    m->rst_i = 1;
    m->load_en_i = 0;
    m->eval();
    // Timer queue heads (0x80000024/0x80000028) start at NotProcess.p -
    // the reset-hardware convention. Written BEFORE the image so a program
    // that occupies those words wins, matching the golden model's loader.
    for (int ti = 0; !link_boot && ti < 2; ti++) {
        m->load_en_i = 1;
        m->load_widx_i = (int)((0x80000024u / 4) + ti);
        m->load_data_i = 0x80000000u;
        m->clk_i = 1; m->eval();
        m->clk_i = 0; m->eval();
        mirror[(uint32_t)(0x80000024u + 4 * ti)] = 0x80000000u;
    }
    m->load_en_i = 0;
    for (size_t i = 0; i < image.size(); i++) {
        m->load_en_i = 1;
        m->load_widx_i = (int)((mem_base / 4) + i);
        m->load_data_i = image[i];
        m->clk_i = 1; m->eval();
        m->clk_i = 0; m->eval();
        mirror[(uint32_t)(mem_base + 4 * i)] = image[i];
    }
    m->load_en_i = 0;
    if (link_boot) {
        m->clk_i = 1; m->eval();
        m->clk_i = 0; m->eval();
    }
    m->rst_i = 0;   // release reset; link mode now waits for host count-load

    // ---- run ----
    FILE *tr = trace_out ? fopen(trace_out, "w") : nullptr;
    if (link_boot && trace_out && !tr) { perror(trace_out); return 2; }
    FILE *fp_tr = fp_trace_out ? fopen(fp_trace_out, "w") : nullptr;
    if (fp_trace_out && !fp_tr) {
        perror(fp_trace_out);
        return 1;
    }
    FILE *pins = pins_out ? fopen(pins_out, "w") : nullptr;
    int exit_code = 3;
    long records = 0;
    long cur_cycle = 0;
    int prev_wait = -1, prev_ack = -1;
    std::vector<uint32_t> wr_addr_q, wr_old_q, wr_new_q;
    struct FpIssue {
        long commit;
        uint32_t pc, op, wdesc;
    };
    std::deque<FpIssue> fp_pending;
    bool fp_draining = false;


    auto tick = [&]() {
        if (loopback) {
            // single-core link loopback: wire each link's out lane back into
            // its own in lane (engine out -> engine in; engine in-ack ->
            // engine out-ack). OUTPUTS are read, INPUTS are driven.
            m->eval();
            m->link0_in_valid_i = m->link0_out_valid_o;
            m->link0_in_d_i     = m->link0_out_d_o;
            m->link0_out_ack_i  = m->link0_in_ack_o;
            m->link1_in_valid_i = m->link1_out_valid_o;
            m->link1_in_d_i     = m->link1_out_d_o;
            m->link1_out_ack_i  = m->link1_in_ack_o;
            m->link2_in_valid_i = m->link2_out_valid_o;
            m->link2_in_d_i     = m->link2_out_d_o;
            m->link2_out_ack_i  = m->link2_in_ack_o;
            m->link3_in_valid_i = m->link3_out_valid_o;
            m->link3_in_d_i     = m->link3_out_d_o;
            m->link3_out_ack_i  = m->link3_in_ack_o;
            m->eval();
        }
        bool accepted_byte = false;
        if (link_boot) {
            const bool valid = sent_bytes < stream.size();
            const uint8_t data = valid ? stream[sent_bytes] : 0;
            switch (boot_link) {
            case 0: m->link0_in_valid_i = valid; m->link0_in_d_i = data; break;
            case 1: m->link1_in_valid_i = valid; m->link1_in_d_i = data; break;
            case 2: m->link2_in_valid_i = valid; m->link2_in_d_i = data; break;
            case 3: m->link3_in_valid_i = valid; m->link3_in_d_i = data; break;
            }
            m->eval();
            accepted_byte = valid && (boot_link == 0 ? m->link0_in_ack_o :
                boot_link == 1 ? m->link1_in_ack_o : boot_link == 2 ? m->link2_in_ack_o : m->link3_in_ack_o);
        }
        m->clk_i = 1; m->eval();
        if (accepted_byte) ++sent_bytes;
#ifdef TRACE_FST
        if (tfst) tfst->dump(records + 1);
#endif
        // Engine RAM-port writes (boot load, hard-channel in DMA) never reach
        // the CPU write channel, but the mirror must track them so a later
        // CPU store over a DMA-received address reports the right old value.
        if (m->e_we_o) {
            uint32_t be = m->e_wbe_o;
            if (be == 0xF) {
                mirror[m->e_waddr_o] = m->e_wdata_o;
            } else {
                uint32_t base = m->e_waddr_o & ~3u, oldw = 0;
                auto it = mirror.find(base);
                if (it != mirror.end()) oldw = it->second;
                for (int lane = 0; lane < 4; lane++) {
                    if (be & (1u << lane)) {
                        uint32_t sh = 8u * (uint32_t)lane;
                        oldw = (oldw & ~(0xFFu << sh)) |
                               (((m->e_wdata_o >> sh) & 0xFFu) << sh);
                    }
                }
                mirror[base] = oldw;
            }
        }
        if (m->wr_valid_o) {
            uint32_t be = m->wr_be_o;
            if (be == 0xF && !m->wr_copy_word_o) {
                uint32_t a = m->wr_addr_o, nv = m->wr_data_o;
                uint32_t ov = 0;
                auto it = mirror.find(a);
                if (it != mirror.end()) ov = it->second;
                mirror[a] = nv;
                wr_addr_q.push_back(a); wr_old_q.push_back(ov); wr_new_q.push_back(nv);
            } else {
                // byte-lane write: record at byte granularity (one record)
                uint32_t base = m->wr_addr_o & ~3u;
                for (int lane = 0; lane < 4; lane++) {
                if (!(be & (1u << lane))) continue;
                uint32_t byte_addr = base + (uint32_t)lane;
                uint32_t shift = (uint32_t)(8 * lane);
                uint32_t oldw = 0, a = base;
                auto it = mirror.find(base);
                if (it != mirror.end()) oldw = it->second;
                uint32_t oldb = (oldw >> shift) & 0xFF;
                uint32_t newb = (m->wr_data_o >> shift) & 0xFF;
                uint32_t neww = (oldw & ~(0xFFu << shift)) | (newb << shift);
                mirror[base] = neww;
                wr_addr_q.push_back(byte_addr); wr_old_q.push_back(oldb); wr_new_q.push_back(newb);
                (void)a;
                }
            }
        }
        // The issue hint belongs to a CPU commit. Numerical completion may
        // arrive after later integer commits, including while the CPU is held.
        // Enqueue first so a synchronous issue/completion pair works too.
        if (fp_tr && m->fp_trace_valid_o && !m->trace_valid_o) {
            fprintf(stderr, "FP issue without CPU commit\n");
            exit_code = 1;
        }
        if (fp_draining && m->trace_valid_o && (tr || fp_tr)) {
            fprintf(stderr, "CPU commit while draining FP completion\n");
            exit_code = 1;
        }
        if (m->trace_valid_o && (tr || fp_tr || link_boot) && !fp_draining) {
            if (link_boot) {
                if (!entered_body && m->trace_pc_o == 0x80000070u && ++entry_visits == 2) {
                    entered_body = true;
                    if (!body_records) body_start_cycle = cur_cycle;
                }
                if (entered_body) ++body_records;
            }
            if (fp_tr && m->fp_trace_valid_o) {
                fp_pending.push_back({records, m->trace_pc_o, m->trace_op_o,
                                      m->fp_trace_wdesc_o});
            }
            std::string writes = "[";
            for (size_t i = 0; i < wr_addr_q.size(); i++) {
                char buf[80];
                snprintf(buf, sizeof buf, "%s[%u,%u,%u]", i ? ", " : "",
                         wr_addr_q[i], wr_old_q[i], wr_new_q[i]);
                writes += buf;
            }
            writes += "]";
            if (tr) fprintf(tr,
                    "{\"pc\":%u,\"fn\":%u,\"op\":%u,\"A\":%u,\"B\":%u,\"C\":%u,"
                    "\"Wptr\":%u,\"writes\":%s}\n",
                    m->trace_pc_o, (unsigned)m->trace_fn_o, m->trace_op_o,
                    m->trace_a_o, m->trace_b_o, m->trace_c_o, m->trace_wptr_o,
                    writes.c_str());
            if (link_boot && tr && (fflush(tr) || ferror(tr))) {
                fprintf(stderr, "link trace write failed\n"); exit_code = 1;
            }
            wr_addr_q.clear(); wr_old_q.clear(); wr_new_q.clear();
            ++records;
        }
        if (fp_tr && m->fp_complete_valid_o) {
            if (fp_pending.empty()) {
                fprintf(stderr, "FP completion without pending issue\n");
                exit_code = 1;
            } else {
                const FpIssue issue = fp_pending.front();
                if (issue.pc != m->fp_complete_pc_o ||
                    issue.op != m->fp_complete_op_o ||
                    issue.wdesc != m->fp_trace_wdesc_o) {
                    fprintf(stderr,
                            "FP completion metadata does not match oldest issue: "
                            "expected pc=%08x op=%x owner=%08x; "
                            "got pc=%08x op=%x owner=%08x\n",
                            issue.pc, issue.op, issue.wdesc,
                            m->fp_complete_pc_o, m->fp_complete_op_o,
                            m->fp_trace_wdesc_o);
                    exit_code = 1;
                } else {
                    static const char *round_names[] = {
                        "nearest", "zero", "positive", "negative"
                    };
                    fprintf(fp_tr,
                            "{\"version\":1,\"commit\":%ld,\"pc\":%u,\"op\":%u,"
                            "\"wdesc\":%u,\"stack\":[{\"bits\":%llu,\"precision\":%u},"
                            "{\"bits\":%llu,\"precision\":%u},{\"bits\":%llu,\"precision\":%u}],"
                            "\"rounding\":\"%s\",\"error\":%s}\n",
                            issue.commit, issue.pc, issue.op, issue.wdesc,
                            (unsigned long long)m->fp_trace_fa_o,
                            (m->fp_trace_double_o & 1) ? 64u : 32u,
                            (unsigned long long)m->fp_trace_fb_o,
                            (m->fp_trace_double_o & 2) ? 64u : 32u,
                            (unsigned long long)m->fp_trace_fc_o,
                            (m->fp_trace_double_o & 4) ? 64u : 32u,
                            round_names[m->fp_trace_round_o & 3],
                            m->fp_trace_error_o ? "true" : "false");
                    if (fflush(fp_tr) || ferror(fp_tr)) {
                        fprintf(stderr, "FP trace write failed\n"); exit_code = 1;
                    }
                    fp_pending.pop_front();
                }
            }
        }
        // START commits before its reset edge. Keep a valid completion on
        // that same edge, then discard only still-pending job metadata: the
        // reset cancels those jobs and they produce no completion frame.
        // The top exposes START through the ordinary public CPU trace; its
        // internal start_rst wire is deliberately not a hierarchy probe.
        if (fp_tr && (m->rst_i ||
            (m->trace_valid_o && m->trace_fn_o == 0xF && m->trace_op_o == 0x1FF))) {
            fp_pending.clear();
        }
        if (link_boot && m->trace_valid_o && m->trace_fn_o == 15 && m->trace_op_o == 0x1ff) {
            if (runs >= boot_runs || sent_bytes != stream.size()) {
                fprintf(stderr, "unexpected START or incomplete preceding stream\n");
                bootstrap_failed = true; exit_code = 3;
            } else {
                ++runs; stream = warm_stream; sent_bytes = 0;
                entry_visits = 0; entered_body = false;
            }
        }
        // Phase 7c event pin trace: emit a JSONL record whenever EventWaiting
        // or EventAck changes (for tests/test_event_pins.py).
        if (pins) {
            int w = m->eventwaiting_o, a = m->eventack_o;
            if (w != prev_wait || a != prev_ack) {
                fprintf(pins, "{\"cycle\":%ld,\"body_cycle\":%ld,\"waiting\":%d,\"ack\":%d}\n",
                        cur_cycle, entered_body ? cur_cycle - body_start_cycle : -1, w, a);
                prev_wait = w; prev_ack = a;
            }
        }
        m->clk_i = 0; m->eval();
    };

    long cyc = 0;
    for (; cyc < max_cycles; cyc++) {
        cur_cycle = cyc;
        // EventReq: low through reset (set above), then per the run policy.
        int ev_level = 0;
        // Link startup consumes physical cycles. Its retirement entry marks
        // the stimulus epoch; clocks continue uninterrupted across that epoch.
        const long event_cycle = eventreq_from_entry ? cyc - body_start_cycle : cyc;
        if (eventreq && (!eventreq_from_entry || entered_body)) {
            ev_level = 1;
            if (eventreq_delay > 0 && event_cycle < eventreq_delay) ev_level = 0;
            if (eventreq_drop >= 0 && event_cycle >= eventreq_drop) ev_level = 0;
        }
        m->eventreq_i = ev_level;
        tick();
        if (exit_code == 1 || bootstrap_failed) break;
        if (link_boot && boot_runs == 2 && body_records >= max_instructions && !entered_body) {
            fprintf(stderr, "body limit reached at START before repeated bootstrap completed\n");
            exit_code = 3; break;
        }
        if (m->error_o) { fprintf(stderr, "CORE ERROR (fatal halt)\n"); exit_code = 5; break; }
        const bool stop_cpu = link_boot ? entered_body &&
            (m->halted_o || body_records >= max_instructions) :
            (m->halted_o || records >= max_instructions);
        if (stop_cpu) {
            if (link_boot && sent_bytes != stream.size()) {
                fprintf(stderr, "link program stopped with unread stream bytes\n");
                exit_code = 3;
                break;
            }
            if (runs != boot_runs || (boot_runs == 2 && !m->halted_o)) {
                fprintf(stderr, "repeated bootstrap must complete and halt\n"); exit_code = 3; break;
            }
            if (!fp_tr || fp_pending.empty()) { exit_code = 0; break; }
            // Hold CPU execution without resetting or freezing the FPU. This
            // preserves the requested CPU record cap while a final issued
            // operation completes. The core's completion path must remain
            // active under memory_init_hold_i and scheduler idle.
            fp_draining = true;
            m->memory_init_hold_i = 1;
        }
        if (fp_draining && fp_pending.empty()) { exit_code = 0; break; }
    }

    if (fp_tr && !fp_pending.empty()) {
        fprintf(stderr, "Unmatched FP issue(s) at exit: %zu\n", fp_pending.size());
        if (exit_code == 0) exit_code = 1;
    }
    if (tr) fclose(tr);
    if (fp_tr) fclose(fp_tr);
    if (pins) fclose(pins);

    // cycle/commit diagnostic (instruction-timing work): cycles per committed
    // instruction, excluding any trailing idle.
    if (getenv("TB_TIMING")) {
        fprintf(stderr, "COMMITS %ld cycles %ld (%.2f cycles/commit)\n",
                link_boot ? body_records : records,
                link_boot ? cyc - body_start_cycle + 1 : cyc,
                link_boot ? (body_records ? double(cyc - body_start_cycle + 1) / body_records : 0.0) :
                    (records ? (double)cyc / records : 0.0));
    }

    if (link_boot && exit_code == 3)
        fprintf(stderr, "link execution timeout or unconsumed stream: sent=%zu/%zu body=%ld\n",
                sent_bytes, stream.size(), body_records);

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
