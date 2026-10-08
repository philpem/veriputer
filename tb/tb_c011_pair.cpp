// tb_c011_pair.cpp - Phase 5 C011/C012 round-trip harness.
//
// Top: tb/c011_pair.v, which cross-wires a complete Mode 1 adaptor (A) to a
// complete Mode 2 adaptor (B) at the real Inmos serial pins. The harness
//   * drives a byte into A's parallel input port (IValid), polls B's input
//     status register across the Mode 2 bus, reads B's input data register
//     (which acknowledges the byte back to A), and waits for IAck;
//   * enables B's input interrupt and checks InputInt;
//   * writes a byte to B's output data register, waits for A's QValid, reads
//     Q0-7, pulses QAck, and checks that B's output-ready / OutputInt return;
// and dumps a JSON summary. The test asserts the exact bytes crossed the
// wire intact and that the handshakes completed.

#include "verilated.h"
#include "Vc011_pair.h"
#include <cstdio>
#include <cstring>
#include <cstdint>

static Vc011_pair *m;

static void tick() {
    m->clk = 1; m->eval();
    m->clk = 0; m->eval();
}

static void bus_idle() {
    m->rs = 0; m->rnotw = 1; m->cs_n = 1; m->d_i = 0;
}

// Write `val` to register `rsel` (RnotW low, write strobe on notCS rising).
static void bus_write(int rsel, int val) {
    m->d_i = val & 0xFF; m->rs = rsel & 3; m->rnotw = 0; m->cs_n = 1; tick();
    m->cs_n = 0; tick();          // selects latched on the falling edge
    m->cs_n = 1; tick();          // write on the rising edge
    bus_idle();
}

// Read register `rsel`; the value is valid on the bus while notCS is low.
static int bus_read(int rsel) {
    int v;
    m->rs = rsel & 3; m->rnotw = 1; m->cs_n = 1; tick();
    m->cs_n = 0; tick();          // selects latched; bus drives next cycle
    v = m->d_o;
    m->cs_n = 1; tick();
    bus_idle();
    return v & 0xFF;
}

int main(int argc, char **argv) {
    Verilated::commandArgs(argc, argv);
    m = new Vc011_pair;

    const char *out_path = nullptr;
    for (int i = 1; i < argc; i++)
        if (!strcmp(argv[i], "--out") && i + 1 < argc) out_path = argv[++i];
    FILE *fo = out_path ? fopen(out_path, "w") : stdout;
    if (!fo) { fprintf(stderr, "cannot open out\n"); return 2; }

    const int SENT_A = 0xA5;      // A -> B
    const int SENT_B = 0x3C;      // B -> A

    m->rst = 1;
    m->clk = 0; m->eval();
    m->i_d = 0; m->ivalid = 0; m->qack = 0;
    bus_idle();
    for (int r = 0; r < 8; r++) tick();
    m->rst = 0;
    tick();

    // ---- enable B's input interrupt, then A -> B ----------------------
    bus_write(2, 0x02);           // input status: int-enable = 1

    m->ivalid = 1; m->i_d = SENT_A;
    int dp_seen = 0, iint_seen = 0, b_read = -1;
    for (int i = 0; i < 3000; i++) {
        int s = bus_read(2);      // poll input status
        if (s & 1) { dp_seen = 1; }
        if (m->input_int) { iint_seen = 1; }
        if (dp_seen) break;
        tick();
    }
    if (dp_seen) b_read = bus_read(0);   // read data register: clears flag, acks

    int iack_seen = 0;
    for (int i = 0; i < 3000; i++) {
        tick();
        if (m->iack) { iack_seen = 1; break; }
    }
    int iint_low_after_read = (m->input_int == 0);
    m->ivalid = 0;
    for (int i = 0; i < 10; i++) tick();

    // ---- B -> A -------------------------------------------------------
    bus_write(3, 0x02);           // output status: int-enable = 1
    int out_ready_before = bus_read(3) & 1;
    bus_write(1, SENT_B);         // write data register: start the frame

    int qvalid_seen = 0, q_d_val = -1;
    for (int i = 0; i < 3000; i++) {
        tick();
        if (m->qvalid) { qvalid_seen = 1; q_d_val = m->q_d; break; }
    }
    m->qack = 1;
    for (int i = 0; i < 8; i++) tick();
    m->qack = 0;
    int qvalid_low = 0;
    for (int i = 0; i < 3000; i++) {
        tick();
        if (!m->qvalid) { qvalid_low = 1; break; }
    }
    int out_ready_after = 0, o_ready_high = 0;
    for (int i = 0; i < 3000; i++) {
        int s = bus_read(3);
        if (s & 1) { out_ready_after = 1; }
        if (m->output_int) { o_ready_high = 1; }
        if (out_ready_after) break;
        tick();
    }

    fprintf(fo, "{\n");
    fprintf(fo, "  \"sent_a\": %d, \"b_read\": %d, \"data_present_seen\": %d,\n",
            SENT_A, b_read, dp_seen);
    fprintf(fo, "  \"input_int_seen\": %d, \"iint_low_after_read\": %d,"
                " \"iack\": %d,\n",
            iint_seen, iint_low_after_read, iack_seen);
    fprintf(fo, "  \"sent_b\": %d, \"qvalid\": %d, \"q_d\": %d,"
                " \"qvalid_low\": %d,\n",
            SENT_B, qvalid_seen, q_d_val, qvalid_low);
    fprintf(fo, "  \"out_ready_before\": %d, \"out_ready_after\": %d,"
                " \"output_int_after\": %d\n",
            out_ready_before, out_ready_after, o_ready_high);
    fprintf(fo, "}\n");

    fclose(fo);
    delete m;
    return 0;
}
