PYTHON ?= python3
YOSYS  ?= $(shell command -v yosys 2>/dev/null)

.PHONY: test lint sim-stub synth-check docs docs-serve clean

test: lint
	PYTHONPATH=tools $(PYTHON) -m unittest discover -s tests -v

lint:
	$(PYTHON) -m py_compile tools/tp_isa.py tools/tpasm.py tools/golden.py tools/golden_trace.py tools/golden_trace2.py tools/golden_trace_soc2_boot.py tools/serial_link.py tools/boot.py tools/golden_boot_trace.py tools/c011.py
	@if command -v verilator >/dev/null 2>&1; then \
	    verilator --lint-only -Wno-fatal --top-module link_serial rtl/t425/link_serial.v \
	        && echo "verilator lint OK (link_serial)"; \
	    verilator --lint-only -Wno-fatal --top-module c011_mode1 rtl/t425/c011_mode1.v \
	        && echo "verilator lint OK (c011_mode1)"; \
	    verilator --lint-only -Wno-fatal --top-module c011_mode2 rtl/t425/c011_mode2.v \
	        && echo "verilator lint OK (c011_mode2)"; \
	    verilator --lint-only -Wno-fatal --top-module c011_serial rtl/t425/link_serial.v rtl/t425/c011_mode1.v rtl/t425/c011_mode2.v rtl/t425/c011_serial.v \
	        && echo "verilator lint OK (c011_serial)"; \
	    verilator --lint-only -Wno-fatal --top-module c012 rtl/t425/link_serial.v rtl/t425/c011_mode1.v rtl/t425/c011_mode2.v rtl/t425/c011_serial.v rtl/t425/c012.v \
	        && echo "verilator lint OK (c012)"; \
	    verilator --lint-only -Wno-fatal -Wall --top-module t425_top \
	        rtl/t425/t425_div.v rtl/t425/t425_mul.v rtl/t425/core_regs.v rtl/t425/mem_arb.v rtl/t425/mem_bram.v rtl/t425/mem_ext.v rtl/t425/link_boot.v rtl/t425/link_port.v rtl/t425/link_engine.v rtl/t425/link_serial.v rtl/t425/t425_core.v rtl/t425/t425_top.v \
	        && echo "verilator lint OK (t425_top, -Wall)"; \
	    verilator --lint-only -Wno-fatal -Wall -GINCLUDE_TEST_OPS=0 --top-module t425_top \
	        rtl/t425/t425_div.v rtl/t425/t425_mul.v rtl/t425/core_regs.v rtl/t425/mem_arb.v rtl/t425/mem_bram.v rtl/t425/mem_ext.v rtl/t425/link_boot.v rtl/t425/link_port.v rtl/t425/link_engine.v rtl/t425/link_serial.v rtl/t425/t425_core.v rtl/t425/t425_top.v \
	        && echo "verilator lint OK (t425_top, INCLUDE_TEST_OPS=0)"; \
	    verilator --lint-only -Wno-fatal -Wall -GINCLUDE_T800_OPS=1 --top-module t425_top \
	        rtl/t425/t425_div.v rtl/t425/t425_mul.v rtl/t425/core_regs.v rtl/t425/mem_arb.v rtl/t425/mem_bram.v rtl/t425/mem_ext.v rtl/t425/link_boot.v rtl/t425/link_port.v rtl/t425/link_engine.v rtl/t425/link_serial.v rtl/t425/t425_core.v rtl/t425/t425_top.v \
	        && echo "verilator lint OK (t425_top, INCLUDE_T800_OPS=1)"; \
	    verilator --lint-only -Wno-fatal -Wall --top-module soc2 \
	        rtl/t425/t425_div.v rtl/t425/t425_mul.v rtl/t425/core_regs.v rtl/t425/mem_arb.v rtl/t425/mem_bram.v rtl/t425/mem_ext.v rtl/t425/link_boot.v rtl/t425/link_port.v rtl/t425/link_engine.v rtl/t425/link_serial.v rtl/t425/t425_core.v rtl/t425/t425_top.v rtl/t425/soc2.v \
	        && echo "verilator lint OK (soc2, -Wall)"; \
	    verilator --lint-only -Wno-fatal -Wall --top-module ispy2 \
	        rtl/t425/t425_div.v rtl/t425/t425_mul.v rtl/t425/core_regs.v rtl/t425/mem_arb.v rtl/t425/mem_bram.v rtl/t425/mem_ext.v rtl/t425/link_boot.v rtl/t425/link_port.v rtl/t425/link_engine.v rtl/t425/link_serial.v rtl/t425/t425_core.v rtl/t425/t425_top.v rtl/t425/ispy2.v \
	        && echo "verilator lint OK (ispy2, -Wall)"; \
	fi

synth-check:
ifndef YOSYS
	@echo "yosys not installed - skipping (see PLAN.md checklist)"
