PYTHON ?= python3
YOSYS  ?= yosys
FUSESOC ?= fusesoc

# Latches are forbidden even where other established warnings are nonfatal.
VERILATOR_LATCH_FLAGS = -Werror-LATCH
# Cover generic $dlatch/$adlatch/$dlatchsr and mapped $_DLATCH_* cells.
YOSYS_NO_LATCHES = select -assert-none t:*latch* t:*LATCH*

# Core RTL (everything t425_top pulls in) and the C011/C012 link-adaptor set.
CORE_RTL = rtl/t425/arithmetic/t425_div.v rtl/t425/arithmetic/t425_mul.v \
           rtl/t805/fpu/t805_fp_stack.v rtl/t805/fpu/t805_fp_arith.v rtl/t805/fpu/t805_fp_convert.v rtl/t805/fpu/t805_fp_special.v \
           rtl/t425/arithmetic/t425_shift.v rtl/t425/arithmetic/t425_longshift.v rtl/t425/arithmetic/t425_norm.v rtl/t425/arithmetic/t425_bitcnt.v rtl/t425/arithmetic/t425_crc.v rtl/t425/core/core_regs.v \
           rtl/t425/memory/mem_arb.v rtl/t425/memory/mem_bram.v rtl/t425/memory/mem_tdp_byte.v rtl/t425/memory/mem_core.v \
           rtl/t425/memory/mem_ext.v \
           rtl/t425/links/link_boot.v rtl/t425/links/link_port.v rtl/t425/links/link_engine.v \
           rtl/t425/links/link_serial.v rtl/t425/core/t425_core.v rtl/t425/wrappers/t425_top.v
T425_BUS_RTL = rtl/t425/memory/mem_t425bus.v rtl/t425/memory/mem_t425_bridge.v
MEMORY_ATTACHED_RTL = $(CORE_RTL) $(T425_BUS_RTL) rtl/t425/memory/t425_memory.v rtl/t425/wrappers/t425_memory_top.v
C011_RTL = rtl/t425/links/link_serial.v rtl/adapters/c011_mode1.v rtl/adapters/c011_mode2.v \
           rtl/adapters/c011_serial.v

# Test tiers, fastest to slowest:
#   make smoke       pure-Python golden/unit tests, no Verilator   (~seconds)
#   make test-one T=...   one module: make test-one T=tests.test_ispy2_network
#   make test        syntax + full unit/corpus regression          (depends on cached builds)
#   make check       syntax + Verilog lint + synthesis (merge gate) (~3 min)
#   make synth-check Yosys synthesis only (minimal covering set)    (~2.5 min)
#   make ci          everything: test + synth-check                 (full regression plus synthesis)
.PHONY: test test-one smoke check ci lint synth-check synth-fpga hdl-check tvs1 tvs2 release-check quick-check docs docs-serve clean

# Full regression suite: Python syntax + lint, then every test.
test: lint
	PYTHONPATH=tools $(PYTHON) -m unittest discover -s tests -v

# Short PR gate; full regression and hardware synthesis remain separate gates.
quick-check: smoke lint
	PYTHONPATH=tools $(PYTHON) scripts/run_quick_checks.py $(QUICK_ARGS)

# One targeted module (or a few, space-separated): make test-one T=tests.test_boot
test-one:
	PYTHONPATH=tools $(PYTHON) -m unittest -v $(T)

# Smoke: the pure-Python golden/unit tests. No Verilator build, so it is fast
# enough to run before every commit; the RTL paths are covered by `make test`.
smoke:
	PYTHONPATH=tools $(PYTHON) -m unittest -v \
	    tests.test_quartus_ram tests.test_verilator_cache tests.test_control_build_cache tests.test_move_build_cache tests.test_setup_hdl_tools tests.test_maintenance_setup tests.test_quick_ci tests.test_ispy_overlap_lifecycle tests.test_tp_isa tests.test_tpasm_golden tests.test_t805_fpu tests.test_fpu_state tests.test_fp_ieee tests.test_fp_ops tests.test_fp_execution tests.test_fp_preemption tests.test_debug_ops \
	    tests.test_analyse_golden tests.test_scheduler_golden tests.test_cpu_boot_image tests.test_cpu_boot_runner tests.test_cpu_boot_controls.TestControlBootImages tests.test_fp_boot_harness.TestFpBootOracle \
	    tests.test_timer_golden tests.test_channels_golden \
	    tests.test_timeslice_golden tests.test_ptrstore_golden tests.test_ldinf_golden tests.test_cflerr_golden tests.test_unpacksn_golden tests.test_roundsn_golden tests.test_longshift_golden tests.test_lmul_tail_golden tests.test_xword_golden

