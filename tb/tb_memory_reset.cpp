#include "Vmemory_reset_dut.h"
#include "verilated.h"
#include <cstdlib>
#include <string>
#include <iostream>
// Force otherwise uninitialized control flops high: reset must clear them.
static int init_powerup() { Verilated::randReset(1); return 0; }
static const int powerup = init_powerup();
static Vmemory_reset_dut d;
static void tick() { d.clk_i=0; d.eval(); d.clk_i=1; d.eval(); }
static void check(bool ok) { if (!ok) { std::cerr << "memory reset regression failed\n"; std::exit(1); } }
static void idle() {
 d.cpu_ram_re_i=d.cpu_ram_we_i=d.cpu_ram_fre_i=d.cpu_ram_fwe_i=0;
 d.eng_mem_req_i=d.fetch_re_i=0;
}
static void reset() {
 d.rst_i=1; tick();
 check(!d.cpu_ram_ready_o && !d.eng_mem_ready_o && !d.fetch_ready_o && !d.bram_ready_o && !d.ext_ready_o);
 d.rst_i=0; idle(); tick();
}
int main(int argc, char **argv) {
 Verilated::commandArgs(argc,argv);
 d.rst_i=0;
 d.cpu_ram_addr_i=0; d.cpu_ram_wdata_i=0;
 d.eng_mem_addr_i=0; d.eng_mem_wdata_i=0; d.eng_mem_wr_i=0;
 d.fetch_addr_i=0;
 idle(); d.cpu_ram_be_i=d.eng_mem_wbe_i=15;
 reset(); // No setup transaction has touched pending state.
 d.cpu_ram_re_i=1; d.eng_mem_req_i=1; tick();
 check(d.cpu_ram_ready_o && d.bram_ready_o && d.eng_mem_ready_o && d.ext_ready_o);
 reset(); // Pending reads and engine owner are discarded.
 d.cpu_ram_we_i=1; d.cpu_ram_wdata_i=0x12345678; tick();
 reset(); // Accepted writes survive cancellation of their response.
 d.cpu_ram_re_i=1; tick(); check(d.cpu_ram_rdata_o==0x12345678 && d.bram_rdata_o==0x12345678);
 idle(); tick();
 d.rst_i=1; d.cpu_ram_we_i=1; d.cpu_ram_wdata_i=0xffffffff; tick();
 d.rst_i=0; idle(); tick(); d.cpu_ram_re_i=1; tick();
 check(d.cpu_ram_rdata_o==0x12345678 && d.bram_rdata_o==0x12345678);
 idle(); tick();
 // Ordinary accepted CPU writes establish the later collision fixture.
 d.cpu_ram_we_i=1; d.cpu_ram_wdata_i=0xaabbccdd; tick();
 check(d.cpu_ram_ready_o && d.bram_ready_o);
 idle(); tick(); d.fetch_re_i=1; tick();
 check(d.fetch_ready_o && d.fetch_rdata_o==0xaabbccdd); reset();
 if (argc > 1 && std::string(argv[1]) == "reset") {
  std::cout << "memory reset checks passed\n"; return 0;
 }
 // Fast CPU read vs engine write: engine retries, CPU sees old data.
 d.cpu_ram_fre_i=1; d.eng_mem_req_i=1; d.eng_mem_wr_i=1;
 d.eng_mem_wdata_i=0x87654321; tick();
 check(!d.eng_mem_ready_o && d.cpu_ram_rdata_o==0xaabbccdd);
 d.cpu_ram_fre_i=0; tick(); check(d.eng_mem_ready_o); idle(); tick();
 // CPU write vs fetch: withhold response until fetch retries safely.
 d.cpu_ram_fwe_i=1; d.cpu_ram_wdata_i=0x11223344; d.fetch_re_i=1; tick();
 check(!d.fetch_ready_o); d.cpu_ram_fwe_i=0; tick();
 check(d.fetch_ready_o && d.fetch_rdata_o==0x11223344); reset();
 // CPU routed read vs engine write; CPU write vs engine read/write.
 for (int mode=0; mode<3; ++mode) {
 d.cpu_ram_re_i=(mode==0); d.cpu_ram_we_i=(mode!=0);
 d.eng_mem_req_i=1; d.eng_mem_wr_i=(mode!=1); tick();
 check(!d.eng_mem_ready_o); d.cpu_ram_re_i=d.cpu_ram_we_i=0;
 tick(); check(d.eng_mem_ready_o); reset();
 }
 std::cout << "memory reset and collision checks passed\n";
}
