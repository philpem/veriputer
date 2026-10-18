// tb_t425.cpp - Verilator harness for the Phase 2a core (t425_top).
//
//   ./t425_top_sim --link-stream boot.btl
//                  --max-instructions N --max-cycles M
//                  --trace-out rtl.jsonl --mem-out mem.json [--fst waves.fst]
//
// Real parallel-link boot is mandatory. The stream establishes workspace
// and architectural state. Full bootstrap trace is retained; limits count
// body retirements from the second MemStart visit in the canonical loader.
// Write pulses are collected between commits with old values from a mirror.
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
#include "fp_observer.h"
#include <map>
#include <string>
#include <vector>
#include <cstdint>

#ifdef TRACE_FST
#include "verilated_fst.h"
#endif

int main(int argc, char **argv) {
    Verilated::commandArgs(argc, argv);

    const char *link_stream = nullptr;
    const char *reboot_stream = nullptr;
    long boot_link = 0, boot_runs = 1;
    bool bootstrap_failed = false, boot_link_given = false;
    long runs = 1;
    const char *trace_out = nullptr;
    const char *fp_trace_out = nullptr;
    const char *mem_out = nullptr;
    const char *fst_out = nullptr;
    long max_instructions = 100;
    long max_cycles = 100000;
    bool analyse = false;
    bool errorin = false;
    bool eventreq = false;
    bool eventreq_from_entry = false;
    long eventreq_delay = 0;
    long eventreq_drop = -1;
    const char *pins_out = nullptr;

    for (int i = 1; i < argc; i++) {
        if (!strcmp(argv[i], "--mem-load") || !strcmp(argv[i], "--mem-base") ||
            !strcmp(argv[i], "--entry") || !strcmp(argv[i], "--loopback") ||
            !strcmp(argv[i], "--bootfromrom")) {
            fprintf(stderr, "removed preload/entry/loopback option: %s; use real link boot\n", argv[i]);
            return 2;
        }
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
        else if (!strcmp(argv[i], "--max-instructions") && i + 1 < argc) max_instructions = atol(argv[++i]);
        else if (!strcmp(argv[i], "--max-cycles") && i + 1 < argc) max_cycles = atol(argv[++i]);
        else if (!strcmp(argv[i], "--trace-out") && i + 1 < argc) trace_out = argv[++i];
        else if (!strcmp(argv[i], "--fp-trace-out") && i + 1 < argc) fp_trace_out = argv[++i];
        else if (!strcmp(argv[i], "--mem-out") && i + 1 < argc) mem_out = argv[++i];
        else if (!strcmp(argv[i], "--fst") && i + 1 < argc) fst_out = argv[++i];
        else if (!strcmp(argv[i], "--analyse")) analyse = true;
        else if (!strcmp(argv[i], "--errorin")) errorin = true;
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
        else { fprintf(stderr, "unknown option or missing value: %s\n", argv[i]); return 2; }
    }

    const bool link_boot = link_stream != nullptr;
    if (!link_boot) { fprintf(stderr, "--link-stream is required for real CPU boot\n"); return 2; }
    if (link_boot && (analyse || errorin || (eventreq && !eventreq_from_entry) ||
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

    m->tick_i = 0;
    m->link0_in_valid_i = m->link1_in_valid_i = 0;
    m->link2_in_valid_i = m->link3_in_valid_i = 0;
    m->link0_in_d_i = m->link1_in_d_i = 0;
    m->link2_in_d_i = m->link3_in_d_i = 0;
    m->link0_out_ack_i = m->link1_out_ack_i = 0;
    m->link2_out_ack_i = m->link3_out_ack_i = 0;
    m->ext_mem_ready_i = 0; m->ext_mem_rdata_i = 0;
    // Phase 7 service pins: held high for the whole run when requested.
    m->analyse_i = analyse ? 1 : 0;
    m->errorin_i = errorin ? 1 : 0;
    m->bootfromrom_i = 0;
    // Phase 7c hardware event channel: EventReq must be low during reset;
    // the run loop raises it per --eventreq / --eventreq-delay.
    m->eventreq_i = 0;

    // Reset the CPU, then supply the canonical count-load over the chosen
    // real parallel link. All architectural setup belongs to that software.
    m->clk_i = 0; m->rst_i = 1; m->eval();
    m->clk_i = 1; m->eval();
    m->clk_i = 0; m->eval();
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
    FpObserver observer(fp_tr);

    auto tick = [&]() {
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
        const bool accepted_commit = observer.observe(*m, records, tr != nullptr);
        if (observer.failed()) exit_code = 1;
        if (accepted_commit) {
            if (!entered_body && m->trace_pc_o == 0x80000070u && ++entry_visits == 2) {
                entered_body = true;
                if (!body_records) body_start_cycle = cur_cycle;
            }
            if (entered_body) ++body_records;
            std::string writes = "[";
            for (size_t i = 0; i < wr_addr_q.size(); i++) {
                char buf[80];
                snprintf(buf, sizeof buf, "%s[%u,%u,%u]", i ? ", " : "",
                         wr_addr_q[i], wr_old_q[i], wr_new_q[i]);
                writes += buf;
            }
            writes += "]";
            write_cpu_trace(tr, *m, writes.c_str());
            if (link_boot && tr && (fflush(tr) || ferror(tr))) {
                fprintf(stderr, "link trace write failed\n"); exit_code = 1;
            }
            wr_addr_q.clear(); wr_old_q.clear(); wr_new_q.clear();
            ++records;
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
        const bool stop_cpu = entered_body &&
            (m->halted_o || body_records >= max_instructions);
        if (stop_cpu) {
            if (link_boot && sent_bytes != stream.size()) {
                fprintf(stderr, "link program stopped with unread stream bytes\n");
                exit_code = 3;
                break;
            }
            if (runs != boot_runs || (boot_runs == 2 && !m->halted_o)) {
                fprintf(stderr, "repeated bootstrap must complete and halt\n"); exit_code = 3; break;
            }
            if (observer.stop(true)) { exit_code = 0; break; }
            // Hold CPU execution without resetting or freezing the FPU. This
            // preserves the requested CPU record cap while a final issued
            // operation completes. The core's completion path must remain
            // active under memory_init_hold_i and scheduler idle.
            m->memory_init_hold_i = 1;
        }
        if (observer.stop(false)) { exit_code = 0; break; }
    }

    exit_code = observer.finish(exit_code);
    if (tr) fclose(tr);
    if (fp_tr) fclose(fp_tr);
    if (pins) fclose(pins);

    // cycle/commit diagnostic (instruction-timing work): cycles per committed
    // instruction, excluding any trailing idle.
    if (getenv("TB_TIMING")) {
        fprintf(stderr, "COMMITS %ld cycles %ld (%.2f cycles/commit)\n",
                body_records, cyc - body_start_cycle + 1,
                body_records ? double(cyc - body_start_cycle + 1) / body_records : 0.0);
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
