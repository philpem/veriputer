#include "Vlink_engine_dut.h"
#include <cassert>
#include <cstdint>
#include <iostream>
#include <string>
#include <vector>

// A single-outstanding synchronous RAM: accept on one edge, answer on
// the next. Never feed a ready pulse back to the following transaction.
struct Bench {
    Vlink_engine_dut d;
    unsigned cycle=0, reads=0, writes=0, received=0, sent=0;
    bool pending=false;
    unsigned delay=0;
    uint32_t addr=0, data=0;
    unsigned be=0;
    bool wr=false;
    std::vector<unsigned> rx_cycles, tx_cycles;
    static constexpr uint32_t RX=0x80001003, TX=0x80002001;
    static unsigned byte(unsigned n) { return (n*73+19)&255; }
    void reset() {
        d.rst_i=1; d.clk_i=0; d.eval(); d.clk_i=1; d.eval();
        d.rst_i=0; d.step_i=1; d.mem_ready_i=0; d.link0_in_valid_i=0;
        d.link0_out_ack_i=0; pending=false;
    }
    void tick(bool stalled=false, bool pause=false) {
        d.step_i=!pause;
        d.mem_ready_i=pending && delay==0;
        d.mem_rdata_i=byte(reads)<<(8*(addr&3));
        d.clk_i=0; d.eval();
        bool retire=pending && d.mem_ready_i;
        // ACK must be exactly the retiring receive write, even during pauses.
        assert(bool(d.link0_in_ack_o)==bool(retire && wr));
        if(pending) {
            assert(d.mem_req_o && d.mem_addr_o==addr && bool(d.mem_wr_o)==wr);
            assert(d.mem_wbe_o==be && d.mem_wdata_o==data);
        }
        bool accept=!pending && d.mem_req_o;
        if(accept) {
            addr=d.mem_addr_o; wr=d.mem_wr_o; be=d.mem_wbe_o; data=d.mem_wdata_o;
            if(wr) {
                assert(addr==RX+writes); assert(be==(1u<<(addr&3)));
                assert(data==(byte(writes)<<(8*(addr&3))));
            } else { assert(addr==TX+reads); assert(be==0); }
        }
        if(d.link0_in_ack_o) { assert(d.link0_in_valid_i); ++received; rx_cycles.push_back(cycle); }
        bool tx=bool(d.link0_out_valid_o && d.link0_out_ack_i);
        if(tx) { assert(d.link0_out_d_o==byte(sent)); ++sent; tx_cycles.push_back(cycle); }
        d.clk_i=1; d.eval();
        if(retire) { if(wr) ++writes; else ++reads; pending=false; }
        else if(pending && delay) --delay;
        if(accept) { pending=true; delay=stalled?5:0; }
        ++cycle;
    }
    void command(unsigned hc, unsigned count) {
        d.cmd_valid_i=1; d.cmd_hc_i=hc; d.cmd_op_i=1;
        d.cmd_ptr_i=hc==4?RX:TX; d.cmd_cnt_i=count; d.cmd_pri_i=0;
        tick(); d.cmd_valid_i=0;
    }
};
constexpr uint32_t Bench::RX;
constexpr uint32_t Bench::TX;

int main(int argc, char** argv) {
    std::string mode=argc>1?argv[1]:"rx";
    bool rx=mode!="tx" && mode!="txstalls";
    bool tx=mode=="tx" || mode=="txstalls" || mode=="duplex" || mode=="duplexstalls";
    bool stress=mode.find("stalls")!=std::string::npos;
    Bench b; b.reset();
    if(mode=="reset") {
        b.command(4,1); b.d.link0_in_valid_i=1; b.d.link0_in_d_i=Bench::byte(0);
        for(unsigned n=0;n<20 && !b.pending;++n) b.tick(true);
        assert(b.pending && b.wr && b.received==0);
        b.reset(); b.d.clk_i=0; b.d.eval();
        assert(!b.d.mem_req_o && !b.d.link0_in_ack_o);
        for(unsigned n=0;n<5;++n) b.tick();
        assert(b.received==0 && b.writes==0);
    }
    if(mode=="commandreset") {
        // ResetRequest must wait behind the write launched at RX capture,
        // even if transport pumping stops before memory retires it.
        b.command(4,1); b.d.link0_in_valid_i=1;
        b.d.link0_in_d_i=Bench::byte(0);
        for(unsigned n=0;n<20 && !b.pending;++n) b.tick(true);
        assert(b.pending && b.wr && b.received==0);
        b.d.cmd_valid_i=1; b.d.cmd_hc_i=4; b.d.cmd_op_i=4;
        b.tick(true,true); assert(!b.d.cmd_done_o); b.d.cmd_valid_i=0;
        for(unsigned n=0;n<20 && b.pending;++n) b.tick(false,true);
        assert(!b.pending && b.received==1 && b.writes==1);
        b.d.link0_in_valid_i=0; b.tick(false,true);
        assert(b.d.cmd_done_o && b.d.cmd_reply_o==4);
        assert(!b.d.pend0_valid_o && !b.d.mem_req_o);
        b.received=0; b.writes=0; b.rx_cycles.clear();
    }
    if(tx) b.command(0,256);
    if(rx) b.command(4,256);
    unsigned start=b.cycle;
    for(unsigned n=0;n<20000 && ((rx && b.received<256)||(tx && b.sent<256));++n) {
        b.d.link0_in_valid_i=rx && b.received<256;
        b.d.link0_in_d_i=Bench::byte(b.received);
        b.d.link0_out_ack_i=tx && (!stress || n%7==0);
        b.tick(stress,stress && n%11>=4 && n%11<=7);
    }
    assert(b.received==(rx?256u:0u)); assert(b.writes==b.received);
    assert(b.sent==(tx?256u:0u)); assert(b.reads==b.sent);
    // Keep the sender's final byte withdrawn and prove no extra request/ACK.
    b.d.link0_in_valid_i=0;
    for(unsigned n=0;n<20;++n) b.tick();
    assert(!b.pending && !b.d.mem_req_o && !b.d.link0_in_ack_o);
    assert(b.d.pend0_valid_o && b.d.pend0_hc_o==(tx?0:4));
    assert(b.writes==(rx?256u:0u) && b.reads==(tx?256u:0u));
    auto print=[&](const char* name,const std::vector<unsigned>& v) {
        unsigned minimum=20000, maximum=0, sum=0;
        for(unsigned i=1;i<v.size();++i) { unsigned gap=v[i]-v[i-1]; if(gap<minimum) minimum=gap; if(gap>maximum) maximum=gap; sum+=gap; }
        std::cout<<" \""<<name<<"\": {\"bytes\":"<<v.size()<<",\"first\":"<<(v.empty()?0:v.front()-start)<<",\"last\":"<<(v.empty()?0:v.back()-start)<<",\"gap_min\":"<<(v.size()<2?0:minimum)<<",\"gap_max\":"<<maximum<<",\"gap_sum\":"<<sum<<"}";
    };
    std::cout<<"{\"mode\":\""<<mode<<"\",\"cycles\":"<<b.cycle-start-20<<",";
    print("rx",b.rx_cycles); std::cout<<","; print("tx",b.tx_cycles); std::cout<<"}\n";
}