lint:
	$(PYTHON) -m py_compile tools/tp_isa.py tools/tpasm.py tools/golden.py tools/golden_trace.py tools/golden_trace2.py tools/golden_trace_soc2_boot.py tools/serial_link.py tools/boot.py tools/golden_boot_trace.py tools/cpu_boot.py tools/c011.py scripts/rtl_sources.py scripts/verilator_cache.py scripts/control_build_cache.py scripts/move_build_cache.py scripts/run_sim.py scripts/run_rom.py scripts/run_link.py scripts/check_arithmetic_fpga.py scripts/check_fpga.py scripts/check_quartus_ram.py scripts/run_tvs1.py scripts/run_tvs2.py scripts/run_release_qualification.py scripts/run_quick_checks.py scripts/quick_profile.py scripts/quick_ci.py scripts/setup_hdl_tools.py scripts/report_actions_runtime.py scripts/setup_occam.py scripts/configure_hindsight.py scripts/vendor/prepare.py
	@set -e; if command -v verilator >/dev/null 2>&1; then \
	    verilator $(VERILATOR_LATCH_FLAGS) -Irtl/t425 --lint-only -Wno-fatal --top-module link_serial rtl/t425/links/link_serial.v; \
	    echo "verilator lint OK (link_serial)"; \
	    verilator $(VERILATOR_LATCH_FLAGS) -Irtl/t425 --lint-only -Wno-fatal --top-module c011_mode1 rtl/adapters/c011_mode1.v; \
	    echo "verilator lint OK (c011_mode1)"; \
	    verilator $(VERILATOR_LATCH_FLAGS) -Irtl/t425 --lint-only -Wno-fatal --top-module c011_mode2 rtl/adapters/c011_mode2.v; \
	    echo "verilator lint OK (c011_mode2)"; \
	    verilator $(VERILATOR_LATCH_FLAGS) -Irtl/t425 --lint-only -Wno-fatal --top-module c011_serial $(C011_RTL); \
	    echo "verilator lint OK (c011_serial)"; \
	    verilator $(VERILATOR_LATCH_FLAGS) -Irtl/t425 --lint-only -Wno-fatal --top-module c012 $(C011_RTL) rtl/adapters/c012.v; \
	    echo "verilator lint OK (c012)"; \
	    verilator $(VERILATOR_LATCH_FLAGS) -Irtl/t425 --lint-only -Wall --top-module c012_parallel rtl/adapters/c011_mode2.v rtl/adapters/c012_parallel.v; \
	    echo "verilator lint OK (c012_parallel)"; \
	    verilator $(VERILATOR_LATCH_FLAGS) -Irtl/t425 --lint-only -Wno-fatal -Wall --top-module t425_top $(CORE_RTL); \
	    echo "verilator lint OK (t425_top, -Wall)"; \
	    verilator $(VERILATOR_LATCH_FLAGS) -Irtl/t425 --lint-only -Wno-fatal -Wall --top-module cpu_boot $(CORE_RTL) tb/sim_rom.v tb/cpu_boot.v; \
	    echo "verilator lint OK (simulation ROM boot)"; \
	    verilator $(VERILATOR_LATCH_FLAGS) -Irtl/t425 --lint-only -Wno-fatal -Wall -GBOOT_FROM_ROM=0 --top-module cpu_boot $(CORE_RTL) tb/sim_rom.v tb/cpu_boot.v; \
	    echo "verilator lint OK (simulation parallel-link boot)"; \
	    verilator $(VERILATOR_LATCH_FLAGS) -Irtl/t425 --lint-only -Wno-fatal -Wall --top-module t425_hw $(CORE_RTL) rtl/t425/wrappers/t425_hw.v; \
	    echo "verilator lint OK (t425_hw, -Wall)"; \
	    verilator $(VERILATOR_LATCH_FLAGS) -Irtl/t425 --lint-only -Wno-fatal -Wall -GINCLUDE_TEST_OPS=0 --top-module t425_top $(CORE_RTL); \
	    echo "verilator lint OK (t425_top, INCLUDE_TEST_OPS=0)"; \
	    verilator $(VERILATOR_LATCH_FLAGS) -Irtl/t425 --lint-only -Wno-fatal -Wall -GINCLUDE_T800_OPS=1 -GINCLUDE_T805_FPU=1 --top-module t425_top $(CORE_RTL); \
	    echo "verilator lint OK (t425_top, T805 FPU)"; \
	    for move2d_algorithm in 0 1; do \
	    verilator $(VERILATOR_LATCH_FLAGS) -Irtl/t425 --lint-only -Wno-fatal -Wall -GINCLUDE_T800_OPS=1 -GACCURATE_INSTRUCTION_TIMING=1 -GSHIFT_ALGORITHM=1 -GNORM_ALGORITHM=1 -GBITCNT_ALGORITHM=1 -GMOVE2D_ALGORITHM=$$move2d_algorithm -GCRC_ALGORITHM=1 -GMUL_ALGORITHM=1 -GDIV_ALGORITHM=1 --top-module t425_top $(CORE_RTL); \
	    echo "verilator lint OK (t425_top, INCLUDE_T800_OPS=1, ACCURATE_INSTRUCTION_TIMING=1, SHIFT_ALGORITHM=1, NORM_ALGORITHM=1, BITCNT_ALGORITHM=1, MOVE2D_ALGORITHM=$$move2d_algorithm, CRC_ALGORITHM=1, MUL_ALGORITHM=1, DIV_ALGORITHM=1)"; \
	    done; \
	    verilator $(VERILATOR_LATCH_FLAGS) -Irtl/t425 --lint-only -Wno-fatal -Wall -GMUL_ALGORITHM=2 -GACCURATE_INSTRUCTION_TIMING=1 --top-module t425_top $(CORE_RTL); \
	    echo "verilator lint OK (t425_top, MUL_ALGORITHM=2, ACCURATE_INSTRUCTION_TIMING=1)"; \
	    verilator $(VERILATOR_LATCH_FLAGS) -Irtl/t425 --lint-only -Wno-fatal -Wall -GSELF_TICK=0 --top-module t425_top $(CORE_RTL); \
	    echo "verilator lint OK (t425_top, SELF_TICK=0)"; \
	    verilator $(VERILATOR_LATCH_FLAGS) -Irtl/t425 --lint-only -Wno-fatal -Wall --top-module soc2 $(CORE_RTL) rtl/simulation/soc2.v; \
	    echo "verilator lint OK (soc2, -Wall)"; \
	    verilator $(VERILATOR_LATCH_FLAGS) -Irtl/t425 --lint-only -Wno-fatal -Wall --top-module ispy2 $(CORE_RTL) rtl/simulation/ispy2.v; \
	    echo "verilator lint OK (ispy2, -Wall)"; \
	    verilator $(VERILATOR_LATCH_FLAGS) -Irtl/t425 --lint-only -Wno-fatal -Wall -GTOPOLOGY=3 -GNODES=3 --top-module ispy_net $(CORE_RTL) rtl/simulation/ispy_net.v; \
	    echo "verilator lint OK (ispy_net ring3, -Wall)"; \
	    verilator $(VERILATOR_LATCH_FLAGS) -Irtl/t425 --lint-only -Wall --top-module mem_t425bus rtl/t425/memory/mem_t425bus.v; \
	    echo "verilator lint OK (standalone mem_t425bus)"; \
	    verilator $(VERILATOR_LATCH_FLAGS) -Irtl/t425 --lint-only -Wall --top-module mem_t425bus -GMEMORY_CONFIG_SOURCE=1 -GMEMORY_PRESET=0 rtl/t425/memory/mem_t425bus.v; \
	    echo "verilator lint OK (mem_t425bus preset0 periodic refresh)"; \
	    verilator $(VERILATOR_LATCH_FLAGS) -Irtl/t425 --lint-only -Wall --top-module mem_t425bus -GMEMORY_CONFIG_SOURCE=1 -GMEMORY_PRESET=8 rtl/t425/memory/mem_t425bus.v; \
	    echo "verilator lint OK (mem_t425bus preset8 refresh disabled)"; \
	    verilator $(VERILATOR_LATCH_FLAGS) -Irtl/t425 --lint-only -Wall --top-module mem_t425_bridge rtl/t425/memory/mem_t425_bridge.v; \
	    echo "verilator lint OK (standalone mem_t425_bridge)"; \
	    verilator $(VERILATOR_LATCH_FLAGS) -Irtl/t425 --lint-only -Wall --top-module t425_memory $(T425_BUS_RTL) rtl/t425/memory/t425_memory.v; \
	    echo "verilator lint OK (attached t425_memory)"; \
	    verilator $(VERILATOR_LATCH_FLAGS) -Irtl/t425 --lint-only -Wall -Wno-UNUSEDSIGNAL -Wno-BLKSEQ --top-module t425_memory_top $(MEMORY_ATTACHED_RTL); \
	    echo "verilator lint OK (composed t425_memory_top; established core warning exclusions)"; \
	else \
	    echo "SKIP: Verilator lint (verilator not installed)"; \
	fi

