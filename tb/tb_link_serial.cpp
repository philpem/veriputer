// tb_link_serial.cpp - bit-level Verilator harness for the Phase 4c
// link_serial serializer.
//
// Two modes, selected at compile time by -DLS_TOP_PAIR:
//
//   single (default): top = link_serial.
//     --mode replay --stim <file> --out <file>
//       Reads whitespace-separated stimulus rows (si tv td ra) and, for each
//       row, applies them for one reference-clock cycle while dumping the
//       pre-edge outputs (c si so tv td ta rv rd ra). Reading outputs before
//       the posedge matches the golden model's pre-edge output semantics, so
//       the Python oracle can be diffed cycle-for-cycle.
//
//   pair (-DLS_TOP_PAIR): top = link_serial_pair (two serializers cross-wired
//   at the pins).
//     --mode loopback --abytes a,b,c --bbytes d,e,f --out <file> --max-cycles N
//       Drives both parallel TX sides, auto-acks received bytes on both RX
//       sides, and dumps a JSON summary of the bytes delivered each way plus
//       the accepted-byte counts.

#include "verilated.h"
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <cstdint>
#include <vector>
#include <string>

#ifdef LS_TOP_PAIR
#include "Vlink_serial_pair.h"
typedef Vlink_serial_pair VTop;
#else
#include "Vlink_serial_dut.h"
typedef Vlink_serial_dut VTop;
#endif

// ----------------------------------------------------------------------
static std::vector<int> parse_ints(const char *s) {
    std::vector<int> v;
    const char *p = s;
    while (*p) {
        while (*p && (*p == ',' || *p == ' ')) p++;
        if (!*p) break;
        char *end = nullptr;
        long x = strtol(p, &end, 0);
        if (end == p) break;
        v.push_back((int)x);
        p = end;
    }
    return v;
}

#ifndef LS_TOP_PAIR
static int run_replay(VTop *m, const char *stim_path, const char *out_path,
                      int auto_ack, int registered_tx) {
    FILE *fs = fopen(stim_path, "r");
    if (!fs) { fprintf(stderr, "cannot open %s\n", stim_path); return 2; }
    FILE *fo = fopen(out_path, "w");
    if (!fo) { fprintf(stderr, "cannot open %s\n", out_path); return 2; }

    // hold reset
    m->rst = 1;
    m->si = 0; m->tv = 0; m->td = 0; m->ra = 0;
    for (int r = 0; r < 4; r++) {
        m->clk = 1; m->eval();
        m->clk = 0; m->eval();
    }
    m->rst = 0;

    bool retired = false;
    long c = 0;
    int si, tv, td, ra;
    while (fscanf(fs, "%d %d %d %d", &si, &tv, &td, &ra) == 4) {
        m->si = si ? 1 : 0;
        m->tv = tv && !retired ? 1 : 0;
        m->td = (uint32_t)td & 0xFF;
        m->clk = 0; m->eval();
        // choose par_rx_ack: auto-ack pulses while a byte is offered
        int ra_app = auto_ack ? (m->rv ? 1 : 0) : (ra ? 1 : 0);
        m->ra = ra_app;
        m->eval();
        // pre-edge outputs
        int so  = m->so;
        int ta  = m->ta;
        int rv  = m->rv;
        int rd  = m->rd;
        fprintf(fo, "%ld %d %d %d %d %d %d %d %d\n",
                c, si ? 1 : 0, so, m->tv, td & 0xFF, ta, rv, rd, ra_app);
        m->clk = 1; m->eval();
        m->clk = 0; m->eval();
        // A synchronous producer retires valid only after sampling ACK.
        if (registered_tx && ta) retired = true;
        c++;
    }
    fclose(fs);
    fclose(fo);
    return 0;
}
#endif

