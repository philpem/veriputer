#include "Vcore_link_commands_dut.h"
#include <array>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <fstream>
#include <iterator>
#include <map>
#include <string>
#include <vector>
#include "cpu_trace.h"

// Independent public-interface endpoint: stale reply is intentionally held
// until DONE. One command may replace another exactly on its completion edge.
#define CHECK(c) do { if(!(c)) { std::fprintf(stderr,"%s:%d cycle=%u mode=%s: %s\n",__FILE__,__LINE__,cycle,mode.c_str(),#c); std::exit(2); } } while(0)
struct Command { unsigned op,hc,pri; uint32_t ptr,cnt; };
int main(int argc, char **argv) {
    if(argc!=8) return 2;
    const std::string mode=argv[2];
    const unsigned reply_delay=std::stoul(argv[3]), memory_delay=std::stoul(argv[4]), hc=std::stoul(argv[5]);
    unsigned cycle=0;
    std::ifstream input(argv[1],std::ios::binary);
    const std::vector<unsigned char> bytes{std::istreambuf_iterator<char>(input),{}};
    CHECK(!bytes.empty());
    std::map<uint32_t,uint32_t> memory;
    CHECK(bytes.size()==65536);
    for(unsigned i=0;i<bytes.size();i++) memory[(0x7fff0000u+i)&~3u] |= uint32_t(bytes[i]) << (8*(i&3));
    const uint32_t wptr=0x80000fe0u, oldword=0x80000d01u;
    const uint32_t entry=std::stoul(argv[6],nullptr,0);
    FILE *trace_file=std::fopen(argv[7],"w"); CHECK(trace_file);
    CpuTrace observer;
    bool body=false, saw_reset=false;
    std::array<uint32_t,8> linkword;
    linkword.fill(0); // Software startup initializes the public endpoint words.
    const bool ready=mode.find("ready")!=std::string::npos;
    const bool status=mode.find("enbc")==0 || mode.find("disc")==0;
    std::vector<unsigned> expected;
    if(mode.find("enbc")==0) expected=ready ? std::vector<unsigned>{3} : std::vector<unsigned>{3,2};
    else if(mode.find("disc")==0) expected={3};
    else if(mode=="reset") expected={4};
    else expected={1,5};
    unsigned commands=0, replies=0, stalls=0;
    bool marker=false, operation_committed=false; uint32_t operation_a=0;
    bool pending=false, event=false;
    unsigned command_due=0;
    Command command{};
    bool bus=false; unsigned bus_due=0, bus_be=0; bool bus_wr=false;
    uint32_t bus_addr=0,bus_data=0;
    Vcore_link_commands_dut d;
    // Poison the old reply with the opposite Status result. Changing this
    // early would conceal a core that reads the reply without awaiting DONE.
    d.eng_cmd_reply_i=ready ? 3 : 2;
    d.rst_i=1; d.clk_i=0; d.eval(); d.clk_i=1; d.eval(); d.rst_i=0;
    for(cycle=0;cycle<20000;cycle++) {
        d.clk_i=0;
        const bool completing=pending && cycle>=command_due;
        const unsigned completed_op=command.op;
        d.eng_cmd_done_i=completing;
        if(completing) d.eng_cmd_reply_i=command.op==3 ? (ready?2:3) : command.op==4 ? 4 : 0;
        // A different output lane is waiting for its peer ACK. This is
        // legal busy-without-progress and isolates the command protocol
        // from background prefetch. Release it after the final trace marker.
        d.eng_busy_i=!marker || event || (pending && command.op==1);
        d.eng_pend1_valid_i=event; d.eng_pend1_hc_i=hc; d.eng_pend1_tok_i=1;
        d.mem_ready_i=bus && cycle>=bus_due;
        d.mem_rdata_i=memory[bus_addr&~3u];
        d.cpu_eng_rdata_i=linkword[d.cpu_eng_hc_o];
        d.eval(); d.cpu_eng_rdata_i=linkword[d.cpu_eng_hc_o]; d.eval();
        if(!bus && d.mem_req_o) {
            bus=true; bus_due=cycle+memory_delay;
            bus_addr=d.mem_addr_o; bus_data=d.mem_wdata_o;
            bus_wr=d.mem_wr_o; bus_be=d.mem_wbe_o;
            d.mem_ready_i=cycle>=bus_due; d.mem_rdata_i=memory[bus_addr&~3u]; d.eval();
        }
        if(bus) {
            CHECK(d.mem_req_o && d.mem_addr_o==bus_addr && d.mem_wr_o==bus_wr);
            if(bus_wr) CHECK(d.mem_wdata_o==bus_data && d.mem_wbe_o==bus_be);
            if(!d.mem_ready_i) stalls++;
            else if(bus_wr) for(unsigned lane=0;lane<4;lane++) if(bus_be & (1u<<lane)) {
                CHECK(bus_addr < 0x7fff0000u || bus_addr > 0x7fffffffu);
                auto &word=memory[bus_addr&~3u]; const unsigned shift=8*lane;
                word=(word & ~(255u<<shift)) | (bus_data & (255u<<shift));
            }
        }
        if(d.cpu_eng_valid_o && d.cpu_eng_wr_o && std::getenv("CORE_LINK_TRACE")) std::fprintf(stderr,"linkwrite cycle=%u hc=%u data=%08x be=%x\n",cycle,d.cpu_eng_hc_o,d.cpu_eng_wdata_o,d.cpu_eng_wbe_o);
        if(d.cpu_eng_valid_o && d.cpu_eng_wr_o) for(unsigned lane=0;lane<4;lane++) if(d.cpu_eng_wbe_o & (1u<<lane)) {
            auto &word=linkword[d.cpu_eng_hc_o]; const unsigned shift=8*lane;
            word=(word & ~(255u<<shift)) | (d.cpu_eng_wdata_o & (255u<<shift));
        }
        // Retire old identity before allowing a back-to-back token.
        if(completing) {
            replies++;
            if(command.op==1) {
                CHECK(command.ptr==0x80001e00u && command.cnt==1);
                memory[command.ptr]=0xa5; event=true;
            }
            if(command.op==5) event=false;
            pending=false;
        }
        bool launched=false; unsigned launched_op=0;
        if(d.eng_cmd_valid_o) {
            CHECK(!pending);
            CHECK(commands<expected.size());
            CHECK(d.eng_cmd_op_o==expected[commands]);
            if(d.eng_cmd_op_o==2) CHECK(completing && completed_op==3);
            CHECK(d.eng_cmd_hc_o==hc && d.eng_cmd_pri_o==1);
            commands++;
            command={d.eng_cmd_op_o,d.eng_cmd_hc_o,d.eng_cmd_pri_o,d.eng_cmd_ptr_o,d.eng_cmd_cnt_o};
            pending=true; command_due=cycle+reply_delay+1;
            launched=true; launched_op=command.op;
        }
        const bool accepted=bus && d.mem_ready_i;
        if(accepted && bus_wr && std::getenv("CORE_LINK_TRACE")) std::fprintf(stderr,"write cycle=%u addr=%08x data=%08x be=%x\n",cycle,bus_addr,bus_data,bus_be);
        d.clk_i=1; d.eval();
        if(accepted) bus=false;
        CHECK(!d.error_o);
        if(d.wr_valid_o) observer.write(d.wr_addr_o,d.wr_data_o,d.wr_be_o);
        if(d.trace_valid_o) {
            observer.emit(trace_file,d); CHECK(!std::fflush(trace_file) && !std::ferror(trace_file));
            if(!saw_reset) { CHECK(d.trace_pc_o==0x7ffffffeu); saw_reset=true; }
            if(!body && d.trace_pc_o==entry) {
                CHECK(d.trace_wptr_o==0x80000fe0u && d.trace_a_o==0 && d.trace_b_o==0 && d.trace_c_o==0);
                CHECK(memory[wptr]==0xffffffffu && memory[wptr-12]==0x80000001u);
                CHECK(commands==0 && replies==0 && !pending && !event);
                body=true; stalls=0;
            }
        }
        if(d.trace_valid_o && std::getenv("CORE_LINK_TRACE")) std::fprintf(stderr,"trace cycle=%u pc=%08x fn=%x op=%x a=%08x\n",cycle,d.trace_pc_o,d.trace_fn_o,d.trace_op_o,d.trace_a_o);
        if(body && d.trace_valid_o) {
            if(d.trace_fn_o==4 && d.trace_a_o==0x1357) marker=true;
            if(d.trace_fn_o==15 && d.trace_op_o==(mode=="reset"?0x12u:mode=="perform"?7u:mode.find("enbc")==0?0x48u:0x2fu)) {
                CHECK(!operation_committed); operation_committed=true; operation_a=d.trace_a_o;
            }
        }
        if(d.trace_valid_o && pending) {
            // Fire-and-forget Enable/Perform may commit on their ISSUE edge;
            // no following instruction may consume the uncompleted command.
            CHECK(launched && ((launched_op==2 && d.trace_fn_o==15 && d.trace_op_o==0x48) ||
                               (launched_op==1 && d.trace_fn_o==15 && d.trace_op_o==7)));
        }
        if(marker && d.halted_o && !bus) {
            CHECK(!pending && !event && operation_committed && commands==expected.size() && replies==commands);
            CHECK(stalls>0 || memory_delay==0);
            if(mode.find("enbc")==0) CHECK(memory[wptr-12]==(ready?0x80000003u:0x80000001u));
            if(mode.find("disc")==0) CHECK(operation_a==(ready?1u:0u));
            if(mode=="reset") CHECK(operation_a==oldword);
            if(mode=="perform") CHECK(memory[0x80001e00u]==0xa5);
            if(status || mode=="reset") CHECK(linkword[hc]==((mode=="enbc-false")?wptr|1u: (mode=="enbc-ready")?oldword:0x80000000u));
            CHECK(body && saw_reset); std::fclose(trace_file);
            return 0;
        }
    }
    std::fprintf(stderr,"timeout marker=%u result=%08x halt=%u commands=%u replies=%u event=%u\n",marker,operation_a,d.halted_o,commands,replies,event);
    CHECK(false);
}
