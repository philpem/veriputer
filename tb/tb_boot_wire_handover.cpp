#include "Vboot_wire_handover_dut.h"
#include <cstdio>
#include <cstdlib>
#include <string>
#include <vector>

#define CHECK(c) do { if (!(c)) { std::fprintf(stderr,"%s:%d: %s\n",__FILE__,__LINE__,#c); std::exit(2); } } while (0)
struct Sim {
    Vboot_wire_handover_dut d;
    std::vector<unsigned> received[4];
    unsigned peek_reads=0, normal_reads=0;
    Sim() {
        d.rst_i=1; for(unsigned n=0;n<4;n++) tick(); d.rst_i=0;
        d.mem_ready_i=1; d.step_i=1; tick();
    }
    void tick() {
        d.clk_i=0; d.eval();
        d.mem_rdata_i=d.mem_addr_o==0x80000200 ? 0xaa :
                     d.mem_addr_o==0x80000204 ? 0xbb : 0x12345678;
        d.eval();
        if(d.mem_req_o && d.mem_ready_i && !d.mem_wr_o) {
            if(d.mem_addr_o==0x80000100) peek_reads++;
            else normal_reads++;
        }
        for(unsigned n=0;n<4;n++)
            if((d.host_rx_valid_o & d.host_rx_ack_i) & (1u<<n))
                received[n].push_back((d.host_rx_data_o>>(8*n)) & 255);
        d.clk_i=1; d.eval(); d.clk_i=0; d.eval();
    }
    void cycles(unsigned count) { for(unsigned n=0;n<count;n++) tick(); }
    void command(unsigned link,unsigned op,unsigned ptr=0x80000200) {
        d.cmd_hc_i=link; d.cmd_op_i=op; d.cmd_ptr_i=ptr; d.cmd_cnt_i=1;
        d.cmd_valid_i=1; tick(); d.cmd_valid_i=0;
        for(unsigned n=0;n<64;n++) { if(d.cmd_done_o) return; tick(); }
        CHECK(false);
    }
    void send(unsigned link,unsigned byte) {
        d.host_tx_data_i=(d.host_tx_data_i & ~(255u<<(8*link))) | (byte<<(8*link));
        d.host_tx_valid_i |= 1u<<link;
        for(unsigned n=0;n<2000;n++) {
            d.eval();
            if(d.host_tx_ack_o & (1u<<link)) {
                tick(); d.host_tx_valid_i &= ~(1u<<link); d.eval(); return;
            }
            tick();
        }
        CHECK(false);
    }
    void wait_rx(unsigned link,unsigned byte) {
        for(unsigned n=0;n<2000;n++) {
            if(d.host_rx_valid_o & (1u<<link)) {
                unsigned actual=(d.host_rx_data_o>>(8*link)) & 255;
                if(actual!=byte) std::fprintf(stderr,"link %u expected %02x got %02x\n",link,byte,actual);
                CHECK(actual==byte); return;
            }
            tick();
        }
        CHECK(false);
    }
    void acknowledge(unsigned link,unsigned byte) {
        wait_rx(link,byte); d.host_rx_ack_i |= 1u<<link; tick();
        d.host_rx_ack_i &= ~(1u<<link); d.eval();
    }
    void old_byte(unsigned link,const std::string &stage) {
        if(stage=="queued") d.serial_hold_i=1u<<link;
        command(link,1);
        for(unsigned n=0;n<64;n++) {
            if(d.engine_tx_valid_o & (1u<<link)) break;
            tick();
        }
        CHECK(d.engine_tx_valid_o & (1u<<link));
        CHECK(((d.engine_tx_data_o>>(8*link)) & 255)==0xaa);
        if(stage=="send") {
            tick(); CHECK(((d.local_tx_state_o>>(2*link)) & 3)==1);
        } else if(stage!="queued") wait_rx(link,0xaa);
        else CHECK(((d.local_tx_state_o>>(2*link)) & 3)==0);
    }
    void rearm() {
        d.boot_en_i=1; d.boot_rearm_i=1; tick(); d.boot_rearm_i=0;
        d.serial_hold_i=0; d.eval();
    }
    void peek(unsigned link) {
        d.mem_ready_i=0;
        for(unsigned byte: {1u,0u,1u,0u,0x80u}) send(link,byte);
        CHECK(d.mem_req_o && !d.mem_wr_o && d.mem_addr_o==0x80000100);
        d.mem_ready_i=1; tick(); CHECK(peek_reads==1);
        cycles(20); // old AA remains unacknowledged through boot memory ready
    }
    void reply(unsigned link) {
        for(unsigned byte: {0x78u,0x56u,0x34u,0x12u}) acknowledge(link,byte);
    }
    void quiet(unsigned mask) {
        cycles(300); CHECK(!(d.host_rx_valid_o & mask));
    }
};
static void peek_case(unsigned old_link,unsigned reply_link,const std::string &stage) {
    Sim s; s.old_byte(old_link,stage); s.rearm(); s.wait_rx(old_link,0xaa);
    s.peek(reply_link);
    CHECK(s.d.engine_tx_valid_o & (1u<<old_link));
    CHECK(((s.d.engine_tx_data_o>>(8*old_link)) & 255)==0xaa);
    if(old_link!=reply_link) {
        s.reply(reply_link); // unrelated old ACK must not block this port
        CHECK(s.d.host_rx_valid_o & (1u<<old_link));
        CHECK(((s.d.host_rx_data_o>>(8*old_link)) & 255)==0xaa);
    }
    s.acknowledge(old_link,0xaa);
    if(old_link==reply_link) s.reply(reply_link);
    s.quiet((1u<<old_link) | (1u<<reply_link));
    if(old_link==reply_link) CHECK(s.received[old_link]==std::vector<unsigned>({0xaa,0x78,0x56,0x34,0x12}));
    else {
        CHECK(s.received[old_link]==std::vector<unsigned>({0xaa}));
        CHECK(s.received[reply_link]==std::vector<unsigned>({0x78,0x56,0x34,0x12}));
    }
}
static void new_normal(unsigned link,bool reset,const std::string &stage="wait") {
    Sim s;
    if(stage=="dma") {
        s.d.mem_ready_i=0; s.command(link,1); s.cycles(2);
        CHECK(s.d.mem_req_o && s.d.mem_addr_o==0x80000200);
        s.d.cmd_hc_i=link; s.d.cmd_op_i=4; s.d.cmd_valid_i=1;
        s.tick(); s.d.cmd_valid_i=0; CHECK(!s.d.cmd_done_o);
        s.d.mem_ready_i=1; s.tick(); s.tick();
        CHECK(s.d.cmd_done_o && s.d.cmd_reply_o==4);
    } else s.old_byte(link,stage);
    if(reset) {
        if(stage!="dma") s.command(link,4);
        CHECK(s.d.cmd_reply_o==4);
    } else {
        s.rearm();
        s.send(link,2); s.send(link,0x25); s.send(link,0x26);
        CHECK(s.d.boot_done_o);
    }
    s.command(link,1,0x80000204); s.cycles(12);
    CHECK(s.normal_reads==2); // new byte queued while physical AA is outstanding
    CHECK(s.d.engine_tx_valid_o & (1u<<link));
    CHECK(((s.d.engine_tx_data_o>>(8*link)) & 255)==0xaa);
    s.d.serial_hold_i=0;
    s.acknowledge(link,0xaa); s.acknowledge(link,0xbb);
    s.quiet(1u<<link);
    CHECK(s.received[link]==std::vector<unsigned>({0xaa,0xbb}));
}
int main(int argc,char **argv) {
    CHECK(argc==2); std::string mode=argv[1];
    for(unsigned link=0;link<4;link++) {
        if(mode=="captured") peek_case(link,link,"wait");
        else if(mode=="send") peek_case(link,link,"send");
        else if(mode=="queued") peek_case(link,link,"queued");
        else if(mode=="other") peek_case(link,(link+1)%4,"wait");
        else if(mode=="new-normal") new_normal(link,false);
        else if(mode=="reset") {
            for(const std::string &stage: {"wait","send","queued","dma"})
                new_normal(link,true,stage);
        }
        else CHECK(false);
    }
    return 0;
}