#ifdef LS_TOP_PAIR
static int run_loopback(VTop *m, std::vector<int> &ab, std::vector<int> &bb,
                        const char *out_path, const char *trace_path,
                        long max_cycles) {
    FILE *fo = fopen(out_path, "w");
    if (!fo) { fprintf(stderr, "cannot open %s\n", out_path); return 2; }
    FILE *ft = trace_path ? fopen(trace_path, "w") : nullptr;
    if (ft) fprintf(ft, "# c a_tv a_td a_ta a_rv a_rd a_ra b_tv b_td b_ta b_rv b_rd b_ra a_so b_so\n");

    m->rst = 1;
    for (int r = 0; r < 4; r++) { m->clk = 1; m->eval(); m->clk = 0; m->eval(); }
    m->rst = 0;

    size_t ai = 0, bi = 0;
    int a_gap = 0, b_gap = 0;
    std::vector<int> a_rx, b_rx;
    long a_acks = 0, b_acks = 0;
    int a_retire = 0, b_retire = 0;
    long drain = 0;
    bool complete = false;

    for (long c = 0; c < max_cycles; c++) {
        m->clk = 0; m->eval();

        // sample pre-edge outputs
        int a_ta = m->a_ta, b_ta = m->b_ta;
        int a_rv = m->a_rv, b_rv = m->b_rv;
        int a_rd = m->a_rd, b_rd = m->b_rd;

        // auto-ack received bytes (this cycle)
        m->a_ra = a_rv ? 1 : 0;
        m->b_ra = b_rv ? 1 : 0;
        if (a_rv) a_rx.push_back(a_rd & 0xFF);
        if (b_rv) b_rx.push_back(b_rd & 0xFF);

        // TX drivers, with a one-cycle valid gap after each ack
        if (a_gap) { m->a_tv = 0; a_gap = 0; }
        else if (a_retire) { m->a_tv = 0; a_gap = 1; a_acks++; ai++; }
        else if (ai < ab.size() && !m->a_tv) { m->a_tv = 1; m->a_td = ab[ai] & 0xFF; }

        if (b_gap) { m->b_tv = 0; b_gap = 0; }
        else if (b_retire) { m->b_tv = 0; b_gap = 1; b_acks++; bi++; }
        else if (bi < bb.size() && !m->b_tv) { m->b_tv = 1; m->b_td = bb[bi] & 0xFF; }

        // Keep observing for 2000 cycles (over 40 bit periods at the
        // slowest sweep rate) after completion to expose late duplicates.
        if (ai >= ab.size() && bi >= bb.size() && a_rx.size() >= bb.size() &&
            b_rx.size() >= ab.size() && a_acks >= ab.size() && b_acks >= bb.size()) {
            if (++drain == 2000) { complete = true; break; }
        }

        if (ft)
            fprintf(ft, "%ld %d %d %d %d %d %d %d %d %d %d %d %d %d %d\n",
                    c, m->a_tv, m->a_td, a_ta, a_rv, a_rd, m->a_ra,
                    m->b_tv, m->b_td, b_ta, b_rv, b_rd, m->b_ra,
                    m->a_so, m->b_so);

        m->clk = 1; m->eval();
        m->clk = 0; m->eval();
        // Inputs change on the next cycle, after this sampling edge.
        a_retire = a_ta; b_retire = b_ta;
    }
    if (ft) fclose(ft);

    fprintf(fo, "{\n");
    fprintf(fo, "  \"a_rx\": [");
    for (size_t i = 0; i < a_rx.size(); i++) fprintf(fo, "%s%d", i ? ", " : "", a_rx[i]);
    fprintf(fo, "],\n  \"b_rx\": [");
    for (size_t i = 0; i < b_rx.size(); i++) fprintf(fo, "%s%d", i ? ", " : "", b_rx[i]);
    fprintf(fo, "],\n  \"a_acks\": %ld,\n  \"b_acks\": %ld\n}\n", a_acks, b_acks);
    fclose(fo);
    if (!complete) { fprintf(stderr, "loopback bounded drain timed out\n"); return 3; }
    return 0;
}
#endif

int main(int argc, char **argv) {
    Verilated::commandArgs(argc, argv);
    auto *m = new VTop;

    const char *mode = "replay";
    const char *stim = nullptr, *out = nullptr, *trace = nullptr;
    const char *abytes = nullptr, *bbytes = nullptr;
    long max_cycles = 200000;
    int auto_ack = 0, registered_tx = 0;

    for (int i = 1; i < argc; i++) {
        if (!strcmp(argv[i], "--mode") && i + 1 < argc) mode = argv[++i];
        else if (!strcmp(argv[i], "--stim") && i + 1 < argc) stim = argv[++i];
        else if (!strcmp(argv[i], "--out") && i + 1 < argc) out = argv[++i];
        else if (!strcmp(argv[i], "--trace") && i + 1 < argc) trace = argv[++i];
        else if (!strcmp(argv[i], "--abytes") && i + 1 < argc) abytes = argv[++i];
        else if (!strcmp(argv[i], "--bbytes") && i + 1 < argc) bbytes = argv[++i];
        else if (!strcmp(argv[i], "--max-cycles") && i + 1 < argc) max_cycles = atol(argv[++i]);
        else if (!strcmp(argv[i], "--registered-tx")) registered_tx = 1;
        else if (!strcmp(argv[i], "--auto-ack")) auto_ack = 1;
    }

#ifdef LS_TOP_PAIR
    if (strcmp(mode, "loopback")) {
        fprintf(stderr, "pair build supports --mode loopback only\n");
        return 2;
    }
    std::vector<int> ab = abytes ? parse_ints(abytes) : std::vector<int>();
    std::vector<int> bb = bbytes ? parse_ints(bbytes) : std::vector<int>();
    int rc = run_loopback(m, ab, bb, out ? out : "/dev/stdout", trace, max_cycles);
#else
    if (strcmp(mode, "replay")) {
        fprintf(stderr, "single build supports --mode replay only\n");
        return 2;
    }
    int rc = run_replay(m, stim, out ? out : "/dev/stdout", auto_ack, registered_tx);
#endif
    delete m;
    return rc;
}
