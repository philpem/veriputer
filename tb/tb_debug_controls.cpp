// Reuse the accepted-byte/retirement scoreboard with either running priority.
// Renaming C++ main removes its implicit return-zero rule; this unused
// imported entry point does not participate in the probe.
#pragma GCC diagnostic push
#pragma GCC diagnostic ignored "-Wreturn-type"
#define main control_records_main
#include "tb_control_records.cpp"
#undef main
#pragma GCC diagnostic pop
int main(int argc, char **argv) {
  Verilated::commandArgs(argc, argv);
  CHECK(argc == 3 || argc == 4);
  Sim sim;
  sim.load(argv[1]);
  // A high-priority STOPP resumes the saved low context. Mark that
  // context NotProcess so both fixtures terminate through the idle path.
  sim.d.rst_i = 1;
  sim.d.load_en_i = 1;
  sim.d.load_widx_i = 0x2C / 4;
  sim.d.load_data_i = 0x80000001;
  sim.edge();
  sim.d.load_en_i = 0;
  sim.d.rst_i = 0;
  sim.d.eval();
  auto *core = sim.d.rootp->t425_top;
  core->core__DOT__wdesc = (core->core__DOT__wdesc & ~1u) | unsigned(atoi(argv[2]));
  sim.d.eval();
  sim.run();
  if (argc == 4) {
    CHECK(!core->core__DOT__tint_en0_r);
    CHECK(!core->core__DOT__tint_en1_r);
  }
}