# Minimal covering synthesis set. Every RTL module and every parameter branch
# that matters is elaborated exactly once:
#   * t425_top (default: observation/T800/FPU off, TEST_OPS on) - core and children;
#   * t425_core with observation=1, T800=1, FPU=1 - complete T805 FPU and auxiliary context;
#   * t425_top with T800=1, TEST_OPS=0, SHIFT_ALGORITHM=1, NORM_ALGORITHM=1, BITCNT_ALGORITHM=1, MOVE2D_ALGORITHM=0/1, CRC_ALGORITHM=1, MUL_ALGORITHM=1, DIV_ALGORITHM=1 - optional
#     decode branches, observation=1, accurate padding, real-time MOVE and accelerated units;
#   * t425_div DIV_ALGORITHM=2                 - four-step divider;
#   * t425_mul MUL_ALGORITHM=2                 - portable DSP pipeline;
#   * c011_serial MODE=1                        - the Mode 1 front end;
#   * t425_crc (serial)                      - retained serial CRC datapath;
#   * c012 (Mode 2)                             - the Mode 2 front end + link_serial.
# soc2/ispy2 are wire-only wrappers of the already-synthesised t425_top, so they
# are covered by `make lint` (Verilator elaborates them) and need no extra
# (double-core) synthesis pass.
synth-check:
	@command -v "$(YOSYS)" >/dev/null 2>&1 || { echo "required synthesis tool missing: $(YOSYS)" >&2; exit 1; }
	@"$(YOSYS)" -q -p "read_verilog -Irtl/t425 $(CORE_RTL); hierarchy -check -top t425_top; proc; opt; synth -top t425_top; $(YOSYS_NO_LATCHES); stat"
	@echo "yosys t425_top synth-check OK"
	@"$(YOSYS)" -q -p "read_verilog -Irtl/t425 $(CORE_RTL); chparam -set ENABLE_OBSERVATION 1 -set INCLUDE_T800_OPS 1 -set INCLUDE_T805_FPU 1 t425_core; hierarchy -check -top t425_core; synth -top t425_core; check -assert; $(YOSYS_NO_LATCHES); stat"
	@echo "yosys t425_core (T805 FPU, observation enabled) synth-check OK"
	@"$(YOSYS)" -q -p "read_verilog -Irtl/t425 $(CORE_RTL) rtl/t425/wrappers/t425_hw.v; hierarchy -check -top t425_hw; proc; opt; synth -top t425_hw; $(YOSYS_NO_LATCHES); stat"
	@echo "yosys t425_hw native memory synth-check OK"
	@"$(YOSYS)" -q -p "read_verilog -Irtl/t425 $(T425_BUS_RTL); hierarchy -check -top mem_t425bus; synth -top mem_t425bus; check; $(YOSYS_NO_LATCHES); stat"
	@echo "yosys standalone mem_t425bus default periodic refresh synth-check OK"
	@"$(YOSYS)" -q -p "read_verilog -Irtl/t425 $(T425_BUS_RTL); chparam -set MEMORY_CONFIG_SOURCE 1 -set MEMORY_PRESET 0 mem_t425bus; hierarchy -check -top mem_t425bus; synth -top mem_t425bus; check -assert; $(YOSYS_NO_LATCHES); stat"
	@echo "yosys mem_t425bus fastest preset0 periodic refresh synth-check OK"
	@"$(YOSYS)" -q -p "read_verilog -Irtl/t425 $(T425_BUS_RTL); chparam -set MEMORY_CONFIG_SOURCE 1 -set MEMORY_PRESET 8 mem_t425bus; hierarchy -check -top mem_t425bus; synth -top mem_t425bus; check -assert; $(YOSYS_NO_LATCHES); stat"
	@echo "yosys mem_t425bus preset8 early SRAM refresh-disabled synth-check OK"
	@"$(YOSYS)" -q -p "read_verilog -Irtl/t425 $(T425_BUS_RTL); chparam -set MEMORY_CONFIG_SOURCE 2 -set T1_TM 1 -set T2_TM 1 -set T3_TM 2 -set T4_TM 1 -set T5_TM 1 -set T6_TM 1 -set EARLY_WRITE 1 -set REFRESH_CLOCKIN_PERIODS 18 -set S2_DELAY_TM 0 -set S3_DELAY_TM 0 -set S4_DELAY_TM 0 mem_t425bus; hierarchy -check -top mem_t425bus; synth -top mem_t425bus; check -assert; $(YOSYS_NO_LATCHES); stat"
	@echo "yosys mem_t425bus custom18-ClockIn early zero-strobe odd-E synth-check OK"
	@"$(YOSYS)" -q -p "read_verilog -Irtl/t425 $(T425_BUS_RTL); hierarchy -check -top mem_t425_bridge; synth -top mem_t425_bridge; check; $(YOSYS_NO_LATCHES); stat"
	@echo "yosys standalone mem_t425_bridge synth-check OK"
	@"$(YOSYS)" -q -p "read_verilog -Irtl/t425 $(T425_BUS_RTL) rtl/t425/memory/t425_memory.v; hierarchy -check -top t425_memory; synth -top t425_memory; check -assert; $(YOSYS_NO_LATCHES); stat"
	@echo "yosys t425_memory PINS runtime configuration synth-check OK"
	@"$(YOSYS)" -q -p "read_verilog -Irtl/t425 $(MEMORY_ATTACHED_RTL); hierarchy -check -top t425_memory_top; synth -top t425_memory_top; check -assert; $(YOSYS_NO_LATCHES); stat"
	@echo "yosys t425_memory_top PINS composed hardware synth-check OK"
	@"$(YOSYS)" -q -p "read_verilog -Irtl/t425 $(T425_BUS_RTL) rtl/t425/memory/t425_memory.v; chparam -set MEMORY_CONFIG_SOURCE 1 -set MEMORY_PRESET 8 t425_memory; hierarchy -check -top t425_memory; synth -top t425_memory; check -assert; $(YOSYS_NO_LATCHES); stat"
	@echo "yosys t425_memory direct preset8 SRAM synth-check OK"
	@for move2d_algorithm in 0 1; do \
	"$(YOSYS)" -q -p "read_verilog -Irtl/t425 $(CORE_RTL); chparam -set ENABLE_OBSERVATION 1 -set INCLUDE_T800_OPS 1 -set INCLUDE_TEST_OPS 0 -set SHIFT_ALGORITHM 1 -set NORM_ALGORITHM 1 -set BITCNT_ALGORITHM 1 -set MOVE2D_ALGORITHM $$move2d_algorithm -set CRC_ALGORITHM 1 -set MUL_ALGORITHM 1 -set DIV_ALGORITHM 1 -set SELF_TICK 0 -set ACCURATE_INSTRUCTION_TIMING 1 t425_top; hierarchy -check -top t425_top; proc; opt; synth -top t425_top; $(YOSYS_NO_LATCHES); stat" || exit $$?; \
	echo "yosys t425_top (OBSERVATION=1, T800=1, TEST_OPS=0, SHIFT_ALGORITHM=1, NORM_ALGORITHM=1, BITCNT_ALGORITHM=1, MOVE2D_ALGORITHM=$$move2d_algorithm, CRC_ALGORITHM=1, MUL_ALGORITHM=1, DIV_ALGORITHM=1, SELF_TICK=0, ACCURATE_INSTRUCTION_TIMING=1) synth-check OK"; \
	done
	@"$(YOSYS)" -q -p "read_verilog -Irtl/t425 $(C011_RTL); chparam -set MODE 1 c011_serial; hierarchy -check -top c011_serial; proc; opt; synth -top c011_serial; $(YOSYS_NO_LATCHES); stat"
	@echo "yosys c011_serial (MODE 1) synth-check OK"
	@"$(YOSYS)" -q -p "read_verilog -Irtl/t425 $(C011_RTL) rtl/adapters/c012.v; hierarchy -check -top c012; proc; opt; synth -top c012; $(YOSYS_NO_LATCHES); stat"
	@echo "yosys c012 (MODE 2) synth-check OK"
	@"$(YOSYS)" -q -p "read_verilog rtl/adapters/c011_mode2.v rtl/adapters/c012_parallel.v; hierarchy -check -top c012_parallel; proc; opt; synth -top c012_parallel; $(YOSYS_NO_LATCHES); stat"
	@echo "yosys c012_parallel synth-check OK"
	@"$(YOSYS)" -q -p "read_verilog -Irtl/t425 rtl/t425/arithmetic/t425_crc.v; hierarchy -check -top t425_crc; proc; opt; synth -top t425_crc; $(YOSYS_NO_LATCHES); stat"
	@echo "yosys t425_crc (serial) synth-check OK"

	@"$(YOSYS)" -q -p "read_verilog -Irtl/t425 rtl/t425/arithmetic/t425_div.v; chparam -set DIV_ALGORITHM 2 t425_div; hierarchy -check -top t425_div; proc; opt; synth -top t425_div; $(YOSYS_NO_LATCHES); stat"
	@echo "yosys t425_div (DIV_ALGORITHM=2) synth-check OK"

	@"$(YOSYS)" -q -p "read_verilog -Irtl/t425 rtl/t425/arithmetic/t425_mul.v; chparam -set MUL_ALGORITHM 2 t425_mul; hierarchy -check -top t425_mul; proc; opt; synth -top t425_mul; $(YOSYS_NO_LATCHES); stat"
	@echo "yosys t425_mul (inferred DSP pipeline) synth-check OK"

