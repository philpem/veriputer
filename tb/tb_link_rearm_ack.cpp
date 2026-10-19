#include "Vlink_rearm_ack_dut.h"
#include <cstdio>
#include <cstdlib>
#include <string>
#include <vector>

#define CHECK(c) do { if (!(c)) { std::fprintf(stderr, "%s:%d: %s\n", __FILE__, __LINE__, #c); std::exit(2); } } while (0)

struct Sim {
    Vlink_rearm_ack_dut d;
    std::vector<unsigned> received, written;
    unsigned reads = 0;

    explicit Sim(unsigned link) {
        d.link_i = link;
        d.rst_i = 1;
        for (unsigned n = 0; n < 4; n++) tick();
        d.rst_i = 0;
        d.step_i = 1;
        tick();
    }

    void eval() {
        d.eval();
        d.mem_rdata_i = d.mem_addr_o == 0x80000100 ? 2 :
                        d.mem_addr_o == 0x80000104 ? 0xa5 : 0x5a;
        d.eval();
    }

    void tick() {
        d.clk_i = 0;
        eval();
        if (!d.rst_i) {
            if (d.mem_req_o) reads++;
            if (d.tx_valid_o && d.tx_ack_o) received.push_back(d.tx_data_o);
            if (d.peer_mem_req_o) {
                CHECK(d.peer_mem_wr_o);
                CHECK(written.size() < 2);
                unsigned offset = written.size();
                CHECK(d.peer_mem_addr_o == 0x80000070 + offset);
                CHECK(d.peer_mem_wbe_o == (1u << offset));
                CHECK(d.peer_mem_wdata_o == ((offset ? 0x5au : 0xa5u) << (8 * offset)));
                written.push_back((d.peer_mem_wdata_o >> (8 * offset)) & 255);
            }
        }
        d.clk_i = 1;
        eval();
        d.clk_i = 0;
        eval();
    }

    void command(unsigned ptr) {
        d.cmd_ptr_i = ptr;
        d.cmd_valid_i = 1;
        tick();
        d.cmd_valid_i = 0;
        CHECK(d.cmd_done_o);
        eval();
    }

    void wait_reads(unsigned count) {
        for (unsigned n = 0; n < 16 && reads < count; n++) tick();
        CHECK(reads == count);
    }

    void wait_received(unsigned count) {
        for (unsigned n = 0; n < 16 && received.size() < count; n++) tick();
        CHECK(received.size() == count);
    }
};

static void run_case(unsigned link, const std::string &mode) {
    Sim s(link);
    s.d.peer_en_i = mode == "ack-present";
    s.command(0x80000100);
    s.wait_reads(1);
    // DMA has exposed the old byte, but its first ACK sampling edge has
    // not happened yet. START must preserve this offer even with ACK high.
    CHECK(s.received.empty());
    CHECK(s.d.tx_valid_o && s.d.tx_data_o == 2);
    s.d.rearm_i = 1;
    s.eval();
    CHECK(s.d.tx_valid_o && s.d.tx_data_o == 2);
    if (mode == "ack-arrives") {
        // ACK may become high during this same handover cycle. No clock
        // intervenes: the offer cannot depend on the peer's response.
        CHECK(!s.d.tx_ack_o);
        s.d.peer_en_i = 1;
        s.eval();
    }
    CHECK(bool(s.d.tx_ack_o) == (mode != "ack-delayed"));
    s.tick();
    s.d.rearm_i = 0;
    s.eval();

    if (mode == "ack-delayed") {
        CHECK(s.received.empty());
        CHECK(s.d.tx_valid_o && s.d.tx_data_o == 2);
        // Queue new producer data while the saved old byte is outstanding.
        // Its eventual ACK must retire only the old byte, preserving A5.
        s.command(0x80000104);
        s.wait_reads(2);
        CHECK(s.d.tx_valid_o && s.d.tx_data_o == 2);
        s.d.peer_en_i = 1;
        s.eval();
        CHECK(s.d.tx_ack_o);
        s.wait_received(2);
    } else {
        CHECK(s.received == std::vector<unsigned>({2}));
        for (unsigned n = 0; n < 4; n++) s.tick();
        CHECK(!s.d.tx_valid_o);
        s.command(0x80000104);
        s.wait_received(2);
    }
    s.command(0x80000108);
    s.wait_received(3);
    for (unsigned n = 0; n < 16; n++) s.tick();
    CHECK(s.received == std::vector<unsigned>({2, 0xa5, 0x5a}));
    CHECK(s.written == std::vector<unsigned>({0xa5, 0x5a}));
    CHECK(s.d.peer_done_o);
    CHECK(!s.d.tx_valid_o);
    CHECK(s.reads == 3);
}

int main(int argc, char **argv) {
    CHECK(argc == 2);
    std::string mode = argv[1];
    CHECK(mode == "ack-present" || mode == "ack-arrives" || mode == "ack-delayed");
    for (unsigned link = 0; link < 4; link++) run_case(link, mode);
    return 0;
}
