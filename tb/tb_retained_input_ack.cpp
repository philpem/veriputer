// Reuse the public engine harness and independent RAM/ACK scoreboard.
#define main boot_handover_existing_main
#include "tb_boot_handover.cpp"
#undef main

int main() {
    for (unsigned link=0; link<4; ++link) for (bool rearm: {false,true}) {
        Sim s;
        s.boot((link+1)%4, 1u<<link);
        CHECK(s.acks[link]==0); // Bootstrap never ACKs the losing byte.
        if(rearm) {
            s.pulse_rearm();
            CHECK(s.d.retained_o==0 && s.d.boot_retained_o==0);
            CHECK(s.valid(link) && s.data(link)==0x90+link);
            CHECK(s.acks[link]==0);
            finish_pending_boot(s,link,0x90+link);
            CHECK(!(s.d.retained_o & (1u<<link)));
            // No old request or duplicate ACK survives the new boot.
            s.d.step_i=1;
            const unsigned after=s.acks[link], writes=s.writes;
            for(unsigned k=0;k<8;k++) s.tick();
            CHECK(s.acks[link]==after && s.writes==writes);
            continue;
        }
        s.d.step_i=1;
        for(unsigned k=0;k<3;k++) s.tick();
        CHECK(s.d.retained_o & (1u<<link));
        CHECK(!(s.d.boot_retained_o & (1u<<link)));
        CHECK(s.acks[link]==0); // Internal bank handoff is not a wire ACK.
        s.d.step_i=0;
        const unsigned before=s.writes;
        const uint32_t addr=0x80001800+4*link;
        s.command(4+link,1,addr,2);
        s.d.mem_ready_i=0; s.d.step_i=1;
        for(unsigned k=0;k<16 && !s.d.mem_req_o;k++) s.tick();
        CHECK(s.d.mem_req_o && s.d.mem_wr_o);
        for(unsigned k=0;k<5;k++) {
            CHECK(s.valid(link) && s.data(link)==0x90+link);
            CHECK(!s.ack(link)); s.tick();
        }
        // A second byte is queued at the sender, but cannot replace the
        // first until its ACK edge. Keep VALID asserted across that edge.
        s.d.mem_ready_i=1; s.d.step_i=0;
        CHECK(s.ack(link)); s.tick();
        CHECK(s.acks[link]==1 && s.writes==before+1); // two bootstrap bytes + input
        s.data(link)=0x60+link; s.d.step_i=1;
        for(unsigned k=0;k<32 && s.acks[link]!=2;k++) s.tick();
        CHECK(s.acks[link]==2 && s.writes==before+2);
        s.valid(link)=0;
        CHECK(s.memory[addr]==((0x60+link)<<8 | (0x90+link)));
        s.d.step_i=0; s.command(4+link,5); s.d.step_i=1;
        for(unsigned k=0;k<8;k++) s.tick();
        CHECK(s.acks[link]==2 && s.writes==before+2);
    }
}