# Bounded hardware gate: Xilinx BRAM mapping, before expensive ABC.
# Kept separate from the generic synthesis/regression gate.
synth-fpga:
	$(PYTHON) scripts/check_fpga.py --yosys "$(YOSYS)" $(FPGA_ARGS)

# Exercise the exported HDL package, not the Makefile's independent source list.
hdl-check:
	$(FUSESOC) --cores-root=rtl/t425 run --target=lint --setup --build --build-root=sim/build/fusesoc-lint philpem:t425:top
	$(FUSESOC) --cores-root=rtl/t425 run --target=synth --setup --build --build-root=sim/build/fusesoc-synth philpem:t425:top

# External silicon vectors are optional and never part of the default regression.
tvs1:
	@test -n "$(TVS_DIR)" || { echo "Set TVS_DIR to the unpacked external TVS directory" >&2; exit 1; }
	$(PYTHON) scripts/run_tvs1.py --tvs-dir "$(TVS_DIR)" $(TVS_ARGS)

tvs2:
	@test -n "$(TVS_DIR)" || { echo "Set TVS_DIR to the unpacked external TVS directory" >&2; exit 1; }
	$(PYTHON) scripts/run_tvs2.py --tvs-dir "$(TVS_DIR)" $(TVS_ARGS)

# Frozen stock/fast profiles with full TVS matrices and exact ISPY maps.
release-check:
	@test -n "$(TVS_DIR)" || { echo "Set TVS_DIR to the unpacked external TVS directory" >&2; exit 1; }
	$(PYTHON) scripts/run_release_qualification.py --tvs-dir "$(TVS_DIR)" $(RELEASE_ARGS)

# Merge gate: static syntax + Verilog lint + synthesis.
check: lint synth-check

# CI: the full regression suite plus synthesis.
ci: test synth-check

docs:
	python3 -m mkdocs build

docs-serve:
	python3 -m mkdocs serve

clean:
	rm -rf __pycache__ tools/__pycache__ tests/__pycache__ obj obj_dir* sim/build
