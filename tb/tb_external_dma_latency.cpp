// Deliberately synthetic arbitration checkpoint after real software bootstrap.
// It measures the documented external-wait dependency, not a silicon IRQ bound.
#include "Vt425_top.h"
#include "Vt425_top__Syms.h"
#include "Vt425_top___024root.h"
#include "Vt425_top_t425_top.h"
#include "verilated.h"
#include "scheduler_boot.h"
#include <cassert>
#include <cstdio>
#include <cstdlib>
#include <map>

#define LP(name) r->engine__DOT__g_link__BRA__0__KET____DOT__u_port__DOT__##name

int main(int argc, char **argv) {
    Verilated::commandArgs(argc, argv);
    const unsigned delay = argc > 1 ? std::strtoul(argv[1], nullptr, 0) : 200;
    std::map<uint32_t, uint32_t> initial;
    for (unsigned address = 0x80000000; address < 0x80000070; address += 4)
        initial[address] = 0x80000000;
    initial[0x80000070] = 0x0e604040;
    initial[0x80000170] = 0xf5214e4d;
    initial[0x800003fc] = 0x80000170;
    initial[0x800003f0] = 0x80000000;
    initial[0x800003f4] = 0x80000002;
    initial[0x80000020] = 0x80000400;
    const uint32_t queues[2] = {0x80000000, 0x80000000};
    scheduler_fixture::Prepared fixture(initial, 0x80000801, 0, 0, 0, 0,
                                        queues, queues);
    auto &d = fixture.d;
    auto *r = d.rootp->t425_top;
    LP(o_req) = 1; LP(o_rdy) = 1; LP(o_pri) = 1;
    LP(o_ptr) = 0x90000500; LP(o_cnt) = 1;
    unsigned guard = 0;
    while (!d.ext_mem_req_o && guard++ < 1000) fixture.edge();
    assert(d.ext_mem_req_o && !d.ext_mem_wr_o);
    assert(d.ext_mem_addr_o == 0x90000500);
    const unsigned address = d.ext_mem_addr_o;
    const unsigned data = d.ext_mem_wdata_o;
    const unsigned mask = d.ext_mem_wbe_o;
    // As in tb_transport_fairness, the fault checkpoint directly supplies
    // an already armed high-priority Event while real engine DMA is owned.
    r->core__DOT__event_arm_r = 1;
    r->core__DOT__event_waiting_r = 1;
    r->core__DOT__event_pri_r = 0;
    d.eventreq_i = 1;
    d.tick_i = 1;
    d.eval();
    const unsigned timer = d.timer_hi_o;
    for (unsigned cycle = 0; cycle < delay; ++cycle) {
        assert(d.ext_mem_req_o && d.ext_mem_addr_o == address);
        assert(!d.ext_mem_wr_o && d.ext_mem_wdata_o == data && d.ext_mem_wbe_o == mask);
        assert(!d.eventack_o);
        assert(!(d.trace_valid_o && d.trace_pc_o == 0x80000170));
        fixture.edge();
    }
    assert(d.timer_hi_o - timer == delay);
    d.ext_mem_rdata_i = 0xa5;
    d.ext_mem_ready_i = 1;
    fixture.edge();
    d.ext_mem_ready_i = 0;
    int handler = -1;
    unsigned bytes = 0;
    for (unsigned cycle = 0; cycle < 200; ++cycle) {
        d.link0_out_ack_i = d.link0_out_valid_o;
        d.eval();
        if (d.link0_out_valid_o) {
            assert(d.link0_out_d_o == 0xa5);
            ++bytes;
        }
        fixture.edge();
        assert(!d.ext_mem_req_o); // A completed still-high request cannot replay.
        if (d.trace_valid_o && d.trace_pc_o == 0x80000170) {
            assert(d.trace_a_o == 13 && d.eventack_o);
            handler = int(cycle);
        }
        if (handler >= 0 && bytes == 1) break;
    }
    assert(handler >= 0 && bytes == 1);
    std::printf("external DMA wait=%u wait_timer_ticks=%u handler_after_response=%d PASS\n",
                delay, delay, handler);
}
