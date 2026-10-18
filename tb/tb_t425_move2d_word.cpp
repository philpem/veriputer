// Independent MOVE2D retirement, byte-write and actual RAM scoreboard probe.
#include "Vt425_top.h"
#include "Vt425_top___024root.h"
#include "Vt425_top_t425_top.h"
#include "Vt425_top_mem_core.h"
#include "verilated.h"
#include "scheduler_image.h"
#include "cpu_trace.h"
#include <filesystem>
#include <memory>
#include <array>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <fstream>
#include <iterator>
#include <vector>
#define CHECK(x) do { if (!(x)) { fprintf(stderr,"line %d: %s\n",__LINE__,#x); return 2; } } while (0)
int main(int argc, char **argv) {
    CHECK(argc == 2 || argc == 3);
    std::ifstream file(argv[1], std::ios::binary);
    CHECK(file.good());
    std::vector<uint8_t> image((std::istreambuf_iterator<char>(file)), {});
    CHECK(image.size() == 4096);
    const auto initial_image=image;
    const int reset_kind=argc==3 ? atoi(argv[2]) : 0;
    bool reset_done=false;
    Vt425_top d;
    // An immutable simulation ROM copies the complete fixture image through
    // an ordinary MOVE. Keeping setup outside RAM preserves every guard byte,
    // including the top 256 bytes used by link-bootstrap scratch space.
    using namespace scheduler_fixture;
    constexpr uint32_t rom_base=0x7fff0000u, data_base=0x7fff8000u;
    auto lead=[&](uint32_t launch){Bytes out;store(out,0x80000ffcu,launch);
        ldc(out,0x80001000u);opr(out,0x39);opr(out,0x15);return out;};
    Bytes startup=lead(rom_base);
    startup=lead(rom_base+startup.size());
    ldc(startup,data_base);ldc(startup,0x80000000u);ldc(startup,4096);opr(startup,0x4a);
    ldc(startup,0);ldc(startup,0);ldc(startup,0);
    jump(startup,rom_base+startup.size(),0x80000070u);
    Bytes rom(65536,0);
    std::copy(startup.begin(),startup.end(),rom.begin());
    std::copy(initial_image.begin(),initial_image.end(),rom.begin()+0x8000);
    Bytes trampoline;jump(trampoline,0x7fffff00u,rom_base);
    std::copy(trampoline.begin(),trampoline.end(),rom.begin()+0xff00);
    rom[65534]=0x6f;rom[65535]=0;
    namespace fs=std::filesystem;
    const char* override_dir=std::getenv("CPU_BOOT_ARTIFACT_DIR");
    fs::path artifact_base=override_dir?fs::path(override_dir):fs::current_path()/"sim/build/cpu-boot-traces";
    fs::create_directories(artifact_base);
    auto pattern=(artifact_base/"move2d-XXXXXX").string();
    std::vector<char> directory(pattern.begin(),pattern.end());directory.push_back(0);
    CHECK(::mkdtemp(directory.data()));
    const fs::path artifact_dir(directory.data());
    {std::ofstream saved(artifact_dir/"rom.bin",std::ios::binary);
        saved.write(reinterpret_cast<const char*>(rom.data()),rom.size());CHECK(bool(saved));}
    std::fprintf(stderr,"CPU boot artifacts: %s\n",artifact_dir.string().c_str());
    CpuTrace observer;
    for(unsigned offset=0;offset<rom.size();offset+=4)
        observer.memory[rom_base+offset]=uint32_t(rom[offset])|uint32_t(rom[offset+1])<<8|
            uint32_t(rom[offset+2])<<16|uint32_t(rom[offset+3])<<24;
    std::unique_ptr<FILE,int(*)(FILE*)> trace(nullptr,&std::fclose);
    unsigned epoch=0;
    uint64_t absolute_cycle=0;
    unsigned ticks=0;
    bool pending=false,completed=false;
    uint32_t native_address=0;bool native_write=false;
    uint32_t native_data=0;unsigned native_lanes=0;
    d.memory_init_hold_i=0;d.boot_iptr_i=0;d.boot_en_i=0;d.bootfromrom_i=1;
    d.analyse_i=0;d.errorin_i=0;d.eventreq_i=0;d.tick_i=0;
    d.load_en_i=0;d.load_widx_i=0;d.load_data_i=0;
    d.link0_in_valid_i=d.link1_in_valid_i=d.link2_in_valid_i=d.link3_in_valid_i=0;
    d.link0_out_ack_i=d.link1_out_ack_i=d.link2_out_ack_i=d.link3_out_ack_i=0;
    d.ext_mem_ready_i=0;d.ext_mem_rdata_i=0;d.clk_i=0;
    auto edge=[&](){
        d.clk_i=0;d.tick_i=!d.rst_i && absolute_cycle%20==0;d.eval();
        d.ext_mem_ready_i=0;
        if(d.rst_i){pending=false;completed=false;}
        else {
            if(!d.ext_mem_req_o)completed=false;
            if(!pending && !completed && d.ext_mem_req_o){
                pending=true;native_address=d.ext_mem_addr_o;native_write=d.ext_mem_wr_o;
                native_data=d.ext_mem_wdata_o;native_lanes=d.ext_mem_wbe_o;
            }
            if(pending){
                if(!d.ext_mem_req_o || d.ext_mem_addr_o!=native_address ||
                   d.ext_mem_wr_o!=native_write || d.ext_mem_wdata_o!=native_data ||
                   d.ext_mem_wbe_o!=native_lanes)throw std::runtime_error("unstable MOVE2D native request");
                uint32_t value=0;
                if((native_address>>16)==0x7fff){
                    if(native_write)throw std::runtime_error("MOVE2D wrote immutable setup ROM");
                    const unsigned offset=native_address&0xfffcu;
                    for(unsigned lane=0;lane<4;lane++)value|=uint32_t(rom[offset+lane])<<(8*lane);
                }
                // Outside ROM, preserve the original zero-read/drop-write
                // external stub behaviour used by boundary/fallback cases.
                d.ext_mem_rdata_i=value;d.ext_mem_ready_i=1;
            }
        }
        d.eval();const bool transfer=!d.rst_i && pending && d.ext_mem_ready_i;
        if(!d.rst_i && d.tick_i)++ticks;
        d.clk_i=1;d.eval();d.clk_i=0;d.eval();
        if(transfer){pending=false;completed=true;d.ext_mem_ready_i=0;d.eval();}
        ++absolute_cycle; // The external oscillator calendar survives CPU reset.
        if(!d.rst_i){
            observer.sample_writes(d);
            if(d.trace_valid_o){observer.emit(trace.get(),d);
                if(std::fflush(trace.get()) || std::ferror(trace.get()))throw std::runtime_error("MOVE2D trace write failed");}
        }
    };
    auto reload=[&](){
        trace.reset(std::fopen((artifact_dir/("trace-"+std::to_string(epoch++)+".jsonl")).string().c_str(),"w"));
        if(!trace)throw std::runtime_error("cannot create MOVE2D trace");
        observer.writes.clear();d.rst_i=1;edge();ticks=0;
        d.rst_i=0;d.eval();bool ready=false;
        for(unsigned guard=0;guard<200000;guard++){
            auto* core=d.rootp->t425_top;
            if(core->core__DOT__state==1 && core->core__DOT__body_en &&
               core->core__DOT__dec_op_ok && core->core__DOT__pc_now==0x80000070u){ready=true;break;}
            edge();
            if(d.error_o || d.rootp->t425_top->core__DOT__clk0_r!=ticks)
                throw std::runtime_error("MOVE2D ROM startup or tick mismatch");
        }
        if(!ready || d.rootp->t425_top->core__DOT__wdesc!=0x80001000u ||
           d.rootp->t425_top->core__DOT__areg || d.rootp->t425_top->core__DOT__breg ||
           d.rootp->t425_top->core__DOT__creg)throw std::runtime_error("incorrect MOVE2D body entry state");
        image=initial_image;
    };
    reload();
    auto *r=d.rootp->t425_top;
    std::array<uint32_t,3> registers{};
    std::vector<std::array<uint32_t,3>> writes;
    int begin=-1, init_begin=-1;unsigned words=0,init_latency=0;bool old_error=false;
    for(unsigned cycle=0;cycle<100000;cycle++) {
        d.eval();
        // Cancel before a coupled read, before its atomic write, or during
        // accurate row overhead. Reload and rerun to detect stale completion.
        if(begin>=0 && !reset_done &&
           ((reset_kind==1 && r->core__DOT__m2d_word_active && r->core__DOT__state==114) ||
            (reset_kind==2 && r->core__DOT__m2d_word_active && r->core__DOT__state==115) ||
            (reset_kind==3 && r->core__DOT__state==103 && r->core__DOT__m2d_row_pad!=0))) {
            reload();reset_done=true;begin=-1;init_begin=-1;
            words=0;writes.clear();
            CHECK(!d.wr_valid_o && !d.trace_valid_o);
            continue;
        }
        if(r->core__DOT__state==1 && r->core__DOT__body_en &&
           !r->core__DOT__decode_unit_blocked && r->core__DOT__dfn==15 &&
           r->core__DOT__op_now==0x5b) init_begin=cycle;
        if(r->core__DOT__state==1 && r->core__DOT__body_en &&
           !r->core__DOT__decode_unit_blocked && r->core__DOT__dfn==15 &&
           r->core__DOT__op_now>=0x5c && r->core__DOT__op_now<=0x5e) {
            CHECK(begin<0);begin=cycle;
            registers={r->core__DOT__areg,r->core__DOT__breg,r->core__DOT__creg};
            old_error=r->core__DOT__status_reg>>31;
        }
        edge();
        CHECK(r->core__DOT__clk0_r==ticks);
        CHECK(!d.error_o);
        if(d.trace_valid_o && d.trace_fn_o==15 && d.trace_op_o==0x5b) {
            CHECK(init_begin>=0);init_latency=cycle-init_begin+1;
        }
        if(d.wr_valid_o) {
            unsigned base=d.wr_addr_o & ~3u;
            for(unsigned lane=0;lane<4;lane++) if(d.wr_be_o & (1u<<lane)) {
                unsigned addr=base+lane, value=(d.wr_data_o>>(lane*8))&255;
                unsigned previous=addr>=0x80000000 && addr<0x80001000 ? image[addr&4095] : 0;
                if(begin>=0) writes.push_back({addr,previous,value});
                if(addr>=0x80000000 && addr<0x80001000) image[addr&4095]=value;
            }
            if(begin>=0 && d.wr_copy_word_o) words++;
        }
        if(begin>=0) {
            CHECK(r->core__DOT__areg==registers[0] && r->core__DOT__breg==registers[1] && r->core__DOT__creg==registers[2]);
            CHECK(bool(r->core__DOT__status_reg>>31)==old_error);
        }
        if(begin>=0 && d.trace_valid_o) {
            CHECK(!reset_kind || reset_done);
            CHECK(d.trace_fn_o==15 && d.trace_op_o>=0x5c && d.trace_op_o<=0x5e);
            CHECK(d.trace_a_o==registers[0] && d.trace_b_o==registers[1] && d.trace_c_o==registers[2]);
            CHECK((r->core__DOT__status_reg & ((1u<<9)|(1u<<3)))==0);
            printf("{\"init_latency\":%u,\"latency\":%u,\"words\":%u,\"regs\":[%u,%u,%u],\"error\":%u,\"writes\":[",init_latency,cycle-begin+1,words,d.trace_a_o,d.trace_b_o,d.trace_c_o,unsigned(old_error));
            for(unsigned i=0;i<writes.size();i++) printf("%s[%u,%u,%u]",i?",":"",writes[i][0],writes[i][1],writes[i][2]);
            printf("],\"memory\":[");
            for(unsigned a=0;a<4096;a++) printf("%s%u",a?",":"",unsigned(r->bram->mem[a/4]>>(8*(a%4)))&255);
            printf("]}\n");return 0;
        }
    }
    CHECK(false);
}
