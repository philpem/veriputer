#include "Vboot_handover_dut.h"
#include <array>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <map>
#include <string>

// Check the public RAM/lane accept edges, not an expected copy of the FSM.
#define CHECK(c) do { if (!(c)) { std::fprintf(stderr, "%s:%d: %s\n", __FILE__, __LINE__, #c); std::exit(2); } } while (0)
struct Sim {
    Vboot_handover_dut d;
    unsigned reads=0, writes=0, sends=0, consumes=0;
    std::array<unsigned,4> acks{};
    std::map<uint32_t,uint32_t> memory;
    CData &valid(unsigned n) { return *std::array<CData*,4>{&d.link0_in_valid_i,&d.link1_in_valid_i,&d.link2_in_valid_i,&d.link3_in_valid_i}[n]; }
    CData &data(unsigned n) { return *std::array<CData*,4>{&d.link0_in_d_i,&d.link1_in_d_i,&d.link2_in_d_i,&d.link3_in_d_i}[n]; }
    bool ack(unsigned n) { d.eval(); return std::array<unsigned,4>{d.link0_in_ack_o,d.link1_in_ack_o,d.link2_in_ack_o,d.link3_in_ack_o}[n]; }
    unsigned out_valid() { return d.link0_out_valid_o | d.link1_out_valid_o | d.link2_out_valid_o | d.link3_out_valid_o; }
    void tick() {
        d.clk_i=0; d.eval();
        for(unsigned n=0;n<4;n++) if(ack(n)) acks[n]++;
        if(d.mem_req_o && d.mem_ready_i) {
            if(d.mem_wr_o) {
                writes++;
                uint32_t &word=memory[d.mem_addr_o & ~3u];
                for(unsigned lane=0;lane<4;lane++) if(d.mem_wbe_o & (1u<<lane)) {
                    const unsigned shift=8*lane;
                    word=(word & ~(255u<<shift)) | (d.mem_wdata_o & (255u<<shift));
                }
            } else reads++;
        }
        for(unsigned n=0;n<4;n++) {
            if(d.send_retire_o & (1u<<n)) sends++;
            if(d.cons_retire_o & (1u<<n)) consumes++;
        }
        d.clk_i=1; d.eval();
    }
    Sim() { d.rst_i=1; tick(); d.rst_i=0; d.boot_en_i=1; d.mem_ready_i=1; tick(); }
    void command(unsigned hc,unsigned op,uint32_t ptr=0,uint32_t cnt=1) {
        d.cmd_valid_i=1; d.cmd_hc_i=hc; d.cmd_op_i=op;
        d.cmd_ptr_i=ptr; d.cmd_cnt_i=cnt; tick(); d.cmd_valid_i=0; d.eval();
    }
    void byte(unsigned link,unsigned value) {
        valid(link)=1; data(link)=value;
        for(unsigned i=0;i<64;i++) {
            if(ack(link)) { tick(); valid(link)=0; d.eval(); return; }
            tick();
        }
        CHECK(false);
    }
    void boot(unsigned link,unsigned losers=0) {
        d.mem_ready_i=1;
        byte(link,2);
        for(unsigned n=0;n<4;n++) if(losers & (1u<<n)) { valid(n)=1; data(n)=0x90+n; }
        byte(link,0x25); byte(link,0x26);
        CHECK(d.boot_done_o && d.boot_link_o==link);
        tick();
    }
    void pulse_rearm() {
        d.boot_rearm_i=1; d.eval();
        tick(); CHECK(!d.boot_done_o); d.boot_rearm_i=0; d.eval();
    }
    void clean() {
        CHECK(!d.busy_o && !d.pend0_valid_o && !d.pend1_valid_o);
        CHECK(!out_valid());
    }
};
struct Bus {
    uint32_t addr, data; unsigned wr, be;
    explicit Bus(Sim &s):addr(s.d.mem_addr_o),data(s.d.mem_wdata_o),wr(s.d.mem_wr_o),be(s.d.mem_wbe_o) { CHECK(s.d.mem_req_o); }
    void held(Sim &s) {
        CHECK(s.d.mem_req_o && s.d.mem_addr_o==addr && s.d.mem_wr_o==wr && s.d.mem_wbe_o==be && s.d.mem_wdata_o==data);
    }
};

