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
  sim.load(argv[1], true);
  auto *core = sim.d.rootp->t425_top;
  bool ready = false;
  for (unsigned guard = 0; guard < 10000; ++guard) {
    core = sim.d.rootp->t425_top;
    if (core->core__DOT__state == 1 && core->core__DOT__body_en &&
        core->core__DOT__dec_op_ok && core->core__DOT__pc_now == 0x80000080u) {
      ready = true;
      break;
    }
    sim.d.tick_i = (sim.cycle % 20) == 0;
    sim.d.eval();
    sim.edge();
    ++sim.cycle;
    CHECK(!sim.d.error_o);
  }
  CHECK(ready);
  CHECK(core->core__DOT__wdesc == (0x80000800u | unsigned(atoi(argv[2]))));
  CHECK(sim.boot.observer.memory[0x8000002cu] == 0x80000001u);
  sim.run();
  if (argc == 4) {
    CHECK(!core->core__DOT__tint_en0_r);
    CHECK(!core->core__DOT__tint_en1_r);
  }
}
