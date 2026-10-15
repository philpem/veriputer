// t425_top - core + on-chip RAM + link engine + trace/write channels.
//
// The commit-trace and write-channel ports are the harness contract shared
// with the Phase 1 stub (see PLAN.md). External memory interface lands in
// Phase 2c; the Phase 4b link engine is instantiated here so its parallel
// byte lanes are the top-level transport contract.

`default_nettype none

module t425_top #(
    parameter ENTRY_WPTR = 32'h8000_1000,
    // Product identity returned by lddevid; retain the historical default.
    parameter [31:0] DEVICE_ID = DEVICE_ID_T425_A,
    // internal Fast RAM size in 32-bit words (0 = no user RAM; all internal
    // addresses then fall through to the external stub). See PLAN.md 4.1.
    parameter integer INT_RAM_WORDS = 1024,
    // decode the undocumented register-test group (see t425_core); default on
    // to match silicon. Set 0 to omit their decode/handlers (the opcodes then
    // take the unimplemented-secondary path).
    parameter integer INCLUDE_TEST_OPS = 1,
    // decode the ACWG additional (T800) main-processor instructions (dup,
    // move2d*, crc*, bit*, wsubdb) in t425_core; default off. See t425_core.
    parameter integer INCLUDE_T800_OPS = 0,
    parameter integer INCLUDE_T805_FPU = 0,
    // SELF_TICK: 1 (default) drives the core's tick_i from the core's own
    // tmr_step_o quantum pulse (fast mode) - every existing testbench uses
    // the default and its trace is unchanged. 0 selects the external tick_i
    // input (cycle-accurate SoC; the SoC divides clk_i by the speed grade).
    parameter integer SELF_TICK = 1,
    // SYNC_TICK: passed to t425_core; set 1 when an external tick_i
    // (SELF_TICK=0) comes from another clock domain. Default 0.
    parameter integer SYNC_TICK = 0,
    // Serial algorithms preserve the documented counted execution timing.
    parameter integer SHIFT_ALGORITHM = SHIFTER_SERIAL,
    parameter integer NORM_ALGORITHM = NORMALIZER_SERIAL,
    parameter integer BITCNT_ALGORITHM = BITCOUNTER_SERIAL,
    parameter integer MOVE2D_ALGORITHM = MOVE2D_T425,
    parameter integer CRC_ALGORITHM = CRC_SERIAL,
    parameter integer MUL_ALGORITHM = MULTIPLIER_SHIFT_ADD,
    parameter integer DIV_ALGORITHM = DIVIDER_NONRESTORING,
    // MEMORY_T425 is reserved; select native ports or the explicit legacy stub.
    parameter integer MEMORY_BACKEND = MEMORY_LEGACY_STUB,
    parameter integer ACCURATE_INSTRUCTION_TIMING = 0
)(
    // Native external memory: synchronous to clk_i. A backend samples a
    // request and completes it on an edge with ready_i high; payload stays
    // stable until that edge. Reset cancels any outstanding request.
    output wire        ext_mem_req_o,
    output wire [31:0] ext_mem_addr_o,
    output wire        ext_mem_wr_o,
    output wire [3:0]  ext_mem_wbe_o,
    output wire [31:0] ext_mem_wdata_o,
    input  wire        ext_mem_ready_i,
    input  wire [31:0] ext_mem_rdata_i,
    input  wire        clk_i,
    input  wire        rst_i,   // synchronous, active-high (see header note)
    // Phase 7 timer tick: used only when SELF_TICK == 0 (see above).
    input  wire        tick_i,
    // core quantum pulse (combinational, one cycle): the four timer-clock
    // advance events (commit, per-byte move/2D step, running idle). Exposed
    // so a SoC can observe the core's quantum schedule.
    output wire        tmr_step_o,
    // Phase 7 timer clocks (raw clk0_r/clk1_r of the core), exposed for SoC
    // observation and rate checks.
    output wire [31:0] timer_hi_o,
    output wire [31:0] timer_lo_o,
    // Phase 7 service pins: Analyse (halt at the next descheduling point) and
    // ErrorIn (ORed into the Error pin only).
    input  wire        analyse_i,
    input  wire        errorin_i,
    // Phase 7c hardware event channel (t425.pdf section 6)
    input  wire        eventreq_i,
    output wire        eventack_o,
    output wire        eventwaiting_o,
    input  wire [31:0] boot_iptr_i,
    input  wire        boot_en_i,   // link-boot mode (Phase 4d)
    input  wire        memory_init_hold_i, // startup-only controller hold
    input  wire        bootfromrom_i, // BootFromROM entry select (Phase 7b)

    // memory image load (sim harness / boot aid; superseded by link boot)
    input  wire        load_en_i,
    input  wire [load_index_width(INT_RAM_WORDS, 10)-1:0] load_widx_i,
    input  wire [31:0] load_data_i,

    // instruction-commit trace
    output wire        trace_valid_o,
    output wire [31:0] trace_pc_o,
    output wire [3:0]  trace_fn_o,
    output wire [31:0] trace_op_o,
    output wire [31:0] trace_a_o,
    output wire [31:0] trace_b_o,
    output wire [31:0] trace_c_o,
    output wire [31:0] trace_wptr_o,
    // Optional FP state stream, separate from the integer commit contract.
    output wire        fp_trace_valid_o,
    output wire        fp_complete_valid_o,
    output wire [31:0] fp_complete_pc_o,
    output wire [31:0] fp_complete_op_o,
    output wire [63:0] fp_trace_fa_o,
    output wire [63:0] fp_trace_fb_o,
    output wire [63:0] fp_trace_fc_o,
    output wire [2:0]  fp_trace_double_o,
    output wire [1:0]  fp_trace_round_o,
    output wire        fp_trace_error_o,
    output wire [31:0] fp_trace_wdesc_o,

    // write channel
    output wire        wr_valid_o,
    output wire        wr_copy_word_o,
    output wire [31:0] wr_addr_o,
    output wire [31:0] wr_data_o,
    output wire [3:0]  wr_be_o,          // 4'hF = word; else one byte lane

    // Engine (boot receiver / hard-channel DMA) RAM write port, brought out
    // for the testbench's software RAM mirror only. These bytes never appear
    // on the CPU write channel, but the mirror must still track them so a
    // later CPU write's "old value" is right. Sim-observation only; no logic
    // on the synthesizable path depends on them.
    output wire        e_we_o,
    output wire [31:0] e_waddr_o,
    output wire [3:0]  e_wbe_o,
    output wire [31:0] e_wdata_o,

    output wire        error_o,
    output wire        errorpin_o,        // datasheet Error pin: ErrorFlag | ErrorIn
    output wire        halted_o,          // scheduler idle (no runnable process)
    output wire        boot_done_o,       // link count-load complete (Phase 4d)

    // parallel link lanes: 4 links x (out data/valid/ack, in data/valid/ack)
    // (flat ports by design - see PLAN.md section 2 link-model decision)
    output wire [7:0]  link0_out_d_o,
    output wire        link0_out_valid_o,
    input  wire        link0_out_ack_i,
    input  wire [7:0]  link0_in_d_i,
    input  wire        link0_in_valid_i,
    output wire        link0_in_ack_o,
    output wire [7:0]  link1_out_d_o,
    output wire        link1_out_valid_o,
    input  wire        link1_out_ack_i,
    input  wire [7:0]  link1_in_d_i,
    input  wire        link1_in_valid_i,
    output wire        link1_in_ack_o,
    output wire [7:0]  link2_out_d_o,
    output wire        link2_out_valid_o,
    input  wire        link2_out_ack_i,
    input  wire [7:0]  link2_in_d_i,
    input  wire        link2_in_valid_i,
    output wire        link2_in_ack_o,
    output wire [7:0]  link3_out_d_o,
    output wire        link3_out_valid_o,
    input  wire        link3_out_ack_i,
    input  wire [7:0]  link3_in_d_i,
    input  wire        link3_in_valid_i,
    output wire        link3_in_ack_o
);

    // Keep the exclusive end address representable above MinInt. Valid
    // configurations remove this branch during elaboration/synthesis.
    generate
        if (INT_RAM_WORDS < 0 || INT_RAM_WORDS > 536870911) begin : g_invalid_ram_size
            invalid_int_ram_words_must_be_0_to_536870911 invalid_configuration();
        end
    endgenerate


    // Preserve legacy loader widths, expanding for larger non-power-of-two RAMs.
    function integer load_index_width;
        input integer words;
        input integer minimum;
        integer remainder;
        begin
            load_index_width = minimum;
            for (remainder = words - 1; remainder >= (1 << minimum);
                 remainder = remainder >> 1)
                load_index_width = load_index_width + 1;
        end
    endfunction


    `include "t425_algorithms.vh"
    `include "t425_device_ids.vh"

    // internal Fast RAM window [0x80000000, 0x80000000 + INT_RAM_WORDS*4).
    // The CPU reaches this window through the coupled port A of mem_core
    // (F52); anything outside it goes to the external arbiter. INT_BYTES = 0
    // (no user RAM) makes every CPU access external.
    localparam [31:0] INT_BASE  = 32'h8000_0000;
    localparam [31:0] INT_BYTES = INT_RAM_WORDS * 4;

    // CPU native memory interface. The core's memif is EXTERNAL-only (F52) and
    // goes to the arbiter's CPU master; its coupled internal user-RAM port A
    // goes straight to mem_core.
    wire        cpu_mem_req, cpu_mem_wr;
    wire [31:0] cpu_mem_addr, cpu_mem_wdata;
    wire [3:0]  cpu_mem_wbe;
    wire        cpu_mem_ready;
    wire [31:0] cpu_mem_rdata;

    wire [31:0] cpu_ram_addr, cpu_ram_wdata;
    wire [3:0]  cpu_ram_be;
    wire        cpu_ram_re, cpu_ram_we, cpu_ram_fwe, cpu_ram_fre;
    wire        cpu_ram_ready;
    wire [31:0] cpu_ram_rdata;

    // dedicated instruction-fetch port (F54/S5): the core's demand StFetch and
    // prefetch reads, serviced on mem_core's second physical port (muxed with
    // the engine memif).
    wire [31:0] fetch_ram_addr;
    wire        fetch_ram_re, fetch_ram_ready;
    wire [31:0] fetch_ram_rdata;

    // engine native memory interface, decoded before the bus (F52 S1). An
    // internal user-RAM engine address goes to mem_core port B directly;
    // anything else goes to the external arbiter. mem_arb is now the
    // EXTERNAL-bus arbiter only (CPU-external master vs engine-external).
    wire        eng_mem_req, eng_mem_wr;
    wire [31:0] eng_mem_addr, eng_mem_wdata;
    wire [3:0]  eng_mem_wbe;
    wire        eng_mem_ready;
    wire [31:0] eng_mem_rdata;

    wire        eng_int_sel = ((eng_mem_addr - INT_BASE) < INT_BYTES);
    wire        eng_int_req = eng_mem_req &  eng_int_sel;
    wire        eng_ext_req = eng_mem_req & ~eng_int_sel;
    wire        eng_bram_ready;
    wire [31:0] eng_bram_rdata;
    wire        arb_eng_ready;
    wire [31:0] arb_eng_rdata;
    assign      eng_mem_ready = eng_int_sel ? eng_bram_ready : arb_eng_ready;
    assign      eng_mem_rdata = eng_int_sel ? eng_bram_rdata : arb_eng_rdata;

    // External-bus backend (arbiter -> selected memory interface). The arbiter carries only the
    // CPU-external and engine-external masters now, so its backend bus is
    // always external; the internal branches are the coupled port A / port B.
    wire        bus_req, bus_wr;
    wire [31:0] bus_addr, bus_wdata;
    wire [3:0]  bus_wbe;
    wire        ext_ready;
    wire [31:0] ext_rdata;

    // core <-> engine token/event interface
    wire        eng_cmd_valid, eng_cmd_done, eng_step;
    wire [2:0]  eng_cmd_hc, eng_cmd_op, eng_cmd_reply;
    wire [31:0] eng_cmd_pri, eng_cmd_ptr, eng_cmd_cnt;
    wire        eng_pump_active, eng_busy, eng_dma_idle;
    wire        eng_pend0_valid, eng_pend1_valid;
    wire [2:0]  eng_pend0_hc, eng_pend0_tok, eng_pend1_hc, eng_pend1_tok;

    // reserved low-page register ports (stage B1; PLAN.md 4.1)
    wire        cpu_eng_valid, cpu_eng_wr;
    wire [3:0]  cpu_eng_wbe;
    wire [2:0]  cpu_eng_hc;
    wire [31:0] cpu_eng_wdata, cpu_eng_rdata;
    wire        eng_reg_we;
    wire [31:0] eng_reg_addr, eng_reg_wdata, eng_reg_rdata;
    wire [3:0]  eng_reg_wbe;

    // testhardchan channel-stack port (undocumented test group): core ->
    // engine selection/push/pulse, engine -> core DBuffReg.
    wire [2:0]  testchan_sel;
    wire [31:0] testchan_push, testchan_dbuff;
    wire        testchan_we;

    // sim image-load decode: word indices 0..7 are the link pages (#00..#1C),
    // 8..27 the core bank (#20..#6F); 28+ is user RAM. The harness truncates
    // Loader indices are offsets from MinInt in words. Port width expands
    // for larger RAM; the default retains the legacy 10-bit interface.
    wire load_is_core = (load_widx_i >= 10'd8) && (load_widx_i <= 10'd27);

    // boot-from-link handshake: the engine releases the CPU hold when the
    // count-load completes and supplies the workspace descriptor it computed
    wire        eng_boot_done;
    wire [31:0] eng_boot_wptr;
    wire [31:0] eng_boot_iptr;
    wire [1:0]  eng_boot_link;
    // The boot process's C register is the bootstrapping link's input-channel
    // word: 0x80000000 + 4*(4 + link) = 0x80000010 + 4*link (FINDINGS F12;
    // Link0In = 0x80000010). A = B = 0.
    wire [31:0] eng_boot_c = 32'h80000010 + {28'b0, eng_boot_link, 2'b00};
    wire        core_boot_hold = boot_en_i & ~eng_boot_done;
    assign boot_done_o = eng_boot_done;

    // start (0x1FF) soft reset: the core pulses this for one cycle while it
    // re-runs its reset sequence; the engine forwards it to the boot receiver
    // so a fresh bootstrap can load after the reset.
    wire        core_start_rst;

    // Single source of truth for the boot load/entry address (FINDINGS F17):
    // in link-boot mode the receiver's MemStart parameter drives the core's
    // fetch base as well, so the engine cannot load to one address while the
    // core starts at another. The non-boot path keeps the boot_iptr_i input
    // unchanged.
    wire [31:0] core_boot_iptr = boot_en_i ? eng_boot_iptr : boot_iptr_i;

    // Phase 7 timer tick: fast mode feeds the core's own quantum pulse back
    // as tick_i; otherwise the external tick_i drives it. tmr_step_o is the
    // core's output above, so when SELF_TICK == 0 the external input is used.
    wire core_tick = (SELF_TICK != 0) ? tmr_step_o : tick_i;

    // External-bus arbiter (stage B2; PLAN.md 4.1): CPU-external wins, the
    // engine's external DMA is lower priority. After S1 the engine's internal
    // traffic bypasses this arbiter (port B); CPU-internal bypasses it too
    // (port A). The engine write observation for the testbench mirror is
    // produced centrally below, so the arbiter's own eng_w* side band is left
    // unconnected here.
    /* verilator lint_off UNUSEDSIGNAL */
    wire        arb_eng_wr;
    wire [31:0] arb_eng_waddr, arb_eng_wdata;
    wire [3:0]  arb_eng_wbe;
    /* verilator lint_on UNUSEDSIGNAL */
    mem_arb arb (
        .clk_i      (clk_i),
        .rst_i      (rst_i),
        .cpu_req_i  (cpu_mem_req),
        .cpu_addr_i (cpu_mem_addr),
        .cpu_wr_i   (cpu_mem_wr),
        .cpu_wbe_i  (cpu_mem_wbe),
        .cpu_wdata_i(cpu_mem_wdata),
        .cpu_ready_o(cpu_mem_ready),
        .cpu_rdata_o(cpu_mem_rdata),
        .eng_req_i  (eng_ext_req),
        .eng_addr_i (eng_mem_addr),
        .eng_wr_i   (eng_mem_wr),
        .eng_wbe_i  (eng_mem_wbe),
        .eng_wdata_i(eng_mem_wdata),
        .eng_ready_o(arb_eng_ready),
        .eng_rdata_o(arb_eng_rdata),
        .eng_wr_o   (arb_eng_wr),
        .eng_waddr_o(arb_eng_waddr),
        .eng_wbe_o  (arb_eng_wbe),
        .eng_wdata_o(arb_eng_wdata),
        .mem_req_o  (bus_req),
        .mem_addr_o (bus_addr),
        .mem_wr_o   (bus_wr),
        .mem_wbe_o  (bus_wbe),
        .mem_wdata_o(bus_wdata),
        .mem_ready_i(ext_ready),
        .mem_rdata_i(ext_rdata)
    );

    // Engine write observation for the testbench RAM mirror (M5): covers both
    // the internal (port B) and external paths, so a DMA write the CPU port
    // cannot see is still tracked. The engine holds its payload until ready,
    // so re-sampling across the request/ready cycles is idempotent.
    assign e_we_o     = eng_mem_req & eng_mem_wr;
    assign e_waddr_o  = eng_mem_addr;
    assign e_wbe_o    = eng_mem_wbe;
    assign e_wdata_o  = eng_mem_wdata;

    t425_core #(
        .ENTRY_WPTR (ENTRY_WPTR),
        .INCLUDE_TEST_OPS (INCLUDE_TEST_OPS),
        .INCLUDE_T800_OPS (INCLUDE_T800_OPS),
        .INCLUDE_T805_FPU (INCLUDE_T805_FPU),
        .DEVICE_ID        (DEVICE_ID),
        .SYNC_TICK  (SYNC_TICK),
        .INT_RAM_WORDS (INT_RAM_WORDS),
        .VIRTUAL_TICK (SELF_TICK),
        .SHIFT_ALGORITHM (SHIFT_ALGORITHM),
        .NORM_ALGORITHM(NORM_ALGORITHM),
        .BITCNT_ALGORITHM(BITCNT_ALGORITHM),
        .MOVE2D_ALGORITHM(MOVE2D_ALGORITHM),
        .CRC_ALGORITHM (CRC_ALGORITHM),
        .MUL_ALGORITHM (MUL_ALGORITHM),
        .DIV_ALGORITHM (DIV_ALGORITHM),
        .ACCURATE_INSTRUCTION_TIMING(ACCURATE_INSTRUCTION_TIMING)
    ) core (
        .clk_i      (clk_i),
        .rst_i      (rst_i),
        .tick_i     (core_tick),
        .tmr_step_o (tmr_step_o),
        .timer_hi_o (timer_hi_o),
        .timer_lo_o (timer_lo_o),
        .analyse_i  (analyse_i),
        .errorin_i  (errorin_i),
        .eventreq_i (eventreq_i),
        .eventack_o (eventack_o),
        .eventwaiting_o(eventwaiting_o),
        .start_rst_o(core_start_rst),
        .boot_iptr_i (core_boot_iptr),
        .boot_hold_i (core_boot_hold),
        .link_boot_i (boot_en_i),
        .boot_wptr_i (eng_boot_wptr),
        .boot_c_i    (eng_boot_c),
        .bootfromrom_i (bootfromrom_i),
        .memory_init_hold_i(memory_init_hold_i),
        .mem_req_o   (cpu_mem_req),
        .mem_addr_o  (cpu_mem_addr),
        .mem_wr_o    (cpu_mem_wr),
        .mem_wbe_o   (cpu_mem_wbe),
        .mem_wdata_o (cpu_mem_wdata),
        .mem_ready_i (cpu_mem_ready),
        .mem_rdata_i (cpu_mem_rdata),
        .cpu_ram_addr_o (cpu_ram_addr),
        .cpu_ram_re_o   (cpu_ram_re),
        .cpu_ram_we_o   (cpu_ram_we),
        .cpu_ram_fwe_o  (cpu_ram_fwe),
        .cpu_ram_fre_o  (cpu_ram_fre),
        .cpu_ram_be_o   (cpu_ram_be),
        .cpu_ram_wdata_o(cpu_ram_wdata),
        .cpu_ram_ready_i(cpu_ram_ready),
        .cpu_ram_rdata_i(cpu_ram_rdata),
        .fetch_ram_addr_o (fetch_ram_addr),
        .fetch_ram_re_o   (fetch_ram_re),
        .fetch_ram_ready_i(fetch_ram_ready),
        .fetch_ram_rdata_i(fetch_ram_rdata),
        .trace_valid_o(trace_valid_o),
        .fp_trace_valid_o(fp_trace_valid_o),
        .fp_complete_valid_o(fp_complete_valid_o),
        .fp_complete_pc_o(fp_complete_pc_o), .fp_complete_op_o(fp_complete_op_o),
        .fp_trace_fa_o(fp_trace_fa_o), .fp_trace_fb_o(fp_trace_fb_o),
        .fp_trace_fc_o(fp_trace_fc_o), .fp_trace_double_o(fp_trace_double_o),
        .fp_trace_round_o(fp_trace_round_o), .fp_trace_error_o(fp_trace_error_o),
        .fp_trace_wdesc_o(fp_trace_wdesc_o),
        .trace_pc_o (trace_pc_o),
        .trace_fn_o (trace_fn_o),
        .trace_op_o (trace_op_o),
        .trace_a_o  (trace_a_o),
        .trace_b_o  (trace_b_o),
        .trace_c_o  (trace_c_o),
        .trace_wptr_o(trace_wptr_o),
        .wr_valid_o (wr_valid_o),
        .wr_copy_word_o (wr_copy_word_o),
        .wr_addr_o  (wr_addr_o),
        .wr_data_o  (wr_data_o),
        .wr_be_o    (wr_be_o),
        .error_o    (error_o),
        .errorpin_o (errorpin_o),
        .halted_o   (halted_o),
        .eng_cmd_valid_o(eng_cmd_valid),
        .eng_cmd_hc_o   (eng_cmd_hc),
        .eng_cmd_op_o   (eng_cmd_op),
        .eng_cmd_pri_o  (eng_cmd_pri),
        .eng_cmd_ptr_o  (eng_cmd_ptr),
        .eng_cmd_cnt_o  (eng_cmd_cnt),
        .eng_cmd_done_i (eng_cmd_done),
        .eng_cmd_reply_i(eng_cmd_reply),
        .eng_step_o     (eng_step),
        .eng_pump_active_i(eng_pump_active),
        .eng_dma_idle_i(eng_dma_idle),
        .eng_busy_i     (eng_busy),
        .eng_pend0_valid_i(eng_pend0_valid),
        .eng_pend0_hc_i (eng_pend0_hc),
        .eng_pend0_tok_i(eng_pend0_tok),
        .eng_pend1_valid_i(eng_pend1_valid),
        .eng_pend1_hc_i (eng_pend1_hc),
        .eng_pend1_tok_i(eng_pend1_tok),
        .cpu_eng_valid_o(cpu_eng_valid),
        .cpu_eng_wr_o   (cpu_eng_wr),
        .cpu_eng_hc_o   (cpu_eng_hc),
        .cpu_eng_wbe_o  (cpu_eng_wbe),
        .cpu_eng_wdata_o(cpu_eng_wdata),
        .cpu_eng_rdata_i(cpu_eng_rdata),
        .eng_reg_we_i   (eng_reg_we),
        .eng_reg_addr_i (eng_reg_addr),
        .eng_reg_wbe_i  (eng_reg_wbe),
        .eng_reg_wdata_i(eng_reg_wdata),
        .eng_reg_rdata_o(eng_reg_rdata),
        .reg_load_en_i  (load_en_i && load_is_core),
        .reg_load_idx_i (load_widx_i[4:0] - 5'd8),
        .reg_load_data_i(load_data_i),
        .testchan_sel_o (testchan_sel),
        .testchan_push_o(testchan_push),
        .testchan_we_o  (testchan_we),
        .testchan_dbuff_i(testchan_dbuff)
    );

    link_engine engine (
        .clk_i      (clk_i),
        .analyse_i  (analyse_i),
        .rst_i      (rst_i),
        .cmd_valid_i(eng_cmd_valid),
        .cmd_hc_i   (eng_cmd_hc),
        .cmd_op_i   (eng_cmd_op),
        .cmd_pri_i  (eng_cmd_pri),
        .cmd_ptr_i  (eng_cmd_ptr),
        .cmd_cnt_i  (eng_cmd_cnt),
        .cmd_done_o (eng_cmd_done),
        .cmd_reply_o(eng_cmd_reply),
        // Links complete outstanding transfers independently of a halted CPU.
        // Analyse inhibits only new output reads inside the engine.
        .step_i     (eng_step || halted_o),
        .active_o   (eng_pump_active),
        .dma_idle_o (eng_dma_idle),
        .busy_o     (eng_busy),
        .boot_en_i  (boot_en_i),
        .boot_rearm_i(core_start_rst),
        .boot_done_o(eng_boot_done),
        .boot_wptr_o(eng_boot_wptr),
        .boot_iptr_o(eng_boot_iptr),
        .boot_link_o(eng_boot_link),
        .pend0_valid_o(eng_pend0_valid),
        .pend0_hc_o (eng_pend0_hc),
        .pend0_tok_o(eng_pend0_tok),
        .pend1_valid_o(eng_pend1_valid),
        .pend1_hc_o (eng_pend1_hc),
        .pend1_tok_o(eng_pend1_tok),
        .reg_valid_i (cpu_eng_valid),
        .reg_wr_i    (cpu_eng_wr),
        .reg_wbe_i   (cpu_eng_wbe),
        .reg_hc_i    (cpu_eng_hc),
        .reg_wdata_i (cpu_eng_wdata),
        .reg_rdata_o (cpu_eng_rdata),
        .core_reg_we_o   (eng_reg_we),
        .core_reg_addr_o (eng_reg_addr),
        .core_reg_wbe_o  (eng_reg_wbe),
        .core_reg_wdata_o(eng_reg_wdata),
        .core_reg_rdata_i(eng_reg_rdata),
        .cs_sel_i   (testchan_sel),
        .cs_push_i  (testchan_push),
        .cs_we_i    (testchan_we),
        .cs_dbuff_o (testchan_dbuff),
        .mem_req_o  (eng_mem_req),
        .mem_addr_o (eng_mem_addr),
        .mem_wr_o   (eng_mem_wr),
        .mem_wbe_o  (eng_mem_wbe),
        .mem_wdata_o(eng_mem_wdata),
        .mem_ready_i(eng_mem_ready),
        .mem_rdata_i(eng_mem_rdata),
        .link0_out_d_o(link0_out_d_o),
        .link0_out_valid_o(link0_out_valid_o),
        .link0_out_ack_i(link0_out_ack_i),
        .link0_in_d_i(link0_in_d_i),
        .link0_in_valid_i(link0_in_valid_i),
        .link0_in_ack_o(link0_in_ack_o),
        .link1_out_d_o(link1_out_d_o),
        .link1_out_valid_o(link1_out_valid_o),
        .link1_out_ack_i(link1_out_ack_i),
        .link1_in_d_i(link1_in_d_i),
        .link1_in_valid_i(link1_in_valid_i),
        .link1_in_ack_o(link1_in_ack_o),
        .link2_out_d_o(link2_out_d_o),
        .link2_out_valid_o(link2_out_valid_o),
        .link2_out_ack_i(link2_out_ack_i),
        .link2_in_d_i(link2_in_d_i),
        .link2_in_valid_i(link2_in_valid_i),
        .link2_in_ack_o(link2_in_ack_o),
        .link3_out_d_o(link3_out_d_o),
        .link3_out_valid_o(link3_out_valid_o),
        .link3_out_ack_i(link3_out_ack_i),
        .link3_in_d_i(link3_in_d_i),
        .link3_in_valid_i(link3_in_valid_i),
        .link3_in_ack_o(link3_in_ack_o)
    );

    // internal Fast RAM (dual-port mem_core). Port A is the coupled CPU port
    // (F52); port B is the engine's internal user-RAM path (S1), decoded from
    // the engine memif before the external arbiter.
    mem_core #(
        .INT_RAM_WORDS (INT_RAM_WORDS)
    ) bram (
        .clk_i      (clk_i),
        .rst_i      (rst_i),
        .load_en_i  (load_en_i && !load_is_core),
        .load_widx_i({{(load_index_width(INT_RAM_WORDS, 12) -
                         load_index_width(INT_RAM_WORDS, 10)){1'b0}}, load_widx_i}),
        .load_data_i(load_data_i),
        .cpu_ram_addr_i (cpu_ram_addr),
        .cpu_ram_re_i   (cpu_ram_re),
        .cpu_ram_fre_i  (cpu_ram_fre),
        .cpu_ram_we_i   (cpu_ram_we),
        .cpu_ram_fwe_i  (cpu_ram_fwe),
        .cpu_ram_be_i   (cpu_ram_be),
        .cpu_ram_wdata_i(cpu_ram_wdata),
        .cpu_ram_ready_o(cpu_ram_ready),
        .cpu_ram_rdata_o(cpu_ram_rdata),
        .eng_mem_req_i  (eng_int_req),
        .eng_mem_addr_i (eng_mem_addr),
        .eng_mem_wr_i   (eng_mem_wr),
        .eng_mem_wbe_i  (eng_mem_wbe),
        .eng_mem_wdata_i(eng_mem_wdata),
        .eng_mem_ready_o(eng_bram_ready),
        .eng_mem_rdata_o(eng_bram_rdata),
        .fetch_addr_i   (fetch_ram_addr),
        .fetch_re_i     (fetch_ram_re),
        .fetch_ready_o  (fetch_ram_ready),
        .fetch_rdata_o  (fetch_ram_rdata)
    );

    generate
        if (MEMORY_BACKEND == MEMORY_NATIVE) begin : gen_native_memory
            reg pending;
            reg [31:0] addr;
            reg wr;
            reg [3:0] wbe;
            reg [31:0] wdata;

            // Capture together with the arbiter's grant. Do not pass ready
            // through in the ungranted request cycle: response ownership is
            // valid only after this capture. The completing edge clears both
            // pending and the arbiter grant, preventing replay of a still-high
            // master's request on the completion edge.
            always @(posedge clk_i) begin
                if (rst_i) begin
                    pending <= 1'b0;
                    addr <= 32'b0;
                    wr <= 1'b0;
                    wbe <= 4'b0;
                    wdata <= 32'b0;
                end else if (pending) begin
                    if (ext_mem_ready_i) pending <= 1'b0;
                end else if (bus_req) begin
                    pending <= 1'b1;
                    addr <= bus_addr;
                    wr <= bus_wr;
                    wbe <= bus_wbe;
                    wdata <= bus_wdata;
                end
            end

            assign ext_mem_req_o = pending & ~rst_i;
            assign ext_mem_addr_o = addr;
            assign ext_mem_wr_o = wr;
            assign ext_mem_wbe_o = wbe;
            assign ext_mem_wdata_o = wdata;
            assign ext_ready = ext_mem_req_o & ext_mem_ready_i;
            assign ext_rdata = ext_mem_rdata_i;
        end else begin : gen_non_native_memory
            assign ext_mem_req_o = 1'b0;
            assign ext_mem_addr_o = 32'b0;
            assign ext_mem_wr_o = 1'b0;
            assign ext_mem_wbe_o = 4'b0;
            assign ext_mem_wdata_o = 32'b0;
            if (MEMORY_BACKEND == MEMORY_LEGACY_STUB) begin : gen_legacy_stub
                // Preserve historical harness behaviour only when explicitly
                // selected. This acknowledges writes and returns zero reads.
                mem_ext ext (
                    .clk_i      (clk_i),
                    .rst_i      (rst_i),
                    .mem_req_i  (bus_req),
                    .mem_wr_i   (bus_wr),
                    .mem_addr_i (bus_addr),
                    .mem_wbe_i  (bus_wbe),
                    .mem_wdata_i(bus_wdata),
                    .mem_ready_o(ext_ready),
                    .mem_rdata_o(ext_rdata)
                );
            end else begin : gen_invalid_backend
                // The authentic T425 controller is reserved, not implemented.
                // Fail closed rather than silently substituting zero memory.
                assign ext_ready = 1'b0;
                assign ext_rdata = 32'b0;
                initial begin
                    $error("MEMORY_BACKEND must select MEMORY_NATIVE or MEMORY_LEGACY_STUB");
                    $finish;
                end
            end
        end
    endgenerate

endmodule

`default_nettype wire
