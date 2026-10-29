// tb_mem_arb.cpp - self-checking unit test for mem_arb (stage B2, docs/architecture.md).
//
// Drives both masters of the arbiter against a 2-cycle backend and checks the
// contracts the integration tests cannot reach (no CPU/engine contention ever
// occurs inside t425_top because the CPU freezes while it pumps the engine):
//
//   1. CPU wins when both masters request on the same cycle;
//   2. the engine is granted when the CPU is idle, and its transfer completes;
//   3. a granted transfer is NOT stolen by a late CPU request (single
//      outstanding: the in-flight address/data stay stable until ready);
//   4. the engine write-observation band is asserted with the held payload.
//
// Exit code 0 = all checks passed, 1 = a check failed.

#include "Vtb_mem_arb.h"
#include "verilated.h"
#include <cstdio>

static int failures = 0;

#define CHECK(cond)                                                        \
    do {                                                                   \
        if (!(cond)) {                                                     \
            fprintf(stderr, "FAIL %s:%d: %s\n", __FILE__, __LINE__, #cond);\
            failures++;                                                    \
        }                                                                  \
    } while (0)

static Vtb_mem_arb *m;

// settle combinational logic with the clock low (start of a cycle)
static void settle() {
    m->clk_i = 0; m->eval();
}

// complete one clock cycle
static void edge() {
    m->clk_i = 1; m->eval();
    m->clk_i = 0; m->eval();
}

static void reset_dut() {
    m->rst_i = 1;
    m->backend_hold_ready_i = 0;
    m->cpu_req_i = 0; m->cpu_addr_i = 0; m->cpu_wr_i = 0;
    m->cpu_wbe_i = 0xF; m->cpu_wdata_i = 0;
    m->eng_req_i = 0; m->eng_addr_i = 0; m->eng_wr_i = 0;
    m->eng_wbe_i = 0xF; m->eng_wdata_i = 0;
    settle(); edge(); edge();
    m->rst_i = 0;
    settle();
}

// A high idle backend ready is not completion of a newly offered request.
// Prime the backend with distinct old data, then test the public master
// completion/data contract before and after the fresh request edge.
static void stale_backend_ready(int requester) {
    reset_dut();
    m->cpu_req_i = 1;
    m->cpu_addr_i = 0xA5A5;
    settle();
    CHECK(!m->cpu_ready_o);
    edge();
    CHECK(m->cpu_ready_o);
    CHECK(m->cpu_rdata_o == 0xB5A5);
    m->cpu_req_i = 0;
    edge();
    m->backend_hold_ready_i = 1;
    settle();
    CHECK(!m->cpu_ready_o && !m->eng_ready_o);

    // requester 0: CPU, 1: engine, 2: both (CPU must win).
    m->cpu_req_i = requester != 1;
    m->eng_req_i = requester != 0;
    m->cpu_addr_i = 0x2468;
    m->eng_addr_i = 0x1357;
    settle();
    CHECK(m->mem_req_o);
    CHECK(!m->cpu_ready_o && !m->eng_ready_o);
    edge();
    if (requester == 1) {
        CHECK(m->eng_ready_o && !m->cpu_ready_o);
        CHECK(m->eng_rdata_o == 0x2357);
    } else {
        CHECK(m->cpu_ready_o && !m->eng_ready_o);
        CHECK(m->cpu_rdata_o == 0x3468);
    }
    m->cpu_req_i = 0;
    m->eng_req_i = 0;
    m->backend_hold_ready_i = 0;
    edge();
    CHECK(!m->cpu_ready_o && !m->eng_ready_o);
}

int main(int argc, char **argv) {
    Verilated::commandArgs(argc, argv);
    m = new Vtb_mem_arb;

    // ---- 1. CPU priority on a tie -------------------------------------
    reset_dut();
    m->cpu_req_i = 1; m->cpu_addr_i = 0xC0; m->cpu_wr_i = 0;
    m->eng_req_i = 1; m->eng_addr_i = 0xE0; m->eng_wr_i = 0;
    bool cpu_seen = false, eng_seen = false;
    for (int i = 0; i < 20 && !(cpu_seen && eng_seen); i++) {
        settle();
        if (m->cpu_ready_o) {
            CHECK(!eng_seen);                       // CPU must go first
            CHECK(m->mem_addr_o == 0xC0);
            CHECK(m->cpu_rdata_o == 0xC0 + 0x1000);  // backend rd = addr + 0x1000
            cpu_seen = true;
            m->cpu_req_i = 0;
        }
        if (m->eng_ready_o) {
            CHECK(cpu_seen);                        // engine only after CPU
            CHECK(m->mem_addr_o == 0xE0);
            eng_seen = true;
            m->eng_req_i = 0;
        }
        edge();
    }
    CHECK(cpu_seen && eng_seen);

    // ---- 2. engine alone ----------------------------------------------
    reset_dut();
    m->eng_req_i = 1; m->eng_addr_i = 0x1234; m->eng_wr_i = 0;
    bool eng_ok = false;
    for (int i = 0; i < 10 && !eng_ok; i++) {
        settle();
        if (m->eng_ready_o) {
            CHECK(m->mem_addr_o == 0x1234);
            eng_ok = true;
            m->eng_req_i = 0;
        }
        edge();
    }
    CHECK(eng_ok);

    // ---- 3. a late CPU request must not steal a granted transfer ------
    reset_dut();
    m->eng_req_i = 1; m->eng_addr_i = 0x5555; m->eng_wr_i = 0;
    bool held = false, stolen = false;
    edge();                              // engine granted; transfer in flight
    settle();
    m->cpu_req_i = 1; m->cpu_addr_i = 0x9999;   // arrives mid-transfer
    // next cycle: engine still owns the bus, ready for the engine only
    settle();
    CHECK(m->mem_addr_o == 0x5555);      // address not switched to the CPU
    CHECK(m->eng_ready_o);               // engine transfer still completes
    CHECK(!m->cpu_ready_o);
    held = true;
    m->eng_req_i = 0;
    edge();                              // engine done
    // CPU now serviced
    bool cpu_after = false;
    for (int i = 0; i < 10 && !cpu_after; i++) {
        settle();
        if (m->cpu_ready_o) {
            CHECK(m->mem_addr_o == 0x9999);
            cpu_after = true;
            m->cpu_req_i = 0;
        }
        edge();
    }
    CHECK(held);
    CHECK(cpu_after);
    CHECK(!stolen);

    // ---- 4. engine write observation band -----------------------------
    reset_dut();
    m->eng_req_i = 1; m->eng_addr_i = 0xABCD; m->eng_wr_i = 1;
    m->eng_wbe_i = 0x3; m->eng_wdata_i = 0xDEADBEEF;
    bool wr_seen = false;
    for (int i = 0; i < 10 && !wr_seen; i++) {
        settle();
        if (m->eng_wr_o) {
            CHECK(m->eng_waddr_o == 0xABCD);
            CHECK(m->eng_wbe_o == 0x3);
            CHECK(m->eng_wdata_o == 0xDEADBEEF);
            wr_seen = true;
            m->eng_req_i = 0;
        }
        edge();
    }
    CHECK(wr_seen);

    // ---- 5. stale backend ready must not complete a new request --------
    for (int requester = 0; requester < 3; requester++) {
        stale_backend_ready(requester);
    }

    // Every byte mask survives arbitration for both owners, including a
    // zero-mask transaction. Hold the selected master's payload through ready.
    for (int owner = 0; owner < 2; owner++) {
        for (int mask = 0; mask < 16; mask++) {
            reset_dut();
            m->cpu_req_i = !owner;
            m->eng_req_i = owner;
            m->cpu_wr_i = m->eng_wr_i = 1;
            m->cpu_addr_i = m->eng_addr_i = 0x80001000;
            m->cpu_wbe_i = m->eng_wbe_i = mask;
            m->cpu_wdata_i = m->eng_wdata_i = 0xA1B2C3D4;
            settle();
            CHECK(m->mem_wbe_o == mask);
            CHECK(m->mem_wdata_o == 0xA1B2C3D4);
            edge();
            CHECK(owner ? m->eng_ready_o : m->cpu_ready_o);
            CHECK(m->mem_wbe_o == mask);
            m->cpu_req_i = m->eng_req_i = 0;
            edge();
        }
    }

    delete m;
    if (failures) {
        fprintf(stderr, "mem_arb: %d check(s) FAILED\n", failures);
        return 1;
    }
    printf("mem_arb: all checks passed\n");
    return 0;
}
