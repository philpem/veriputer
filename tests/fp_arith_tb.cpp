#include "Vt805_fp_arith.h"
#include "verilated.h"
#include <cstdint>
#include <iostream>

static void tick(Vt805_fp_arith& dut) {
    dut.clk_i = 0;
    dut.eval();
    dut.clk_i = 1;
    dut.eval();
}

int main(int argc, char** argv) {
    Verilated::commandArgs(argc, argv);
    Vt805_fp_arith dut;
    dut.rst_i = 1;
    dut.start_i = 0;
    dut.a_extended_i = 0;
    dut.b_extended_i = 0;
    tick(dut);
    dut.rst_i = 0;
    // Reset cancels each independent iterative datapath without late done.
    for (unsigned cancel_op : {2u, 5u, 6u}) {
        dut.op_i = cancel_op;
        dut.a_i = 0x3ff0000000000000ULL;
        dut.b_i = 0x7fefffffffffffffULL;
        dut.double_i = 1;
        dut.start_i = 1;
        tick(dut);
        dut.start_i = 0;
        for (int i = 0; i < 8; ++i) tick(dut);
        dut.rst_i = 1;
        tick(dut);
        if (dut.busy_o || dut.done_o) return 2;
        dut.rst_i = 0;
        for (int i = 0; i < 150; ++i) {
            tick(dut);
            if (dut.busy_o || dut.done_o) return 3;
        }
    }
    unsigned op, precision, mode, a_extended, b_extended;
    int scale;
    uint64_t a, b;
    while (std::cin >> std::dec >> op >> precision >> mode >> scale
                    >> std::hex >> a >> b >> a_extended >> b_extended) {
        dut.op_i = op;
        dut.a_extended_i = a_extended;
        dut.b_extended_i = b_extended;
        dut.double_i = precision == 64;
        dut.round_i = mode;
        dut.scale_i = scale & 8191;
        dut.a_i = a;
        dut.b_i = b;
        dut.start_i = 1;
        tick(dut);
        if (!dut.busy_o || dut.done_o) return 4;
        dut.start_i = 0;
        // Public inputs may change while the captured operation executes.
        dut.a_extended_i = !a_extended;
        dut.b_extended_i = !b_extended;
        dut.a_i = ~a;
        dut.b_i = ~b;
        dut.op_i = 7;
        dut.round_i = mode ^ 3;
        dut.double_i = precision != 64;
        dut.scale_i = 17;
        unsigned cycles = 0;
        while (!dut.done_o && cycles < 2500) {
            if (!dut.busy_o) return 5;
            tick(dut);
            ++cycles;
        }
        if (!dut.done_o || dut.busy_o) return 6;
        std::cout << std::hex << dut.result_o << ' ' << unsigned(dut.overflow_o)
                  << ' ' << dut.quotient_o << ' ' << std::dec << cycles << '\n';
        tick(dut);
        if (dut.done_o || dut.busy_o) return 7;
    }
    return 0;
}