static void transport(bool write) {
    for(unsigned link=0;link<4;link++) for(unsigned latency: {7u,1u,0u}) {
        Sim s; s.boot((link+1)%4);
        const unsigned other=(link+2)%4;
        const uint32_t addr=0x80001000+4*link+3;
        // Preserve RAM/register words; rearm clears protocol, not low-page memory.
        s.d.reg_valid_i=1; s.d.reg_wr_i=1; s.d.reg_hc_i=other;
        s.d.reg_wbe_i=15; s.d.reg_wdata_i=0x11223344; s.tick(); s.d.reg_valid_i=0;
        if(write) {
            s.command(4+link,1,addr,2);
            s.valid(link)=1; s.data(link)=0x5a;
            s.d.step_i=1; s.tick(); s.d.step_i=0;

        } else {
            // A ready input request would ordinarily chain after this read.
            // Start must suppress that next request rather than aborting it.
            s.valid(other)=1; s.data(other)=2;
            s.d.step_i=1; s.tick(); s.d.step_i=0;
            s.command(4+other,1,0x80001200,5);
            s.command(link,1,addr,2);
        }
        s.d.mem_ready_i=0; s.d.step_i=1; s.tick(); s.d.step_i=0;
        Bus old(s); CHECK(old.addr==addr && bool(old.wr)==write);
        // Obsolete output work must not start after this accepted write.
        if(write) s.command(other,1,0x80001200,5);
        // A token accepted before start must not survive into the new program.
        s.command(write ? 4+link : link,1,0x80001300,8);
        const unsigned reads=s.reads, writes=s.writes, sends=s.sends, consumes=s.consumes;
        const unsigned ack_before=s.acks[link];
        s.d.mem_rdata_i=0xc7000000;
        if(latency==0) s.d.mem_ready_i=1; // ready and start on the same edge
        s.pulse_rearm();
        if(latency!=0) {
            for(unsigned n=0;n<latency;n++) { old.held(s); CHECK(!s.d.owner_o && !s.d.boot_done_o); s.tick(); }
            s.d.mem_ready_i=1;
            old.held(s); s.tick();
        }
        if(write) {
            CHECK(s.writes==writes+1 && s.reads==reads && s.consumes==consumes+1);
            CHECK(s.acks[link]==ack_before+1);
            CHECK(s.memory[addr & ~3u]==0x5a000000);
            s.valid(link)=0;
        } else {
            CHECK(s.reads==reads+1 && s.writes==writes && s.sends==sends+1);
            CHECK(s.consumes==consumes);
            s.d.cs_sel_i=link; s.d.eval(); CHECK(s.d.cs_dbuff_o==0xc7);
            // Unaccepted old input remains on the wire for the new bootstrap.
            CHECK(s.acks[other]==0);
        }
        CHECK(!s.d.mem_req_o); s.tick(); s.clean(); CHECK(s.d.owner_o);
        CHECK(s.d.reg_rdata_o==0x11223344);
        if(write) s.boot((link+1)%4);
        else {
            // The fresh byte is a valid new control byte, not an old DMA ack.
            CHECK(s.ack(other)); s.tick(); s.valid(other)=0;
            s.byte(other,0x25); s.byte(other,0x26);
            CHECK(s.d.boot_done_o && s.d.boot_link_o==other);
        }
        s.d.step_i=1;
        for(unsigned n=0;n<6;n++) s.tick();
        s.clean(); // No old request, queued token, or event reappears after boot.
    }
}

// START polls input links in index order (Instruction Set Appendix START).
// A losing wire byte has never been ACKed, so it is the next boot control;
// use its original count rather than changing a byte still owned by sender.
static void finish_pending_boot(Sim &s, unsigned link, unsigned count) {
    const unsigned ack_before=s.acks[link], writes_before=s.writes;
    CHECK(s.valid(link) && s.data(link)==count);
    for(unsigned k=0;k<64 && !s.ack(link);k++) s.tick();
    CHECK(s.ack(link));
    for(unsigned other=0;other<4;other++) if(other!=link) CHECK(!s.ack(other));
    s.tick(); s.valid(link)=0; s.d.eval();
    CHECK(s.acks[link]==ack_before+1);
    // No byte write may be manufactured from the former retained bank.
    for(unsigned k=0;k<3;k++) s.tick();
    CHECK(s.writes==writes_before && s.acks[link]==ack_before+1);
    for(unsigned k=0;k<count;k++) s.byte(link,0x25);
    CHECK(s.d.boot_done_o && s.d.boot_link_o==link);
    CHECK(s.acks[link]==ack_before+1+count);
    CHECK(s.writes==writes_before+count);
    CHECK(!s.valid(link));
    s.clean();
}

