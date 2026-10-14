// tb_c011.cpp - cycle-level Verilator harness for the Phase 5 C011/C012
// adaptor front ends (rtl/adapters/c011_mode1.v and c011_mode2.v).
//
// Build selects the mode:
//   -DC011_MODE1 : top = c011_mode1, stimulus row "ivalid id qack ltack lrv lrd"
//   -DC011_MODE2 : top = c011_mode2, stimulus row "di rs rnotw csn ltack lrv lrd"
//
// For each stimulus row the harness applies the inputs for one reference
// cycle, dumps the pre-edge outputs (matching the golden model's pre-edge
// semantics), then clocks. The dumped row also carries the applied inputs so
// the Python golden can be replayed from the trace itself. Columns:
//
//   mode 1 out: c ivalid id qack ltack lrv lrd iack q_d qvalid tx_d tx_valid rx_ack
//   mode 2 out: c di rs rnotw csn ltack lrv lrd d_o d_oe iint oint tx_d tx_valid rx_ack
//
// The link lane inputs are ltack = lnk_tx_ack, lrv/lrd = lnk_rx_valid/lnk_rx_d;
// the outputs tx_d/tx_valid/rx_ack are lnk_tx_d_o/lnk_tx_valid_o/lnk_rx_ack_o.

#include "verilated.h"
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <cstdint>

#ifdef C011_MODE1
#include "Vc011_mode1.h"
typedef Vc011_mode1 VTop;
#else
#include "Vc011_mode2.h"
typedef Vc011_mode2 VTop;
#endif

int main(int argc, char **argv) {
    Verilated::commandArgs(argc, argv);
    auto *m = new VTop;

    const char *stim_path = nullptr, *out_path = nullptr;
    for (int i = 1; i < argc; i++) {
        if (!strcmp(argv[i], "--stim") && i + 1 < argc) stim_path = argv[++i];
        else if (!strcmp(argv[i], "--out") && i + 1 < argc) out_path = argv[++i];
    }
    FILE *fs = stim_path ? fopen(stim_path, "r") : stdin;
    FILE *fo = out_path ? fopen(out_path, "w") : stdout;
    if (!fs || !fo) { fprintf(stderr, "cannot open stim/out\n"); return 2; }

    // reset: hold rst_i high with the line idle for four cycles
    m->rst_i = 1;
#ifdef C011_MODE1
    m->ivalid_i = 0; m->i_d_i = 0; m->qack_i = 0;
#else
    m->d_i = 0; m->rs_i = 0; m->rnotw_i = 1; m->cs_n_i = 1;
#endif
    m->lnk_tx_ack_i = 0; m->lnk_rx_valid_i = 0; m->lnk_rx_d_i = 0;
    for (int r = 0; r < 4; r++) {
        m->clk_i = 1; m->eval(); m->clk_i = 0; m->eval();
    }
    m->rst_i = 0;

    long c = 0;
    int a, b, cc, d, e, f, g;
#ifdef C011_MODE1
    while (fscanf(fs, "%d %d %d %d %d %d", &a, &b, &cc, &d, &e, &f) == 6) {
        m->ivalid_i       = a ? 1 : 0;
        m->i_d_i          = (uint32_t)b & 0xFF;
        m->qack_i         = cc ? 1 : 0;
        m->lnk_tx_ack_i   = d ? 1 : 0;
        m->lnk_rx_valid_i = e ? 1 : 0;
        m->lnk_rx_d_i     = (uint32_t)f & 0xFF;
        m->clk_i = 0; m->eval();
        int iack = m->iack_o, qd = m->q_d_o, qv = m->qvalid_o;
        int txd = m->lnk_tx_d_o, txv = m->lnk_tx_valid_o, rxa = m->lnk_rx_ack_o;
        fprintf(fo, "%ld %d %d %d %d %d %d %d %d %d %d %d %d\n",
                c, a ? 1 : 0, b & 0xFF, cc ? 1 : 0, d ? 1 : 0, e ? 1 : 0,
                f & 0xFF, iack, qd & 0xFF, qv, txd & 0xFF, txv, rxa);
        m->clk_i = 1; m->eval(); m->clk_i = 0; m->eval();
        c++;
    }
#else
    while (fscanf(fs, "%d %d %d %d %d %d %d", &a, &b, &cc, &d, &e, &f, &g) == 7) {
        m->d_i            = (uint32_t)a & 0xFF;
        m->rs_i           = (uint32_t)b & 0x3;
        m->rnotw_i        = cc ? 1 : 0;
        m->cs_n_i         = d ? 1 : 0;
        m->lnk_tx_ack_i   = e ? 1 : 0;
        m->lnk_rx_valid_i = f ? 1 : 0;
        m->lnk_rx_d_i     = (uint32_t)g & 0xFF;
        m->clk_i = 0; m->eval();
        int do_ = m->d_o, doe = m->d_oe;
        int iint = m->input_int_o, oint = m->output_int_o;
        int txd = m->lnk_tx_d_o, txv = m->lnk_tx_valid_o, rxa = m->lnk_rx_ack_o;
        fprintf(fo, "%ld %d %d %d %d %d %d %d %d %d %d %d %d %d %d\n",
                c, a & 0xFF, b & 0x3, cc ? 1 : 0, d ? 1 : 0, e ? 1 : 0,
                f ? 1 : 0, g & 0xFF, do_ & 0xFF, doe, iint, oint,
                txd & 0xFF, txv, rxa);
        m->clk_i = 1; m->eval(); m->clk_i = 0; m->eval();
        c++;
    }
#endif
    fclose(fo);
    if (fs != stdin) fclose(fs);
    delete m;
    return 0;
}