else
	@yosys -q -p "read_verilog rtl/t425/t425_div.v rtl/t425/t425_mul.v rtl/t425/core_regs.v rtl/t425/mem_arb.v rtl/t425/mem_bram.v rtl/t425/mem_ext.v rtl/t425/link_boot.v rtl/t425/link_port.v rtl/t425/link_engine.v rtl/t425/link_serial.v rtl/t425/t425_core.v rtl/t425/t425_top.v; hierarchy -check -top t425_top; proc; opt; synth -top t425_top; stat"
	@echo "yosys synth-check OK"
	@yosys -q -p "read_verilog rtl/t425/t425_div.v rtl/t425/t425_mul.v rtl/t425/core_regs.v rtl/t425/mem_arb.v rtl/t425/mem_bram.v rtl/t425/mem_ext.v rtl/t425/link_boot.v rtl/t425/link_port.v rtl/t425/link_engine.v rtl/t425/link_serial.v rtl/t425/t425_core.v rtl/t425/t425_top.v; chparam -set INCLUDE_TEST_OPS 0 t425_top; hierarchy -check -top t425_top; proc; opt; synth -top t425_top; stat"
	@echo "yosys t425_top (INCLUDE_TEST_OPS=0) synth-check OK"
	@yosys -q -p "read_verilog rtl/t425/t425_div.v rtl/t425/t425_mul.v rtl/t425/core_regs.v rtl/t425/mem_arb.v rtl/t425/mem_bram.v rtl/t425/mem_ext.v rtl/t425/link_boot.v rtl/t425/link_port.v rtl/t425/link_engine.v rtl/t425/link_serial.v rtl/t425/t425_core.v rtl/t425/t425_top.v; chparam -set INCLUDE_T800_OPS 1 t425_top; hierarchy -check -top t425_top; proc; opt; synth -top t425_top; stat"
	@echo "yosys t425_top (INCLUDE_T800_OPS=1) synth-check OK"
	@yosys -q -p "read_verilog rtl/t425/t425_div.v rtl/t425/t425_mul.v rtl/t425/core_regs.v rtl/t425/mem_arb.v rtl/t425/mem_bram.v rtl/t425/mem_ext.v rtl/t425/link_boot.v rtl/t425/link_port.v rtl/t425/link_engine.v rtl/t425/link_serial.v rtl/t425/t425_core.v rtl/t425/t425_top.v rtl/t425/soc2.v; hierarchy -check -top soc2; proc; opt; synth -top soc2; stat"
	@echo "yosys soc2 synth-check OK"
	@yosys -q -p "read_verilog rtl/t425/t425_div.v rtl/t425/t425_mul.v rtl/t425/core_regs.v rtl/t425/mem_arb.v rtl/t425/mem_bram.v rtl/t425/mem_ext.v rtl/t425/link_boot.v rtl/t425/link_port.v rtl/t425/link_engine.v rtl/t425/link_serial.v rtl/t425/t425_core.v rtl/t425/t425_top.v rtl/t425/ispy2.v; hierarchy -check -top ispy2; proc; opt; synth -top ispy2; stat"
	@echo "yosys ispy2 synth-check OK"
	@yosys -q -p "read_verilog rtl/t425/link_serial.v; hierarchy -check -top link_serial; proc; opt; synth -top link_serial; stat"
	@echo "yosys link_serial synth-check OK"
	@yosys -q -p "read_verilog rtl/t425/link_serial.v rtl/t425/c011_mode1.v rtl/t425/c011_mode2.v rtl/t425/c011_serial.v; hierarchy -check -top c011_serial; proc; opt; synth -top c011_serial; stat"
	@echo "yosys c011_serial (MODE 2) synth-check OK"
	@yosys -q -p "read_verilog rtl/t425/link_serial.v rtl/t425/c011_mode1.v rtl/t425/c011_mode2.v rtl/t425/c011_serial.v; chparam -set MODE 1 c011_serial; hierarchy -check -top c011_serial; proc; opt; synth -top c011_serial; stat"
	@echo "yosys c011_serial (MODE 1) synth-check OK"
	@yosys -q -p "read_verilog rtl/t425/link_serial.v rtl/t425/c011_mode1.v rtl/t425/c011_mode2.v rtl/t425/c011_serial.v rtl/t425/c012.v; hierarchy -check -top c012; proc; opt; synth -top c012; stat"
	@echo "yosys c012 synth-check OK"
endif

sim-stub:
	PYTHONPATH=tools $(PYTHON) scripts/run_sim.py --top tb_stub \
	    --expect tests/expected_stub.jsonl --mem-expect tests/expected_stub_mem.json

docs:
	python3 -m mkdocs build

docs-serve:
	python3 -m mkdocs serve

clean:
	rm -rf __pycache__ tools/__pycache__ tests/__pycache__ obj_dir sim/build