static void retained() {
    Sim s; s.boot(3,7);
    CHECK(s.d.boot_retained_o==7 && s.d.buffered_o==0);
    for(unsigned n=0;n<3;n++) CHECK(s.acks[n]==0);
    // All three lower links already offer boot counts on their wires. Each
    // START selects the first pending index, rather than preserving Link3
    // as an artificial winner by hiding the losing bytes from boot polling.
    for(unsigned winner=0;winner<3;winner++) {
        std::array<unsigned,4> before=s.acks;
        s.pulse_rearm();
        CHECK(s.d.retained_o==0 && s.d.buffered_o==0 && s.d.boot_retained_o==0);
        for(unsigned n=winner;n<3;n++) {
            CHECK(s.valid(n) && s.data(n)==0x90+n);
            CHECK(s.acks[n]==before[n]);
        }
        finish_pending_boot(s,winner,0x90+winner);
        for(unsigned n=winner+1;n<3;n++) {
            CHECK(s.valid(n) && s.data(n)==0x90+n);
            CHECK(s.acks[n]==before[n]);
        }
    }
    CHECK(!s.d.buffered_o); s.clean();
}

static void boot_memory() {
    for(unsigned link=0;link<4;link++) for(unsigned control: {0u,1u,2u}) {
        Sim s;
        s.byte(link,control);
        const uint32_t addr=control==2 ? 0x80000070 : 0x80001500+4*link;
        if(control!=2) {
            for(unsigned n=0;n<4;n++) s.byte(link,(addr>>(8*n)) & 255);
            if(control==0) for(unsigned n=0;n<4;n++) s.byte(link,0x10+n);
        } else {
            s.valid(link)=1; s.data(link)=0x5a;
        }
        s.d.mem_ready_i=0; s.d.eval(); Bus old(s);
        CHECK(old.addr==addr && bool(old.wr)==(control!=1));
        const unsigned reads=s.reads, writes=s.writes, ack_before=s.acks[link];
        s.pulse_rearm();
        for(unsigned n=0;n<5;n++) { old.held(s); s.tick(); }
        // A loser first appears on the drain/rearm edge, before the boot
        // retained bank has had a clock to latch it.
        const unsigned loser=(link+1)%4;
        s.valid(loser)=1; s.data(loser)=0x90+loser;
        s.d.mem_ready_i=1; s.d.mem_rdata_i=0xdeadbeef; s.tick();
        CHECK(!(s.d.retained_o & (1u<<loser)) && s.acks[loser]==0);
        CHECK(s.reads==reads+(control==1) && s.writes==writes+(control!=1));
        if(control==2) { CHECK(s.acks[link]==ack_before+1); s.valid(link)=0; }
        CHECK(!s.d.mem_req_o && !s.out_valid() && !s.d.boot_done_o);
        // The drain edge retires the accepted old transaction exactly once.
        // The unACKed loser is now an eligible START control, not old input
        // work to be delivered by DMA after forcing a different boot winner.
        finish_pending_boot(s,loser,0x90+loser);
        CHECK(s.reads==reads+(control==1));
        CHECK(s.writes==writes+(control!=1)+(0x90+loser));
    }
}

static void fresh_events() {
    Sim s; s.boot(3);
    // A zero-count output and an armed input both have obsolete pending wakes.
    s.command(0,1,0x80001000,0); s.d.step_i=1; s.tick(); s.d.step_i=0;
    s.valid(1)=1; s.data(1)=2; s.d.step_i=1; s.tick(); s.d.step_i=0;
    s.command(5,2); s.d.step_i=1; s.tick(); s.d.step_i=0;
    CHECK(s.d.pend0_valid_o && s.d.busy_o && (s.d.buffered_o & 2));
    CHECK(s.acks[1]==0);
    s.pulse_rearm(); s.clean(); CHECK(!(s.d.buffered_o & 2));
    // The still-valid fresh lane is reread once as the new bootstrap control.
    CHECK(s.ack(1)); s.tick(); s.valid(1)=0;
    s.byte(1,0x25); s.byte(1,0x26);
    CHECK(s.d.boot_done_o && s.d.boot_link_o==1); s.clean();
}

int main(int argc,char **argv) {
    CHECK(argc==2);
    const std::string mode=argv[1];
    if(mode=="read") transport(false);
    else if(mode=="write") transport(true);
    else if(mode=="retained") retained();
    else if(mode=="boot-memory") boot_memory();
    else if(mode=="fresh-events") fresh_events();
    else CHECK(false);
    return 0;
}
