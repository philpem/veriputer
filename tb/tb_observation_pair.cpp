// Finish from a literal software Link1 transcript, never
// trace/retirement/FP observation signals. Both CPUs see identical input pins.
#include "Vobservation_pair.h"
#include "verilated.h"
#include <cstdint>
#include <cstdio>
#include <fstream>
#include <iterator>
#include <stdexcept>
#include <string>
#include <vector>
static std::vector<uint8_t> bytes(const char *path) {
    std::ifstream input(path,std::ios::binary);
    if (!input) throw std::runtime_error(std::string("cannot read ")+path);
    return {(std::istreambuf_iterator<char>(input)), {}};
}
int main(int argc,char **argv) {
    Verilated::commandArgs(argc,argv);
    // MODE ROM_IMAGE COLD WARM EXPECTED PUBLIC_LOG POLICY; MODE is rom or link.
    if (argc!=8) return 2;
    try {
        const bool rom=std::string(argv[1])=="rom";
        if (!rom && std::string(argv[1])!="link") return 2;
        auto image=bytes(argv[2]), stream=bytes(argv[3]), warm=bytes(argv[4]), expected=bytes(argv[5]);
        const std::string policy=argv[7];
        if(policy!="plain" && policy!="reset" && policy!="start" && policy!="event" && policy!="analyse") return 2;
        if(policy=="reset" && (rom || warm.empty())) return 2;
        if (image.size()!=65536 || expected.empty() || (!rom && stream.empty())) return 2;
        Vobservation_pair d;
        d.clk_i=0;d.rst_i=1;d.tick_i=0;d.bootfromrom_i=rom;
        d.analyse_i=d.errorin_i=d.eventreq_i=0;
        d.rom_load_en_i=0;d.rom_load_widx_i=0;d.rom_load_data_i=0;
        d.link0_in_valid_i=d.link1_in_valid_i=d.link2_in_valid_i=d.link3_in_valid_i=0;
        d.link0_in_d_i=d.link1_in_d_i=d.link2_in_d_i=d.link3_in_d_i=0;
        d.link0_out_ack_i=d.link1_out_ack_i=d.link2_out_ack_i=d.link3_out_ack_i=1;
        bool first_reset_seen=false;
        unsigned observation_activity=0;
        const char *stage="ROM-install", *edge_phase="initial";
        unsigned stage_cycle=0; unsigned long long absolute_edge=0;
        size_t sent=0,received=0;
        auto diagnose=[&]() {
            fprintf(stderr,"stage=%s cycle=%u absolute_edge=%llu edge_phase=%s "
                "policy=%s rom=%u mask=%02x off_nonzero=%u class_mismatch=%u "
                "rst=%u clk=%u tick=%u event=%u analyse=%u errorin=%u "
                "sent=%zu received=%zu load=%u word=%u\n",
                stage,stage_cycle,absolute_edge,edge_phase,policy.c_str(),unsigned(d.bootfromrom_i),
                unsigned(d.difference_o),unsigned(d.off_observation_nonzero_o),unsigned(d.class_mismatch_o),
                unsigned(d.rst_i),unsigned(d.clk_i),unsigned(d.tick_i),unsigned(d.eventreq_i),
                unsigned(d.analyse_i),unsigned(d.errorin_i),sent,received,
                unsigned(d.rom_load_en_i),unsigned(d.rom_load_widx_i));
#define DUMP_SIDE(N) fprintf(stderr,"side" #N " control(step,eventACK,eventWAIT,error,errorPIN,halt,bootDONE)=%02x " \
                "mem(req,wr,BE,ready)=%02x addr=%08x wdata=%08x rdata=%08x " \
                "links(data3..0)=%08x valid=%x ack=%x hi=%u lo=%u\n", \
                unsigned(d.debug##N##_control_o),unsigned(d.debug##N##_mem_flags_o), \
                unsigned(d.debug##N##_mem_addr_o),unsigned(d.debug##N##_mem_wdata_o), \
                unsigned(d.debug##N##_mem_rdata_o),unsigned(d.debug##N##_link_data_o), \
                unsigned(d.debug##N##_link_valid_o),unsigned(d.debug##N##_link_ack_o), \
                unsigned(d.debug##N##_timer_hi_o),unsigned(d.debug##N##_timer_lo_o))
            DUMP_SIDE(0);DUMP_SIDE(1);
#undef DUMP_SIDE
            fprintf(stderr,"host link3 valid=%u data=%02x; output ACKs=%u%u%u%u\n",
                unsigned(d.link3_in_valid_i),unsigned(d.link3_in_d_i),
                unsigned(d.link3_out_ack_i),unsigned(d.link2_out_ack_i),
                unsigned(d.link1_out_ack_i),unsigned(d.link0_out_ack_i));
        };
        auto fail=[&](const std::string &message) {diagnose();throw std::runtime_error(message);};
        auto compare=[&]() {
            d.eval();
            if(d.difference_o) fail("public output mismatch");
            if(first_reset_seen && d.off_observation_nonzero_o)
                fail("disabled observation output is nonzero");
            if(first_reset_seen && d.class_mismatch_o)
                fail("enabled retirement class invariant mismatch");
        };
        auto edge=[&]() {
            edge_phase="before-rise";d.clk_i=0;compare();
            edge_phase="after-rise";d.clk_i=1;d.eval();++absolute_edge;
            if(d.rst_i)first_reset_seen=true;
            else observation_activity |= unsigned(d.on_observation_activity_o);
            compare();edge_phase="after-fall";d.clk_i=0;compare();
        };
        for(unsigned index=0;index<16384;++index) {
            stage_cycle=index;
            d.rom_load_en_i=1;d.rom_load_widx_i=index;
            uint32_t word=0;for(unsigned lane=0;lane<4;++lane) word|=uint32_t(image[index*4+lane])<<(lane*8);
            d.rom_load_data_i=word;edge();
        }
        d.rom_load_en_i=0;d.rst_i=0;
        std::ofstream log(argv[6]);if(!log) return 2;
        stage="normal";
        bool reset_done=false; unsigned reset_remaining=0, rom_analyse_hold=0;
        bool analyse_requested=false,event_requested=false,event_ack_seen=false,event_ack_fell=false;
        uint32_t expected_hi=0,expected_lo=0;unsigned phase=0;
        bool meta=false,sync=false,delayed=false;
        // START reset is internal. Its exact edge is not independently exposed
        // by this ROM fixture, so the external calendar oracle is explicitly
        // limited to scenarios with only host-known reset epochs. Pair timer
        // equality is nevertheless checked on every edge in every scenario.
        const bool independent_calendar=!d.configured_self_tick_o && policy!="start";
        for(unsigned cycle=0;cycle<300000;++cycle) {
            stage_cycle=cycle;edge_phase="inputs";
            d.tick_i=cycle%7==0;
            d.link3_in_valid_i=!d.rst_i && !rom && sent<stream.size();
            d.link3_in_d_i=d.link3_in_valid_i?stream[sent]:0;
            compare();
            const bool input=d.link3_in_valid_i && d.link3_in_ack_o;
            const bool output=d.link1_out_valid_o;
            const uint8_t value=d.link1_out_d_o;
            if(d.link0_out_valid_o || d.link2_out_valid_o || d.link3_out_valid_o)
                fail("unexpected output lane");
            const bool reset_edge=d.rst_i;
            const bool qualified_tick=d.configured_sync_tick_o?(sync && !delayed):bool(d.tick_i);
            if(reset_edge) {expected_hi=expected_lo=phase=0;meta=sync=delayed=false;}
            else {
                if(qualified_tick) {++expected_hi;if(++phase==64){phase=0;++expected_lo;}}
                delayed=sync;sync=meta;meta=d.tick_i;
            }
            edge();
            if(independent_calendar && (d.timer_hi_o!=expected_hi || d.timer_lo_o!=expected_lo))
                fail("independent external tick calendar mismatch expected_hi="+std::to_string(expected_hi)+" expected_lo="+std::to_string(expected_lo));
            if(d.error_o || d.errorpin_o) fail("unexpected public error");
            if(input)++sent;
            if(output) {
                if(received==expected.size()) {
                    fprintf(stderr,"transcript offset=%zu expected=EOF actual=%02x\n",received,unsigned(value));
                    fail("extra software transcript byte");
                }
                if(value!=expected[received]) {
                    fprintf(stderr,"transcript offset=%zu expected=%02x actual=%02x\n",
                        received,unsigned(expected[received]),unsigned(value));
                    fail("literal software transcript mismatch");
                }
                ++received;
            }
            log<<"{\"cycle\":"<<cycle<<",\"tick\":"<<unsigned(d.tick_i)
               <<",\"hi\":"<<d.timer_hi_o<<",\"lo\":"<<d.timer_lo_o
               <<",\"input_accepted\":"<<input<<",\"sent\":"<<sent
               <<",\"reset\":"<<reset_edge<<",\"event_ack\":"<<unsigned(d.eventack_o)
               <<",\"event_waiting\":"<<unsigned(d.eventwaiting_o)
               <<",\"calendar_checked\":"<<independent_calendar
               <<",\"out\":"<<output<<",\"byte\":"<<unsigned(value)<<"}\n";
            if(policy=="event" && !event_requested && received==1) {
                if(!d.eventwaiting_o) fail("READY without parked Event receiver");
                d.eventreq_i=1;event_requested=true;
            }
            if(event_requested && d.eventack_o) {event_ack_seen=true;d.eventreq_i=0;}
            if(event_ack_seen && !d.eventack_o) event_ack_fell=true;
            if(policy=="analyse" && !analyse_requested && received==1) {
                if(d.halted_o) fail("READY did not establish runnable loop before Analyse");
                d.analyse_i=1;analyse_requested=true;
            }
            if(policy=="reset" && !reset_done && !reset_remaining && received==1) {
                if(sent!=stream.size()) fail("READY before complete cold bootstrap");
                reset_remaining=4;d.rst_i=1;
            } else if(policy=="analyse" && analyse_requested && !reset_done && !reset_remaining && d.halted_o) {
                reset_remaining=6;d.rst_i=1;
            } else if(reset_remaining) {
                if(!--reset_remaining) {
                    d.rst_i=0;stream=warm;sent=0;reset_done=true;
                    if(policy=="analyse" && rom) rom_analyse_hold=2;
                }
            } else if(rom_analyse_hold) {
                if(d.memory_req_o) fail("ROM fetched while Analyse held after reset");
                if(!--rom_analyse_hold) d.analyse_i=0;
            }
            // Link Analyse remains high throughout the physical count-load.
            // Release before the first opcode; A/B capture already happened.
            if(policy=="analyse" && reset_done && !rom && sent==stream.size()) d.analyse_i=0;
            if(received==expected.size() && (rom || sent==stream.size()) &&
               (policy!="event" || event_ack_fell)) {
                log.flush();if(!log)return 2;
                if ((observation_activity & 3u) != 3u)
                    fail("explicit observation opt-in emitted no CPU trace or write records");
                printf("observation_activity=%02x\n",observation_activity);
                puts("PASS literal transcript and continuous public equivalence");return 0;
            }
        }
        fail("software transcript timeout");
    } catch(const std::exception &error) {fprintf(stderr,"%s\n",error.what());return 1;}
}
