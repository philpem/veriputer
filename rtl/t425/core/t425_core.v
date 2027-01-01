// t425_core - T425 integer core: boot/fetch/decode/execute of the full
// direct (primary) instruction set with the pfix/nfix prefix machinery,
// the secondary (opr) instruction set, and the two-priority process
// scheduler. Runs with the 4KB on-chip RAM (t425_top wires it up).
//
// Semantics follow the T414 high-level microcode (docs/external/t414b.occ):
//   - instruction stream is byte-granular: byte = {function[7:4], operand[3:0]}
//   - Oreg := Oreg | operand; pfix: Oreg <<= 4; nfix: Oreg = ~((Oreg<<4)|0xF)
//   - Oreg cleared after every non-prefix instruction (main loop, line 2207)
//   - ldl/stl/ldlp index Wptr+4*op; ldnl/stnl index A+4*op; j/cj/call take
//     byte offsets from the next instruction address
//   - call pushes C,B,A,ret at Wptr-4..-16, Wptr -= 16, A := return address
//   - Wptr lives inside the workspace descriptor (bit 0 = priority); every
//     mutation goes through the descriptor, matching UpdateWdescReg
//   - startp/endp/runp/stopp/stoperr/lend/ldpri implement the microcode
//     scheduler; a pending switch (GotoSNP) is serviced before the next
//     fetch/decode and is invisible in the commit trace
//
// The commit-trace and write-channel interfaces are the harness contract
// (see docs/architecture.md); cycle counts are our own (instruction-accurate, not
// cycle-exact).
//
// STATE MACHINE OVERVIEW
// ----------------------
//   reset --> StFetch --(word from RAM)--> StDecode
//   StDecode: consume byte at ibyte
//     pfix/nfix --> stay in StDecode (or StFetch on word boundary)
//     all others -> latch exe_fn/exe_op, then:
//       j, cj(taken) --> StFetch   (target = next insn addr + operand)
//       call         --> StCallw (4 pushes) --> StFetch
//       ldl/ldnl/lb/ret/endp/lend --> StRead (1+ RAM reads) --> next
//       stl/stnl/sb  --> write cycle(s) (StWrite or same-cycle)
//       startp       --> StStartp2 (Run dispatch)
//       runp         --> StSaveW/StActR (preempt) or enqueue in-decode
//       div/rem/ldiv --> StDiv (iterative divider)
//       move         --> StMove (one byte per cycle)
//       GotoSNP set  --> StSnp (StartNextProcess) --> StSnpD/Deq/Rst/RstN
//                        --> StActR (activate) --> StFetch
//       scheduler idle --> StHalt (halted_o; no trace record)
//       unimplemented/off-RAM --> StError (fatal halt, error output high)
//   Every StDecode->exec edge advances ibyte; when ibyte wraps past 3 the
//   next fetch reads the following word.
//
// COMMIT-PATH INVARIANT (each path that ends an instruction MUST):
//   1. clear oreg
//   2. pulse retire_valid_r with POST-execution values (pc = insn_pc,
//      which holds the instruction's first byte address)
//   3. set insn_first (so the next decode re-latches insn_pc)
//   4. advance ibyte, or set fetch_addr/fetch_ibyte and restart StFetch
// The trace-diff regression (make test) enforces all four; Phase 2a
// debugging found one bug of each species. See docs/maintenance.md.

`default_nettype none

module t425_core #(
    // lddevid product identity (t425.pdf table 11.3: the IMS T425 is
    // allocated identity numbers 0..9 inclusive). Parameterised so a variant
    // or a different product revision can override it at elaboration.
    parameter [31:0] DEVICE_ID = DEVICE_ID_T425_A,
    // INCLUDE_TEST_OPS: decode the undocumented register-test group
    // (testlds/lde/ldd #23..#25, teststs/ste/std #26..#28, testhardchan #2D)
    // documented in Guy Harriman's Transputer Instruction Set Appendix. These
    // exist on all transputers and are enabled by default so behaviour matches
    // silicon; set to 0 to omit their decode/handlers (area). When omitted the
    // opcodes fall through to the ordinary unimplemented-secondary path
    // (StError), never a silent mis-execute. testpranal (0x2A) is documented
    // and stays unconditional.
    parameter integer INCLUDE_TEST_OPS = 1,
    // INCLUDE_T800_OPS: decode the ACWG "additional instructions on IMS T800"
    // (D.5.1/F.4: dup, move2dinit/all/nonzero/zero, crcword/crcbyte,
    // bitcnt/bitrevword/bitrevnbits, wsubdb). Present on the T425 too, but
    // gated off by default (user decision): set to 1 to enable. When 0 the
    // opcodes fall through to the ordinary unimplemented-secondary path
    // (StError), never a silent mis-execute.
    parameter integer INCLUDE_T800_OPS = 0,
    // Select T805 instruction availability and hardware-FP controls. Numerical
    // operations are added in later bring-up stages; unsupported FP opcodes
    // take StError. The default retains the complete T425 software-FP group.
    parameter integer INCLUDE_T805_FPU = 0,
    parameter integer FPU_USE_DSP = 1,
    // Stock serial algorithms are zero; accelerated implementations are opt-in.
    parameter integer SHIFT_ALGORITHM = SHIFTER_SERIAL,
    parameter integer NORM_ALGORITHM = NORMALIZER_SERIAL,
    parameter integer BITCNT_ALGORITHM = BITCOUNTER_SERIAL,
    // FAST omits MOVE2D timing padding even in accurate instruction mode.
    parameter integer MOVE2D_ALGORITHM = MOVE2D_T425,
    parameter integer CRC_ALGORITHM = CRC_SERIAL,
    parameter integer MUL_ALGORITHM = MULTIPLIER_SHIFT_ADD,
    parameter integer DIV_ALGORITHM = DIVIDER_NONRESTORING,
    // Opt-in timing coverage is an explicit whitelist, not whole-ISA timing.
    parameter integer ACCURATE_INSTRUCTION_TIMING = 0,
    // SYNC_TICK: synchronise the external tick_i into clk_i before it drives
    // the timer clocks. Set to 1 when tick_i comes from a *different* clock
    // domain (a separate 1us source). Leave 0 when tick_i is same-domain -
    // the fast mode (tick_i = tmr_step_o) and a SoC whose tick is divided from
    // clk_i both belong here, and synchronising them would add latency.
    parameter integer SYNC_TICK = 0,
    // Virtual execution uses byte-copy checkpoints, drains transport to
    // quiescence and keeps timer walks atomic. Real-time policy enables
    // aligned copies, bounded transport bursts and resumable timer walks.
    parameter integer VIRTUAL_TICK = 1,
    // Simulation observers opt in; production defaults omit trace metadata.
    parameter integer ENABLE_OBSERVATION = 0,
    // Internal RAM depth in words, including the reserved low-page span.
    // Zero routes all user-memory addresses to the external interface.
    parameter integer INT_RAM_WORDS = 1024
)(
    input  wire        clk_i,
    input  wire        rst_i,   // synchronous, active-high (see header note)
    // Phase 7 real-time timer tick. In the default "fast" mode the corpus
    // ties tick_i to this core's own quantum pulse tmr_step_o (t425_top
    // SELF_TICK); in cycle-accurate mode an external 1us tick drives it.
    // tmr_step_o is the core's combinational quantum report (one cycle),
    // asserted on exactly the four timer-clock advance events: an
    // instruction commit, each per-byte block-move / 2D-move step, and each
    // process-running idle iteration. The timer clocks advance only on the
    // cycles where tick_i is high.
    input  wire        tick_i,
    output wire        tmr_step_o,
    // Phase 7 timer clocks, exposed for SoC observation and rate checks: the
    // hi-priority clock (one tick per quantum) and the lo-priority clock (one
    // tick per 64th quantum, TN51 1:64). These are the clk0_r/clk1_r regs.
    output wire [31:0] timer_hi_o,
    output wire [31:0] timer_lo_o,
    // Phase 7 service pins (t425.pdf 3.8/3.9). analyse_i halts the processor
    // at the next descheduling point and preserves Error/HaltOnError/
    // EnableJ0Break across reset; errorin_i is ORed into the datasheet Error
    // pin only and never changes processor state.
    input  wire        analyse_i,
    input  wire        errorin_i,
    // Phase 7c hardware event channel (t425.pdf section 6): EventReq is the
    // external request input; EventAck and EventWaiting are the handshake
    // outputs. An `in` on hc 8 (#80000020) parks and raises EventWaiting;
    // EventReq high wakes the parked process (EventAck high, EventWaiting
    // low). EventAck is low at reset and follows EventReq low.
    input  wire        eventreq_i,
    // Boot-from-link: while boot_hold_i is high the core polls in StStart.
    // On release (the engine signals count-load completion), adopt its
    // boot_wptr_i workspace descriptor and begin executing at MemStart,
    // low priority.
    input  wire        boot_hold_i,
    // Startup-only memory configuration hold, independent of link W/C release.
    // Assert from reset through controller initialization; do not reassert
    // after execution starts. Engine reserved-register accesses remain live.
    input  wire        memory_init_hold_i,
    input  wire [31:0] boot_wptr_i,
    // boot-from-link register convention (FINDINGS F12): C is the
    // bootstrapping link's input-channel word (0x80000010 + 4*link), latched
    // with the workspace descriptor when the engine releases the hold.
    input  wire [31:0] boot_c_i,
    // BootFromROM (t425.pdf 3.5): sampled once, before the first instruction.
    // High: execution starts at byte 0x7FFFFFFE, in the upper half of the
    // aligned fetch word at 0x7FFFFFFC; the workspace is MemStart, low
    // priority. Low selects the link bootstrap lifecycle. Execute-in-place
    // ROM and configuration scan are the memory controller's job (Phase 8);
    // the core only selects the
    // entry address and workspace.
    input  wire        bootfromrom_i,

    // native memory interface (stage A; docs/architecture.md): single outstanding,
    // no cancel. mem_addr_o/mem_wr_o/mem_wbe_o/mem_wdata_o are held stable
    // while mem_req_o is high; mem_rdata_i is valid in the cycle mem_ready_i
    // is high. The extra memory cycles are invisible in the commit trace
    // (exactly like the multi-cycle divider/multiplier). See the "memory
    // sequencer" block below for how every access site waits for ready.
    output wire        mem_req_o,
    output wire [31:0] mem_addr_o,
    output wire        mem_wr_o,
    output wire [3:0]  mem_wbe_o,
    output wire [31:0] mem_wdata_o,
    input  wire        mem_ready_i,
    input  wire [31:0] mem_rdata_i,

    // coupled internal user-RAM port (F52; docs/architecture.md).
    // After the extraction the memif above is EXTERNAL-only; every access in
    // the internal user-RAM window [MEM_START, +INT_RAM_WORDS*4-0x70) uses this
    // port. cpu_ram_we_o is the routed (sequencer) write, which expects
    // cpu_ram_ready_i the following cycle; cpu_ram_fwe_o is the fast direct
    // stl/stnl write, fired in decode and fire-and-forget (no ready).
    // cpu_ram_fre_o is the fast direct ldl/ldnl read (S3), likewise fired in
    // decode; it latches cpu_ram_rdata_i for the following StRead cycle and,
    // being fire-and-forget, leaves port A free the next cycle. A routed read
    // (cpu_ram_re_o) is answered with cpu_ram_rdata_i/cpu_ram_ready_i the next
    // cycle.
    output wire [31:0] cpu_ram_addr_o,
    output wire        cpu_ram_re_o,
    output wire        cpu_ram_fre_o,
    output wire        cpu_ram_we_o,
    output wire        cpu_ram_fwe_o,
    output wire [3:0]  cpu_ram_be_o,
    output wire [31:0] cpu_ram_wdata_o,
    input  wire        cpu_ram_ready_i,
    input  wire [31:0] cpu_ram_rdata_i,

    // dedicated instruction-fetch port (F54; docs/architecture.md
    // S5). The demand StFetch read and the M1-M3 prefetch read use this coupled
    // port instead of port A, so a foreground CPU data access (fast ldl/stl,
    // routed reads/writes) never contends with an instruction fetch. It shares
    // the internal RAM's second physical port with the engine memif; the core
    // is frozen during engine activity, so the two never collide in practice.
    // Shape mirrors the routed cpu_ram read: strobe in T, ready/rdata in T+1.
    output wire [31:0] fetch_ram_addr_o,
    output wire        fetch_ram_re_o,
    input  wire        fetch_ram_ready_i,
    input  wire [31:0] fetch_ram_rdata_i,

    // instruction-commit trace (one pulse per committed instruction)
    output wire        trace_valid_o,
    output reg  [31:0] trace_pc_o,
    output wire [3:0]  trace_fn_o,
    output wire [31:0] trace_op_o,
    output reg  [31:0] trace_a_o,
    output reg  [31:0] trace_b_o,
    output reg  [31:0] trace_c_o,
    output reg  [31:0] trace_wptr_o,
    // Separate post-commit FP state observation; integer JSONL is unchanged.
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

    // write channel (one pulse per write; harness collects; wr_be lanes:
    // 4'hF = word, else a single byte lane - the record granularity follows)
    output reg         wr_valid_o,
    // A physical word write represents four ordered MOVE byte trace writes.
    output reg         wr_copy_word_o,
    output reg  [31:0] wr_addr_o,
    output reg  [31:0] wr_data_o,
    output wire [3:0]  wr_be_o,

    output wire        error_o,               // fatal halt (unimplemented op / bad address)
    output wire        errorpin_o,            // datasheet Error pin: ErrorFlag | ErrorIn
    output wire        halted_o,              // scheduler idle: no runnable process
    // Phase 7c event-channel handshake outputs (t425.pdf section 6)
    output wire        eventack_o,            // EventReq acknowledged (high)
    output wire        eventwaiting_o,        // a process is parked on the event

    // start (0x1FF) soft-reset strobe (Phase 7f): one-cycle pulse while the
    // core re-runs its reset sequence. t425_top routes it to the link engine's
    // boot re-arm so the link-boot receiver waits for a fresh bootstrap.
    output wire        start_rst_o,

    // link engine token interface (Phase 4b; engine lives in t425_top).
    // The strobe and payload are combinational so the engine (registered
    // reply) is answered within the same cycle the core presents it, and the
    // reply is read by the following state.
    output wire        eng_cmd_valid_o,
    output wire [2:0]  eng_cmd_hc_o,
    output wire [2:0]  eng_cmd_op_o,
    output wire [31:0] eng_cmd_pri_o,
    output wire [31:0] eng_cmd_ptr_o,
    output wire [31:0] eng_cmd_cnt_o,
    /* verilator lint_off UNUSEDSIGNAL */
    input  wire        eng_cmd_done_i,
    /* verilator lint_on UNUSEDSIGNAL */
    input  wire [2:0]  eng_cmd_reply_i,
    output reg         eng_step_o,
    input  wire        eng_pump_active_i,
    input  wire        eng_dma_idle_i,
    input  wire        eng_busy_i,
    input  wire        eng_pend0_valid_i,
    input  wire [2:0]  eng_pend0_hc_i,
    input  wire [2:0]  eng_pend0_tok_i,
    input  wire        eng_pend1_valid_i,
    input  wire [2:0]  eng_pend1_hc_i,
    input  wire [2:0]  eng_pend1_tok_i,

    // ------------------------------------------------------------------
    // testhardchan channel-stack port (undocumented test group;
    // INCLUDE_TEST_OPS). The eight hard channels' Count/Ptr/DBuff registers
    // live in the link engine; the CPU reads the selected channel's DBuff
    // (returned on testchan_dbuff_i) and pulses testchan_we_o to push
    // testchan_push_o into CountReg, shifting Ptr->DBuff and Count->Ptr
    // (Harriman Appendix, "#2D"). Combinational read, synchronous write,
    // like the CPU->engine register port; only valid while no link is active.
    output wire [2:0]  testchan_sel_o,   // selected hard channel 0..7
    output wire [31:0] testchan_push_o,  // BReg value to push
    output wire        testchan_we_o,    // pulse: shift the selected stack
    input  wire [31:0] testchan_dbuff_i,

    // ------------------------------------------------------------------
    // reserved low-page register ports (stage B1; docs/architecture.md). The link
    // channel words (#00..#1C) live in the engine, the Event + scheduler
    // words (#20..#6F) live in the core bank below. Both are single-cycle,
    // no ready handshake, and are decoded before memif so a low-page
    // address never asserts mem_req_o.
    //
    // CPU -> engine: the FSM's hard-channel/engine-event handling reads and
    // writes the eight link words through this port.
    output wire        cpu_eng_valid_o,
    output wire        cpu_eng_wr_o,
    output wire [2:0]  cpu_eng_hc_o,
    output wire [3:0]  cpu_eng_wbe_o,
    output wire [31:0] cpu_eng_wdata_o,
    input  wire [31:0] cpu_eng_rdata_i,
    // Read-only link-bank completion view; original request pins stay live.
    output wire [2:0]  cpu_eng_completion_hc_o,
    input  wire [31:0] cpu_eng_completion_rdata_i,
    // engine -> core: the engine's boot peek/poke of #20..#6F reaches the
    // core bank through this port.
    input  wire        eng_reg_we_i,
    input  wire [31:0] eng_reg_addr_i,
    input  wire [3:0]  eng_reg_wbe_i,
    input  wire [31:0] eng_reg_wdata_i,
    output wire [31:0] eng_reg_rdata_o
);

    wire link_boot_mode = !bootfromrom_i;

    // Keep the exclusive end address representable above MinInt. Valid
    // configurations remove this branch during elaboration/synthesis.
    generate
        if (INT_RAM_WORDS < 0 || INT_RAM_WORDS > 536870911) begin : g_invalid_ram_size
            invalid_int_ram_words_must_be_0_to_536870911 invalid_configuration();
        end
        if ((INCLUDE_T805_FPU != 0) && (INCLUDE_T800_OPS == 0)) begin : g_invalid_fpu_options
            t805_fpu_requires_include_t800_ops invalid_configuration();
        end
    endgenerate

    `include "t425_algorithms.vh"
    `include "t425_device_ids.vh"

    // Compile-time policy choices retain the public VIRTUAL_TICK interface.
    // Keep their different purposes visible at each consuming path.
    localparam TRANSPORT_BOUNDED = (VIRTUAL_TICK == 0);
    localparam COPY_WORDS_ENABLED = (VIRTUAL_TICK == 0);
    localparam TIMER_WALK_INTERRUPTIBLE = (VIRTUAL_TICK == 0);


    // Architectural retirement drives clocks, Analyse and deferred scheduler
    // completion. Public trace ports observe the same registers without an
    // additional pipeline stage. Metadata remains stable while retirement is
    // deferred; clearing valid must not discard the committed opcode.
    reg retire_valid_r;
    reg retire_deschedules_r;
    reg [3:0] retire_fn_r;
    reg [31:0] retire_op_r;
    assign trace_valid_o = (ENABLE_OBSERVATION != 0) ? (retire_valid_r) : 1'd0;
    assign trace_fn_o = (ENABLE_OBSERVATION != 0) ? (retire_fn_r) : 4'd0;
    assign trace_op_o = (ENABLE_OBSERVATION != 0) ? (retire_op_r) : 32'd0;

    // ------------------------------------------------------------------
    // states
    // FSM states (LowRISC enum-value naming; the register is a plain reg)
    localparam [7:0] StFetch   = 8'd0,   // capture instruction word
                     StDecode  = 8'd1,   // consume one byte: prefix or exec
                     StWrite   = 8'd2,   // stl/stnl/sb write cycle
                     StCallw   = 8'd3,   // call: 4 write cycles
                     StRead    = 8'd4,   // ldl/ldnl/lb/ret/endp/lend read
                     StError   = 8'd5,   // fatal halt
                     StDiv     = 8'd6,   // div/rem/ldiv: wait for the divider
                     StMove    = 8'd7,   // move: one byte per cycle
                     // scheduler (Phase 3b): StartNextProcess family
                     StSnp     = 8'd8,   // SNP decision (clears GotoSNP)
                     StSnpD    = 8'd9,   // SNP dequeue: install descriptor
                     StSnpDeq  = 8'd10,  // SNP dequeue: read next front
                     StSnpRst  = 8'd11,  // SNP restore: read saved Wdesc
                     StSnpRstN = 8'd12,  // SNP restore: slots 1..5
                     StActR    = 8'd13,  // activate: read new process Iptr
                     StSaveW   = 8'd14,  // SaveRegisters: 6 write cycles
                     StStartp2 = 8'd15,  // startp cycle 2: Run dispatch
                     StHalt    = 8'd16,  // idle: scheduler has no work
                     StMul     = 8'd17,  // mul/prod/lmul: wait for multiplier
                     // timers (Phase 3c): idle loop + HandleTimerRequest
                     StIdle    = 8'd18,  // idle tick + fire loop
                     StFireA   = 8'd19,  // fire: read TPtr[queue]
                     StFireB   = 8'd20,  // fire: read front, arm TLink read
                     StFireC   = 8'd21,  // fire: write TLink := TimeSet
                     StFireD   = 8'd22,  // fire: write TPtr := second
                     StFireE   = 8'd23,  // fire: read second.Time -> TNext
                     StFireG   = 8'd24,  // fire: read front.Pointer.s
                     StFireH   = 8'd25,  // fire: write Ready + Run dispatch
                     StFireQ   = 8'd26,  // fire: enqueue (running machine)
                     // insert (tin / taltwt): resumable real-clock queue walk
                     StInsA    = 8'd27,  // write State.s := Waiting
                     StInsB    = 8'd28,  // write Time.s := time
                     StInsT    = 8'd29,  // walk: test node at rd_addr
                     StInsC    = 8'd30,  // walk: test node Time
                     StInsD    = 8'd31,  // final: previous := Wptr
                     StInsE    = 8'd32,  // final: Wptr.TLink := subsequent
                     StInsF    = 8'd33,  // final: Wptr.Iptr.s := Iptr
                     StInsG    = 8'd34,  // final: read new head
                     StInsH    = 8'd35,  // final: TNext/TEnabled + commit
                     // altwt: write NoneSelected, read State.s, maybe Wait
                     StAltwt2  = 8'd36,
                     StAltwt3  = 8'd37,
                     StAltwt4  = 8'd38,
                     // talt: two writes (TLink, State.s)
                     StTalt2   = 8'd39,
                     StTalt3   = 8'd40,
                     // taltwt: fire / wait / insert dispatch
                     StTaltwt2  = 8'd41,  // read State.s
                     StTaltwtR  = 8'd42,  // ready: write Time.s := clock
                     StTaltwt3  = 8'd43,  // read TLink
                     StTaltwtW1 = 8'd44,  // not set: Wait write 1
                     StTaltwtW2 = 8'd45,  // not set: Wait write 2
                     StTaltwt4  = 8'd46,  // set: read Time.s (deadline)
                     StTaltwt5  = 8'd47,  // set+late: write State.s := Ready
                     StTaltwt6  = 8'd48,  // set+late: write Time.s := clock
                     // remaining timer/ALT ops
                     StAltend2 = 8'd49,  // altend: read the jump offset
                     StDiss2   = 8'd50,  // diss: read the selection word
                     StDist2   = 8'd51,  // dist: read TLink
                     StDist3   = 8'd52,  // dist: read Time.s
                     StDist4   = 8'd53,  // dist: read the selection word
                     StEnbt2   = 8'd54,  // enbt: read TLink
                     StEnbt3   = 8'd55,  // enbt: write TLink := TimeSet
                     StEnbt4   = 8'd56,  // enbt: write Time.s := B
                     StEnbt5   = 8'd57,  // enbt: read Time.s
                     StEnbt6   = 8'd58,  // enbt: write Time.s := B
                     // channels (Phase 4a): t414b.occ Input/Output
                     StChanW   = 8'd59,  // channel word in hand: park or go
                     StIo2     = 8'd60,  // second arrival: peer Pointer.s read
                     StPark    = 8'd61,  // SaveRegsPendingSoftIO (3 writes)
                     StChCopy  = 8'd62,  // rendezvous block move
                     StChRun   = 8'd63,  // Run(peer) dispatch + commit
                     StEnbc2   = 8'd64,  // enbc: word in hand
                     StDisc2   = 8'd65,  // disc: word in hand
                     StDisc3   = 8'd66,  // disc: IsThisSelectedProcess
                     StRst2    = 8'd67,  // resetch: clear + old word to A
                     // hard channels / link engine (Phase 4b)
                     StEngPump = 8'd68,  // boundary: pump the transport
                     StEngH0   = 8'd69,  // engine event: ack + read word
                     StEngH1   = 8'd70,  // engine event: word content dispatch
                     StEngH2   = 8'd71,  // ReadyRequest: read guard status
                     StEngRun  = 8'd72,  // engine event: Run() (no trace)
                     StEngDone = 8'd73,  // engine event: return to boundary/idle
                     StIdlePump= 8'd74,  // idle: pump the transport
                     StHardA   = 8'd75,  // hard park: channel word := Wdesc
                     StHardB   = 8'd76,  // hard park: Iptr.s + PerformIO + go
                     StEnbcH0  = 8'd77,  // hard enbc: StatusEnquiry
                     StEnbcH1  = 8'd78,  // hard enbc: reply dispatch + commit
                     StDiscH0  = 8'd79,  // hard disc: clear word + StatusEnquiry
                     StDiscH1  = 8'd80,  // hard disc: reply dispatch
                     StRstH0   = 8'd81,  // hard resetch: clear + ResetRequest
                     StRstH1   = 8'd82,  // hard resetch: AckReset + commit
                     // Phase 6: saveh/savel (two queue-register writes)
                     StSaveQ1  = 8'd83,  // write mem[A]   := FPtr[pri]
                     StSaveQ2  = 8'd84,  // write mem[A+4] := BPtr[pri], pop, commit
                     // Phase 6: break / j0-break context swap above MemStart
                     StBreak0  = 8'd85,  // read saved WPtr (MemStart + 8*pri)
                     StBreak1  = 8'd86,  // read saved IPtr
                     StBreak2  = 8'd87,  // write current Wptr
                     StBreak3  = 8'd88,  // write current Iptr, adopt context, commit
                     // Phase 6: dist on a queued timer guard (Delete walk,
                     // t414b.occ DeleteFirstStep/MiddleStep/FinalStep)
                     StDistD1  = 8'd89,  // del: walk - test node at prev
                     StDistD2  = 8'd90,  // del: read Wptr.TLink (successor)
                     StDistD3  = 8'd91,  // del: unlink, read new head
                     StDistD4  = 8'd92,  // del: read head Time.s
                     StDistD5  = 8'd93,  // del: commit (B := head, C := successor)
                     // Phase 6: testhardchan channel-stack access (3 cycles per
                     // the appendix). The commit reads A's channel DBuff and
                     // pushes B into CountReg (see the FSM below).
                     StThc0    = 8'd94,  // testhardchan: select channel
                     StThc1    = 8'd95,  // testhardchan: stack access cycle 2
                     StThc2    = 8'd96,  // testhardchan: push + commit
                     // Phase 6: 2D block move (ACWG D.5.1/F.4; INCLUDE_T800_OPS)
                     StM2Di0   = 8'd97,  // move2dinit: write base+0 := A (rows)
                     StM2Di1   = 8'd98,  // move2dinit: write base+4 := B (dstr)
                     StM2Di2   = 8'd99,  // move2dinit: write base+8 := C (sstr), commit
                     StM2dL0   = 8'd100, // move2d*: read base+0 -> rows
                     StM2dL1   = 8'd101, // move2d*: read base+4 -> dstr
                     StM2dL2   = 8'd102, // move2d*: read base+8 -> sstr, setup
                     StM2dCopy = 8'd103, // 2D byte loop
                     StM2dDone = 8'd104, // 2D commit (no-op or completion)
                     StM2dRes0 = 8'd105, // resume: re-read dstr (base+4)
                     StM2dRes1 = 8'd106, // resume: re-read sstr (base+8) -> copy
                     // timeslicing (Phase 6): a low-priority process that has
                     // run two slice periods is requeued at the next j/lend
                     // (github:pahihu/t4 D_check). Three states preserve the
                     // write order Iptr.s, enqueue link, then the trace pulse.
                     StTsIptr  = 8'd107, // save resume Iptr, clear SliceCount
                     StTsEnq   = 8'd108, // append Wptr to the low queue
                     StTsCommit= 8'd109, // commit the trace + GotoSNP
                     // START commits before its one-cycle soft-reset pulse.
                     // External link Reset also holds this state while high;
                     // reset_boot_pending_r transfers I/W on release, before
                     // any instruction body can execute.
                     StStart   = 8'd110,
                     StShift   = 8'd111, // serial shift/normalize/bit-count completion
                     StCrc     = 8'd112, // CRC: serial feedback + commit
                     StMovePre = 8'd113,
                     StMoveRd  = 8'd114,
                     StMoveWr  = 8'd115,
                     StMovePost= 8'd116,
                     StCallFast = 8'd117, // internal CALL stack stores, one per edge
                     StLendCount =8'd118, // fast LEND count write
                     StLendIndex =8'd119, // fast LEND index read
                     StLendWrite =8'd121, // fast LEND index write
                     StLendDone = 8'd122, // LEND timing and commit
                     StTimerYield = 8'd123, // completed unsuccessful timer test
                     StTimerRestore = 8'd124, // recover suspended instruction
                     StSchedResumePad = 8'd126, // suspended-operation checkpoint
                     StSchedIdlePad = 8'd125, // terminal scheduler entry timing
                     StControlPad = 8'd127, // branch timing includes target refill
                     StFpuExec = 8'd128, // blocking FP numerical completion
                     StPad     = 8'd120; // deferred architectural timing commit

    // architectural registers
    // Wptr and Priority are views of the workspace descriptor (bit 0 =
    // priority); all Wptr mutations go through the descriptor, matching
    // UpdateWdescReg in the microcode.
    reg [31:0] areg, breg, creg, oreg;
    reg [31:0] wdesc;
    wire [31:0] wptr = wdesc & 32'hFFFFFFFE;
    wire        pri  = wdesc[0];
    // 2D block-move workspace base for the current priority (pri==1 = low)
    wire [31:0] m2d_base = pri ? M2D_WS_LOW : M2D_WS_HIGH;

    // scheduler queue registers (fronts/backs; NOT_PROCESS = empty) and the
    // status register (bit 31 = error flag, bit 7 = halt-on-error,
    // bit 1 = GotoSNP request)
    localparam [31:0] NOT_PROCESS = 32'h80000000;
    localparam [31:0] SAVE_BASE   = 32'h8000002C;
    // First instruction byte, not the containing fetch word (t425.pdf 3.5).
    // Bytes 0x7FFFFFFE/0x7FFFFFFF hold the backward jump into external ROM.
    localparam [31:0] ROM_ENTRY    = 32'h7FFFFFFE;
    // 2D block-move parameter words in the reserved low page (ACWG 9.5.1;
    // offsets chosen to clear the scheduler save slots, see golden.py):
    // +0 length(rows), +4 dest stride, +8 source stride. LOW priority uses
    // the first block, HIGH the second.
    localparam [31:0] M2D_WS_LOW  = 32'h80000058;
    localparam [31:0] M2D_WS_HIGH = 32'h80000064;
    reg [31:0] fptr0, bptr0, fptr1, bptr1;
    reg [31:0] status_reg;
    // T805 FP_Error is separate from CPU Error (ACWG G.4, p157). Reset
    // deliberately does not assign it: ACWG 9.2, p73 leaves the FPU
    // uninitialised. Software must clear it before first use; warm reset and
    // START retain it. The disabled gate removes this state and its decode.
    reg        fp_error_r;
    // RN=0, RZ=1, RP=2, RM=3. Reset leaves FPU state untouched (ACWG9.2).
    reg [1:0]  fp_round_r;
    reg        fp_mem_second_r;
    reg [31:0] fp_mem_low_r;
    reg [31:0] fp_mem_addr_r;
    reg        boot_hold_r;  // previous boot_hold_i (falling-edge detect)

    // debugger / breakpoint support (Phase 6; tn61, t425.pdf 3.8/11.20)
    localparam [31:0] MEM_START = 32'h80000070;
    // top of the internal user-RAM window served by the coupled port A (F52).
    // The low page [#80000000,#80000070) is registers, not RAM; the user
    // window is [MEM_START, INT_END). With INT_RAM_WORDS=1024 this is
    // [#80000070,#80001000).
    localparam [31:0] INT_END = MEM_START + (INT_RAM_WORDS * 4) - 32'h70;
    reg        j0break_r;    // EnableJ0Break flag (reset clears it)
    reg        tint_en0_r;   // hi-priority timer interrupt enabled
    reg        tint_en1_r;   // lo-priority timer interrupt enabled
    reg [31:0] brk_base;     // break context word address (MemStart + 8*pri)
    // Phase 7: latched "was analysed" (analyse_i high at reset) for testpranal.
    reg        analysed_r;
    // Table 3.3 snapshots belong to the halted process, not reset's boot PC.
    reg [31:0] analyse_iptr_r;
    reg [31:0] analyse_wdesc_r;
    wire analyse_rom_wait = analysed_r && analyse_i && bootfromrom_i;
    // Phase 7: set when the Error flag rises 0->1 while HaltOnError is set;
    // StFetch then halts the machine (t425.pdf 3.9).
    reg        error_halt_r;
    // Phase 7: set when a descheduling instruction is decoded while analyse_i
    // is high; StFetch halts at the next fetch boundary (t425.pdf 3.8).
    reg        analyse_halt_r;
    reg [31:0] brk_w, brk_i; // saved context latched during the swap

    // scheduler temporaries
    reg [3:0]  save_cnt;     // SaveRegisters / RestoreRegisters slot index
    reg        deq_level;    // queue level being dequeued
    reg        act_fast_r;   // final SaveW edge issued the internal Iptr read
    reg        act_from_op;  // StActR: trace the preempting startp/runp
    reg        endp_phase;   // endp: 0 = read count, 1 = read record Iptr
    reg        lend_phase;   // lend: 0 = read count, 1 = read record Iptr
    reg [31:0] save_desc;    // StSaveW: the newcomer descriptor to install
    reg        save_fire;    // StSaveW: fire save writes the interrupted pc

    // timer machinery (Phase 3c)
    // TPtr heads live in RAM at TIMER_BASE + 4*priority. Sentinels reuse
    // the State.s values (Enabling.p == TimeSet.p etc.).
    localparam [31:0] TIMER_BASE    = 32'h80000024; // TPtr[0] @ ..24
    localparam [31:0] TIME_SET      = 32'h80000001; // == Enabling.p
    localparam [31:0] TIME_NOT_SET  = 32'h80000002; // == Waiting.p
    localparam [31:0] WAITING_P     = 32'h80000002;
    localparam [31:0] READY_P       = 32'h80000003;
    localparam [31:0] ENABLING_P    = 32'h80000001;
    localparam [31:0] NONE_SELECTED = 32'hFFFFFFFF;
    // hard channels / link engine (Phase 4b): the eight link channel words
    // live at PORT_BASE + 4*hc; the token encodings mirror golden.py
    localparam [31:0] PORT_BASE     = 32'h80000000;
    // hardware event channel (Phase 7c; t425.pdf section 6): hc 8, the word
    // at PORT_BASE + 4*8 = #80000020 in the core register bank.
    localparam [3:0]  EVENT_CHAN    = 4'd8;
    localparam [31:0] EVENT_WORD    = 32'h80000020;
    localparam [2:0]  ENG_OP_PERFORM   = 3'd1,
                      ENG_OP_ENABLE    = 3'd2,
                      ENG_OP_STATUS    = 3'd3,
                      ENG_OP_RESET     = 3'd4,
                      ENG_OP_ACK_RUN   = 3'd5,
                      ENG_OP_ACK_READY = 3'd6;
    /* verilator lint_off UNUSEDPARAM */
    localparam [2:0]  ENG_EVT_RUN   = 3'd1,
                      ENG_EVT_READY = 3'd2,
                      ENG_EVT_FALSE = 3'd3,
                      ENG_EVT_ACKRST= 3'd4;
    /* verilator lint_on UNUSEDPARAM */
    reg [31:0] clk0_r, clk1_r;      // hi clock: 1 tick/quantum; lo: 1/64
    reg [5:0]  phase_r;             // lo-tick phase divider (rolls every 64)
    // timeslicing (github:pahihu/t4 update_time): slice_ticks_r counts to
    // 1024 hi-clocks (16 units of 64us); slice_count_r saturates at 2 and is
    // cleared when a timeslice fires (StTsIptr).
    reg [9:0]  slice_ticks_r;
    reg [1:0]  slice_count_r;
    // StTsIptr latches the committed record for StTsCommit (writes precede
    // the trace pulse); ts_lend selects the resume Iptr source.
    reg [31:0] ts_pc, ts_op, ts_a, ts_b, ts_c, ts_wptr;
    reg [3:0]  ts_fn;
    reg        ts_lend;
    reg [31:0] tnext0_r, tnext1_r;  // earliest pending deadline (+1)
    reg        ten0_r, ten1_r;      // timer queue has pending entries
    reg        tm_q, fire_idle;     // firing queue id; fire came from StIdle
    reg [31:0] tm_front, tm_second; // HandleTimerRequest temporaries
    reg [31:0] ins_time;            // insert: deadline being queued
    reg [31:0] ins_prev_addr;       // insert: address of the previous link
    reg [31:0] ins_subsequent;      // insert: node after the insert point
    reg [31:0] ins_head;            // insert: new queue head descriptor
    reg [31:0] del_prev;            // dist delete: address of the link to Wptr
    reg [31:0] del_sub;             // dist delete: Wptr's successor node
    reg [31:0] del_head;            // dist delete: new queue head descriptor

    // A timer step may be interrupted only after an unsuccessful test.
    // Architectural progress lives in A/B/C and Status (t414b.occ 667-769).
    // One private low-context bank protects trace metadata from high tin.
    reg timer_live_r, timer_saved_r;
    reg [31:0] timer_pc_r, timer_op_r;
    reg [31:0] timer_wdesc_r;
    reg [3:0] timer_fn_r;

    // fetch state
    reg [31:0] ireg;                    // current instruction word
    reg [31:0] ibase;                   // word-aligned address of ireg
    reg [1:0]  ibyte;                   // next byte index within ireg
    reg [31:0] fetch_addr;              // word address for next fetch
    reg [1:0]  fetch_ibyte;             // byte offset for next fetch
    reg        insn_first;              // next byte starts a new instruction
    reg [31:0] insn_pc;                 // first byte address of current insn
    // Slot 1 restored the public successor Iptr into the fetch cursor. A
    // high handler may edit it; private timer metadata must not override it.
    wire [31:0] timer_restore_iptr = fetch_addr | {30'b0, fetch_ibyte};
    wire [31:0] timer_restore_byte = timer_restore_iptr - 32'd1;

    // fetch-ahead buffer (pipelined-core design note, milestone M1). A
    // one-entry, *unconditional* prefetch of the sequential next word
    // (ibase + 4) hides the 2-cycle block-RAM instruction fetch behind
    // decode. It is speculative: it never gates body_en, never arms a write
    // and never emits a trace record, so the commit trace is untouched. It is
    // invalidated on any CPU store, on any link-engine activity (which can
    // DMA-write RAM), and whenever the core fetches a fresh word (control
    // transfer or fallback) or halts.
    reg        pf_valid;                // buffer holds a valid successor word
    reg [31:0] pf_word;                 // the buffered word
    reg [31:0] pf_addr;                 // its word-aligned address
    // M3: branch-target prefetch. A taken direct control transfer (j, taken
    // cj, gcall) issues a background read of the TARGET word through the same
    // mem_pf machinery; the StFetch that follows adopts it on its ready cycle,
    // hiding the 2-cycle target fetch. br_pf marks that wait (it is asserted
    // on the issue cycle and default-cleared each cycle). If the prefetch
    // cannot be issued (bus busy, low-page target) or is not ready, StFetch
    // fetches normally - correctness never depends on the prefetch.
    reg        br_pf;                   // a branch-target prefetch is in flight

    // decode/exec latches
    reg [3:0]  exe_fn;
    reg [31:0] exe_op;                  // full accumulated operand
    reg [31:0] exe_next;                // next-instruction address (for j/cj/call)
    reg [31:0] rd_addr;
    reg [1:0]  call_idx;
    reg        call_pf_eligible_r;      // accepted fast CALL has a safe RAM target
    reg [3:0]  wr_be_r;                 // lane mask for the current write

    // logical write payload, armed by the FSM body and latched by the memory
    // sequencer; internal now that the memif outputs are driven separately.
    // wr_be_o (the trace byte-enable) still follows wr_be_r directly.
    reg        ram_wr_o;
    reg [31:0] ram_waddr_o;
    reg [31:0] ram_wdata_o;

    // move (0x4A): copy A bytes from B to C, one byte per cycle
    reg [31:0] mv_src, mv_dst, mv_len;
    // T425C silicon compatibility: MOVE destroys B/C by whole-word progress
    // to their final source/destination words. A remains the original count.
    // These tails are outside the instruction's defined result contract;
    // keep them separate from the byte cursors used for copying/preemption.
    wire [31:0] mv_tail_b = (!areg[31] && (areg != 32'h0)) ?
        breg + ((areg - 32'd1 + {30'h0, breg[1:0]}) & 32'hFFFFFFFC) : breg;
    wire [31:0] mv_tail_c = (!areg[31] && (areg != 32'h0)) ?
        creg + ((areg - 32'd1 + {30'h0, creg[1:0]}) & 32'hFFFFFFFC) : creg;
    reg [1:0]  mv_pad;
    reg        mv_resume;                // block move resumed after preemption
    reg [31:0] ereg_r;                   // Ereg: descriptor Run() at move end
    reg [31:0] dreg_r;                   // Dreg: microcode datapath register
                                         // (only testldd/teststd access it)

    // 2D block move (move2d*; ACWG D.5.1/F.4; INCLUDE_T800_OPS). Cursor +
    // geometry; m2d_resume suppresses the second trace record after a
    // preemption resume (analogous to mv_resume). m2d_variant (0=all,
    // 1=nonzero, 2=zero) is latched at decode; m2d_rst_r remembers a 2D
    // restore so StSnpRstN loads the 2D cursor layout.
    reg [31:0] m2d_src, m2d_dst, m2d_rows, m2d_col;
    reg [31:0] m2d_width, m2d_sstr, m2d_dstr;
    reg        m2d_resume;
    reg [1:0]  m2d_variant;
    reg        m2d_rst_r;
    // Coupled MOVE states also serve aligned internal 2D rows. Keep the
    // journalled 2D cursor separate so scheduler saves retain their layout.
    reg        m2d_word_active;
    reg        m2d_row_word_ok_r;
    reg [4:0]  m2d_row_pad;
    reg        m2d_first_row;

    // channels (Phase 4a): rendezvous state shared across the FSM chain
    reg [31:0] ch_desc;                 // parked peer's Wdesc
    reg        ch_isout;                // 1 = out-path semantics
    reg        ch_run_after;            // park, then Run(peer)
    reg [1:0]  ch_cnt;                  // StPark write-cycle index

    // hard channels / link engine (Phase 4b): the token hand-off and engine
    // event dispatch share these latches
    reg [2:0]  hard_hc;                 // selected hard channel number (0..7)
    reg [31:0] hard_chan_addr;          // its channel-word address
    reg [2:0]  testchan_sel_r;          // testhardchan: selected hard channel
    reg [31:0] testchan_push_r;         // testhardchan: BReg value to push
    reg [2:0]  eng_tok;                 // event being handled (Run/ReadyRequest)
    reg [2:0]  eng_hc;                  // its hard channel
    reg [31:0] eng_proc;                // the channel word's content
    reg [31:0] rst_old;                 // resetch: old channel word
    // Phase 7c hardware event channel: hard_is_event marks the hard-park /
    // engine-event path as the event channel (no PerformIO, no engine ack,
    // run/clear the event word); eng_is_event marks an event wake.
    reg        hard_is_event;
    reg        eng_is_event;
    reg        event_ack_r;             // EventAck output
    reg        event_waiting_r;         // EventWaiting output
    reg        event_arm_r;             // EventReq "seen low then high" latch
    // ALT enable is distinct from the externally visible input-wait pin.
    reg        event_enabled_r;
    reg        event_notified_r;
    wire       event_ready = event_arm_r && eventreq_i;
    wire       event_pending = event_ready &&
                    (event_waiting_r || (event_enabled_r && !event_notified_r));
    reg        event_pri_r;             // priority of the parked event process

    // combinational CPU->engine token strobe/payload: exactly one state
    // presents a token, consumed at that state's clock edge
    // A selected port may defer a CPU token behind accepted DMA or an
    // input byte. Keep one command outstanding and use its reply only after
    // completion; the next state may then issue StatusEnquiry's Enable.
    reg        ecmd_wait_r;
    // Real clocks fairly alternate bounded transport passes with one CPU
    // instruction/checkpoint. Virtual clocks retain drain-to-quiescence.
    reg [2:0] pump_count_r;
    reg pump_credit_r;
    wire pump_required = eng_pump_active_i &&
        (!TRANSPORT_BOUNDED || !pump_credit_r);
    // Account for the pulse consumed on this edge before arming another.
    wire [3:0] pump_count_eff = {1'b0, pump_count_r} + {3'b0, eng_step_o};
    wire hi_service_due =
        (ten0_r && tint_en0_r && deadline_reached_tick(clk0_r, tnext0_r, tick_s)) ||
        (eng_pend0_valid_i && eng_pend0_tok_i != ENG_EVT_FALSE) ||
        (event_pending && !event_pri_r);
    wire pump_budget_left = !TRANSPORT_BOUNDED ||
        ((pump_count_eff < 4'd4) && !hi_service_due);
    // eng_step_o is registered: its previous pulse may start a new beat on
    // this edge. Do not yield until that pulse and the full DMA pass retire.
    wire pump_yield = TRANSPORT_BOUNDED && !pump_budget_left &&
        eng_dma_idle_i && !eng_step_o;
    wire       ecmd_can_step = !ecmd_wait_r || eng_cmd_done_i;
    reg        ecmd_valid;
    reg [2:0]  ecmd_hc, ecmd_op;
    reg [31:0] ecmd_ptr, ecmd_cnt;
    always @* begin
        ecmd_valid = 1'b0;
        ecmd_hc    = 3'd0;
        ecmd_op    = 3'd0;
        ecmd_ptr   = 32'h0;
        ecmd_cnt   = 32'h0;
        case (state)
            StHardB: begin
                // event park: no PerformIO hand-off to the engine
                if (!hard_is_event) begin
                    ecmd_valid = 1'b1;
                    ecmd_hc    = hard_hc;
                    ecmd_op    = ENG_OP_PERFORM;
                    ecmd_ptr   = creg;
                    ecmd_cnt   = areg;
                end
            end
            StEnbcH0: begin
                ecmd_valid = !hard_is_event;
                ecmd_hc    = hard_hc;
                ecmd_op    = ENG_OP_STATUS;
            end
            StEnbcH1: begin
                // ReadyRequest: no Enable; otherwise arm the guard
                if (!hard_is_event && eng_cmd_reply_i != ENG_EVT_READY) begin
                    ecmd_valid = 1'b1;
                    ecmd_hc    = hard_hc;
                    ecmd_op    = ENG_OP_ENABLE;
                end
            end
            StDiscH0: begin
                ecmd_valid = !hard_is_event;
                ecmd_hc    = hard_hc;
                ecmd_op    = ENG_OP_STATUS;
            end
            StRstH0: begin
                ecmd_valid = 1'b1;
                ecmd_hc    = hard_hc;
                ecmd_op    = ENG_OP_RESET;
            end
            StEngH0: begin
                // event wake: no engine ack (the request came from EventReq)
                if (!eng_is_event) begin
                    ecmd_valid = 1'b1;
                    ecmd_hc    = eng_hc;
                    ecmd_op    = (eng_tok == ENG_EVT_RUN) ?
                                 ENG_OP_ACK_RUN : ENG_OP_ACK_READY;
                end
            end
            default: ;
        endcase
    end
    // The memory sequencer can hold a command state for several clocks.
    // Submit its token only on the edge that advances that state.
    assign eng_cmd_valid_o = ecmd_valid && body_en;
    assign eng_cmd_hc_o    = ecmd_hc;
    assign eng_cmd_op_o    = ecmd_op;
    assign eng_cmd_pri_o   = {31'b0, wdesc[0]};
    assign eng_cmd_ptr_o   = ecmd_ptr;
    assign eng_cmd_cnt_o   = ecmd_cnt;

    // testhardchan channel-stack port (undocumented test group; gated). The
    // selected channel and push value are latched at decode; the shift pulse
    // is combinational on the final FSM cycle so the engine and the CPU's A
    // capture see the same (pre-shift) values on one clock edge.
    assign testchan_sel_o  = testchan_sel_r;
    assign testchan_push_o = testchan_push_r;
    assign testchan_we_o   = (state == StThc2) && (INCLUDE_TEST_OPS != 0);

    // divider (div/rem/ldiv): t425_div instance, inputs latched at decode
    reg        div_start_r;
    reg        div_sign_b, div_sign_q;  // result sign fixups for div/rem
    wire       div_done;
    /* verilator lint_off UNUSEDSIGNAL */
    wire [63:0] div_q;                  // upper bits zero for div/rem
    /* verilator lint_on UNUSEDSIGNAL */
    wire [31:0] div_r;
    reg [63:0] div_dd_r;
    reg [31:0] div_dv_r;
    reg        div_err_r;               // latched error rule (see StDiv)

    // Original operands retained for signed high-word and FMUL correction.
    reg [31:0] mul_a_r, mul_b_r;
    wire [63:0] mul_product;
    wire        mul_done;
    // lmul is unsigned; signed mul needs a corrected high product word.
    wire [31:0] mul_signed_hi = mul_product[63:32] -
        (mul_a_r[31] ? mul_b_r : 32'h0) -
        (mul_b_r[31] ? mul_a_r : 32'h0);

    // ACWG 5.3.6: signed Q1.31 product, nearest with ties to even.
    // Correct t414b.occ's TwoToThe31/30 shifts to 31/30. The signed
    // product's low 31 bits are the nonnegative residue below floor(P/2^31),
    // including negative P; bit 31 is the retained result's parity.
    wire fmul_round = mul_product[30] &&
                      ((|mul_product[29:0]) || mul_product[31]);
    wire [31:0] fmul_floor = {mul_signed_hi[30:0], mul_product[31]};
    wire [31:0] fmul_result = fmul_floor +
                             {31'b0, fmul_round};
    wire fmul_overflow = (mul_a_r == 32'h80000000) &&
                         (mul_b_r == 32'h80000000);

    // Compatibility value for DIV's architecturally undefined C: the
    // non-restoring divider tail before final remainder correction. Silicon
    // subtracts |divisor| from the unsigned remainder for an even quotient.
    wire [31:0] div_tail = div_r - (div_q[0] ? 32'h0 : div_dv_r);

    reg [7:0]  state;

    // start (0x1FF) soft reset: a one-cycle pulse that ORs into the main
    // reset condition, so the reset block re-runs without clearing RAM or the
    // low-page register banks. It self-clears inside the reset block.
    reg        start_rst_r;
    // An external reset takes priority even when START's pulse is pending.
    wire       soft_reset_active = !rst_i && start_rst_r;
    // START's bootstrap handoff retains the caller's next Iptr and Wdesc
    // independently of the Analyse/reset service snapshot (appendix §6).
    reg [31:0] start_iptr_r, start_wdesc_r;
    // Reset initializes these control latches; no power-on context-valid
    // marker is needed. Architectural Iptr/Wdesc themselves are unspecified
    // at power-on and are retained while Reset repeats START's first word.
    reg reset_boot_pending_r, boot_entry_pending_r;
    reg halt_snapshot_valid_r;

    // memory sequencer (stage A; docs/architecture.md): exactly one bus transfer is
    // outstanding at a time across the whole FSM. rd_act/wr_act are
    // combinational (see below); when either is set the FSM is frozen
    // (body_en = 0) while the transfer runs, then the body executes with
    // body_rdata. A read always precedes a write so a same-address read sees
    // the pre-write value, exactly matching the old combinational read plus
    // delayed write.
    reg        mem_busy;      // a transfer is in flight / being serviced
    reg        mem_gap;       // one idle cycle between a read and its write
    reg        mem_wr_pend;   // this step also needs the latched write
    reg        mem_rdone;     // the read has been captured this step
    reg [31:0] mem_wr_addr;   // latched write address
    reg [3:0]  mem_wr_be;     // latched write byte-enable
    reg [31:0] mem_wr_data;   // latched write data
    reg [31:0] mem_xaddr;     // address of the in-flight transfer
    reg        mem_xwr;       // the in-flight transfer is a write
    reg [3:0]  mem_xwbe;
    reg [31:0] mem_xwdata;
    reg [31:0] mem_rdata_r;   // captured read data (consumed by the body)
    reg        mem_pf;        // the in-flight transfer is a background prefetch
    // F54/S5: the in-flight transfer is an instruction fetch (a demand StFetch
    // read or a prefetch), which is serviced on the dedicated fetch port rather
    // than port A. mem_pf is the strict subset that is speculative.
    reg        mem_xpf;

    // S3/F52 fast direct load. A register-relative ldl/ldnl issues its read on
    // the coupled port A in StDecode (cpu_ram_fre_o) and commits in the single
    // StRead cycle; fast_ld_r is high for exactly that StRead cycle. The fast
    // StRead presents no rd_act and no sequencer transfer, so the body runs and
    // reads cpu_ram_rdata_i directly (see body_rdata / fast_ld_wait).
    reg        fast_ld_r;
    reg [2:0]  lend_pad_r;
    reg        lend_continue_r;
    reg [1:0] control_pad_r;
    reg [2:0] break_pad_r; // TN61 priority/J0 overhead, accurate mode only
    // S4/F52: the fast load's boundary prefetch is issued on its StRead cycle
    // (the port-A read was fire-and-forget, so the port is free). seq_pf_wait
    // marks the following StFetch as waiting for that sequential prefetch, so
    // it adopts the word instead of issuing a fresh two-cycle fetch (the same
    // role br_pf plays for a branch-target prefetch).
    reg        seq_pf_wait;

    // captured read data for the FSM body: the bus data on the read-
    // completion cycle, else the register captured earlier (read+write step).
    // Defined here (before mv_byte) because the body's byte-move and
    // altend-target wires also consume it. On the fast-load commit cycle the
    // value comes straight from the coupled port (a fire-and-forget read has
    // no sequencer transfer, so rdata_xfer would select the wrong source).
    wire        fast_ld_wait = (state == StRead) && fast_ld_r;
    // Fetch keeps its original live-request view, including unusual private
    // boot-control combinations. Architectural consumers below use the owned
    // transaction view; their consuming steps cannot precede the request edge.
    // All fixed-latency port-A completion bypasses share this predicate.
    // Fetch retains its live view; execution uses registered ownership.
    wire scheduler_ram_bypass = ((state == StRead) && endp_fast_r) ||
                               ((state == StSnpDeq) && snp_fast_r) ||
                               ((state == StActR) && act_fast_r);
    wire body_ram_bypass = scheduler_ram_bypass || (!sched_bank_read && fast_ld_wait);
    wire [31:0] fetch_body_rdata = scheduler_ram_bypass ? cpu_ram_rdata_i :
                             sched_bank_read ? core_rdata :
                             fast_ld_wait ? cpu_ram_rdata_i :
                             (mem_rdone ? mem_rdata_r : rdata_xfer);
    wire [31:0] body_rdata = scheduler_ram_bypass ? cpu_ram_rdata_i :
                             sched_bank_read ? completion_core_rdata :
                             fast_ld_wait ? cpu_ram_rdata_i :
                             (mem_rdone ? mem_rdata_r : completion_rdata);

    // ------------------------------------------------------------------
    // decode-time wires (values for the byte being decoded now)
    wire [7:0]  dbyte     = ireg[8*ibyte +: 8];
    wire [3:0]  dfn       = dbyte[7:4];
    wire [3:0]  dopn      = dbyte[3:0];
    wire [31:0] op_now    = oreg | {28'b0, dopn};        // accumulated operand
    wire [31:0] next_now  = (ibyte == 2'd3) ? (ibase + 32'd4)
                                            : (ibase + 32'd1 + {30'b0, ibyte});
    wire [31:0] pc_now    = ibase + {30'b0, ibyte};
    // Normalize the live architectural instruction pointer on the first
    // asserted Reset edge. Multi-cycle instructions already latched their
    // successor in exe_next; a halted Analyse/Error context has its explicit
    // snapshot. Once held in StStart, the normalized fetch cursor is stable.
    wire [31:0] reset_live_iptr = start_rst_r ? start_iptr_r :
        (state == StHalt) ? (halt_snapshot_valid_r ? analyse_iptr_r : exe_next) :
        ((state == StFetch) || (state == StStart)) ?
            (fetch_addr | {30'b0, fetch_ibyte}) :
        (state == StDecode) ? pc_now : exe_next;
    // T425 3.9 specifies error-halt I two bytes beyond the instruction.
    // For prefixed encodings, this implementation measures from the final
    // opcode byte; the datasheet does not explicitly distinguish prefixes.
    // The boundary PC already names the successor byte; add the documented
    // extra byte without changing the retiring instruction trace.
    wire [31:0] error_stop_iptr = ((state == StFetch) ?
        (fetch_addr | {30'b0, fetch_ibyte}) : pc_now) + 32'd1;
    wire [31:0] tgt_now   = next_now + op_now;           // j/cj/call target
    // Phase 7: was the committed instruction one of the t425.pdf 3.8
    // descheduling points (the Analyse halt lands on the next one)?  `j` is the
    // dfn 0 direct op; the rest are opr secondaries (dfn 0xF).
    // Capture this functional property with every retirement metadata producer,
    // including deferred scheduler retirement. Observation metadata may then be
    // omitted without changing Analyse's architectural descheduling boundary.
    function instruction_deschedules;
        input [3:0] fn;
        input [31:0] op;
        begin
            instruction_deschedules =
                (fn == 4'h0) ||
                ((fn == 4'hF) &&
                 ((op == 32'h03) || (op == 32'h07) || (op == 32'h0B) ||
                  (op == 32'h0E) || (op == 32'h0F) ||
                  (op == 32'h0D) || (op == 32'h21) ||
                  (op == 32'h2B) || (op == 32'h44) ||
                  (op == 32'h51) || (op == 32'h55)));
        end
    endfunction
    wire retire_deschedules = retire_deschedules_r;
    wire [31:0] a_local   = wptr + (op_now << 2);        // ldl/stl/ldlp
    wire [31:0] a_nonloc  = areg + (op_now << 2);        // ldnl/stnl

    // ------------------------------------------------------------------
    // secondary-op datapath (2b). For `opr` instructions op_now carries the
    // secondary *number*; the data operands are areg/breg/creg. Divide and
    // multiply are small iterative units (t425_div, t425_mul) with a common
    // request/done interface; Phase 6 performance work can substitute
    // faster implementations behind the same interface.
    // Share one carry chain across mutually exclusive secondary arithmetic.
    // Signed extension preserves overflow; the unsigned carry/borrow bit is
    // recovered below without a second wide addition. No new cycle is added.
    wire sec_alu_sub = (op_now == SEC_SUB) || (op_now == SEC_DIFF) ||
                       (op_now == SEC_LSUB) || (op_now == SEC_LDIFF);
    wire sec_alu_long = (op_now == SEC_LADD) || (op_now == SEC_LSUB) ||
                        (op_now == SEC_LSUM) || (op_now == SEC_LDIFF);
    wire sec_alu_cin = sec_alu_sub ^ (sec_alu_long && creg[0]);
    wire [32:0] sec_alu_rhs = {areg[31], areg} ^ {33{sec_alu_sub}};
    // The discarded low bit supplies carry-in to a single binary addition.
    wire [33:0] sec_alu_packed = {{breg[31], breg}, 1'b1} +
                                {sec_alu_rhs, sec_alu_cin};
    wire [32:0] sec_alu_result = sec_alu_packed[33:1];
    wire sec_alu_unsigned_high = sec_alu_result[32] ^ areg[31] ^ breg[31];
    wire [32:0] add_t = sec_alu_result;
    wire [32:0] sub_t = sec_alu_result;
    wire [32:0] ladd_t = sec_alu_result;
    wire [32:0] lsub_t = sec_alu_result;
    wire add_ovf = add_t[32] != add_t[31];
    wire sub_ovf = sub_t[32] != sub_t[31];
    wire ladd_ovf = ladd_t[32] != ladd_t[31];
    wire lsub_ovf = lsub_t[32] != lsub_t[31];
    wire [31:0] shr_v = breg >> areg[4:0];
    wire signed [31:0] wcnt_v = $signed(areg) >>> 2;
    wire [63:0] lshift_t = {creg, breg};
    // move: source byte (from the src lane of the word being read) placed
    // at the dst lane of the written word
    function move_word_ok;
        input [31:0] src, dst, count;
        reg [32:0] src_end, dst_end;
        begin
            src_end = {1'b0, src} + {1'b0, count};
            dst_end = {1'b0, dst} + {1'b0, count};
            move_word_ok = COPY_WORDS_ENABLED && !count[31] &&
                (count != 32'd0) &&
                (src[1:0] == 2'd0) && (dst[1:0] == 2'd0) &&
                (src >= MEM_START) && (dst >= MEM_START) &&
                (src_end <= {1'b0, INT_END}) &&
                (dst_end <= {1'b0, INT_END});
        end
    endfunction
    wire mv_word_ok = move_word_ok(mv_src, mv_dst, mv_len);

    // The final transfer advances both cursors from the last byte or word
    // to the next row. Use the same addresses for writeback and eligibility.
    wire [31:0] m2d_row_step = (state == StMoveWr) ? 32'd4 : 32'd1;
    wire [31:0] m2d_next_row_src = m2d_src + m2d_row_step + m2d_sstr - m2d_width;
    wire [31:0] m2d_next_row_dst = m2d_dst + m2d_row_step + m2d_dstr - m2d_width;
    reg [31:0] m2d_row_check_src, m2d_row_check_dst, m2d_row_check_width;
    always @* begin
        m2d_row_check_src = m2d_next_row_src;
        m2d_row_check_dst = m2d_next_row_dst;
        m2d_row_check_width = m2d_width;
        case (state)
            StM2dL2: begin
                m2d_row_check_src = creg;
                m2d_row_check_dst = breg;
                m2d_row_check_width = areg;
            end
            StM2dRes1: begin
                // The saved cursors may already be partway through the row.
                m2d_row_check_src = m2d_src - m2d_col;
                m2d_row_check_dst = m2d_dst - m2d_col;
                m2d_row_check_width = areg;
            end
            default: ;
        endcase
    end
    wire m2d_row_word_ok_at_boundary = (m2d_row_check_width[1:0] == 2'd0) &&
        move_word_ok(m2d_row_check_src, m2d_row_check_dst, m2d_row_check_width);

    // An in-row step advances the addresses and the column by the same
    // amount. The row bases and width are therefore invariant until the
    // next row, including decode re-entry with a retained cursor. The
    // column still selects whether a word transfer can start on this edge.
    wire m2d_word_ok =
        // synthesis translate_off
`ifndef SYNTHESIS
        m2d_row_inputs_unknown ? m2d_word_ok_reference :
`endif
        // synthesis translate_on
        ((m2d_col[1:0] == 2'd0) && m2d_row_word_ok_r);

    // Retain the live predicate for unknown simulation inputs and use it
    // to check that every usable cursor has matching cached eligibility.
    // synthesis translate_off
`ifndef SYNTHESIS
    wire m2d_row_inputs_unknown = (^{m2d_src, m2d_dst, m2d_col, m2d_width}) === 1'bx;
    wire m2d_word_ok_reference = (m2d_col[1:0] == 2'd0) &&
        (m2d_width[1:0] == 2'd0) &&
        move_word_ok(m2d_src - m2d_col, m2d_dst - m2d_col, m2d_width);
    always @(posedge clk_i) begin
        if (!rst_i && !start_rst_r && (state == StM2dCopy) &&
            (m2d_word_ok !== m2d_word_ok_reference)) begin
            $display("core contract: MOVE2D word eligibility disagrees with the current row");
            $stop;
        end
    end
`endif
    // synthesis translate_on
    // A partial final MOVE word is read within internal RAM and written only
    // through its valid lanes. MOVE2D keeps its complete-row eligibility above.
    wire [31:0] mv_word_step = (mv_len < 32'd4) ? mv_len : 32'd4;
    wire [3:0] mv_word_be = (mv_len == 32'd1) ? 4'b0001 :
                          (mv_len == 32'd2) ? 4'b0011 :
                          (mv_len == 32'd3) ? 4'b0111 : 4'b1111;
    wire [31:0] copy_word_src = m2d_word_active ? m2d_src : mv_src;
    wire [31:0] copy_word_dst = m2d_word_active ? m2d_dst : mv_dst;
    wire [3:0] m2d_nonzero = {|cpu_ram_rdata_i[31:24], |cpu_ram_rdata_i[23:16],
                              |cpu_ram_rdata_i[15:8], |cpu_ram_rdata_i[7:0]};
    wire [3:0] copy_word_be = !m2d_word_active ? mv_word_be :
                             m2d_variant == 2'd0 ? 4'hF :
                             m2d_variant == 2'd1 ? m2d_nonzero : ~m2d_nonzero;
    wire [7:0] mv_byte = body_rdata[8*mv_src[1:0] +: 8];
    // 2D move: source byte from the m2d_src lane of the word being read
    wire [7:0] m2d_byte = body_rdata[8*m2d_src[1:0] +: 8];

    // div/rem magnitudes: |MinInt| = 2^31 fits unsigned 32 bits
    wire [31:0] div_mag = (breg == 32'h80000000) ? 32'h80000000 :
                          (breg[31] ? (-breg) : breg);
    wire [31:0] div_dv_mag = (areg == 32'h80000000) ? 32'h80000000 :
                             (areg[31] ? (-areg) : areg);
    // Division alone overflows on MinInt / -1. REM is zero without Error
    // for that pair (ACWG p135 erratum, 9-Jul-1990).
    wire        div_err_wire = areg == 32'h0 ||
                               (op_now == SEC_DIVX && breg == 32'h80000000 &&
                                areg == 32'hFFFFFFFF);
    wire        lshift_ok = (areg <= 32'd64);                // >64: silicon clears A/B/C

    wire [32:0] lsum_t = {sec_alu_unsigned_high, sec_alu_result[31:0]};
    wire [32:0] ldiff_t = {sec_alu_unsigned_high, sec_alu_result[31:0]};

    // postnormsn (t414b.occ 2033-2061): exponent correction is signed and
    // wide, so subtraction cannot wrap before testing the denormal limits.
    // Read W[0] without changing it. Keep the original low word in A as the
    // reference sticky representation, ORed with the shifted low word.
    wire signed [32:0] pn_exp = $signed({body_rdata[31], body_rdata}) -
                                $signed({creg[31], creg});
    wire pn_under = pn_exp < -33'sd23;
    wire pn_denorm = pn_exp < 33'sd1;
    wire signed [32:0] pn_shift_full = 33'sd1 - pn_exp;
    wire [63:0] pn_pair = {breg, areg} >> pn_shift_full[4:0];
    wire [31:0] pn_a = pn_under ? 32'h0 :
                       pn_denorm ? (pn_pair[31:0] | areg) : areg;
    wire [31:0] pn_b = pn_under ? 32'h0 :
                       pn_denorm ? pn_pair[63:32] : breg;
    wire [31:0] pn_c = pn_denorm ? 32'h0 :
                       (pn_exp >= 33'sd255) ? 32'd255 : pn_exp[31:0];

    // ------------------------------------------------------------------
    // secondary instruction effects (dfn == opr): next register values.
    // Semantics per t414b.occ Secondary(); defaults keep the stack. The
    // shared commit in StDecode applies these and pulses the trace once.
    // Unimplemented secondary numbers (move, norm, scheduler/channel ops,
    // lb/sb/ret - those need extra cycles) leave sec_known low -> StError.
    localparam [31:0] SEC_ADD   = 32'h05, SEC_SUB   = 32'h0C,
                      SEC_MUL   = 32'h53, SEC_GT    = 32'h09,
                      SEC_DIFF  = 32'h04, SEC_SUM   = 32'h52,
                      SEC_PROD  = 32'h08, SEC_FMUL = 32'h72, SEC_AND   = 32'h46,
                      SEC_OR    = 32'h4B, SEC_XOR   = 32'h33,
                      SEC_NOT   = 32'h32, SEC_SHL   = 32'h41,
                      SEC_SHR   = 32'h40, SEC_BSUB  = 32'h02,
                      SEC_WSUB  = 32'h0A, SEC_BCNT  = 32'h34,
                      SEC_WCNT  = 32'h3F, SEC_CSUB0 = 32'h13,
                      SEC_CCNT1 = 32'h4D, SEC_SETERR = 32'h10,
                      SEC_TESTERR = 32'h29, SEC_XWORD = 32'h3A,
                      SEC_CWORD = 32'h56, SEC_XDBLE = 32'h1D,
                      SEC_CSNGL = 32'h4C, SEC_LADD  = 32'h16,
                      SEC_LSUB  = 32'h38, SEC_LSUM  = 32'h37,
                      SEC_LDIFF = 32'h4F, SEC_LMUL  = 32'h31,
                      SEC_LSHL  = 32'h36,
                      SEC_LSHR  = 32'h35, SEC_RET   = 32'h20,
                      SEC_REV   = 32'h00, SEC_LDPI   = 32'h1B,
                      SEC_GAJW  = 32'h3C, SEC_GCALL  = 32'h06,
                      SEC_MINT  = 32'h42,
                      SEC_MOVE  = 32'h4A, SEC_NORM   = 32'h19,
                      SEC_POSTNORMSN = 32'h6C, SEC_LB    = 32'h01, SEC_SB     = 32'h3B,
                      SEC_DIVX  = 32'h2C, SEC_REMX   = 32'h1F,
                      SEC_LDIVX = 32'h1A, SEC_CLRHALTERR = 32'h57,
                      SEC_SETHALTERR = 32'h58, SEC_TESTHALTERR = 32'h59,
                      // scheduler ops (Phase 3b)
                      SEC_STARTP = 32'h0D, SEC_ENDP   = 32'h03,
                      SEC_RUNP   = 32'h39, SEC_STOPP  = 32'h15,
                      SEC_LDPRI  = 32'h1E, SEC_STOPERR = 32'h55,
                      SEC_LEND   = 32'h21,
                      // timers / ALT (Phase 3c)
                      SEC_LDTIMER = 32'h22, SEC_TIN    = 32'h2B,
                      SEC_STTIMER = 32'h54, SEC_ALT    = 32'h43,
                      SEC_ALTWT   = 32'h44, SEC_ALTEND = 32'h45,
                      SEC_ENBS    = 32'h49, SEC_DISS   = 32'h30,
                      SEC_TALT    = 32'h4E, SEC_TALTWT = 32'h51,
                      SEC_ENBT    = 32'h47, SEC_DIST   = 32'h2E,
                      // channels (Phase 4a; t414b.occ 92-145)
                      SEC_IN      = 32'h07, SEC_OUT    = 32'h0B,
                      SEC_OUTWORD = 32'h0F, SEC_OUTBYTE= 32'h0E,
                      SEC_RESETCH = 32'h12, SEC_ENBC   = 32'h48,
                      SEC_DISC    = 32'h2F,
                      // queue-pointer stores (t425.pdf table 11.10) + the
                      // T425 no-FPU error test (table 11.30); see FINDINGS F13
                      SEC_STHF    = 32'h18,  // store high priority front ptr
                      SEC_STHB    = 32'h50,  // store high priority back ptr
                      SEC_STLF    = 32'h1C,  // store low priority front ptr
                      SEC_STLB    = 32'h17,  // store low priority back ptr
                      SEC_ROUNDSN = 32'h6D, // round/pack IEEE single
                      SEC_UNPACKSN = 32'h63, // unpack IEEE single/classify
                      SEC_CFLERR  = 32'h73, // check packed single infinity/NaN
                      SEC_LDINF   = 32'h71, // push IEEE single +infinity
                      SEC_FPTESTERR = 32'h9C, // T425: load TRUE (no FPU)
                      SEC_FPCHKERR = 32'h83, // T805: propagate FP_Error to Error
                      SEC_FPENTRY = 32'hAB,  // T805: selector in integer A
                      SEC_FPLDNLSN = 32'h8E, SEC_FPLDNLDB = 32'h8A,
                      SEC_FPLDNLSNI = 32'h86, SEC_FPLDNLDBI = 32'h82,
                      SEC_FPSTNLSN = 32'h88, SEC_FPSTNLDB = 32'h84,
                      SEC_FPLDZEROSN = 32'h9F, SEC_FPLDZERODB = 32'hA0,
                      SEC_FPDUP = 32'hA3, SEC_FPREV = 32'hA4,
                      SEC_FPADD = 32'h87, SEC_FPSUB = 32'h89, SEC_FPMUL = 32'h8B, SEC_FPDIV = 32'h8C,
                      SEC_FPREMFIRST = 32'h8F, SEC_FPREMSTEP = 32'h90,
                      SEC_FPINT = 32'hA1, SEC_FPRTOI32 = 32'h9D, SEC_FPSTNLI32 = 32'h9E,
                      SEC_FPI32TOR32 = 32'h96, SEC_FPI32TOR64 = 32'h98, SEC_FPB32TOR64 = 32'h9A,
                      SEC_FPLDNLADDSN = 32'hAA, SEC_FPLDNLADDDB = 32'hA6,
                      SEC_FPLDNLMULSN = 32'hAC, SEC_FPLDNLMULDB = 32'hA8,
                      SEC_FPGT = 32'h94, SEC_FPEQ = 32'h95,
                      SEC_FPORDERED = 32'h92, SEC_FPNAN = 32'h91, SEC_FPNOTFINITE = 32'h93,
                      // processor initialisation (t425.pdf table 11.10)
                      SEC_LDDEVID  = 32'h17C, // load device identity
                      SEC_LDMEMSTARTVAL = 32'h7E, // load MemStart value
                      // start (0x1FF): reset the processor (timer alarms off,
                      // timeslice cleared, link-boot receiver re-armed) without
                      // clearing RAM or the low-page register banks. Routed in
                      // StDecode (4'hF) to the one-cycle soft-reset hold.
                      SEC_START    = 32'h1FF,
                      // Phase 6: T425 32-bit-only completions (tables 11.10,
                      // 11.13, 11.14; semantics t414b.occ + pahihu p.c)
                      SEC_TESTPRANAL = 32'h2A,  // test processor analysing
                      SEC_SAVEH   = 32'h3E,     // save hi-priority queue regs
                      SEC_SAVEL   = 32'h3D,     // save lo-priority queue regs
                      SEC_DUP     = 32'h5A,     // duplicate top of stack (T800)
                      SEC_POP     = 32'h79,     // pop processor stack
                      SEC_WSUBDB  = 32'h81,     // double-word subscript (T800)
                      // ACWG additional (T800) non-FP group (INCLUDE_T800_OPS)
                      SEC_MOVE2DINIT = 32'h5B,   // init 2D block move
                      SEC_MOVE2DALL  = 32'h5C,   // 2D block copy
                      SEC_MOVE2DNZ   = 32'h5D,   // 2D copy non-zero bytes
                      SEC_MOVE2DZ    = 32'h5E,   // 2D copy zero bytes
                      SEC_CRCWORD    = 32'h74,   // CRC on word
                      SEC_CRCBYTE    = 32'h75,   // CRC on byte
                      SEC_BITCNT     = 32'h76,   // count bits set in word
                      SEC_BITREVWORD = 32'h77,   // reverse bits in word
                      SEC_BITREVNBITS= 32'h78,   // reverse bottom n bits
                      // Phase 6: debugger/breakpoint support (table 11.20;
                      // tn61). B2=clrj0break, B3=setj0break, B4=testj0break.
                      SEC_BREAK      = 32'hB1,  // break (context swap)
                      SEC_CLRJ0BREAK = 32'hB2,  // clear EnableJ0Break flag
                      SEC_SETJ0BREAK = 32'hB3,  // set EnableJ0Break flag
                      SEC_TESTJ0BREAK= 32'hB4,  // test EnableJ0Break flag
                      SEC_TIMERDISABLEH = 32'h7A,
                      SEC_TIMERDISABLEL = 32'h7B,
                      SEC_TIMERENABLEH  = 32'h7C,
                      SEC_TIMERENABLEL  = 32'h7D,
                      // Phase 6: undocumented register-test group (Harriman
                      // Transputer Instruction Set Appendix; INCLUDE_TEST_OPS).
                      // testpranal (0x2A) is documented and stays above,
                      // unconditional.
                      SEC_TESTLDS = 32'h23,  // load StatusReg (C:=B,B:=A,A:=SR)
                      SEC_TESTLDE = 32'h24,  // load Ereg
                      SEC_TESTLDD = 32'h25,  // load Dreg
                      SEC_TESTSTS = 32'h26,  // store StatusReg (SR:=A, pop)
                      SEC_TESTSTE = 32'h27,  // store Ereg
                      SEC_TESTSTD = 32'h28,  // store Dreg
                      SEC_TESTHARDCHAN = 32'h2D;  // push/pop a link chan stack

    reg        sec_known;
    reg        sec_err;

    function fp_binary_op;
        input [31:0] opcode;
        begin fp_binary_op = (opcode == SEC_FPADD) || (opcode == SEC_FPSUB) ||
            (opcode == SEC_FPMUL) || (opcode == SEC_FPDIV); end
    endfunction
    function fp_combined_op;
        input [31:0] opcode;
        begin fp_combined_op = (opcode == SEC_FPLDNLADDSN) || (opcode == SEC_FPLDNLADDDB) ||
            (opcode == SEC_FPLDNLMULSN) || (opcode == SEC_FPLDNLMULDB); end
    endfunction
    function fp_intload_op;
        input [31:0] opcode;
        begin fp_intload_op = (opcode == SEC_FPI32TOR32) || (opcode == SEC_FPI32TOR64) ||
            (opcode == SEC_FPB32TOR64); end
    endfunction
    function fp_numeric_entry;
        input [31:0] selector;
        begin
            case (selector)
                32'h03, 32'h07, 32'h08, 32'h09, 32'h0A, 32'h0B, 32'h0D,
                32'h0E, 32'h0F, 32'h11, 32'h12: fp_numeric_entry = 1'b1;
                default: fp_numeric_entry = 1'b0;
            endcase
        end
    endfunction
    function fp_scale_entry;
        input [31:0] selector;
        begin fp_scale_entry = (selector == 32'h09) || (selector == 32'h0A) ||
            (selector == 32'h11) || (selector == 32'h12); end
    endfunction
    function fp_two_word_op;
        input [31:0] opcode;
        begin fp_two_word_op = (opcode == SEC_FPLDNLDB) || (opcode == SEC_FPLDNLDBI) ||
            (opcode == SEC_FPSTNLDB) || (opcode == SEC_FPLDNLADDDB) ||
            (opcode == SEC_FPLDNLMULDB); end
    endfunction
    function fp_load_op;
        input [31:0] opcode;
        begin
            fp_load_op = (opcode == SEC_FPLDNLSN) || (opcode == SEC_FPLDNLDB) ||
                         (opcode == SEC_FPLDNLSNI) || (opcode == SEC_FPLDNLDBI) ||
                         fp_intload_op(opcode) || fp_combined_op(opcode);
        end
    endfunction
    function fp_store_op;
        input [31:0] opcode;
        begin fp_store_op = (opcode == SEC_FPSTNLSN) || (opcode == SEC_FPSTNLDB) || (opcode == SEC_FPSTNLI32); end
    endfunction
    function fp_double_op;
        input [31:0] opcode;
        begin
            fp_double_op = (opcode == SEC_FPLDNLDB) || (opcode == SEC_FPLDNLDBI) ||
                           (opcode == SEC_FPSTNLDB) || (opcode == SEC_FPLDZERODB) ||
                           (opcode == SEC_FPLDNLADDDB) || (opcode == SEC_FPLDNLMULDB) ||
                           (opcode == SEC_FPI32TOR64) || (opcode == SEC_FPB32TOR64);
        end
    endfunction
    function fp_indexed_op;
        input [31:0] opcode;
        begin fp_indexed_op = (opcode == SEC_FPLDNLSNI) || (opcode == SEC_FPLDNLDBI); end
    endfunction
    function fp_predicate_op;
        input [31:0] opcode;
        begin
            fp_predicate_op = (opcode == SEC_FPGT) || (opcode == SEC_FPEQ) ||
                (opcode == SEC_FPORDERED) || (opcode == SEC_FPNAN) ||
                (opcode == SEC_FPNOTFINITE);
        end
    endfunction
    function fp_not_finite;
        input [63:0] value;
        input double_length;
        begin fp_not_finite = double_length ? (&value[62:52]) : (&value[30:23]); end
    endfunction
    function fp_nan;
        input [63:0] value;
        input double_length;
        begin fp_nan = fp_not_finite(value, double_length) &&
            (double_length ? (|value[51:0]) : (|value[22:0])); end
    endfunction
    function fp_state_op;
        input [31:0] opcode;
        begin
            fp_state_op = fp_load_op(opcode) || fp_store_op(opcode) || fp_predicate_op(opcode) || fp_binary_op(opcode) ||
                (opcode == SEC_FPINT) || (opcode == SEC_FPRTOI32) ||
                (opcode == SEC_FPREMFIRST) || (opcode == SEC_FPREMSTEP) ||
                (opcode == SEC_FPLDZEROSN) || (opcode == SEC_FPLDZERODB) ||
                (opcode == SEC_FPDUP) || (opcode == SEC_FPREV) ||
                (opcode == SEC_FPTESTERR) || (opcode == SEC_FPCHKERR) ||
                (opcode == SEC_FPENTRY);
        end
    endfunction
    wire [31:0] fp_decode_addr = fp_indexed_op(op_now) ?
        areg + (breg << ((op_now == SEC_FPLDNLDBI) ? 3 : 2)) : areg;
    wire [63:0] fp_fa, fp_fb, fp_fc;
    wire [2:0] fp_double, fp_extended;
    wire [63:0] fp_fa_extended, fp_fb_extended, fp_fc_extended;
    wire fp_a_sign = fp_double[0] ? fp_fa[63] : fp_fa[31];
    wire fp_b_sign = fp_double[1] ? fp_fb[63] : fp_fb[31];
    wire [62:0] fp_a_mag = fp_double[0] ? fp_fa[62:0] : {32'd0,fp_fa[30:0]};
    wire [62:0] fp_b_mag = fp_double[1] ? fp_fb[62:0] : {32'd0,fp_fb[30:0]};
    wire fp_both_zero = !(|fp_a_mag) && !(|fp_b_mag);
    // ACWG 7.6.1: compare NaN/Inf encodings as ordinary signed magnitudes.
    // IEEE unordered comparisons require a separate fpordered instruction.
    wire fp_equal = fp_both_zero || ((fp_a_sign == fp_b_sign) && (fp_a_mag == fp_b_mag));
    wire fp_greater = !fp_both_zero && ((fp_a_sign != fp_b_sign) ? !fp_b_sign :
        (fp_b_sign ? (fp_b_mag < fp_a_mag) : (fp_b_mag > fp_a_mag)));
    // Sequence operands are architectural continuation state. First replaces
    // any previous partial sequence; the auxiliary priority bank saves them.
    reg fp_sqrt_active_r, fp_sqrt_double_r;
    reg [2:0] fp_sqrt_steps_r;
    reg [63:0] fp_sqrt_value_r, fp_sqrt_extended_value_r;
    reg fp_sqrt_extended_r;
    reg fp_rem_active_r, fp_rem_double_r;
    reg [63:0] fp_rem_left_r, fp_rem_right_r;
    reg [63:0] fp_rem_left_extended_r, fp_rem_right_extended_r;
    reg fp_rem_left_wide_r, fp_rem_right_wide_r;
    function signed [12:0] fp_leading_exponent;
        input [63:0] value;
        input double_length;
        integer index, width, bias, exp_field, highest, result_exp;
        reg [51:0] fraction;
        begin
            width = double_length ? 52 : 23;
            bias = double_length ? 1023 : 127;
            exp_field = double_length ? {21'd0,value[62:52]} : {24'd0,value[30:23]};
            fraction = double_length ? value[51:0] : {29'd0,value[22:0]};
            highest = -4096;
            for (index = 0; index < 52; index = index + 1)
                if (fraction[index]) highest = index;
            result_exp = (exp_field != 0) ? (exp_field-bias) :
                (1-bias-width+highest);
            fp_leading_exponent = result_exp[12:0];
        end
    endfunction
    wire fp_rem_a_zero = fp_double[0] ? !(|fp_fa[62:0]) : !(|fp_fa[30:0]);
    wire fp_rem_b_zero = fp_double[1] ? !(|fp_fb[62:0]) : !(|fp_fb[30:0]);
    wire signed [12:0] fp_rem_exp_a = fp_leading_exponent(
        fp_extended[0] ? fp_fa_extended : fp_fa, fp_double[0] || fp_extended[0]);
    wire signed [12:0] fp_rem_exp_b = fp_leading_exponent(
        fp_extended[1] ? fp_fb_extended : fp_fb, fp_double[1] || fp_extended[1]);
    wire fp_rem_needs_step = !fp_not_finite(fp_fa,fp_double[0]) &&
        !fp_not_finite(fp_fb,fp_double[1]) && !fp_rem_a_zero && !fp_rem_b_zero &&
        ($signed(fp_rem_exp_b)-$signed(fp_rem_exp_a) > (fp_double[0] ? 13'sd30 : 13'sd20));
    wire [389:0] fp_stack_context;
    reg [786:0] fp_aux_context_r;
    reg fp_aux_valid_r;
    wire fp_aux_save = (INCLUDE_T805_FPU != 0) && !rst_i && !start_rst_r &&
        !reset_boot_pending_r && !boot_entry_pending_r && !fp_job_pending_r && body_en &&
        (state == StSaveW) && (save_cnt == 0) && wdesc[0] && !save_desc[0] &&
        (wdesc != (NOT_PROCESS | 32'd1));
    wire fp_aux_restore = (INCLUDE_T805_FPU != 0) && !rst_i && !start_rst_r &&
        !reset_boot_pending_r && !boot_entry_pending_r && fp_aux_valid_r &&
        !fp_job_pending_r && body_en && (state == StSnpRst) && !wdesc[0] &&
        body_rdata[0] && (body_rdata != (NOT_PROCESS | 32'd1));
    wire fp_aux_error, fp_aux_sqrt_active, fp_aux_sqrt_double, fp_aux_sqrt_extended;
    wire [1:0] fp_aux_round;
    wire [2:0] fp_aux_sqrt_steps;
    wire [63:0] fp_aux_sqrt_value, fp_aux_sqrt_extended_value;
    wire fp_aux_rem_active, fp_aux_rem_double, fp_aux_rem_left_wide, fp_aux_rem_right_wide;
    wire [63:0] fp_aux_rem_left, fp_aux_rem_right, fp_aux_rem_left_extended, fp_aux_rem_right_extended;
    assign {fp_aux_error, fp_aux_round,
            fp_aux_sqrt_active,fp_aux_sqrt_double,fp_aux_sqrt_steps,fp_aux_sqrt_value,
            fp_aux_sqrt_extended,fp_aux_sqrt_extended_value,
            fp_aux_rem_active,fp_aux_rem_double,fp_aux_rem_left,fp_aux_rem_right,
            fp_aux_rem_left_wide,fp_aux_rem_right_wide,
            fp_aux_rem_left_extended,fp_aux_rem_right_extended} = fp_aux_context_r[396:0];
    always @(posedge clk_i) begin
        if (rst_i || start_rst_r || reset_boot_pending_r || boot_entry_pending_r)
            fp_aux_valid_r <= 1'b0;
        else if (fp_aux_restore) fp_aux_valid_r <= 1'b0;
        else if (fp_aux_save) begin
            fp_aux_valid_r <= 1'b1;
            fp_aux_context_r <= {fp_stack_context,fp_error_r,fp_round_r,
                fp_sqrt_active_r,fp_sqrt_double_r,fp_sqrt_steps_r,fp_sqrt_value_r,
                fp_sqrt_extended_r,fp_sqrt_extended_value_r,
                fp_rem_active_r,fp_rem_double_r,fp_rem_left_r,fp_rem_right_r,
                fp_rem_left_wide_r,fp_rem_right_wide_r,
                fp_rem_left_extended_r,fp_rem_right_extended_r};
        end
    end
    reg [3:0] fp_stack_op;
    reg fp_stack_extended;
    reg [63:0] fp_stack_extended_data;
    reg [63:0] fp_stack_data;
    reg fp_stack_double;
    wire fp_stack_en;
    generate
        if (INCLUDE_T805_FPU != 0) begin : g_fpu
            t805_fp_stack stack (
                .clk_i(clk_i), .en_i(fp_stack_en), .op_i(fp_stack_op),
                .restore_i(fp_aux_restore), .context_i(fp_aux_context_r[786:397]),
                .context_o(fp_stack_context),
                .data_i(fp_stack_data), .double_i(fp_stack_double),
                .extended_i(fp_stack_extended), .extended_data_i(fp_stack_extended_data),
                .second_data_i(fp_exec_quotient_r),
                .extended_o(fp_extended), .fa_extended_o(fp_fa_extended),
                .fb_extended_o(fp_fb_extended), .fc_extended_o(fp_fc_extended),
                .fa_o(fp_fa), .fb_o(fp_fb), .fc_o(fp_fc), .double_o(fp_double)
            );
        end else begin : g_no_fpu
            assign fp_stack_context = 390'd0;
            assign fp_fa = 64'd0;
            assign fp_fb = 64'd0;
            assign fp_fc = 64'd0;
            assign fp_double = 3'd0;
            assign fp_extended = 3'd0;
            assign fp_fa_extended = 64'd0;
            assign fp_fb_extended = 64'd0;
            assign fp_fc_extended = 64'd0;
        end
    endgenerate
    assign fp_trace_valid_o = (ENABLE_OBSERVATION != 0) ? ((INCLUDE_T805_FPU != 0) && retire_valid_r &&
                             (retire_fn_r == 4'hF) && fp_state_op(retire_op_r)) : 1'd0;
    assign fp_complete_valid_o = (ENABLE_OBSERVATION != 0) ? ((INCLUDE_T805_FPU != 0) &&
        (fp_done_pulse_r || (fp_trace_valid_o && !fp_async_issue_r))) : 1'd0;
    assign fp_complete_pc_o = (ENABLE_OBSERVATION != 0) ? (fp_done_pulse_r ? fp_owner_pc_r : trace_pc_o) : 32'd0;
    assign fp_complete_op_o = (ENABLE_OBSERVATION != 0) ? (fp_done_pulse_r ? fp_owner_op_r : retire_op_r) : 32'd0;
    assign fp_trace_fa_o = (ENABLE_OBSERVATION != 0) ? (fp_fa) : 64'd0;
    assign fp_trace_fb_o = (ENABLE_OBSERVATION != 0) ? (fp_fb) : 64'd0;
    assign fp_trace_fc_o = (ENABLE_OBSERVATION != 0) ? (fp_fc) : 64'd0;
    assign fp_trace_double_o = (ENABLE_OBSERVATION != 0) ? (fp_double) : 3'd0;
    assign fp_trace_round_o = (ENABLE_OBSERVATION != 0) ? ((INCLUDE_T805_FPU != 0) ? fp_round_r : 2'd0) : 2'd0;
    assign fp_trace_error_o = (ENABLE_OBSERVATION != 0) ? ((INCLUDE_T805_FPU != 0) && fp_error_r) : 1'd0;
    assign fp_trace_wdesc_o = (ENABLE_OBSERVATION != 0) ? ((INCLUDE_T805_FPU != 0) ?
        (fp_done_pulse_r ? fp_owner_wdesc_r : wdesc) : 32'd0) : 32'd0;
    reg [31:0] sec_a, sec_b, sec_c;

    always @* begin
        sec_known = 1'b0;
        sec_err   = 1'b0;
        sec_a = areg; sec_b = breg; sec_c = creg;
        case (op_now)
            SEC_ADD: begin
                sec_a = add_t[31:0]; sec_b = creg; sec_err = add_ovf; sec_known = 1'b1;
            end
            SEC_SUB: begin
                sec_a = sub_t[31:0]; sec_b = creg; sec_err = sub_ovf; sec_known = 1'b1;
            end
            SEC_MUL: sec_known = 1'b1;     // routed: StMul (iterative unit)
            SEC_GT: begin
                sec_a = ($signed(breg) > $signed(areg)) ? 32'd1 : 32'd0;
                sec_b = creg; sec_known = 1'b1;
            end
            SEC_DIFF: begin
                sec_a = sec_alu_result[31:0]; sec_b = creg; sec_known = 1'b1;
            end
            SEC_SUM: begin
                sec_a = sec_alu_result[31:0]; sec_b = creg; sec_known = 1'b1;
            end
            SEC_FMUL: sec_known = 1'b1;    // routed: signed Q1.31 via StMul
            SEC_PROD: sec_known = 1'b1;    // routed: StMul (iterative unit)
            SEC_AND: begin
                sec_a = areg & breg; sec_b = creg; sec_known = 1'b1;
            end
            SEC_OR: begin
                sec_a = breg | areg; sec_b = creg; sec_known = 1'b1;
            end
            SEC_XOR: begin
                sec_a = breg ^ areg; sec_b = creg; sec_known = 1'b1;
            end
            SEC_NOT: begin
                sec_a = ~areg; sec_known = 1'b1;
            end
            SEC_SHL: begin
                if (SHIFT_ALGORITHM == SHIFTER_BARREL) sec_a = shift_result;
                else sec_a = (areg < 32'd32) ? (breg << areg[4:0]) : 32'h0;
                sec_b = creg; sec_known = 1'b1;
            end
            SEC_SHR: begin
                if (SHIFT_ALGORITHM == SHIFTER_BARREL) sec_a = shift_result;
                else sec_a = (areg < 32'd32) ? shr_v : 32'h0;
                sec_b = creg; sec_known = 1'b1;
            end
            SEC_BSUB: begin
                sec_a = areg + breg; sec_b = creg; sec_known = 1'b1;
            end
            SEC_WSUB: begin
                sec_a = areg + (breg << 2); sec_b = creg; sec_known = 1'b1;
            end
            SEC_BCNT: begin
                sec_a = areg << 2; sec_known = 1'b1;
            end
            SEC_WCNT: begin
                sec_c = breg; sec_b = areg & 32'h3;
                sec_a = wcnt_v; sec_known = 1'b1;
            end
            SEC_CSUB0: begin
                if (breg >= areg) sec_err = 1'b1;          // unsigned compare
                sec_a = breg; sec_b = creg; sec_known = 1'b1;
            end
            SEC_CCNT1: begin
                if ((breg == 32'h0) || (breg > areg)) sec_err = 1'b1;   // unsigned
                sec_a = breg; sec_b = creg; sec_known = 1'b1;
            end
            SEC_SETERR: begin
                sec_err = 1'b1; sec_known = 1'b1;
            end
            SEC_TESTERR: begin
                sec_a = status_reg[31] ? 32'd0 : 32'd1;    // FALSE if set
                sec_b = areg; sec_c = breg; sec_known = 1'b1;
            end
            SEC_XWORD: begin
                // Part-word sign extension: A is a power-of-two sign bit
                // in the defined domain. t414b.occ UnSign reinterprets as
                // unsigned, not absolute value. Match measured T425A bit
                // filling for noncanonical B; negative A evidence is MININT.
                // TVS2 T425C noncanonical A uses -2*A as the fill mask;
                // canonical power-of-two A remains identical to -A.
                sec_a = (|(breg & areg)) ?
                        (breg | (~(areg << 1) + 32'd1)) : breg;
                sec_b = creg; sec_known = 1'b1;
            end
            SEC_CWORD: begin
                // o.cword (t414b.occ 1775): UnSign(Areg); error iff
                // |A| <= B < 2^32-|A| (AND-shape range check; FINDINGS F2).
                if ((breg >= (areg[31] ? (-areg) : areg)) &&
                    (breg < (areg[31] ? areg : (-areg))))
                    sec_err = 1'b1;
                sec_a = breg; sec_b = creg; sec_known = 1'b1;
            end
            SEC_XDBLE: begin
                sec_c = breg;
                sec_b = areg[31] ? 32'hFFFFFFFF : 32'h0; sec_known = 1'b1;
            end
            SEC_CSNGL: begin
                if ((areg[31] && (breg != 32'hFFFFFFFF)) ||
                    (!areg[31] && (breg != 32'h0)))
                    sec_err = 1'b1;
                sec_b = creg; sec_known = 1'b1;
            end
            SEC_LADD: begin
                sec_a = ladd_t[31:0]; sec_err = ladd_ovf; sec_known = 1'b1;
            end
            SEC_LSUB: begin
                sec_a = lsub_t[31:0]; sec_err = lsub_ovf; sec_known = 1'b1;
            end
            SEC_LSUM: begin
                sec_b = {31'b0, lsum_t[32]};
                sec_a = lsum_t[31:0];
                sec_known = 1'b1;
            end
            SEC_LDIFF: begin
                if (ldiff_t[32] == 1'b0) begin
                    sec_b = 32'h0; sec_a = ldiff_t[31:0];
                end else begin
                    sec_b = 32'h1; sec_a = ldiff_t[31:0];
                end
                sec_known = 1'b1;
            end
            SEC_LMUL: sec_known = 1'b1;    // routed: StMul (iterative unit)
            SEC_LSHL: begin
                if (lshift_ok) begin
                    sec_a = longshift_result[31:0]; sec_b = longshift_result[63:32];
                    // Formally undefined C: measured T425A duplicates B.
                    sec_c = longshift_result[63:32];
                end else begin
                    // Out-of-domain counts: measured T425A clears the stack.
                    // Error remains unchanged through the shared commit.
                    sec_a = 32'h0; sec_b = 32'h0; sec_c = 32'h0;
                end
                sec_known = 1'b1;
            end
            SEC_LSHR: begin
                if (lshift_ok) begin
                    sec_a = longshift_result[31:0]; sec_b = longshift_result[63:32];
                    sec_c = longshift_result[63:32];
                end else begin
                    sec_a = 32'h0; sec_b = 32'h0; sec_c = 32'h0;
                end
                sec_known = 1'b1;
            end
            SEC_REV: begin
                // reverse: swap A and B (via Oreg in the microcode)
                sec_a = breg; sec_b = areg; sec_known = 1'b1;
            end
            SEC_MINT: begin
                // minimum integer: push 0x80000000
                sec_c = breg; sec_b = areg; sec_a = 32'h80000000;
                sec_known = 1'b1;
            end
            SEC_LDPI: sec_known = 1'b1;    // routed: A := next insn addr + A
            SEC_GAJW: sec_known = 1'b1;    // routed: Wptr := A, A := old Wptr
            SEC_GCALL: sec_known = 1'b1;   // routed: jump to A, A := ret addr
            SEC_RET: begin
                // multi-cycle: StRead captures mem[Wptr]; its end-jump path
                // restores Wptr and refetches. Not handled by sec_a/b/c.
                sec_known = 1'b1;
            end
            SEC_MOVE: sec_known = 1'b1;    // StMove byte loop
            SEC_NORM: begin
                sec_a = norm_result[31:0];
                sec_b = norm_result[63:32];
                sec_c = {25'd0, norm_count};
                sec_known = 1'b1;
            end
            SEC_POSTNORMSN: sec_known = 1'b1; // StRead workspace exponent
            SEC_LB: sec_known = 1'b1;      // StRead byte extract
            SEC_SB: sec_known = 1'b1;      // single-cycle byte write below
            SEC_DIVX: sec_known = 1'b1;    // StDiv (iterative divider)
            SEC_REMX: sec_known = 1'b1;
            SEC_LDIVX: sec_known = 1'b1;
            SEC_CLRHALTERR: begin
                sec_known = 1'b1;   // halterr cleared in the commit (flag reg)
            end
            SEC_SETHALTERR: begin
                sec_known = 1'b1;   // halterr set in the commit
            end
            SEC_TESTHALTERR: begin
                sec_a = status_reg[7] ? 32'd1 : 32'd0;
                sec_b = areg; sec_c = breg; sec_known = 1'b1;
            end
            SEC_LDPRI: begin
                // ldpri: push the current priority (descriptor bit 0)
                sec_c = breg; sec_b = areg; sec_a = {31'b0, pri};
                sec_known = 1'b1;
            end
            SEC_STARTP: sec_known = 1'b1;  // routed: Iptr.s write + StStartp2
            SEC_ENDP:   sec_known = 1'b1;  // routed: StRead two-phase
            SEC_LEND:   sec_known = 1'b1;  // routed: StRead two-phase
            SEC_RUNP:   sec_known = 1'b1;  // routed: Run dispatch in decode
            SEC_STOPP:  sec_known = 1'b1;  // routed: single-cycle deschedule
            SEC_STOPERR: sec_known = 1'b1; // routed: single-cycle (if error)
            SEC_STHF, SEC_STHB, SEC_STLF, SEC_STLB: begin
                // store a queue pointer: pop the stack, A := B, B := C. The
                // register file write is done in the commit block below.
                sec_a = breg; sec_b = creg; sec_c = creg;
                sec_known = 1'b1;
            end
            SEC_ROUNDSN: begin
                // t414b.occ 2010–2031: round nearest, ties to even using
                // B[7] round bit, B[6:0]/A sticky bits and packed parity.
                // B/C are formally undefined; match measured T425A values
                // so the register-test interface remains silicon-compatible.
                if ($signed(creg) < 32'sd255) begin
                    sec_a = (creg << 23) + {9'b0, breg[30:8]};
                    if (breg[7] && ((|areg) || (|breg[6:0]) || sec_a[0]))
                        sec_a = sec_a + 32'd1;
                    sec_b = sec_a;
                    sec_c = creg >> 9;
                end else begin
                    sec_a = 32'h7F800000;
                    sec_c = breg << 1;
                end
                sec_known = 1'b1;
            end
            SEC_UNPACKSN: begin
                // t414b.occ 1979–2008: strip sign and align fraction at bit
                // 31, inserting the hidden bit only for finite normals.
                // ACWG 7.11.1 says no hidden bit; silicon confirms that bit.
                // The sketch shift by 9 is corrected to 8 by TVS vectors.
                sec_a = {1'b0, areg[22:0], 8'b0};
                sec_b = {24'b0, areg[30:23]};
                sec_c = breg << 2;
                if (areg[30:23] == 8'h00) begin
                    if (|areg[22:0]) begin
                        sec_b = 32'd1;
                        sec_c = sec_c + 32'd1;
                    end
                end else if (areg[30:23] == 8'hFF) begin
                    sec_c = sec_c + ((|areg[22:0]) ? 32'd3 : 32'd2);
                end else begin
                    sec_a[31] = 1'b1;
                    sec_c = sec_c + 32'd1;
                end
                sec_known = 1'b1;
            end
            SEC_CFLERR: begin
                // Both signs of infinity and every NaN have exponent #FF.
                // Preserve A/B/C; shared commit applies sticky Error and
                // the existing HaltOnError rising-edge rule (ACWG 7.11.3).
                sec_err = (areg & 32'h7F800000) == 32'h7F800000;
                sec_known = 1'b1;
            end
            SEC_LDINF: begin
                // T425 software-floating support, not an FPU operation:
                // ACWG 7.11.3; t414b.occ 2063–2067. Push +infinity.
                sec_c = breg; sec_b = areg; sec_a = 32'h7F800000;
                sec_known = 1'b1;
            end
            SEC_FPTESTERR: begin
                // T425 loads TRUE; T805 pushes !FP_Error and clears it at
                // commit (ACWG p157). Neither form changes CPU Error.
                sec_c = breg; sec_b = areg;
                sec_a = ((INCLUDE_T805_FPU != 0) && fp_error_r) ? 32'd0 : 32'd1;
                sec_known = 1'b1;
            end
            SEC_FPCHKERR: begin
                // ACWG p157: sticky propagation, without clearing FP_Error.
                if (INCLUDE_T805_FPU != 0) begin
                    sec_err = fp_error_r;
                    sec_known = 1'b1;
                end
            end
            SEC_FPENTRY: begin
                // ACWG pp152-153/157: rounding and error controls consume A;
                // retain C as a deterministic value in its undefined slot.
                if ((INCLUDE_T805_FPU != 0) &&
                    ((areg == 32'h23) || (areg == 32'h9C) || (areg == 32'h22) ||
                     (areg == 32'h01) ||
                     ((areg == 32'h02) && fp_sqrt_active_r &&
                      (fp_sqrt_steps_r < (fp_sqrt_double_r ? 3'd5 : 3'd2))) ||
                     (areg == 32'h06) || (areg == 32'h04) || (areg == 32'h05) ||
                     (fp_numeric_entry(areg) &&
                      ((areg != 32'h03) || (fp_sqrt_active_r &&
                       (fp_sqrt_steps_r == (fp_sqrt_double_r ? 3'd5 : 3'd2)))) &&
                      ((areg != 32'h07) || !fp_double[0]) &&
                      (((areg != 32'h08) && (areg != 32'h0D)) || fp_double[0])))) begin
                    sec_a = breg; sec_b = creg;
                    sec_known = 1'b1;
                end
            end
            SEC_FPADD, SEC_FPSUB, SEC_FPMUL, SEC_FPDIV: begin
                if ((INCLUDE_T805_FPU != 0) && (fp_double[0] == fp_double[1])) sec_known = 1'b1;
            end
            SEC_FPREMFIRST, SEC_FPREMSTEP: begin
                if ((INCLUDE_T805_FPU != 0) &&
                    ((op_now == SEC_FPREMSTEP) ? fp_rem_active_r : (fp_double[0] == fp_double[1]))) begin
                    sec_known = 1'b1;
                    sec_a = 32'd0; sec_b = areg; sec_c = breg;
                end
            end
            SEC_FPINT, SEC_FPRTOI32: begin
                if (INCLUDE_T805_FPU != 0) sec_known = 1'b1;
            end
            SEC_FPI32TOR32, SEC_FPI32TOR64, SEC_FPB32TOR64: begin
                if ((INCLUDE_T805_FPU != 0) && (areg[1:0] == 0)) sec_known = 1'b1;
            end
            SEC_FPLDNLADDSN, SEC_FPLDNLADDDB, SEC_FPLDNLMULSN, SEC_FPLDNLMULDB: begin
                if ((INCLUDE_T805_FPU != 0) && (areg[1:0] == 0) &&
                    (fp_double[0] == fp_double_op(op_now))) sec_known = 1'b1;
            end
            SEC_FPSTNLI32: begin
                if ((INCLUDE_T805_FPU != 0) && (areg[1:0] == 0)) sec_known = 1'b1;
            end
            SEC_FPLDNLSN, SEC_FPLDNLDB, SEC_FPLDNLSNI, SEC_FPLDNLDBI: begin
                // Memory moves are CPU-owned and blocking during bring-up.
                // Only word alignment is defined, even for binary64.
                if ((INCLUDE_T805_FPU != 0) && (fp_decode_addr[1:0] == 2'd0))
                    sec_known = 1'b1;
            end
            SEC_FPSTNLSN, SEC_FPSTNLDB: begin
                // Silicon does not check precision; mismatches are undefined.
                // The initial implementation rejects them before any write.
                if ((INCLUDE_T805_FPU != 0) && (areg[1:0] == 2'd0) &&
                    (fp_double[0] == fp_double_op(op_now)))
                    sec_known = 1'b1;
            end
            SEC_FPLDZEROSN, SEC_FPLDZERODB, SEC_FPDUP, SEC_FPREV: begin
                if (INCLUDE_T805_FPU != 0) sec_known = 1'b1;
            end
            SEC_FPGT, SEC_FPEQ, SEC_FPORDERED, SEC_FPNAN, SEC_FPNOTFINITE: begin
                // Unequal lengths are undefined for gt/eq; reject explicitly.
                if ((INCLUDE_T805_FPU != 0) &&
                    (((op_now != SEC_FPGT) && (op_now != SEC_FPEQ)) ||
                     (fp_double[0] == fp_double[1]))) begin
                    sec_known = 1'b1;
                    sec_c = breg; sec_b = areg;
                    case (op_now)
                        SEC_FPGT: sec_a = {31'd0, fp_greater};
                        SEC_FPEQ: sec_a = {31'd0, fp_equal};
                        SEC_FPORDERED: sec_a = {31'd0, !(fp_nan(fp_fa, fp_double[0]) || fp_nan(fp_fb, fp_double[1]))};
                        SEC_FPNAN: sec_a = {31'd0, fp_nan(fp_fa, fp_double[0])};
                        default: sec_a = {31'd0, fp_not_finite(fp_fa, fp_double[0])};
                    endcase
                end
            end
            SEC_LDDEVID: begin
                // lddevid: push the product identity (t425.pdf table 11.10).
                // The T425 is allocated identities 0..9 (table 11.3); the
                // exact value is the DEVICE_ID parameter.
                sec_c = breg; sec_b = areg; sec_a = DEVICE_ID;
                sec_known = 1'b1;
            end
            SEC_LDMEMSTARTVAL: begin
                // ldmemstartval: push MemStart = #80000070, the first user
                // memory word (t425.pdf 4 and table 11.10).
                sec_c = breg; sec_b = areg; sec_a = MEM_START;
                sec_known = 1'b1;
            end
            SEC_START: begin
                // start: no register change; routed in StDecode (4'hF) to the
                // one-cycle soft-reset hold.
                sec_known = 1'b1;
            end
            SEC_DUP: begin
                // dup (0x5A): C:=B, B:=A, A unchanged (ACWG F.4).
                if (INCLUDE_T800_OPS != 0) begin
                    sec_c = breg; sec_b = areg; sec_a = areg; sec_known = 1'b1;
                end
            end
            SEC_POP: begin
                // pop (0x79): A:=B, B:=C, C:=old A (tn61 spec). T425, not
                // gated by INCLUDE_T800_OPS.
                sec_a = breg; sec_b = creg; sec_c = areg; sec_known = 1'b1;
            end
            SEC_WSUBDB: begin
                // wsubdb (0x81): A := A + 8*B, B := C (ACWG F.4).
                if (INCLUDE_T800_OPS != 0) begin
                    sec_a = areg + (breg << 3); sec_b = creg; sec_known = 1'b1;
                end
            end
            SEC_CRCWORD: begin
                // crcword (0x74): A:=CRC, B:=generator (old C), C:=CRC
                // (ACWG 8.2/F.4; pahihu p.c 0x74).
                if (INCLUDE_T800_OPS != 0) begin
                    sec_a = crc_result;
                    sec_b = creg; sec_c = sec_a; sec_known = 1'b1;
                end
            end
            SEC_CRCBYTE: begin
                // crcbyte (0x75): CRC of the top (most significant) byte.
                if (INCLUDE_T800_OPS != 0) begin
                    sec_a = crc_result;
                    sec_b = creg; sec_c = sec_a; sec_known = 1'b1;
                end
            end
            SEC_BITCNT: begin
                // bitcnt (0x76): A := B + set-bit count of A, B := C
                // (ACWG F.4; C unchanged, matching pahihu).
                if (INCLUDE_T800_OPS != 0) begin
                    sec_a = ((BITCNT_ALGORITHM == BITCOUNTER_SERIAL) && (areg == 32'd0)) ?
                            breg : bitcnt_result;
                    sec_b = creg; sec_known = 1'b1;
                end
            end
            SEC_BITREVWORD: begin
                // bitrevword (0x77): A := reverse32(A); B/C unchanged.
                if (INCLUDE_T800_OPS != 0) begin
                    sec_a = rev32(areg); sec_known = 1'b1;
                end
            end
            SEC_BITREVNBITS: begin
                // bitrevnbits (0x78): A := bottom Areg bits of Breg reversed,
                // B := C. n>32 undefined -> pahihu's Bruestle convention.
                if (INCLUDE_T800_OPS != 0) begin
                    if (areg == 32'h0)
                        sec_a = 32'h0;
                    else if (areg <= 32'h20)
                        sec_a = rev32(breg) >> (6'd32 - areg[5:0]);
                    else if (areg >= 32'h40)
                        sec_a = 32'h0;
                    else
                        sec_a = rev32(breg) << (areg[5:0] - 6'd32);
                    sec_b = creg; sec_known = 1'b1;
                end
            end
            SEC_MOVE2DINIT, SEC_MOVE2DALL, SEC_MOVE2DNZ, SEC_MOVE2DZ: begin
                // 2D block move (ACWG D.5.1/F.4): routed to the StM2d* FSM.
                // A/B/C unchanged; gated so the opcodes stay unimplemented
                // (sec_known low -> StError) when INCLUDE_T800_OPS=0.
                if (INCLUDE_T800_OPS != 0) sec_known = 1'b1;
            end
            SEC_TESTPRANAL: begin
                // testpranal (0x2A): C:=B, B:=A, A:= analysed ? 1 : 0
                // (t414b.occ 1921-1931). "Analysed" means the Analyse pin was
                // asserted at reset (analysed_r) or is asserted now.
                sec_c = breg; sec_b = areg;
                sec_a = (analysed_r | analyse_i) ? 32'd1 : 32'd0;
                sec_known = 1'b1;
            end
            SEC_TESTLDS: begin
                // testlds (0x23): C:=B, B:=A, A:=StatusReg. Gated so the
                // opcode stays unimplemented (sec_known low -> StError) when
                // the test group is compiled out.
                if (INCLUDE_TEST_OPS != 0) begin
                    // Raw J0 flag readback observed in TVS2 status: this
                    // maps the separate flag, not scheduler control bits.
                    sec_c = breg; sec_b = areg;
                    sec_a = status_reg | (j0break_r ? 32'h7F800000 : 32'd0);
                    sec_known = 1'b1;
                end
            end
            SEC_TESTLDE: begin
                // testlde (0x24): C:=B, B:=A, A:=Ereg.
                if (INCLUDE_TEST_OPS != 0) begin
                    sec_c = breg; sec_b = areg; sec_a = ereg_r;
                    sec_known = 1'b1;
                end
            end
            SEC_TESTLDD: begin
                // testldd (0x25): C:=B, B:=A, A:=Dreg.
                if (INCLUDE_TEST_OPS != 0) begin
                    sec_c = breg; sec_b = areg; sec_a = dreg_r;
                    sec_known = 1'b1;
                end
            end
            SEC_TESTSTS, SEC_TESTSTE, SEC_TESTSTD: begin
                // teststs/ste/std (0x26..0x28): reg:=A, A:=B, B:=C (C
                // unchanged). Stack effect is the generic pop; the register
                // write happens in the commit block.
                if (INCLUDE_TEST_OPS != 0) begin
                    sec_a = breg; sec_b = creg; sec_known = 1'b1;
                end
            end
            SEC_TESTHARDCHAN: begin
                // testhardchan (0x2D): routed to the StThc0..2 FSM, which
                // reads the selected channel's DBuff and pushes BReg.
                if (INCLUDE_TEST_OPS != 0) sec_known = 1'b1;
            end
            SEC_TESTJ0BREAK: begin
                // testj0break (0xB4): push the EnableJ0Break flag (tn61).
                sec_c = breg; sec_b = areg;
                sec_a = j0break_r ? 32'd1 : 32'd0;
                sec_known = 1'b1;
            end
            SEC_CLRJ0BREAK, SEC_SETJ0BREAK,
            SEC_TIMERDISABLEH, SEC_TIMERDISABLEL,
            SEC_TIMERENABLEH, SEC_TIMERENABLEL: begin
                // flag-only ops: stack unchanged, effect applied in commit.
                sec_known = 1'b1;
            end
            SEC_SAVEH, SEC_SAVEL: begin
                // routed: StSaveQ1/StSaveQ2 write the two queue words and pop.
                sec_known = 1'b1;
            end
            SEC_BREAK: begin
                // routed: StBreak0..3 context swap above MemStart.
                sec_known = 1'b1;
            end
            SEC_LDTIMER: begin
                // ldtimer: push the current priority's clock
                sec_c = breg; sec_b = areg; sec_a = clk_now;
                sec_known = 1'b1;
            end
            SEC_STTIMER: begin
                // sttimer: both clocks := A (done in the commit); A:=B, B:=C
                sec_c = creg; sec_b = creg; sec_a = breg;
                sec_known = 1'b1;
            end
            SEC_TIN: sec_known = 1'b1;     // routed: insert FSM or generic skip
            SEC_ALT: sec_known = 1'b1;     // routed: single State.s write
            SEC_TALT: sec_known = 1'b1;    // routed: StTalt2/3 two writes
            SEC_ALTWT: sec_known = 1'b1;   // routed: StAltwt2..4
            SEC_ALTEND: sec_known = 1'b1;  // routed: StAltend2 (jump)
            SEC_ENBS: sec_known = 1'b1;    // routed: conditional State.s write
            SEC_DISS: begin
                // diss: B := C always; A comes from the FSM path or 0
                sec_b = creg;
                if (breg == 32'h0) sec_a = 32'h0;   // disabled guard: A := 0
                sec_known = 1'b1;
            end
            SEC_TALTWT: sec_known = 1'b1;  // routed: StTaltwt* family
            SEC_ENBT: sec_known = 1'b1;    // routed: StEnbt* family (B := C)
            SEC_DIST: begin
                // dist: B == 0 -> A := 0; other paths computed in the FSM
                if (breg == 32'h0) sec_a = 32'h0;
                sec_known = 1'b1;
            end
            SEC_ENBC: begin
                sec_b = creg;              // B := C (epilogue, all paths)
                sec_known = 1'b1;
            end
            SEC_DISC: begin
                // disc: B == 0 -> A := FALSE (B/C unchanged); other paths FSM
                if (breg == 32'h0) sec_a = 32'h0;
                sec_known = 1'b1;
            end
            SEC_IN:     sec_known = 1'b1;  // routed: StChanW..StChRun
            SEC_OUT:    sec_known = 1'b1;  // routed: StChanW..StChRun
            SEC_OUTWORD: sec_known = 1'b1; // routed: W[0] write + StChanW
            SEC_OUTBYTE: sec_known = 1'b1; // routed: W[0] write + StChanW
            SEC_RESETCH: sec_known = 1'b1; // routed: StRst2
            default: sec_known = 1'b0;
        endcase
        // T805 section 12.10 lists these software-floating helpers as
        // T400/T425-only. Reject before any routed memory access or commit.
        if ((INCLUDE_T805_FPU != 0) &&
            ((op_now == SEC_UNPACKSN) || (op_now == SEC_POSTNORMSN) ||
             (op_now == SEC_ROUNDSN) || (op_now == SEC_LDINF) ||
             (op_now == SEC_CFLERR)))
            sec_known = 1'b0;
    end

    // Deferred results never alter architectural operands or Error before
    // the timing commit. Elapsed is inclusive from accepted final decode.
    reg [31:0] pad_a_r, pad_b_r, pad_c_r;
    reg pad_set_error_r, pad_clear_error_r;
    // Scheduler opcode occupancy uses accepted final byte -> successor BYTE,
    // including refill. Recovered Rev C paths are documented in verification.
    // Asynchronous Run callers never arm this helper. Architectural retirement
    // metadata stays in its registers until the single delayed
    // commit; scheduler switches themselves still produce no trace record.
    reg sched_live_r, sched_done_r, sched_retire_pending_r, sched_end_r;
    reg sched_analyse_r, sched_point_r, sched_pri_r;
    reg [31:0] sched_iptr_r, sched_wdesc_r;
    reg [5:0] sched_elapsed_r, sched_target_r;
    reg [7:0] sched_idle_next_r;
    reg endp_fast_r, snp_fast_r;
    reg [1:0] sched_resume_r; // 1: MOVE, 2: TimeIns, 3: TimeDel
    reg [7:0] sched_resume_next_r;
    reg sched_move_entry_r;
    wire sched_hold_decode = sched_live_r && sched_done_r && sched_retire_pending_r;
    function sched_internal(input [31:0] addr);
        sched_internal = (addr >= MEM_START) && (addr < INT_END);
    endfunction
    wire sched_clean = (status_reg & 32'h7FFFFF7F) == 32'h0;
    wire sched_opcode = (dfn == 4'hF) &&
        ((op_now == SEC_RUNP) || (op_now == SEC_STARTP) ||
         (op_now == SEC_STOPP) || (op_now == SEC_ENDP));
    wire sched_enqueue = (op_now == SEC_STARTP && (!pri || wptr != NOT_PROCESS)) ||
        (op_now == SEC_RUNP && (!pri || (areg[0] && wptr != NOT_PROCESS)));
    wire sched_queue_level = op_now == SEC_STARTP ? pri : areg[0];
    wire [31:0] sched_queue_front = sched_queue_level ? fptr1 : fptr0;
    wire [31:0] sched_queue_back = sched_queue_level ? bptr1 : bptr0;
    wire [31:0] sched_own_front = pri ? fptr1 : fptr0;
    wire sched_arm = (ACCURATE_INSTRUCTION_TIMING != 0) && sched_opcode &&
        sched_clean && sched_internal(pc_now) && sched_internal(next_now) &&
        eng_idle && !portA_busy &&
        ((op_now != SEC_ENDP) || (sched_internal(areg) && sched_internal(areg + 32'd4))) &&
        ((op_now != SEC_STOPP) || sched_internal(wptr - 32'd4)) &&
        (!(op_now == SEC_STARTP || op_now == SEC_RUNP) ||
         (sched_enqueue && (op_now != SEC_STARTP || sched_internal(areg - 32'd4))) ||
         sched_internal((areg & 32'hFFFFFFFE) - 32'd4)) &&
        (!sched_enqueue || sched_queue_front == NOT_PROCESS ||
         sched_internal(sched_queue_back - 32'd8)) &&
        (!(op_now == SEC_STOPP || op_now == SEC_ENDP) ||
         sched_own_front == NOT_PROCESS ||
         (sched_internal(sched_own_front - 32'd4) && sched_internal(sched_own_front - 32'd8)));
    task sched_defer_retirement;
        input finished;
        begin
            if (sched_live_r || ((state == StDecode) && sched_arm)) begin
                retire_valid_r <= 1'b0;
                sched_retire_pending_r <= 1'b1;
                sched_done_r <= finished;
            end
        end
    endtask
    // Preserve an Analyse pulse at the original descheduling instruction,
    // even when its commit is deferred until after the dispatcher finishes.
    task sched_emit_retirement;
        input emit;
        begin
            retire_valid_r <= emit;
            sched_live_r <= 1'b0; sched_retire_pending_r <= 1'b0; sched_done_r <= 1'b0;
            if (emit && sched_point_r && (sched_analyse_r || analyse_i)) begin
                analyse_halt_r <= 1'b1;
                sched_analyse_r <= 1'b1;
                analysed_r <= 1'b1;
                halt_snapshot_valid_r <= 1'b1;
                analyse_iptr_r <= ((state == StRead) && endp_phase) ? body_rdata :
                    ((state == StActR) && act_from_op) ? body_rdata : sched_iptr_r;
                analyse_wdesc_r <= ((state == StRead) && endp_phase) ?
                    (areg | {31'b0, sched_pri_r}) :
                    ((state == StActR) && act_from_op) ? wdesc : sched_wdesc_r;
            end
        end
    endtask
    task sched_enter_idle;
        input [7:0] destination;
        begin
            if (sched_live_r) begin
                sched_idle_next_r <= destination;
                state <= StSchedIdlePad;
            end else state <= destination;
        end
    endtask
    reg [6:0] timing_elapsed_r, timing_target_r;
    reg [6:0] timed_sec_target;
    reg timed_sec_blocks_prefetch;
    wire [31:0] prod_magnitude = areg[31] ? -areg : areg;
    wire [6:0] testerr_cycles = status_reg[31] ? 7'd3 : 7'd2;
    // Reference timing pads some instructions that ordinarily retire in decode.
    // Classify those instructions alongside their cycle counts so prefetch
    // ignores the timing arithmetic for instructions that already leave decode.
    always @* begin
        timed_sec_target = 7'd1;
        timed_sec_blocks_prefetch = 1'b0;
        case (op_now)
            SEC_GT, SEC_LADD, SEC_LSUB, SEC_CSUB0, SEC_TESTJ0BREAK: begin
                timed_sec_target = 7'd2;
                timed_sec_blocks_prefetch = 1'b1;
            end
            SEC_TIMERENABLEH, SEC_TIMERENABLEL: begin
                timed_sec_target = 7'd6;
                timed_sec_blocks_prefetch = 1'b1;
            end
            SEC_LSUM, SEC_LDIFF, SEC_CCNT1: begin
                timed_sec_target = 7'd3;
                timed_sec_blocks_prefetch = 1'b1;
            end
            SEC_TESTERR: begin
                timed_sec_target = testerr_cycles;
                // Preserve the original prefetch decision for an unknown Error bit.
                timed_sec_blocks_prefetch = testerr_cycles > 7'd1;
            end
            SEC_MUL: timed_sec_target = 7'd38;
            SEC_LMUL: timed_sec_target = 7'd33;
            SEC_FMUL: timed_sec_target = 7'd35; // rounding branch chosen at result
            SEC_PROD: timed_sec_target = (areg == 32'd0) ? 7'd3 :
                ({1'b0, msb64({32'd0, prod_magnitude})} + (areg[31] ? 7'd5 : 7'd4));
            SEC_DIVX: timed_sec_target = 7'd39;
            SEC_REMX: timed_sec_target = 7'd37;
            SEC_LDIVX: timed_sec_target = 7'd35;
            SEC_LSHL, SEC_LSHR: if ((SHIFT_ALGORITHM == SHIFTER_SERIAL) && (areg <= 32'd64))
                timed_sec_target = areg[6:0] < 7'd32 ? areg[6:0] + 7'd3 : areg[6:0] - 7'd28;
            SEC_BITREVWORD: begin
                if (INCLUDE_T800_OPS != 0) begin
                    timed_sec_target = 7'd36;
                    timed_sec_blocks_prefetch = 1'b1;
                end
            end
            SEC_BITREVNBITS: begin
                if ((INCLUDE_T800_OPS != 0) && (areg <= 32'd32)) begin
                    timed_sec_target = areg[6:0] + 7'd4;
                    timed_sec_blocks_prefetch = 1'b1;
                end
            end
            default: timed_sec_target = 7'd1;
        endcase
    end
    wire [6:0] timed_mul_target = (exe_op == SEC_FMUL) ?
        (fmul_round ? 7'd40 : 7'd35) : timing_target_r;
    wire [31:0] timed_mul_a = (exe_op == SEC_FMUL) ? fmul_result : mul_product[31:0];
    wire [31:0] timed_mul_b = (exe_op == SEC_LMUL) ? mul_product[63:32] : creg;
    wire [31:0] timed_mul_c = (exe_op == SEC_LMUL) ? mul_product[63:32] :
        ((exe_op == SEC_FMUL) ? fmul_floor : creg);
    wire timed_mul_error = ((exe_op == SEC_FMUL) && fmul_overflow) ||
        ((exe_op == SEC_MUL) && (mul_signed_hi != (mul_product[31] ? 32'hFFFFFFFF : 32'd0)));
    wire [31:0] timed_div_a = (exe_op == SEC_LDIVX) ?
        (div_err_r ? breg : div_q[31:0]) :
        (div_err_r ? ((exe_op == SEC_DIVX) ? areg : breg) :
         ((exe_op == SEC_DIVX) ? (div_sign_q ? -div_q[31:0] : div_q[31:0]) :
                                (div_sign_b ? -div_r : div_r)));
    wire [31:0] timed_div_b = (exe_op == SEC_LDIVX) && !div_err_r ? div_r : creg;
    wire [31:0] timed_div_c = div_err_r ? creg :
        ((exe_op == SEC_DIVX) ? div_tail : div_r);

    // latched values (for multi-cycle exec paths)
    wire [31:0] tgt_latch = exe_next + exe_op;
    // lend: loop-body entry = next-instruction address - Areg (byte stride)
    wire [31:0] lend_target = exe_next - areg;
    // altend: guard dispatch = next-instruction address + selected offset
    wire [31:0] altend_target = exe_next + body_rdata;

    // ------------------------------------------------------------------
    // Fetch-ahead prefetch control (pipelined-core M1). A background read of
    // the sequential successor word (ibase + 4) overlaps with decode and is
    // adopted at the word boundary, hiding the 2-cycle block-RAM fetch. The
    // buffer is speculative: mem_pf marks its bus transfer so body_en and the
    // memory sequencer keep it separate from the architectural path, it never
    // gates body_en, never arms a write and never emits a trace record.
    wire [31:0] pf_next_addr = ibase + 32'd4;          // successor word
    // M3 branch-target prefetch. Detect a taken direct control transfer in
    // decode and compute its target with the FSM's own arithmetic (tgt_now for
    // j/cj; A for gcall): no re-derivation. `j` is excluded when the j0-break
    // or the low-priority timeslice sub-case takes over (they do not redirect
    // to the target); `cj` only when taken (A == 0); gcall (opr 0x06) targets
    // A. Native CALL can issue a separate target read during its frame stores.
    wire [31:0] br_target = (dfn == 4'hF) ? areg : tgt_now;
    wire        dec_br    = (state == StDecode) && dec_op_ok &&
        ( ((dfn == 4'h0) && !((op_now == 32'h0) && j0break_r) &&
             !(pri && (slice_count_r >= 2'd2)))             ||  // direct j
          ((dfn == 4'hA) && (areg == 32'h0))                ||  // taken cj
          ((dfn == 4'hF) && (op_now == SEC_GCALL)) );           // gcall
    wire [31:0] br_word   = br_target & 32'hFFFFFFFC;
    // The sequential prefetch would occupy the single memory port for the two
    // cycles starting on its issue cycle. If the *next decoded byte* in this
    // same word is a control-transfer opcode, that prefetch would still be in
    // flight when the transfer is decoded and would block the branch-target
    // prefetch (the 4.00-cycle self-branch case: `nfix 0; j -2`, where the
    // nfix decode otherwise steals the port the j decode needs). Suppress the
    // sequential prefetch whenever the remainder of the current word contains
    // a transfer opcode (j dfn 0, cj dfn A, call dfn 9, gcall dfn F/06). The
    // speculative prefetch is always safe to skip; a transfer at byte 0 of a
    // word is unaffected (its word was prefetched/fetched at the boundary).
    wire [7:0]  wb1 = ireg[15: 8];
    wire [7:0]  wb2 = ireg[23:16];
    wire [7:0]  wb3 = ireg[31:24];
    wire        xb1 = (wb1[7:4]==4'h0)||(wb1[7:4]==4'hA)||(wb1[7:4]==4'h9)||
                      ((wb1[7:4]==4'hF)&&(wb1[3:0]==4'h6));
    wire        xb2 = (wb2[7:4]==4'h0)||(wb2[7:4]==4'hA)||(wb2[7:4]==4'h9)||
                      ((wb2[7:4]==4'hF)&&(wb2[3:0]==4'h6));
    wire        xb3 = (wb3[7:4]==4'h0)||(wb3[7:4]==4'hA)||(wb3[7:4]==4'h9)||
                      ((wb3[7:4]==4'hF)&&(wb3[3:0]==4'h6));
    wire        seq_pf_suppress =
        ((ibyte == 2'd0) && (xb1 || xb2 || xb3)) ||
        ((ibyte == 2'd1) && (xb2 || xb3)) ||
        ((ibyte == 2'd2) && xb3);
    // The address this cycle's background prefetch would read: the branch
    // target when this is a taken transfer, else the sequential successor.
    // A delayed branch adopting a completed target frees port B. If its
    // first byte is a prefix at byte3, fetch the successor on that same edge.
    wire branch_tail_pf = (state == StFetch) && br_pf && !mem_busy &&
        pf_valid && (pf_addr == fetch_addr) && (fetch_ibyte == 2'd3) &&
        ((pf_word[31:28] == 4'h2) || (pf_word[31:28] == 4'h6));
    // The final fast CALL store selects the fetch address independently of
    // Port B acceptance. The interlocks below still own the request strobe.
    wire call_pf_window = (ACCURATE_INSTRUCTION_TIMING == 0) &&
                          (state == StCallFast) && (call_idx == 2'd2);
    wire [31:0] call_target_word = tgt_latch & 32'hFFFFFFFC;
    wire [31:0] pf_issue_addr = call_pf_window ? call_target_word :
                               branch_tail_pf ? pf_addr + 32'd4 :
                               dec_br ? br_word : pf_next_addr;
    // Speculate only into internal user RAM. External reads can have side
    // effects or wait forever, even when this successor is never consumed.
    // Demand fetch still reaches external memory through the normal route.
    wire        pf_addr_ok   = (pf_issue_addr >= MEM_START) &&
                              (pf_issue_addr < INT_END);
    // Secondary opcodes that leave StDecode for another state (RAM access,
    // iterative unit, scheduler, timer, channel, 2D move). A prefetch is only
    // issued on a decode cycle whose instruction stays in StDecode and does
    // not touch the bus, so it can never race a foreground transfer for the
    // single-outstanding memory port. Conservative: an opcode listed here
    // simply skips the prefetch that cycle.
    wire sec_routes =
        ((ACCURATE_INSTRUCTION_TIMING != 0) && timed_sec_blocks_prefetch) ||
        ((BITCNT_ALGORITHM == BITCOUNTER_SERIAL) && (INCLUDE_T800_OPS != 0) &&
         (areg != 32'd0) && (op_now == SEC_BITCNT)) ||
        ((NORM_ALGORITHM == NORMALIZER_SERIAL) && (op_now == SEC_NORM)) ||
        ((CRC_ALGORITHM == CRC_SERIAL) && (INCLUDE_T800_OPS != 0) &&
         ((op_now == SEC_CRCWORD) || (op_now == SEC_CRCBYTE))) ||
        ((SHIFT_ALGORITHM == SHIFTER_SERIAL) &&
         ((op_now == SEC_SHL) || (op_now == SEC_SHR) ||
          (lshift_ok && ((op_now == SEC_LSHL) || (op_now == SEC_LSHR))))) ||
        (op_now == SEC_LDPI)    || (op_now == SEC_GAJW)   ||
        (op_now == SEC_GCALL)   || (op_now == SEC_RET)    ||
        (op_now == SEC_POSTNORMSN) ||
        ((INCLUDE_T805_FPU != 0) && (fp_load_op(op_now) || fp_store_op(op_now) ||
          fp_binary_op(op_now) || (op_now == SEC_FPINT) || (op_now == SEC_FPRTOI32) ||
          (op_now == SEC_FPREMFIRST) || (op_now == SEC_FPREMSTEP) ||
          ((op_now == SEC_FPENTRY) && fp_numeric_entry(areg)))) ||
        (op_now == SEC_LB)      || (op_now == SEC_SB)     ||
        (op_now == SEC_DIVX)    || (op_now == SEC_REMX)   ||
        (op_now == SEC_LDIVX)   || (op_now == SEC_MOVE)   ||
        (op_now == SEC_MUL)     || (op_now == SEC_PROD)   ||
        (op_now == SEC_FMUL)    ||
        (op_now == SEC_LMUL)    || (op_now == SEC_STARTP) ||
        (op_now == SEC_ENDP)    || (op_now == SEC_LEND)   ||
        (op_now == SEC_RUNP)    || (op_now == SEC_STOPP)  ||
        (op_now == SEC_STOPERR) || (op_now == SEC_START)  ||
        (op_now == SEC_SAVEH)   || (op_now == SEC_SAVEL)  ||
        (op_now == SEC_BREAK)   || (op_now == SEC_TIN)    ||
        (op_now == SEC_ALT)     || (op_now == SEC_TALT)   ||
        (op_now == SEC_ALTWT)   || (op_now == SEC_ALTEND) ||
        (op_now == SEC_ENBS)    || (op_now == SEC_DISS)   ||
        (op_now == SEC_TALTWT) ||
        (op_now == SEC_ENBT)    || (op_now == SEC_DIST)   ||
        (op_now == SEC_IN)      || (op_now == SEC_OUT)    ||
        (op_now == SEC_OUTWORD) || (op_now == SEC_OUTBYTE)||
        (op_now == SEC_RESETCH) || (op_now == SEC_ENBC)   ||
        (op_now == SEC_DISC)    || (op_now == SEC_MOVE2DINIT) ||
        (op_now == SEC_MOVE2DALL) || (op_now == SEC_MOVE2DNZ) ||
        (op_now == SEC_MOVE2DZ) || (op_now == SEC_TESTHARDCHAN);
    // The decoded instruction stays in StDecode, touches no memory and does
    // not redirect: the direct register ops, or a secondary that is not one of
    // the routed opcodes above.
    wire dec_reg_only = ecmd_can_step && (state == StDecode) &&
        !fp_issue_blocked && !memory_init_hold_i &&
        !((ACCURATE_INSTRUCTION_TIMING != 0) && (dfn == 4'hC)) &&
        (  (dfn == 4'h1) || (dfn == 4'h2) || (dfn == 4'h4) || (dfn == 4'h5) ||
           (dfn == 4'h6) || (dfn == 4'h8) || (dfn == 4'hB) || (dfn == 4'hC) ||
           ((dfn == 4'hF) && sec_known && !sec_routes) );
    // Same-cycle StDecode stores: adoption is refused for these so a
    // prefetched word is never taken on the very cycle a store could change it
    // (the registered wr_act clear below covers stores in later states).
    wire dec_store = (state == StDecode) &&
        (  (dfn == 4'hD) || (dfn == 4'hE) || (dfn == 4'h9) ||
           ((dfn == 4'hF) &&
            ((op_now == SEC_SB)    || (op_now == SEC_RUNP)    ||
             (op_now == SEC_STOPP) || (op_now == SEC_STOPERR) ||
             (op_now == SEC_ALT)   || (op_now == SEC_ENBS))) );
    // issue a background prefetch this cycle (adoption happens at the boundary).
    // Only when the bus is genuinely idle: `!rd_act && !wr_act` keeps a
    // prefetch from racing (or mis-labelling) an architectural transfer - a
    // commit can arm a read/write one cycle before its transfer starts, and
    // servicing it as a prefetch would drop it. Also suppressed while the link
    // engine is active/busy or has a pending event: the CPU must not put new
    // bus traffic in front of the engine's DMA (FINDINGS F37 - the CPU freezes
    // in StEngPump so the two masters never contend).
    // M2 refill: a pure memory-op word has no register-op decode to issue the
    // successor prefetch, so also issue it on a load's decode. F54/S5: with the
    // fetch prefetch on its own port, this can fire on *any* byte of a load
    // (not just the last), so the successor word is buffered well before the
    // word boundary and the boundary fetch is hidden for every alignment.
    wire dec_load_any = (state == StDecode) &&
                        ((dfn == 4'h7) || (dfn == 4'h3) ||
                         ((dfn == 4'hF) && (op_now == SEC_LB)));

    // S3/F52: the direct register-relative loads (ldl dfn 7 / ldnl dfn 3) issue
    // their read on the coupled port A in the decode cycle, mirroring the S2
    // direct store. dec_ld_ram windows the access to internal user RAM (so the
    // reserved low page keeps the register-bank path); eng_idle mirrors the
    // fast-store engine gate - a one-cycle-earlier access must never overtake an
    // engine DMA write to the same word. eng_idle is shared with the fast-store
    // gate below.
    // Byte loads use A directly. Keep their existing routed timing when the
    // reference-oriented timing profile is selected.
    wire        dec_lb_fast_op = (ACCURATE_INSTRUCTION_TIMING == 0) &&
                                (dfn == 4'hF) && (op_now == SEC_LB);
    wire [31:0] dec_ld_addr = dec_lb_fast_op ? areg :
                             (dfn == 4'h3) ? a_nonloc : a_local;
    wire        dec_ld_ram  = (dec_ld_addr >= MEM_START) && (dec_ld_addr < INT_END);
    wire        eng_idle    = !eng_pump_active_i && !eng_busy_i &&
                              !eng_pend0_valid_i && !eng_pend1_valid_i;
    // A *data*-port (port A) transfer is in flight. A fetch/prefetch owns port B
    // instead, so it does not block the fast load/store; a routed read/write
    // does. F54/S5.
    wire        portA_busy  = mem_busy && !mem_xpf;
    // F54/S5: the fast load/store no longer shares a port with the fetch, so it
    // is gated only by a *data*-port (port A) transfer in flight, not by any
    // mem_busy. A background prefetch (mem_busy && mem_pf) owns port B, leaving
    // port A free. Filled in below (portA_busy); forward-referenced here.
    wire        dec_ld_fast = (state == StDecode) &&
                              ((dfn == 4'h7) || (dfn == 4'h3) || dec_lb_fast_op) &&
                              dec_ld_ram && !portA_busy && eng_idle;

    // F54/S5: also refill on the *fast store* decode. The store's write pulse
    // and the prefetch are on different ports now, so the F48 hazard (a
    // prefetch dropping the store's one-cycle write) no longer applies. A store
    // that targets the very word being prefetched (self-modifying code) must
    // not race the prefetch read, so it is excluded - the boundary then keeps
    // the ordinary StFetch path and stays correct.
    wire [31:0] dec_sw_pf_addr = (dfn == 4'hE) ? a_nonloc : a_local;
    wire        dec_store_fast_pf =
        (state == StDecode) && ((dfn == 4'hD) || (dfn == 4'hE)) &&
        (dec_sw_pf_addr >= MEM_START) && (dec_sw_pf_addr < INT_END) &&
        ((dec_sw_pf_addr & 32'hFFFFFFFC) != pf_next_addr) &&
        !portA_busy && eng_idle;

    wire cj_not_boundary = !rst_i && dec_op_ok && (dfn == 4'hA) &&
                           (areg != 32'd0) && (ibyte == 2'd3);
    wire pf_issue = !iword_dirty_r &&
                    (((((dec_reg_only || dec_load_any) && !seq_pf_suppress) ||
                       dec_store_fast_pf || dec_br || cj_not_boundary) && !pf_valid) ||
                     branch_tail_pf) &&
                    pf_addr_ok && !rd_act && !wr_act && eng_idle;

    // S4/F52, retained as a fallback after F54/S5: normally the successor-word
    // prefetch is already issued on the load's decode (dec_load_any), so
    // pf_valid is set by the boundary and the central adopt handles it. If that
    // prefetch was suppressed (e.g. a transfer opcode follows in the word), a
    // word-boundary fast load re-issues it on its StRead cycle; the following
    // StFetch then adopts it (seq_pf_wait) instead of paying the two-cycle
    // fetch. Internal-RAM only (the fast load is).
    wire        pf_issue_ld = fast_ld_wait && (ibyte == 2'd3) && !pf_valid &&
                              (pf_issue_addr >= MEM_START) &&
                              (pf_issue_addr < INT_END) &&
                              !rd_act && !wr_act && eng_idle;
    wire        pf_any = !memory_init_hold_i && !reset_boot_pending_r &&
                         !boot_entry_pending_r && (pf_issue || pf_issue_ld || call_pf_issue);

    // Precise store invalidation (M2). Moved below (with the fast-store
    // decode) so it can also cover the decode-issued direct store; see the
    // "fast direct store" block.

    // A sequential foreground memory op that reaches the word boundary
    // (ldl/ldnl completing in StRead, stl/stnl in StWrite) continues to the
    // sequential successor, so it may adopt the buffered word exactly like a
    // register op. Direct byte loads also continue sequentially. Other routed
    // secondary reads are excluded; a store that hit pf_addr cleared pf_valid
    // via wr_hits_pf before this boundary is reached.
    wire        dec_mem_seq  = ((state == StRead)  &&
                                ((exe_fn == 4'h7) || (exe_fn == 4'h3) ||
                                 (fast_ld_r && (exe_fn == 4'hF) && (exe_op == SEC_LB)))) ||
                               ((state == StWrite) &&
                                ((exe_fn == 4'hD) || (exe_fn == 4'hE)));

    // ------------------------------------------------------------------
    // ACWG additional (T800) non-FP helpers: bit reverse, population count
    // and the MSB-first CRC recurrence (ACWG 8.2/F.4). Combinational; the
    // datasheet's per-op cycle counts collapse into the single commit record
    // exactly like the iterative mul/div.
    function [31:0] rev32(input [31:0] x);
        integer k;
        begin
            rev32 = 32'h0;
            for (k = 0; k < 32; k = k + 1)
                rev32[k] = x[31 - k];
        end
    endfunction

    // ChanOffset (t414b.occ 986): hard channels are the eight link words at
    // MinInt + 4*hc; (chan - MinInt) >> 2 < 8 selects the hard path
    function [31:0] chan_num(input [31:0] c);
        chan_num = (c - 32'h80000000) >> 2;
    endfunction

    // The 3-bit hard-channel number itself. Only valid once chan_num(c) < 8;
    // returning c[4:2] keeps the width exact (a part-select on the wide
    // chan_num() result is rejected by yosys).
    /* verilator lint_off UNUSEDSIGNAL */
    function [2:0] chan_idx(input [31:0] c);
        chan_idx = c[4:2];
    endfunction
    /* verilator lint_on UNUSEDSIGNAL */

    // reserved low-page decode (stage B1; docs/architecture.md): #80000000..#1C are
    // the eight link channel words (engine register bank), #20..#6F are the
    // Event + scheduler/timer words (core register bank). Both are decoded
    // before memif so a low-page address never reaches mem_bram/mem_ext.
    localparam [31:0] LINK_PAGE_BASE = 32'h80000000;
    localparam [31:0] CORE_PAGE_BASE = 32'h80000020;
    /* verilator lint_off UNUSEDSIGNAL */
    function is_link_adr(input [31:0] a);   // #00..#1C inclusive
        is_link_adr = ((a - LINK_PAGE_BASE) < 32'h20);
    endfunction
    function is_core_adr(input [31:0] a);   // #20..#6F inclusive
        begin
            // Match every byte in the fixed window, including unaligned ones.
            is_core_adr = (a[31:7] == 25'h1000000) && (a[6] || a[5]) &&
                          !(a[6] && a[5] && a[4]);
            // Keep the original four-state arithmetic/compare behavior.
            // synthesis translate_off
`ifndef SYNTHESIS
            if ((^a) === 1'bx)
                is_core_adr = ((a - CORE_PAGE_BASE) < 32'h50);
`endif
            // synthesis translate_on
        end
    endfunction
    /* verilator lint_on UNUSEDSIGNAL */

    // wrap-safe timer compare: true when t1 is LATER than t2 (occam AFTER).
    // Equivalent to signed(t1 - t2) > 0: non-zero and below 2^31 (unsigned).
    function later_than(input [31:0] t1, input [31:0] t2);
        begin
            later_than = ((t1 - t2) != 32'h0) && ((t1 - t2) < 32'h80000000);
        end
    endfunction

    // Queue ordering and expiry share the modulo-2^32 timer order.
    function deadline_reached(input [31:0] now, input [31:0] deadline);
        deadline_reached = (now == deadline) || later_than(now, deadline);
    endfunction


    // Same-edge timer lookahead. Adding one toggles the sign of the
    // modulo difference exactly when all lower bits are one, including
    // 0x7fffffff -> 0x80000000 and 0xffffffff -> 0. No tick is delayed.
    function deadline_reached_tick(input [31:0] now, input [31:0] deadline,
                                   input increment);
        reg [31:0] difference;
        begin
            difference = now - deadline;
            deadline_reached_tick = (~difference[31]) ^
                (increment & (&difference[30:0]));
            // Keep the original four-state arithmetic/compare behavior.
            // synthesis translate_off
`ifndef SYNTHESIS
            if ((^{now, deadline, increment}) === 1'bx)
                deadline_reached_tick = deadline_reached(
                    now + {31'b0, increment}, deadline);
`endif
            // synthesis translate_on
        end
    endfunction

    function [5:0] msb64(input [63:0] v);  // position of the highest set bit
        integer i;
        begin
            msb64 = 6'd0;
            for (i = 0; i < 64; i = i + 1)
                if (v[i]) msb64 = i[5:0];
        end
    endfunction

    // adc signed-overflow
    wire [32:0] adc_sum = {areg[31], areg} + {op_now[31], op_now};
    wire        adc_ovf = adc_sum[32] != adc_sum[31];

    // The last functional control override is sequential word adoption.
    // body_en remains the enclosing step gate.
    wire sequential_fetch_adopt = (((state == StDecode) && dec_op_ok && dec_reg_only && !dec_store) ||
                  dec_mem_seq || store_bd_adopt) &&
                (ibyte == 2'd3) &&
                ((pf_valid && (pf_addr == pf_next_addr)) ||
                 (mem_busy && mem_pf && ready_xfer && (mem_xaddr == pf_next_addr))) &&
                !eng_pump_active_i && !eng_busy_i &&
                !eng_pend0_valid_i && !eng_pend1_valid_i;

    // ---- optional tick synchroniser (SYNC_TICK) --------------------------
    // tick_i may be an asynchronous 1us tick from another clock domain. Two
    // flip-flops bring it into clk_i, and a rising-edge detect turns the
    // (possibly multi-cycle) level into a single-cycle tick_s, so the timer
    // clocks advance exactly once per external tick. Provided clk_i is faster
    // than the tick rate (a processor clock > 1MHz for a 1us tick) no tick is
    // missed and none is counted twice. With SYNC_TICK=0 (tick_i same-domain:
    // fast mode, or a SoC tick divided from clk_i) tick_s is tick_i directly.
    reg tick_meta_r, tick_sync_r, tick_sync_d_r;
    always @(posedge clk_i) begin
        if (rst_i) begin
            tick_meta_r   <= 1'b0;
            tick_sync_r   <= 1'b0;
            tick_sync_d_r <= 1'b0;
        end else begin
            tick_meta_r   <= tick_i;
            tick_sync_r   <= tick_meta_r;
            tick_sync_d_r <= tick_sync_r;
        end
    end
    wire tick_s = (SYNC_TICK != 0) ? (tick_sync_r & ~tick_sync_d_r) : tick_i;

    // exposed timer clocks (raw, without the in-flight tick)
    assign timer_hi_o = clk0_r;
    assign timer_lo_o = clk1_r;

    // start (0x1FF): the soft-reset pulse is presented to t425_top, which
    // forwards it to the link engine's boot re-arm.
    assign start_rst_o = start_rst_r;
    // current priority's clock
    wire [31:0] clk_now  = pri ? clk1_r : clk0_r;

    // Scheduler save/restore uses the combinational CPU bank port when the
    // memory sequencer is idle. A save also waits for any armed write or
    // outstanding link command.
    // Restore starts at SAVE_BASE and advances through up to nine following slots.
    // All values of the four-bit save count also address this fixed bank.
    wire [31:0] sched_save_addr = SAVE_BASE + {26'b0, save_cnt, 2'b00};
    wire sched_bank_idle = !rst_i && !mem_busy;
    // StSnp enters restore only when body_en permits it. It issues no command
    // on that edge, so any completing command clears ecmd_wait_r. An armed
    // write can survive that edge only during prefetch, when body_en requires
    // no write. Neither restore state issues a command or arms a write.
    wire sched_bank_read = sched_bank_idle &&
        ((state == StSnpRst) || (state == StSnpRstN))
        // Preserve the original arbitration for unknown simulation inputs.
        // synthesis translate_off
`ifndef SYNTHESIS
        && (((^{state, rd_addr, rst_i, mem_busy, ram_wr_o,
                ecmd_wait_r, eng_cmd_done_i}) !== 1'bx) ||
            (!ram_wr_o && ecmd_can_step && is_core_adr(rd_addr)))
`endif
        // synthesis translate_on
        ;
    wire sched_bank_save = sched_bank_idle && !ram_wr_o && ecmd_can_step &&
        (state == StSaveW)
        // synthesis translate_off
`ifndef SYNTHESIS
        && (((^save_cnt) !== 1'bx) || is_core_adr(sched_save_addr))
`endif
        // synthesis translate_on
        ;
    wire sched_bank_write = sched_bank_save &&
        ((save_cnt == 4'd0) || (wdesc != (NOT_PROCESS | 32'h1)));
    reg [31:0] sched_save_data;
    always @* begin
        case (save_cnt)
            4'd0: sched_save_data = wdesc;
            4'd1: sched_save_data = timer_live_r ? exe_next :
                                    (mv_resume || m2d_resume) ?
                (fetch_addr | {30'b0, fetch_ibyte}) : (save_fire ? pc_now : exe_next);
            4'd2: sched_save_data = areg;
            4'd3: sched_save_data = breg;
            4'd4: sched_save_data = creg;
            4'd5: sched_save_data = status_reg;
            4'd6: sched_save_data = status_reg[9] ? m2d_col : ereg_r;
            4'd7: sched_save_data = status_reg[9] ? m2d_src : mv_src;
            4'd8: sched_save_data = status_reg[9] ? m2d_dst : mv_dst;
            default: sched_save_data = status_reg[9] ? m2d_rows : mv_len;
        endcase
    end

    // states that drive a RAM read through rd_addr (scheduler and timer
    // states use it for queue-link / save-area / new-Iptr reads). The fast
    // direct load's StRead cycle is excluded: its read already issued on port A
    // in decode, so it must present no rd_act (which would start a second,
    // spurious sequencer transfer and freeze the body that must commit it).
    wire use_rd_addr = !sched_bank_read &&
                       !((state == StRead) && endp_fast_r) &&
                       !((state == StSnpDeq) && snp_fast_r) && (((state == StRead) && !fast_ld_r) ||
                       (state == StSnpRst) ||
                       (state == StSnpRstN) || (state == StSnpDeq) ||
                       ((state == StActR) && !act_fast_r) || (state == StFireB) ||
                       (state == StFireC)  || (state == StFireE) ||
                       (state == StFireG)  || (state == StInsT) ||
                       (state == StInsC)   || (state == StInsG) ||
                       (state == StInsH)   || (state == StAltwt2) ||
                       // TALTWT reads State.s after clearing the selection
                       // word, including when a guard is already Ready.
                       (state == StTaltwt2) ||
                       (state == StTaltwt3) || (state == StTaltwt4) ||
                       (state == StAltend2) || (state == StDiss2) ||
                       (state == StDist2)  || (state == StDist3) ||
                       (state == StDist4)  || (state == StEnbt2) ||
                       (state == StEnbt5)  || (state == StChanW) ||
                       (state == StIo2)    || (state == StEnbc2) ||
                       (state == StDisc2)  || (state == StDisc3) ||
                       (state == StRst2)   || (state == StEngH1) ||
                       (state == StEngH2)  || (state == StRstH0) ||
                       (state == StBreak0) || (state == StBreak1) ||
                       (state == StDistD1) || (state == StDistD2) ||
                       (state == StDistD3) || (state == StDistD4) ||
                       // DeleteFinalStep must read the surviving head's
                       // Time.s before installing the next timer deadline.
                       (state == StDistD5) ||
                       (state == StM2dL0)  || (state == StM2dL1) ||
                       (state == StM2dL2)  || (state == StM2dRes0) ||
                       (state == StM2dRes1));
    // read-address mux (was ram_raddr_o): the registered address the current
    // state consumes
    wire [31:0] rd_addr_mux = use_rd_addr ? rd_addr :
                              (state == StM2dCopy) ? m2d_src :
                              ((state == StMove) || (state == StChCopy)) ? mv_src
                                                                        : fetch_addr;
    // a memory transfer is needed this step: a read (registered address) or
    // an armed write. StFetch is gated by boot_hold (no bus activity while
    // the boot receiver owns RAM) and by br_pf/seq_pf_wait (a prefetch is
    // already in flight for this word); StMove/StChCopy/StM2dCopy only read
    // while copying (a 2D move reads while rows remain).
    // F54/S5: fetch_rd_act is the demand instruction-fetch read; together with
    // pf_any it selects the dedicated fetch port (x_fetch) instead of port A.
    // A marker records intent, not ownership: a completed speculative word
    // can be invalidated by engine activity before StFetch adopts it. Only
    // suppress demand fetch while its matching transfer or buffer survives.
    wire fetch_pf_pending = mem_busy && mem_pf && (mem_xaddr == fetch_addr);
    wire fetch_pf_buffered = pf_valid && (pf_addr == fetch_addr);
    wire fetch_pf_owned = fetch_pf_pending ||
                          ((br_pf || seq_pf_wait) && fetch_pf_buffered);
    wire fetch_rd_act = (state == StFetch && !boot_hold_i &&
                         !reset_boot_pending_r && !boot_entry_pending_r &&
                         !memory_init_hold_i &&
                         !analyse_rom_wait && !fetch_pf_owned);
    wire rd_act = use_rd_addr ||
                  fetch_rd_act ||
                  ((state == StM2dCopy) && (m2d_rows != 32'h0) &&
                   !m2d_word_ok && (m2d_row_pad == 5'd0)) ||
                  (((state == StMove && !mv_word_ok && !sched_move_entry_r) || (state == StChCopy)) &&
                   (mv_len != 32'h0));
    wire wr_act = ram_wr_o;

    wire mem_start   = !rst_i && !mem_busy && (rd_act || wr_act || pf_any);
    wire read_phase  =  mem_busy && !mem_xwr && !mem_gap;
    wire write_phase =  mem_busy &&  mem_xwr;

    // ------------------------------------------------------------------
    // Low-page register transfer view (stage B1). Exactly one transfer is in
    // flight; x_* is the transfer being serviced this cycle (the start
    // address on the request cycle, the latched payload afterwards). A
    // low-page transfer is answered by the engine/core register bank with no
    // ready handshake: a register write is always ready, a register read
    // ready the cycle after it is requested.
    // In native mode, select the speculative address before the Port B
    // strobe. A foreground write owns this address when no read is active.
    // StFetch can consume the live read-data view without a new request.
    // Keep its idle address, except when it adopts a buffered branch word
    // and may issue a tail prefetch. Other consumers use an owned transfer.
    wire select_prefetch_addr = (ACCURATE_INSTRUCTION_TIMING != 0) ? pf_any :
                                !wr_act && ((state != StFetch) || branch_tail_pf);
    wire [31:0] start_addr = rd_act ? rd_addr_mux :
                             select_prefetch_addr ? pf_issue_addr : ram_waddr_o;
    wire [31:0] x_addr  = mem_busy ? mem_xaddr  : start_addr;
    wire        x_wr    = mem_busy ? mem_xwr    : (!rd_act && !pf_any);
    wire [3:0]  x_wbe   = mem_busy ? mem_xwbe   : wr_be_r;
    wire [31:0] x_wdata = mem_busy ? mem_xwdata : ram_wdata_o;
    wire        x_low   = is_link_adr(x_addr) || is_core_adr(x_addr);
    wire        x_req   = (mem_start || mem_busy) && !mem_gap;

    // register read: one-cycle pending-ready after the request
    reg reg_pend;
    always @(posedge clk_i) begin
        if (rst_i) reg_pend <= 1'b0;
        else       reg_pend <= mem_start && x_low && !x_wr;
    end
    // register write: applied on the request cycle, or on the write phase of
    // a read+write step (a repeated write of the same value is harmless)
    wire reg_we = x_low && x_req && x_wr;

    // register read data, combinational from the transfer address
    wire [31:0] core_rdata;
    wire [31:0] reg_rdata = is_link_adr(x_addr) ? cpu_eng_rdata_i : core_rdata;
    wire        reg_ready = (mem_busy && mem_xwr) ? 1'b1 : reg_pend;

    // internal user-RAM window served by the coupled port A (F52). The low
    // page and the external bus are excluded; reg_ready/reg_rdata answer the
    // low-page register banks, the coupled port answers internal user RAM, and
    // the external memif answers everything else.
    wire        x_int = (x_addr >= MEM_START) && (x_addr < INT_END);
    // F54/S5: a transfer is serviced on the dedicated fetch port only when it
    // is a *read* that is an instruction fetch (demand or prefetch). A pending
    // store is combined with the following fetch read (read phase first, then
    // the write phase): the read phase is a fetch, the write phase is CPU data
    // on port A. x_wr distinguishes them.
    wire        x_fetch = (mem_busy ? mem_xpf : (fetch_rd_act || pf_any)) && !x_wr;
    // Completion belongs to the registered transaction, never the live
    // request candidate. Feeding x_addr/x_fetch into ready would close a
    // SELF_TICK loop through body_en, timer guards and prefetch acceptance.
    // Every sequenced transfer completes after its request edge; an idle
    // backend ready therefore cannot advance the FSM or adopt stale data.
    wire        pending_low = is_link_adr(mem_xaddr) || is_core_adr(mem_xaddr);
    wire        pending_int = (mem_xaddr >= MEM_START) && (mem_xaddr < INT_END);
    wire        pending_fetch = mem_xpf && !mem_xwr;
    wire        ready_xfer = mem_busy &&
        (pending_low ? reg_ready :
         (pending_int ? (pending_fetch ? fetch_ram_ready_i : cpu_ram_ready_i)
                      : mem_ready_i));
    wire [31:0] rdata_xfer = x_low ? reg_rdata :
                             (x_int ? (x_fetch ? fetch_ram_rdata_i : cpu_ram_rdata_i)
                                    : mem_rdata_i);

    // Completion-only data view: address and fetch classification belong to
    // the registered transfer, not speculative request acceptance. The bank
    // tap is read-only; the original CPU/engine ports retain all request,
    // write, collision and old-value behaviour. Scheduler fast reads have no
    // sequenced transfer, so select their explicit address separately.
    wire [31:0] completion_bank_addr = sched_bank_read ? rd_addr : mem_xaddr;
    wire [31:0] completion_core_rdata;
    wire [31:0] completion_reg_rdata = is_link_adr(mem_xaddr) ?
        cpu_eng_completion_rdata_i : completion_core_rdata;
    wire [31:0] completion_rdata = pending_low ? completion_reg_rdata :
        (pending_int ? (pending_fetch ? fetch_ram_rdata_i : cpu_ram_rdata_i) :
         mem_rdata_i);

    // the FSM body runs on a cycle with no memory work, or on the cycle that
    // completes the last transfer of a step. A background prefetch (mem_pf)
    // does NOT gate the body: decode continues while it drains, and a
    // foreground transfer simply waits for it (the single-outstanding
    // sequencer cannot start a second transfer); only the architectural
    // transfer participates in body_en.
    wire arch_start = !rst_i && !mem_busy && (rd_act || wr_act);
    wire architectural_read_complete = read_phase && ready_xfer && !mem_wr_pend && !mem_pf;
    wire architectural_write_complete = write_phase && ready_xfer && !mem_pf;
    wire body_en = ecmd_can_step && (((!mem_busy || (mem_busy && mem_pf && !(rd_act || wr_act))) &&
                    !arch_start) || architectural_read_complete || architectural_write_complete);
    wire decode_byte_accept = !rst_i && !start_rst_r && body_en && dec_op_ok;

    // Core quantum pulse (Phase 7). Combinationally asserted for exactly the
    // cycles that advance the timer clocks: a committed instruction (the
    // registered commit pulse), each per-byte block-move / 2D-move step, and
    // each process-running idle iteration. In the default fast mode t425_top
    // feeds this back as tick_i (SELF_TICK=1), so the tick schedule is
    // model-independent; a SoC can also observe it. It reads the timer-clock
    // register only through a comparison (the mid-move preemption test), so
    // tmr_step_o -> tick_i -> clk0_r is a register-bounded path, never a
    // combinational loop.
    //
    // `body_en` is required for exact fast-mode equivalence: the old per-site
    // advance lived inside the FSM body, which only runs on body_en cycles,
    // yet a plain (state==StMove && mv_len!=0) term is high on the memory-wait
    // cycles in between. Keying the now-centralised advance on tick_i alone
    // means tmr_step_o must match the body cycles, so the move terms are
    // gated by body_en.
    //
    // `!hi_timer_due_r` covers the mid-move preemption cycle: there the
    // StMove/StM2dCopy body takes the expiry branch and deliberately does NOT
    // advance the clocks (the golden `_block_move_run` checks
    // `_preempt_pending()` and returns before `_tick_clocks`), so that cycle's
    // pulse must be suppressed or fast mode would over-tick and shift the
    // preemption.
    wire hi_timer_due_r = pri && ten0_r && tint_en0_r && deadline_reached_tick(clk0_r, tnext0_r, 1'b0);
    // Copy checkpoints observe the same high-priority sources as decode.
    wire hi_move_wake = pri && (hi_timer_due_r ||
        (eng_pend0_valid_i && eng_pend0_tok_i != ENG_EVT_FALSE) ||
        (event_pending && !event_pri_r));
    assign tmr_step_o = retire_valid_r |
                        (body_en && ((state == StMove) || (state == StChCopy)) && (mv_len   != 32'h0) &&
                         !hi_move_wake && !pump_required && !sched_move_entry_r) |
                        (body_en && (state == StM2dCopy) && (m2d_rows != 32'h0) &&
                         !hi_move_wake && !pump_required) |
                        (body_en && (state == StIdle));

    wire mv_word_read = !rst_i && body_en && (state == StMoveRd) &&
        !portA_busy && !pump_required && !hi_move_wake;
    // Finish the atomic word even if a wake arrives between read and write.
    // cpu_ram_rdata_i is the registered result of the preceding read edge.
    wire mv_word_write = !rst_i && body_en && (state == StMoveWr) &&
        (|copy_word_be);

    // ---- fast direct store (S2/F52) --------------------------------------
    // The register-relative stl/stnl forms commit in the decode cycle: the
    // coupled store fires here (cpu_ram_fwe_o) and the trace / write-channel
    // pulse is emitted in the StDecode body (stl) or the following StWrite
    // body (stnl, for the datasheet's 2-cycle count). dec_op_ok mirrors the
    // StDecode priority chain so a diverted decode (halt, scheduler, timer,
    // engine event) never commits the store.
    wire dec_op_ok = ecmd_can_step && (state == StDecode) && !sched_hold_decode &&
        !(error_halt_r || analyse_halt_r ||
          (retire_valid_r && analyse_i && retire_deschedules)) &&
        !iword_dirty_r && !status_reg[1] && !status_reg[3] &&
        !memory_init_hold_i && !fp_issue_blocked &&
        !(insn_first && (pump_required ||
            (ten0_r && tint_en0_r && deadline_reached_tick(clk0_r, tnext0_r, tick_s)) ||
            (eng_pend0_valid_i && (eng_pend0_tok_i != ENG_EVT_FALSE)) ||
            (event_pending && !event_pri_r) ||
            (wdesc[0] && ten1_r && tint_en1_r && deadline_reached_tick(clk1_r, tnext1_r, tick_s & (phase_r == 6'h3F))) ||
            (wdesc[0] && eng_pend1_valid_i) ||
            (wdesc[0] && event_pending && event_pri_r)));
    wire        dec_fast_store = dec_op_ok && ((dfn == 4'hD) || (dfn == 4'hE));
    reg fp_job_pending_r, fp_done_pulse_r, fp_async_issue_r;
    reg [31:0] fp_owner_pc_r, fp_owner_op_r, fp_owner_wdesc_r;
    wire fp_issue_blocked = (INCLUDE_T805_FPU != 0) && fp_job_pending_r &&
        (dfn == 4'hF) && fp_state_op(op_now);
    wire fp_decode_numeric = dec_op_ok && (dfn == 4'hF) && sec_known &&
        (fp_binary_op(op_now) || (op_now == SEC_FPINT) || (op_now == SEC_FPRTOI32) ||
         ((op_now == SEC_FPREMFIRST) && !fp_rem_needs_step) || (op_now == SEC_FPREMSTEP) ||
         ((op_now == SEC_FPENTRY) && fp_numeric_entry(areg)));
    wire fp_memory_numeric = (state == StRead) && (exe_fn == 4'hF) &&
        (fp_intload_op(exe_op) || fp_combined_op(exe_op)) &&
        (!fp_two_word_op(exe_op) || fp_mem_second_r);
    wire fp_dispatch = (INCLUDE_T805_FPU != 0) && !rst_i && !start_rst_r &&
        !reset_boot_pending_r && !boot_entry_pending_r && body_en &&
        (fp_decode_numeric || fp_memory_numeric);
    wire [31:0] fp_numeric_opcode = (state == StRead) ? exe_op : op_now;
    wire fp_numeric_sqrt = (fp_numeric_opcode == SEC_FPENTRY) && (areg == 32'h03);
    wire fp_numeric_rem = (fp_numeric_opcode == SEC_FPREMFIRST) || (fp_numeric_opcode == SEC_FPREMSTEP);
    wire fp_numeric_rem_saved = fp_numeric_opcode == SEC_FPREMSTEP;
    wire fp_numeric_combined = fp_combined_op(fp_numeric_opcode);
    wire fp_numeric_intload = fp_intload_op(fp_numeric_opcode);
    wire fp_numeric_arithmetic = fp_binary_op(fp_numeric_opcode) || fp_numeric_combined || fp_numeric_sqrt || fp_numeric_rem ||
        ((fp_numeric_opcode == SEC_FPENTRY) && fp_scale_entry(areg));
    wire [63:0] fp_numeric_a = fp_numeric_sqrt ? fp_sqrt_value_r :
        (fp_numeric_rem_saved ? fp_rem_right_r : (fp_numeric_combined ?
        (fp_two_word_op(fp_numeric_opcode) ? {body_rdata, fp_mem_low_r} : {32'd0,body_rdata}) :
        (fp_numeric_intload ? {32'd0,body_rdata} : fp_fa)));
    wire [63:0] fp_numeric_b = fp_numeric_rem_saved ? fp_rem_left_r :
        (fp_numeric_combined ? fp_fa : fp_fb);
    wire fp_numeric_double = fp_numeric_sqrt ? fp_sqrt_double_r :
        (fp_numeric_rem_saved ? fp_rem_double_r : ((fp_numeric_combined || fp_numeric_intload) ?
        fp_double_op(fp_numeric_opcode) : fp_double[0]));
    reg [2:0] fp_numeric_arith_op;
    reg signed [12:0] fp_numeric_scale;
    reg [3:0] fp_numeric_convert_op;
    always @* begin
        fp_numeric_arith_op = 3'd0;
        fp_numeric_scale = 13'sd0;
        case (fp_numeric_opcode)
            SEC_FPSUB: fp_numeric_arith_op = 3'd1;
            SEC_FPMUL, SEC_FPLDNLMULSN, SEC_FPLDNLMULDB: fp_numeric_arith_op = 3'd2;
            SEC_FPDIV: fp_numeric_arith_op = 3'd3;
            SEC_FPREMFIRST, SEC_FPREMSTEP: fp_numeric_arith_op = 3'd6;
            SEC_FPENTRY: begin
                fp_numeric_arith_op = (areg == 32'h03) ? 3'd5 : 3'd4;
                case (areg)
                    32'h09: fp_numeric_scale = -13'sd32;
                    32'h0A: fp_numeric_scale = 13'sd32;
                    32'h11: fp_numeric_scale = -13'sd1;
                    default: fp_numeric_scale = 13'sd1;
                endcase
            end
            default: begin end
        endcase
        fp_numeric_convert_op = 4'd2;
        if (fp_numeric_intload) fp_numeric_convert_op = 4'd0;
        else if (fp_numeric_opcode == SEC_FPSTNLI32) fp_numeric_convert_op = 4'd6;
        else if (fp_numeric_opcode == SEC_FPRTOI32) fp_numeric_convert_op = 4'd3;
        else if (fp_numeric_opcode == SEC_FPENTRY) begin
            case (areg)
                32'h07,32'h08: fp_numeric_convert_op = 4'd1;
                32'h0B: fp_numeric_convert_op = 4'd8;
                32'h0D: fp_numeric_convert_op = 4'd7;
                32'h0E: fp_numeric_convert_op = 4'd4;
                32'h0F: fp_numeric_convert_op = 4'd5;
                default: begin end
            endcase
        end
    end
    wire fp_numeric_target_double = fp_numeric_intload ? fp_double_op(fp_numeric_opcode) :
        (fp_numeric_sqrt ? fp_sqrt_double_r : (fp_numeric_rem_saved ? fp_rem_double_r :
         (((fp_numeric_opcode == SEC_FPENTRY) && ((areg == 32'h07) || (areg == 32'h08) ||
           (areg == 32'h0D))) ? (areg == 32'h07) : fp_double[0])));
    wire fp_special_handled, fp_special_error, fp_arith_done, fp_arith_overflow;
    wire [63:0] fp_special_result, fp_arith_result, fp_convert_result, fp_arith_quotient, fp_special_quotient;
    wire fp_convert_error, fp_convert_ready;
    wire [63:0] fp_convert_job_result;
    wire fp_convert_job_error;
    wire fp_convert_short = (fp_numeric_opcode == SEC_FPENTRY) &&
        ((areg == 32'h0B) || (areg == 32'h0D));
    reg fp_exec_ready_r, fp_exec_error_r, fp_exec_double_r, fp_exec_pop_r;
    reg [63:0] fp_exec_value_r;
    reg [3:0] fp_exec_stack_r;
    reg fp_exec_extended_r;
    reg fp_exec_rem_r, fp_exec_sqrt_r;
    reg [63:0] fp_exec_quotient_r;
    reg [63:0] fp_exec_extended_value_r;
    // NOROUND uses a raw eight-bit rebias, not the numeric converter's
    // rounding result. Derive its shadow metadata directly from FA.
    wire [7:0] fp_noround_exponent = (fp_fa[62:52] == 0) ? 8'd0 :
        fp_fa[59:52] - 8'd128;
    generate
        if (INCLUDE_T805_FPU != 0) begin : g_fp_numeric
            wire unused_rem_handled, unused_rem_error, unused_arith_busy;
            t805_fp_special special_values (
                .op_i(fp_numeric_arith_op), .a_i(fp_numeric_a), .b_i(fp_numeric_b),
                .double_i(fp_numeric_double), .handled_o(fp_special_handled),
                .result_o(fp_special_result), .error_o(fp_special_error));
            t805_fp_special remainder_special_quotient (
                .op_i(3'd3), .a_i(fp_numeric_a), .b_i(fp_numeric_b),
                .double_i(fp_numeric_double), .handled_o(unused_rem_handled),
                .result_o(fp_special_quotient), .error_o(unused_rem_error));
            t805_fp_convert_datapath #(.PIPELINED(1)) conversions (
                .clk_i(clk_i),
                .rst_i(rst_i || start_rst_r || reset_boot_pending_r || boot_entry_pending_r),
                .start_i(fp_dispatch && !fp_numeric_arithmetic && !fp_convert_short),
                .ready_o(fp_convert_ready),
                .op_i(fp_numeric_convert_op),
                .a_i(fp_fa),
                .integer_data_i(body_rdata),
                .extended_i(fp_extended[0]),
                .extended_data_i(fp_fa_extended),
                .source_double_i(fp_double[0]), .target_double_i(fp_numeric_target_double),
                .unsigned_i(fp_numeric_opcode == SEC_FPB32TOR64), .round_i(fp_round_r),
                .result_o(fp_convert_job_result), .error_o(fp_convert_job_error));
            // Integer stores write at decode; keep only their constant-operation
            // extraction path combinational. ABS and NOROUND have short bypasses.
            wire [63:0] store_result;
            wire unused_store_error;
            t805_fp_convert integer_store (
                .op_i(4'd6), .a_i(fp_fa), .extended_i(fp_extended[0]),
                .extended_data_i(fp_fa_extended), .source_double_i(fp_double[0]),
                .target_double_i(1'b0), .unsigned_i(1'b0), .round_i(2'd0),
                .result_o(store_result), .error_o(unused_store_error));
            assign fp_convert_result = !fp_convert_short ? store_result :
                ((areg == 32'h0B) ? (fp_double[0] ? {1'b0,fp_fa[62:0]} :
                    {33'd0,fp_fa[30:0]}) :
                 {32'd0,fp_fa[63],fp_noround_exponent,fp_fa[51:29]});
            assign fp_convert_error = fp_convert_short && (areg == 32'h0B) &&
                (fp_double[0] ? (&fp_fa[62:52]) : (&fp_fa[30:23]));
            t805_fp_arith #(.FPU_USE_DSP(FPU_USE_DSP)) arithmetic (
                .clk_i(clk_i), .rst_i(rst_i || start_rst_r || reset_boot_pending_r || boot_entry_pending_r),
                .start_i(fp_dispatch && fp_numeric_arithmetic && !fp_special_handled),
                .op_i(fp_numeric_arith_op),
                .a_i(fp_numeric_sqrt ? (fp_sqrt_extended_r ? fp_sqrt_extended_value_r : fp_sqrt_value_r) :
                     (fp_numeric_rem_saved ? (fp_rem_right_wide_r ? fp_rem_right_extended_r : fp_rem_right_r) :
                      ((!fp_numeric_combined && fp_extended[0]) ? fp_fa_extended : fp_numeric_a))),
                .b_i(fp_numeric_rem_saved ? (fp_rem_left_wide_r ? fp_rem_left_extended_r : fp_rem_left_r) :
                     ((fp_numeric_combined ? fp_extended[0] : fp_extended[1]) ?
                      (fp_numeric_combined ? fp_fa_extended : fp_fb_extended) : fp_numeric_b)),
                .a_extended_i(fp_numeric_sqrt ? fp_sqrt_extended_r :
                    (fp_numeric_rem_saved ? fp_rem_right_wide_r : (!fp_numeric_combined && fp_extended[0]))),
                .b_extended_i(fp_numeric_rem_saved ? fp_rem_left_wide_r :
                    (fp_numeric_combined ? fp_extended[0] : fp_extended[1])),
                .double_i(fp_numeric_double), .round_i(fp_round_r), .scale_i(fp_numeric_scale),
                .busy_o(unused_arith_busy), .done_o(fp_arith_done), .result_o(fp_arith_result),
                .overflow_o(fp_arith_overflow), .quotient_o(fp_arith_quotient));
        end else begin : g_no_fp_numeric
            assign fp_special_handled = 1'b0;
            assign fp_special_error = 1'b0;
            assign fp_special_result = 64'd0;
            assign fp_special_quotient = 64'd0;
            assign fp_convert_result = 64'd0;
            assign fp_convert_error = 1'b0;
            assign fp_convert_ready = 1'b0;
            assign fp_convert_job_result = 64'd0;
            assign fp_convert_job_error = 1'b0;
            assign fp_arith_done = 1'b0;
            assign fp_arith_result = 64'd0;
            assign fp_arith_overflow = 1'b0;
            assign fp_arith_quotient = 64'd0;
        end
    endgenerate
    wire fp_apply = (INCLUDE_T805_FPU != 0) && fp_job_pending_r && fp_exec_ready_r &&
        (!fp_exec_rem_r || ((state == StFpuExec) && body_en));
    always @(posedge clk_i) begin
        if (rst_i || start_rst_r || reset_boot_pending_r || boot_entry_pending_r) begin
            fp_job_pending_r <= 1'b0;
            fp_done_pulse_r <= 1'b0;
            fp_async_issue_r <= 1'b0;
            fp_owner_pc_r <= 32'd0; fp_owner_op_r <= 32'd0; fp_owner_wdesc_r <= 32'd0;
        end else begin
            fp_done_pulse_r <= (ENABLE_OBSERVATION != 0) ? (fp_apply) : 1'd0;
            fp_async_issue_r <= (ENABLE_OBSERVATION != 0) ? (fp_dispatch && !fp_numeric_rem) : 1'd0;
            if (fp_dispatch) begin
                fp_job_pending_r <= 1'b1;
                fp_owner_pc_r <= (ENABLE_OBSERVATION != 0) ? (insn_pc) : 32'd0;
                fp_owner_op_r <= (ENABLE_OBSERVATION != 0) ? (fp_numeric_opcode) : 32'd0;
                fp_owner_wdesc_r <= (ENABLE_OBSERVATION != 0) ? (wdesc) : 32'd0;
            end else if (fp_apply) fp_job_pending_r <= 1'b0;
        end
    end
    always @(posedge clk_i) begin
        if (rst_i || start_rst_r || reset_boot_pending_r || boot_entry_pending_r) begin
            fp_exec_ready_r <= 1'b0;
            fp_exec_value_r <= 64'd0;
            fp_exec_error_r <= 1'b0;
            fp_exec_double_r <= 1'b0;
            fp_exec_pop_r <= 1'b0;
            fp_exec_stack_r <= 4'd0;
            fp_exec_extended_r <= 1'b0;
            fp_exec_rem_r <= 1'b0; fp_exec_sqrt_r <= 1'b0;
            fp_exec_quotient_r <= 64'd0;
            fp_exec_extended_value_r <= 64'd0;
        end else if (fp_dispatch) begin
            fp_exec_ready_r <= fp_numeric_arithmetic ? fp_special_handled : fp_convert_short;
            fp_exec_value_r <= fp_numeric_arithmetic ? fp_special_result : fp_convert_result;
            fp_exec_error_r <= fp_numeric_arithmetic ? fp_special_error : fp_convert_error;
            fp_exec_double_r <= fp_numeric_target_double;
            fp_exec_rem_r <= fp_numeric_rem;
            fp_exec_sqrt_r <= fp_numeric_sqrt;
            fp_exec_quotient_r <= (fp_numeric_double && (&fp_special_result[62:52]) &&
                                   (|fp_special_result[51:0])) ? 64'h7ff0020000000000 : fp_special_quotient;
            fp_exec_pop_r <= fp_numeric_combined || fp_numeric_intload ||
                             (fp_numeric_opcode == SEC_FPENTRY);
            fp_exec_stack_r <= fp_numeric_intload ? 4'd1 :
                (fp_numeric_rem ? 4'd9 : (fp_binary_op(fp_numeric_opcode) ? 4'd7 : (fp_numeric_combined ? 4'd8 : 4'd6)));
            // NOROUND changes the precision tag without rounding its 53-bit
            // significand. Preserve those extra bits until arithmetic rounds.
            if ((fp_numeric_opcode == SEC_FPENTRY) &&
                ((areg == 32'h0B) || (areg == 32'h0E) || (areg == 32'h0F))) begin
                fp_exec_extended_r <= fp_extended[0];
                fp_exec_extended_value_r <= (areg == 32'h0B) ?
                    {1'b0,fp_fa_extended[62:0]} : fp_fa_extended;
            end else begin
                fp_exec_extended_r <= (fp_numeric_opcode == SEC_FPENTRY) && (areg == 32'h0D) &&
                    (fp_fa[62:52] != 0) && (fp_fa[62:52] != 11'h7ff) &&
                    (fp_noround_exponent != 0) && (fp_noround_exponent != 8'hff);
                fp_exec_extended_value_r <= {fp_fa[63],
                    (11'd896 + {3'd0,fp_noround_exponent}), fp_fa[51:0]};
            end
        end else if (fp_convert_ready) begin
            fp_exec_ready_r <= 1'b1;
            fp_exec_value_r <= fp_convert_job_result;
            fp_exec_error_r <= fp_convert_job_error;
        end else if (fp_arith_done) begin
            fp_exec_ready_r <= 1'b1;
            fp_exec_value_r <= fp_arith_result;
            fp_exec_quotient_r <= fp_arith_quotient;
            fp_exec_error_r <= fp_arith_overflow;
        end else if (fp_apply)
            fp_exec_ready_r <= 1'b0;
    end
    always @(posedge clk_i) begin
        if (!rst_i && !start_rst_r && !reset_boot_pending_r && !boot_entry_pending_r &&
            body_en && dec_op_ok && (dfn == 4'hF) && sec_known) begin
            if ((op_now == SEC_FPENTRY) && (areg == 32'h01)) begin
                fp_sqrt_active_r <= 1'b1;
                fp_sqrt_steps_r <= 3'd0;
                fp_sqrt_value_r <= fp_fa;
                fp_sqrt_double_r <= fp_double[0];
                fp_sqrt_extended_r <= fp_extended[0];
                fp_sqrt_extended_value_r <= fp_fa_extended;
            end else if ((op_now == SEC_FPENTRY) && (areg == 32'h02))
                fp_sqrt_steps_r <= fp_sqrt_steps_r + 3'd1;
            if (op_now == SEC_FPREMFIRST) begin
                fp_rem_active_r <= fp_rem_needs_step;
                fp_rem_double_r <= fp_double[0];
                fp_rem_right_r <= fp_fa; fp_rem_left_r <= fp_fb;
                fp_rem_right_wide_r <= fp_extended[0]; fp_rem_left_wide_r <= fp_extended[1];
                fp_rem_right_extended_r <= fp_fa_extended; fp_rem_left_extended_r <= fp_fb_extended;
            end
        end
        if (!rst_i && !start_rst_r && fp_apply) begin
            if (fp_exec_sqrt_r) fp_sqrt_active_r <= 1'b0;
            if (fp_exec_rem_r) fp_rem_active_r <= 1'b0;
        end
        if (!rst_i && !start_rst_r && fp_aux_restore) begin
            fp_sqrt_active_r <= fp_aux_sqrt_active;
            fp_sqrt_double_r <= fp_aux_sqrt_double;
            fp_sqrt_steps_r <= fp_aux_sqrt_steps;
            fp_sqrt_value_r <= fp_aux_sqrt_value;
            fp_sqrt_extended_r <= fp_aux_sqrt_extended;
            fp_sqrt_extended_value_r <= fp_aux_sqrt_extended_value;
            fp_rem_active_r <= fp_aux_rem_active;
            fp_rem_double_r <= fp_aux_rem_double;
            fp_rem_left_r <= fp_aux_rem_left; fp_rem_right_r <= fp_aux_rem_right;
            fp_rem_left_wide_r <= fp_aux_rem_left_wide;
            fp_rem_right_wide_r <= fp_aux_rem_right_wide;
            fp_rem_left_extended_r <= fp_aux_rem_left_extended;
            fp_rem_right_extended_r <= fp_aux_rem_right_extended;
        end
    end
    // Raw operations change the stack on CPU commit; numerical jobs change it
    // on independent completion. Double transfers retain the first word and
    // stack ownership across both responses. Reset cancels
    // transient transfers without assigning architectural FP registers.
    assign fp_stack_en = (INCLUDE_T805_FPU != 0) && !rst_i && !start_rst_r &&
        !reset_boot_pending_r && !boot_entry_pending_r &&
        (fp_apply || body_en) && (fp_stack_op != 4'd0);
    always @* begin
        fp_stack_op = 4'd0;
        fp_stack_extended = 1'b0;
        fp_stack_extended_data = 64'd0;
        fp_stack_data = 64'd0;
        fp_stack_double = 1'b0;
        if (fp_apply) begin
            fp_stack_op = fp_exec_stack_r;
            fp_stack_extended = fp_exec_extended_r;
            fp_stack_extended_data = fp_exec_extended_value_r;
            fp_stack_data = fp_exec_value_r;
            fp_stack_double = fp_exec_double_r;
        end else if (dec_op_ok && (dfn == 4'hF) && sec_known) begin
            if ((op_now == SEC_FPLDZEROSN) || (op_now == SEC_FPLDZERODB)) begin
                fp_stack_op = 4'd1;
                fp_stack_double = fp_double_op(op_now);
            end else if ((op_now == SEC_FPGT) || (op_now == SEC_FPEQ))
                fp_stack_op = 4'd5;
            else if (op_now == SEC_FPDUP) fp_stack_op = 4'd3;
            else if (op_now == SEC_FPREV) fp_stack_op = 4'd4;
        end else if ((state == StRead) && (exe_fn == 4'hF) && fp_load_op(exe_op) &&
                     !fp_combined_op(exe_op) && !fp_intload_op(exe_op) &&
                     (!fp_two_word_op(exe_op) || fp_mem_second_r)) begin
            fp_stack_op = 4'd1;
            fp_stack_double = fp_double_op(exe_op);
            fp_stack_data = fp_double_op(exe_op) ? {body_rdata, fp_mem_low_r} :
                                                  {32'd0, body_rdata};
        end else if ((state == StWrite) && (exe_fn == 4'hF) && fp_store_op(exe_op) &&
                     (!fp_double_op(exe_op) || fp_mem_second_r))
            fp_stack_op = 4'd2;
    end

    // Encode each write choice before the wide data mux. These blocking
    // temporaries are local mux labels, not architectural/FSM state: default
    // zero holds the destination, and the last original write site wins.
    // Keep all architectural writes in the final nonblocking cases below.
    reg [5:0] a_wb_source;
    // Capture the task-local indexed ternary before its input goes out of
    // scope; retaining the ternary also preserves four-state bit merging.
    reg [31:0] fp_memory_a_source;
    reg [4:0] breg_wb_source;
    reg [4:0] creg_wb_source;
    reg [4:0] fetch_addr_wb_source;
    // Blocking assignments below update only same-edge mux controls and the
    // FP task's captured source. Architectural registers remain nonblocking.
    /* verilator lint_off BLKSEQ */
    // Source IDs preserve same-edge priority for control and execution temporaries.
    reg [2:0] oreg_tmp_src;
    reg [1:0] exe_op_tmp_src;
    reg [2:0] ereg_r_tmp_src;
    reg [2:0] ch_desc_tmp_src;
    reg [2:0] ibase_tmp_src;
    reg [2:0] pad_a_r_tmp_src;
    reg [2:0] pad_b_r_tmp_src;
    reg [2:0] pad_c_r_tmp_src;
    reg [2:0] mv_len_tmp_src;
    reg [2:0] m2d_src_tmp_src;
    reg [2:0] m2d_dst_tmp_src;
    reg [2:0] m2d_col_tmp_src;
    reg [1:0] m2d_rows_tmp_src;
    // Shared retirement metadata only: pulse/defer order, prefix clearing,
    // PC, registers and continuation remain at their original state sites.
    // Analyse classification always uses unmasked architectural operands.
    task retire_metadata;
        input [3:0] fn;
        input [31:0] op;
        begin
            retire_fn_r <= (ENABLE_OBSERVATION != 0) ? fn : 4'd0;
            retire_op_r <= (ENABLE_OBSERVATION != 0) ? op : 32'd0;
            retire_deschedules_r <= instruction_deschedules(fn, op);
        end
    endtask

    task fp_issue_commit;
        input pop_integer;
        begin
            if (pop_integer) begin a_wb_source = ASrcBreg; breg_wb_source = BSrcCreg; end
            oreg_tmp_src = OregSrcFpClear;
            insn_first <= 1'b1;
            fp_mem_second_r <= 1'b0;
            retire_valid_r <= 1'b1;
            trace_pc_o <= (ENABLE_OBSERVATION != 0) ? (insn_pc) : 32'd0; retire_metadata(4'hF, fp_numeric_opcode);
            trace_wptr_o <= (ENABLE_OBSERVATION != 0) ? (wptr) : 32'd0;
            trace_a_o <= (ENABLE_OBSERVATION != 0) ? (pop_integer ? breg : areg) : 32'd0;
            trace_b_o <= (ENABLE_OBSERVATION != 0) ? (pop_integer ? creg : breg) : 32'd0;
            trace_c_o <= (ENABLE_OBSERVATION != 0) ? (creg) : 32'd0;
            ibyte <= ibyte + 2'd1;
            if (ibyte == 2'd3) begin
                fetch_addr_wb_source = FetchSrcNextWord; fetch_ibyte <= 2'd0; state <= StFetch;
            end else state <= StDecode;
        end
    endtask
    task fp_memory_commit;
        input indexed;
        begin
            fp_memory_a_source = indexed ? creg : breg;
            a_wb_source = ASrcFpMemory;
            breg_wb_source = BSrcCreg;
            // Discarded integer slots retain C, as in the executable model.
            oreg_tmp_src = OregSrcFpClear;
            insn_first <= 1'b1;
            fp_round_r <= 2'd0;
            fp_mem_second_r <= 1'b0;
            retire_valid_r <= 1'b1;
            trace_pc_o <= (ENABLE_OBSERVATION != 0) ? (insn_pc) : 32'd0;
            retire_metadata(exe_fn, exe_op);
            trace_wptr_o <= (ENABLE_OBSERVATION != 0) ? (wptr) : 32'd0;
            trace_a_o <= (ENABLE_OBSERVATION != 0) ? (indexed ? creg : breg) : 32'd0;
            trace_b_o <= (ENABLE_OBSERVATION != 0) ? (creg) : 32'd0;
            trace_c_o <= (ENABLE_OBSERVATION != 0) ? (creg) : 32'd0;
            ibyte <= ibyte + 2'd1;
            if (ibyte == 2'd3) begin
                fetch_addr_wb_source = FetchSrcNextWord;
                fetch_ibyte <= 2'd0;
                state <= StFetch;
            end else state <= StDecode;
        end
    endtask
    wire [31:0] dec_fwaddr    = (dfn == 4'hE) ? a_nonloc : a_local;
    wire [31:0] dec_fwdata    = (dfn == 4'hE) ? breg     : areg;
    // Only a store into the internal user-RAM window takes the coupled fast
    // path, and only when port A is idle and the engine is quiet. F54/S5: a
    // background prefetch now drains on the *fetch* port, so it no longer
    // blocks the fast store (portA_busy excludes fetch transfers); the store
    // still yields while the link engine is active, because a fast CPU store
    // would overtake an engine DMA write to the same word (the store lands one
    // cycle earlier than the sequencer path), honouring the engine-pump
    // serialisation (F37). When this condition is false (low-page target, a
    // data-port transfer draining, or engine active) the StDecode handlers use
    // the ordinary sequencer path, which serialises. dec_fast_we is the
    // fast/sequencer split in those handlers.
    wire        dec_fw_ram    = (dec_fwaddr >= MEM_START) && (dec_fwaddr < INT_END);
    wire        dec_fast_we   = dec_fast_store && dec_fw_ram && !wr_act && !portA_busy &&
                                eng_idle;

    // ---- fast direct load (S3/F52) ---------------------------------------
    // The register-relative ldl (dfn 7) / ldnl (dfn 3) forms issue their read
    // on the coupled port A in the decode cycle (cpu_ram_fre_o) and commit in
    // the single StRead cycle, exactly as the S2 direct store commits in
    // decode. dec_op_ok mirrors the StDecode priority chain so a diverted
    // decode never issues a spurious read; dec_ld_ram/eng_idle mirror the
    // fast-store window and engine gate (see above). When this is false
    // (low-page or external target, a data-port transfer draining, or engine
    // active) the handlers use the ordinary sequencer path, which serialises.
    wire        dec_fast_ld   = dec_op_ok && dec_ld_fast && !wr_act;
    // The final save uses the register bank, leaving user RAM port A free.
    // Read the newcomer's Iptr on that edge and consume it in StActR.
    wire save_last = (save_cnt == (status_reg[3] ? 4'd9 : 4'd5)) ||
        ((save_cnt == 4'd0) && (wdesc == (NOT_PROCESS | 32'h1)));
    wire [31:0] act_read_addr = (save_desc & 32'hFFFFFFFE) - 32'd4;
    wire act_fast_read = sched_bank_save && save_last && body_en &&
        (act_read_addr >= MEM_START) && (act_read_addr < INT_END) &&
        !portA_busy && eng_idle;
    // Registered internal record data arrives on the next edge, exactly
    // like direct LDL. Flags suppress the routed read while consuming it.
    wire endp_decode_read = !rst_i && !start_rst_r && dec_op_ok && body_en && sched_arm &&
        (op_now == SEC_ENDP);
    wire endp_index_read = !rst_i && !start_rst_r && (state == StRead) && endp_fast_r && !endp_phase &&
        (cpu_ram_rdata_i == 32'd1) && body_en;
    wire endp_count_write = !rst_i && !start_rst_r && (state == StRead) && endp_fast_r && !endp_phase &&
        (cpu_ram_rdata_i != 32'd1) && body_en;
    wire [31:0] snp_front = deq_level ? fptr1 : fptr0;
    wire [31:0] snp_back = deq_level ? bptr1 : bptr0;
    wire [31:0] snp_read_addr = (state == StSnpD) ?
        ((snp_front & 32'hFFFFFFFE) - (snp_front == snp_back ? 32'd4 : 32'd8)) :
        wptr - 32'd4;
    wire snp_record_read = !rst_i && !start_rst_r && sched_live_r &&
        ((state == StSnpD) || (state == StSnpDeq)) &&
        sched_internal(snp_read_addr) && !portA_busy && eng_idle && body_en;
    wire scheduler_fast_read = endp_decode_read || endp_index_read || snp_record_read;
    wire [31:0] scheduler_fast_addr = snp_record_read ? snp_read_addr :
        endp_decode_read || endp_count_write ? areg + 32'd4 : areg;
    // STOPP's workspace save is one synchronous internal store in decode.
    // Retain the routed path for reserved/external addresses or busy ports.
    wire [31:0] stop_write_addr = wptr - 32'd4;
    wire stop_fast_write = !rst_i && !start_rst_r && !wr_act && dec_op_ok && (dfn == 4'hF) &&
        ((op_now == SEC_STOPP) || ((op_now == SEC_STOPERR) && status_reg[31])) &&
        (stop_write_addr >= MEM_START) && (stop_write_addr < INT_END) &&
        !portA_busy && eng_idle;
    // Internal control-record accesses use the same one-edge port-A path
    // as direct loads/stores. The complete record must be user RAM; otherwise
    // retain the routed low-page/external transaction ordering.
    wire call_internal = (wptr >= MEM_START + 32'd16) && (wptr <= INT_END);
    wire lend_internal = (breg >= MEM_START) && (breg < INT_END - 32'd4);
    wire call_fast_decode = !rst_i && !start_rst_r && dec_op_ok && body_en && (dfn == 4'h9) &&
                            call_internal && !portA_busy && eng_idle;
    wire lend_fast_decode = !rst_i && !start_rst_r && dec_op_ok && body_en && (dfn == 4'hF) &&
                            (op_now == SEC_LEND) && lend_internal &&
                            !portA_busy && eng_idle;
    // Once selected, finish atomically even if an engine event arrives;
    // boundary service must not strand an instruction behind eng_busy.
    wire control_port_ok = !rst_i && !start_rst_r && body_en && !portA_busy;
    wire call_fast_write = call_fast_decode ||
        ((state == StCallFast) && (call_idx != 2'd3) && control_port_ok);
    wire lend_fast_write = ((state == StLendCount) ||
                           (state == StLendWrite)) && control_port_ok;
    // The native swap retains the request/ready write sequencer. Stock
    // timing uses the existing atomic internal-RAM write port: the two
    // reads still wait for ready, while two write edges avoid four routed
    // handshake clocks. TN61 section 4 adds two clocks for low priority
    // and two for J0; target refill remains part of the basic count.
    wire break_accurate = (ACCURATE_INSTRUCTION_TIMING != 0) &&
        (INT_END > MEM_START + 32'd12);
    wire break_fast_write = break_accurate &&
        (((state == StBreak2) && (break_pad_r == 3'd0)) ||
         (state == StBreak3)) && control_port_ok;
    wire control_fast_write = call_fast_write || lend_fast_write || break_fast_write;
    wire control_fast_read = lend_fast_decode ||
        ((state == StLendIndex) && control_port_ok);
    wire [31:0] control_fast_addr = break_fast_write ?
        brk_base + ((state == StBreak3) ? 32'd4 : 32'd0) : call_fast_decode ? wptr - 32'd4 :
        (state == StCallFast) ? wptr - (32'd8 + {28'd0, call_idx, 2'b00}) :
        (lend_fast_decode || (state == StLendCount)) ? breg + 32'd4 : breg;
    wire [31:0] control_fast_data = break_fast_write ?
        ((state == StBreak3) ? exe_next : wptr) : call_fast_decode ? creg :
        (state == StCallFast) ? ((call_idx == 2'd0) ? breg :
                                (call_idx == 2'd1) ? areg : exe_next) :
        (state == StLendCount) ? cpu_ram_rdata_i - 32'd1 :
                                cpu_ram_rdata_i + 32'd1;
    // Check the target at decode, when the CALL fixes its workspace and
    // destination. By the final write the earlier three stores are visible.
    // Only the return slot can collide with the simultaneous Port B read.
    wire [31:0] call_decode_target_word = tgt_now & 32'hFFFFFFFC;
    wire [31:0] call_return_slot_word = (wptr - 32'd16) & 32'hFFFFFFFC;
    wire call_pf_eligible = (ACCURATE_INSTRUCTION_TIMING == 0) &&
        (call_decode_target_word >= MEM_START) && (call_decode_target_word < INT_END) &&
        (call_decode_target_word != call_return_slot_word);
    wire call_pf_issue = call_pf_window && call_pf_eligible_r && control_port_ok &&
        !mem_busy && !rd_act && !wr_act && eng_idle && !boot_hold_i &&
        !analyse_rom_wait;

    // Precise prefetch invalidation (M2) also covers the fast store: the word
    // containing the stored address is compared against the buffered word.
    wire [31:0] st_word_addr = (mv_word_write ? copy_word_dst :
                              control_fast_write ? control_fast_addr :
                              endp_count_write ? areg + 32'd4 :
                              stop_fast_write ? stop_write_addr :
                              dec_fast_we ? dec_fwaddr : ram_waddr_o) & 32'hFFFFFFFC;
    // The reference model fetches each byte from memory (t414b.occ
    // BuildNextInstruction). A committed CPU store can also change bytes
    // still held in ireg, independently of the successor prefetch buffer.
    // Reload at the current byte offset after the store has drained; never
    // re-execute the store or any prefix bytes that have already been read.
    reg         iword_dirty_r;
    wire        wr_hits_iword = (wr_act || dec_fast_we || stop_fast_write ||
                                 mv_word_write || control_fast_write || endp_count_write) &&
                                 (st_word_addr == ibase);
    wire        wr_hits_pf   = (wr_act || dec_fast_we || stop_fast_write ||
                                 mv_word_write || control_fast_write || endp_count_write) &&
                                 (st_word_addr == pf_addr);
    // F54/S5: a direct STL on the last byte may adopt the prefetched
    // successor unless it writes that word. Decode excludes all other store
    // sources here, so compare the local address without the store mux.
    // The general invalidation check still covers every store source.
    wire store_bd_eligible = (state == StDecode) && dec_fast_we &&
                             (dfn == 4'hD) && (ibyte == 2'd3);
    wire store_bd_target_clear =
        // synthesis translate_off
`ifndef SYNTHESIS
        // If the decode is ambiguous, keep the original store mux's
        // four-state result, including whether it resolves to false.
        (store_bd_eligible === 1'bx) ? !wr_hits_pf :
`endif
        // synthesis translate_on
        ((a_local & 32'hFFFFFFFC) != pf_addr);
    // The local comparison improved the native T425 fit. Keep the
    // shared comparison in accurate timing and FPU builds, where the
    // added decode cone reduced the routed clock.
    wire store_bd_adopt = ((ACCURATE_INSTRUCTION_TIMING != 0) ||
                          (INCLUDE_T805_FPU != 0)) ?
        ((state == StDecode) && dec_fast_we &&
         (dfn == 4'hD) && (ibyte == 2'd3) && !wr_hits_pf) :
        (store_bd_eligible && store_bd_target_clear);

    // external memif: only addresses outside the internal user-RAM window
    assign mem_req_o   = x_req && !x_low && !x_int;
    assign mem_addr_o  = x_addr;
    assign mem_wr_o    = x_wr;
    assign mem_wbe_o   = x_wbe;
    assign mem_wdata_o = x_wdata;

    // coupled internal RAM port (F52): routed reads/writes (sequencer) plus
    // the fast direct store and load. The fast paths present their own
    // address; the fast load drives the fire-and-forget read strobe.
    assign cpu_ram_re_o    = x_req && !x_low && x_int && !x_wr && !x_fetch;
    assign cpu_ram_we_o    = x_req && !x_low && x_int &&  x_wr;
    assign cpu_ram_fwe_o   = endp_count_write || dec_fast_we || stop_fast_write || mv_word_write ||
                             control_fast_write;
    assign cpu_ram_fre_o   = scheduler_fast_read || dec_fast_ld || act_fast_read || mv_word_read ||
                             control_fast_read;
    assign cpu_ram_addr_o  = (scheduler_fast_read || endp_count_write) ? scheduler_fast_addr :
                             (control_fast_write || control_fast_read) ? control_fast_addr :
                             act_fast_read ? act_read_addr :
                             stop_fast_write ? stop_write_addr :
                             mv_word_read ? copy_word_src :
                             (mv_word_write ? copy_word_dst :
                             (dec_fast_ld ? dec_ld_addr :
                             (dec_fast_we ? dec_fwaddr : x_addr)));
    assign cpu_ram_be_o    = mv_word_write ? copy_word_be : (scheduler_fast_read || endp_count_write || dec_fast_ld || dec_fast_we || act_fast_read ||
                              stop_fast_write || mv_word_read || mv_word_write ||
                              control_fast_read || control_fast_write) ? 4'hF : x_wbe;
    assign cpu_ram_wdata_o = endp_count_write ? cpu_ram_rdata_i - 32'd1 :
                             control_fast_write ? control_fast_data :
                             stop_fast_write ? next_now :
                             mv_word_write ? cpu_ram_rdata_i :
                             (dec_fast_we ? dec_fwdata : x_wdata);

    // dedicated instruction-fetch port (F54/S5): the demand StFetch read and
    // the prefetch read. Internal user RAM only; an external fetch keeps the
    // memif path above.
    assign fetch_ram_re_o   = x_req && !x_low && x_int && !x_wr && x_fetch;
    assign fetch_ram_addr_o = x_addr;

    // CPU -> engine link-word register port (single-cycle, no ready)
    assign cpu_eng_valid_o = x_req && is_link_adr(x_addr);
    assign cpu_eng_wr_o    = x_wr;
    assign cpu_eng_hc_o    = x_addr[4:2];
    assign cpu_eng_completion_hc_o = mem_xaddr[4:2];
    assign cpu_eng_wbe_o   = x_wbe;
    assign cpu_eng_wdata_o = x_wdata;

    // core register bank (#20..#6F): CPU port + engine boot peek/poke port
    core_regs core_bank (
        .clk_i      (clk_i),
        .cpu_addr_i (sched_bank_read ? rd_addr :
                     (sched_bank_save ? sched_save_addr : x_addr)),
        .cpu_we_i   (sched_bank_write || (reg_we && is_core_adr(x_addr))),
        .cpu_wbe_i  (sched_bank_save ? 4'hF : x_wbe),
        .cpu_wdata_i(sched_bank_save ? sched_save_data : x_wdata),
        .cpu_rdata_o(core_rdata),
        .completion_addr_i(completion_bank_addr),
        .completion_rdata_o(completion_core_rdata),
        .eng_addr_i (eng_reg_addr_i),
        .eng_we_i   (eng_reg_we_i),
        .eng_wbe_i  (eng_reg_wbe_i),
        .eng_wdata_i(eng_reg_wdata_i),
        .eng_rdata_o(eng_reg_rdata_o)
    );

    assign error_o     = (state == StError);
    assign errorpin_o  = status_reg[31] | errorin_i;   // datasheet Error pin
    assign halted_o    = (state == StHalt);
    assign eventack_o     = event_ack_r;
    assign eventwaiting_o = event_waiting_r;

    assign wr_be_o   = (ENABLE_OBSERVATION != 0) ? (wr_be_r) : 4'd0;

    // Start on the final opcode's decode edge, rather than registering a
    // start pulse and adding an extra clock. These guards mirror StDecode's
    // boundary dispatch: a discarded decode must never start the unit.
    // Retain the read-only probe name used by existing timing harnesses;
    // acceptance itself has one definition in dec_op_ok.
    wire decode_unit_blocked = !dec_op_ok;
    wire shift_start = (SHIFT_ALGORITHM == SHIFTER_SERIAL) && body_en &&
        (state == StDecode) && (dfn == 4'hF) &&
        ((op_now == SEC_SHL) || (op_now == SEC_SHR)) && dec_op_ok;
    wire [31:0] shift_result;
    wire shift_done;
    wire longshift_start = (SHIFT_ALGORITHM == SHIFTER_SERIAL) && lshift_ok &&
        body_en && (state == StDecode) && (dfn == 4'hF) &&
        ((op_now == SEC_LSHL) || (op_now == SEC_LSHR)) && dec_op_ok;
    wire [63:0] longshift_result;
    wire longshift_done;
    generate
        if (SHIFT_ALGORITHM == SHIFTER_SERIAL) begin : g_shared_shift
            // Word and long shifts cannot overlap. Long shifts capture the
            // existing word skip here; word shifts retain the full count.
            wire long_right = (op_now == SEC_LSHR);
            wire [63:0] long_value = (areg > 32'd64) ? 64'd0 :
                (areg >= 32'd32) ? (long_right ? {32'd0, lshift_t[63:32]} :
                                                {lshift_t[31:0], 32'd0}) : lshift_t;
            wire [31:0] long_count = (areg > 32'd64) ? 32'd0 :
                (areg >= 32'd32) ? areg - 32'd32 : areg;
            wire [63:0] result;
            wire done;
            t425_shift #(.SHIFT_ALGORITHM(SHIFTER_SERIAL), .VALUE_WIDTH(64)) shifter (
                .clk_i(clk_i), .rst_i(rst_i || start_rst_r),
                .start_i(shift_start || longshift_start),
                .count_i(longshift_start ? long_count : areg),
                .value_i(longshift_start ? long_value : {32'd0, breg}),
                .right_i(longshift_start ? long_right : (op_now == SEC_SHR)),
                .result_o(result), .done_o(done)
            );
            assign shift_result = result[31:0];
            assign longshift_result = result;
            assign shift_done = done;
            assign longshift_done = done;
        end else if (SHIFT_ALGORITHM == SHIFTER_BARREL) begin : g_shared_barrel
            wire long_operand = (op_now == SEC_LSHL) || (op_now == SEC_LSHR);
            wire shift_right = (op_now == SEC_SHR) || (op_now == SEC_LSHR);
            wire [63:0] operand = long_operand ? lshift_t : {32'd0, breg};
            wire [6:0] shift_count = long_operand ? areg[6:0] : {2'd0, areg[4:0]};
            wire [63:0] reversed_operand;
            wire [63:0] reversed_shifted;
            wire [63:0] normalised_operand = shift_right ? reversed_operand : operand;
            wire [63:0] shifted = normalised_operand << shift_count;
            wire [63:0] result = shift_right ? reversed_shifted : shifted;

            // Reversing at both ends turns a left shift into a logical right
            // shift. Both operand widths share the one combinational barrel.
            genvar bit_index;
            for (bit_index = 0; bit_index < 64; bit_index = bit_index + 1) begin : g_reverse
                assign reversed_operand[bit_index] = operand[63 - bit_index];
                assign reversed_shifted[bit_index] = shifted[63 - bit_index];
            end

            // Keep the full unsigned count checks at the core writeback. The
            // long path also keeps its reset qualification from the old unit.
            assign shift_result = (areg < 32'd32) ? result[31:0] : 32'd0;
            assign longshift_result = (rst_i || start_rst_r) ? 64'd0 :
                (lshift_ok ? result : 64'd0);
            assign shift_done = 1'b0;
            assign longshift_done = 1'b0;
        end else begin : g_invalid_shift
            invalid_shift_algorithm invalid_configuration();
        end
    endgenerate
    wire bitcnt_start = (BITCNT_ALGORITHM == BITCOUNTER_SERIAL) &&
        (INCLUDE_T800_OPS != 0) && (areg != 32'd0) && body_en &&
        (state == StDecode) && (dfn == 4'hF) && (op_now == SEC_BITCNT) &&
        dec_op_ok;
    wire [31:0] bitcnt_result;
    wire bitcnt_done;
    t425_bitcnt #(.BITCNT_ALGORITHM(BITCNT_ALGORITHM)) bit_counter (
        .clk_i(clk_i), .rst_i(rst_i || start_rst_r), .start_i(bitcnt_start),
        .value_i(areg), .add_i(breg), .result_o(bitcnt_result), .done_o(bitcnt_done)
    );
    wire bitcnt_active = (BITCNT_ALGORITHM == BITCOUNTER_SERIAL) &&
        (INCLUDE_T800_OPS != 0) && (exe_op == SEC_BITCNT);
    wire norm_start = (NORM_ALGORITHM == NORMALIZER_SERIAL) && body_en &&
        (state == StDecode) && (dfn == 4'hF) && (op_now == SEC_NORM) &&
        dec_op_ok;
    wire [63:0] norm_result;
    wire [6:0] norm_count;
    wire norm_done;
    t425_norm #(.NORM_ALGORITHM(NORM_ALGORITHM)) normalizer (
        .clk_i(clk_i), .rst_i(rst_i || start_rst_r), .start_i(norm_start),
        .a_i(areg), .b_i(breg), .result_o(norm_result),
        .count_o(norm_count), .done_o(norm_done)
    );
    wire norm_active = (NORM_ALGORITHM == NORMALIZER_SERIAL) && (exe_op == SEC_NORM);
    // The serial unit discovers the count while shifting; no CLZ is needed
    // on the default path merely to choose the reference completion budget.
    wire [6:0] norm_reference_target = (norm_count == 7'd64) ? 7'd3 :
        ((norm_count < 7'd32) ? norm_count + 7'd5 : norm_count - 7'd26);
    wire [6:0] shift_reference_target = norm_active ? norm_reference_target : timing_target_r;
    wire longshift_active = (exe_op == SEC_LSHL) || (exe_op == SEC_LSHR);
    wire shift_commit_done = bitcnt_active ? bitcnt_done :
        norm_active ? norm_done : longshift_active ? longshift_done : shift_done;
    wire [31:0] shift_commit_a = bitcnt_active ? bitcnt_result :
        norm_active ? norm_result[31:0] : longshift_active ? longshift_result[31:0] : shift_result;
    wire [31:0] shift_commit_b = norm_active ? norm_result[63:32] :
        longshift_active ? longshift_result[63:32] : creg;
    wire [31:0] shift_commit_c = norm_active ? {25'd0, norm_count} :
        longshift_active ? longshift_result[63:32] : creg;

    wire crc_start = (CRC_ALGORITHM == CRC_SERIAL) && (INCLUDE_T800_OPS != 0) &&
        body_en && (state == StDecode) && (dfn == 4'hF) &&
        ((op_now == SEC_CRCWORD) || (op_now == SEC_CRCBYTE)) && dec_op_ok;
    wire [31:0] crc_result;
    wire crc_done;
    t425_crc #(.CRC_ALGORITHM(CRC_ALGORITHM)) crc_unit (
        .clk_i(clk_i), .rst_i(rst_i || start_rst_r), .start_i(crc_start),
        .state_i(breg), .data_i(areg), .generator_i(creg),
        .byte_i(op_now == SEC_CRCBYTE), .result_o(crc_result), .done_o(crc_done)
    );

    t425_div #(.DIV_ALGORITHM(DIV_ALGORITHM)) divider (
        .clk_i      (clk_i),
        .rst_i      (rst_i),
        .start_i    (div_start_r),
        .dividend_i (div_dd_r),
        .divisor_i  (div_dv_r),
        .quot_o     (div_q),
        .rem_o      (div_r),
        .done_o     (div_done)
    );

    wire mul_start = body_en && (state == StDecode) && (dfn == 4'hF) &&
        ((op_now == SEC_MUL) || (op_now == SEC_PROD) ||
         (op_now == SEC_FMUL) || (op_now == SEC_LMUL)) && dec_op_ok;

    t425_mul #(.MUL_ALGORITHM(MUL_ALGORITHM)) multiplier (
        .clk_i     (clk_i),
        .rst_i     (rst_i || start_rst_r),
        .start_i   (mul_start),
        .a_i       (breg),
        .b_i       (areg),
        .add_i     ((op_now == SEC_LMUL) ? creg : 32'h0),
        .short_i   (op_now == SEC_PROD),
        .product_o (mul_product),
        .done_o    (mul_done)
    );

    // Temporary mux selections: names describe the existing source expressions.
    // Values and source-order priority are preserved; zero always means hold.
    localparam [5:0] ASrcHold = 6'd0,
        ASrcBreg = 6'd1,
        ASrcCreg = 6'd2,
        ASrcResetIptr = 6'd3,
        ASrcFetchByte = 6'd4,
        ASrcOperand = 6'd5,
        ASrcLocal = 6'd6,
        ASrcAdc = 6'd7,
        ASrcNonlocal = 6'd8,
        ASrcEqualOperand = 6'd9,
        ASrcIndirectTarget = 6'd10,
        ASrcWptr = 6'd11,
        ASrcNextIptr = 6'd12,
        ASrcOutputLength = 6'd13,
        ASrcSecondary = 6'd14,
        ASrcPostnorm = 6'd15,
        ASrcReadByte = 6'd16,
        ASrcReadData = 6'd17,
        ASrcSuccessor = 6'd18,
        ASrcShift = 6'd19,
        ASrcPadded = 6'd20,
        ASrcCrc = 6'd21,
        ASrcDivide = 6'd22,
        ASrcLongDivide = 6'd23,
        ASrcOne = 6'd24,
        ASrcMultiplyLow = 6'd25,
        ASrcFractionMultiply = 6'd26,
        ASrcZero = 6'd27,
        ASrcOldChannel = 6'd28,
        ASrcInsertTime = 6'd29,
        ASrcChannelBuffer = 6'd30,
        ASrcFpMemory = 6'd31;
    localparam [4:0] BSrcHold = 5'd0,
        BSrcCreg = 5'd1,
        BSrcResetWdesc = 5'd2,
        BSrcWdesc = 5'd3,
        BSrcAreg = 5'd4,
        BSrcSecondary = 5'd5,
        BSrcPostnorm = 5'd6,
        BSrcShift = 5'd7,
        BSrcPadded = 5'd8,
        BSrcDivide = 5'd9,
        BSrcMultiplyHigh = 5'd10,
        BSrcMoveTail = 5'd11,
        BSrcReadData = 5'd12,
        BSrcInsertPrevious = 5'd13,
        BSrcInsertHead = 5'd14,
        BSrcDeletePrevious = 5'd15,
        BSrcDeleteHead = 5'd16;
    localparam [4:0] CSrcHold = 5'd0,
        CSrcZero = 5'd1,
        CSrcBootChannel = 5'd2,
        CSrcBreg = 5'd3,
        CSrcWptr = 5'd4,
        CSrcSecondary = 5'd5,
        CSrcPostnorm = 5'd6,
        CSrcShift = 5'd7,
        CSrcPadded = 5'd8,
        CSrcCrc = 5'd9,
        CSrcDivide = 5'd10,
        CSrcLongDivide = 5'd11,
        CSrcMultiplyHigh = 5'd12,
        CSrcFractionFloor = 5'd13,
        CSrcMoveTail = 5'd14,
        CSrcReadData = 5'd15,
        CSrcInsertNext = 5'd16,
        CSrcDeleteNext = 5'd17;
    localparam [4:0] FetchSrcHold = 5'd0,
        FetchSrcNextWord = 5'd1,
        FetchSrcResetIptr = 5'd2,
        FetchSrcRomEntry = 5'd3,
        FetchSrcMemStart = 5'd4,
        FetchSrcErrorIptr = 5'd5,
        FetchSrcCurrentWord = 5'd6,
        FetchSrcCurrentPc = 5'd7,
        FetchSrcBranchTarget = 5'd8,
        FetchSrcAreg = 5'd9,
        FetchSrcReadData = 5'd10,
        FetchSrcSuccessor = 5'd11,
        FetchSrcLoopTarget = 5'd12,
        FetchSrcLatchedTarget = 5'd13,
        FetchSrcPrefetchNext = 5'd14,
        FetchSrcBreakIptr = 5'd15,
        FetchSrcAltTarget = 5'd16;
    localparam [4:0] WdescSrcHold = 5'd0,
        WdescSrcMemStart = 5'd1,
        WdescSrcBootWptr = 5'd2,
        WdescSrcAdjustWorkspace = 5'd3,
        WdescSrcAregSamePriority = 5'd4,
        WdescSrcAreg = 5'd5,
        WdescSrcReturnWorkspace = 5'd6,
        WdescSrcChannel = 5'd7,
        WdescSrcBreakWorkspace = 5'd8,
        WdescSrcCallWorkspace = 5'd9,
        WdescSrcIdle = 5'd10,
        WdescSrcHighFront = 5'd11,
        WdescSrcLowFront = 5'd12,
        WdescSrcReadData = 5'd13,
        WdescSrcSavedDescriptor = 5'd14,
        WdescSrcAregLow = 5'd15,
        WdescSrcTimerLow = 5'd16;
    localparam [5:0] ReadAddrSrcHold = 6'd0,
        ReadAddrSrcZero = 6'd1,
        ReadAddrSrcBreakBank = 6'd2,
        ReadAddrSrcLocal = 6'd3,
        ReadAddrSrcNonlocal = 6'd4,
        ReadAddrSrcFpMemory = 6'd5,
        ReadAddrSrcWptr = 6'd6,
        ReadAddrSrcAreg = 6'd7,
        ReadAddrSrcMove2dBase = 6'd8,
        ReadAddrSrcAregNext = 6'd9,
        ReadAddrSrcBregNext = 6'd10,
        ReadAddrSrcAregIptr = 6'd11,
        ReadAddrSrcTimerHead = 6'd12,
        ReadAddrSrcStateSlot = 6'd13,
        ReadAddrSrcTimeSlot = 6'd14,
        ReadAddrSrcBreg = 6'd15,
        ReadAddrSrcCreg = 6'd16,
        ReadAddrSrcFpSecond = 6'd17,
        ReadAddrSrcMove2dSourceStride = 6'd18,
        ReadAddrSrcMove2dDestStride = 6'd19,
        ReadAddrSrcPeerState = 6'd20,
        ReadAddrSrcChannelIptr = 6'd21,
        ReadAddrSrcBreakIptr = 6'd22,
        ReadAddrSrcHardChannel = 6'd23,
        ReadAddrSrcSaveBase = 6'd24,
        ReadAddrSrcHighFrontIptr = 6'd25,
        ReadAddrSrcHighFrontLink = 6'd26,
        ReadAddrSrcLowFrontIptr = 6'd27,
        ReadAddrSrcLowFrontLink = 6'd28,
        ReadAddrSrcIptrSlot = 6'd29,
        ReadAddrSrcSavedIptr = 6'd30,
        ReadAddrSrcSavedNext = 6'd31,
        ReadAddrSrcNewIptr = 6'd32,
        ReadAddrSrcTimerQueue = 6'd33,
        ReadAddrSrcHeadTime = 6'd34,
        ReadAddrSrcSecondTime = 6'd35,
        ReadAddrSrcHeadState = 6'd36,
        ReadAddrSrcHeadIptr = 6'd37,
        ReadAddrSrcCregTime = 6'd38,
        ReadAddrSrcLinkSlot = 6'd39,
        ReadAddrSrcReadTime = 6'd40,
        ReadAddrSrcInsertNextTime = 6'd41;
    localparam [5:0] WriteAddrSrcHold = 6'd0,
        WriteAddrSrcZero = 6'd1,
        WriteAddrSrcLocal = 6'd2,
        WriteAddrSrcNonlocal = 6'd3,
        WriteAddrSrcIptrSlot = 6'd4,
        WriteAddrSrcAreg = 6'd5,
        WriteAddrSrcAregWord = 6'd6,
        WriteAddrSrcAregPrevious = 6'd7,
        WriteAddrSrcHighBackLink = 6'd8,
        WriteAddrSrcLowBackLink = 6'd9,
        WriteAddrSrcStateSlot = 6'd10,
        WriteAddrSrcWptr = 6'd11,
        WriteAddrSrcAregNext = 6'd12,
        WriteAddrSrcBregNext = 6'd13,
        WriteAddrSrcBreg = 6'd14,
        WriteAddrSrcMoveWord = 6'd15,
        WriteAddrSrcMove2dBase = 6'd16,
        WriteAddrSrcMove2dSourceStride = 6'd17,
        WriteAddrSrcMove2dDestStride = 6'd18,
        WriteAddrSrcMove2dWord = 6'd19,
        WriteAddrSrcChannelState = 6'd20,
        WriteAddrSrcCreg = 6'd21,
        WriteAddrSrcHardChannel = 6'd22,
        WriteAddrSrcBreakWptr = 6'd23,
        WriteAddrSrcBreakIptr = 6'd24,
        WriteAddrSrcEngineChannel = 6'd25,
        WriteAddrSrcEngineState = 6'd26,
        WriteAddrSrcFpSecond = 6'd27,
        WriteAddrSrcLinkSlot = 6'd28,
        WriteAddrSrcTimeSlot = 6'd29,
        WriteAddrSrcSaveSlot = 6'd30,
        WriteAddrSrcHeadTlink = 6'd31,
        WriteAddrSrcTimerHead = 6'd32,
        WriteAddrSrcHeadState = 6'd33,
        WriteAddrSrcTlinkSlot = 6'd34,
        WriteAddrSrcInsertPrevious = 6'd35,
        WriteAddrSrcDeletePrevious = 6'd36;
    localparam [5:0] WriteDataSrcHold = 6'd0,
        WriteDataSrcZero = 6'd1,
        WriteDataSrcAreg = 6'd2,
        WriteDataSrcBreg = 6'd3,
        WriteDataSrcCreg = 6'd4,
        WriteDataSrcFpLow = 6'd5,
        WriteDataSrcByteLane = 6'd6,
        WriteDataSrcStartIptr = 6'd7,
        WriteDataSrcAregWorkspace = 6'd8,
        WriteDataSrcNextIptr = 6'd9,
        WriteDataSrcEnabling = 6'd10,
        WriteDataSrcNoSelection = 6'd11,
        WriteDataSrcReady = 6'd12,
        WriteDataSrcDecrement = 6'd13,
        WriteDataSrcIncrement = 6'd14,
        WriteDataSrcMoveByte = 6'd15,
        WriteDataSrcMove2dByte = 6'd16,
        WriteDataSrcSliceIptr = 6'd17,
        WriteDataSrcWorkspace = 6'd18,
        WriteDataSrcNotProcess = 6'd19,
        WriteDataSrcDescriptor = 6'd20,
        WriteDataSrcSuccessor = 6'd21,
        WriteDataSrcChannelWorkspace = 6'd22,
        WriteDataSrcFrontQueue = 6'd23,
        WriteDataSrcBackQueue = 6'd24,
        WriteDataSrcWptr = 6'd25,
        WriteDataSrcFpHigh = 6'd26,
        WriteDataSrcSavedContext = 6'd27,
        WriteDataSrcTimeSet = 6'd28,
        WriteDataSrcSecondTimer = 6'd29,
        WriteDataSrcTimerWorkspace = 6'd30,
        WriteDataSrcWaiting = 6'd31,
        WriteDataSrcInsertTime = 6'd32,
        WriteDataSrcInsertNext = 6'd33,
        WriteDataSrcTimeNotSet = 6'd34,
        WriteDataSrcClock = 6'd35,
        WriteDataSrcReadData = 6'd36;
    localparam [2:0] OregSrcHold = 3'd0,
        OregSrcFpClear = 3'd1,
        OregSrcClear = 3'd2,
        OregSrcPrefix = 3'd3,
        OregSrcNegativePrefix = 3'd4;
    localparam [1:0] OpcodeSrcHold = 2'd0,
        OpcodeSrcZero = 2'd1,
        OpcodeSrcDecoded = 2'd2,
        OpcodeSrcTimer = 2'd3;
    localparam [2:0] ESrcHold = 3'd0,
        ESrcZero = 3'd1,
        ESrcAreg = 3'd2,
        ESrcChannel = 3'd3,
        ESrcReadData = 3'd4;
    localparam [2:0] ChannelSrcHold = 3'd0,
        ChannelSrcZero = 3'd1,
        ChannelSrcEreg = 3'd2,
        ChannelSrcReadData = 3'd3,
        ChannelSrcEngineProcess = 3'd4;
    localparam [2:0] IbaseSrcHold = 3'd0,
        IbaseSrcZero = 3'd1,
        IbaseSrcTransaction = 3'd2,
        IbaseSrcPrefetch = 3'd3,
        IbaseSrcFetch = 3'd4,
        IbaseSrcTimerRestore = 3'd5,
        IbaseSrcPrefetchNext = 3'd6;
    localparam [2:0] PadASrcHold = 3'd0,
        PadASrcZero = 3'd1,
        PadASrcEqualOperand = 3'd2,
        PadASrcSecondary = 3'd3,
        PadASrcShift = 3'd4,
        PadASrcDivide = 3'd5,
        PadASrcMultiply = 3'd6;
    localparam [2:0] PadBSrcHold = 3'd0,
        PadBSrcZero = 3'd1,
        PadBSrcBreg = 3'd2,
        PadBSrcSecondary = 3'd3,
        PadBSrcShift = 3'd4,
        PadBSrcDivide = 3'd5,
        PadBSrcMultiply = 3'd6;
    localparam [2:0] PadCSrcHold = 3'd0,
        PadCSrcZero = 3'd1,
        PadCSrcCreg = 3'd2,
        PadCSrcSecondary = 3'd3,
        PadCSrcShift = 3'd4,
        PadCSrcDivide = 3'd5,
        PadCSrcMultiply = 3'd6;
    localparam [2:0] MoveSourceSrcHold = 3'd0,
        MoveSourceSrcZero = 3'd1,
        MoveSourceSrcCreg = 3'd2,
        MoveSourceSrcByteStep = 3'd3,
        MoveSourceSrcWordStep = 3'd4,
        MoveSourceSrcReadData = 3'd5;
    localparam [2:0] MoveDestSrcHold = 3'd0,
        MoveDestSrcZero = 3'd1,
        MoveDestSrcBreg = 3'd2,
        MoveDestSrcByteStep = 3'd3,
        MoveDestSrcWordStep = 3'd4,
        MoveDestSrcReadData = 3'd5,
        MoveDestSrcCreg = 3'd6;
    localparam [2:0] MoveLengthSrcHold = 3'd0,
        MoveLengthSrcZero = 3'd1,
        MoveLengthSrcPositiveCount = 3'd2,
        MoveLengthSrcByteStep = 3'd3,
        MoveLengthSrcWordStep = 3'd4,
        MoveLengthSrcAreg = 3'd5,
        MoveLengthSrcReadData = 3'd6;
    localparam [2:0] Move2dSourceSrcHold = 3'd0,
        Move2dSourceSrcZero = 3'd1,
        Move2dSourceSrcWordStep = 3'd2,
        Move2dSourceSrcNextRow = 3'd3,
        Move2dSourceSrcCreg = 3'd4,
        Move2dSourceSrcByteStep = 3'd5,
        Move2dSourceSrcReadData = 3'd7;
    localparam [2:0] Move2dDestSrcHold = 3'd0,
        Move2dDestSrcZero = 3'd1,
        Move2dDestSrcWordStep = 3'd2,
        Move2dDestSrcNextRow = 3'd3,
        Move2dDestSrcBreg = 3'd4,
        Move2dDestSrcByteStep = 3'd5,
        Move2dDestSrcReadData = 3'd7;
    localparam [2:0] Move2dColumnSrcHold = 3'd0,
        Move2dColumnSrcZero = 3'd1,
        Move2dColumnSrcWordStep = 3'd2,
        Move2dColumnSrcRowStart = 3'd3,
        Move2dColumnSrcByteStep = 3'd4,
        Move2dColumnSrcReadData = 3'd5;
    localparam [1:0] Move2dRowsSrcHold = 2'd0,
        Move2dRowsSrcZero = 2'd1,
        Move2dRowsSrcRowStep = 2'd2,
        Move2dRowsSrcReadData = 2'd3;
    localparam [2:0] HighFrontSrcHold = 3'd0,
        HighFrontSrcEmpty = 3'd1,
        HighFrontSrcEnqueueAreg = 3'd2,
        HighFrontSrcAreg = 3'd3,
        HighFrontSrcEnqueueChannel = 3'd4,
        HighFrontSrcReadData = 3'd5,
        HighFrontSrcEnqueueTimer = 3'd6;
    localparam [2:0] LowFrontSrcHold = 3'd0,
        LowFrontSrcEmpty = 3'd1,
        LowFrontSrcEnqueueAreg = 3'd2,
        LowFrontSrcAreg = 3'd3,
        LowFrontSrcEnqueueWptr = 3'd4,
        LowFrontSrcEnqueueChannel = 3'd5,
        LowFrontSrcReadData = 3'd6,
        LowFrontSrcEnqueueTimer = 3'd7;
    localparam [2:0] HighBackSrcHold = 3'd0,
        HighBackSrcEmpty = 3'd1,
        HighBackSrcAregWorkspace = 3'd2,
        HighBackSrcAreg = 3'd3,
        HighBackSrcChannelWorkspace = 3'd4,
        HighBackSrcTimerWorkspace = 3'd5;
    localparam [2:0] LowBackSrcHold = 3'd0,
        LowBackSrcEmpty = 3'd1,
        LowBackSrcAregWorkspace = 3'd2,
        LowBackSrcAreg = 3'd3,
        LowBackSrcWorkspace = 3'd4,
        LowBackSrcChannelWorkspace = 3'd5,
        LowBackSrcTimerWorkspace = 3'd6;

    // Source-selector experiment: one final NBA per memory bus register.
    reg [5:0] wb_rd_addr_src;
    reg [5:0] wb_ram_waddr_o_src;
    reg [5:0] wb_ram_wdata_o_src;

    reg [4:0] wdesc_ptr_src;
    reg [2:0] mv_src_ptr_src;
    reg [2:0] mv_dst_ptr_src;
    reg [2:0] fptr0_ptr_src;
    reg [2:0] fptr1_ptr_src;
    reg [2:0] bptr0_ptr_src;
    reg [2:0] bptr1_ptr_src;
    always @(posedge clk_i) begin
        oreg_tmp_src = OregSrcHold;
        exe_op_tmp_src = OpcodeSrcHold;
        ereg_r_tmp_src = ESrcHold;
        ch_desc_tmp_src = ChannelSrcHold;
        ibase_tmp_src = IbaseSrcHold;
        pad_a_r_tmp_src = PadASrcHold;
        pad_b_r_tmp_src = PadBSrcHold;
        pad_c_r_tmp_src = PadCSrcHold;
        mv_len_tmp_src = MoveLengthSrcHold;
        m2d_src_tmp_src = Move2dSourceSrcHold;
        m2d_dst_tmp_src = Move2dDestSrcHold;
        m2d_col_tmp_src = Move2dColumnSrcHold;
        m2d_rows_tmp_src = Move2dRowsSrcHold;
        wdesc_ptr_src = WdescSrcHold;
        mv_src_ptr_src = MoveSourceSrcHold;
        mv_dst_ptr_src = MoveDestSrcHold;
        fptr0_ptr_src = HighFrontSrcHold;
        fptr1_ptr_src = LowFrontSrcHold;
        bptr0_ptr_src = HighBackSrcHold;
        bptr1_ptr_src = LowBackSrcHold;
        breg_wb_source = BSrcHold;
        creg_wb_source = CSrcHold;
        fetch_addr_wb_source = FetchSrcHold;
        fp_memory_a_source = 32'd0;
        a_wb_source = ASrcHold; // Hold unless an original write site selects a source.
        // Blocking temporaries choose a source; no pipeline register is added.
        wb_rd_addr_src = ReadAddrSrcHold;
        wb_ram_waddr_o_src = WriteAddrSrcHold;
        wb_ram_wdata_o_src = WriteDataSrcHold;

        if (rst_i || start_rst_r) begin
            act_fast_r <= 1'b0;
            reset_boot_pending_r <= rst_i && link_boot_mode;
            boot_entry_pending_r <= link_boot_mode;
            halt_snapshot_valid_r <= 1'b0;
            state <= (rst_i && link_boot_mode) ? StStart : StFetch;
            if (link_boot_mode) begin
                // Freeze once at reset assertion, not again on every held
                // edge. The release transfers this actual I/W to bootstrap
                // A/B, then installs the bootstrap polling workspace.
                if (soft_reset_active || state != StStart || start_rst_r) begin
                    fetch_addr_wb_source = FetchSrcResetIptr;
                    fetch_ibyte <= reset_live_iptr[1:0];
                end
            end else begin
                fetch_addr_wb_source = FetchSrcRomEntry;
                fetch_ibyte <= ROM_ENTRY[1:0];
            end
            insn_first  <= 1'b1;
            if (soft_reset_active || bootfromrom_i) begin
                a_wb_source = ASrcResetIptr;
                breg_wb_source = BSrcResetWdesc;
            end
            // ROM START leaves C untouched; link bootstrap supplies C when
            // count-load completes (Harriman appendix §6).
            if (!soft_reset_active || !bootfromrom_i) creg_wb_source = CSrcZero;
            if (!analyse_i) begin
                analyse_iptr_r <= 32'h0;
                analyse_wdesc_r <= 32'h0;
            end
            oreg_tmp_src = OregSrcClear;
            fp_mem_second_r <= 1'b0;
            fp_mem_low_r <= 32'd0;
            fp_mem_addr_r <= 32'd0;
            // ROM reset and link START install the low-priority MemStart
            // workspace. External link reset retains Wdesc until StStart
            // snapshots the interrupted context, then installs its polling
            // workspace. Moving this assignment earlier changes bootstrap B.
            // BootFromROM entry follows t425.pdf table 3.3.
            if (soft_reset_active && link_boot_mode)
                wdesc_ptr_src = WdescSrcMemStart;
            else if (bootfromrom_i)
                wdesc_ptr_src = WdescSrcMemStart;
            fptr0_ptr_src = HighFrontSrcEmpty; bptr0_ptr_src = HighBackSrcEmpty;
            fptr1_ptr_src = LowFrontSrcEmpty; bptr1_ptr_src = LowBackSrcEmpty;
            status_reg <= (analyse_i || soft_reset_active) ? (status_reg & 32'h80000080) : 32'h0;
            // Analyse-gated reset (t425.pdf 3.8): Error/HaltOnError (status_reg)
            // and EnableJ0Break are cleared at external reset unless Analyse
            // is asserted. START preserves those flags independently (appendix
            // §6). analysed_r reports the analyse reset to testpranal.
            analysed_r   <= analyse_i;
            error_halt_r <= 1'b0;
            analyse_halt_r <= 1'b0;
            boot_hold_r <= 1'b0;
            // start (0x1FF) soft reset: consume the pulse (self-clearing).
            start_rst_r <= 1'b0;
            // debugger / timer-interrupt flags: reset clears EnableJ0Break
            // (unless Analyse; t425.pdf 3.8) and leaves both timer interrupts
            // enabled (tn61).
            if (!analyse_i && !soft_reset_active) j0break_r <= 1'b0;
            tint_en0_r  <= 1'b1; tint_en1_r <= 1'b1;
            brk_base    <= 32'h0; brk_w <= 32'h0; brk_i <= 32'h0;
            save_cnt    <= 4'd0;
            deq_level   <= 1'b0;
            act_from_op <= 1'b0;
            endp_phase  <= 1'b0;
            lend_phase  <= 1'b0;
            save_desc   <= 32'h0;
            save_fire   <= 1'b0;
            // timer state: clocks at zero, no pending queues. The TPtr
            // head words themselves are initialised by the loader (the
            // reset-hardware convention, invisible to the trace).
            clk0_r      <= 32'h0;           clk1_r <= 32'h0;
            phase_r     <= 6'h0;
            slice_ticks_r <= 10'd0;
            slice_count_r <= 2'd0;
            ts_pc <= 32'h0; ts_op <= 32'h0;
            ts_a  <= 32'h0; ts_b  <= 32'h0; ts_c <= 32'h0;
            ts_wptr <= 32'h0; ts_fn <= 4'h0; ts_lend <= 1'b0;
            tnext0_r    <= 32'h0;           tnext1_r <= 32'h0;
            ten0_r      <= 1'b0;            ten1_r <= 1'b0;
            tm_q        <= 1'b0;            fire_idle <= 1'b0;
            tm_front    <= 32'h0;           tm_second <= 32'h0;
            timer_live_r <= 1'b0;
            timer_saved_r <= 1'b0;
            timer_pc_r <= 32'b0;
            timer_op_r <= 32'b0; timer_fn_r <= 4'b0;
            timer_wdesc_r <= 32'b0;
            ins_time    <= 32'h0;           ins_prev_addr <= 32'h0;
            ins_subsequent <= 32'h0;        ins_head <= 32'h0;
            del_prev    <= 32'h0;           del_sub  <= 32'h0;
            del_head    <= 32'h0;
            retire_valid_r <= 1'b0;
            wr_valid_o    <= 1'b0;
            wr_copy_word_o <= 1'b0;
            ram_wr_o      <= 1'b0;
            wr_be_r     <= 4'hF;
            call_idx    <= 2'd0;
            call_pf_eligible_r <= 1'b0;
            div_start_r <= 1'b0;
            // fetch/decode/move/channel working state and the div/mul input
            // latches: reset them too so the "reset every register"
            // invariant holds (docs/maintenance.md). None of this is
            // architecturally live until the first fetch/op.
            ireg         <= 32'h0;
            iword_dirty_r <= 1'b0;
            ibase_tmp_src = IbaseSrcZero;
            ibyte        <= 2'd0;
            pf_valid     <= 1'b0;
            pf_word      <= 32'h0;
            pf_addr      <= 32'h0;
            br_pf        <= 1'b0;
            insn_pc      <= 32'h0;
            pad_a_r_tmp_src = PadASrcZero; pad_b_r_tmp_src = PadBSrcZero; pad_c_r_tmp_src = PadCSrcZero;
            pad_set_error_r <= 1'b0; pad_clear_error_r <= 1'b0;
            timing_elapsed_r <= 7'd0; timing_target_r <= 7'd1;
            sched_live_r <= 1'b0; sched_done_r <= 1'b0; sched_retire_pending_r <= 1'b0;
            sched_end_r <= 1'b0; sched_elapsed_r <= 6'd0; sched_target_r <= 6'd0;
            sched_analyse_r <= 1'b0; sched_point_r <= 1'b0;
            sched_pri_r <= 1'b0; sched_iptr_r <= 32'd0; sched_wdesc_r <= 32'd0;
            sched_idle_next_r <= StHalt; endp_fast_r <= 1'b0; snp_fast_r <= 1'b0;
            sched_resume_r <= 2'd0; sched_resume_next_r <= StFetch;
            sched_move_entry_r <= 1'b0;
            exe_fn       <= 4'h0;
            exe_op_tmp_src = OpcodeSrcZero;
            exe_next     <= 32'h0;
            wb_rd_addr_src = ReadAddrSrcZero;
            mv_pad       <= 2'd0;
            mv_src_ptr_src = MoveSourceSrcZero;
            mv_dst_ptr_src = MoveDestSrcZero;
            mv_len_tmp_src = MoveLengthSrcZero;
            mv_resume    <= 1'b0;
            m2d_src_tmp_src = Move2dSourceSrcZero;
            m2d_dst_tmp_src = Move2dDestSrcZero;
            m2d_rows_tmp_src = Move2dRowsSrcZero;
            m2d_col_tmp_src = Move2dColumnSrcZero;
            m2d_row_word_ok_r <= 1'b0;
            m2d_width    <= 32'h0;
            m2d_sstr     <= 32'h0;
            m2d_dstr     <= 32'h0;
            m2d_resume   <= 1'b0;
            m2d_variant  <= 2'd0;
            m2d_rst_r    <= 1'b0;
            m2d_word_active <= 1'b0;
            m2d_row_pad <= 5'd0;
            m2d_first_row <= 1'b0;
            ereg_r_tmp_src = ESrcZero;
            dreg_r       <= 32'h0;
            ch_desc_tmp_src = ChannelSrcZero;
            ch_isout     <= 1'b0;
            ch_run_after <= 1'b0;
            ch_cnt       <= 2'd0;
            div_sign_b   <= 1'b0;
            div_sign_q   <= 1'b0;
            div_dd_r     <= 64'h0;
            div_dv_r     <= 32'h0;
            div_err_r    <= 1'b0;
            mul_a_r      <= 32'h0;
            mul_b_r      <= 32'h0;
            // committed-trace and CPU write-channel output registers
            trace_pc_o   <= 32'h0;
            retire_fn_r   <= 4'h0;
            retire_op_r   <= 32'h0;
            retire_deschedules_r <= instruction_deschedules(4'h0, 32'h0);
            trace_a_o    <= 32'h0;
            trace_b_o    <= 32'h0;
            trace_c_o    <= 32'h0;
            trace_wptr_o <= 32'h0;
            wr_addr_o    <= 32'h0;
            wr_data_o    <= 32'h0;
            wb_ram_waddr_o_src = WriteAddrSrcZero;
            wb_ram_wdata_o_src = WriteDataSrcZero;
            // memory sequencer
            mem_busy     <= 1'b0;
            mem_gap      <= 1'b0;
            mem_wr_pend  <= 1'b0;
            mem_rdone    <= 1'b1;
            mem_wr_addr  <= 32'h0;
            mem_wr_be    <= 4'hF;
            mem_wr_data  <= 32'h0;
            mem_xaddr    <= 32'h0;
            mem_xwr      <= 1'b0;
            mem_xwbe     <= 4'hF;
            mem_xwdata   <= 32'h0;
            mem_rdata_r  <= 32'h0;
            mem_pf       <= 1'b0;
            mem_xpf      <= 1'b0;
            fast_ld_r    <= 1'b0;
            lend_pad_r <= 3'd0;
            lend_continue_r <= 1'b0;
            control_pad_r <= 2'd0;
            break_pad_r <= 3'd0;
            seq_pf_wait  <= 1'b0;
            // link engine interface
            ecmd_wait_r     <= 1'b0;
            eng_step_o      <= 1'b0;
            pump_count_r <= 3'd0;
            pump_credit_r <= 1'b0;
            hard_hc         <= 3'd0;
            hard_chan_addr  <= 32'h0;
            eng_tok         <= 3'd0;
            eng_hc          <= 3'd0;
            eng_proc        <= 32'h0;
            rst_old         <= 32'h0;
            // Phase 7c event channel reset (t425.pdf section 6): EventAck and
            // EventWaiting low. EventReq should be low at reset; if it is high
            // the request is ignored until it goes low and high again, so the
            // arm latch starts clear in that case.
            hard_is_event   <= 1'b0;
            eng_is_event    <= 1'b0;
            event_ack_r     <= 1'b0;
            event_waiting_r <= 1'b0;
            event_arm_r     <= ~eventreq_i;
            event_pri_r     <= 1'b0;
            event_enabled_r <= 1'b0;
            event_notified_r <= 1'b0;
            testchan_sel_r  <= 3'd0;
            testchan_push_r <= 32'h0;
        end else begin
            if (reset_boot_pending_r) begin
                // Reset repeats START's first microword. On release, capture
                // the held live context once (BC/87 in decoded T425C START),
                // then enter the link poll with Wdesc = MemStart | low priority.
                a_wb_source = ASrcFetchByte;
                breg_wb_source = BSrcWdesc;
                wdesc_ptr_src = WdescSrcMemStart;
                reset_boot_pending_r <= 1'b0;
                state <= StFetch;
            end
            // Phase 7: free-running timer-clock advance. Whenever the tick
            // source is high this cycle, the hi clock ticks and the 6-bit
            // phase divider advances; the lo clock ticks on every 64th
            // rollover (TN51 1:64). Centralising it here means a real-time
            // tick_i (SELF_TICK=0) advances the clocks on every cycle the
            // external pulse is high, independent of which FSM state the
            // core is in (previously the advance was duplicated at the
            // commit / move / 2D-move / idle sites, so ticks were dropped
            // whenever the core sat in fetch/decode/scheduler states). In
            // fast mode tick_i == tmr_step_o, which is high on exactly the
            // cycles those four sites gated on, so the schedule is
            // unchanged. sttimer's later ClockReg write in this same block
            // wins over this increment (last assignment), and it leaves
            // phase_r alone, matching the golden model's deterministic
            // divider (golden.py _tick_clocks).
            if (tick_s) begin
                clk0_r  <= clk0_r + 32'd1;
                phase_r <= phase_r + 6'd1;
                if (phase_r == 6'h3F)
                    clk1_r <= clk1_r + 32'd1;
            end
            if (eng_cmd_valid_o) ecmd_wait_r <= 1'b1;
            else if (eng_cmd_done_i) ecmd_wait_r <= 1'b0;
            retire_valid_r <= 1'b0;
            br_pf         <= 1'b0;   // re-armed by the sequencer on a branch issue
            seq_pf_wait   <= 1'b0;   // S4: re-armed on a fast-load prefetch issue
            fast_ld_r     <= 1'b0;   // S3: re-armed by the fast-load decode
            // Phase 7: latch a committed descheduling instruction for the
            // Analyse halt. retire_valid_r (registered) is high the cycle after
            // the commit, when retire_fn_r/retire_op_r hold the committed
            // instruction; the StFetch that follows may be delayed by the
            // memory sequencer, so latch here rather than test in StFetch.
            if (retire_valid_r && analyse_i && retire_deschedules)
                analyse_halt_r <= 1'b1;
            wr_valid_o    <= 1'b0;
            wr_copy_word_o <= 1'b0;
            // Keep a routed write until the sequencer can capture it. A
            // background prefetch can outlive the producer's single FSM
            // step; wr_act backpressures that FSM while the payload waits.
            // Architectural write observations above remain one-cycle pulses.
            if (!(mem_busy && mem_pf)) ram_wr_o <= 1'b0;
            // Fetch-ahead invalidation (pipelined-core M1/M2). The buffer only
            // describes the successor of the word being decoded, so it is
            // dropped whenever the core restarts a fetch (control transfer or
            // fallback), halts or errors. A CPU store is precise (M2): it drops
            // the buffer only when the armed write targets the buffered word
            // (wr_hits_pf), so a store elsewhere - including any `ldl`/`stl`
            // workspace traffic - leaves the buffer live across the memory op.
            // It is also dropped while the link engine is active/busy or has a
            // pending event: the engine DMA can write RAM (boot load and
            // hard-channel in), including code, and such a write is invisible to
            // the CPU - dropping the whole buffer is the conservative guard.
            // Completion must not resurrect a word invalidated by a fast
            // store on this same edge.
            if (wr_hits_iword) iword_dirty_r <= 1'b1;
            if (wr_hits_pf || (state == StFetch) || (state == StError) ||
                (state == StHalt) || eng_pump_active_i || eng_busy_i ||
                eng_pend0_valid_i || eng_pend1_valid_i)
                pf_valid <= 1'b0;
            // Preserve the byte lanes with a pending routed write.
            if (!(mem_busy && mem_pf && wr_act))
                wr_be_r <= 4'hF;    // word write unless a byte path overrides
            div_start_r <= 1'b0;
            // link engine interface defaults (pulses asserted in the FSM)
            eng_step_o      <= 1'b0;
            if (TRANSPORT_BOUNDED && eng_step_o && pump_count_r < 3'd4)
                pump_count_r <= pump_count_r + 3'd1;
            if (pump_credit_r || !eng_pump_active_i) pump_count_r <= 3'd0;
            if (TRANSPORT_BOUNDED && body_en &&
                ((decode_byte_accept && dfn != 4'h2 && dfn != 4'h6) ||
                 ((state == StMoveWr)) ||
                 (((state == StMove) || (state == StChCopy) || (state == StM2dCopy)) &&
                  !pump_required && !hi_move_wake) || (state == StIdle)))
                pump_credit_r <= 1'b0;
            // Phase 7c event channel level handling (t425.pdf section 6):
            // EventReq low re-arms the edge latch and drops EventAck; the wake
            // itself (in StEngH1 / StIdle / StDecode) sets EventAck high and
            // clears the latch, both overriding these defaults.
            if (!eventreq_i) begin
                event_arm_r <= 1'b1;
                event_notified_r <= 1'b0;
                event_ack_r <= 1'b0;
            end
            // boot-from-link: when the engine releases the hold, adopt its
            // computed workspace descriptor before the first fetch. This
            // overrides only the reset-time bootstrap descriptor; no FSM state writes
            // wdesc in the same cycle (the core is still in StFetch).
            boot_hold_r <= boot_hold_i;
            if (!boot_hold_i && boot_hold_r) begin
                act_fast_r <= 1'b0;
                boot_entry_pending_r <= 1'b0;
                if (link_boot_mode) begin
                    fetch_addr_wb_source = FetchSrcMemStart;
                    fetch_ibyte <= MEM_START[1:0];
                end
                wdesc_ptr_src = WdescSrcBootWptr;
                creg_wb_source = CSrcBootChannel;   // C = the boot link's input channel (F12)
            end
            if (fp_aux_restore) begin
                fp_error_r <= fp_aux_error;
                fp_round_r <= fp_aux_round;
            end
            if (fp_apply) begin
                fp_error_r <= fp_error_r || fp_exec_error_r;
                fp_round_r <= 2'd0;
            end
            // SliceCount follows the timer source, not instruction latency.
            // SELF_TICK supplies the existing virtual commit/copy quanta;
            // an external tick counts real elapsed time during execution.
            // Idle and boot time do not consume a process's time slice.
            if (tick_s && (wptr != NOT_PROCESS) && !boot_hold_i &&
                !memory_init_hold_i &&
                !analyse_rom_wait &&
                (state != StHalt) && (state != StStart)) begin
                if (slice_ticks_r == 10'd1023) begin
                    slice_ticks_r <= 10'd0;
                    if (slice_count_r < 2'd2)
                        slice_count_r <= slice_count_r + 2'd1;
                end else begin
                    slice_ticks_r <= slice_ticks_r + 10'd1;
                end
            end

            // --------------------------------------------------------------
            // Memory sequencer (stage A). One transfer at a time; the FSM
            // body only runs when the step has no outstanding memory work
            // (body_en, computed above). A read is always issued before an
            // armed write, so a read of an address being written this step
            // still returns the pre-write value - the old combinational-read
            // + delayed-write ordering.
            if (!mem_busy) begin
                if (mem_start) begin
                    mem_busy    <= 1'b1;
                    mem_pf      <= pf_any;       // prefetch vs architectural
                    mem_xpf     <= fetch_rd_act || pf_any;  // fetch-port transfer
                    mem_wr_pend <= wr_act;
                    mem_rdone   <= ~(rd_act || pf_any);
                    mem_wr_addr <= ram_waddr_o;
                    mem_wr_be   <= wr_be_r;
                    mem_wr_data <= ram_wdata_o;
                    mem_xwr     <= ~(rd_act || pf_any);  // read first / prefetch is a read
                    mem_xaddr   <= start_addr;
                    mem_xwbe    <= (rd_act || pf_any) ? 4'hF : wr_be_r;
                    mem_xwdata  <= (rd_act || pf_any) ? 32'h0 : ram_wdata_o;
                    if (pf_any) begin
                        pf_addr <= pf_issue_addr;
                        br_pf   <= dec_br;   // M3: adopt target in StFetch
                        // A CALL target can replace a buffered sequential word.
                        if (call_pf_issue) pf_valid <= 1'b0;
                    end
                    // S4: a fast-load boundary prefetch is a *sequential*
                    // read; the StFetch that follows waits for it (seq_pf_wait)
                    // instead of fetching afresh. Cleared by the default every
                    // other cycle, exactly like br_pf.
                    seq_pf_wait <= pf_issue_ld || cj_not_boundary ||
                        ((state == StDecode) && (ibyte == 2'd3) &&
                         ((dfn == 4'h2) || (dfn == 4'h6)));
                 end
             end else if (mem_gap) begin
                // one idle cycle between the read and its write so the memif
                // payload stays stable for each req assertion; load the write
                // payload here, then request it next cycle
                mem_xwr     <= 1'b1;
                mem_xaddr   <= mem_wr_addr;
                mem_xwbe    <= mem_wr_be;
                mem_xwdata  <= mem_wr_data;
                mem_gap     <= 1'b0;
            end else if (!mem_xwr) begin
                if (ready_xfer) begin
                    if (mem_pf) begin
                        // background prefetch: fill the buffer, never the
                        // architectural read-data or trace path
                        pf_word  <= rdata_xfer;
                        pf_valid <= !wr_hits_pf && !eng_pump_active_i &&
                                    !eng_busy_i && !eng_pend0_valid_i &&
                                    !eng_pend1_valid_i;
                        mem_busy <= 1'b0;
                    end else begin
                        mem_rdata_r <= completion_rdata;
                        mem_rdone   <= 1'b1;
                        if (mem_wr_pend) mem_gap    <= 1'b1;
                        else             mem_busy   <= 1'b0;
                    end
                end
            end else begin
                if (ready_xfer)
                    mem_busy <= 1'b0;
            end

            // Arithmetic units have no memory transaction and run every clock;
            // completion must not wait on speculative fetch bookkeeping.
            if ((ACCURATE_INSTRUCTION_TIMING != 0) &&
                ((state == StPad) || (state == StMul) || (state == StDiv) || (state == StShift)))
                timing_elapsed_r <= timing_elapsed_r + 7'd1;
            if (sched_live_r && sched_point_r && analyse_i)
                sched_analyse_r <= 1'b1;
            if (sched_live_r && sched_elapsed_r != 6'd63)
                sched_elapsed_r <= sched_elapsed_r + 6'd1;
            if (!reset_boot_pending_r && !boot_entry_pending_r &&
                (body_en || (state == StShift) || (state == StCrc) || (state == StMul) ||
                 (state == StPad) || ((ACCURATE_INSTRUCTION_TIMING != 0) && (state == StDiv)))) begin
            case (state)
                // ------------------------------------------------------
                // A pending deschedule request (GotoSNP) is serviced before
                // anything else - even before decoding the next byte of the
                // instruction stream. The dying process already saved
                // Iptr.s = next-instruction address, so the in-flight fetch
                // is discarded; the resumed process reloads fetch state.
                StFetch: begin
                    if (error_halt_r || analyse_halt_r ||
                        (retire_valid_r && analyse_i && retire_deschedules)) begin
                        // Phase 7 halts (t425.pdf 3.8/3.9): HaltOnError (Error
                        // rose 0->1 while HaltOnError set) and the Analyse
                        // descheduling halt. Stop with no further trace; the
                        // committing instruction's record was already emitted.
                        // The retire_deschedules term catches the immediate commit;
                        // the registered latches catch a memory-sequencer-
                        // delayed StFetch.
                        if ((analyse_halt_r || (retire_valid_r && analyse_i && retire_deschedules)) &&
                            !sched_analyse_r) begin
                            analysed_r <= 1'b1;
                            halt_snapshot_valid_r <= 1'b1;
                            analyse_iptr_r <= fetch_addr | {30'b0, fetch_ibyte};
                            analyse_wdesc_r <= wdesc;
                        end
                        if (error_halt_r) begin
                            halt_snapshot_valid_r <= 1'b1;
                            analyse_iptr_r <= error_stop_iptr;
                            analyse_wdesc_r <= wdesc;
                            fetch_addr_wb_source = FetchSrcErrorIptr;
                            fetch_ibyte <= error_stop_iptr[1:0];
                        end
                        error_halt_r   <= 1'b0;
                        analyse_halt_r <= 1'b0;
                        state <= StHalt;
                    end else if (memory_init_hold_i ||
                                 (boot_hold_i && !bootfromrom_i) || analyse_rom_wait) begin
                        // Startup memory hold applies to both boot modes. Link
                        // hold preserves its separate W/C adoption contract.
                        // Keep execution here without touching RAM or trace
                        state <= StFetch;
                    end else if (status_reg[1]) begin
                        state <= StSnp;
                    end else if (fetch_pf_pending && ready_xfer) begin
                        // Adopt any matching branch/sequential prefetch on
                        // its ready edge. Intent markers may already have
                        // cleared during a longer wait; the latched matching
                        // transaction owns this response. Clear the buffer
                        // after the sequencer fill so it is not adopted twice.
                        ireg     <= rdata_xfer;
                        iword_dirty_r <= 1'b0;
                        ibase_tmp_src = IbaseSrcTransaction;
                        ibyte    <= fetch_ibyte;
                        pf_valid <= 1'b0;
                        state    <= StDecode;
                    end else if (br_pf && !mem_busy && pf_valid &&
                                 (pf_addr == fetch_addr)) begin
                        // defensive: the prefetch completed but the ready-cycle
                        // body did not run; adopt the registered buffer.
                        ireg     <= pf_word;
                        iword_dirty_r <= 1'b0;
                        ibase_tmp_src = IbaseSrcPrefetch;
                        ibyte    <= fetch_ibyte;
                        pf_valid <= 1'b0;
                        state    <= StDecode;
                    end else if (seq_pf_wait && !mem_busy && pf_valid &&
                                 (pf_addr == fetch_addr)) begin
                        // defensive: the sequential prefetch completed but the
                        // ready-cycle body did not run; adopt the buffer.
                        ireg     <= pf_word;
                        iword_dirty_r <= 1'b0;
                        ibase_tmp_src = IbaseSrcPrefetch;
                        ibyte    <= fetch_ibyte;
                        pf_valid <= 1'b0;
                        state    <= StDecode;
                    end else if (fetch_pf_pending) begin
                        // Speculation does not stall the instruction body, but
                        // StFetch must wait for its word rather than consume
                        // stale architectural read data before the ready edge.
                        state <= StFetch;
                    end else begin
                        ireg  <= fetch_body_rdata;
                        iword_dirty_r <= 1'b0;
                        ibase_tmp_src = IbaseSrcFetch;
                        ibyte <= fetch_ibyte;
                        state <= StDecode;
                    end
                end

                // ------------------------------------------------------
                StDecode: begin
                    if (memory_init_hold_i || fp_issue_blocked) begin
                        state <= StDecode;
                    end else if (error_halt_r || analyse_halt_r ||
                        (retire_valid_r && analyse_i && retire_deschedules)) begin
                        // Phase 7 halt (t425.pdf 3.8/3.9): the committed
                        // instruction may loop back through StDecode (not
                        // StFetch) when ibyte != 3, so the halt is checked at
                        // both instruction-boundary states.
                        if ((analyse_halt_r || (retire_valid_r && analyse_i && retire_deschedules)) &&
                            !sched_analyse_r) begin
                            analysed_r <= 1'b1;
                            halt_snapshot_valid_r <= 1'b1;
                            analyse_iptr_r <= pc_now;
                            analyse_wdesc_r <= wdesc;
                        end
                        if (error_halt_r) begin
                            halt_snapshot_valid_r <= 1'b1;
                            analyse_iptr_r <= error_stop_iptr;
                            analyse_wdesc_r <= wdesc;
                            fetch_addr_wb_source = FetchSrcErrorIptr;
                            fetch_ibyte <= error_stop_iptr[1:0];
                        end
                        error_halt_r   <= 1'b0;
                        analyse_halt_r <= 1'b0;
                        state <= StHalt;
                    end else if (sched_hold_decode) begin
                        if ({1'b0, sched_elapsed_r} + 7'd2 >= {1'b0, sched_target_r})
                            sched_emit_retirement(1'b1);
                    end else if (iword_dirty_r) begin
                        // Sequential decode must see the completed store.
                        // Preserve oreg/insn_first if the next byte is part
                        // of a prefixed instruction crossing a word boundary.
                        fetch_addr_wb_source = FetchSrcCurrentWord;
                        fetch_ibyte <= ibyte;
                        state <= StFetch;
                    end else if (status_reg[1]) begin
                        // deschedule requested by the previous commit:
                        // drop this decode (the process saved its Iptr)
                        state <= StSnp;
                    end else if (insn_first && pump_required) begin
                        // transport: pump to quiescence before servicing
                        // (mirrors golden step()'s engine.pump())
                        state <= StEngPump;
                    end else if (insn_first && ten0_r && tint_en0_r &&
                                 deadline_reached_tick(clk0_r, tnext0_r, tick_s)) begin
                        // hi-priority timer due: preempt at the instruction
                        // boundary (the golden model checks after each
                        // committed instruction)
                        tm_q      <= 1'b0;
                        fire_idle <= 1'b0;
                        state     <= StFireA;
                    end else if (insn_first && eng_pend0_valid_i &&
                                 (eng_pend0_tok_i != ENG_EVT_FALSE)) begin
                        // hi-priority engine event (HandleChannelRequest)
                        eng_hc  <= eng_pend0_hc_i;
                        eng_tok <= eng_pend0_tok_i;
                        eng_is_event <= 1'b0;
                        state   <= StEngH0;
                    end else if (insn_first && event_pending && (event_pri_r == 1'b0)) begin
                        // hi-priority event wake (t425.pdf section 6): the
                        // parked event process runs as a RunRequest on hc 8
                        // served by the engine-event path (StEngH0/StEngH1).
                        eng_is_event <= 1'b1;
                        eng_tok      <= event_waiting_r ? ENG_EVT_RUN : ENG_EVT_READY;
                        state        <= StEngH0;
                    end else if (insn_first && (wdesc[0] == 1'b1) &&
                                 ten1_r && tint_en1_r &&
                                 deadline_reached_tick(clk1_r, tnext1_r, tick_s & (phase_r == 6'h3F))) begin
                        // lo-priority timer due, machine running low
                        tm_q      <= 1'b1;
                        fire_idle <= 1'b0;
                        state     <= StFireA;
                    end else if (insn_first && (wdesc[0] == 1'b1) &&
                                 eng_pend1_valid_i) begin
                        // lo-priority engine event (only while running low)
                        eng_hc  <= eng_pend1_hc_i;
                        eng_tok <= eng_pend1_tok_i;
                        eng_is_event <= 1'b0;
                        state   <= StEngH0;
                    end else if (insn_first && (wdesc[0] == 1'b1) &&
                                 event_pending &&
                                 (event_pri_r == 1'b1)) begin
                        // lo-priority event wake (only while running low)
                        eng_is_event <= 1'b1;
                        eng_tok      <= event_waiting_r ? ENG_EVT_RUN : ENG_EVT_READY;
                        state        <= StEngH0;
                    end else if (status_reg[3]) begin
                        fetch_addr_wb_source = FetchSrcCurrentPc;
                        fetch_ibyte <= pc_now[1:0];
                        if (status_reg[9]) begin
                            m2d_resume <= 1'b1;
                            state <= StM2dCopy;
                        end else begin
                            mv_resume <= 1'b1;
                            state <= StMove;
                        end
                    end else begin
                        if (insn_first) begin
                            insn_pc    <= pc_now;
                            insn_first <= 1'b0;
                        end
                        if (sched_arm) begin
                            sched_live_r <= 1'b1; sched_done_r <= 1'b0;
                            sched_retire_pending_r <= 1'b0; sched_elapsed_r <= 6'd0;
                            sched_end_r <= (op_now == SEC_ENDP);
                            sched_point_r <= (op_now == SEC_STARTP || op_now == SEC_ENDP);
                            sched_analyse_r <= analyse_i && (op_now == SEC_STARTP || op_now == SEC_ENDP);
                            sched_pri_r <= pri; sched_iptr_r <= next_now; sched_wdesc_r <= wdesc;
                            sched_resume_r <= 2'd0;
                            if (op_now == SEC_RUNP) begin
                                if (!pri) sched_target_r <= (areg[0] ? fptr1 : fptr0) == NOT_PROCESS ? 6'd8 : 6'd9;
                                else if (!areg[0]) sched_target_r <= wptr == NOT_PROCESS ? 6'd10 : 6'd18;
                                else if (wptr == NOT_PROCESS) sched_target_r <= 6'd8;
                                else sched_target_r <= fptr1 == NOT_PROCESS ? 6'd9 : 6'd10;
                            end else if (op_now == SEC_STARTP) begin
                                if (!pri) sched_target_r <= fptr0 == NOT_PROCESS ? 6'd10 : 6'd11;
                                else if (wptr == NOT_PROCESS) sched_target_r <= 6'd10;
                                else sched_target_r <= fptr1 == NOT_PROCESS ? 6'd11 : 6'd12;
                            end else if (pri) begin
                                if (fptr1 == NOT_PROCESS) sched_target_r <= op_now == SEC_ENDP ? 6'd4 : 6'd3;
                                else sched_target_r <= (fptr1 == bptr1 ? 6'd10 : 6'd11) + (op_now == SEC_ENDP ? 6'd1 : 6'd0);
                            end else begin
                                if (fptr0 == NOT_PROCESS) sched_target_r <= op_now == SEC_ENDP ? 6'd19 : 6'd18;
                                else sched_target_r <= (fptr0 == bptr0 ? 6'd10 : 6'd11) + (op_now == SEC_ENDP ? 6'd1 : 6'd0);
                            end
                        end
                        exe_next <= next_now;

                        if (dfn == 4'h2) begin                     // pfix
                            oreg_tmp_src = OregSrcPrefix;
                            ibyte <= ibyte + 2'd1;
                            if (ibyte == 2'd3) begin
                                fetch_addr_wb_source = FetchSrcNextWord;
                                fetch_ibyte <= 2'd0;
                                seq_pf_wait <= (mem_busy && mem_pf && (mem_xaddr == pf_next_addr)) ||
                                    (mem_start && pf_any && (pf_issue_addr == pf_next_addr));
                                state       <= StFetch;
                            end
                        end else if (dfn == 4'h6) begin            // nfix
                            oreg_tmp_src = OregSrcNegativePrefix;
                            ibyte <= ibyte + 2'd1;
                            if (ibyte == 2'd3) begin
                                fetch_addr_wb_source = FetchSrcNextWord;
                                fetch_ibyte <= 2'd0;
                                seq_pf_wait <= (mem_busy && mem_pf && (mem_xaddr == pf_next_addr)) ||
                                    (mem_start && pf_any && (pf_issue_addr == pf_next_addr));
                                state       <= StFetch;
                            end

                        end else begin                             // execute
                                exe_fn <= dfn;
                                exe_op_tmp_src = OpcodeSrcDecoded;
                                timing_elapsed_r <= 7'd1;
                                timing_target_r <= (dfn == 4'hC) ? 7'd2 : timed_sec_target;
                            case (dfn)
                                // j: unconditional jump (timeslice: Phase 3).
                                // j0 breakpoint (tn61): with EnableJ0BreakFlag
                                // set a j whose operand is 0 swaps the process
                                // context above MemStart instead of jumping.
                                4'h0: begin
                                    if ((op_now == 32'h0) && j0break_r) begin
                                        exe_fn   <= 4'h0;
                                        exe_op_tmp_src = OpcodeSrcZero;
                                        break_pad_r <= pri ? 3'd4 : 3'd2;
                                        brk_base <= MEM_START + (pri ? 32'd8 : 32'd0);
                                        wb_rd_addr_src = ReadAddrSrcBreakBank;
                                        state    <= StBreak0;
                                    end else if (pri && (slice_count_r >= 2'd2)) begin
                                        // low-priority timeslice: save the
                                        // jump target as the resume point and
                                        // requeue (github:pahihu/t4 D_check).
                                        ts_lend <= 1'b0;
                                        state   <= StTsIptr;
                                    end else if (ACCURATE_INSTRUCTION_TIMING != 0) begin
                                        control_pad_r <= 2'd1;
                                        state <= StControlPad;
                                    end else begin
                                        retire_valid_r <= 1'b1;
                                        trace_pc_o  <= (ENABLE_OBSERVATION != 0) ? (insn_first ? pc_now : insn_pc) : 32'd0;
                                        retire_metadata(dfn, op_now);
                                        trace_a_o   <= (ENABLE_OBSERVATION != 0) ? (areg) : 32'd0; trace_b_o <= (ENABLE_OBSERVATION != 0) ? (breg) : 32'd0;
                                        trace_c_o   <= (ENABLE_OBSERVATION != 0) ? (creg) : 32'd0; trace_wptr_o <= (ENABLE_OBSERVATION != 0) ? (wptr) : 32'd0;
                                        oreg_tmp_src = OregSrcClear;
                                        fetch_addr_wb_source = FetchSrcBranchTarget;
                                        fetch_ibyte <= tgt_now[1:0];
                                        insn_first  <= 1'b1;
                                        state       <= StFetch;
                                    end
                                end

                                // ldc: push constant
                                4'h4: begin
                                    creg_wb_source = CSrcBreg; breg_wb_source = BSrcAreg; a_wb_source = ASrcOperand;
                                    oreg_tmp_src = OregSrcClear;
                                    insn_first <= 1'b1;
                                    retire_valid_r <= 1'b1;
                                    trace_pc_o  <= (ENABLE_OBSERVATION != 0) ? (insn_first ? pc_now : insn_pc) : 32'd0;
                                    retire_metadata(dfn, op_now);
                                    trace_a_o   <= (ENABLE_OBSERVATION != 0) ? (op_now) : 32'd0; trace_b_o <= (ENABLE_OBSERVATION != 0) ? (areg) : 32'd0; trace_c_o <= (ENABLE_OBSERVATION != 0) ? (breg) : 32'd0;
                                    trace_wptr_o<= (ENABLE_OBSERVATION != 0) ? (wptr) : 32'd0;
                                    ibyte <= ibyte + 2'd1;
                                    if (ibyte == 2'd3) begin
                                        fetch_addr_wb_source = FetchSrcNextWord;
                                        fetch_ibyte <= 2'd0;
                                        state       <= StFetch;
                                    end
                                end

                                // ldlp: push local pointer (wptr + 4*op)
                                4'h1: begin
                                    creg_wb_source = CSrcBreg; breg_wb_source = BSrcAreg; a_wb_source = ASrcLocal;
                                    oreg_tmp_src = OregSrcClear;
                                    insn_first <= 1'b1;
                                    retire_valid_r <= 1'b1;
                                    trace_pc_o  <= (ENABLE_OBSERVATION != 0) ? (insn_first ? pc_now : insn_pc) : 32'd0;
                                    retire_metadata(dfn, op_now);
                                    trace_a_o   <= (ENABLE_OBSERVATION != 0) ? (a_local) : 32'd0; trace_b_o <= (ENABLE_OBSERVATION != 0) ? (areg) : 32'd0; trace_c_o <= (ENABLE_OBSERVATION != 0) ? (breg) : 32'd0;
                                    trace_wptr_o<= (ENABLE_OBSERVATION != 0) ? (wptr) : 32'd0;
                                    ibyte <= ibyte + 2'd1;
                                    if (ibyte == 2'd3) begin
                                        fetch_addr_wb_source = FetchSrcNextWord;
                                        fetch_ibyte <= 2'd0;
                                        state       <= StFetch;
                                    end
                                end

                                // adc: add constant (overflow sets error flag)
                                4'h8: begin
                                    a_wb_source = ASrcAdc;
                                    oreg_tmp_src = OregSrcClear;
                                    insn_first <= 1'b1;
                                    if (adc_ovf) begin
                                        status_reg[31] <= 1'b1;
                                        // HaltOnError: only a 0->1 Error rise halts
                                        if (!status_reg[31] && status_reg[7])
                                            error_halt_r <= 1'b1;
                                    end
                                    retire_valid_r <= 1'b1;
                                    trace_pc_o  <= (ENABLE_OBSERVATION != 0) ? (insn_first ? pc_now : insn_pc) : 32'd0;
                                    retire_metadata(dfn, op_now);
                                    trace_a_o   <= (ENABLE_OBSERVATION != 0) ? (adc_sum[31:0]) : 32'd0; trace_b_o <= (ENABLE_OBSERVATION != 0) ? (breg) : 32'd0; trace_c_o <= (ENABLE_OBSERVATION != 0) ? (creg) : 32'd0;
                                    trace_wptr_o<= (ENABLE_OBSERVATION != 0) ? (wptr) : 32'd0;
                                    ibyte <= ibyte + 2'd1;
                                    if (ibyte == 2'd3) begin
                                        fetch_addr_wb_source = FetchSrcNextWord;
                                        fetch_ibyte <= 2'd0;
                                        state       <= StFetch;
                                    end
                                end

                                // ldnlp: A := A + 4*op
                                4'h5: begin
                                    a_wb_source = ASrcNonlocal;
                                    oreg_tmp_src = OregSrcClear;
                                    insn_first <= 1'b1;
                                    retire_valid_r <= 1'b1;
                                    trace_pc_o  <= (ENABLE_OBSERVATION != 0) ? (insn_first ? pc_now : insn_pc) : 32'd0;
                                    retire_metadata(dfn, op_now);
                                    trace_a_o   <= (ENABLE_OBSERVATION != 0) ? (areg + (op_now << 2)) : 32'd0;
                                    trace_b_o   <= (ENABLE_OBSERVATION != 0) ? (breg) : 32'd0; trace_c_o <= (ENABLE_OBSERVATION != 0) ? (creg) : 32'd0;
                                    trace_wptr_o<= (ENABLE_OBSERVATION != 0) ? (wptr) : 32'd0;
                                    ibyte <= ibyte + 2'd1;
                                    if (ibyte == 2'd3) begin
                                        fetch_addr_wb_source = FetchSrcNextWord;
                                        fetch_ibyte <= 2'd0;
                                        state       <= StFetch;
                                    end
                                end

                                // ajw: Wptr := Wptr + 4*op (via the descriptor)
                                4'hB: begin
                                    wdesc_ptr_src = WdescSrcAdjustWorkspace;
                                    oreg_tmp_src = OregSrcClear;
                                    insn_first <= 1'b1;
                                    retire_valid_r <= 1'b1;
                                    trace_pc_o  <= (ENABLE_OBSERVATION != 0) ? (insn_first ? pc_now : insn_pc) : 32'd0;
                                    retire_metadata(dfn, op_now);
                                    trace_a_o   <= (ENABLE_OBSERVATION != 0) ? (areg) : 32'd0; trace_b_o <= (ENABLE_OBSERVATION != 0) ? (breg) : 32'd0; trace_c_o <= (ENABLE_OBSERVATION != 0) ? (creg) : 32'd0;
                                    trace_wptr_o<= (ENABLE_OBSERVATION != 0) ? (wptr + (op_now << 2)) : 32'd0;
                                    ibyte <= ibyte + 2'd1;
                                    if (ibyte == 2'd3) begin
                                        fetch_addr_wb_source = FetchSrcNextWord;
                                        fetch_ibyte <= 2'd0;
                                        state       <= StFetch;
                                    end
                                end

                                // eqc: A := (A == op)
                                4'hC: begin
                                    if (ACCURATE_INSTRUCTION_TIMING != 0) begin
                                        pad_a_r_tmp_src = PadASrcEqualOperand;
                                        pad_b_r_tmp_src = PadBSrcBreg; pad_c_r_tmp_src = PadCSrcCreg;
                                        pad_set_error_r <= 1'b0; pad_clear_error_r <= 1'b0;
                                        state <= StPad;
                                    end else begin
                                    a_wb_source = ASrcEqualOperand;
                                    oreg_tmp_src = OregSrcClear;
                                    insn_first <= 1'b1;
                                    retire_valid_r <= 1'b1;
                                    trace_pc_o  <= (ENABLE_OBSERVATION != 0) ? (insn_first ? pc_now : insn_pc) : 32'd0;
                                    retire_metadata(dfn, op_now);
                                    trace_a_o   <= (ENABLE_OBSERVATION != 0) ? ((areg == op_now) ? 32'd1 : 32'd0) : 32'd0;
                                    trace_b_o   <= (ENABLE_OBSERVATION != 0) ? (breg) : 32'd0; trace_c_o <= (ENABLE_OBSERVATION != 0) ? (creg) : 32'd0;
                                    trace_wptr_o<= (ENABLE_OBSERVATION != 0) ? (wptr) : 32'd0;
                                    ibyte <= ibyte + 2'd1;
                                    if (ibyte == 2'd3) begin
                                        fetch_addr_wb_source = FetchSrcNextWord;
                                        fetch_ibyte <= 2'd0;
                                        state       <= StFetch;
                                    end
                                    end
                                end

                                // cj: jump if A == 0, else pop
                                4'hA: begin
                                    if (ACCURATE_INSTRUCTION_TIMING != 0) begin
                                        control_pad_r <= (areg == 32'd0) ? 2'd2 : 2'd1;
                                        state <= StControlPad;
                                    end else begin
                                        oreg_tmp_src = OregSrcClear;
                                        insn_first <= 1'b1;
                                        retire_valid_r <= 1'b1;
                                        trace_pc_o  <= (ENABLE_OBSERVATION != 0) ? (insn_first ? pc_now : insn_pc) : 32'd0;
                                        retire_metadata(dfn, op_now);
                                        trace_wptr_o<= (ENABLE_OBSERVATION != 0) ? (wptr) : 32'd0;
                                        ibyte <= ibyte + 2'd1;
                                        if (areg == 32'h0) begin
                                            trace_a_o   <= (ENABLE_OBSERVATION != 0) ? (areg) : 32'd0; trace_b_o <= (ENABLE_OBSERVATION != 0) ? (breg) : 32'd0; trace_c_o <= (ENABLE_OBSERVATION != 0) ? (creg) : 32'd0;
                                            fetch_addr_wb_source = FetchSrcBranchTarget;
                                            fetch_ibyte <= tgt_now[1:0];
                                            insn_first  <= 1'b1;
                                            state       <= StFetch;
                                        end else begin
                                            a_wb_source = ASrcBreg; breg_wb_source = BSrcCreg;    // pop
                                            trace_a_o   <= (ENABLE_OBSERVATION != 0) ? (breg) : 32'd0; trace_b_o <= (ENABLE_OBSERVATION != 0) ? (creg) : 32'd0; trace_c_o <= (ENABLE_OBSERVATION != 0) ? (creg) : 32'd0;
                                            insn_first <= 1'b1;
                                            if (ibyte == 2'd3) begin
                                                fetch_addr_wb_source = FetchSrcNextWord;
                                                fetch_ibyte <= 2'd0;
                                                state       <= StFetch;
                                            end
                                        end
                                    end
                                end

                                // ldl: push mem[Wptr + 4*op]. S3/F52: the
                                // direct form issues its coupled port-A read
                                // this cycle (cpu_ram_fre_o) and commits in
                                // the single StRead cycle (fast_ld_r); the
                                // non-direct window keeps the two-cycle path.
                                4'h7: begin
                                    begin
                                        wb_rd_addr_src = ReadAddrSrcLocal;
                                        fast_ld_r <= dec_fast_ld;
                                        state     <= StRead;
                                    end
                                end

                                // ldnl: A := mem[A + 4*op] (S3/F52 fast direct
                                // load, same as ldl above)
                                4'h3: begin
                                    begin
                                        wb_rd_addr_src = ReadAddrSrcNonlocal;
                                        fast_ld_r <= dec_fast_ld;
                                        state     <= StRead;
                                    end
                                end

                                // stl: mem[Wptr + 4*op] := A (fast direct store,
                                // F52 S2). The coupled write fires this cycle
                                // (cpu_ram_fwe_o in the fast-store block) and
                                // the instruction commits in place like a
                                // register op: stl = 1 cycle.
                                4'hD: begin
                                    begin
                                        wr_valid_o  <= (ENABLE_OBSERVATION != 0) ? (1'b1) : 1'd0;
                                        wb_ram_waddr_o_src = WriteAddrSrcLocal; wr_addr_o <= (ENABLE_OBSERVATION != 0) ? (a_local) : 32'd0;
                                        wb_ram_wdata_o_src = WriteDataSrcAreg;    wr_data_o <= (ENABLE_OBSERVATION != 0) ? (areg) : 32'd0;
                                        if (dec_fast_we) begin
                                            // coupled fast store: fire this
                                            // cycle (cpu_ram_fwe_o) and commit
                                            // in place -> stl = 1.
                                            oreg_tmp_src = OregSrcClear;
                                            insn_first  <= 1'b1;
                                            retire_valid_r <= 1'b1;
                                            trace_pc_o  <= (ENABLE_OBSERVATION != 0) ? (insn_first ? pc_now : insn_pc) : 32'd0;
                                            retire_metadata(4'hD, op_now);
                                            trace_wptr_o<= (ENABLE_OBSERVATION != 0) ? (wptr) : 32'd0;
                                            a_wb_source = ASrcBreg; breg_wb_source = BSrcCreg;   // pop
                                            trace_a_o <= (ENABLE_OBSERVATION != 0) ? (breg) : 32'd0; trace_b_o <= (ENABLE_OBSERVATION != 0) ? (creg) : 32'd0;
                                            trace_c_o <= (ENABLE_OBSERVATION != 0) ? (creg) : 32'd0;
                                            ibyte <= ibyte + 2'd1;
                                            if (ibyte == 2'd3) begin
                                                fetch_addr_wb_source = FetchSrcNextWord;
                                                fetch_ibyte <= 2'd0;
                                                state       <= StFetch;
                                            end else begin
                                                state <= StDecode;
                                            end
                                        end else begin
                                            // low-page / engine-active store:
                                            // sequencer path
                                            ram_wr_o <= 1'b1;
                                            state    <= StWrite;
                                        end
                                    end
                                end

                                // stnl: mem[A + 4*op] := B (fast direct store,
                                // F52 S2). The coupled write fires this cycle;
                                // the commit is the StWrite body next cycle
                                // (no RAM transfer there), giving the
                                // datasheet's stnl = 2 cycles.
                                4'hE: begin
                                    begin
                                        wr_valid_o  <= (ENABLE_OBSERVATION != 0) ? (1'b1) : 1'd0;
                                        wb_ram_waddr_o_src = WriteAddrSrcNonlocal; wr_addr_o <= (ENABLE_OBSERVATION != 0) ? (a_nonloc) : 32'd0;
                                        wb_ram_wdata_o_src = WriteDataSrcBreg;     wr_data_o <= (ENABLE_OBSERVATION != 0) ? (breg) : 32'd0;
                                        if (!dec_fast_we)
                                            ram_wr_o <= 1'b1;   // seq. path
                                        state     <= StWrite;
                                    end
                                end

                                // ret: Iptr := mem[Wptr]; Wptr += 16
                                // (handled as a read; special end path in StRead)
                                // NOTE: SEC_RET case above marks it known.

                                // call: push C,B,A,ret; Wptr -= 16; A := ret; jump
                                4'h9: begin
                                    begin
                                        wr_valid_o <= (ENABLE_OBSERVATION != 0) ? (1'b1) : 1'd0;
                                        wr_addr_o <= (ENABLE_OBSERVATION != 0) ? (wptr - 32'd4) : 32'd0;
                                        wr_data_o <= (ENABLE_OBSERVATION != 0) ? (creg) : 32'd0;
                                        call_idx <= 2'd0;
                                        if (call_fast_decode) begin
                                            call_pf_eligible_r <= call_pf_eligible;
                                            state <= StCallFast;
                                        end else begin
                                            ram_wr_o <= 1'b1;
                                            wb_ram_waddr_o_src = WriteAddrSrcIptrSlot;
                                            wb_ram_wdata_o_src = WriteDataSrcCreg;
                                            state <= StCallw;
                                        end
                                    end
                                end

                                // opr: secondary instructions. Single-cycle ops
                                // commit through the shared path below; anything
                                // unimplemented (sec_known=0) is a fatal error.
                                4'hF: begin
                                    if (!sec_known) begin
                                        state <= StError;
                                    end else if (fp_decode_numeric) begin
                                        if (fp_numeric_rem) state <= StFpuExec;
                                        else fp_issue_commit(op_now == SEC_FPENTRY);
                                    end else if ((INCLUDE_T805_FPU != 0) && fp_load_op(op_now)) begin
                                        fp_mem_second_r <= 1'b0;
                                        fp_mem_addr_r <= fp_decode_addr;
                                        wb_rd_addr_src = ReadAddrSrcFpMemory;
                                        state <= StRead;
                                    end else if ((INCLUDE_T805_FPU != 0) && fp_store_op(op_now)) begin
                                        fp_mem_second_r <= 1'b0;
                                        fp_mem_addr_r <= areg;
                                        ram_wr_o <= 1'b1;
                                        wr_valid_o <= (ENABLE_OBSERVATION != 0) ? (1'b1) : 1'd0;
                                        wb_ram_waddr_o_src = WriteAddrSrcAreg;
                                        wr_addr_o <= (ENABLE_OBSERVATION != 0) ? (areg) : 32'd0;
                                        wb_ram_wdata_o_src = WriteDataSrcFpLow;
                                        wr_data_o <= (ENABLE_OBSERVATION != 0) ? ((op_now == SEC_FPSTNLI32) ? fp_convert_result[31:0] : fp_fa[31:0]) : 32'd0;
                                        state <= StWrite;
                                    end else if (op_now == SEC_START) begin
                                        // start (0x1FF): soft reset. Emit the
                                        // single committed record with the
                                        // pre-reset register state, raise
                                        // start_rst_r so the main reset branch
                                        // re-runs on the next edge (RAM and the
                                        // low-page register banks are left
                                        // intact), and hold in StStart for that
                                        // one cycle so no instruction is fetched
                                        // in between.
                                        oreg_tmp_src = OregSrcClear;
                                        insn_first  <= 1'b1;
                                        retire_valid_r <= 1'b1;
                                        trace_pc_o  <= (ENABLE_OBSERVATION != 0) ? (insn_first ? pc_now : insn_pc) : 32'd0;
                                        retire_metadata(4'hF, op_now);
                                        trace_a_o   <= (ENABLE_OBSERVATION != 0) ? (areg) : 32'd0; trace_b_o <= (ENABLE_OBSERVATION != 0) ? (breg) : 32'd0;
                                        trace_c_o   <= (ENABLE_OBSERVATION != 0) ? (creg) : 32'd0; trace_wptr_o <= (ENABLE_OBSERVATION != 0) ? (wptr) : 32'd0;
                                        start_iptr_r <= pc_now + 32'd1;
                                        start_wdesc_r <= wdesc;
                                        start_rst_r <= 1'b1;
                                        state       <= StStart;
                                    end else if ((op_now == SEC_SAVEH) ||
                                                 (op_now == SEC_SAVEL)) begin
                                        // saveh/savel: two queue-register words.
                                        exe_fn <= 4'hF;
                                        exe_op_tmp_src = OpcodeSrcDecoded;
                                        state  <= StSaveQ1;
                                    end else if (op_now == SEC_BREAK) begin
                                        // break: context swap above MemStart.
                                        exe_fn   <= 4'hF;
                                        exe_op_tmp_src = OpcodeSrcDecoded;
                                        break_pad_r <= pri ? 3'd2 : 3'd0;
                                        brk_base <= MEM_START + (pri ? 32'd8 : 32'd0);
                                        wb_rd_addr_src = ReadAddrSrcBreakBank;
                                        state    <= StBreak0;
                                    end else if (op_now == SEC_RET) begin
                                        exe_fn  <= 4'hF;
                                        exe_op_tmp_src = OpcodeSrcDecoded;
                                        wb_rd_addr_src = ReadAddrSrcWptr;    // return address slot
                                        state   <= StRead;
                                    end else if (op_now == SEC_POSTNORMSN) begin
                                        exe_fn <= 4'hF;
                                        exe_op_tmp_src = OpcodeSrcDecoded;
                                        wb_rd_addr_src = ReadAddrSrcWptr;
                                        state <= StRead;
                                    end else if (op_now == SEC_LB) begin
                                        // A := zero-extended byte at [A]
                                        begin
                                            exe_fn  <= 4'hF;
                                            exe_op_tmp_src = OpcodeSrcDecoded;
                                            wb_rd_addr_src = ReadAddrSrcAreg;
                                            fast_ld_r <= dec_fast_ld;
                                            state   <= StRead;
                                        end
                                    end else if (op_now == SEC_SB) begin
                                        // [A] (byte lane A[1:0]) := B; A := C
                                        begin
                                            ram_wr_o    <= 1'b1;  wr_valid_o <= (ENABLE_OBSERVATION != 0) ? (1'b1) : 1'd0;
                                            wb_ram_waddr_o_src = WriteAddrSrcAregWord;
                                            wr_addr_o   <= (ENABLE_OBSERVATION != 0) ? (areg & 32'hFFFFFFFC) : 32'd0;
                                            wb_ram_wdata_o_src = WriteDataSrcByteLane;
                                            wr_data_o   <= (ENABLE_OBSERVATION != 0) ? (breg << (8 * areg[1:0])) : 32'd0;
                                            wr_be_r   <= 4'h1 << areg[1:0];
                                            // T425C TVS2 discarded tails: B=old address, C=0.
                                            // ISA leaves only A live after this store.
                                            a_wb_source = ASrcCreg;   // sb: A := C
                                            breg_wb_source = BSrcAreg;
                                            creg_wb_source = CSrcZero;
                                            oreg_tmp_src = OregSrcClear;
                                            insn_first<= 1'b1;
                                            retire_valid_r <= 1'b1;
                                            trace_pc_o  <= (ENABLE_OBSERVATION != 0) ? (insn_first ? pc_now : insn_pc) : 32'd0;
                                            retire_metadata(4'hF, op_now);
                                            trace_a_o   <= (ENABLE_OBSERVATION != 0) ? (creg) : 32'd0; trace_b_o <= (ENABLE_OBSERVATION != 0) ? (areg) : 32'd0; trace_c_o <= 32'd0;
                                            trace_wptr_o<= (ENABLE_OBSERVATION != 0) ? (wptr) : 32'd0;
                                            ibyte <= ibyte + 2'd1;
                                            if (ibyte == 2'd3) begin
                                                fetch_addr_wb_source = FetchSrcNextWord;
                                                fetch_ibyte <= 2'd0;
                                                state       <= StFetch;
                                            end
                                        end
                                    end else if ((CRC_ALGORITHM == CRC_SERIAL) &&
                                                 (INCLUDE_T800_OPS != 0) &&
                                                 ((op_now == SEC_CRCWORD) || (op_now == SEC_CRCBYTE))) begin
                                        // T425 table 11.22: 32/8 feedback clocks,
                                        // decode setup, finish and commit = 35/11.
                                        exe_fn <= 4'hF;
                                        exe_op_tmp_src = OpcodeSrcDecoded;
                                        state <= StCrc;
                                    end else if ((SHIFT_ALGORITHM == SHIFTER_SERIAL) &&
                                                 ((op_now == SEC_SHL) || (op_now == SEC_SHR))) begin
                                        // Decode/setup + n one-bit shifts + commit:
                                        // T425 table 11.11, n+2 execution clocks.
                                        exe_fn <= 4'hF;
                                        exe_op_tmp_src = OpcodeSrcDecoded;
                                        state <= StShift;
                                    end else if ((SHIFT_ALGORITHM == SHIFTER_SERIAL) && lshift_ok &&
                                                 ((op_now == SEC_LSHL) || (op_now == SEC_LSHR))) begin
                                        // Word transfer for n>=32, then one shift per clock.
                                        // Stock accurate overhead is retained at completion.
                                        exe_fn <= 4'hF;
                                        exe_op_tmp_src = OpcodeSrcDecoded;
                                        state <= StShift;
                                    end else if ((NORM_ALGORITHM == NORMALIZER_SERIAL) &&
                                                 (op_now == SEC_NORM)) begin
                                        // A word-zero shortcut, then genuine one-bit shifts.
                                        // The final count selects stock reference overhead.
                                        exe_fn <= 4'hF;
                                        exe_op_tmp_src = OpcodeSrcDecoded;
                                        state <= StShift;
                                    end else if ((BITCNT_ALGORITHM == BITCOUNTER_SERIAL) &&
                                                 (INCLUDE_T800_OPS != 0) && (areg != 32'd0) &&
                                                 (op_now == SEC_BITCNT)) begin
                                        // Capture B, scan one A bit per clock and retire
                                        // with the final bit: bit_length(A)+1 clocks.
                                        exe_fn <= 4'hF;
                                        exe_op_tmp_src = OpcodeSrcDecoded;
                                        state <= StShift;
                                    end else if ((op_now == SEC_DIVX) ||
                                                 (op_now == SEC_REMX) ||
                                                 (op_now == SEC_LDIVX)) begin
                                        // div/rem: magnitudes with sign fixup after
                                        // ldiv: unsigned (C:B) / A
                                        exe_fn   <= 4'hF;
                                        exe_op_tmp_src = OpcodeSrcDecoded;
                                        div_dd_r <= (op_now == SEC_LDIVX) ?
                                                    {creg, breg} : {32'h0, div_mag};
                                        div_dv_r <= (op_now == SEC_LDIVX) ? areg : div_dv_mag;
                                        div_sign_b <= (op_now != SEC_LDIVX) && breg[31];
                                        div_sign_q <= (op_now == SEC_DIVX) &&
                                                      (breg[31] != areg[31]);
                                        div_err_r    <= (op_now == SEC_LDIVX) ?
                                                        (creg >= areg) : div_err_wire;
                                        div_start_r  <= 1'b1;
                                        state        <= StDiv;
                                    end else if (op_now == SEC_MOVE) begin
                                        // copy A bytes from C (src) to B (dst),
                                        // one per cycle (t414b.occ arg order).
                                        // A <= 0 copies nothing (t414b.occ's
                                        // length=0 / length<0 cases); only a
                                        // positive length sets MoveBit, making
                                        // the copy interruptible.
                                        mv_src_ptr_src = MoveSourceSrcCreg;
                                        mv_dst_ptr_src = MoveDestSrcBreg;
                                        mv_len_tmp_src = MoveLengthSrcPositiveCount;
                                        mv_resume <= 1'b0;
                                        status_reg[3] <= ~areg[31] & |areg;
                                        exe_fn <= 4'hF;
                                        exe_op_tmp_src = OpcodeSrcDecoded;
                                        if (move_word_ok(creg, breg, areg)) begin
                                            if (ACCURATE_INSTRUCTION_TIMING != 0) begin
                                                mv_pad <= 2'd2;
                                                state <= StMovePre;
                                            end else begin
                                                state <= StMoveRd;
                                            end
                                        end else state <= StMove;
                                    end else if (op_now == SEC_MOVE2DINIT) begin
                                        // move2dinit: write A/B/C to the
                                        // per-priority parameter block (one
                                        // word per state, StM2Di0..2).
                                        exe_fn <= 4'hF;
                                        exe_op_tmp_src = OpcodeSrcDecoded;
                                        // Native initialization is six clocks;
                                        // stock instruction timing requires eight.
                                        m2d_row_pad <= ((ACCURATE_INSTRUCTION_TIMING != 0) &&
                                                       (MOVE2D_ALGORITHM == MOVE2D_T425)) ?
                                                       5'd2 : 5'd0;
                                        state  <= StM2Di0;
                                    end else if ((op_now == SEC_MOVE2DALL) ||
                                                 (op_now == SEC_MOVE2DNZ) ||
                                                 (op_now == SEC_MOVE2DZ)) begin
                                        // move2d*: latch the variant, then read
                                        // the params from the workspace block.
                                        exe_fn <= 4'hF;
                                        exe_op_tmp_src = OpcodeSrcDecoded;
                                        m2d_variant <= (op_now == SEC_MOVE2DALL)
                                                       ? 2'd0 :
                                                       (op_now == SEC_MOVE2DNZ)
                                                       ? 2'd1 : 2'd2;
                                        wb_rd_addr_src = ReadAddrSrcMove2dBase;   // base+0: rows
                                        state   <= StM2dL0;
                                    end else if ((op_now == SEC_MUL) ||
                                             (op_now == SEC_PROD) ||
                                             (op_now == SEC_FMUL) ||
                                             (op_now == SEC_LMUL)) begin
                                    // multiply: (B*A [+ C]) via the iterative
                                    // unit; the low 32 bits are sign-agnostic
                                    mul_a_r     <= breg;
                                    mul_b_r     <= areg;
                                    state       <= StMul;
                                end else if (op_now == SEC_LDPI) begin
                                        // ldpi: A := next-insn address + A
                                        a_wb_source = ASrcIndirectTarget;
                                        oreg_tmp_src = OregSrcClear;
                                        insn_first <= 1'b1;
                                        retire_valid_r <= 1'b1;
                                        trace_pc_o  <= (ENABLE_OBSERVATION != 0) ? (insn_first ? pc_now : insn_pc) : 32'd0;
                                        retire_metadata(4'hF, op_now);
                                        trace_a_o   <= (ENABLE_OBSERVATION != 0) ? (next_now + areg) : 32'd0;
                                        trace_b_o   <= (ENABLE_OBSERVATION != 0) ? (breg) : 32'd0; trace_c_o <= (ENABLE_OBSERVATION != 0) ? (creg) : 32'd0;
                                        trace_wptr_o<= (ENABLE_OBSERVATION != 0) ? (wptr) : 32'd0;
                                        ibyte <= ibyte + 2'd1;
                                        if (ibyte == 2'd3) begin
                                            fetch_addr_wb_source = FetchSrcNextWord;
                                            fetch_ibyte <= 2'd0;
                                            state       <= StFetch;
                                        end
                                    end else if (op_now == SEC_GAJW) begin
                                        // gajw: Wptr := A, A := old Wptr
                                        // (descriptor keeps the current priority)
                                        wdesc_ptr_src = WdescSrcAregSamePriority;
                                        a_wb_source = ASrcWptr;
                                        oreg_tmp_src = OregSrcClear;
                                        insn_first <= 1'b1;
                                        retire_valid_r <= 1'b1;
                                        trace_pc_o  <= (ENABLE_OBSERVATION != 0) ? (insn_first ? pc_now : insn_pc) : 32'd0;
                                        retire_metadata(4'hF, op_now);
                                        trace_a_o   <= (ENABLE_OBSERVATION != 0) ? (wptr) : 32'd0; trace_b_o <= (ENABLE_OBSERVATION != 0) ? (breg) : 32'd0;
                                        trace_c_o   <= (ENABLE_OBSERVATION != 0) ? (creg) : 32'd0; trace_wptr_o <= (ENABLE_OBSERVATION != 0) ? (areg & 32'hFFFFFFFE) : 32'd0;
                                        ibyte <= ibyte + 2'd1;
                                        if (ibyte == 2'd3) begin
                                            fetch_addr_wb_source = FetchSrcNextWord;
                                            fetch_ibyte <= 2'd0;
                                            state       <= StFetch;
                                        end
                                    end else if (op_now == SEC_GCALL) begin
                                        // gcall: Iptr := A, A := return address
                                        if (ACCURATE_INSTRUCTION_TIMING != 0) begin
                                            control_pad_r <= 2'd2;
                                            state <= StControlPad;
                                        end else begin
                                            fetch_addr_wb_source = FetchSrcAreg;
                                            fetch_ibyte <= areg[1:0];
                                            a_wb_source = ASrcNextIptr;
                                            oreg_tmp_src = OregSrcClear;
                                            insn_first  <= 1'b1;
                                            retire_valid_r <= 1'b1;
                                            trace_pc_o  <= (ENABLE_OBSERVATION != 0) ? (insn_first ? pc_now : insn_pc) : 32'd0;
                                            retire_metadata(4'hF, op_now);
                                            trace_a_o   <= (ENABLE_OBSERVATION != 0) ? (next_now) : 32'd0; trace_b_o <= (ENABLE_OBSERVATION != 0) ? (breg) : 32'd0;
                                            trace_c_o   <= (ENABLE_OBSERVATION != 0) ? (creg) : 32'd0; trace_wptr_o <= (ENABLE_OBSERVATION != 0) ? (wptr) : 32'd0;
                                            state     <= StFetch;
                                        end
                                    end else if (op_now == SEC_STARTP) begin
                                        // start process: A = workspace, B = byte
                                        // offset from the next instruction.
                                        // Cycle 1: write the new Iptr.s; cycle 2
                                        // (StStartp2) runs the child.
                                        begin
                                            ram_wr_o    <= 1'b1;  wr_valid_o <= (ENABLE_OBSERVATION != 0) ? (1'b1) : 1'd0;
                                            wb_ram_waddr_o_src = WriteAddrSrcAregPrevious;
                                            wr_addr_o   <= (ENABLE_OBSERVATION != 0) ? (areg - 32'd4) : 32'd0;
                                            // new Iptr.s = next insn + Breg (AtByte)
                                            wb_ram_wdata_o_src = WriteDataSrcStartIptr;
                                            wr_data_o   <= (ENABLE_OBSERVATION != 0) ? (next_now + breg) : 32'd0;
                                            state <= StStartp2;
                                        end
                                    end else if (op_now == SEC_ENDP) begin
                                        // end process: A = {loop-Iptr, count} record
                                        begin
                                            wb_rd_addr_src = ReadAddrSrcAregNext;
                                            endp_phase <= 1'b0;
                                            endp_fast_r <= endp_decode_read;
                                            state      <= StRead;
                                        end
                                    end else if (op_now == SEC_LEND) begin
                                        // loop end: B = {loop-Iptr, count}, A = stride
                                        begin
                                            wb_rd_addr_src = ReadAddrSrcBregNext;
                                            lend_phase <= 1'b0;
                                            if (lend_fast_decode) state <= StLendCount;
                                            else state <= StRead;
                                        end
                                    end else if (op_now == SEC_RUNP) begin
                                        // run process: A = full descriptor (bit 0 =
                                        // priority). Run() cases from the microcode:
                                        //   machine high -> enqueue at the process level
                                        //   machine low + high process -> preempt
                                        //   machine low + low process + idle -> take it
                                        //   machine low + low process + busy -> queue
                                        if (wdesc[0] == 1'b0) begin
                                            if (areg[0] == 1'b0) begin
                                                if (fptr0 != NOT_PROCESS) begin
                                                    ram_wr_o    <= 1'b1;  wr_valid_o <= (ENABLE_OBSERVATION != 0) ? (1'b1) : 1'd0;
                                                    wb_ram_waddr_o_src = WriteAddrSrcHighBackLink;
                                                    wr_addr_o   <= (ENABLE_OBSERVATION != 0) ? (bptr0 - 32'd8) : 32'd0;
                                                    wb_ram_wdata_o_src = WriteDataSrcAregWorkspace;
                                                    wr_data_o   <= (ENABLE_OBSERVATION != 0) ? (areg & 32'hFFFFFFFE) : 32'd0;
                                                end
                                                fptr0_ptr_src = HighFrontSrcEnqueueAreg;
                                                bptr0_ptr_src = HighBackSrcAregWorkspace;
                                            end else begin
                                                if (fptr1 != NOT_PROCESS) begin
                                                    ram_wr_o    <= 1'b1;  wr_valid_o <= (ENABLE_OBSERVATION != 0) ? (1'b1) : 1'd0;
                                                    wb_ram_waddr_o_src = WriteAddrSrcLowBackLink;
                                                    wr_addr_o   <= (ENABLE_OBSERVATION != 0) ? (bptr1 - 32'd8) : 32'd0;
                                                    wb_ram_wdata_o_src = WriteDataSrcAregWorkspace;
                                                    wr_data_o   <= (ENABLE_OBSERVATION != 0) ? (areg & 32'hFFFFFFFE) : 32'd0;
                                                end
                                                fptr1_ptr_src = LowFrontSrcEnqueueAreg;
                                                bptr1_ptr_src = LowBackSrcAregWorkspace;
                                            end
                                        end else if (areg[0] == 1'b0) begin
                                            // preempt: save the running process, then
                                            // activate the newcomer (StSaveW -> StActR)
                                            save_desc   <= areg;
                                            save_fire   <= 1'b0;
                                            act_from_op <= 1'b1;
                                            save_cnt    <= 4'd0;
                                            state       <= StSaveW;
                                        end else if (wptr == NOT_PROCESS) begin
                                            // machine idle: take it directly
                                            wdesc_ptr_src = WdescSrcAreg;
                                            wb_rd_addr_src = ReadAddrSrcAregIptr;
                                            act_from_op <= 1'b1;
                                            state       <= StActR;
                                        end else begin
                                            if (fptr1 != NOT_PROCESS) begin
                                                ram_wr_o    <= 1'b1;  wr_valid_o <= (ENABLE_OBSERVATION != 0) ? (1'b1) : 1'd0;
                                                wb_ram_waddr_o_src = WriteAddrSrcLowBackLink;
                                                wr_addr_o   <= (ENABLE_OBSERVATION != 0) ? (bptr1 - 32'd8) : 32'd0;
                                                wb_ram_wdata_o_src = WriteDataSrcAregWorkspace;
                                                wr_data_o   <= (ENABLE_OBSERVATION != 0) ? (areg & 32'hFFFFFFFE) : 32'd0;
                                            end
                                            fptr1_ptr_src = LowFrontSrcEnqueueAreg;
                                            bptr1_ptr_src = LowBackSrcAregWorkspace;
                                        end
                                        if (!((wdesc[0] == 1'b1) && (areg[0] == 1'b0)) &&
                                            !((wdesc[0] == 1'b1) && (areg[0] == 1'b1) &&
                                              (wptr == NOT_PROCESS))) begin
                                            // enqueue paths: commit in this cycle
                                            oreg_tmp_src = OregSrcClear;
                                            insn_first <= 1'b1;
                                            retire_valid_r <= 1'b1;
                                            sched_defer_retirement(1'b1);
                                            trace_pc_o  <= (ENABLE_OBSERVATION != 0) ? (insn_first ? pc_now : insn_pc) : 32'd0;
                                            retire_metadata(4'hF, op_now);
                                            trace_a_o   <= (ENABLE_OBSERVATION != 0) ? (areg) : 32'd0; trace_b_o <= (ENABLE_OBSERVATION != 0) ? (breg) : 32'd0;
                                            trace_c_o   <= (ENABLE_OBSERVATION != 0) ? (creg) : 32'd0; trace_wptr_o <= (ENABLE_OBSERVATION != 0) ? (wptr) : 32'd0;
                                            ibyte <= ibyte + 2'd1;
                                            if (ibyte == 2'd3) begin
                                                fetch_addr_wb_source = FetchSrcNextWord;
                                                fetch_ibyte <= 2'd0;
                                                state       <= StFetch;
                                            end
                                        end
                                    end else if ((op_now == SEC_STOPP) ||
                                                 (op_now == SEC_STOPERR)) begin
                                        // stop process (stoperr: only when the error
                                        // flag is set): save Iptr.s and deschedule
                                        if ((op_now == SEC_STOPP) ||
                                            (status_reg[31] == 1'b1)) begin
                                            begin
                                                ram_wr_o    <= !stop_fast_write;  wr_valid_o <= (ENABLE_OBSERVATION != 0) ? (1'b1) : 1'd0;
                                                wb_ram_waddr_o_src = WriteAddrSrcIptrSlot;
                                                wr_addr_o   <= (ENABLE_OBSERVATION != 0) ? (wptr - 32'd4) : 32'd0;
                                                wb_ram_wdata_o_src = WriteDataSrcNextIptr;
                                                wr_data_o   <= (ENABLE_OBSERVATION != 0) ? (next_now) : 32'd0;
                                                status_reg[1] <= 1'b1;   // GotoSNP
                                            end
                                        end
                                        oreg_tmp_src = OregSrcClear;
                                        insn_first <= 1'b1;
                                        retire_valid_r <= 1'b1;
                                        if (op_now == SEC_STOPP) sched_defer_retirement(1'b0);
                                        trace_pc_o  <= (ENABLE_OBSERVATION != 0) ? (insn_first ? pc_now : insn_pc) : 32'd0;
                                        retire_metadata(4'hF, op_now);
                                        trace_a_o   <= (ENABLE_OBSERVATION != 0) ? (areg) : 32'd0; trace_b_o <= (ENABLE_OBSERVATION != 0) ? (breg) : 32'd0;
                                        trace_c_o   <= (ENABLE_OBSERVATION != 0) ? (creg) : 32'd0; trace_wptr_o <= (ENABLE_OBSERVATION != 0) ? (wptr) : 32'd0;
                                        ibyte <= ibyte + 2'd1;
                                        if (sched_arm && op_now == SEC_STOPP) begin
                                            state <= StSnp;
                                        end else if (ibyte == 2'd3) begin
                                            fetch_addr_wb_source = FetchSrcNextWord;
                                            fetch_ibyte <= 2'd0;
                                            state       <= StFetch;
                                        end
                                    end else if ((op_now == SEC_TIN) &&
                                                 !later_than(clk_now, areg)) begin
                                        // tin: the clock has not passed the
                                        // deadline yet, so queue it (deadline +
                                        // 1: ready when the clock EXCEEDS the
                                        // deadline). A passed deadline makes tin
                                        // a no-op and falls to the generic path.
                                        exe_fn   <= 4'hF;
                                        exe_op_tmp_src = OpcodeSrcDecoded;
                                        ins_time <= areg + 32'd1;
                                        wb_rd_addr_src = ReadAddrSrcTimerHead;
                                        state    <= StInsA;
                                    end else if (op_now == SEC_ALT) begin
                                        // alt: mark the workspace as enabling
                                        begin
                                            ram_wr_o    <= 1'b1;  wr_valid_o <= (ENABLE_OBSERVATION != 0) ? (1'b1) : 1'd0;
                                            wb_ram_waddr_o_src = WriteAddrSrcStateSlot;
                                            wr_addr_o   <= (ENABLE_OBSERVATION != 0) ? (wptr - 32'd12) : 32'd0;
                                            wb_ram_wdata_o_src = WriteDataSrcEnabling;
                                            wr_data_o   <= (ENABLE_OBSERVATION != 0) ? (ENABLING_P) : 32'd0;
                                            oreg_tmp_src = OregSrcClear;
                                            insn_first <= 1'b1;
                                            retire_valid_r <= 1'b1;
                                            trace_pc_o  <= (ENABLE_OBSERVATION != 0) ? (insn_first ? pc_now : insn_pc) : 32'd0;
                                            retire_metadata(4'hF, op_now);
                                            trace_a_o   <= (ENABLE_OBSERVATION != 0) ? (areg) : 32'd0; trace_b_o <= (ENABLE_OBSERVATION != 0) ? (breg) : 32'd0;
                                            trace_c_o   <= (ENABLE_OBSERVATION != 0) ? (creg) : 32'd0; trace_wptr_o <= (ENABLE_OBSERVATION != 0) ? (wptr) : 32'd0;
                                            ibyte <= ibyte + 2'd1;
                                            if (ibyte == 2'd3) begin
                                                fetch_addr_wb_source = FetchSrcNextWord;
                                                fetch_ibyte <= 2'd0;
                                                state       <= StFetch;
                                            end
                                        end
                                    end else if (op_now == SEC_TALT) begin
                                        // talt: TLink.s := TimeNotSet, State.s := Enabling
                                        begin
                                            exe_fn <= 4'hF;
                                            exe_op_tmp_src = OpcodeSrcDecoded;
                                            state  <= StTalt2;
                                        end
                                    end else if (op_now == SEC_ALTWT) begin
                                        // altwt: W[0] := NoneSelected, then read
                                        // State.s to see if a guard already fired
                                        begin
                                            exe_fn <= 4'hF;
                                            exe_op_tmp_src = OpcodeSrcDecoded;
                                            ram_wr_o    <= 1'b1;  wr_valid_o <= (ENABLE_OBSERVATION != 0) ? (1'b1) : 1'd0;
                                            wb_ram_waddr_o_src = WriteAddrSrcWptr;
                                            wr_addr_o   <= (ENABLE_OBSERVATION != 0) ? (wptr) : 32'd0;
                                            wb_ram_wdata_o_src = WriteDataSrcNoSelection;
                                            wr_data_o   <= (ENABLE_OBSERVATION != 0) ? (NONE_SELECTED) : 32'd0;
                                            wb_rd_addr_src = ReadAddrSrcStateSlot;
                                            state       <= StAltwt2;
                                        end
                                    end else if (op_now == SEC_ALTEND) begin
                                        // altend: Iptr += mem[Wptr] (guard offset)
                                        begin
                                            exe_fn <= 4'hF;
                                            exe_op_tmp_src = OpcodeSrcDecoded;
                                            wb_rd_addr_src = ReadAddrSrcWptr;
                                            state   <= StAltend2;
                                        end
                                    end else if (op_now == SEC_ENBS) begin
                                        // enable a SKIP guard: State.s := Ready
                                        begin
                                            if (areg != 32'h0) begin
                                                ram_wr_o    <= 1'b1;  wr_valid_o <= (ENABLE_OBSERVATION != 0) ? (1'b1) : 1'd0;
                                                wb_ram_waddr_o_src = WriteAddrSrcStateSlot;
                                                wr_addr_o   <= (ENABLE_OBSERVATION != 0) ? (wptr - 32'd12) : 32'd0;
                                                wb_ram_wdata_o_src = WriteDataSrcReady;
                                                wr_data_o   <= (ENABLE_OBSERVATION != 0) ? (READY_P) : 32'd0;
                                            end
                                            oreg_tmp_src = OregSrcClear;
                                            insn_first <= 1'b1;
                                            retire_valid_r <= 1'b1;
                                            trace_pc_o  <= (ENABLE_OBSERVATION != 0) ? (insn_first ? pc_now : insn_pc) : 32'd0;
                                            retire_metadata(4'hF, op_now);
                                            trace_a_o   <= (ENABLE_OBSERVATION != 0) ? (areg) : 32'd0; trace_b_o <= (ENABLE_OBSERVATION != 0) ? (breg) : 32'd0;
                                            trace_c_o   <= (ENABLE_OBSERVATION != 0) ? (creg) : 32'd0; trace_wptr_o <= (ENABLE_OBSERVATION != 0) ? (wptr) : 32'd0;
                                            ibyte <= ibyte + 2'd1;
                                            if (ibyte == 2'd3) begin
                                                fetch_addr_wb_source = FetchSrcNextWord;
                                                fetch_ibyte <= 2'd0;
                                                state       <= StFetch;
                                            end
                                        end
                                    end else if ((op_now == SEC_DISS) &&
                                                 (breg != 32'h0)) begin
                                        // diss with an enabled guard: read the
                                        // selection word (a disabled guard falls
                                        // to the generic path, A := 0)
                                        begin
                                            exe_fn <= 4'hF;
                                            exe_op_tmp_src = OpcodeSrcDecoded;
                                            wb_rd_addr_src = ReadAddrSrcWptr;
                                            state   <= StDiss2;
                                        end
                                    end else if (op_now == SEC_TALTWT) begin
                                        // taltwt: W[0] := NoneSelected, then
                                        // dispatch on State.s / TLink.s
                                        begin
                                            exe_fn <= 4'hF;
                                            exe_op_tmp_src = OpcodeSrcDecoded;
                                            ram_wr_o    <= 1'b1;  wr_valid_o <= (ENABLE_OBSERVATION != 0) ? (1'b1) : 1'd0;
                                            wb_ram_waddr_o_src = WriteAddrSrcWptr;
                                            wr_addr_o   <= (ENABLE_OBSERVATION != 0) ? (wptr) : 32'd0;
                                            wb_ram_wdata_o_src = WriteDataSrcNoSelection;
                                            wr_data_o   <= (ENABLE_OBSERVATION != 0) ? (NONE_SELECTED) : 32'd0;
                                            wb_rd_addr_src = ReadAddrSrcStateSlot;
                                            state       <= StTaltwt2;
                                        end
                                    end else if ((op_now == SEC_ENBT) &&
                                                 (areg != 32'h0)) begin
                                        // enbt with A != 0: enable a timer guard
                                        // (A == 0 falls to the generic path)
                                        begin
                                            exe_fn <= 4'hF;
                                            exe_op_tmp_src = OpcodeSrcDecoded;
                                            wb_rd_addr_src = ReadAddrSrcTimeSlot;
                                            state   <= StEnbt2;
                                        end
                                    end else if ((op_now == SEC_DIST) &&
                                                 (breg != 32'h0)) begin
                                        // dist with B != 0: disable a timer guard
                                        // (B == 0 falls to the generic path)
                                        begin
                                            exe_fn <= 4'hF;
                                            exe_op_tmp_src = OpcodeSrcDecoded;
                                            wb_rd_addr_src = ReadAddrSrcTimeSlot;
                                            state   <= StDist2;
                                        end
                                    end else if ((op_now == SEC_IN) ||
                                                 (op_now == SEC_OUT)) begin
                                        // in/out: hard link channel -> park and
                                        // hand the transfer to the engine; else
                                        // read the channel word and rendezvous.
                                        // The event channel (hc 8) is special:
                                        // `in` parks with no engine hand-off,
                                        // `out` is undefined (fatal).
                                        exe_fn <= 4'hF;
                                        exe_op_tmp_src = OpcodeSrcDecoded;
                                        if (chan_num(breg) < 32'd8) begin
                                            hard_hc       <= chan_idx(breg);
                                            hard_chan_addr<= breg;
                                            hard_is_event <= 1'b0;
                                            ch_isout      <= (op_now == SEC_OUT);
                                            state         <= StHardA;
                                        end else if ((op_now == SEC_IN) &&
                                                     (chan_num(breg) ==
                                                      {28'b0, EVENT_CHAN})) begin
                                            // event `in`: hard-channel park
                                            // shape (word := Wdesc, Iptr.s)
                                            // with no PerformIO token. The
                                            // word is EVENT_WORD; EventWaiting
                                            // is raised at the commit (StHardB).
                                            hard_hc        <= 3'd0;
                                            hard_chan_addr <= EVENT_WORD;
                                            hard_is_event  <= 1'b1;
                                            ch_isout       <= 1'b0;
                                            state          <= StHardA;
                                        end else if ((op_now == SEC_OUT) &&
                                                     (chan_num(breg) ==
                                                      {28'b0, EVENT_CHAN})) begin
                                            // output on the event channel is
                                            // undefined: fatal, not a soft
                                            // rendezvous on the event word
                                            state <= StError;
                                        end else begin
                                            ch_isout <= (op_now == SEC_OUT);
                                            hard_is_event <= 1'b0;
                                            wb_rd_addr_src = ReadAddrSrcBreg;
                                            state    <= StChanW;
                                        end
                                    end else if ((op_now == SEC_OUTWORD) ||
                                                 (op_now == SEC_OUTBYTE)) begin
                                        // outword/outbyte: park the datum at
                                        // W[0], count := 4/1, buffer := Wptr
                                        exe_fn <= 4'hF;
                                        exe_op_tmp_src = OpcodeSrcDecoded;
                                        if (chan_num(breg) < 32'd8) begin
                                            // hard link: datum at Wptr[0], then
                                            // the engine's PerformIO hand-off
                                            ram_wr_o    <= 1'b1;  wr_valid_o <= (ENABLE_OBSERVATION != 0) ? (1'b1) : 1'd0;
                                            wb_ram_waddr_o_src = WriteAddrSrcWptr;
                                            wr_addr_o   <= (ENABLE_OBSERVATION != 0) ? (wptr) : 32'd0;
                                            wb_ram_wdata_o_src = WriteDataSrcAreg;
                                            wr_data_o   <= (ENABLE_OBSERVATION != 0) ? (areg) : 32'd0;
                                            a_wb_source = ASrcOutputLength;
                                            creg_wb_source = CSrcWptr;
                                            hard_hc       <= chan_idx(breg);
                                            hard_chan_addr<= breg;
                                            hard_is_event <= 1'b0;
                                            ch_isout      <= 1'b1;
                                            state         <= StHardA;
                                        end else if (chan_num(breg) ==
                                                     {28'b0, EVENT_CHAN}) begin
                                            // outword/outbyte on the event
                                            // channel are undefined (fatal)
                                            state <= StError;
                                        end else begin
                                            ram_wr_o    <= 1'b1;  wr_valid_o <= (ENABLE_OBSERVATION != 0) ? (1'b1) : 1'd0;
                                            wb_ram_waddr_o_src = WriteAddrSrcWptr;
                                            wr_addr_o   <= (ENABLE_OBSERVATION != 0) ? (wptr) : 32'd0;
                                            wb_ram_wdata_o_src = WriteDataSrcAreg;
                                            wr_data_o   <= (ENABLE_OBSERVATION != 0) ? (areg) : 32'd0;
                                            a_wb_source = ASrcOutputLength;
                                            creg_wb_source = CSrcWptr;
                                            ch_isout<= 1'b1;
                                            hard_is_event <= 1'b0;
                                            wb_rd_addr_src = ReadAddrSrcBreg;
                                            state   <= StChanW;
                                        end
                                    end else if (op_now == SEC_RESETCH) begin
                                        // resetch: clear the channel word
                                        exe_fn <= 4'hF;
                                        exe_op_tmp_src = OpcodeSrcDecoded;
                                        if (chan_num(areg) < 32'd8) begin
                                            hard_hc        <= chan_idx(areg);
                                            hard_chan_addr <= areg;
                                            wb_rd_addr_src = ReadAddrSrcAreg;  // old word
                                            state          <= StRstH0;
                                        end else begin
                                            wb_rd_addr_src = ReadAddrSrcAreg;
                                            state   <= StRst2;
                                        end
                                    end else if ((op_now == SEC_ENBC) &&
                                                 (areg != 32'h0)) begin
                                        // enbc with the guard enabled
                                        // (A == 0 falls to the generic path)
                                        exe_fn <= 4'hF;
                                        exe_op_tmp_src = OpcodeSrcDecoded;
                                        if (chan_num(breg) <= 32'd8) begin
                                            hard_is_event <= (chan_num(breg) == 32'd8);
                                            hard_hc        <= chan_idx(breg);
                                            hard_chan_addr <= breg;
                                            state          <= StEnbcH0;
                                        end else begin
                                            wb_rd_addr_src = ReadAddrSrcBreg;
                                            state   <= StEnbc2;
                                        end
                                    end else if ((op_now == SEC_DISC) &&
                                                 (breg != 32'h0)) begin
                                        // disc with the guard enabled
                                        // (B == 0 falls to the generic path)
                                        exe_fn <= 4'hF;
                                        exe_op_tmp_src = OpcodeSrcDecoded;
                                        if (chan_num(creg) <= 32'd8) begin
                                            hard_is_event <= (chan_num(creg) == 32'd8);
                                            hard_hc        <= chan_idx(creg);
                                            hard_chan_addr <= creg;
                                            state          <= StDiscH0;
                                        end else begin
                                            wb_rd_addr_src = ReadAddrSrcCreg;
                                            state   <= StDisc2;
                                        end
                                    end else if ((INCLUDE_TEST_OPS != 0) &&
                                                 (op_now == SEC_TESTHARDCHAN)) begin
                                        // testhardchan (0x2D): selected channel
                                        // := A; the stack shift happens in the
                                        // StThc0..2 FSM through the engine's
                                        // channel-stack port (a later A read
                                        // returns the popped DBuff). chan_idx
                                        // masks to the low 3 bits like ChanOffset;
                                        // a non-link operand is out of contract
                                        // (undefined on silicon) - see FINDINGS.
                                        exe_fn          <= 4'hF;
                                        exe_op_tmp_src = OpcodeSrcDecoded;
                                        testchan_sel_r  <= chan_idx(areg);
                                        testchan_push_r <= breg;
                                        state           <= StThc0;
                                    end else if ((ACCURATE_INSTRUCTION_TIMING != 0) &&
                                                 (timed_sec_target > 7'd1)) begin
                                        pad_a_r_tmp_src = PadASrcSecondary; pad_b_r_tmp_src = PadBSrcSecondary; pad_c_r_tmp_src = PadCSrcSecondary;
                                        pad_set_error_r <= sec_err;
                                        pad_clear_error_r <= (op_now == SEC_TESTERR);
                                        state <= StPad;
                                    end else begin
                                        a_wb_source = ASrcSecondary; breg_wb_source = BSrcSecondary; creg_wb_source = CSrcSecondary;
                                        if (sec_err) begin
                                            status_reg[31] <= 1'b1;
                                            // HaltOnError: only a 0->1 Error rise halts
                                            if (!status_reg[31] && status_reg[7])
                                                error_halt_r <= 1'b1;
                                        end
                                        if (op_now == SEC_SETHALTERR) status_reg[7] <= 1'b1;
                                        if (op_now == SEC_CLRHALTERR) status_reg[7] <= 1'b0;
                                        if (op_now == SEC_TESTERR)   status_reg[31] <= 1'b0;
                                        if (INCLUDE_T805_FPU != 0) begin
                                            if (fp_state_op(op_now)) fp_round_r <= 2'd0;
                                            if ((op_now == SEC_FPGT) || (op_now == SEC_FPEQ))
                                                fp_error_r <= fp_error_r || fp_not_finite(fp_fa, fp_double[0]) || fp_not_finite(fp_fb, fp_double[1]);
                                            if (op_now == SEC_FPTESTERR)
                                                fp_error_r <= 1'b0;
                                            else if (op_now == SEC_FPENTRY) begin
                                                case (areg)
                                                    32'h23: fp_error_r <= 1'b1;
                                                    32'h9C: fp_error_r <= 1'b0;
                                                    32'h06: fp_round_r <= 2'd1;
                                                    32'h04: fp_round_r <= 2'd2;
                                                    32'h05: fp_round_r <= 2'd3;
                                                    default: begin end
                                                endcase
                                            end
                                        end
                                        if (INCLUDE_TEST_OPS != 0) begin
                                            // store-register test ops: the
                                            // register takes the old A while
                                            // the stack pops (A:=B, B:=C).
                                            if (op_now == SEC_TESTSTS) status_reg <= areg;
                                            if (op_now == SEC_TESTSTE) ereg_r_tmp_src = ESrcAreg;
                                            if (op_now == SEC_TESTSTD) dreg_r     <= areg;
                                        end
                                        if (op_now == SEC_STTIMER) begin
                                            // sttimer: both timer clocks := A
                                            clk0_r <= areg;
                                            clk1_r <= areg;
                                        end
                                        // queue-pointer stores (F13): write the
                                        // selected front/back register from A
                                        if (op_now == SEC_STHF)      fptr0_ptr_src = HighFrontSrcAreg;
                                        else if (op_now == SEC_STHB) bptr0_ptr_src = HighBackSrcAreg;
                                        else if (op_now == SEC_STLF) fptr1_ptr_src = LowFrontSrcAreg;
                                        else if (op_now == SEC_STLB) bptr1_ptr_src = LowBackSrcAreg;
                                        // debugger/timer flags (tn61):
                                        // EnableJ0Break, per-priority timer
                                        // interrupt enables.
                                        if (op_now == SEC_SETJ0BREAK)   j0break_r <= 1'b1;
                                        if (op_now == SEC_CLRJ0BREAK)   j0break_r <= 1'b0;
                                        if (op_now == SEC_TIMERDISABLEH) tint_en0_r <= 1'b0;
                                        if (op_now == SEC_TIMERDISABLEL) tint_en1_r <= 1'b0;
                                        if (op_now == SEC_TIMERENABLEH)  tint_en0_r <= 1'b1;
                                        if (op_now == SEC_TIMERENABLEL)  tint_en1_r <= 1'b1;
                                        oreg_tmp_src = OregSrcClear;
                                        insn_first <= 1'b1;
                                        retire_valid_r <= 1'b1;
                                        trace_pc_o  <= (ENABLE_OBSERVATION != 0) ? (insn_first ? pc_now : insn_pc) : 32'd0;
                                        retire_metadata(4'hF, op_now);
                                        trace_a_o   <= (ENABLE_OBSERVATION != 0) ? (sec_a) : 32'd0; trace_b_o <= (ENABLE_OBSERVATION != 0) ? (sec_b) : 32'd0;
                                        trace_c_o   <= (ENABLE_OBSERVATION != 0) ? (sec_c) : 32'd0; trace_wptr_o <= (ENABLE_OBSERVATION != 0) ? (wptr) : 32'd0;
                                        ibyte <= ibyte + 2'd1;
                                        if (ibyte == 2'd3) begin
                                            fetch_addr_wb_source = FetchSrcNextWord;
                                            fetch_ibyte <= 2'd0;
                                            state       <= StFetch;
                                        end
                                    end
                                end

                                default: state <= StError;
                            endcase
                    end
                    end
                end

                // ------------------------------------------------------
                // ldl/ldnl/ret/endp/lend read complete
                StRead: begin
                    if ((INCLUDE_T805_FPU != 0) && (exe_fn == 4'hF) && fp_load_op(exe_op)) begin
                        if (fp_two_word_op(exe_op) && !fp_mem_second_r) begin
                            fp_mem_low_r <= body_rdata;
                            fp_mem_second_r <= 1'b1;
                            wb_rd_addr_src = ReadAddrSrcFpSecond;
                        end else if (fp_memory_numeric) fp_issue_commit(1'b1);
                        else fp_memory_commit(fp_indexed_op(exe_op));
                    end else if ((exe_fn == 4'hF) && (exe_op == SEC_ENDP)) begin
                        // end process: two phases (count at A+4, then record
                        // Iptr at A). A/B/C unchanged in the trace.
                        if (endp_phase == 1'b0) begin
                            if (body_rdata == 32'd1) begin
                                // last iteration: fetch the record Iptr next
                                endp_phase <= 1'b1;
                                wb_rd_addr_src = ReadAddrSrcAreg;
                            end else begin
                                // count > 1: decrement it and deschedule
                                ram_wr_o    <= !endp_fast_r;
                                endp_fast_r <= 1'b0;  wr_valid_o <= (ENABLE_OBSERVATION != 0) ? (1'b1) : 1'd0;
                                wb_ram_waddr_o_src = WriteAddrSrcAregNext;
                                wr_addr_o   <= (ENABLE_OBSERVATION != 0) ? (areg + 32'd4) : 32'd0;
                                wb_ram_wdata_o_src = WriteDataSrcDecrement;
                                wr_data_o   <= (ENABLE_OBSERVATION != 0) ? (body_rdata - 32'd1) : 32'd0;
                                status_reg[1] <= 1'b1;   // GotoSNP
                                oreg_tmp_src = OregSrcClear;
                                insn_first <= 1'b1;
                                retire_valid_r <= 1'b1;
                                sched_defer_retirement(1'b0);
                                trace_pc_o  <= (ENABLE_OBSERVATION != 0) ? (insn_pc) : 32'd0;
                                retire_metadata(exe_fn, exe_op);
                                trace_a_o   <= (ENABLE_OBSERVATION != 0) ? (areg) : 32'd0; trace_b_o <= (ENABLE_OBSERVATION != 0) ? (breg) : 32'd0;
                                trace_c_o   <= (ENABLE_OBSERVATION != 0) ? (creg) : 32'd0; trace_wptr_o <= (ENABLE_OBSERVATION != 0) ? (wptr) : 32'd0;
                                ibyte <= ibyte + 2'd1;
                                if (sched_live_r && (sched_analyse_r || analyse_i)) begin
                                    sched_emit_retirement(1'b1);
                                    state <= StDecode;
                                end else if (sched_live_r) begin
                                    state <= StSnp;
                                end else if (ibyte == 2'd3) begin
                                    fetch_addr_wb_source = FetchSrcNextWord;
                                    fetch_ibyte <= 2'd0;
                                    state       <= StFetch;
                                end else begin
                                    state <= StDecode;
                                end
                            end
                        end else begin
                            endp_fast_r <= 1'b0;
                            // last iteration continues the loop body:
                            // Wdesc := A | priority, Iptr := record Iptr
                            wdesc_ptr_src = WdescSrcAregSamePriority;
                            fetch_addr_wb_source = FetchSrcReadData;
                            fetch_ibyte <= body_rdata[1:0];
                            oreg_tmp_src = OregSrcClear;
                            insn_first <= 1'b1;
                            retire_valid_r <= 1'b1;
                            sched_defer_retirement(1'b1);
                            if (sched_live_r) begin
                                sched_target_r <= 6'd7;
                                sched_iptr_r <= body_rdata;
                                sched_wdesc_r <= areg | {31'b0, pri};
                                if (!sched_internal(body_rdata)) begin
                                    sched_emit_retirement(1'b1);
                                end
                            end
                            trace_pc_o  <= (ENABLE_OBSERVATION != 0) ? (insn_pc) : 32'd0;
                            retire_metadata(exe_fn, exe_op);
                            trace_a_o   <= (ENABLE_OBSERVATION != 0) ? (areg) : 32'd0; trace_b_o <= (ENABLE_OBSERVATION != 0) ? (breg) : 32'd0;
                            trace_c_o   <= (ENABLE_OBSERVATION != 0) ? (creg) : 32'd0; trace_wptr_o <= (ENABLE_OBSERVATION != 0) ? (areg & 32'hFFFFFFFE) : 32'd0;
                            if (sched_live_r && (sched_analyse_r || analyse_i))
                                sched_emit_retirement(1'b1);
                            state <= StFetch;
                        end
                    end else if ((exe_fn == 4'hF) && (exe_op == SEC_LEND)) begin
                        // loop end: count at B+4, record Iptr at B,
                        // A = loop-body byte length. A/B/C unchanged.
                        if (lend_phase == 1'b0) begin
                            // mem[B+4] := count - 1 (pulsed this cycle)
                            ram_wr_o    <= 1'b1;  wr_valid_o <= (ENABLE_OBSERVATION != 0) ? (1'b1) : 1'd0;
                            wb_ram_waddr_o_src = WriteAddrSrcBregNext;
                            wr_addr_o   <= (ENABLE_OBSERVATION != 0) ? (breg + 32'd4) : 32'd0;
                            wb_ram_wdata_o_src = WriteDataSrcDecrement;
                            wr_data_o   <= (ENABLE_OBSERVATION != 0) ? (body_rdata - 32'd1) : 32'd0;
                            if ((body_rdata != 32'd1) &&
                                ((body_rdata - 32'd1) < 32'h80000000)) begin
                                // count still positive: read the record Iptr
                                lend_phase <= 1'b1;
                                wb_rd_addr_src = ReadAddrSrcBreg;
                            end else begin
                                // loop finished (count <= 0): Iptr stays at
                                // the next instruction - t414b.occ o.lend's
                                // TRUE branch is SKIP (do not jump back)
                                fetch_addr_wb_source = FetchSrcSuccessor;
                                fetch_ibyte <= exe_next[1:0];
                                oreg_tmp_src = OregSrcClear;
                                insn_first <= 1'b1;
                                retire_valid_r <= 1'b1;
                                trace_pc_o  <= (ENABLE_OBSERVATION != 0) ? (insn_pc) : 32'd0;
                                retire_metadata(exe_fn, exe_op);
                                trace_a_o   <= (ENABLE_OBSERVATION != 0) ? (areg) : 32'd0; trace_b_o <= (ENABLE_OBSERVATION != 0) ? (breg) : 32'd0;
                                trace_c_o   <= (ENABLE_OBSERVATION != 0) ? (creg) : 32'd0; trace_wptr_o <= (ENABLE_OBSERVATION != 0) ? (wptr) : 32'd0;
                                state <= StFetch;
                            end
                        end else begin
                            // re-enter the loop: record Iptr := old + 1
                            ram_wr_o    <= 1'b1;  wr_valid_o <= (ENABLE_OBSERVATION != 0) ? (1'b1) : 1'd0;
                            wb_ram_waddr_o_src = WriteAddrSrcBreg;
                            wr_addr_o   <= (ENABLE_OBSERVATION != 0) ? (breg) : 32'd0;
                            wb_ram_wdata_o_src = WriteDataSrcIncrement;
                            wr_data_o   <= (ENABLE_OBSERVATION != 0) ? (body_rdata + 32'd1) : 32'd0;
                            if (pri && (slice_count_r >= 2'd2)) begin
                                // low-priority timeslice on the loop-continue
                                // branch only; resume the loop body
                                // (github:pahihu/t4 D_check).
                                ts_lend <= 1'b1;
                                state   <= StTsIptr;
                            end else begin
                                fetch_addr_wb_source = FetchSrcLoopTarget;
                                fetch_ibyte <= lend_target[1:0];
                                oreg_tmp_src = OregSrcClear;
                                insn_first <= 1'b1;
                                retire_valid_r <= 1'b1;
                                trace_pc_o  <= (ENABLE_OBSERVATION != 0) ? (insn_pc) : 32'd0;
                                retire_metadata(exe_fn, exe_op);
                                trace_a_o   <= (ENABLE_OBSERVATION != 0) ? (areg) : 32'd0; trace_b_o <= (ENABLE_OBSERVATION != 0) ? (breg) : 32'd0;
                                trace_c_o   <= (ENABLE_OBSERVATION != 0) ? (creg) : 32'd0; trace_wptr_o <= (ENABLE_OBSERVATION != 0) ? (wptr) : 32'd0;
                                state <= StFetch;
                            end
                        end
                    end else begin
                        oreg_tmp_src = OregSrcClear;
                        insn_first <= 1'b1;
                        retire_valid_r <= 1'b1;
                        trace_pc_o  <= (ENABLE_OBSERVATION != 0) ? (insn_pc) : 32'd0;
                        retire_metadata(exe_fn, exe_op);
                        trace_wptr_o<= (ENABLE_OBSERVATION != 0) ? (wptr) : 32'd0;
                        ibyte <= ibyte + 2'd1;
                    if ((exe_fn == 4'hF) && (exe_op == SEC_POSTNORMSN)) begin
                        a_wb_source = ASrcPostnorm; breg_wb_source = BSrcPostnorm; creg_wb_source = CSrcPostnorm;
                        trace_a_o <= (ENABLE_OBSERVATION != 0) ? (pn_a) : 32'd0; trace_b_o <= (ENABLE_OBSERVATION != 0) ? (pn_b) : 32'd0; trace_c_o <= (ENABLE_OBSERVATION != 0) ? (pn_c) : 32'd0;
                        if (ibyte == 2'd3) begin
                            fetch_addr_wb_source = FetchSrcNextWord;
                            fetch_ibyte <= 2'd0;
                            state <= StFetch;
                        end else begin
                            state <= StDecode;
                        end
                    end else if ((exe_fn == 4'hF) && (exe_op == SEC_LB)) begin
                        // lb: A := zero-extended byte at [A]; B/C unchanged
                        a_wb_source = ASrcReadByte;
                        trace_a_o <= (ENABLE_OBSERVATION != 0) ? ((body_rdata >> (8 * rd_addr[1:0])) & 32'h000000FF) : 32'd0;
                        trace_b_o <= (ENABLE_OBSERVATION != 0) ? (breg) : 32'd0; trace_c_o <= (ENABLE_OBSERVATION != 0) ? (creg) : 32'd0;
                        if (ibyte == 2'd3) begin
                            fetch_addr_wb_source = FetchSrcNextWord;
                            fetch_ibyte <= 2'd0;
                            state       <= StFetch;
                        end else begin
                            state <= StDecode;
                        end
                    end else if ((exe_fn == 4'hF) && (exe_op == SEC_RET)) begin
                        // ret: Iptr := mem[Wptr]; Wptr += 16 (stack untouched)
                        wdesc_ptr_src = WdescSrcReturnWorkspace;
                        fetch_addr_wb_source = FetchSrcReadData;
                        fetch_ibyte <= body_rdata[1:0];
                        trace_a_o     <= (ENABLE_OBSERVATION != 0) ? (areg) : 32'd0; trace_b_o <= (ENABLE_OBSERVATION != 0) ? (breg) : 32'd0; trace_c_o <= (ENABLE_OBSERVATION != 0) ? (creg) : 32'd0;
                        trace_wptr_o  <= (ENABLE_OBSERVATION != 0) ? (wptr + 32'd16) : 32'd0;
                        state       <= StFetch;
                    end else begin
                        if (exe_fn == 4'h7) begin              // ldl: push
                            creg_wb_source = CSrcBreg; breg_wb_source = BSrcAreg; a_wb_source = ASrcReadData;
                            trace_a_o <= (ENABLE_OBSERVATION != 0) ? (body_rdata) : 32'd0; trace_b_o <= (ENABLE_OBSERVATION != 0) ? (areg) : 32'd0; trace_c_o <= (ENABLE_OBSERVATION != 0) ? (breg) : 32'd0;
                        end else begin                         // ldnl: overwrite A
                            a_wb_source = ASrcReadData;
                            trace_a_o <= (ENABLE_OBSERVATION != 0) ? (body_rdata) : 32'd0; trace_b_o <= (ENABLE_OBSERVATION != 0) ? (breg) : 32'd0; trace_c_o <= (ENABLE_OBSERVATION != 0) ? (creg) : 32'd0;
                        end
                        if (ibyte == 2'd3) begin
                            fetch_addr_wb_source = FetchSrcNextWord;
                            fetch_ibyte <= 2'd0;
                            state       <= StFetch;
                        end else begin
                            state <= StDecode;
                        end
                    end
                    end
                end

                // ------------------------------------------------------
                // Fast internal LEND: count read in decode, then count
                // write, index read and index write on separate port-A edges.
                // A/B/C stay unchanged. Accurate timing includes the following
                // two demand-fetch edges on the continuing branch (table11.17).
                StLendCount: begin
                    if (control_port_ok) begin
                        wr_valid_o <= (ENABLE_OBSERVATION != 0) ? (1'b1) : 1'd0;
                        wr_addr_o <= (ENABLE_OBSERVATION != 0) ? (breg + 32'd4) : 32'd0;
                        wr_data_o <= (ENABLE_OBSERVATION != 0) ? (cpu_ram_rdata_i - 32'd1) : 32'd0;
                        lend_continue_r <= (cpu_ram_rdata_i != 32'd1) &&
                            ((cpu_ram_rdata_i - 32'd1) < 32'h80000000);
                        if ((cpu_ram_rdata_i != 32'd1) &&
                            ((cpu_ram_rdata_i - 32'd1) < 32'h80000000)) begin
                            state <= StLendIndex;
                        end else begin
                            // Midword exit needs no fetch. Boundary exit has
                            // two demand-fetch edges, reducing padding by two.
                            lend_pad_r <= (ACCURATE_INSTRUCTION_TIMING != 0) ?
                                ((ibyte == 2'd3) ? 3'd1 : 3'd3) : 3'd1;
                            state <= StLendDone;
                        end
                    end
                end
                StLendIndex: begin
                    if (control_port_ok) state <= StLendWrite;
                end
                StLendWrite: begin
                    if (control_port_ok) begin
                        wr_valid_o <= (ENABLE_OBSERVATION != 0) ? (1'b1) : 1'd0;
                        wr_addr_o <= (ENABLE_OBSERVATION != 0) ? (breg) : 32'd0;
                        wr_data_o <= (ENABLE_OBSERVATION != 0) ? (cpu_ram_rdata_i + 32'd1) : 32'd0;
                        if (pri && (slice_count_r >= 2'd2)) begin
                            ts_lend <= 1'b1;
                            state <= StTsIptr;
                        end else begin
                            lend_pad_r <= (ACCURATE_INSTRUCTION_TIMING != 0) ? 3'd4 : 3'd1;
                            state <= StLendDone;
                        end
                    end
                end
                StLendDone: begin
                    if (lend_pad_r > 3'd1) lend_pad_r <= lend_pad_r - 3'd1;
                    else begin
                        oreg_tmp_src = OregSrcFpClear; insn_first <= 1'b1;
                        retire_valid_r <= 1'b1;
                        trace_pc_o <= (ENABLE_OBSERVATION != 0) ? (insn_pc) : 32'd0;
                        retire_metadata(exe_fn, exe_op);
                        trace_a_o <= (ENABLE_OBSERVATION != 0) ? (areg) : 32'd0; trace_b_o <= (ENABLE_OBSERVATION != 0) ? (breg) : 32'd0;
                        trace_c_o <= (ENABLE_OBSERVATION != 0) ? (creg) : 32'd0; trace_wptr_o <= (ENABLE_OBSERVATION != 0) ? (wptr) : 32'd0;
                        if (lend_continue_r) begin
                            fetch_addr_wb_source = FetchSrcLoopTarget;
                            fetch_ibyte <= lend_target[1:0];
                            state <= StFetch;
                        end else begin
                            ibyte <= ibyte + 2'd1;
                            if (ibyte == 2'd3) begin
                                fetch_addr_wb_source = FetchSrcNextWord;
                                fetch_ibyte <= 2'd0;
                                state <= StFetch;
                            end else state <= StDecode;
                        end
                    end
                end

                // Tables11.9/11.17 count basic control execution plus target
                // refill. A decode-issued target prefetch costs one adoption
                // edge; padding before commit makes J3, taken CJ4 and GCALL4.
                // Untaken CJ commits on its second edge and can adopt the
                // successor on the prefetch's ready edge at a word boundary.
                StControlPad: begin
                    if (control_pad_r > 2'd1) control_pad_r <= control_pad_r - 2'd1;
                    else begin
                        oreg_tmp_src = OregSrcFpClear; insn_first <= 1'b1;
                        retire_valid_r <= 1'b1;
                        trace_pc_o <= (ENABLE_OBSERVATION != 0) ? (insn_pc) : 32'd0;
                        retire_metadata(exe_fn, exe_op);
                        trace_a_o <= (ENABLE_OBSERVATION != 0) ? (areg) : 32'd0; trace_b_o <= (ENABLE_OBSERVATION != 0) ? (breg) : 32'd0;
                        trace_c_o <= (ENABLE_OBSERVATION != 0) ? (creg) : 32'd0; trace_wptr_o <= (ENABLE_OBSERVATION != 0) ? (wptr) : 32'd0;
                        if ((exe_fn != 4'hA) || (areg == 32'd0)) begin
                            if (exe_fn == 4'hF) begin
                                fetch_addr_wb_source = FetchSrcAreg;
                                fetch_ibyte <= areg[1:0];
                                a_wb_source = ASrcSuccessor; trace_a_o <= (ENABLE_OBSERVATION != 0) ? (exe_next) : 32'd0;
                                br_pf <= (pf_valid && (pf_addr == (areg & 32'hFFFFFFFC))) ||
                                    (mem_busy && mem_pf && (mem_xaddr == (areg & 32'hFFFFFFFC)));
                            end else begin
                                fetch_addr_wb_source = FetchSrcLatchedTarget;
                                fetch_ibyte <= tgt_latch[1:0];
                                br_pf <= (pf_valid && (pf_addr == (tgt_latch & 32'hFFFFFFFC))) ||
                                    (mem_busy && mem_pf && (mem_xaddr == (tgt_latch & 32'hFFFFFFFC)));
                            end
                            state <= StFetch;
                        end else begin
                            a_wb_source = ASrcBreg; breg_wb_source = BSrcCreg;
                            trace_a_o <= (ENABLE_OBSERVATION != 0) ? (breg) : 32'd0; trace_b_o <= (ENABLE_OBSERVATION != 0) ? (creg) : 32'd0;
                            ibyte <= ibyte + 2'd1;
                            if (ibyte != 2'd3) state <= StDecode;
                            else if (pf_valid && (pf_addr == pf_next_addr)) begin
                                ireg <= pf_word; ibase_tmp_src = IbaseSrcPrefetch; ibyte <= 2'd0;
                                iword_dirty_r <= 1'b0; pf_valid <= 1'b0;
                                state <= StDecode;
                            end else if (mem_busy && mem_pf && ready_xfer &&
                                         (mem_xaddr == pf_next_addr)) begin
                                ireg <= rdata_xfer; ibase_tmp_src = IbaseSrcTransaction; ibyte <= 2'd0;
                                iword_dirty_r <= 1'b0; pf_valid <= 1'b0;
                                state <= StDecode;
                            end else begin
                                fetch_addr_wb_source = FetchSrcPrefetchNext; fetch_ibyte <= 2'd0;
                                seq_pf_wait <= mem_busy && mem_pf && (mem_xaddr == pf_next_addr);
                                state <= StFetch;
                            end
                        end
                    end
                end

                // Serial arithmetic keeps A/B/C intact until completion. External timer
                // ticks continue during the shift; engine pumping and scheduler
                // dispatch remain at instruction boundaries, as for mul/div.
                StShift: begin
                    if (shift_commit_done) begin
                        if ((ACCURATE_INSTRUCTION_TIMING != 0) && (longshift_active || norm_active) &&
                            (timing_elapsed_r + 7'd1 < shift_reference_target)) begin
                            timing_target_r <= shift_reference_target;
                            pad_a_r_tmp_src = PadASrcShift; pad_b_r_tmp_src = PadBSrcShift; pad_c_r_tmp_src = PadCSrcShift;
                            pad_set_error_r <= 1'b0; pad_clear_error_r <= 1'b0;
                            state <= StPad;
                        end else begin
                            a_wb_source = ASrcShift;
                            breg_wb_source = BSrcShift;
                            creg_wb_source = CSrcShift;
                            oreg_tmp_src = OregSrcClear;
                            insn_first <= 1'b1;
                            retire_valid_r <= 1'b1;
                            trace_pc_o <= (ENABLE_OBSERVATION != 0) ? (insn_pc) : 32'd0;
                            retire_metadata(4'hF, exe_op);
                            trace_a_o <= (ENABLE_OBSERVATION != 0) ? (shift_commit_a) : 32'd0;
                            trace_b_o <= (ENABLE_OBSERVATION != 0) ? (shift_commit_b) : 32'd0;
                            trace_c_o <= (ENABLE_OBSERVATION != 0) ? (shift_commit_c) : 32'd0;
                            trace_wptr_o <= (ENABLE_OBSERVATION != 0) ? (wptr) : 32'd0;
                            ibyte <= ibyte + 2'd1;
                            if (ibyte == 2'd3) begin
                                fetch_addr_wb_source = FetchSrcNextWord;
                                fetch_ibyte <= 2'd0;
                                state <= StFetch;
                            end else begin
                                state <= StDecode;
                            end
                        end
                    end
                end

                // ------------------------------------------------------
                // Deferred computational result: no bus work or next decode
                // occurs here. The last padding edge is the commit edge itself.
                StPad: begin
                    if (timing_elapsed_r + 7'd1 >= timing_target_r) begin
                        a_wb_source = ASrcPadded; breg_wb_source = BSrcPadded; creg_wb_source = CSrcPadded;
                        // Enable becomes visible at retirement, so a due
                        // timer cannot divert an unfinished padded opcode.
                        if ((exe_fn == 4'hF) && (exe_op == SEC_TIMERENABLEH)) tint_en0_r <= 1'b1;
                        if ((exe_fn == 4'hF) && (exe_op == SEC_TIMERENABLEL)) tint_en1_r <= 1'b1;
                        if (pad_clear_error_r) status_reg[31] <= 1'b0;
                        else if (pad_set_error_r) begin
                            status_reg[31] <= 1'b1;
                            if (!status_reg[31] && status_reg[7]) error_halt_r <= 1'b1;
                        end
                        oreg_tmp_src = OregSrcFpClear; insn_first <= 1'b1;
                        retire_valid_r <= 1'b1;
                        trace_pc_o <= (ENABLE_OBSERVATION != 0) ? (insn_pc) : 32'd0; retire_metadata(exe_fn, exe_op);
                        trace_a_o <= (ENABLE_OBSERVATION != 0) ? (pad_a_r) : 32'd0; trace_b_o <= (ENABLE_OBSERVATION != 0) ? (pad_b_r) : 32'd0; trace_c_o <= (ENABLE_OBSERVATION != 0) ? (pad_c_r) : 32'd0;
                        trace_wptr_o <= (ENABLE_OBSERVATION != 0) ? (wptr) : 32'd0;
                        ibyte <= ibyte + 2'd1;
                        if (ibyte == 2'd3) begin
                            fetch_addr_wb_source = FetchSrcNextWord; fetch_ibyte <= 2'd0;
                            state <= StFetch;
                        end else state <= StDecode;
                    end
                end

                // Serial CRC keeps all architectural operands until its final
                // edge. Parallel CRC takes the ordinary decode commit path.
                StCrc: begin
                    if (crc_done) begin
                        a_wb_source = ASrcCrc;
                        breg_wb_source = BSrcCreg;
                        creg_wb_source = CSrcCrc;
                        oreg_tmp_src = OregSrcClear;
                        insn_first <= 1'b1;
                        retire_valid_r <= 1'b1;
                        trace_pc_o <= (ENABLE_OBSERVATION != 0) ? (insn_pc) : 32'd0;
                        retire_metadata(4'hF, exe_op);
                        trace_a_o <= (ENABLE_OBSERVATION != 0) ? (crc_result) : 32'd0;
                        trace_b_o <= (ENABLE_OBSERVATION != 0) ? (creg) : 32'd0;
                        trace_c_o <= (ENABLE_OBSERVATION != 0) ? (crc_result) : 32'd0;
                        trace_wptr_o <= (ENABLE_OBSERVATION != 0) ? (wptr) : 32'd0;
                        ibyte <= ibyte + 2'd1;
                        if (ibyte == 2'd3) begin
                            fetch_addr_wb_source = FetchSrcNextWord;
                            fetch_ibyte <= 2'd0;
                            state <= StFetch;
                        end else begin
                            state <= StDecode;
                        end
                    end
                end

                // ------------------------------------------------------
                // div/rem/ldiv: divider done; commit per the latched op
                //   div: A := signed(B/A), B := C; C := silicon divider tail
                //   rem: A := signed(B rem A) (dividend sign), B := C
                //   ldiv: A := quotient, B/C := remainder; error -> (oldB,oldC,oldC)
                StDiv: begin
                    if (div_done) begin
                        // Nonstock division commits on completion without dummy cycles.
                        if ((ACCURATE_INSTRUCTION_TIMING != 0) &&
                            (DIV_ALGORITHM == DIVIDER_NONRESTORING) &&
                            (timing_elapsed_r + 7'd1 < timing_target_r)) begin
                            pad_a_r_tmp_src = PadASrcDivide; pad_b_r_tmp_src = PadBSrcDivide; pad_c_r_tmp_src = PadCSrcDivide;
                            pad_set_error_r <= div_err_r; pad_clear_error_r <= 1'b0;
                            state <= StPad;
                        end else begin
                        if (div_err_r) begin
                            status_reg[31] <= 1'b1;
                            // HaltOnError: only a 0->1 Error rise halts
                            if (!status_reg[31] && status_reg[7])
                                error_halt_r <= 1'b1;
                        end
                        oreg_tmp_src = OregSrcClear;
                        insn_first <= 1'b1;
                        retire_valid_r <= 1'b1;
                        trace_pc_o  <= (ENABLE_OBSERVATION != 0) ? (insn_pc) : 32'd0;
                        retire_metadata(4'hF, exe_op);
                        trace_wptr_o<= (ENABLE_OBSERVATION != 0) ? (wptr) : 32'd0;
                        ibyte <= ibyte + 2'd1;
                        if (exe_op == SEC_LDIVX) begin
                            a_wb_source = ASrcDivide;
                            breg_wb_source = BSrcDivide;
                            creg_wb_source = CSrcDivide;
                            trace_a_o <= (ENABLE_OBSERVATION != 0) ? (div_err_r ? breg : div_q[31:0]) : 32'd0;
                            trace_b_o <= (ENABLE_OBSERVATION != 0) ? (div_err_r ? creg : div_r) : 32'd0;
                            trace_c_o <= (ENABLE_OBSERVATION != 0) ? (div_err_r ? creg : div_r) : 32'd0;
                        end else begin
                            // Preserve silicon's unspecified error results:
                            // DIV keeps its divisor; REM returns its dividend.
                            a_wb_source = ASrcLongDivide;
                            breg_wb_source = BSrcCreg;
                            creg_wb_source = CSrcLongDivide;
                            trace_a_o <= (ENABLE_OBSERVATION != 0) ? (div_err_r ?
                                         ((exe_op == SEC_DIVX) ? areg : breg) :
                                         ((exe_op == SEC_DIVX) ?
                                          (div_sign_q ? -div_q[31:0] : div_q[31:0]) :
                                          (div_sign_b ? -div_r : div_r))) : 32'd0;
                            trace_b_o <= (ENABLE_OBSERVATION != 0) ? (creg) : 32'd0;
                            trace_c_o <= (ENABLE_OBSERVATION != 0) ? (div_err_r ? creg :
                                         ((exe_op == SEC_DIVX) ? div_tail : div_r)) : 32'd0;
                        end
                        if (ibyte == 2'd3) begin
                            fetch_addr_wb_source = FetchSrcNextWord;
                            fetch_ibyte <= 2'd0;
                            state       <= StFetch;
                        end else begin
                            state <= StDecode;
                        end
                        end
                    end
                end

                // ------------------------------------------------------
                // mul/prod/lmul: iterative unit done; commit per the latched
                // op. mul: A := low word, B := C, overflow -> error flag;
                // prod: same without the error rule; lmul: (B:A) := product.
                // fmul: signed Q1.31 product rounded to nearest, ties to even.
                StFpuExec: begin
                    if (fp_exec_ready_r) begin
                        if (fp_exec_rem_r) begin
                            a_wb_source = ASrcOne; breg_wb_source = BSrcAreg; creg_wb_source = CSrcBreg;
                        end else if (fp_exec_pop_r) begin
                            a_wb_source = ASrcBreg;
                            breg_wb_source = BSrcCreg;
                        end
                        fp_error_r <= fp_error_r || fp_exec_error_r;
                        fp_round_r <= 2'd0;
                        oreg_tmp_src = OregSrcFpClear;
                        insn_first <= 1'b1;
                        fp_mem_second_r <= 1'b0;
                        retire_valid_r <= 1'b1;
                        trace_pc_o <= (ENABLE_OBSERVATION != 0) ? (insn_pc) : 32'd0;
                        retire_metadata(exe_fn, exe_op);
                        trace_wptr_o <= (ENABLE_OBSERVATION != 0) ? (wptr) : 32'd0;
                        trace_a_o <= (ENABLE_OBSERVATION != 0) ? (fp_exec_rem_r ? 32'd1 : (fp_exec_pop_r ? breg : areg)) : 32'd0;
                        trace_b_o <= (ENABLE_OBSERVATION != 0) ? (fp_exec_rem_r ? areg : (fp_exec_pop_r ? creg : breg)) : 32'd0;
                        trace_c_o <= (ENABLE_OBSERVATION != 0) ? (fp_exec_rem_r ? breg : creg) : 32'd0;
                        ibyte <= ibyte + 2'd1;
                        if (ibyte == 2'd3) begin
                            fetch_addr_wb_source = FetchSrcNextWord;
                            fetch_ibyte <= 2'd0;
                            state <= StFetch;
                        end else state <= StDecode;
                    end
                end

                StMul: begin
                    if (mul_done) begin
                        // Nonstock algorithms opt out of artificial reference padding.
                        if ((ACCURATE_INSTRUCTION_TIMING != 0) &&
                            (MUL_ALGORITHM == MULTIPLIER_SHIFT_ADD) &&
                            (timing_elapsed_r + 7'd1 < timed_mul_target)) begin
                            pad_a_r_tmp_src = PadASrcMultiply; pad_b_r_tmp_src = PadBSrcMultiply; pad_c_r_tmp_src = PadCSrcMultiply;
                            pad_set_error_r <= timed_mul_error; pad_clear_error_r <= 1'b0;
                            timing_target_r <= timed_mul_target;
                            state <= StPad;
                        end else begin
                        oreg_tmp_src = OregSrcClear;
                        insn_first <= 1'b1;
                        retire_valid_r <= 1'b1;
                        trace_pc_o  <= (ENABLE_OBSERVATION != 0) ? (insn_pc) : 32'd0;
                        retire_metadata(4'hF, exe_op);
                        trace_wptr_o<= (ENABLE_OBSERVATION != 0) ? (wptr) : 32'd0;
                        ibyte <= ibyte + 2'd1;
                        if (exe_op == SEC_LMUL) begin
                            a_wb_source = ASrcMultiplyLow;
                            breg_wb_source = BSrcMultiplyHigh;
                            // Formally undefined C: measured T425A leaves
                            // the high result, after consuming its addend.
                            creg_wb_source = CSrcMultiplyHigh;
                            trace_a_o <= (ENABLE_OBSERVATION != 0) ? (mul_product[31:0]) : 32'd0;
                            trace_b_o <= (ENABLE_OBSERVATION != 0) ? (mul_product[63:32]) : 32'd0;
                            trace_c_o <= (ENABLE_OBSERVATION != 0) ? (mul_product[63:32]) : 32'd0;
                        end else if (exe_op == SEC_FMUL) begin
                            a_wb_source = ASrcFractionMultiply;
                            breg_wb_source = BSrcCreg;
                            // Defined A/B follow ACWG. Preserve observed
                            // silicon C: unrounded signed scaled product.
                            creg_wb_source = CSrcFractionFloor;
                            trace_a_o <= (ENABLE_OBSERVATION != 0) ? (fmul_result) : 32'd0;
                            trace_b_o <= (ENABLE_OBSERVATION != 0) ? (creg) : 32'd0; trace_c_o <= (ENABLE_OBSERVATION != 0) ? (fmul_floor) : 32'd0;
                            // Only (-1)*(-1) lies outside signed Q1.31.
                            if (fmul_overflow) begin
                                status_reg[31] <= 1'b1;
                                if (!status_reg[31] && status_reg[7])
                                    error_halt_r <= 1'b1;
                            end
                        end else begin
                            a_wb_source = ASrcMultiplyLow;
                            breg_wb_source = BSrcCreg;
                            trace_a_o <= (ENABLE_OBSERVATION != 0) ? (mul_product[31:0]) : 32'd0;
                            trace_b_o <= (ENABLE_OBSERVATION != 0) ? (creg) : 32'd0; trace_c_o <= (ENABLE_OBSERVATION != 0) ? (creg) : 32'd0;
                            if ((exe_op == SEC_MUL) &&
                                (mul_signed_hi !=
                                 (mul_product[31] ? 32'hFFFFFFFF : 32'h0))) begin
                                status_reg[31] <= 1'b1;
                                // HaltOnError: only a 0->1 Error rise halts
                                if (!status_reg[31] && status_reg[7])
                                    error_halt_r <= 1'b1;
                            end
                        end
                        if (ibyte == 2'd3) begin
                            fetch_addr_wb_source = FetchSrcNextWord;
                            fetch_ibyte <= 2'd0;
                            state       <= StFetch;
                        end else begin
                            state <= StDecode;
                        end
                        end
                    end
                end

                // ------------------------------------------------------
                // move: one byte per cycle from mv_src to mv_dst until
                // mv_len reaches zero; publish measured B/C tails on completion.
                // Interruptible (t425.pdf 11.5): a hi-priority timer that
                // expires during the copy (the clocks tick per byte) suspends
                // the move - MoveBit is set, the trace records the bytes so
                // far, and the boundary fire preempts. The cursor + Ereg are
                // journalled by SaveRegisters and the move resumes from
                // StSnpRstN (mv_resume suppresses the second trace record).
                StMove: begin
                    if (sched_move_entry_r) begin
                        sched_move_entry_r <= 1'b0;
                        if (mv_word_ok && mv_len != 32'h0) state <= StMoveRd;
                    end else if (mv_len == 32'h0) begin
                        if (!status_reg[2]) begin
                            breg_wb_source = BSrcMoveTail;
                            creg_wb_source = CSrcMoveTail;
                        end
                        if (mv_resume && status_reg[2]) begin
                            status_reg[3] <= 1'b0;
                            status_reg[2] <= 1'b0;
                            ch_desc_tmp_src = ChannelSrcEreg;
                            state <= StEngRun;
                        end else if (mv_resume) begin
                            // resumed: remaining bytes were already written;
                            // no record of its own - they belong to the next
                            // instruction (matches golden StartNextProcess).
                            mv_resume    <= 1'b0;
                            status_reg[3]<= 1'b0;
                            oreg_tmp_src = OregSrcClear;
                            insn_first <= 1'b1;
                            state <= StFetch;   // fetch_addr set by StSnpRstN
                        end else begin
                            status_reg[3] <= 1'b0;
                            oreg_tmp_src = OregSrcClear;
                            insn_first <= 1'b1;
                            retire_valid_r <= 1'b1;
                            trace_pc_o  <= (ENABLE_OBSERVATION != 0) ? (insn_pc) : 32'd0;
                            retire_metadata(4'hF, exe_op);
                            trace_a_o   <= (ENABLE_OBSERVATION != 0) ? (areg) : 32'd0; trace_b_o <= (ENABLE_OBSERVATION != 0) ? (mv_tail_b) : 32'd0; trace_c_o <= (ENABLE_OBSERVATION != 0) ? (mv_tail_c) : 32'd0;
                            trace_wptr_o<= (ENABLE_OBSERVATION != 0) ? (wptr) : 32'd0;
                            ibyte <= ibyte + 2'd1;
                            if (ibyte == 2'd3) begin
                                fetch_addr_wb_source = FetchSrcNextWord;
                                fetch_ibyte <= 2'd0;
                                state       <= StFetch;
                            end else begin
                                state <= StDecode;
                            end
                        end
                    end else if (pump_required) begin
                        if (pump_yield) pump_credit_r <= 1'b1;
                        else if (pump_budget_left) eng_step_o <= 1'b1;
                    end else if (hi_move_wake) begin
                        // high-priority wake at a copy checkpoint: commit the
                        // partial copy, mark MoveBit and preempt.
                        status_reg[3] <= 1'b1;
                        retire_valid_r <= !mv_resume;
                        trace_pc_o  <= (ENABLE_OBSERVATION != 0) ? (insn_pc) : 32'd0;
                        retire_metadata(4'hF, exe_op);
                        trace_a_o   <= (ENABLE_OBSERVATION != 0) ? (areg) : 32'd0; trace_b_o <= (ENABLE_OBSERVATION != 0) ? (breg) : 32'd0; trace_c_o <= (ENABLE_OBSERVATION != 0) ? (creg) : 32'd0;
                        trace_wptr_o<= (ENABLE_OBSERVATION != 0) ? (wptr) : 32'd0;
                        // The instruction is committed once here. Fetch/decode
                        // selects timer, link, then event via shared paths.
                        oreg_tmp_src = OregSrcClear;
                        insn_first <= 1'b1;
                        if (mv_resume) begin
                            state <= StFetch;
                        end else begin
                            ibyte <= ibyte + 2'd1;
                            if (ibyte == 2'd3) begin
                                fetch_addr_wb_source = FetchSrcNextWord;
                                fetch_ibyte <= 2'd0;
                                state <= StFetch;
                            end else state <= StDecode;
                        end
                    end else if (mv_word_ok) begin
                        state <= StMoveRd;
                    end else begin
                        // body_rdata holds mem[mv_src & ~3] (see raddr mux);
                        // extract the source lane, write it to the dst lane
                        ram_wr_o    <= 1'b1;
                        wr_valid_o  <= (ENABLE_OBSERVATION != 0) ? (1'b1) : 1'd0;
                        wb_ram_waddr_o_src = WriteAddrSrcMoveWord;
                        wr_addr_o   <= (ENABLE_OBSERVATION != 0) ? (mv_dst & 32'hFFFFFFFC) : 32'd0;
                        wb_ram_wdata_o_src = WriteDataSrcMoveByte;
                        wr_data_o   <= (ENABLE_OBSERVATION != 0) ? ({24'h0, mv_byte} << (8 * mv_dst[1:0])) : 32'd0;
                        wr_be_r   <= 4'h1 << mv_dst[1:0];
                        mv_src_ptr_src = MoveSourceSrcByteStep;
                        mv_dst_ptr_src = MoveDestSrcByteStep;
                        mv_len_tmp_src = MoveLengthSrcByteStep;
                    end
                end

                // Physical-time-only aligned internal-RAM MOVE. Accurate mode
                // surrounds the two-edge word transfers with three setup and
                // three completion padding edges. Native mode enters the read
                // state directly and returns to StMove for the commit edge.
                StMovePre: begin
                    if (mv_pad != 2'd0) mv_pad <= mv_pad - 2'd1;
                    else state <= StMoveRd;
                end
                StMoveRd: begin
                    if (pump_required) begin
                        if (pump_yield) pump_credit_r <= 1'b1;
                        else if (pump_budget_left) eng_step_o <= 1'b1;
                    end else if (hi_move_wake) begin
                        // high-priority wake at a copy checkpoint: commit the
                        // partial copy, mark MoveBit and preempt.
                        status_reg[3] <= 1'b1;
                        retire_valid_r <= !(m2d_word_active ? m2d_resume : mv_resume);
                        m2d_word_active <= 1'b0;
                        trace_pc_o  <= (ENABLE_OBSERVATION != 0) ? (insn_pc) : 32'd0;
                        retire_metadata(4'hF, exe_op);
                        trace_a_o   <= (ENABLE_OBSERVATION != 0) ? (areg) : 32'd0; trace_b_o <= (ENABLE_OBSERVATION != 0) ? (breg) : 32'd0; trace_c_o <= (ENABLE_OBSERVATION != 0) ? (creg) : 32'd0;
                        trace_wptr_o<= (ENABLE_OBSERVATION != 0) ? (wptr) : 32'd0;
                        // The instruction is committed once here. Fetch/decode
                        // selects timer, link, then event via shared paths.
                        oreg_tmp_src = OregSrcClear;
                        insn_first <= 1'b1;
                        if (m2d_word_active ? m2d_resume : mv_resume) begin
                            state <= StFetch;
                        end else begin
                            ibyte <= ibyte + 2'd1;
                            if (ibyte == 2'd3) begin
                                fetch_addr_wb_source = FetchSrcNextWord;
                                fetch_ibyte <= 2'd0;
                                state <= StFetch;
                            end else state <= StDecode;
                        end
                    end else if (!portA_busy) begin
                        state <= StMoveWr;
                    end
                end
                StMoveWr: begin
                    // The registered RAM read result is stable at this edge.
                    // Cursor progress is journalled only after the atomic write.
                    wr_valid_o <= (ENABLE_OBSERVATION != 0) ? (|copy_word_be) : 1'd0;
                    wr_copy_word_o <= (ENABLE_OBSERVATION != 0) ? (1'b1) : 1'd0;
                    wr_addr_o <= (ENABLE_OBSERVATION != 0) ? (copy_word_dst) : 32'd0;
                    wr_data_o <= (ENABLE_OBSERVATION != 0) ? (cpu_ram_rdata_i) : 32'd0;
                    wr_be_r <= copy_word_be;
                    if (m2d_word_active) begin
                        m2d_src_tmp_src = Move2dSourceSrcWordStep;
                        m2d_dst_tmp_src = Move2dDestSrcWordStep;
                        m2d_col_tmp_src = Move2dColumnSrcWordStep;
                        if (m2d_col + 32'd4 == m2d_width) begin
                            m2d_src_tmp_src = Move2dSourceSrcNextRow;
                            m2d_dst_tmp_src = Move2dDestSrcNextRow;
                            m2d_col_tmp_src = Move2dColumnSrcRowStart;
                            m2d_rows_tmp_src = Move2dRowsSrcRowStep;
                            m2d_row_word_ok_r <= m2d_row_word_ok_at_boundary;
                            m2d_word_active <= 1'b0;
                            // T425 table 11.21: (2p + 23) clocks per row.
                            // Decode/parameter loads and final completion
                            // supply ten clocks of the first row, including its
                            // transition into the shared read/write states.
                            // Native timing keeps only the transfer machinery.
                            m2d_row_pad <= ((ACCURATE_INSTRUCTION_TIMING != 0) &&
                                            (MOVE2D_ALGORITHM == MOVE2D_T425)) ?
                                (m2d_first_row ? 5'd13 : 5'd22) : 5'd0;
                            m2d_first_row <= 1'b0;
                            state <= StM2dCopy;
                        end else state <= StMoveRd;
                    end else begin
                        mv_src_ptr_src = MoveSourceSrcWordStep;
                        mv_dst_ptr_src = MoveDestSrcWordStep;
                        mv_len_tmp_src = MoveLengthSrcWordStep;
                        if (mv_len <= 32'd4) begin
                            if (ACCURATE_INSTRUCTION_TIMING != 0) begin
                                mv_pad <= 2'd2;
                                state <= StMovePost;
                            end else begin
                                state <= StMove;
                            end
                        end else state <= StMoveRd;
                    end
                end
                StMovePost: begin
                    if (mv_pad != 2'd0) mv_pad <= mv_pad - 2'd1;
                    else state <= StMove; // Existing completion is the fourth edge.
                end

                // ------------------------------------------------------
                // 2D block move (move2d*; ACWG D.5.1/F.4; INCLUDE_T800_OPS).
                // move2dinit stores the three params; move2dall/nonzero/zero
                // read them back and copy a width x length block. Aligned
                // internal rows use coupled word transfers; other rows and
                // virtual-tick runs keep the byte loop. A hi-priority
                // wake suspends it; MOVE2D_BIT selects the save layout.
                StM2Di0: begin
                    ram_wr_o    <= 1'b1;  wr_valid_o <= (ENABLE_OBSERVATION != 0) ? (1'b1) : 1'd0;
                    wb_ram_waddr_o_src = WriteAddrSrcMove2dBase;          // base+0 := A (rows)
                    wr_addr_o   <= (ENABLE_OBSERVATION != 0) ? (m2d_base) : 32'd0;
                    wb_ram_wdata_o_src = WriteDataSrcAreg;  wr_data_o <= (ENABLE_OBSERVATION != 0) ? (areg) : 32'd0;
                    state       <= StM2Di1;
                end

                StM2Di1: begin
                    ram_wr_o    <= 1'b1;  wr_valid_o <= (ENABLE_OBSERVATION != 0) ? (1'b1) : 1'd0;
                    wb_ram_waddr_o_src = WriteAddrSrcMove2dSourceStride;  // base+4 := B (dstr)
                    wr_addr_o   <= (ENABLE_OBSERVATION != 0) ? (m2d_base + 32'd4) : 32'd0;
                    wb_ram_wdata_o_src = WriteDataSrcBreg;  wr_data_o <= (ENABLE_OBSERVATION != 0) ? (breg) : 32'd0;
                    state       <= StM2Di2;
                end

                StM2Di2: begin
                    if (m2d_row_pad != 5'd0) begin
                        m2d_row_pad <= m2d_row_pad - 5'd1;
                    end else begin
                        ram_wr_o    <= 1'b1;  wr_valid_o <= (ENABLE_OBSERVATION != 0) ? (1'b1) : 1'd0;
                        wb_ram_waddr_o_src = WriteAddrSrcMove2dDestStride;  // base+8 := C (sstr)
                        wr_addr_o   <= (ENABLE_OBSERVATION != 0) ? (m2d_base + 32'd8) : 32'd0;
                        wb_ram_wdata_o_src = WriteDataSrcCreg;  wr_data_o <= (ENABLE_OBSERVATION != 0) ? (creg) : 32'd0;
                        oreg_tmp_src = OregSrcClear;
                        insn_first  <= 1'b1;
                        retire_valid_r <= 1'b1;
                        trace_pc_o  <= (ENABLE_OBSERVATION != 0) ? (insn_pc) : 32'd0;
                        retire_metadata(4'hF, exe_op);
                        trace_a_o   <= (ENABLE_OBSERVATION != 0) ? (areg) : 32'd0; trace_b_o <= (ENABLE_OBSERVATION != 0) ? (breg) : 32'd0; trace_c_o <= (ENABLE_OBSERVATION != 0) ? (creg) : 32'd0;
                        trace_wptr_o<= (ENABLE_OBSERVATION != 0) ? (wptr) : 32'd0;
                        ibyte <= ibyte + 2'd1;
                        if (ibyte == 2'd3) begin
                            fetch_addr_wb_source = FetchSrcNextWord;
                            fetch_ibyte <= 2'd0;
                            state       <= StFetch;
                        end else begin
                            state <= StDecode;
                        end
                    end
                end

                // Read the params back (one word per state): base+0 -> rows,
                // base+4 -> dstr, base+8 -> sstr. A/B/C keep width/dst/src.
                StM2dL0: begin
                    m2d_rows_tmp_src = Move2dRowsSrcReadData;
                    wb_rd_addr_src = ReadAddrSrcMove2dSourceStride;
                    state    <= StM2dL1;
                end

                StM2dL1: begin
                    m2d_dstr <= body_rdata;
                    wb_rd_addr_src = ReadAddrSrcMove2dDestStride;
                    state    <= StM2dL2;
                end

                StM2dL2: begin
                    m2d_row_word_ok_r <= m2d_row_word_ok_at_boundary;
                    m2d_sstr   <= body_rdata;
                    m2d_width  <= areg;
                    m2d_src_tmp_src = Move2dSourceSrcCreg;
                    m2d_dst_tmp_src = Move2dDestSrcBreg;
                    m2d_col_tmp_src = Move2dColumnSrcZero;
                    m2d_resume <= 1'b0;
                    m2d_word_active <= 1'b0;
                    m2d_row_pad <= 5'd0;
                    m2d_first_row <= 1'b1;
                    if ((areg == 32'h0) || areg[31] ||
                        (m2d_rows == 32'h0) || m2d_rows[31]) begin
                        // signed width or length <= 0: nothing to do, but the
                        // instruction still commits (A/B/C unchanged, no
                        // writes); Move bits are left clear.
                        state <= StM2dDone;
                    end else begin
                        status_reg[9]     <= 1'b1;   // MOVE2D_BIT
                        status_reg[3]     <= 1'b1;   // MOVE_BIT
                        status_reg[11:10] <= m2d_variant;
                        state             <= StM2dCopy;
                    end
                end

                // 2D byte loop: one byte per cycle, mirroring StMove with the
                // row/column cursor and the all/nonzero/zero write filter.
                StM2dCopy: begin
                    if ((m2d_rows == 32'h0) && (m2d_row_pad == 5'd0)) begin
                        if (m2d_resume) begin
                            // resumed: remaining bytes already written; no
                            // record of its own (fetch_addr set by StSnpRstN)
                            m2d_resume    <= 1'b0;
                            status_reg[9] <= 1'b0;
                            status_reg[3] <= 1'b0;
                            oreg_tmp_src = OregSrcClear;
                            insn_first    <= 1'b1;
                            state         <= StFetch;
                        end else begin
                            state <= StM2dDone;
                        end
                    end else if (pump_required) begin
                        if (pump_yield) pump_credit_r <= 1'b1;
                        else if (pump_budget_left) eng_step_o <= 1'b1;
                    end else if (hi_move_wake) begin
                        // high-priority wake at a copy checkpoint: commit the
                        // partial copy, keep MoveBits set and preempt.
                        status_reg[9] <= 1'b1;
                        status_reg[3] <= 1'b1;
                        retire_valid_r <= !m2d_resume;
                        trace_pc_o  <= (ENABLE_OBSERVATION != 0) ? (insn_pc) : 32'd0;
                        retire_metadata(4'hF, exe_op);
                        trace_a_o   <= (ENABLE_OBSERVATION != 0) ? (areg) : 32'd0; trace_b_o <= (ENABLE_OBSERVATION != 0) ? (breg) : 32'd0; trace_c_o <= (ENABLE_OBSERVATION != 0) ? (creg) : 32'd0;
                        trace_wptr_o<= (ENABLE_OBSERVATION != 0) ? (wptr) : 32'd0;
                        // The instruction is committed once here. Fetch/decode
                        // selects timer, link, then event via shared paths.
                        oreg_tmp_src = OregSrcClear;
                        insn_first <= 1'b1;
                        if (m2d_resume) begin
                            state <= StFetch;
                        end else begin
                            ibyte <= ibyte + 2'd1;
                            if (ibyte == 2'd3) begin
                                fetch_addr_wb_source = FetchSrcNextWord;
                                fetch_ibyte <= 2'd0;
                                state <= StFetch;
                            end else state <= StDecode;
                        end
                    end else if (m2d_row_pad != 5'd0) begin
                        m2d_row_pad <= m2d_row_pad - 5'd1;
                    end else if (m2d_word_ok) begin
                        m2d_word_active <= 1'b1;
                        state <= StMoveRd;
                    end else begin
                        if ((m2d_variant == 2'd0) ||
                            ((m2d_variant == 2'd1) && (m2d_byte != 8'h0)) ||
                            ((m2d_variant == 2'd2) && (m2d_byte == 8'h0))) begin
                            ram_wr_o    <= 1'b1;
                            wr_valid_o  <= (ENABLE_OBSERVATION != 0) ? (1'b1) : 1'd0;
                            wb_ram_waddr_o_src = WriteAddrSrcMove2dWord;
                            wr_addr_o   <= (ENABLE_OBSERVATION != 0) ? (m2d_dst & 32'hFFFFFFFC) : 32'd0;
                            wb_ram_wdata_o_src = WriteDataSrcMove2dByte;
                            wr_data_o   <= (ENABLE_OBSERVATION != 0) ? ({24'h0, m2d_byte} << (8 * m2d_dst[1:0])) : 32'd0;
                            wr_be_r     <= 4'h1 << m2d_dst[1:0];
                        end
                        m2d_src_tmp_src = Move2dSourceSrcByteStep;
                        m2d_dst_tmp_src = Move2dDestSrcByteStep;
                        m2d_col_tmp_src = Move2dColumnSrcByteStep;
                        if ((m2d_col + 32'd1) == m2d_width) begin
                            // last column of the row: add stride - width
                            m2d_src_tmp_src = Move2dSourceSrcNextRow;
                            m2d_dst_tmp_src = Move2dDestSrcNextRow;
                            m2d_col_tmp_src = Move2dColumnSrcZero;
                            m2d_rows_tmp_src = Move2dRowsSrcRowStep;
                            m2d_row_word_ok_r <= m2d_row_word_ok_at_boundary;
                        end
                    end
                end

                // Completion / no-op commit: A/B/C unchanged, Move bits clear.
                StM2dDone: begin
                    status_reg[9] <= 1'b0;
                    status_reg[3] <= 1'b0;
                    oreg_tmp_src = OregSrcClear;
                    insn_first  <= 1'b1;
                    retire_valid_r <= 1'b1;
                    trace_pc_o  <= (ENABLE_OBSERVATION != 0) ? (insn_pc) : 32'd0;
                    retire_metadata(4'hF, exe_op);
                    trace_a_o   <= (ENABLE_OBSERVATION != 0) ? (areg) : 32'd0; trace_b_o <= (ENABLE_OBSERVATION != 0) ? (breg) : 32'd0; trace_c_o <= (ENABLE_OBSERVATION != 0) ? (creg) : 32'd0;
                    trace_wptr_o<= (ENABLE_OBSERVATION != 0) ? (wptr) : 32'd0;
                    ibyte <= ibyte + 2'd1;
                    if (ibyte == 2'd3) begin
                        fetch_addr_wb_source = FetchSrcNextWord;
                        fetch_ibyte <= 2'd0;
                        state       <= StFetch;
                    end else begin
                        state <= StDecode;
                    end
                end

                // Resume after preemption: re-read only the two strides from
                // the workspace (width is re-derived from Areg; the cursor was
                // restored by StSnpRstN), then continue the copy loop.
                StM2dRes0: begin
                    m2d_dstr <= body_rdata;
                    wb_rd_addr_src = ReadAddrSrcMove2dDestStride;
                    state    <= StM2dRes1;
                end

                StM2dRes1: begin
                    m2d_row_word_ok_r <= m2d_row_word_ok_at_boundary;
                    m2d_sstr  <= body_rdata;
                    m2d_width <= areg;
                    // The high-priority handler may also execute MOVE2D.
                    // Restore its filter from the saved architectural status,
                    // rather than retaining the handler's private decode latch.
                    m2d_variant <= status_reg[11:10];
                    state     <= StM2dCopy;
                end

                // ------------------------------------------------------
                // Timeslicing (github:pahihu/t4 D_check, p.c ~4737). A
                // low-priority process that has run two slice periods is
                // requeued at its next `j` or loop-continue `lend`. The three
                // states preserve the microcode write order: Iptr.s, the
                // enqueue link word, then the commit trace pulse.
                StTsIptr: begin
                    ram_wr_o    <= 1'b1;  wr_valid_o <= (ENABLE_OBSERVATION != 0) ? (1'b1) : 1'd0;
                    wb_ram_waddr_o_src = WriteAddrSrcIptrSlot;   // Iptr.s slot
                    wr_addr_o   <= (ENABLE_OBSERVATION != 0) ? (wptr - 32'd4) : 32'd0;
                    wb_ram_wdata_o_src = WriteDataSrcSliceIptr;
                    wr_data_o   <= (ENABLE_OBSERVATION != 0) ? (ts_lend ? lend_target : tgt_now) : 32'd0;
                    ts_pc   <= insn_first ? pc_now : insn_pc;
                    ts_fn   <= exe_fn;
                    ts_op   <= exe_op;
                    ts_a    <= areg; ts_b <= breg; ts_c <= creg;
                    ts_wptr <= wptr;
                    slice_count_r <= 2'd0;
                    state <= StTsEnq;
                end

                // Append Wptr at the back of the low queue, exactly like the
                // runp path (a write through the old back's Link.s only when
                // the queue is non-empty).
                StTsEnq: begin
                    if (fptr1 != NOT_PROCESS) begin
                        ram_wr_o    <= 1'b1;  wr_valid_o <= (ENABLE_OBSERVATION != 0) ? (1'b1) : 1'd0;
                        wb_ram_waddr_o_src = WriteAddrSrcLowBackLink;
                        wr_addr_o   <= (ENABLE_OBSERVATION != 0) ? (bptr1 - 32'd8) : 32'd0;
                        wb_ram_wdata_o_src = WriteDataSrcWorkspace;
                        wr_data_o   <= (ENABLE_OBSERVATION != 0) ? (wptr & 32'hFFFFFFFE) : 32'd0;
                    end
                    fptr1_ptr_src = LowFrontSrcEnqueueWptr;
                    bptr1_ptr_src = LowBackSrcWorkspace;
                    state <= StTsCommit;
                end

                // Commit the record (its writes were pulsed in the previous
                // states) and request the scheduler switch. Only Iptr.s was
                // saved, matching the microcode's TimeSlice path.
                StTsCommit: begin
                    status_reg[1] <= 1'b1;         // GotoSNP
                    retire_valid_r <= 1'b1;
                    trace_pc_o  <= (ENABLE_OBSERVATION != 0) ? (ts_pc) : 32'd0;
                    retire_metadata(ts_fn, ts_op);
                    trace_a_o   <= (ENABLE_OBSERVATION != 0) ? (ts_a) : 32'd0; trace_b_o <= (ENABLE_OBSERVATION != 0) ? (ts_b) : 32'd0; trace_c_o <= (ENABLE_OBSERVATION != 0) ? (ts_c) : 32'd0;
                    trace_wptr_o<= (ENABLE_OBSERVATION != 0) ? (ts_wptr) : 32'd0;
                    state <= StSnp;
                end

                // ------------------------------------------------------
                // channels (Phase 4a): t414b.occ Input/Output. The channel
                // word arrived in StChanW; a rendezvous copy reuses the
                // move byte-loop registers; Run(peer) dispatch mirrors
                // StFireH/StFireQ with the peer's descriptor.
                StChanW: begin
                    if (body_rdata == NOT_PROCESS) begin
                        // Empty-channel IO only parks. A previous output to
                        // a waiting ALT may have requested Run(peer); that
                        // wake must not leak into this unrelated instruction.
                        ch_run_after <= 1'b0;
                        ch_cnt <= 2'd0;
                        state  <= StPark;       // SaveRegsPendingSoftIO
                    end else begin
                        ch_desc_tmp_src = ChannelSrcReadData;
                        wb_rd_addr_src = ReadAddrSrcPeerState;
                        state   <= StIo2;       // peer Pointer.s next
                    end
                end

                StIo2: begin
                    mv_resume <= 1'b0;
                    if (ch_isout) begin
                        if (body_rdata == ENABLING_P) begin
                            // ALT-enabling inputter: mark Ready, park self
                            ram_wr_o    <= 1'b1;  wr_valid_o <= (ENABLE_OBSERVATION != 0) ? (1'b1) : 1'd0;
                            wb_ram_waddr_o_src = WriteAddrSrcChannelState;
                            wr_addr_o   <= (ENABLE_OBSERVATION != 0) ? ((ch_desc & 32'hFFFFFFFE) - 32'd12) : 32'd0;
                            wb_ram_wdata_o_src = WriteDataSrcReady;
                            wr_data_o   <= (ENABLE_OBSERVATION != 0) ? (READY_P) : 32'd0;
                            ch_run_after<= 1'b0;
                            ch_cnt      <= 2'd0;
                            state       <= StPark;
                        end else if (body_rdata == WAITING_P) begin
                            // descheduled ALT: mark Ready, park self, wake
                            ram_wr_o    <= 1'b1;  wr_valid_o <= (ENABLE_OBSERVATION != 0) ? (1'b1) : 1'd0;
                            wb_ram_waddr_o_src = WriteAddrSrcChannelState;
                            wr_addr_o   <= (ENABLE_OBSERVATION != 0) ? ((ch_desc & 32'hFFFFFFFE) - 32'd12) : 32'd0;
                            wb_ram_wdata_o_src = WriteDataSrcReady;
                            wr_data_o   <= (ENABLE_OBSERVATION != 0) ? (READY_P) : 32'd0;
                            ch_run_after<= 1'b1;
                            ch_cnt      <= 2'd0;
                            state       <= StPark;
                        end else if (body_rdata == READY_P) begin
                            // guard already claimed: park self only
                            ch_run_after<= 1'b0;
                            ch_cnt      <= 2'd0;
                            state       <= StPark;
                        end else begin
                            // plain inputter parked: clear word, copy
                            ram_wr_o    <= 1'b1;  wr_valid_o <= (ENABLE_OBSERVATION != 0) ? (1'b1) : 1'd0;
                            wb_ram_waddr_o_src = WriteAddrSrcBreg;
                            wr_addr_o   <= (ENABLE_OBSERVATION != 0) ? (breg) : 32'd0;
                            wb_ram_wdata_o_src = WriteDataSrcNotProcess;
                            wr_data_o   <= (ENABLE_OBSERVATION != 0) ? (NOT_PROCESS) : 32'd0;
                            mv_dst_ptr_src = MoveDestSrcReadData;      // dest = waiter ptr
                            mv_src_ptr_src = MoveSourceSrcCreg;
                            mv_len_tmp_src = MoveLengthSrcAreg;
                            breg_wb_source = BSrcReadData;      // B := dest
                            ereg_r_tmp_src = ESrcChannel;
                            status_reg[2] <= 1'b1;
                            status_reg[3] <= (areg != 32'h0);
                            ereg_r_tmp_src = ESrcChannel;
                        status_reg[2] <= 1'b1;
                        status_reg[3] <= (areg != 32'h0);
                        state       <= (areg == 32'h0) ? StChRun : StChCopy;
                        end
                    end else begin
                        // input second arrival: clear word, copy to A-reg buf
                        ram_wr_o    <= 1'b1;  wr_valid_o <= (ENABLE_OBSERVATION != 0) ? (1'b1) : 1'd0;
                        wb_ram_waddr_o_src = WriteAddrSrcBreg;
                        wr_addr_o   <= (ENABLE_OBSERVATION != 0) ? (breg) : 32'd0;
                        wb_ram_wdata_o_src = WriteDataSrcNotProcess;
                        wr_data_o   <= (ENABLE_OBSERVATION != 0) ? (NOT_PROCESS) : 32'd0;
                        mv_src_ptr_src = MoveSourceSrcReadData;          // src = peer ptr
                        mv_dst_ptr_src = MoveDestSrcCreg;
                        mv_len_tmp_src = MoveLengthSrcAreg;
                        breg_wb_source = BSrcCreg;                 // B := old C
                        creg_wb_source = CSrcReadData;          // C := source
                        ereg_r_tmp_src = ESrcChannel;
                        status_reg[2] <= 1'b1;
                        status_reg[3] <= (areg != 32'h0);
                        state       <= (areg == 32'h0) ? StChRun : StChCopy;
                    end
                end

                StPark: begin
                    // SaveRegsPendingSoftIO: channel word, Iptr.s, Pointer.s
                    ram_wr_o    <= 1'b1;  wr_valid_o <= (ENABLE_OBSERVATION != 0) ? (1'b1) : 1'd0;
                    case (ch_cnt)
                        2'd0: begin
                            wb_ram_waddr_o_src = WriteAddrSrcBreg;
                            wr_addr_o   <= (ENABLE_OBSERVATION != 0) ? (breg) : 32'd0;
                            wb_ram_wdata_o_src = WriteDataSrcDescriptor;
                            wr_data_o   <= (ENABLE_OBSERVATION != 0) ? (wdesc) : 32'd0;
                        end
                        2'd1: begin
                            wb_ram_waddr_o_src = WriteAddrSrcIptrSlot;
                            wr_addr_o   <= (ENABLE_OBSERVATION != 0) ? (wptr - 32'd4) : 32'd0;
                            wb_ram_wdata_o_src = WriteDataSrcSuccessor;
                            wr_data_o   <= (ENABLE_OBSERVATION != 0) ? (exe_next) : 32'd0;
                        end
                        default: begin
                            wb_ram_waddr_o_src = WriteAddrSrcStateSlot;
                            wr_addr_o   <= (ENABLE_OBSERVATION != 0) ? (wptr - 32'd12) : 32'd0;
                            wb_ram_wdata_o_src = WriteDataSrcCreg;
                            wr_data_o   <= (ENABLE_OBSERVATION != 0) ? (creg) : 32'd0;
                        end
                    endcase
                    if (ch_cnt == 2'd2) begin
                        status_reg[1] <= 1'b1;           // GotoSNP
                        if (ch_run_after) begin
                            state <= StChRun;
                        end else begin
                            oreg_tmp_src = OregSrcClear;
                            insn_first <= 1'b1;
                            retire_valid_r <= 1'b1;
                            trace_pc_o  <= (ENABLE_OBSERVATION != 0) ? (insn_pc) : 32'd0;
                            retire_metadata(4'hF, exe_op);
                            trace_a_o   <= (ENABLE_OBSERVATION != 0) ? (areg) : 32'd0; trace_b_o <= (ENABLE_OBSERVATION != 0) ? (breg) : 32'd0;
                            trace_c_o   <= (ENABLE_OBSERVATION != 0) ? (creg) : 32'd0; trace_wptr_o <= (ENABLE_OBSERVATION != 0) ? (wptr) : 32'd0;
                            ibyte <= ibyte + 2'd1;
                            if (ibyte == 2'd3) begin
                                fetch_addr_wb_source = FetchSrcNextWord;
                                fetch_ibyte <= 2'd0;
                                state       <= StFetch;
                            end else begin
                                state <= StDecode;
                            end
                        end
                    end else begin
                        ch_cnt <= ch_cnt + 2'd1;
                    end
                end

                StChCopy: begin
                    if (mv_len == 32'h0) begin
                        state <= StChRun;                // copy done: Run(peer)
                    end else if (pump_required) begin
                        if (pump_yield) pump_credit_r <= 1'b1;
                        else if (pump_budget_left) eng_step_o <= 1'b1;
                    end else if (hi_move_wake) begin
                        // high-priority wake at a copy checkpoint: commit the
                        // partial copy, mark MoveBit and preempt.
                        status_reg[3] <= 1'b1;
                        retire_valid_r <= !mv_resume;
                        trace_pc_o  <= (ENABLE_OBSERVATION != 0) ? (insn_pc) : 32'd0;
                        retire_metadata(4'hF, exe_op);
                        trace_a_o   <= (ENABLE_OBSERVATION != 0) ? (areg) : 32'd0; trace_b_o <= (ENABLE_OBSERVATION != 0) ? (breg) : 32'd0; trace_c_o <= (ENABLE_OBSERVATION != 0) ? (creg) : 32'd0;
                        trace_wptr_o<= (ENABLE_OBSERVATION != 0) ? (wptr) : 32'd0;
                        // The instruction is committed once here. Fetch/decode
                        // selects timer, link, then event via shared paths.
                        oreg_tmp_src = OregSrcClear;
                        insn_first <= 1'b1;
                        if (mv_resume) begin
                            state <= StFetch;
                        end else begin
                            ibyte <= ibyte + 2'd1;
                            if (ibyte == 2'd3) begin
                                fetch_addr_wb_source = FetchSrcNextWord;
                                fetch_ibyte <= 2'd0;
                                state <= StFetch;
                            end else state <= StDecode;
                        end
                    end else begin
                        // body_rdata holds mem[mv_src & ~3] (see raddr mux)
                        ram_wr_o    <= 1'b1;
                        wr_valid_o  <= (ENABLE_OBSERVATION != 0) ? (1'b1) : 1'd0;
                        wb_ram_waddr_o_src = WriteAddrSrcMoveWord;
                        wr_addr_o   <= (ENABLE_OBSERVATION != 0) ? (mv_dst & 32'hFFFFFFFC) : 32'd0;
                        wb_ram_wdata_o_src = WriteDataSrcMoveByte;
                        wr_data_o   <= (ENABLE_OBSERVATION != 0) ? ({24'h0, mv_byte} << (8 * mv_dst[1:0])) : 32'd0;
                        wr_be_r   <= 4'h1 << mv_dst[1:0];
                        mv_src_ptr_src = MoveSourceSrcByteStep;
                        mv_dst_ptr_src = MoveDestSrcByteStep;
                        mv_len_tmp_src = MoveLengthSrcByteStep;
                    end
                end

                StChRun: begin
                    status_reg[3] <= 1'b0;
                    status_reg[2] <= 1'b0;
                    if ((wdesc[0] == 1'b0) ||
                        ((ch_desc[0] == 1'b1) && (wptr != NOT_PROCESS))) begin
                        // machine high, or machine low + low-pri peer while
                        // running: enqueue at the peer's level, commit here
                        if (ch_desc[0] == 1'b0) begin
                            if (fptr0 != NOT_PROCESS) begin
                                ram_wr_o    <= 1'b1;  wr_valid_o <= (ENABLE_OBSERVATION != 0) ? (1'b1) : 1'd0;
                                wb_ram_waddr_o_src = WriteAddrSrcHighBackLink;
                                wr_addr_o   <= (ENABLE_OBSERVATION != 0) ? (bptr0 - 32'd8) : 32'd0;
                                wb_ram_wdata_o_src = WriteDataSrcChannelWorkspace;
                                wr_data_o   <= (ENABLE_OBSERVATION != 0) ? (ch_desc & 32'hFFFFFFFE) : 32'd0;
                            end
                            fptr0_ptr_src = HighFrontSrcEnqueueChannel;
                            bptr0_ptr_src = HighBackSrcChannelWorkspace;
                        end else begin
                            if (fptr1 != NOT_PROCESS) begin
                                ram_wr_o    <= 1'b1;  wr_valid_o <= (ENABLE_OBSERVATION != 0) ? (1'b1) : 1'd0;
                                wb_ram_waddr_o_src = WriteAddrSrcLowBackLink;
                                wr_addr_o   <= (ENABLE_OBSERVATION != 0) ? (bptr1 - 32'd8) : 32'd0;
                                wb_ram_wdata_o_src = WriteDataSrcChannelWorkspace;
                                wr_data_o   <= (ENABLE_OBSERVATION != 0) ? (ch_desc & 32'hFFFFFFFE) : 32'd0;
                            end
                            fptr1_ptr_src = LowFrontSrcEnqueueChannel;
                            bptr1_ptr_src = LowBackSrcChannelWorkspace;
                        end
                        oreg_tmp_src = OregSrcClear;
                        insn_first <= 1'b1;
                        retire_valid_r <= 1'b1;
                        trace_pc_o  <= (ENABLE_OBSERVATION != 0) ? (insn_pc) : 32'd0;
                        retire_metadata(4'hF, exe_op);
                        trace_a_o   <= (ENABLE_OBSERVATION != 0) ? (areg) : 32'd0; trace_b_o <= (ENABLE_OBSERVATION != 0) ? (breg) : 32'd0;
                        trace_c_o   <= (ENABLE_OBSERVATION != 0) ? (creg) : 32'd0; trace_wptr_o <= (ENABLE_OBSERVATION != 0) ? (wptr) : 32'd0;
                        ibyte <= ibyte + 2'd1;
                        if (ibyte == 2'd3) begin
                            fetch_addr_wb_source = FetchSrcNextWord;
                            fetch_ibyte <= 2'd0;
                            state       <= StFetch;
                        end else begin
                            state <= StDecode;
                        end
                    end else if (ch_desc[0] == 1'b0) begin
                        // machine low, high-pri peer: preempt inline
                        save_desc    <= ch_desc;
                        save_fire    <= 1'b0;
                        act_from_op  <= 1'b1;
                        save_cnt     <= 4'd0;
                        state        <= StSaveW;
                    end else begin
                        // machine low, low-pri peer, machine idle: activate
                        wdesc_ptr_src = WdescSrcChannel;
                        wb_rd_addr_src = ReadAddrSrcChannelIptr;
                        act_from_op <= 1'b1;
                        state       <= StActR;
                    end
                end

                StEnbc2: begin
                    // word in hand: empty -> claim; own -> skip; parked
                    // communicator -> guard ready
                    if (body_rdata == NOT_PROCESS) begin
                        ram_wr_o    <= 1'b1;  wr_valid_o <= (ENABLE_OBSERVATION != 0) ? (1'b1) : 1'd0;
                        wb_ram_waddr_o_src = WriteAddrSrcBreg;
                        wr_addr_o   <= (ENABLE_OBSERVATION != 0) ? (breg) : 32'd0;
                        wb_ram_wdata_o_src = WriteDataSrcDescriptor;
                        wr_data_o   <= (ENABLE_OBSERVATION != 0) ? (wdesc) : 32'd0;
                    end else if (body_rdata != wdesc) begin
                        ram_wr_o    <= 1'b1;  wr_valid_o <= (ENABLE_OBSERVATION != 0) ? (1'b1) : 1'd0;
                        wb_ram_waddr_o_src = WriteAddrSrcStateSlot;    // State.s
                        wr_addr_o   <= (ENABLE_OBSERVATION != 0) ? (wptr - 32'd12) : 32'd0;
                        wb_ram_wdata_o_src = WriteDataSrcReady;
                        wr_data_o   <= (ENABLE_OBSERVATION != 0) ? (READY_P) : 32'd0;
                    end
                    breg_wb_source = BSrcCreg;                        // B := C
                    oreg_tmp_src = OregSrcClear;
                    insn_first <= 1'b1;
                    retire_valid_r <= 1'b1;
                    trace_pc_o  <= (ENABLE_OBSERVATION != 0) ? (insn_pc) : 32'd0;
                    retire_metadata(4'hF, exe_op);
                    trace_a_o   <= (ENABLE_OBSERVATION != 0) ? (areg) : 32'd0; trace_b_o <= (ENABLE_OBSERVATION != 0) ? (creg) : 32'd0;
                    trace_c_o   <= (ENABLE_OBSERVATION != 0) ? (creg) : 32'd0; trace_wptr_o <= (ENABLE_OBSERVATION != 0) ? (wptr) : 32'd0;
                    ibyte <= ibyte + 2'd1;
                    if (ibyte == 2'd3) begin
                        fetch_addr_wb_source = FetchSrcNextWord;
                        fetch_ibyte <= 2'd0;
                        state       <= StFetch;
                    end else begin
                        state <= StDecode;
                    end
                end

                StDisc2: begin
                    // word in hand: B := word, then empty/own/communicator
                    if (body_rdata == NOT_PROCESS) begin
                        breg_wb_source = BSrcReadData;
                        a_wb_source = ASrcZero;
                        oreg_tmp_src = OregSrcClear;
                        insn_first <= 1'b1;
                        retire_valid_r <= 1'b1;
                        trace_pc_o  <= (ENABLE_OBSERVATION != 0) ? (insn_pc) : 32'd0;
                        retire_metadata(4'hF, exe_op);
                        trace_a_o   <= 32'h0; trace_b_o <= (ENABLE_OBSERVATION != 0) ? (body_rdata) : 32'd0;
                        trace_c_o   <= (ENABLE_OBSERVATION != 0) ? (creg) : 32'd0; trace_wptr_o <= (ENABLE_OBSERVATION != 0) ? (wptr) : 32'd0;
                        ibyte <= ibyte + 2'd1;
                        if (ibyte == 2'd3) begin
                            fetch_addr_wb_source = FetchSrcNextWord;
                            fetch_ibyte <= 2'd0;
                            state       <= StFetch;
                        end else begin
                            state <= StDecode;
                        end
                    end else if (body_rdata == wdesc) begin
                        // nobody came: clear the word, A := FALSE
                        ram_wr_o    <= 1'b1;  wr_valid_o <= (ENABLE_OBSERVATION != 0) ? (1'b1) : 1'd0;
                        wb_ram_waddr_o_src = WriteAddrSrcCreg;
                        wr_addr_o   <= (ENABLE_OBSERVATION != 0) ? (creg) : 32'd0;
                        wb_ram_wdata_o_src = WriteDataSrcNotProcess;
                        wr_data_o   <= (ENABLE_OBSERVATION != 0) ? (NOT_PROCESS) : 32'd0;
                        breg_wb_source = BSrcReadData;
                        a_wb_source = ASrcZero;
                        oreg_tmp_src = OregSrcClear;
                        insn_first <= 1'b1;
                        retire_valid_r <= 1'b1;
                        trace_pc_o  <= (ENABLE_OBSERVATION != 0) ? (insn_pc) : 32'd0;
                        retire_metadata(4'hF, exe_op);
                        trace_a_o   <= 32'h0; trace_b_o <= (ENABLE_OBSERVATION != 0) ? (body_rdata) : 32'd0;
                        trace_c_o   <= (ENABLE_OBSERVATION != 0) ? (creg) : 32'd0; trace_wptr_o <= (ENABLE_OBSERVATION != 0) ? (wptr) : 32'd0;
                        ibyte <= ibyte + 2'd1;
                        if (ibyte == 2'd3) begin
                            fetch_addr_wb_source = FetchSrcNextWord;
                            fetch_ibyte <= 2'd0;
                            state       <= StFetch;
                        end else begin
                            state <= StDecode;
                        end
                    end else begin
                        // communicator parked: guard fired; claim selection
                        breg_wb_source = BSrcReadData;
                        wb_rd_addr_src = ReadAddrSrcWptr;                 // W[0] next
                        state   <= StDisc3;
                    end
                end

                StDisc3: begin
                    // IsThisSelectedProcess: W[0] == NoneSelected -> claim
                    if (body_rdata == NONE_SELECTED) begin
                        ram_wr_o    <= 1'b1;  wr_valid_o <= (ENABLE_OBSERVATION != 0) ? (1'b1) : 1'd0;
                        wb_ram_waddr_o_src = WriteAddrSrcWptr;
                        wr_addr_o   <= (ENABLE_OBSERVATION != 0) ? (wptr) : 32'd0;
                        wb_ram_wdata_o_src = WriteDataSrcAreg;
                        wr_data_o   <= (ENABLE_OBSERVATION != 0) ? (areg) : 32'd0;
                        a_wb_source = ASrcOne;
                    end else begin
                        a_wb_source = ASrcZero;
                    end
                    oreg_tmp_src = OregSrcClear;
                    insn_first <= 1'b1;
                    retire_valid_r <= 1'b1;
                    trace_pc_o  <= (ENABLE_OBSERVATION != 0) ? (insn_pc) : 32'd0;
                    retire_metadata(4'hF, exe_op);
                    trace_a_o   <= (ENABLE_OBSERVATION != 0) ? ((body_rdata == NONE_SELECTED) ? 32'h1 : 32'h0) : 32'd0;
                    trace_b_o   <= (ENABLE_OBSERVATION != 0) ? (breg) : 32'd0; trace_c_o <= (ENABLE_OBSERVATION != 0) ? (creg) : 32'd0;
                    trace_wptr_o<= (ENABLE_OBSERVATION != 0) ? (wptr) : 32'd0;
                    ibyte <= ibyte + 2'd1;
                    if (ibyte == 2'd3) begin
                        fetch_addr_wb_source = FetchSrcNextWord;
                        fetch_ibyte <= 2'd0;
                        state       <= StFetch;
                    end else begin
                        state <= StDecode;
                    end
                end

                StRst2: begin
                    // resetch: clear the word, A := old word
                    ram_wr_o    <= 1'b1;  wr_valid_o <= (ENABLE_OBSERVATION != 0) ? (1'b1) : 1'd0;
                    wb_ram_waddr_o_src = WriteAddrSrcAreg;
                    wr_addr_o   <= (ENABLE_OBSERVATION != 0) ? (areg) : 32'd0;
                    wb_ram_wdata_o_src = WriteDataSrcNotProcess;
                    wr_data_o   <= (ENABLE_OBSERVATION != 0) ? (NOT_PROCESS) : 32'd0;
                    a_wb_source = ASrcReadData;
                    oreg_tmp_src = OregSrcClear;
                    insn_first <= 1'b1;
                    retire_valid_r <= 1'b1;
                    trace_pc_o  <= (ENABLE_OBSERVATION != 0) ? (insn_pc) : 32'd0;
                    retire_metadata(4'hF, exe_op);
                    trace_a_o   <= (ENABLE_OBSERVATION != 0) ? (body_rdata) : 32'd0; trace_b_o <= (ENABLE_OBSERVATION != 0) ? (breg) : 32'd0;
                    trace_c_o   <= (ENABLE_OBSERVATION != 0) ? (creg) : 32'd0; trace_wptr_o <= (ENABLE_OBSERVATION != 0) ? (wptr) : 32'd0;
                    ibyte <= ibyte + 2'd1;
                    if (ibyte == 2'd3) begin
                        fetch_addr_wb_source = FetchSrcNextWord;
                        fetch_ibyte <= 2'd0;
                        state       <= StFetch;
                    end else begin
                        state <= StDecode;
                    end
                end

                // ------------------------------------------------------
                // hard channels / link engine (Phase 4b). The transport is
                // a second RAM master; only the CPU writes below appear in
                // the commit trace. See rtl/t425/links/link_engine.v.

                // hard park (HardChannelInputOutputAction, t414b.occ 986):
                // channel word := Wdesc, then Iptr.s := next and a PerformIO
                // token {priority, ptr=C, cnt=A}; no Pointer.s write.
                StHardA: begin
                    ram_wr_o    <= 1'b1;  wr_valid_o <= (ENABLE_OBSERVATION != 0) ? (1'b1) : 1'd0;
                    wb_ram_waddr_o_src = WriteAddrSrcHardChannel;
                    wr_addr_o   <= (ENABLE_OBSERVATION != 0) ? (hard_chan_addr) : 32'd0;
                    wb_ram_wdata_o_src = WriteDataSrcDescriptor;
                    wr_data_o   <= (ENABLE_OBSERVATION != 0) ? (wdesc) : 32'd0;
                    state       <= StHardB;
                end

                StHardB: begin
                    ram_wr_o    <= 1'b1;  wr_valid_o <= (ENABLE_OBSERVATION != 0) ? (1'b1) : 1'd0;
                    wb_ram_waddr_o_src = WriteAddrSrcIptrSlot;
                    wr_addr_o   <= (ENABLE_OBSERVATION != 0) ? (wptr - 32'd4) : 32'd0;
                    wb_ram_wdata_o_src = WriteDataSrcSuccessor;
                    wr_data_o   <= (ENABLE_OBSERVATION != 0) ? (exe_next) : 32'd0;
                    status_reg[1]   <= 1'b1;            // GotoSNP
                    oreg_tmp_src = OregSrcClear;
                    insn_first <= 1'b1;
                    retire_valid_r <= 1'b1;
                    trace_pc_o  <= (ENABLE_OBSERVATION != 0) ? (insn_pc) : 32'd0;
                    retire_metadata(4'hF, exe_op);
                    trace_a_o   <= (ENABLE_OBSERVATION != 0) ? (areg) : 32'd0; trace_b_o <= (ENABLE_OBSERVATION != 0) ? (breg) : 32'd0;
                    trace_c_o   <= (ENABLE_OBSERVATION != 0) ? (creg) : 32'd0; trace_wptr_o <= (ENABLE_OBSERVATION != 0) ? (wptr) : 32'd0;
                    // Phase 7c: an event park raises EventWaiting and
                    // remembers the process priority for the wake slot.
                    if (hard_is_event) begin
                        event_waiting_r <= 1'b1;
                        event_pri_r     <= pri;
                    end
                    ibyte <= ibyte + 2'd1;
                    if (ibyte == 2'd3) begin
                        fetch_addr_wb_source = FetchSrcNextWord;
                        fetch_ibyte <= 2'd0;
                        state       <= StFetch;
                    end else begin
                        state <= StDecode;
                    end
                end

                // hard enbc (t414b.occ 1617-1629): StatusEnquiry; ReadyRequest
                // marks State.s := Ready.p, otherwise Enable + claim the word.
                StEnbcH0: begin
                    state           <= StEnbcH1;
                end

                StEnbcH1: begin
                    if (hard_is_event) begin
                        event_pri_r <= pri;
                        event_enabled_r <= !event_ready;
                        event_notified_r <= 1'b0;
                    end
                    if (hard_is_event ? event_ready : (eng_cmd_reply_i == ENG_EVT_READY)) begin
                        ram_wr_o    <= 1'b1;  wr_valid_o <= (ENABLE_OBSERVATION != 0) ? (1'b1) : 1'd0;
                        wb_ram_waddr_o_src = WriteAddrSrcStateSlot;    // State.s
                        wr_addr_o   <= (ENABLE_OBSERVATION != 0) ? (wptr - 32'd12) : 32'd0;
                        wb_ram_wdata_o_src = WriteDataSrcReady;
                        wr_data_o   <= (ENABLE_OBSERVATION != 0) ? (READY_P) : 32'd0;
                    end else begin
                        ram_wr_o    <= 1'b1;  wr_valid_o <= (ENABLE_OBSERVATION != 0) ? (1'b1) : 1'd0;
                        wb_ram_waddr_o_src = WriteAddrSrcHardChannel;
                        wr_addr_o   <= (ENABLE_OBSERVATION != 0) ? (hard_chan_addr) : 32'd0;
                        wb_ram_wdata_o_src = WriteDataSrcDescriptor;
                        wr_data_o   <= (ENABLE_OBSERVATION != 0) ? (wdesc) : 32'd0;
                    end
                    breg_wb_source = BSrcCreg;                        // B := C
                    oreg_tmp_src = OregSrcClear;
                    insn_first <= 1'b1;
                    retire_valid_r <= 1'b1;
                    trace_pc_o  <= (ENABLE_OBSERVATION != 0) ? (insn_pc) : 32'd0;
                    retire_metadata(4'hF, exe_op);
                    trace_a_o   <= (ENABLE_OBSERVATION != 0) ? (areg) : 32'd0; trace_b_o <= (ENABLE_OBSERVATION != 0) ? (creg) : 32'd0;
                    trace_c_o   <= (ENABLE_OBSERVATION != 0) ? (creg) : 32'd0; trace_wptr_o <= (ENABLE_OBSERVATION != 0) ? (wptr) : 32'd0;
                    ibyte <= ibyte + 2'd1;
                    if (ibyte == 2'd3) begin
                        fetch_addr_wb_source = FetchSrcNextWord;
                        fetch_ibyte <= 2'd0;
                        state       <= StFetch;
                    end else begin
                        state <= StDecode;
                    end
                end

                // hard disc (t414b.occ 1654-1666): clear the word FIRST, then
                // StatusEnquiry. ReadyRequest -> IsThisSelectedProcess, else
                // A := FALSE. Breg is NOT written on the hard path.
                StDiscH0: begin
                    if (hard_is_event) begin
                        event_enabled_r <= 1'b0;
                        event_notified_r <= 1'b0;
                    end
                    ram_wr_o    <= 1'b1;  wr_valid_o <= (ENABLE_OBSERVATION != 0) ? (1'b1) : 1'd0;
                    wb_ram_waddr_o_src = WriteAddrSrcHardChannel;
                    wr_addr_o   <= (ENABLE_OBSERVATION != 0) ? (hard_chan_addr) : 32'd0;
                    wb_ram_wdata_o_src = WriteDataSrcNotProcess;
                    wr_data_o   <= (ENABLE_OBSERVATION != 0) ? (NOT_PROCESS) : 32'd0;
                    state           <= StDiscH1;
                end

                StDiscH1: begin
                    if (hard_is_event ? event_ready : (eng_cmd_reply_i == ENG_EVT_READY)) begin
                        wb_rd_addr_src = ReadAddrSrcWptr;                 // IsThisSelectedProcess
                        state   <= StDisc3;
                    end else begin
                        a_wb_source = ASrcZero;
                        oreg_tmp_src = OregSrcClear;
                        insn_first <= 1'b1;
                        retire_valid_r <= 1'b1;
                        trace_pc_o  <= (ENABLE_OBSERVATION != 0) ? (insn_pc) : 32'd0;
                        retire_metadata(4'hF, exe_op);
                        trace_a_o   <= 32'h0; trace_b_o <= (ENABLE_OBSERVATION != 0) ? (breg) : 32'd0;
                        trace_c_o   <= (ENABLE_OBSERVATION != 0) ? (creg) : 32'd0; trace_wptr_o <= (ENABLE_OBSERVATION != 0) ? (wptr) : 32'd0;
                        ibyte <= ibyte + 2'd1;
                        if (ibyte == 2'd3) begin
                            fetch_addr_wb_source = FetchSrcNextWord;
                            fetch_ibyte <= 2'd0;
                            state       <= StFetch;
                        end else begin
                            state <= StDecode;
                        end
                    end
                end

                // hard resetch (t414b.occ 1524-1539): read the old word,
                // clear it, ResetRequest (AckReset handshake), A := old word.
                StRstH0: begin
                    ram_wr_o    <= 1'b1;  wr_valid_o <= (ENABLE_OBSERVATION != 0) ? (1'b1) : 1'd0;
                    wb_ram_waddr_o_src = WriteAddrSrcHardChannel;
                    wr_addr_o   <= (ENABLE_OBSERVATION != 0) ? (hard_chan_addr) : 32'd0;
                    wb_ram_wdata_o_src = WriteDataSrcNotProcess;
                    wr_data_o   <= (ENABLE_OBSERVATION != 0) ? (NOT_PROCESS) : 32'd0;
                    rst_old     <= body_rdata;
                    state           <= StRstH1;
                end

                StRstH1: begin
                    a_wb_source = ASrcOldChannel;
                    oreg_tmp_src = OregSrcClear;
                    insn_first <= 1'b1;
                    retire_valid_r <= 1'b1;
                    trace_pc_o  <= (ENABLE_OBSERVATION != 0) ? (insn_pc) : 32'd0;
                    retire_metadata(4'hF, exe_op);
                    trace_a_o   <= (ENABLE_OBSERVATION != 0) ? (rst_old) : 32'd0; trace_b_o <= (ENABLE_OBSERVATION != 0) ? (breg) : 32'd0;
                    trace_c_o   <= (ENABLE_OBSERVATION != 0) ? (creg) : 32'd0; trace_wptr_o <= (ENABLE_OBSERVATION != 0) ? (wptr) : 32'd0;
                    ibyte <= ibyte + 2'd1;
                    if (ibyte == 2'd3) begin
                        fetch_addr_wb_source = FetchSrcNextWord;
                        fetch_ibyte <= 2'd0;
                        state       <= StFetch;
                    end else begin
                        state <= StDecode;
                    end
                end

                // saveh/savel (Phase 6): write FPtr[pri], BPtr[pri] to
                // mem[A] and mem[A+4], then A:=B, B:=C (t414b.occ 1933-1945).
                StSaveQ1: begin
                    ram_wr_o    <= 1'b1;  wr_valid_o <= (ENABLE_OBSERVATION != 0) ? (1'b1) : 1'd0;
                    wb_ram_waddr_o_src = WriteAddrSrcAreg;
                    wr_addr_o   <= (ENABLE_OBSERVATION != 0) ? (areg) : 32'd0;
                    wb_ram_wdata_o_src = WriteDataSrcFrontQueue;
                    wr_data_o   <= (ENABLE_OBSERVATION != 0) ? ((exe_op == SEC_SAVEH) ? fptr0 : fptr1) : 32'd0;
                    state       <= StSaveQ2;
                end

                StSaveQ2: begin
                    ram_wr_o    <= 1'b1;  wr_valid_o <= (ENABLE_OBSERVATION != 0) ? (1'b1) : 1'd0;
                    wb_ram_waddr_o_src = WriteAddrSrcAregNext;
                    wr_addr_o   <= (ENABLE_OBSERVATION != 0) ? (areg + 32'd4) : 32'd0;
                    wb_ram_wdata_o_src = WriteDataSrcBackQueue;
                    wr_data_o   <= (ENABLE_OBSERVATION != 0) ? ((exe_op == SEC_SAVEH) ? bptr0 : bptr1) : 32'd0;
                    a_wb_source = ASrcBreg; breg_wb_source = BSrcCreg;    // A := B, B := C
                    oreg_tmp_src = OregSrcClear;
                    insn_first <= 1'b1;
                    retire_valid_r <= 1'b1;
                    trace_pc_o  <= (ENABLE_OBSERVATION != 0) ? (insn_pc) : 32'd0;
                    retire_metadata(4'hF, exe_op);
                    trace_a_o   <= (ENABLE_OBSERVATION != 0) ? (breg) : 32'd0; trace_b_o <= (ENABLE_OBSERVATION != 0) ? (creg) : 32'd0;
                    trace_c_o   <= (ENABLE_OBSERVATION != 0) ? (creg) : 32'd0; trace_wptr_o <= (ENABLE_OBSERVATION != 0) ? (wptr) : 32'd0;
                    ibyte <= ibyte + 2'd1;
                    if (ibyte == 2'd3) begin
                        fetch_addr_wb_source = FetchSrcNextWord;
                        fetch_ibyte <= 2'd0;
                        state       <= StFetch;
                    end else begin
                        state <= StDecode;
                    end
                end

                // break / j0-break (Phase 6; tn61): exchange {Wptr, Iptr} with
                // the two words above MemStart for the current priority
                // (offset 0 = high, 2 = low). Read first, then write, so the
                // old context is captured before it is overwritten.
                StBreak0: begin
                    brk_w   <= body_rdata;
                    wb_rd_addr_src = ReadAddrSrcBreakIptr;
                    state   <= StBreak1;
                end

                StBreak1: begin
                    brk_i <= body_rdata;
                    state <= StBreak2;
                end

                StBreak2: begin
                    if (break_accurate && (break_pad_r != 3'd0)) begin
                        break_pad_r <= break_pad_r - 3'd1;
                    end else if (!break_accurate || control_port_ok) begin
                        ram_wr_o    <= !break_accurate;  wr_valid_o <= (ENABLE_OBSERVATION != 0) ? (1'b1) : 1'd0;
                        wb_ram_waddr_o_src = WriteAddrSrcBreakWptr;
                        wr_addr_o   <= (ENABLE_OBSERVATION != 0) ? (brk_base) : 32'd0;
                        wb_ram_wdata_o_src = WriteDataSrcWptr;
                        wr_data_o   <= (ENABLE_OBSERVATION != 0) ? (wptr) : 32'd0;
                        state       <= StBreak3;
                    end
                end

                StBreak3: begin
                    if (!break_accurate || control_port_ok) begin
                        ram_wr_o    <= !break_accurate;  wr_valid_o <= (ENABLE_OBSERVATION != 0) ? (1'b1) : 1'd0;
                        wb_ram_waddr_o_src = WriteAddrSrcBreakIptr;
                        wr_addr_o   <= (ENABLE_OBSERVATION != 0) ? (brk_base + 32'd4) : 32'd0;
                        wb_ram_wdata_o_src = WriteDataSrcSuccessor;
                        wr_data_o   <= (ENABLE_OBSERVATION != 0) ? (exe_next) : 32'd0;
                        // adopt the saved context (priority stays the current one)
                        wdesc_ptr_src = WdescSrcBreakWorkspace;
                        fetch_addr_wb_source = FetchSrcBreakIptr;
                        fetch_ibyte <= brk_i[1:0];
                        oreg_tmp_src = OregSrcClear;
                        insn_first  <= 1'b1;
                        retire_valid_r <= 1'b1;
                        trace_pc_o  <= (ENABLE_OBSERVATION != 0) ? (insn_pc) : 32'd0;
                        retire_metadata(exe_fn, exe_op);
                        trace_a_o   <= (ENABLE_OBSERVATION != 0) ? (areg) : 32'd0; trace_b_o <= (ENABLE_OBSERVATION != 0) ? (breg) : 32'd0;
                        trace_c_o   <= (ENABLE_OBSERVATION != 0) ? (creg) : 32'd0;
                        trace_wptr_o<= (ENABLE_OBSERVATION != 0) ? (brk_w & 32'hFFFFFFFE) : 32'd0;
                        state       <= StFetch;
                    end
                end

                // engine event handling (HandleChannelRequest, t414b.occ
                // 632-665). Ack first, then the channel word decides.

                // boundary pump: hold while the transport can progress
                StEngPump: begin
                    if (!eng_pump_active_i || pump_yield) begin
                        if (TRANSPORT_BOUNDED) pump_credit_r <= 1'b1;
                        state <= StDecode;
                    end else if (pump_budget_left) eng_step_o <= 1'b1;
                end

                StEngH0: begin
                    wb_rd_addr_src = ReadAddrSrcHardChannel;
                    state           <= StEngH1;
                end

                StEngH1: begin
                    if (body_rdata == NOT_PROCESS) begin
                        // after Reset: nothing to run (golden guard)
                        state <= StEngDone;
                    end else if (eng_tok == ENG_EVT_RUN) begin
                        ch_desc_tmp_src = ChannelSrcReadData;
                        ram_wr_o    <= 1'b1;  wr_valid_o <= (ENABLE_OBSERVATION != 0) ? (1'b1) : 1'd0;
                        wb_ram_waddr_o_src = WriteAddrSrcEngineChannel;
                        wr_addr_o   <= (ENABLE_OBSERVATION != 0) ? (eng_is_event ? EVENT_WORD :
                                       PORT_BASE + {27'b0, eng_hc, 2'b00}) : 32'd0;
                        wb_ram_wdata_o_src = WriteDataSrcNotProcess;
                        wr_data_o   <= (ENABLE_OBSERVATION != 0) ? (NOT_PROCESS) : 32'd0;
                        // Phase 7c: EventReq acknowledged; EventWaiting drops
                        // and the arm latch clears (edge is consumed).
                        if (eng_is_event) begin
                            event_ack_r     <= 1'b1;
                            event_waiting_r <= 1'b0;
                            event_enabled_r <= 1'b0;
                            event_arm_r     <= 1'b0;
                        end
                        state       <= StEngRun;
                    end else begin
                        if (eng_is_event) event_notified_r <= 1'b1;
                        eng_proc <= body_rdata;
                        wb_rd_addr_src = ReadAddrSrcPeerState;
                        state    <= StEngH2;
                    end
                end

                StEngH2: begin
                    // body_rdata = State.s at proc_ptr - 12
                    if (body_rdata == ENABLING_P) begin
                        ram_wr_o    <= 1'b1;  wr_valid_o <= (ENABLE_OBSERVATION != 0) ? (1'b1) : 1'd0;
                        wb_ram_waddr_o_src = WriteAddrSrcEngineState;
                        wr_addr_o   <= (ENABLE_OBSERVATION != 0) ? ((eng_proc & 32'hFFFFFFFE) - 32'd12) : 32'd0;
                        wb_ram_wdata_o_src = WriteDataSrcReady;
                        wr_data_o   <= (ENABLE_OBSERVATION != 0) ? (READY_P) : 32'd0;
                        state       <= StEngDone;
                    end else if (body_rdata == READY_P) begin
                        state <= StEngDone;
                    end else if (body_rdata == WAITING_P) begin
                        ram_wr_o    <= 1'b1;  wr_valid_o <= (ENABLE_OBSERVATION != 0) ? (1'b1) : 1'd0;
                        wb_ram_waddr_o_src = WriteAddrSrcEngineState;
                        wr_addr_o   <= (ENABLE_OBSERVATION != 0) ? ((eng_proc & 32'hFFFFFFFE) - 32'd12) : 32'd0;
                        wb_ram_wdata_o_src = WriteDataSrcReady;
                        wr_data_o   <= (ENABLE_OBSERVATION != 0) ? (READY_P) : 32'd0;
                        ch_desc_tmp_src = ChannelSrcEngineProcess;
                        state       <= StEngRun;
                    end else begin
                        state <= StEngDone;
                    end
                end

                // Run() for an engine event: same three cases as StChRun but
                // with NO trace record (the resumption is a scheduler switch).
                StEngRun: begin
                    if ((wdesc[0] == 1'b0) ||
                        ((ch_desc[0] == 1'b1) && (wptr != NOT_PROCESS))) begin
                        if (ch_desc[0] == 1'b0) begin
                            if (fptr0 != NOT_PROCESS) begin
                                ram_wr_o    <= 1'b1;  wr_valid_o <= (ENABLE_OBSERVATION != 0) ? (1'b1) : 1'd0;
                                wb_ram_waddr_o_src = WriteAddrSrcHighBackLink;
                                wr_addr_o   <= (ENABLE_OBSERVATION != 0) ? (bptr0 - 32'd8) : 32'd0;
                                wb_ram_wdata_o_src = WriteDataSrcChannelWorkspace;
                                wr_data_o   <= (ENABLE_OBSERVATION != 0) ? (ch_desc & 32'hFFFFFFFE) : 32'd0;
                            end
                            fptr0_ptr_src = HighFrontSrcEnqueueChannel;
                            bptr0_ptr_src = HighBackSrcChannelWorkspace;
                        end else begin
                            if (fptr1 != NOT_PROCESS) begin
                                ram_wr_o    <= 1'b1;  wr_valid_o <= (ENABLE_OBSERVATION != 0) ? (1'b1) : 1'd0;
                                wb_ram_waddr_o_src = WriteAddrSrcLowBackLink;
                                wr_addr_o   <= (ENABLE_OBSERVATION != 0) ? (bptr1 - 32'd8) : 32'd0;
                                wb_ram_wdata_o_src = WriteDataSrcChannelWorkspace;
                                wr_data_o   <= (ENABLE_OBSERVATION != 0) ? (ch_desc & 32'hFFFFFFFE) : 32'd0;
                            end
                            fptr1_ptr_src = LowFrontSrcEnqueueChannel;
                            bptr1_ptr_src = LowBackSrcChannelWorkspace;
                        end
                        if (mv_resume) begin
                            mv_resume <= 1'b0;
                            state <= StFetch;
                        end else state <= timer_live_r ? StTimerYield : StDecode;
                    end else if (ch_desc[0] == 1'b0) begin
                        save_desc    <= ch_desc;
                        // HandleChannelRequest runs between instructions:
                        // pc_now is the actual continuation after a taken
                        // branch, whereas exe_next is its fall-through.
                        // Mid-move wakes retain the completed instruction's
                        // successor (the saved cursor overrides resumed IO).
                        save_fire    <= ~status_reg[3];
                        act_from_op  <= 1'b0;           // non-tracing activate
                        save_cnt     <= 4'd0;
                        state        <= StSaveW;
                    end else begin
                        wdesc_ptr_src = WdescSrcChannel;
                        wb_rd_addr_src = ReadAddrSrcChannelIptr;
                        act_from_op <= 1'b0;
                        state       <= StActR;
                    end
                end

                StEngDone: begin
                    // Resume the running process: continue decoding the
                    // already-fetched word. A timer fire / engine service can
                    // land at a boundary whose next instruction starts
                    // mid-word (e.g. after a prefixed ldc), so re-entering
                    // StFetch here would re-read the word from its start and
                    // re-execute the preceding bytes.
                    state <= (wptr == NOT_PROCESS) ? StIdlePump :
                             (timer_live_r ? StTimerYield : StDecode);
                end

                // ------------------------------------------------------
                // stl/stnl write complete
                StWrite: begin
                    if ((INCLUDE_T805_FPU != 0) && (exe_fn == 4'hF) && fp_store_op(exe_op)) begin
                        if (fp_two_word_op(exe_op) && !fp_mem_second_r) begin
                            fp_mem_second_r <= 1'b1;
                            ram_wr_o <= 1'b1;
                            wr_valid_o <= (ENABLE_OBSERVATION != 0) ? (1'b1) : 1'd0;
                            wb_ram_waddr_o_src = WriteAddrSrcFpSecond;
                            wr_addr_o <= (ENABLE_OBSERVATION != 0) ? (fp_mem_addr_r + 32'd4) : 32'd0;
                            wb_ram_wdata_o_src = WriteDataSrcFpHigh;
                            wr_data_o <= (ENABLE_OBSERVATION != 0) ? (fp_fa[63:32]) : 32'd0;
                        end else fp_memory_commit(1'b0);
                    end else begin
                    oreg_tmp_src = OregSrcClear;
                    insn_first <= 1'b1;
                    retire_valid_r <= 1'b1;
                    trace_pc_o  <= (ENABLE_OBSERVATION != 0) ? (insn_pc) : 32'd0;
                    retire_metadata(exe_fn, exe_op);
                    trace_wptr_o<= (ENABLE_OBSERVATION != 0) ? (wptr) : 32'd0;
                    ibyte <= ibyte + 2'd1;
                    if (exe_fn == 4'hD) begin                  // stl: pop
                        a_wb_source = ASrcBreg; breg_wb_source = BSrcCreg;
                        trace_a_o <= (ENABLE_OBSERVATION != 0) ? (breg) : 32'd0; trace_b_o <= (ENABLE_OBSERVATION != 0) ? (creg) : 32'd0; trace_c_o <= (ENABLE_OBSERVATION != 0) ? (creg) : 32'd0;
                    end else begin                             // stnl: A := C
                        // T425C TVS2: discarded B duplicates C. T414
                        // pseudo-code leaves B; this is silicon compatibility.
                        a_wb_source = ASrcCreg; breg_wb_source = BSrcCreg;
                        trace_a_o <= (ENABLE_OBSERVATION != 0) ? (creg) : 32'd0; trace_b_o <= (ENABLE_OBSERVATION != 0) ? (creg) : 32'd0; trace_c_o <= (ENABLE_OBSERVATION != 0) ? (creg) : 32'd0;
                    end
                    if (ibyte == 2'd3) begin
                        fetch_addr_wb_source = FetchSrcNextWord;
                        fetch_ibyte <= 2'd0;
                        state       <= StFetch;
                    end else begin
                        state <= StDecode;
                    end
                    end
                end

                // ------------------------------------------------------
                // call: four pushes, then jump
                StCallw: begin
                    if (call_idx == 2'd3) begin
                        wdesc_ptr_src = WdescSrcCallWorkspace;
                        a_wb_source = ASrcSuccessor;
                        oreg_tmp_src = OregSrcClear;
                        insn_first <= 1'b1;
                        retire_valid_r <= 1'b1;
                        trace_pc_o  <= (ENABLE_OBSERVATION != 0) ? (insn_pc) : 32'd0;
                        retire_metadata(exe_fn, exe_op);
                        trace_a_o   <= (ENABLE_OBSERVATION != 0) ? (exe_next) : 32'd0;
                        trace_b_o   <= (ENABLE_OBSERVATION != 0) ? (breg) : 32'd0; trace_c_o <= (ENABLE_OBSERVATION != 0) ? (creg) : 32'd0;
                        trace_wptr_o<= (ENABLE_OBSERVATION != 0) ? (wptr - 32'd16) : 32'd0;
                        fetch_addr_wb_source = FetchSrcLatchedTarget;
                        fetch_ibyte <= tgt_latch[1:0];
                        insn_first  <= 1'b1;
                        state       <= StFetch;
                    end else begin
                        call_idx <= call_idx + 2'd1;
                        wr_valid_o <= (ENABLE_OBSERVATION != 0) ? (1'b1) : 1'd0;
                        ram_wr_o   <= 1'b1;
                        case (call_idx)
                            2'd0: begin                        // push B @ Wptr-8
                                wb_ram_waddr_o_src = WriteAddrSrcLinkSlot;   wr_addr_o <= (ENABLE_OBSERVATION != 0) ? (wptr - 32'd8) : 32'd0;
                                wb_ram_wdata_o_src = WriteDataSrcBreg;           wr_data_o <= (ENABLE_OBSERVATION != 0) ? (breg) : 32'd0;
                            end
                            2'd1: begin                        // push A @ Wptr-12
                                wb_ram_waddr_o_src = WriteAddrSrcStateSlot;  wr_addr_o <= (ENABLE_OBSERVATION != 0) ? (wptr - 32'd12) : 32'd0;
                                wb_ram_wdata_o_src = WriteDataSrcAreg;           wr_data_o <= (ENABLE_OBSERVATION != 0) ? (areg) : 32'd0;
                            end
                            default: begin                     // push ret @ Wptr-16
                                wb_ram_waddr_o_src = WriteAddrSrcTimeSlot;  wr_addr_o <= (ENABLE_OBSERVATION != 0) ? (wptr - 32'd16) : 32'd0;
                                wb_ram_wdata_o_src = WriteDataSrcSuccessor;       wr_data_o <= (ENABLE_OBSERVATION != 0) ? (exe_next) : 32'd0;
                            end
                        endcase
                    end
                end

                // CALL's four writes remain ordered and individually visible
                // on the write trace. Internal RAM accepts one store per edge;
                // the fifth edge commits. StFetch can adopt a matching native
                // prefetch or perform the ordinary refill (seven basic clocks
                // with a demand refill, as documented in table11.9).
                StCallFast: begin
                    if (control_port_ok) begin
                        if (call_idx == 2'd3) begin
                            wdesc_ptr_src = WdescSrcCallWorkspace;
                            a_wb_source = ASrcSuccessor;
                            oreg_tmp_src = OregSrcFpClear;
                            insn_first <= 1'b1;
                            retire_valid_r <= 1'b1;
                            trace_pc_o <= (ENABLE_OBSERVATION != 0) ? (insn_pc) : 32'd0;
                            retire_metadata(exe_fn, exe_op);
                            trace_a_o <= (ENABLE_OBSERVATION != 0) ? (exe_next) : 32'd0;
                            trace_b_o <= (ENABLE_OBSERVATION != 0) ? (breg) : 32'd0; trace_c_o <= (ENABLE_OBSERVATION != 0) ? (creg) : 32'd0;
                            trace_wptr_o <= (ENABLE_OBSERVATION != 0) ? (wptr - 32'd16) : 32'd0;
                            fetch_addr_wb_source = FetchSrcLatchedTarget;
                            fetch_ibyte <= tgt_latch[1:0];
                            br_pf <= (ACCURATE_INSTRUCTION_TIMING == 0) && eng_idle &&
                                ((pf_valid && (pf_addr == call_target_word)) ||
                                 (mem_busy && mem_pf && (mem_xaddr == call_target_word)));
                            state <= StFetch;
                        end else begin
                            call_idx <= call_idx + 2'd1;
                            wr_valid_o <= (ENABLE_OBSERVATION != 0) ? (1'b1) : 1'd0;
                            wr_addr_o <= (ENABLE_OBSERVATION != 0) ? (control_fast_addr) : 32'd0;
                            wr_data_o <= (ENABLE_OBSERVATION != 0) ? (control_fast_data) : 32'd0;
                        end
                    end
                end

                // ------------------------------------------------------
                // SCHEDULER (Phase 3b). GotoSNP diverts here from StFetch /
                // StDecode. Switch activity is invisible in the commit
                // trace; StartNextProcess itself performs no writes.

                // StartNextProcess decision: clear GotoSNP, then dequeue the
                // machine's own queue, or restore the interrupted low
                // -priority process (high-priority machines only).
                StSnp: begin
                    if (sched_live_r && sched_point_r &&
                        (sched_analyse_r || analyse_i)) begin
                        sched_emit_retirement(sched_retire_pending_r);
                        state <= StDecode;
                    end else begin
                        status_reg[1] <= 1'b0;          // GotoSNP serviced
                        if (wdesc[0] == 1'b0) begin
                            if (fptr0 != NOT_PROCESS) begin
                                deq_level <= 1'b0;
                                state     <= StSnpD;
                            end else begin
                                wb_rd_addr_src = ReadAddrSrcSaveBase;
                                state   <= StSnpRst;
                            end
                        end else begin
                            if (fptr1 != NOT_PROCESS) begin
                                deq_level <= 1'b1;
                                state     <= StSnpD;
                            end else begin
                                // An empty scheduler is not an Analyse/Error
                                // halt. Its live instruction successor is
                                // exe_next; do not reuse a service snapshot.
                                halt_snapshot_valid_r <= 1'b0;
                                wdesc_ptr_src = WdescSrcIdle;   // idle descriptor
                                // idle: wait for timers/transport if pending
                                sched_enter_idle((ten0_r | ten1_r | eng_busy_i |
                                          (event_waiting_r | event_enabled_r)) ?
                                         StIdlePump : StHalt);
                            end
                        end
                    end
                end

                // Dequeue: install the front descriptor, then read its Iptr.s
                // (single-element queue) or the next front link.
                StSnpD: begin
                    snp_fast_r <= snp_record_read;
                    if (snp_front == snp_back) act_fast_r <= snp_record_read;
                    if (deq_level == 1'b0) begin
                        wdesc_ptr_src = WdescSrcHighFront;                     // descriptor | 0
                        if (fptr0 == bptr0) begin
                            fptr0_ptr_src = HighFrontSrcEmpty;
                            wb_rd_addr_src = ReadAddrSrcHighFrontIptr;
                            act_from_op <= 1'b0;
                            state   <= StActR;
                        end else begin
                            wb_rd_addr_src = ReadAddrSrcHighFrontLink;       // old front Link.s
                            state   <= StSnpDeq;
                        end
                    end else begin
                        wdesc_ptr_src = WdescSrcLowFront;
                        if (fptr1 == bptr1) begin
                            fptr1_ptr_src = LowFrontSrcEmpty;
                            wb_rd_addr_src = ReadAddrSrcLowFrontIptr;
                            act_from_op <= 1'b0;
                            state   <= StActR;
                        end else begin
                            wb_rd_addr_src = ReadAddrSrcLowFrontLink;
                            state   <= StSnpDeq;
                        end
                    end
                end

                // Dequeue continued: next front link arrives; now read the
                // new process's Iptr.s (wdesc already updated).
                StSnpDeq: begin
                    snp_fast_r <= 1'b0;
                    act_fast_r <= snp_record_read;
                    if (deq_level == 1'b0) fptr0_ptr_src = HighFrontSrcReadData;
                    else                   fptr1_ptr_src = LowFrontSrcReadData;
                    wb_rd_addr_src = ReadAddrSrcIptrSlot;
                    act_from_op <= 1'b0;
                    state       <= StActR;
                end

                // Restore: the saved Wdesc decides between a real resume and
                // the nothing-saved case (empty save = queue 1 or idle).
                StSnpRst: begin
                    if (fp_job_pending_r) state <= StSnpRst;
                    else begin
                    wdesc_ptr_src = WdescSrcReadData;
                    if (body_rdata == (NOT_PROCESS | 32'h1)) begin
                        if (sched_live_r) sched_target_r <=
                            (fptr1 == NOT_PROCESS ? 6'd7 : (fptr1 == bptr1 ? 6'd14 : 6'd15)) +
                            (sched_end_r ? 6'd1 : 6'd0);
                        if (fptr1 != NOT_PROCESS) begin
                            deq_level <= 1'b1;
                            state     <= StSnpD;
                        end else begin
                            // nothing was saved: idle (wait for timers/transport
                            // if any are pending)
                            sched_enter_idle((ten0_r | ten1_r | eng_busy_i |
                                      (event_waiting_r | event_enabled_r)) ?
                                     StIdlePump : StHalt);
                        end
                    end else begin
                        save_cnt <= 4'd1;
                        wb_rd_addr_src = ReadAddrSrcSavedIptr;
                        state    <= StSnpRstN;
                    end
                    end
                end

                // Restore continued: slots 1..5 (Iptr, A, B, C, Status) plus,
                // when the restored Status has MoveBit set, slots 6..9 (Ereg
                // and the in-flight block-move cursor). A move restore resumes
                // StMove (mv_resume) instead of fetching: the interrupted
                // instruction was the `move`, and its remaining bytes belong to
                // the next instruction's record.
                StSnpRstN: begin
                    if (save_cnt == 4'd1 && sched_live_r && !sched_internal(body_rdata)) begin
                        sched_emit_retirement(sched_retire_pending_r);
                    end
                    case (save_cnt)
                        4'd1: begin
                            fetch_addr_wb_source = FetchSrcReadData;
                            fetch_ibyte <= body_rdata[1:0];
                        end
                        4'd2: a_wb_source = ASrcReadData;
                        4'd3: breg_wb_source = BSrcReadData;
                        4'd4: creg_wb_source = CSrcReadData;
                        4'd5: begin
                            status_reg <= body_rdata;
                            m2d_rst_r  <= body_rdata[9];  // MOVE2D_BIT
                        end
                        // slots 6..9: 1D cursor (Ereg/src/dst/len) or, when
                        // MOVE2D_BIT was set, the 2D cursor (col/src/dst/rows)
                        4'd6: if (m2d_rst_r) m2d_col_tmp_src = Move2dColumnSrcReadData;
                              else           ereg_r_tmp_src = ESrcReadData;
                        4'd7: if (m2d_rst_r) m2d_src_tmp_src = Move2dSourceSrcReadData;
                              else           mv_src_ptr_src = MoveSourceSrcReadData;
                        4'd8: if (m2d_rst_r) m2d_dst_tmp_src = Move2dDestSrcReadData;
                              else           mv_dst_ptr_src = MoveDestSrcReadData;
                        4'd9: if (m2d_rst_r) m2d_rows_tmp_src = Move2dRowsSrcReadData;
                              else           mv_len_tmp_src = MoveLengthSrcReadData;
                        default: ;
                    endcase
                    if (save_cnt == 4'd5 && sched_live_r) begin
                        if ((body_rdata & 32'h7FFFFF7F) == 32'h0) begin
                            sched_done_r <= 1'b1;
                        end else if ((body_rdata & 32'h7FFFFF7F) == 32'h8) begin
                            // Reference MOVE, excluding MOVE2D/IO/mixed flags.
                            sched_resume_r <= 2'd1;
                        end else if (TIMER_WALK_INTERRUPTIBLE && timer_saved_r &&
                                     (wdesc == timer_wdesc_r) && sched_internal(creg - 32'd16) &&
                                     (((body_rdata & 32'h7FFFFF7F) == 32'h20) ||
                                      ((body_rdata & 32'h7FFFFF7F) == 32'h10))) begin
                            sched_resume_r <= body_rdata[5] ? 2'd2 : 2'd3;
                            sched_target_r <= (body_rdata[5] ? 6'd21 : 6'd20) +
                                              (sched_end_r ? 6'd1 : 6'd0);
                        end else begin
                            sched_emit_retirement(sched_retire_pending_r);
                        end
                    end
                    if (save_cnt == 4'd5 && TIMER_WALK_INTERRUPTIBLE &&
                        (body_rdata[5] || body_rdata[4]) && timer_saved_r &&
                        (wdesc == timer_wdesc_r)) begin
                        state <= StTimerRestore;
                    end else if (save_cnt == 4'd5 && !body_rdata[3]) begin
                        state <= StFetch;       // fetch from slot 1
                    end else if (save_cnt == 4'd9) begin
                        if (m2d_rst_r) begin
                            // 2D resume: re-read the strides, then copy
                            m2d_resume <= 1'b1;
                            m2d_word_active <= 1'b0;
                            m2d_row_pad <= 5'd0;
                            m2d_first_row <= 1'b0;
                            wb_rd_addr_src = ReadAddrSrcMove2dSourceStride;
                            state      <= StM2dRes0;
                        end else begin
                            mv_resume <= 1'b1;
                            state     <= StMove;    // resume the block move
                            if (sched_live_r && sched_resume_r == 2'd1) begin
                                if (sched_internal(mv_src) && sched_internal(mv_dst) &&
                                    !body_rdata[31]) begin
                                    sched_target_r <= 6'd20 + (sched_end_r ? 6'd1 : 6'd0);
                                    sched_resume_next_r <= StMove;
                                    state <= StSchedResumePad;
                                end else sched_emit_retirement(sched_retire_pending_r);
                            end
                        end
                    end else begin
                        save_cnt <= save_cnt + 4'd1;
                        wb_rd_addr_src = ReadAddrSrcSavedNext;
                    end
                end

                // Activate: the new process's Iptr.s word arrived; reload the
                // fetch engine. A preempting runp also pulses the trace here
                // (A/B/C = the old process's, Wptr = the newcomer's).
                StActR: begin
                    act_fast_r <= 1'b0;
                    if (sched_live_r && sched_point_r && act_from_op) begin
                        sched_iptr_r <= body_rdata; sched_wdesc_r <= wdesc;
                    end
                    fetch_addr_wb_source = FetchSrcReadData;
                    fetch_ibyte <= body_rdata[1:0];
                    oreg_tmp_src = OregSrcClear;
                    insn_first  <= 1'b1;
                    if (act_from_op) begin
                        retire_valid_r <= 1'b1;
                        sched_defer_retirement(1'b1);
                        trace_pc_o  <= (ENABLE_OBSERVATION != 0) ? (insn_pc) : 32'd0;
                        retire_metadata(exe_fn, exe_op);
                        trace_a_o   <= (ENABLE_OBSERVATION != 0) ? (areg) : 32'd0; trace_b_o <= (ENABLE_OBSERVATION != 0) ? (breg) : 32'd0; trace_c_o <= (ENABLE_OBSERVATION != 0) ? (creg) : 32'd0;
                        trace_wptr_o<= (ENABLE_OBSERVATION != 0) ? (wptr) : 32'd0;
                    end
                    if (sched_live_r) begin
                        if (sched_internal(body_rdata)) sched_done_r <= 1'b1;
                        else begin
                            sched_emit_retirement(act_from_op || sched_retire_pending_r);
                        end
                    end
                    state <= StFetch;
                end

                // SaveRegisters: write cycles for the Wdesc slot plus the
                // five register slots (and, for an interrupted block move,
                // Ereg + the move cursor in slots 6..9). Slots 1..5 are
                // skipped when nothing was running (saved descriptor ==
                // NotProcess | 1). The final cycle installs the newcomer's
                // descriptor and keeps only ErrorFlag | HaltOnError.
                StSaveW: begin
                    if (fp_job_pending_r) state <= StSaveW;
                    else begin
                    if ((save_cnt == 4'd0) && timer_live_r) begin
                        timer_saved_r <= 1'b1;
                        timer_wdesc_r <= wdesc;
                        timer_pc_r <= insn_pc;
                        timer_fn_r <= exe_fn; timer_op_r <= exe_op;
                    end
                    if ((save_cnt == 4'd0) ||
                        (wdesc != (NOT_PROCESS | 32'h1))) begin
                        wr_valid_o  <= (ENABLE_OBSERVATION != 0) ? (1'b1) : 1'd0;
                        ram_wr_o    <= !sched_bank_save;
                        wb_ram_waddr_o_src = WriteAddrSrcSaveSlot;
                        wr_addr_o   <= (ENABLE_OBSERVATION != 0) ? (SAVE_BASE + {26'b0, save_cnt, 2'b00}) : 32'd0;
                        // Share the payload between the direct bank write,
                        // routed fallback and architectural write metadata.
                        wb_ram_wdata_o_src = WriteDataSrcSavedContext;
                        wr_data_o   <= (ENABLE_OBSERVATION != 0) ? (sched_save_data) : 32'd0;
                    end
                    if ((save_cnt == (status_reg[3] ? 4'd9 : 4'd5)) ||
                        ((save_cnt == 4'd0) &&
                         (wdesc == (NOT_PROCESS | 32'h1)))) begin
                        act_fast_r <= act_fast_read;
                        // nothing left to save: activate the newcomer
                        wdesc_ptr_src = WdescSrcSavedDescriptor;
                        timer_live_r <= 1'b0;
                        mv_resume <= 1'b0;
                        m2d_resume <= 1'b0;
                        status_reg  <= status_reg & 32'h80000080;
                        wb_rd_addr_src = ReadAddrSrcNewIptr;
                        state       <= StActR;
                    end else begin
                        save_cnt <= save_cnt + 4'd1;
                    end
                    end
                end

                // startp cycle 2: the child's Iptr.s is written; now Run() it
                // at the CURRENT priority (startp never preempts: the child's
                // priority always equals the machine's).
                StStartp2: begin
                    if (wdesc[0] == 1'b0) begin
                        // machine high: child joins the back of queue 0
                        if (fptr0 != NOT_PROCESS) begin
                            ram_wr_o    <= 1'b1;  wr_valid_o <= (ENABLE_OBSERVATION != 0) ? (1'b1) : 1'd0;
                            wb_ram_waddr_o_src = WriteAddrSrcHighBackLink;
                            wr_addr_o   <= (ENABLE_OBSERVATION != 0) ? (bptr0 - 32'd8) : 32'd0;
                            wb_ram_wdata_o_src = WriteDataSrcAregWorkspace;
                            wr_data_o   <= (ENABLE_OBSERVATION != 0) ? (areg & 32'hFFFFFFFE) : 32'd0;
                        end
                        fptr0_ptr_src = HighFrontSrcEnqueueAreg;
                        bptr0_ptr_src = HighBackSrcAregWorkspace;
                    end else if (wptr == NOT_PROCESS) begin
                        // machine idle: take the child directly (unreachable
                        // while executing, kept for Run() fidelity)
                        wdesc_ptr_src = WdescSrcAregLow;
                        wb_rd_addr_src = ReadAddrSrcAregIptr;
                        act_from_op <= 1'b1;
                        state       <= StActR;
                    end else begin
                        // machine low: child joins the back of queue 1
                        if (fptr1 != NOT_PROCESS) begin
                            ram_wr_o    <= 1'b1;  wr_valid_o <= (ENABLE_OBSERVATION != 0) ? (1'b1) : 1'd0;
                            wb_ram_waddr_o_src = WriteAddrSrcLowBackLink;
                            wr_addr_o   <= (ENABLE_OBSERVATION != 0) ? (bptr1 - 32'd8) : 32'd0;
                            wb_ram_wdata_o_src = WriteDataSrcAregWorkspace;
                            wr_data_o   <= (ENABLE_OBSERVATION != 0) ? (areg & 32'hFFFFFFFE) : 32'd0;
                        end
                        fptr1_ptr_src = LowFrontSrcEnqueueAreg;
                        bptr1_ptr_src = LowBackSrcAregWorkspace;
                    end
                    if (!((wdesc[0] == 1'b1) && (wptr == NOT_PROCESS))) begin
                        // enqueue paths commit here (the idle path is in
                        // StActR; a/b/c unchanged, Wptr unchanged)
                        oreg_tmp_src = OregSrcClear;
                        insn_first <= 1'b1;
                        retire_valid_r <= 1'b1;
                        sched_defer_retirement(1'b1);
                        trace_pc_o  <= (ENABLE_OBSERVATION != 0) ? (insn_first ? pc_now : insn_pc) : 32'd0;
                        retire_metadata(exe_fn, exe_op);
                        trace_a_o   <= (ENABLE_OBSERVATION != 0) ? (areg) : 32'd0; trace_b_o <= (ENABLE_OBSERVATION != 0) ? (breg) : 32'd0; trace_c_o <= (ENABLE_OBSERVATION != 0) ? (creg) : 32'd0;
                        trace_wptr_o<= (ENABLE_OBSERVATION != 0) ? (wptr) : 32'd0;
                        ibyte <= ibyte + 2'd1;
                        if (ibyte == 2'd3) begin
                            fetch_addr_wb_source = FetchSrcNextWord;
                            fetch_ibyte <= 2'd0;
                            state       <= StFetch;
                        end else begin
                            state <= StDecode;
                        end
                    end
                end

                // Idle loop: the scheduler found nothing runnable. Each iteration pumps
                // the transport once (StIdlePump), ticks the clocks once and
                // performs at most one service in the golden boundary order
                // (hi timer, engine pri0, lo timer, engine pri1); halt when
                // nothing is left. Mirrors Machine.step()'s idle branch.
                StIdle: begin
                    // Phase 7: the idle iteration's clock advance is handled
                    // by the central free-running tick block; tmr_step_o
                    // pulses here so that in fast mode tick_i is high every
                    // idle iteration, keeping the schedule identical.
                    // No SliceCount advance while idle: the process slice
                    // counts only running time, so the (transport-dependent)
                    // idle iterations stay invisible (see golden _tick_clocks).
                    // The fire checks use the effective clock (in-flight tick)
                    // so they are correct whatever the tick source.
                    if (ten0_r && tint_en0_r && deadline_reached_tick(clk0_r, tnext0_r, tick_s)) begin
                        tm_q      <= 1'b0;
                        fire_idle <= 1'b1;
                        state     <= StFireA;
                    end else if (eng_pend0_valid_i) begin
                        eng_hc  <= eng_pend0_hc_i;
                        eng_tok <= eng_pend0_tok_i;
                        eng_is_event <= 1'b0;
                        state   <= StEngH0;
                    end else if (event_pending &&
                                 (event_pri_r == 1'b0)) begin
                        // hi-priority event wake while idle
                        eng_is_event <= 1'b1;
                        eng_tok      <= event_waiting_r ? ENG_EVT_RUN : ENG_EVT_READY;
                        state        <= StEngH0;
                    end else if (ten1_r && tint_en1_r &&
                                 deadline_reached_tick(clk1_r, tnext1_r, tick_s & (phase_r == 6'h3F))) begin
                        tm_q      <= 1'b1;
                        fire_idle <= 1'b1;
                        state     <= StFireA;
                    end else if (eng_pend1_valid_i) begin
                        eng_hc  <= eng_pend1_hc_i;
                        eng_tok <= eng_pend1_tok_i;
                        eng_is_event <= 1'b0;
                        state   <= StEngH0;
                    end else if (event_pending &&
                                 (event_pri_r == 1'b1)) begin
                        // lo-priority event wake while idle
                        eng_is_event <= 1'b1;
                        eng_tok      <= event_waiting_r ? ENG_EVT_RUN : ENG_EVT_READY;
                        state        <= StEngH0;
                    end else if (!ten0_r && !ten1_r && !eng_busy_i &&
                                 !event_waiting_r && !event_enabled_r) begin
                        state <= StHalt;
                    end else begin
                        state <= StIdlePump;
                    end
                end

                // idle transport pump: hold while the transport can progress
                StIdlePump: begin
                    if (!eng_pump_active_i || pump_yield) begin
                        if (TRANSPORT_BOUNDED) pump_credit_r <= 1'b1;
                        state <= StIdle;
                    end else if (pump_budget_left) eng_step_o <= 1'b1;
                end

                // HandleTimerRequest: disarm the queue, unlink the head,
                // mark it TimeSet, then run it. Write order (TLink, TPtr,
                // Pointer.s) matches the golden model's record order.
                StFireA: begin
                    if (tm_q == 1'b0) ten0_r <= 1'b0;
                    else              ten1_r <= 1'b0;
                    wb_rd_addr_src = ReadAddrSrcTimerQueue;
                    state   <= StFireB;
                end

                StFireB: begin
                    tm_front <= body_rdata;                 // front process
                    wb_rd_addr_src = ReadAddrSrcHeadTime;        // its TLink.s
                    state    <= StFireC;
                end

                StFireC: begin
                    tm_second <= body_rdata;
                    ram_wr_o    <= 1'b1;  wr_valid_o <= (ENABLE_OBSERVATION != 0) ? (1'b1) : 1'd0;
                    wb_ram_waddr_o_src = WriteAddrSrcHeadTlink;
                    wr_addr_o   <= (ENABLE_OBSERVATION != 0) ? (tm_front - 32'd16) : 32'd0;
                    wb_ram_wdata_o_src = WriteDataSrcTimeSet;
                    wr_data_o   <= (ENABLE_OBSERVATION != 0) ? (TIME_SET) : 32'd0;
                    state       <= StFireD;
                end

                StFireD: begin
                    ram_wr_o    <= 1'b1;  wr_valid_o <= (ENABLE_OBSERVATION != 0) ? (1'b1) : 1'd0;
                    wb_ram_waddr_o_src = WriteAddrSrcTimerHead;
                    wr_addr_o   <= (ENABLE_OBSERVATION != 0) ? (TIMER_BASE + {29'b0, tm_q, 2'b00}) : 32'd0;
                    wb_ram_wdata_o_src = WriteDataSrcSecondTimer;
                    wr_data_o   <= (ENABLE_OBSERVATION != 0) ? (tm_second) : 32'd0;
                    if (tm_second != NOT_PROCESS) begin
                        wb_rd_addr_src = ReadAddrSrcSecondTime;       // second.Time.s
                        state   <= StFireE;
                    end else begin
                        wb_rd_addr_src = ReadAddrSrcHeadState;        // Pointer.s
                        state   <= StFireG;
                    end
                end

                StFireE: begin
                    if (tm_q == 1'b0) begin
                        tnext0_r <= body_rdata;
                        ten0_r   <= 1'b1;
                    end else begin
                        tnext1_r <= body_rdata;
                        ten1_r   <= 1'b1;
                    end
                    wb_rd_addr_src = ReadAddrSrcHeadState;
                    state   <= StFireG;
                end

                StFireG: begin
                    if (body_rdata == WAITING_P) begin
                        state <= StFireH;
                    end else begin
                        // already ready (ALT raced a channel) or waiting on
                        // a channel: no Run. Resume the running process by
                        // continuing the already-fetched word (StDecode, not
                        // StFetch - a mid-word boundary must not re-read the
                        // word from its start).
                        state <= fire_idle ? StIdlePump :
                                 (timer_live_r ? StTimerYield : StDecode);
                    end
                end

                StFireH: begin
                    ram_wr_o    <= 1'b1;  wr_valid_o <= (ENABLE_OBSERVATION != 0) ? (1'b1) : 1'd0;
                    wb_ram_waddr_o_src = WriteAddrSrcHeadState;
                    wr_addr_o   <= (ENABLE_OBSERVATION != 0) ? (tm_front - 32'd12) : 32'd0;
                    wb_ram_wdata_o_src = WriteDataSrcReady;
                    wr_data_o   <= (ENABLE_OBSERVATION != 0) ? (READY_P) : 32'd0;
                    // Run(front | queue id): machine low + high process
                    // preempts via SaveRegisters; low + low takes or queues.
                    save_desc <= tm_front | {31'b0, tm_q};
                    // A mid-move preemption resumes the move (MoveBit): the
                    // instruction already executed, so save exe_next, not
                    // pc_now. A plain boundary fire re-executes the
                    // not-yet-decoded instruction, so save pc_now.
                    save_fire  <= ~status_reg[3];
                    if (wdesc[0] == 1'b0) begin
                        state <= StFireQ;                    // machine high
                    end else if (tm_q == 1'b0) begin
                        save_cnt    <= 4'd0;
                        act_from_op <= 1'b0;
                        state       <= StSaveW;              // preempt
                    end else if (wptr == NOT_PROCESS) begin
                        wdesc_ptr_src = WdescSrcTimerLow;     // idle: take
                        wb_rd_addr_src = ReadAddrSrcHeadIptr;
                        act_from_op <= 1'b0;
                        state       <= StActR;
                    end else begin
                        state <= StFireQ;                    // queue at 1
                    end
                end

                // Enqueue the fired process (only reachable while running).
                StFireQ: begin
                    if (tm_q == 1'b0) begin
                        if (fptr0 != NOT_PROCESS) begin
                            ram_wr_o    <= 1'b1;  wr_valid_o <= (ENABLE_OBSERVATION != 0) ? (1'b1) : 1'd0;
                            wb_ram_waddr_o_src = WriteAddrSrcHighBackLink;
                            wr_addr_o   <= (ENABLE_OBSERVATION != 0) ? (bptr0 - 32'd8) : 32'd0;
                            wb_ram_wdata_o_src = WriteDataSrcTimerWorkspace;
                            wr_data_o   <= (ENABLE_OBSERVATION != 0) ? (tm_front & 32'hFFFFFFFE) : 32'd0;
                        end
                        fptr0_ptr_src = HighFrontSrcEnqueueTimer;
                        bptr0_ptr_src = HighBackSrcTimerWorkspace;
                    end else begin
                        if (fptr1 != NOT_PROCESS) begin
                            ram_wr_o    <= 1'b1;  wr_valid_o <= (ENABLE_OBSERVATION != 0) ? (1'b1) : 1'd0;
                            wb_ram_waddr_o_src = WriteAddrSrcLowBackLink;
                            wr_addr_o   <= (ENABLE_OBSERVATION != 0) ? (bptr1 - 32'd8) : 32'd0;
                            wb_ram_wdata_o_src = WriteDataSrcTimerWorkspace;
                            wr_data_o   <= (ENABLE_OBSERVATION != 0) ? (tm_front & 32'hFFFFFFFE) : 32'd0;
                        end
                        fptr1_ptr_src = LowFrontSrcEnqueueTimer;
                        bptr1_ptr_src = LowBackSrcTimerWorkspace;
                    end
                    // Resume the running process in place: continue the
                    // already-fetched word (see StEngDone). The fired process
                    // was just queued behind it.
                    state <= timer_live_r ? StTimerYield : StDecode;
                end

                // Timer insertion writes State/Time, then tests queue nodes.
                // Virtual mode stays atomic for the instruction golden model.
                // Real mode yields after unsuccessful tests (TimeInsBit),
                // while the final link/head update remains uninterrupted.
                // Only final completion emits the original instruction trace;
                // preemption can attribute earlier writes to a high commit.
                // No read is issued in these states: the previous timer
                // read has completed before PRI ALT arbitration begins.
                StTimerRestore: begin
                    timer_live_r <= 1'b1;
                    timer_saved_r <= 1'b0;
                    insn_pc <= timer_pc_r;
                    exe_next <= timer_restore_iptr;
                    exe_fn <= timer_fn_r; exe_op_tmp_src = OpcodeSrcTimer;
                    // Completion normally advances ibyte by one. Use a
                    // synthetic final byte immediately before restored Iptr
                    // so both the mid-word and word-crossing paths land there.
                    // With an unchanged successor this is the original byte.
                    ibase_tmp_src = IbaseSrcTimerRestore;
                    ibyte <= timer_restore_byte[1:0];
                    insn_first <= 1'b0;
                    // A high process may modify code while low is suspended.
                    // Final completion must re-fetch before its next decode.
                    iword_dirty_r <= 1'b1;
                    pf_valid <= 1'b0;
                    state <= StTimerYield;
                    if (sched_live_r && sched_resume_r[1]) begin
                        sched_resume_next_r <= StTimerYield;
                        state <= StSchedResumePad;
                    end
                end

                StTimerYield: begin
                    // Main PRI ALT 2165-2197: only high services may run
                    // while a low timer step is incomplete. No pump here.
                    if (ten0_r && tint_en0_r &&
                        deadline_reached_tick(clk0_r, tnext0_r, tick_s)) begin
                        tm_q <= 1'b0;
                        fire_idle <= 1'b0;
                        state <= StFireA;
                    end else if (eng_pend0_valid_i &&
                                 (eng_pend0_tok_i != ENG_EVT_FALSE)) begin
                        eng_hc <= eng_pend0_hc_i;
                        eng_tok <= eng_pend0_tok_i;
                        eng_is_event <= 1'b0;
                        state <= StEngH0;
                    end else if (event_pending && !event_pri_r) begin
                        eng_is_event <= 1'b1;
                        eng_tok <= event_waiting_r ? ENG_EVT_RUN : ENG_EVT_READY;
                        state <= StEngH0;
                    end else if (status_reg[5]) begin
                        ins_time <= areg;
                        ins_subsequent <= creg;
                        ins_prev_addr <= creg - 32'd16;
                        wb_rd_addr_src = ReadAddrSrcCregTime;
                        state <= StInsT;
                    end else begin
                        del_prev <= creg - 32'd16;
                        wb_rd_addr_src = ReadAddrSrcCregTime;
                        state <= StDistD1;
                    end
                end

                StInsA: begin
                    if (TIMER_WALK_INTERRUPTIBLE) begin
                        status_reg[5] <= 1'b1;
                        timer_live_r <= 1'b1;
                    end
                    ram_wr_o    <= 1'b1;  wr_valid_o <= (ENABLE_OBSERVATION != 0) ? (1'b1) : 1'd0;
                    wb_ram_waddr_o_src = WriteAddrSrcStateSlot;            // State.s
                    wr_addr_o   <= (ENABLE_OBSERVATION != 0) ? (wptr - 32'd12) : 32'd0;
                    wb_ram_wdata_o_src = WriteDataSrcWaiting;
                    wr_data_o   <= (ENABLE_OBSERVATION != 0) ? (WAITING_P) : 32'd0;
                    wb_rd_addr_src = ReadAddrSrcLinkSlot;            // Time.s
                    state       <= StInsB;
                end

                StInsB: begin
                    ram_wr_o    <= 1'b1;  wr_valid_o <= (ENABLE_OBSERVATION != 0) ? (1'b1) : 1'd0;
                    wb_ram_waddr_o_src = WriteAddrSrcTlinkSlot;
                    wr_addr_o   <= (ENABLE_OBSERVATION != 0) ? (wptr - 32'd20) : 32'd0;
                    wb_ram_wdata_o_src = WriteDataSrcInsertTime;
                    wr_data_o   <= (ENABLE_OBSERVATION != 0) ? (ins_time) : 32'd0;
                    wb_rd_addr_src = ReadAddrSrcTimerHead; // walk start
                    state       <= StInsT;
                end

                // Walk step: test the node whose link word just arrived.
                StInsT: begin
                    ins_prev_addr  <= rd_addr;
                    ins_subsequent <= body_rdata;
                    if (body_rdata == NOT_PROCESS) begin
                        state <= StInsD;                     // append at end
                    end else begin
                        wb_rd_addr_src = ReadAddrSrcReadTime;     // node Time.s
                        state   <= StInsC;
                    end
                end

                StInsC: begin
                    // insert BEFORE the first node whose deadline is not
                    // later than ours
                    if (!later_than(ins_time, body_rdata)) begin
                        state <= StInsD;
                    end else begin
                        if (TIMER_WALK_INTERRUPTIBLE && pri) begin
                            // InsertTest failed: B is the tested link word,
                            // C its candidate. MiddleStep advances C.TLink.
                            a_wb_source = ASrcInsertTime;
                            breg_wb_source = BSrcInsertPrevious;
                            creg_wb_source = CSrcInsertNext;
                            state <= StTimerYield;
                        end else begin
                            ins_prev_addr <= ins_subsequent - 32'd16;
                            wb_rd_addr_src = ReadAddrSrcInsertNextTime;
                            state <= StInsT;
                        end
                    end
                end

                StInsD: begin
                    ram_wr_o    <= 1'b1;  wr_valid_o <= (ENABLE_OBSERVATION != 0) ? (1'b1) : 1'd0;
                    wb_ram_waddr_o_src = WriteAddrSrcInsertPrevious;
                    wr_addr_o   <= (ENABLE_OBSERVATION != 0) ? (ins_prev_addr) : 32'd0;
                    wb_ram_wdata_o_src = WriteDataSrcWptr;
                    wr_data_o   <= (ENABLE_OBSERVATION != 0) ? (wptr) : 32'd0;
                    state       <= StInsE;
                end

                StInsE: begin
                    ram_wr_o    <= 1'b1;  wr_valid_o <= (ENABLE_OBSERVATION != 0) ? (1'b1) : 1'd0;
                    wb_ram_waddr_o_src = WriteAddrSrcTimeSlot;            // TLink.s
                    wr_addr_o   <= (ENABLE_OBSERVATION != 0) ? (wptr - 32'd16) : 32'd0;
                    wb_ram_wdata_o_src = WriteDataSrcInsertNext;
                    wr_data_o   <= (ENABLE_OBSERVATION != 0) ? (ins_subsequent) : 32'd0;
                    wb_rd_addr_src = ReadAddrSrcIptrSlot;             // Iptr.s
                    state       <= StInsF;
                end

                StInsF: begin
                    ram_wr_o    <= 1'b1;  wr_valid_o <= (ENABLE_OBSERVATION != 0) ? (1'b1) : 1'd0;
                    wb_ram_waddr_o_src = WriteAddrSrcIptrSlot;
                    wr_addr_o   <= (ENABLE_OBSERVATION != 0) ? (wptr - 32'd4) : 32'd0;
                    wb_ram_wdata_o_src = WriteDataSrcSuccessor;
                    wr_data_o   <= (ENABLE_OBSERVATION != 0) ? (exe_next) : 32'd0;
                    wb_rd_addr_src = ReadAddrSrcTimerHead; // new head
                    state       <= StInsG;
                end

                StInsG: begin
                    ins_head <= body_rdata;
                    wb_rd_addr_src = ReadAddrSrcReadTime;        // head Time.s
                    state    <= StInsH;
                end

                StInsH: begin
                    if (TIMER_WALK_INTERRUPTIBLE) begin
                        status_reg[5] <= 1'b0;
                        timer_live_r <= 1'b0;
                    end
                    if (pri) begin
                        tnext1_r <= body_rdata;
                        ten1_r   <= 1'b1;
                    end else begin
                        tnext0_r <= body_rdata;
                        ten0_r   <= 1'b1;
                    end
                    status_reg[1] <= 1'b1;                   // GotoSNP
                    // commit: A := deadline, B := new head, C := subsequent
                    a_wb_source = ASrcInsertTime;
                    breg_wb_source = BSrcInsertHead;
                    creg_wb_source = CSrcInsertNext;
                    oreg_tmp_src = OregSrcClear;
                    insn_first <= 1'b1;
                    retire_valid_r <= 1'b1;
                    trace_pc_o  <= (ENABLE_OBSERVATION != 0) ? (insn_pc) : 32'd0;
                    retire_metadata(exe_fn, exe_op);
                    trace_a_o   <= (ENABLE_OBSERVATION != 0) ? (ins_time) : 32'd0; trace_b_o <= (ENABLE_OBSERVATION != 0) ? (ins_head) : 32'd0;
                    trace_c_o   <= (ENABLE_OBSERVATION != 0) ? (ins_subsequent) : 32'd0; trace_wptr_o <= (ENABLE_OBSERVATION != 0) ? (wptr) : 32'd0;
                    ibyte <= ibyte + 2'd1;
                    if (ibyte == 2'd3) begin
                        fetch_addr_wb_source = FetchSrcNextWord;
                        fetch_ibyte <= 2'd0;
                        state       <= StFetch;
                    end else begin
                        state <= StDecode;
                    end
                end

                // altwt continued: A := the old State.s; if no guard has
                // fired yet, deschedule via Wait().
                StAltwt2: begin
                    // T425C ready-path capture retains A (TVS2 altwt0),
                    // unlike the T414 pseudo-code's scratch-state read.
                    if (body_rdata != READY_P) a_wb_source = ASrcReadData;
                    trace_a_o <= (ENABLE_OBSERVATION != 0) ? ((body_rdata == READY_P) ? areg : body_rdata) : 32'd0;
                    if (body_rdata == READY_P) begin
                        // a guard already fired: commit immediately
                        oreg_tmp_src = OregSrcClear;
                        insn_first <= 1'b1;
                        retire_valid_r <= 1'b1;
                        trace_pc_o  <= (ENABLE_OBSERVATION != 0) ? (insn_pc) : 32'd0;
                        retire_metadata(exe_fn, exe_op);
                        trace_b_o   <= (ENABLE_OBSERVATION != 0) ? (breg) : 32'd0; trace_c_o <= (ENABLE_OBSERVATION != 0) ? (creg) : 32'd0;
                        trace_wptr_o<= (ENABLE_OBSERVATION != 0) ? (wptr) : 32'd0;
                        ibyte <= ibyte + 2'd1;
                        if (ibyte == 2'd3) begin
                            fetch_addr_wb_source = FetchSrcNextWord;
                            fetch_ibyte <= 2'd0;
                            state       <= StFetch;
                        end else begin
                            state <= StDecode;
                        end
                    end else begin
                        state <= StAltwt3;
                    end
                end

                StAltwt3: begin
                    ram_wr_o    <= 1'b1;  wr_valid_o <= (ENABLE_OBSERVATION != 0) ? (1'b1) : 1'd0;
                    wb_ram_waddr_o_src = WriteAddrSrcStateSlot;
                    wr_addr_o   <= (ENABLE_OBSERVATION != 0) ? (wptr - 32'd12) : 32'd0;
                    wb_ram_wdata_o_src = WriteDataSrcWaiting;
                    wr_data_o   <= (ENABLE_OBSERVATION != 0) ? (WAITING_P) : 32'd0;
                    state       <= StAltwt4;
                end

                StAltwt4: begin
                    ram_wr_o    <= 1'b1;  wr_valid_o <= (ENABLE_OBSERVATION != 0) ? (1'b1) : 1'd0;
                    wb_ram_waddr_o_src = WriteAddrSrcIptrSlot;
                    wr_addr_o   <= (ENABLE_OBSERVATION != 0) ? (wptr - 32'd4) : 32'd0;
                    wb_ram_wdata_o_src = WriteDataSrcSuccessor;
                    wr_data_o   <= (ENABLE_OBSERVATION != 0) ? (exe_next) : 32'd0;
                    status_reg[1] <= 1'b1;                   // GotoSNP
                    oreg_tmp_src = OregSrcClear;
                    insn_first <= 1'b1;
                    retire_valid_r <= 1'b1;
                    trace_pc_o  <= (ENABLE_OBSERVATION != 0) ? (insn_pc) : 32'd0;
                    retire_metadata(exe_fn, exe_op);
                    trace_b_o   <= (ENABLE_OBSERVATION != 0) ? (breg) : 32'd0; trace_c_o <= (ENABLE_OBSERVATION != 0) ? (creg) : 32'd0;
                    trace_wptr_o<= (ENABLE_OBSERVATION != 0) ? (wptr) : 32'd0;
                    ibyte <= ibyte + 2'd1;
                    if (ibyte == 2'd3) begin
                        fetch_addr_wb_source = FetchSrcNextWord;
                        fetch_ibyte <= 2'd0;
                        state       <= StFetch;
                    end else begin
                        state <= StDecode;
                    end
                end

                // talt: TLink.s := TimeNotSet, State.s := Enabling.
                StTalt2: begin
                    ram_wr_o    <= 1'b1;  wr_valid_o <= (ENABLE_OBSERVATION != 0) ? (1'b1) : 1'd0;
                    wb_ram_waddr_o_src = WriteAddrSrcTimeSlot;
                    wr_addr_o   <= (ENABLE_OBSERVATION != 0) ? (wptr - 32'd16) : 32'd0;
                    wb_ram_wdata_o_src = WriteDataSrcTimeNotSet;
                    wr_data_o   <= (ENABLE_OBSERVATION != 0) ? (TIME_NOT_SET) : 32'd0;
                    state       <= StTalt3;
                end

                StTalt3: begin
                    ram_wr_o    <= 1'b1;  wr_valid_o <= (ENABLE_OBSERVATION != 0) ? (1'b1) : 1'd0;
                    wb_ram_waddr_o_src = WriteAddrSrcStateSlot;
                    wr_addr_o   <= (ENABLE_OBSERVATION != 0) ? (wptr - 32'd12) : 32'd0;
                    wb_ram_wdata_o_src = WriteDataSrcEnabling;
                    wr_data_o   <= (ENABLE_OBSERVATION != 0) ? (ENABLING_P) : 32'd0;
                    oreg_tmp_src = OregSrcClear;
                    insn_first <= 1'b1;
                    retire_valid_r <= 1'b1;
                    trace_pc_o  <= (ENABLE_OBSERVATION != 0) ? (insn_pc) : 32'd0;
                    retire_metadata(exe_fn, exe_op);
                    trace_a_o   <= (ENABLE_OBSERVATION != 0) ? (areg) : 32'd0; trace_b_o <= (ENABLE_OBSERVATION != 0) ? (breg) : 32'd0; trace_c_o <= (ENABLE_OBSERVATION != 0) ? (creg) : 32'd0;
                    trace_wptr_o<= (ENABLE_OBSERVATION != 0) ? (wptr) : 32'd0;
                    ibyte <= ibyte + 2'd1;
                    if (ibyte == 2'd3) begin
                        fetch_addr_wb_source = FetchSrcNextWord;
                        fetch_ibyte <= 2'd0;
                        state       <= StFetch;
                    end else begin
                        state <= StDecode;
                    end
                end

                // taltwt continued: dispatch on State.s (a guard fired?),
                // then on TLink.s (deadline queued?).
                StTaltwt2: begin
                    creg_wb_source = CSrcReadData;                     // C := State.s
                    if (body_rdata == READY_P) begin
                        state <= StTaltwtR;
                    end else begin
                        wb_rd_addr_src = ReadAddrSrcTimeSlot;            // TLink.s
                        state   <= StTaltwt3;
                    end
                end

                StTaltwtR: begin
                    // a guard already fired: Time.s := the fire time
                    ram_wr_o    <= 1'b1;  wr_valid_o <= (ENABLE_OBSERVATION != 0) ? (1'b1) : 1'd0;
                    wb_ram_waddr_o_src = WriteAddrSrcTlinkSlot;
                    wr_addr_o   <= (ENABLE_OBSERVATION != 0) ? (wptr - 32'd20) : 32'd0;
                    wb_ram_wdata_o_src = WriteDataSrcClock;
                    wr_data_o   <= (ENABLE_OBSERVATION != 0) ? (clk_now) : 32'd0;
                    oreg_tmp_src = OregSrcClear;
                    insn_first <= 1'b1;
                    retire_valid_r <= 1'b1;
                    trace_pc_o  <= (ENABLE_OBSERVATION != 0) ? (insn_pc) : 32'd0;
                    retire_metadata(exe_fn, exe_op);
                    trace_a_o   <= (ENABLE_OBSERVATION != 0) ? (areg) : 32'd0; trace_b_o <= (ENABLE_OBSERVATION != 0) ? (breg) : 32'd0;
                    trace_c_o   <= (ENABLE_OBSERVATION != 0) ? (creg) : 32'd0; trace_wptr_o <= (ENABLE_OBSERVATION != 0) ? (wptr) : 32'd0;
                    ibyte <= ibyte + 2'd1;
                    if (ibyte == 2'd3) begin
                        fetch_addr_wb_source = FetchSrcNextWord;
                        fetch_ibyte <= 2'd0;
                        state       <= StFetch;
                    end else begin
                        state <= StDecode;
                    end
                end

                StTaltwt3: begin
                    breg_wb_source = BSrcReadData;                     // B := TLink.s
                    if (body_rdata == TIME_NOT_SET) begin
                        state <= StTaltwtW1;                 // no guard: wait
                    end else if (body_rdata == TIME_SET) begin
                        wb_rd_addr_src = ReadAddrSrcLinkSlot;            // fired: deadline
                        state   <= StTaltwt4;
                    end else begin
                        state <= StError;                    // queued: Phase 4
                    end
                end

                StTaltwtW1: begin
                    ram_wr_o    <= 1'b1;  wr_valid_o <= (ENABLE_OBSERVATION != 0) ? (1'b1) : 1'd0;
                    wb_ram_waddr_o_src = WriteAddrSrcStateSlot;
                    wr_addr_o   <= (ENABLE_OBSERVATION != 0) ? (wptr - 32'd12) : 32'd0;
                    wb_ram_wdata_o_src = WriteDataSrcWaiting;
                    wr_data_o   <= (ENABLE_OBSERVATION != 0) ? (WAITING_P) : 32'd0;
                    state       <= StTaltwtW2;
                end

                StTaltwtW2: begin
                    ram_wr_o    <= 1'b1;  wr_valid_o <= (ENABLE_OBSERVATION != 0) ? (1'b1) : 1'd0;
                    wb_ram_waddr_o_src = WriteAddrSrcIptrSlot;
                    wr_addr_o   <= (ENABLE_OBSERVATION != 0) ? (wptr - 32'd4) : 32'd0;
                    wb_ram_wdata_o_src = WriteDataSrcSuccessor;
                    wr_data_o   <= (ENABLE_OBSERVATION != 0) ? (exe_next) : 32'd0;
                    status_reg[1] <= 1'b1;                   // GotoSNP
                    oreg_tmp_src = OregSrcClear;
                    insn_first <= 1'b1;
                    retire_valid_r <= 1'b1;
                    trace_pc_o  <= (ENABLE_OBSERVATION != 0) ? (insn_pc) : 32'd0;
                    retire_metadata(exe_fn, exe_op);
                    trace_a_o   <= (ENABLE_OBSERVATION != 0) ? (areg) : 32'd0; trace_b_o <= (ENABLE_OBSERVATION != 0) ? (TIME_NOT_SET) : 32'd0;
                    trace_c_o   <= (ENABLE_OBSERVATION != 0) ? (creg) : 32'd0; trace_wptr_o <= (ENABLE_OBSERVATION != 0) ? (wptr) : 32'd0;
                    ibyte <= ibyte + 2'd1;
                    if (ibyte == 2'd3) begin
                        fetch_addr_wb_source = FetchSrcNextWord;
                        fetch_ibyte <= 2'd0;
                        state       <= StFetch;
                    end else begin
                        state <= StDecode;
                    end
                end

                StTaltwt4: begin
                    a_wb_source = ASrcReadData;                     // A := deadline
                    if (later_than(clk_now, body_rdata)) begin
                        // fired: mark ready with the fire time
                        state <= StTaltwt5;
                    end else begin
                        // not fired: (re-)queue with deadline + 1
                        ins_time <= body_rdata + 32'd1;
                        wb_rd_addr_src = ReadAddrSrcTimerHead;
                        state    <= StInsA;
                    end
                end

                StTaltwt5: begin
                    ram_wr_o    <= 1'b1;  wr_valid_o <= (ENABLE_OBSERVATION != 0) ? (1'b1) : 1'd0;
                    wb_ram_waddr_o_src = WriteAddrSrcStateSlot;
                    wr_addr_o   <= (ENABLE_OBSERVATION != 0) ? (wptr - 32'd12) : 32'd0;
                    wb_ram_wdata_o_src = WriteDataSrcReady;
                    wr_data_o   <= (ENABLE_OBSERVATION != 0) ? (READY_P) : 32'd0;
                    state       <= StTaltwt6;
                end

                StTaltwt6: begin
                    ram_wr_o    <= 1'b1;  wr_valid_o <= (ENABLE_OBSERVATION != 0) ? (1'b1) : 1'd0;
                    wb_ram_waddr_o_src = WriteAddrSrcTlinkSlot;
                    wr_addr_o   <= (ENABLE_OBSERVATION != 0) ? (wptr - 32'd20) : 32'd0;
                    wb_ram_wdata_o_src = WriteDataSrcClock;
                    wr_data_o   <= (ENABLE_OBSERVATION != 0) ? (clk_now) : 32'd0;
                    oreg_tmp_src = OregSrcClear;
                    insn_first <= 1'b1;
                    retire_valid_r <= 1'b1;
                    trace_pc_o  <= (ENABLE_OBSERVATION != 0) ? (insn_pc) : 32'd0;
                    retire_metadata(exe_fn, exe_op);
                    trace_a_o   <= (ENABLE_OBSERVATION != 0) ? (areg) : 32'd0; trace_b_o <= (ENABLE_OBSERVATION != 0) ? (TIME_SET) : 32'd0;
                    trace_c_o   <= (ENABLE_OBSERVATION != 0) ? (creg) : 32'd0; trace_wptr_o <= (ENABLE_OBSERVATION != 0) ? (wptr) : 32'd0;
                    ibyte <= ibyte + 2'd1;
                    if (ibyte == 2'd3) begin
                        fetch_addr_wb_source = FetchSrcNextWord;
                        fetch_ibyte <= 2'd0;
                        state       <= StFetch;
                    end else begin
                        state <= StDecode;
                    end
                end

                // altend: Iptr += the selected guard offset (jump commit,
                // no register changes).
                StAltend2: begin
                    fetch_addr_wb_source = FetchSrcAltTarget;
                    fetch_ibyte <= altend_target[1:0];
                    oreg_tmp_src = OregSrcClear;
                    insn_first <= 1'b1;
                    retire_valid_r <= 1'b1;
                    trace_pc_o  <= (ENABLE_OBSERVATION != 0) ? (insn_pc) : 32'd0;
                    retire_metadata(exe_fn, exe_op);
                    trace_a_o   <= (ENABLE_OBSERVATION != 0) ? (areg) : 32'd0; trace_b_o <= (ENABLE_OBSERVATION != 0) ? (breg) : 32'd0; trace_c_o <= (ENABLE_OBSERVATION != 0) ? (creg) : 32'd0;
                    trace_wptr_o<= (ENABLE_OBSERVATION != 0) ? (wptr) : 32'd0;
                    state <= StFetch;
                end

                // diss continued: the selection word decides whether this
                // guard was the selected one (B := C in both paths).
                StDiss2: begin
                    if (body_rdata == NONE_SELECTED) begin
                        // selected: store the guard offset, A := 1
                        ram_wr_o    <= 1'b1;  wr_valid_o <= (ENABLE_OBSERVATION != 0) ? (1'b1) : 1'd0;
                        wb_ram_waddr_o_src = WriteAddrSrcWptr;
                        wr_addr_o   <= (ENABLE_OBSERVATION != 0) ? (wptr) : 32'd0;
                        wb_ram_wdata_o_src = WriteDataSrcAreg;
                        wr_data_o   <= (ENABLE_OBSERVATION != 0) ? (areg) : 32'd0;
                        a_wb_source = ASrcOne;
                        trace_a_o <= (ENABLE_OBSERVATION != 0) ? (32'd1) : 32'd0;
                    end else begin
                        a_wb_source = ASrcZero;
                        trace_a_o <= 32'd0;
                    end
                    breg_wb_source = BSrcCreg;
                    trace_b_o <= (ENABLE_OBSERVATION != 0) ? (creg) : 32'd0;
                    oreg_tmp_src = OregSrcClear;
                    insn_first <= 1'b1;
                    retire_valid_r <= 1'b1;
                    trace_pc_o  <= (ENABLE_OBSERVATION != 0) ? (insn_pc) : 32'd0;
                    retire_metadata(exe_fn, exe_op);
                    trace_c_o   <= (ENABLE_OBSERVATION != 0) ? (creg) : 32'd0; trace_wptr_o <= (ENABLE_OBSERVATION != 0) ? (wptr) : 32'd0;
                    ibyte <= ibyte + 2'd1;
                    if (ibyte == 2'd3) begin
                        fetch_addr_wb_source = FetchSrcNextWord;
                        fetch_ibyte <= 2'd0;
                        state       <= StFetch;
                    end else begin
                        state <= StDecode;
                    end
                end

                // dist continued: TLink.s picks the path. TimeNotSet means
                // the guard never fired (A := 0); TimeSet compares the fire
                // time against the deadline in C; a queue link would need
                // channel wake-up machinery (Phase 4).
                StDist2: begin
                    if (body_rdata == TIME_NOT_SET) begin
                        a_wb_source = ASrcZero;
                        trace_a_o <= 32'd0;
                        oreg_tmp_src = OregSrcClear;
                        insn_first <= 1'b1;
                        retire_valid_r <= 1'b1;
                        trace_pc_o  <= (ENABLE_OBSERVATION != 0) ? (insn_pc) : 32'd0;
                        retire_metadata(exe_fn, exe_op);
                        trace_b_o   <= (ENABLE_OBSERVATION != 0) ? (breg) : 32'd0; trace_c_o <= (ENABLE_OBSERVATION != 0) ? (creg) : 32'd0;
                        trace_wptr_o<= (ENABLE_OBSERVATION != 0) ? (wptr) : 32'd0;
                        ibyte <= ibyte + 2'd1;
                        if (ibyte == 2'd3) begin
                            fetch_addr_wb_source = FetchSrcNextWord;
                            fetch_ibyte <= 2'd0;
                            state       <= StFetch;
                        end else begin
                            state <= StDecode;
                        end
                    end else if (body_rdata == TIME_SET) begin
                        wb_rd_addr_src = ReadAddrSrcLinkSlot;
                        state   <= StDist3;
                    end else begin
                        // TLink.s is a real queue link (or NotProcess.p when
                        // this process is the queue tail): remove Wptr from
                        // the timer queue (t414b.occ DeleteFirstStep ->
                        // DeleteMiddleStep* -> DeleteFinalStep). Disarm the
                        // queue while the walk runs (TEnabled := FALSE).
                        if (TIMER_WALK_INTERRUPTIBLE) begin
                            status_reg[4] <= 1'b1;
                            timer_live_r <= 1'b1;
                        end
                        if (pri) ten1_r <= 1'b0; else ten0_r <= 1'b0;
                        del_prev <= TIMER_BASE + {29'b0, pri, 2'b00};
                        wb_rd_addr_src = ReadAddrSrcTimerHead;
                        state    <= StDistD1;
                    end
                end

                // dist delete walk: rd_addr's value arrived (the candidate
                // node). If it is Wptr, unlink it; else step to its TLink.s.
                StDistD1: begin
                    if (body_rdata == wptr) begin
                        wb_rd_addr_src = ReadAddrSrcTimeSlot;    // successor = Wptr.TLink
                        state   <= StDistD2;
                    end else begin
                        if (TIMER_WALK_INTERRUPTIBLE && pri) begin
                            // o.dist clears A after DeleteFirstStep before
                            // the main loop can accept a high-priority wake.
                            a_wb_source = ASrcZero;
                            breg_wb_source = BSrcDeletePrevious;
                            creg_wb_source = CSrcReadData;
                            state <= StTimerYield;
                        end else begin
                            del_prev <= body_rdata - 32'd16;
                            wb_rd_addr_src = ReadAddrSrcHeadTime;
                            state <= StDistD1;
                        end
                    end
                end

                // Wptr.TLink.s arrived: remember the successor and unlink by
                // writing it into the previous link word (mem[del_prev]).
                StDistD2: begin
                    del_sub     <= body_rdata;
                    ram_wr_o    <= 1'b1;  wr_valid_o <= (ENABLE_OBSERVATION != 0) ? (1'b1) : 1'd0;
                    wb_ram_waddr_o_src = WriteAddrSrcDeletePrevious;
                    wr_addr_o   <= (ENABLE_OBSERVATION != 0) ? (del_prev) : 32'd0;
                    wb_ram_wdata_o_src = WriteDataSrcReadData;
                    wr_data_o   <= (ENABLE_OBSERVATION != 0) ? (body_rdata) : 32'd0;
                    state       <= StDistD3;
                end

                // Wptr.TLink.s := TimeNotSet.p, then read the new head.
                StDistD3: begin
                    ram_wr_o    <= 1'b1;  wr_valid_o <= (ENABLE_OBSERVATION != 0) ? (1'b1) : 1'd0;
                    wb_ram_waddr_o_src = WriteAddrSrcTimeSlot;
                    wr_addr_o   <= (ENABLE_OBSERVATION != 0) ? (wptr - 32'd16) : 32'd0;
                    wb_ram_wdata_o_src = WriteDataSrcTimeNotSet;
                    wr_data_o   <= (ENABLE_OBSERVATION != 0) ? (TIME_NOT_SET) : 32'd0;
                    wb_rd_addr_src = ReadAddrSrcTimerHead;
                    state       <= StDistD4;
                end

                // New head arrived. If the queue is non-empty re-arm
                // TEnabled and read the head's Time.s; else commit directly.
                StDistD4: begin
                    del_head <= body_rdata;
                    if (body_rdata != NOT_PROCESS) begin
                        wb_rd_addr_src = ReadAddrSrcReadTime;      // head Time.s
                        state   <= StDistD5;
                    end else begin
                        if (pri) ten1_r <= 1'b0; else ten0_r <= 1'b0;
                        if (TIMER_WALK_INTERRUPTIBLE) begin
                            status_reg[4] <= 1'b0;
                            timer_live_r <= 1'b0;
                        end
                        a_wb_source = ASrcZero; breg_wb_source = BSrcReadData; creg_wb_source = CSrcDeleteNext;
                        trace_a_o <= 32'd0; trace_b_o <= (ENABLE_OBSERVATION != 0) ? (body_rdata) : 32'd0;
                        trace_c_o <= (ENABLE_OBSERVATION != 0) ? (del_sub) : 32'd0;
                        oreg_tmp_src = OregSrcClear;
                        insn_first <= 1'b1;
                        retire_valid_r <= 1'b1;
                        trace_pc_o  <= (ENABLE_OBSERVATION != 0) ? (insn_pc) : 32'd0;
                        retire_metadata(exe_fn, exe_op);
                        trace_wptr_o<= (ENABLE_OBSERVATION != 0) ? (wptr) : 32'd0;
                        ibyte <= ibyte + 2'd1;
                        if (ibyte == 2'd3) begin
                            fetch_addr_wb_source = FetchSrcNextWord;
                            fetch_ibyte <= 2'd0;
                            state       <= StFetch;
                        end else begin
                            state <= StDecode;
                        end
                    end
                end

                // Head Time.s arrived: re-arm the queue and commit.
                StDistD5: begin
                    if (TIMER_WALK_INTERRUPTIBLE) begin
                        status_reg[4] <= 1'b0;
                        timer_live_r <= 1'b0;
                    end
                    if (pri) begin tnext1_r <= body_rdata; ten1_r <= 1'b1; end
                    else     begin tnext0_r <= body_rdata; ten0_r <= 1'b1; end
                    a_wb_source = ASrcZero; breg_wb_source = BSrcDeleteHead; creg_wb_source = CSrcDeleteNext;
                    trace_a_o <= 32'd0; trace_b_o <= (ENABLE_OBSERVATION != 0) ? (del_head) : 32'd0;
                    trace_c_o <= (ENABLE_OBSERVATION != 0) ? (del_sub) : 32'd0;
                    oreg_tmp_src = OregSrcClear;
                    insn_first <= 1'b1;
                    retire_valid_r <= 1'b1;
                    trace_pc_o  <= (ENABLE_OBSERVATION != 0) ? (insn_pc) : 32'd0;
                    retire_metadata(exe_fn, exe_op);
                    trace_wptr_o<= (ENABLE_OBSERVATION != 0) ? (wptr) : 32'd0;
                    ibyte <= ibyte + 2'd1;
                    if (ibyte == 2'd3) begin
                        fetch_addr_wb_source = FetchSrcNextWord;
                        fetch_ibyte <= 2'd0;
                        state       <= StFetch;
                    end else begin
                        state <= StDecode;
                    end
                end

                StDist3: begin
                    if (later_than(body_rdata, creg)) begin
                        // fired: check the selection word
                        wb_rd_addr_src = ReadAddrSrcWptr;
                        state   <= StDist4;
                    end else begin
                        a_wb_source = ASrcZero;
                        trace_a_o <= 32'd0;
                        oreg_tmp_src = OregSrcClear;
                        insn_first <= 1'b1;
                        retire_valid_r <= 1'b1;
                        trace_pc_o  <= (ENABLE_OBSERVATION != 0) ? (insn_pc) : 32'd0;
                        retire_metadata(exe_fn, exe_op);
                        trace_b_o   <= (ENABLE_OBSERVATION != 0) ? (breg) : 32'd0; trace_c_o <= (ENABLE_OBSERVATION != 0) ? (creg) : 32'd0;
                        trace_wptr_o<= (ENABLE_OBSERVATION != 0) ? (wptr) : 32'd0;
                        ibyte <= ibyte + 2'd1;
                        if (ibyte == 2'd3) begin
                            fetch_addr_wb_source = FetchSrcNextWord;
                            fetch_ibyte <= 2'd0;
                            state       <= StFetch;
                        end else begin
                            state <= StDecode;
                        end
                    end
                end

                StDist4: begin
                    if (body_rdata == NONE_SELECTED) begin
                        // this guard was selected: store the offset, A := 1
                        ram_wr_o    <= 1'b1;  wr_valid_o <= (ENABLE_OBSERVATION != 0) ? (1'b1) : 1'd0;
                        wb_ram_waddr_o_src = WriteAddrSrcWptr;
                        wr_addr_o   <= (ENABLE_OBSERVATION != 0) ? (wptr) : 32'd0;
                        wb_ram_wdata_o_src = WriteDataSrcAreg;
                        wr_data_o   <= (ENABLE_OBSERVATION != 0) ? (areg) : 32'd0;
                        a_wb_source = ASrcOne;
                        trace_a_o <= (ENABLE_OBSERVATION != 0) ? (32'd1) : 32'd0;
                    end else begin
                        a_wb_source = ASrcZero;
                        trace_a_o <= 32'd0;
                    end
                    oreg_tmp_src = OregSrcClear;
                    insn_first <= 1'b1;
                    retire_valid_r <= 1'b1;
                    trace_pc_o  <= (ENABLE_OBSERVATION != 0) ? (insn_pc) : 32'd0;
                    retire_metadata(exe_fn, exe_op);
                    trace_b_o   <= (ENABLE_OBSERVATION != 0) ? (breg) : 32'd0; trace_c_o <= (ENABLE_OBSERVATION != 0) ? (creg) : 32'd0;
                    trace_wptr_o<= (ENABLE_OBSERVATION != 0) ? (wptr) : 32'd0;
                    ibyte <= ibyte + 2'd1;
                    if (ibyte == 2'd3) begin
                        fetch_addr_wb_source = FetchSrcNextWord;
                        fetch_ibyte <= 2'd0;
                        state       <= StFetch;
                    end else begin
                        state <= StDecode;
                    end
                end

                // enbt continued: TLink.s says whether a deadline is queued.
                StEnbt2: begin
                    if (body_rdata == TIME_NOT_SET) begin
                        state <= StEnbt3;                    // first enable
                    end else if (body_rdata == TIME_SET) begin
                        wb_rd_addr_src = ReadAddrSrcLinkSlot;
                        state   <= StEnbt5;                  // tighten?
                    end else begin
                        state <= StError;                    // queued: Phase 4
                    end
                end

                StEnbt3: begin
                    ram_wr_o    <= 1'b1;  wr_valid_o <= (ENABLE_OBSERVATION != 0) ? (1'b1) : 1'd0;
                    wb_ram_waddr_o_src = WriteAddrSrcTimeSlot;
                    wr_addr_o   <= (ENABLE_OBSERVATION != 0) ? (wptr - 32'd16) : 32'd0;
                    wb_ram_wdata_o_src = WriteDataSrcTimeSet;
                    wr_data_o   <= (ENABLE_OBSERVATION != 0) ? (TIME_SET) : 32'd0;
                    state       <= StEnbt4;
                end

                StEnbt4: begin
                    ram_wr_o    <= 1'b1;  wr_valid_o <= (ENABLE_OBSERVATION != 0) ? (1'b1) : 1'd0;
                    wb_ram_waddr_o_src = WriteAddrSrcTlinkSlot;
                    wr_addr_o   <= (ENABLE_OBSERVATION != 0) ? (wptr - 32'd20) : 32'd0;
                    wb_ram_wdata_o_src = WriteDataSrcBreg;                     // deadline
                    wr_data_o   <= (ENABLE_OBSERVATION != 0) ? (breg) : 32'd0;
                    breg_wb_source = BSrcCreg;                            // B := C
                    trace_b_o <= (ENABLE_OBSERVATION != 0) ? (creg) : 32'd0;
                    oreg_tmp_src = OregSrcClear;
                    insn_first <= 1'b1;
                    retire_valid_r <= 1'b1;
                    trace_pc_o  <= (ENABLE_OBSERVATION != 0) ? (insn_pc) : 32'd0;
                    retire_metadata(exe_fn, exe_op);
                    trace_a_o   <= (ENABLE_OBSERVATION != 0) ? (areg) : 32'd0; trace_c_o <= (ENABLE_OBSERVATION != 0) ? (creg) : 32'd0;
                    trace_wptr_o<= (ENABLE_OBSERVATION != 0) ? (wptr) : 32'd0;
                    ibyte <= ibyte + 2'd1;
                    if (ibyte == 2'd3) begin
                        fetch_addr_wb_source = FetchSrcNextWord;
                        fetch_ibyte <= 2'd0;
                        state       <= StFetch;
                    end else begin
                        state <= StDecode;
                    end
                end

                StEnbt5: begin
                    // keep the earliest deadline
                    if (later_than(body_rdata, breg)) begin
                        state <= StEnbt6;
                    end else begin
                        breg_wb_source = BSrcCreg;
                        trace_b_o <= (ENABLE_OBSERVATION != 0) ? (creg) : 32'd0;
                        oreg_tmp_src = OregSrcClear;
                        insn_first <= 1'b1;
                        retire_valid_r <= 1'b1;
                        trace_pc_o  <= (ENABLE_OBSERVATION != 0) ? (insn_pc) : 32'd0;
                        retire_metadata(exe_fn, exe_op);
                        trace_a_o   <= (ENABLE_OBSERVATION != 0) ? (areg) : 32'd0; trace_c_o <= (ENABLE_OBSERVATION != 0) ? (creg) : 32'd0;
                        trace_wptr_o<= (ENABLE_OBSERVATION != 0) ? (wptr) : 32'd0;
                        ibyte <= ibyte + 2'd1;
                        if (ibyte == 2'd3) begin
                            fetch_addr_wb_source = FetchSrcNextWord;
                            fetch_ibyte <= 2'd0;
                            state       <= StFetch;
                        end else begin
                            state <= StDecode;
                        end
                    end
                end

                StEnbt6: begin
                    ram_wr_o    <= 1'b1;  wr_valid_o <= (ENABLE_OBSERVATION != 0) ? (1'b1) : 1'd0;
                    wb_ram_waddr_o_src = WriteAddrSrcTlinkSlot;
                    wr_addr_o   <= (ENABLE_OBSERVATION != 0) ? (wptr - 32'd20) : 32'd0;
                    wb_ram_wdata_o_src = WriteDataSrcBreg;                     // new deadline
                    wr_data_o   <= (ENABLE_OBSERVATION != 0) ? (breg) : 32'd0;
                    breg_wb_source = BSrcCreg;                            // B := C
                    trace_b_o <= (ENABLE_OBSERVATION != 0) ? (creg) : 32'd0;
                    oreg_tmp_src = OregSrcClear;
                    insn_first <= 1'b1;
                    retire_valid_r <= 1'b1;
                    trace_pc_o  <= (ENABLE_OBSERVATION != 0) ? (insn_pc) : 32'd0;
                    retire_metadata(exe_fn, exe_op);
                    trace_a_o   <= (ENABLE_OBSERVATION != 0) ? (areg) : 32'd0; trace_c_o <= (ENABLE_OBSERVATION != 0) ? (creg) : 32'd0;
                    trace_wptr_o<= (ENABLE_OBSERVATION != 0) ? (wptr) : 32'd0;
                    ibyte <= ibyte + 2'd1;
                    if (ibyte == 2'd3) begin
                        fetch_addr_wb_source = FetchSrcNextWord;
                        fetch_ibyte <= 2'd0;
                        state       <= StFetch;
                    end else begin
                        state <= StDecode;
                    end
                end

                // ------------------------------------------------------
                // testhardchan (undocumented test group; INCLUDE_TEST_OPS).
                // Three cycles per the appendix's "Processor Cycles 3": the
                // selected channel's DBuff is read (StThc2) and BReg is pushed
                // into CountReg through the engine's channel-stack port while
                // Ptr->DBuff and Count->Ptr shift down. The trace records the
                // single committed instruction (A := old DBuff, B := C).
                StThc0: begin
                    state <= StThc1;
                end
                StThc1: begin
                    state <= StThc2;
                end
                StThc2: begin
                    a_wb_source = ASrcChannelBuffer;   // old DBuffReg -> A
                    breg_wb_source = BSrcCreg;               // B := C (C unchanged)
                    oreg_tmp_src = OregSrcClear;
                    insn_first <= 1'b1;
                    retire_valid_r <= 1'b1;
                    trace_pc_o  <= (ENABLE_OBSERVATION != 0) ? (insn_pc) : 32'd0;
                    retire_metadata(exe_fn, exe_op);
                    trace_a_o   <= (ENABLE_OBSERVATION != 0) ? (testchan_dbuff_i) : 32'd0;
                    trace_b_o   <= (ENABLE_OBSERVATION != 0) ? (creg) : 32'd0;
                    trace_c_o   <= (ENABLE_OBSERVATION != 0) ? (creg) : 32'd0;
                    trace_wptr_o<= (ENABLE_OBSERVATION != 0) ? (wptr) : 32'd0;
                    ibyte <= ibyte + 2'd1;
                    if (ibyte == 2'd3) begin
                        fetch_addr_wb_source = FetchSrcNextWord;
                        fetch_ibyte <= 2'd0;
                        state       <= StFetch;
                    end else begin
                        state <= StDecode;
                    end
                end

                // idle: the scheduler found nothing runnable and no timer
                // queues are pending; stay halted (Phase 4 adds event
                // wake-ups from links).
                StHalt: begin
                    state <= StHalt;
                end

                // N inclusive microwords put the checkpoint execution on
                // D(N-1). MOVE follows this exit by one edge; timer read by two.
                StSchedResumePad: begin
                    if ({1'b0, sched_elapsed_r} +
                        (sched_resume_r == 2'd1 ? 7'd3 : 7'd4) >=
                        {1'b0, sched_target_r}) begin
                        sched_emit_retirement(sched_retire_pending_r);
                        if (sched_point_r && (sched_analyse_r || analyse_i)) begin
                            state <= StHalt;
                        end else begin
                            state <= sched_resume_next_r;
                            sched_move_entry_r <= sched_resume_r == 2'd1;
                        end
                        sched_resume_r <= 2'd0;
                    end
                end

                StSchedIdlePad: begin
                    if ({1'b0, sched_elapsed_r} + 7'd1 >= {1'b0, sched_target_r}) begin
                        sched_emit_retirement(sched_retire_pending_r);
                        state <= sched_idle_next_r;
                    end
                end

                // start (0x1FF): the soft-reset hold. This state is only
                // entered for the one cycle in which start_rst_r is high, so
                // the reset branch above (rst_i || start_rst_r) fires on the
                // next edge and this body is never reached with start_rst_r
                // low. Keep it as a defensive hold (never an error).
                StStart: begin
                    start_rst_r <= 1'b1;
                    state       <= StStart;
                end

                // ------------------------------------------------------
                default: state <= StError;
            endcase

            // ------------------------------------------------------------------
            // Fetch-ahead adoption (pipelined-core M1/M2). This centralises the
            // word-boundary decision so every sequential commit site is
            // uniform: on the cycle a *register* instruction commits its
            // word's last byte, or a sequential *memory* op (ldl/ldnl/stl/stnl)
            // completes its word's last byte, and the fetch-ahead buffer
            // already holds the successor word, load it and stay in StDecode
            // (skipping the two StFetch memory cycles). Placing it after the
            // case lets the nonblocking assignment override the site's
            // `state <= StFetch`. It fires only for a sequential decode (no
            // store, no redirect and no multi-cycle routing), so branches and
            // stores fall back to the ordinary StFetch path; ibase/ibyte/
            // insn_first bookkeeping set by the site is preserved, and the
            // pipelined register reads (pc_now/next_now) see the new ibase on
            // the next cycle.
            if (sequential_fetch_adopt) begin
                ireg     <= (pf_valid && (pf_addr == pf_next_addr)) ? pf_word : rdata_xfer;
                iword_dirty_r <= 1'b0;
                ibase_tmp_src = IbaseSrcPrefetchNext;
                ibyte    <= 2'd0;
                pf_valid <= 1'b0;
                state    <= StDecode;
            end
            end   // if (body_en)
        end

        // Commit each original registered bus value once. Source IDs were
        // selected with the original condition/order; RHS registers still
        // have their pre-edge values because all functional updates are NBAs.
        case (wb_rd_addr_src)
            ReadAddrSrcZero: rd_addr <= 32'h0;
            ReadAddrSrcBreakBank: rd_addr <= MEM_START + (pri ? 32'd8 : 32'd0);
            ReadAddrSrcLocal: rd_addr <= a_local;
            ReadAddrSrcNonlocal: rd_addr <= a_nonloc;
            ReadAddrSrcFpMemory: rd_addr <= fp_decode_addr;
            ReadAddrSrcWptr: rd_addr <= wptr;
            ReadAddrSrcAreg: rd_addr <= areg;
            ReadAddrSrcMove2dBase: rd_addr <= m2d_base;
            ReadAddrSrcAregNext: rd_addr <= areg + 32'd4;
            ReadAddrSrcBregNext: rd_addr <= breg + 32'd4;
            ReadAddrSrcAregIptr: rd_addr <= (areg & 32'hFFFFFFFE) - 32'd4;
            ReadAddrSrcTimerHead: rd_addr <= TIMER_BASE + {29'b0, pri, 2'b00};
            ReadAddrSrcStateSlot: rd_addr <= wptr - 32'd12;
            ReadAddrSrcTimeSlot: rd_addr <= wptr - 32'd16;
            ReadAddrSrcBreg: rd_addr <= breg;
            ReadAddrSrcCreg: rd_addr <= creg;
            ReadAddrSrcFpSecond: rd_addr <= fp_mem_addr_r + 32'd4;
            ReadAddrSrcMove2dSourceStride: rd_addr <= m2d_base + 32'd4;
            ReadAddrSrcMove2dDestStride: rd_addr <= m2d_base + 32'd8;
            ReadAddrSrcPeerState: rd_addr <= (body_rdata & 32'hFFFFFFFE) - 32'd12;
            ReadAddrSrcChannelIptr: rd_addr <= (ch_desc & 32'hFFFFFFFE) - 32'd4;
            ReadAddrSrcBreakIptr: rd_addr <= brk_base + 32'd4;
            ReadAddrSrcHardChannel: rd_addr <= eng_is_event ? EVENT_WORD : PORT_BASE + {27'b0, eng_hc, 2'b00};
            ReadAddrSrcSaveBase: rd_addr <= SAVE_BASE;
            ReadAddrSrcHighFrontIptr: rd_addr <= (fptr0 & 32'hFFFFFFFE) - 32'd4;
            ReadAddrSrcHighFrontLink: rd_addr <= fptr0 - 32'd8;
            ReadAddrSrcLowFrontIptr: rd_addr <= (fptr1 & 32'hFFFFFFFE) - 32'd4;
            ReadAddrSrcLowFrontLink: rd_addr <= fptr1 - 32'd8;
            ReadAddrSrcIptrSlot: rd_addr <= wptr - 32'd4;
            ReadAddrSrcSavedIptr: rd_addr <= SAVE_BASE + 32'd4;
            ReadAddrSrcSavedNext: rd_addr <= SAVE_BASE + {26'b0, save_cnt + 4'd1, 2'b00};
            ReadAddrSrcNewIptr: rd_addr <= (save_desc & 32'hFFFFFFFE) - 32'd4;
            ReadAddrSrcTimerQueue: rd_addr <= TIMER_BASE + {29'b0, tm_q, 2'b00};
            ReadAddrSrcHeadTime: rd_addr <= body_rdata - 32'd16;
            ReadAddrSrcSecondTime: rd_addr <= tm_second - 32'd20;
            ReadAddrSrcHeadState: rd_addr <= tm_front - 32'd12;
            ReadAddrSrcHeadIptr: rd_addr <= (tm_front & 32'hFFFFFFFE) - 32'd4;
            ReadAddrSrcCregTime: rd_addr <= creg - 32'd16;
            ReadAddrSrcLinkSlot: rd_addr <= wptr - 32'd20;
            ReadAddrSrcReadTime: rd_addr <= body_rdata - 32'd20;
            ReadAddrSrcInsertNextTime: rd_addr <= ins_subsequent - 32'd16;
            default: begin
                // synthesis translate_off
`ifndef SYNTHESIS
                if (wb_rd_addr_src !== ReadAddrSrcHold) begin
                    $display("invalid core writeback source: wb_rd_addr_src=%h", wb_rd_addr_src);
                    $stop;
                end
`endif
                // synthesis translate_on
            end
        endcase
        case (wb_ram_waddr_o_src)
            WriteAddrSrcZero: ram_waddr_o <= 32'h0;
            WriteAddrSrcLocal: ram_waddr_o <= a_local;
            WriteAddrSrcNonlocal: ram_waddr_o <= a_nonloc;
            WriteAddrSrcIptrSlot: ram_waddr_o <= wptr - 32'd4;
            WriteAddrSrcAreg: ram_waddr_o <= areg;
            WriteAddrSrcAregWord: ram_waddr_o <= areg & 32'hFFFFFFFC;
            WriteAddrSrcAregPrevious: ram_waddr_o <= areg - 32'd4;
            WriteAddrSrcHighBackLink: ram_waddr_o <= bptr0 - 32'd8;
            WriteAddrSrcLowBackLink: ram_waddr_o <= bptr1 - 32'd8;
            WriteAddrSrcStateSlot: ram_waddr_o <= wptr - 32'd12;
            WriteAddrSrcWptr: ram_waddr_o <= wptr;
            WriteAddrSrcAregNext: ram_waddr_o <= areg + 32'd4;
            WriteAddrSrcBregNext: ram_waddr_o <= breg + 32'd4;
            WriteAddrSrcBreg: ram_waddr_o <= breg;
            WriteAddrSrcMoveWord: ram_waddr_o <= mv_dst & 32'hFFFFFFFC;
            WriteAddrSrcMove2dBase: ram_waddr_o <= m2d_base;
            WriteAddrSrcMove2dSourceStride: ram_waddr_o <= m2d_base + 32'd4;
            WriteAddrSrcMove2dDestStride: ram_waddr_o <= m2d_base + 32'd8;
            WriteAddrSrcMove2dWord: ram_waddr_o <= m2d_dst & 32'hFFFFFFFC;
            WriteAddrSrcChannelState: ram_waddr_o <= (ch_desc & 32'hFFFFFFFE) - 32'd12;
            WriteAddrSrcCreg: ram_waddr_o <= creg;
            WriteAddrSrcHardChannel: ram_waddr_o <= hard_chan_addr;
            WriteAddrSrcBreakWptr: ram_waddr_o <= brk_base;
            WriteAddrSrcBreakIptr: ram_waddr_o <= brk_base + 32'd4;
            WriteAddrSrcEngineChannel: ram_waddr_o <= eng_is_event ? EVENT_WORD : PORT_BASE + {27'b0, eng_hc, 2'b00};
            WriteAddrSrcEngineState: ram_waddr_o <= (eng_proc & 32'hFFFFFFFE) - 32'd12;
            WriteAddrSrcFpSecond: ram_waddr_o <= fp_mem_addr_r + 32'd4;
            WriteAddrSrcLinkSlot: ram_waddr_o <= wptr - 32'd8;
            WriteAddrSrcTimeSlot: ram_waddr_o <= wptr - 32'd16;
            WriteAddrSrcSaveSlot: ram_waddr_o <= SAVE_BASE + {26'b0, save_cnt, 2'b00};
            WriteAddrSrcHeadTlink: ram_waddr_o <= tm_front - 32'd16;
            WriteAddrSrcTimerHead: ram_waddr_o <= TIMER_BASE + {29'b0, tm_q, 2'b00};
            WriteAddrSrcHeadState: ram_waddr_o <= tm_front - 32'd12;
            WriteAddrSrcTlinkSlot: ram_waddr_o <= wptr - 32'd20;
            WriteAddrSrcInsertPrevious: ram_waddr_o <= ins_prev_addr;
            WriteAddrSrcDeletePrevious: ram_waddr_o <= del_prev;
            default: begin
                // synthesis translate_off
`ifndef SYNTHESIS
                if (wb_ram_waddr_o_src !== WriteAddrSrcHold) begin
                    $display("invalid core writeback source: wb_ram_waddr_o_src=%h", wb_ram_waddr_o_src);
                    $stop;
                end
`endif
                // synthesis translate_on
            end
        endcase
        case (wb_ram_wdata_o_src)
            WriteDataSrcZero: ram_wdata_o <= 32'h0;
            WriteDataSrcAreg: ram_wdata_o <= areg;
            WriteDataSrcBreg: ram_wdata_o <= breg;
            WriteDataSrcCreg: ram_wdata_o <= creg;
            WriteDataSrcFpLow: ram_wdata_o <= (op_now == SEC_FPSTNLI32) ? fp_convert_result[31:0] : fp_fa[31:0];
            WriteDataSrcByteLane: ram_wdata_o <= breg << (8 * areg[1:0]);
            WriteDataSrcStartIptr: ram_wdata_o <= next_now + breg;
            WriteDataSrcAregWorkspace: ram_wdata_o <= areg & 32'hFFFFFFFE;
            WriteDataSrcNextIptr: ram_wdata_o <= next_now;
            WriteDataSrcEnabling: ram_wdata_o <= ENABLING_P;
            WriteDataSrcNoSelection: ram_wdata_o <= NONE_SELECTED;
            WriteDataSrcReady: ram_wdata_o <= READY_P;
            WriteDataSrcDecrement: ram_wdata_o <= body_rdata - 32'd1;
            WriteDataSrcIncrement: ram_wdata_o <= body_rdata + 32'd1;
            WriteDataSrcMoveByte: ram_wdata_o <= {24'h0, mv_byte} << (8 * mv_dst[1:0]);
            WriteDataSrcMove2dByte: ram_wdata_o <= {24'h0, m2d_byte} << (8 * m2d_dst[1:0]);
            WriteDataSrcSliceIptr: ram_wdata_o <= ts_lend ? lend_target : tgt_now;
            WriteDataSrcWorkspace: ram_wdata_o <= wptr & 32'hFFFFFFFE;
            WriteDataSrcNotProcess: ram_wdata_o <= NOT_PROCESS;
            WriteDataSrcDescriptor: ram_wdata_o <= wdesc;
            WriteDataSrcSuccessor: ram_wdata_o <= exe_next;
            WriteDataSrcChannelWorkspace: ram_wdata_o <= ch_desc & 32'hFFFFFFFE;
            WriteDataSrcFrontQueue: ram_wdata_o <= (exe_op == SEC_SAVEH) ? fptr0 : fptr1;
            WriteDataSrcBackQueue: ram_wdata_o <= (exe_op == SEC_SAVEH) ? bptr0 : bptr1;
            WriteDataSrcWptr: ram_wdata_o <= wptr;
            WriteDataSrcFpHigh: ram_wdata_o <= fp_fa[63:32];
            WriteDataSrcSavedContext: ram_wdata_o <= sched_save_data;
            WriteDataSrcTimeSet: ram_wdata_o <= TIME_SET;
            WriteDataSrcSecondTimer: ram_wdata_o <= tm_second;
            WriteDataSrcTimerWorkspace: ram_wdata_o <= tm_front & 32'hFFFFFFFE;
            WriteDataSrcWaiting: ram_wdata_o <= WAITING_P;
            WriteDataSrcInsertTime: ram_wdata_o <= ins_time;
            WriteDataSrcInsertNext: ram_wdata_o <= ins_subsequent;
            WriteDataSrcTimeNotSet: ram_wdata_o <= TIME_NOT_SET;
            WriteDataSrcClock: ram_wdata_o <= clk_now;
            WriteDataSrcReadData: ram_wdata_o <= body_rdata;
            default: begin
                // synthesis translate_off
`ifndef SYNTHESIS
                if (wb_ram_wdata_o_src !== WriteDataSrcHold) begin
                    $display("invalid core writeback source: wb_ram_wdata_o_src=%h", wb_ram_wdata_o_src);
                    $stop;
                end
`endif
                // synthesis translate_on
            end
        endcase
        // One same-edge writeback. Blocking source-ID updates above retain
        // the original last-NBA-wins priority; all source values remain old
        // architectural registers/wires until this nonblocking assignment.
        case (a_wb_source)
            ASrcBreg: areg <= breg;
            ASrcCreg: areg <= creg;
            ASrcResetIptr: areg <= soft_reset_active ? start_iptr_r : (analyse_i ? analyse_iptr_r : 32'h0);
            ASrcFetchByte: areg <= fetch_addr | {30'b0, fetch_ibyte};
            ASrcOperand: areg <= op_now;
            ASrcLocal: areg <= a_local;
            ASrcAdc: areg <= adc_sum[31:0];
            ASrcNonlocal: areg <= areg + (op_now << 2);
            ASrcEqualOperand: areg <= (areg == op_now) ? 32'd1 : 32'd0;
            ASrcIndirectTarget: areg <= next_now + areg;
            ASrcWptr: areg <= wptr;
            ASrcNextIptr: areg <= next_now;
            ASrcOutputLength: areg <= (op_now == SEC_OUTWORD) ? 32'd4 : 32'd1;
            ASrcSecondary: areg <= sec_a;
            ASrcPostnorm: areg <= pn_a;
            ASrcReadByte: areg <= (body_rdata >> (8 * rd_addr[1:0])) & 32'h000000FF;
            ASrcReadData: areg <= body_rdata;
            ASrcSuccessor: areg <= exe_next;
            ASrcShift: areg <= shift_commit_a;
            ASrcPadded: areg <= pad_a_r;
            ASrcCrc: areg <= crc_result;
            ASrcDivide: areg <= div_err_r ? breg : div_q[31:0];
            ASrcLongDivide: areg <= div_err_r ? ((exe_op == SEC_DIVX) ? areg : breg) : ((exe_op == SEC_DIVX) ? (div_sign_q ? -div_q[31:0] : div_q[31:0]) : (div_sign_b ? -div_r : div_r));
            ASrcOne: areg <= 32'd1;
            ASrcMultiplyLow: areg <= mul_product[31:0];
            ASrcFractionMultiply: areg <= fmul_result;
            ASrcZero: areg <= 32'd0;
            ASrcOldChannel: areg <= rst_old;
            ASrcInsertTime: areg <= ins_time;
            ASrcChannelBuffer: areg <= testchan_dbuff_i;
            ASrcFpMemory: areg <= fp_memory_a_source;
            default: begin
                // synthesis translate_off
`ifndef SYNTHESIS
                if (a_wb_source !== ASrcHold) begin
                    $display("invalid core writeback source: a_wb_source=%h", a_wb_source);
                    $stop;
                end
`endif
                // synthesis translate_on
            end
        endcase
        case (breg_wb_source)
            BSrcCreg: breg <= creg;
            BSrcResetWdesc: breg <= soft_reset_active ? start_wdesc_r : (analyse_i ? analyse_wdesc_r : 32'h0);
            BSrcWdesc: breg <= wdesc;
            BSrcAreg: breg <= areg;
            BSrcSecondary: breg <= sec_b;
            BSrcPostnorm: breg <= pn_b;
            BSrcShift: breg <= shift_commit_b;
            BSrcPadded: breg <= pad_b_r;
            BSrcDivide: breg <= div_err_r ? creg : div_r;
            BSrcMultiplyHigh: breg <= mul_product[63:32];
            BSrcMoveTail: breg <= mv_tail_b;
            BSrcReadData: breg <= body_rdata;
            BSrcInsertPrevious: breg <= ins_prev_addr;
            BSrcInsertHead: breg <= ins_head;
            BSrcDeletePrevious: breg <= del_prev;
            BSrcDeleteHead: breg <= del_head;
            default: begin
                // synthesis translate_off
`ifndef SYNTHESIS
                if (breg_wb_source !== BSrcHold) begin
                    $display("invalid core writeback source: breg_wb_source=%h", breg_wb_source);
                    $stop;
                end
`endif
                // synthesis translate_on
            end
        endcase
        case (creg_wb_source)
            CSrcZero: creg <= 32'd0;
            CSrcBootChannel: creg <= boot_c_i;
            CSrcBreg: creg <= breg;
            CSrcWptr: creg <= wptr;
            CSrcSecondary: creg <= sec_c;
            CSrcPostnorm: creg <= pn_c;
            CSrcShift: creg <= shift_commit_c;
            CSrcPadded: creg <= pad_c_r;
            CSrcCrc: creg <= crc_result;
            CSrcDivide: creg <= div_err_r ? creg : div_r;
            CSrcLongDivide: creg <= div_err_r ? creg : ((exe_op == SEC_DIVX) ? div_tail : div_r);
            CSrcMultiplyHigh: creg <= mul_product[63:32];
            CSrcFractionFloor: creg <= fmul_floor;
            CSrcMoveTail: creg <= mv_tail_c;
            CSrcReadData: creg <= body_rdata;
            CSrcInsertNext: creg <= ins_subsequent;
            CSrcDeleteNext: creg <= del_sub;
            default: begin
                // synthesis translate_off
`ifndef SYNTHESIS
                if (creg_wb_source !== CSrcHold) begin
                    $display("invalid core writeback source: creg_wb_source=%h", creg_wb_source);
                    $stop;
                end
`endif
                // synthesis translate_on
            end
        endcase
        case (fetch_addr_wb_source)
            FetchSrcNextWord: fetch_addr <= ibase + 32'd4;
            FetchSrcResetIptr: fetch_addr <= reset_live_iptr & 32'hFFFFFFFC;
            FetchSrcRomEntry: fetch_addr <= ROM_ENTRY & 32'hFFFFFFFC;
            FetchSrcMemStart: fetch_addr <= MEM_START & 32'hFFFFFFFC;
            FetchSrcErrorIptr: fetch_addr <= error_stop_iptr & 32'hFFFFFFFC;
            FetchSrcCurrentWord: fetch_addr <= ibase;
            FetchSrcCurrentPc: fetch_addr <= pc_now & 32'hFFFFFFFC;
            FetchSrcBranchTarget: fetch_addr <= tgt_now & 32'hFFFFFFFC;
            FetchSrcAreg: fetch_addr <= areg & 32'hFFFFFFFC;
            FetchSrcReadData: fetch_addr <= body_rdata & 32'hFFFFFFFC;
            FetchSrcSuccessor: fetch_addr <= exe_next & 32'hFFFFFFFC;
            FetchSrcLoopTarget: fetch_addr <= lend_target & 32'hFFFFFFFC;
            FetchSrcLatchedTarget: fetch_addr <= tgt_latch & 32'hFFFFFFFC;
            FetchSrcPrefetchNext: fetch_addr <= pf_next_addr;
            FetchSrcBreakIptr: fetch_addr <= brk_i & 32'hFFFFFFFC;
            FetchSrcAltTarget: fetch_addr <= altend_target & 32'hFFFFFFFC;
            default: begin
                // synthesis translate_off
`ifndef SYNTHESIS
                if (fetch_addr_wb_source !== FetchSrcHold) begin
                    $display("invalid core writeback source: fetch_addr_wb_source=%h", fetch_addr_wb_source);
                    $stop;
                end
`endif
                // synthesis translate_on
            end
        endcase
        case (wdesc_ptr_src)
            WdescSrcMemStart: wdesc <= MEM_START | 32'h1;
            WdescSrcBootWptr: wdesc <= boot_wptr_i | 32'h1;
            WdescSrcAdjustWorkspace: wdesc <= (wptr + (op_now << 2)) | {31'b0, pri};
            WdescSrcAregSamePriority: wdesc <= areg | {31'b0, pri};
            WdescSrcAreg: wdesc <= areg;
            WdescSrcReturnWorkspace: wdesc <= (wptr + 32'd16) | {31'b0, pri};
            WdescSrcChannel: wdesc <= ch_desc;
            WdescSrcBreakWorkspace: wdesc <= (brk_w & 32'hFFFFFFFE) | {31'b0, pri};
            WdescSrcCallWorkspace: wdesc <= (wptr - 32'd16) | {31'b0, pri};
            WdescSrcIdle: wdesc <= NOT_PROCESS | 32'h1;
            WdescSrcHighFront: wdesc <= fptr0;
            WdescSrcLowFront: wdesc <= fptr1 | 32'h1;
            WdescSrcReadData: wdesc <= body_rdata;
            WdescSrcSavedDescriptor: wdesc <= save_desc;
            WdescSrcAregLow: wdesc <= areg | 32'h1;
            WdescSrcTimerLow: wdesc <= tm_front | 32'h1;
            default: begin
                // synthesis translate_off
`ifndef SYNTHESIS
                if (wdesc_ptr_src !== WdescSrcHold) begin
                    $display("invalid core writeback source: wdesc_ptr_src=%h", wdesc_ptr_src);
                    $stop;
                end
`endif
                // synthesis translate_on
            end
        endcase
        case (mv_src_ptr_src)
            MoveSourceSrcZero: mv_src <= 32'h0;
            MoveSourceSrcCreg: mv_src <= creg;
            MoveSourceSrcByteStep: mv_src <= mv_src + 32'd1;
            MoveSourceSrcWordStep: mv_src <= mv_src + mv_word_step;
            MoveSourceSrcReadData: mv_src <= body_rdata;
            default: begin
                // synthesis translate_off
`ifndef SYNTHESIS
                if (mv_src_ptr_src !== MoveSourceSrcHold) begin
                    $display("invalid core writeback source: mv_src_ptr_src=%h", mv_src_ptr_src);
                    $stop;
                end
`endif
                // synthesis translate_on
            end
        endcase
        case (mv_dst_ptr_src)
            MoveDestSrcZero: mv_dst <= 32'h0;
            MoveDestSrcBreg: mv_dst <= breg;
            MoveDestSrcByteStep: mv_dst <= mv_dst + 32'd1;
            MoveDestSrcWordStep: mv_dst <= mv_dst + mv_word_step;
            MoveDestSrcReadData: mv_dst <= body_rdata;
            MoveDestSrcCreg: mv_dst <= creg;
            default: begin
                // synthesis translate_off
`ifndef SYNTHESIS
                if (mv_dst_ptr_src !== MoveDestSrcHold) begin
                    $display("invalid core writeback source: mv_dst_ptr_src=%h", mv_dst_ptr_src);
                    $stop;
                end
`endif
                // synthesis translate_on
            end
        endcase
        case (fptr0_ptr_src)
            HighFrontSrcEmpty: fptr0 <= NOT_PROCESS;
            HighFrontSrcEnqueueAreg: fptr0 <= (fptr0 == NOT_PROCESS) ? (areg & 32'hFFFFFFFE) : fptr0;
            HighFrontSrcAreg: fptr0 <= areg;
            HighFrontSrcEnqueueChannel: fptr0 <= (fptr0 == NOT_PROCESS) ? (ch_desc & 32'hFFFFFFFE) : fptr0;
            HighFrontSrcReadData: fptr0 <= body_rdata;
            HighFrontSrcEnqueueTimer: fptr0 <= (fptr0 == NOT_PROCESS) ? (tm_front & 32'hFFFFFFFE) : fptr0;
            default: begin
                // synthesis translate_off
`ifndef SYNTHESIS
                if (fptr0_ptr_src !== HighFrontSrcHold) begin
                    $display("invalid core writeback source: fptr0_ptr_src=%h", fptr0_ptr_src);
                    $stop;
                end
`endif
                // synthesis translate_on
            end
        endcase
        case (fptr1_ptr_src)
            LowFrontSrcEmpty: fptr1 <= NOT_PROCESS;
            LowFrontSrcEnqueueAreg: fptr1 <= (fptr1 == NOT_PROCESS) ? (areg & 32'hFFFFFFFE) : fptr1;
            LowFrontSrcAreg: fptr1 <= areg;
            LowFrontSrcEnqueueWptr: fptr1 <= (fptr1 == NOT_PROCESS) ? (wptr & 32'hFFFFFFFE) : fptr1;
            LowFrontSrcEnqueueChannel: fptr1 <= (fptr1 == NOT_PROCESS) ? (ch_desc & 32'hFFFFFFFE) : fptr1;
            LowFrontSrcReadData: fptr1 <= body_rdata;
            LowFrontSrcEnqueueTimer: fptr1 <= (fptr1 == NOT_PROCESS) ? (tm_front & 32'hFFFFFFFE) : fptr1;
            default: begin
                // synthesis translate_off
`ifndef SYNTHESIS
                if (fptr1_ptr_src !== LowFrontSrcHold) begin
                    $display("invalid core writeback source: fptr1_ptr_src=%h", fptr1_ptr_src);
                    $stop;
                end
`endif
                // synthesis translate_on
            end
        endcase
        case (bptr0_ptr_src)
            HighBackSrcEmpty: bptr0 <= NOT_PROCESS;
            HighBackSrcAregWorkspace: bptr0 <= areg & 32'hFFFFFFFE;
            HighBackSrcAreg: bptr0 <= areg;
            HighBackSrcChannelWorkspace: bptr0 <= ch_desc & 32'hFFFFFFFE;
            HighBackSrcTimerWorkspace: bptr0 <= tm_front & 32'hFFFFFFFE;
            default: begin
                // synthesis translate_off
`ifndef SYNTHESIS
                if (bptr0_ptr_src !== HighBackSrcHold) begin
                    $display("invalid core writeback source: bptr0_ptr_src=%h", bptr0_ptr_src);
                    $stop;
                end
`endif
                // synthesis translate_on
            end
        endcase
        case (bptr1_ptr_src)
            LowBackSrcEmpty: bptr1 <= NOT_PROCESS;
            LowBackSrcAregWorkspace: bptr1 <= areg & 32'hFFFFFFFE;
            LowBackSrcAreg: bptr1 <= areg;
            LowBackSrcWorkspace: bptr1 <= wptr & 32'hFFFFFFFE;
            LowBackSrcChannelWorkspace: bptr1 <= ch_desc & 32'hFFFFFFFE;
            LowBackSrcTimerWorkspace: bptr1 <= tm_front & 32'hFFFFFFFE;
            default: begin
                // synthesis translate_off
`ifndef SYNTHESIS
                if (bptr1_ptr_src !== LowBackSrcHold) begin
                    $display("invalid core writeback source: bptr1_ptr_src=%h", bptr1_ptr_src);
                    $stop;
                end
`endif
                // synthesis translate_on
            end
        endcase
        // Architectural sources retain their old values until these NBAs.
        case (oreg_tmp_src)
            OregSrcFpClear: oreg <= 32'd0;
            OregSrcClear: oreg <= 32'h0;
            OregSrcPrefix: oreg <= op_now << 4;
            OregSrcNegativePrefix: oreg <= ~(((op_now << 4) & 32'hFFFFFFFF) | 32'h0000000F);
            default: begin
                // synthesis translate_off
`ifndef SYNTHESIS
                if (oreg_tmp_src !== OregSrcHold) begin
                    $display("invalid core writeback source: oreg_tmp_src=%h", oreg_tmp_src);
                    $stop;
                end
`endif
                // synthesis translate_on
            end
        endcase
        case (exe_op_tmp_src)
            OpcodeSrcZero: exe_op <= 32'h0;
            OpcodeSrcDecoded: exe_op <= op_now;
            OpcodeSrcTimer: exe_op <= timer_op_r;
            default: begin
                // synthesis translate_off
`ifndef SYNTHESIS
                if (exe_op_tmp_src !== OpcodeSrcHold) begin
                    $display("invalid core writeback source: exe_op_tmp_src=%h", exe_op_tmp_src);
                    $stop;
                end
`endif
                // synthesis translate_on
            end
        endcase
        case (ereg_r_tmp_src)
            ESrcZero: ereg_r <= 32'h0;
            ESrcAreg: ereg_r <= areg;
            ESrcChannel: ereg_r <= ch_desc;
            ESrcReadData: ereg_r <= body_rdata;
            default: begin
                // synthesis translate_off
`ifndef SYNTHESIS
                if (ereg_r_tmp_src !== ESrcHold) begin
                    $display("invalid core writeback source: ereg_r_tmp_src=%h", ereg_r_tmp_src);
                    $stop;
                end
`endif
                // synthesis translate_on
            end
        endcase
        case (ch_desc_tmp_src)
            ChannelSrcZero: ch_desc <= 32'h0;
            ChannelSrcEreg: ch_desc <= ereg_r;
            ChannelSrcReadData: ch_desc <= body_rdata;
            ChannelSrcEngineProcess: ch_desc <= eng_proc;
            default: begin
                // synthesis translate_off
`ifndef SYNTHESIS
                if (ch_desc_tmp_src !== ChannelSrcHold) begin
                    $display("invalid core writeback source: ch_desc_tmp_src=%h", ch_desc_tmp_src);
                    $stop;
                end
`endif
                // synthesis translate_on
            end
        endcase
        case (ibase_tmp_src)
            IbaseSrcZero: ibase <= 32'h0;
            IbaseSrcTransaction: ibase <= mem_xaddr;
            IbaseSrcPrefetch: ibase <= pf_addr;
            IbaseSrcFetch: ibase <= fetch_addr;
            IbaseSrcTimerRestore: ibase <= timer_restore_byte & 32'hFFFFFFFC;
            IbaseSrcPrefetchNext: ibase <= pf_next_addr;
            default: begin
                // synthesis translate_off
`ifndef SYNTHESIS
                if (ibase_tmp_src !== IbaseSrcHold) begin
                    $display("invalid core writeback source: ibase_tmp_src=%h", ibase_tmp_src);
                    $stop;
                end
`endif
                // synthesis translate_on
            end
        endcase
        case (pad_a_r_tmp_src)
            PadASrcZero: pad_a_r <= 32'd0;
            PadASrcEqualOperand: pad_a_r <= (areg == op_now) ? 32'd1 : 32'd0;
            PadASrcSecondary: pad_a_r <= sec_a;
            PadASrcShift: pad_a_r <= shift_commit_a;
            PadASrcDivide: pad_a_r <= timed_div_a;
            PadASrcMultiply: pad_a_r <= timed_mul_a;
            default: begin
                // synthesis translate_off
`ifndef SYNTHESIS
                if (pad_a_r_tmp_src !== PadASrcHold) begin
                    $display("invalid core writeback source: pad_a_r_tmp_src=%h", pad_a_r_tmp_src);
                    $stop;
                end
`endif
                // synthesis translate_on
            end
        endcase
        case (pad_b_r_tmp_src)
            PadBSrcZero: pad_b_r <= 32'd0;
            PadBSrcBreg: pad_b_r <= breg;
            PadBSrcSecondary: pad_b_r <= sec_b;
            PadBSrcShift: pad_b_r <= shift_commit_b;
            PadBSrcDivide: pad_b_r <= timed_div_b;
            PadBSrcMultiply: pad_b_r <= timed_mul_b;
            default: begin
                // synthesis translate_off
`ifndef SYNTHESIS
                if (pad_b_r_tmp_src !== PadBSrcHold) begin
                    $display("invalid core writeback source: pad_b_r_tmp_src=%h", pad_b_r_tmp_src);
                    $stop;
                end
`endif
                // synthesis translate_on
            end
        endcase
        case (pad_c_r_tmp_src)
            PadCSrcZero: pad_c_r <= 32'd0;
            PadCSrcCreg: pad_c_r <= creg;
            PadCSrcSecondary: pad_c_r <= sec_c;
            PadCSrcShift: pad_c_r <= shift_commit_c;
            PadCSrcDivide: pad_c_r <= timed_div_c;
            PadCSrcMultiply: pad_c_r <= timed_mul_c;
            default: begin
                // synthesis translate_off
`ifndef SYNTHESIS
                if (pad_c_r_tmp_src !== PadCSrcHold) begin
                    $display("invalid core writeback source: pad_c_r_tmp_src=%h", pad_c_r_tmp_src);
                    $stop;
                end
`endif
                // synthesis translate_on
            end
        endcase
        case (mv_len_tmp_src)
            MoveLengthSrcZero: mv_len <= 32'h0;
            MoveLengthSrcPositiveCount: mv_len <= (~areg[31] & |areg) ? areg : 32'h0;
            MoveLengthSrcByteStep: mv_len <= mv_len - 32'd1;
            MoveLengthSrcWordStep: mv_len <= mv_len - mv_word_step;
            MoveLengthSrcAreg: mv_len <= areg;
            MoveLengthSrcReadData: mv_len <= body_rdata;
            default: begin
                // synthesis translate_off
`ifndef SYNTHESIS
                if (mv_len_tmp_src !== MoveLengthSrcHold) begin
                    $display("invalid core writeback source: mv_len_tmp_src=%h", mv_len_tmp_src);
                    $stop;
                end
`endif
                // synthesis translate_on
            end
        endcase
        case (m2d_src_tmp_src)
            Move2dSourceSrcZero: m2d_src <= 32'h0;
            Move2dSourceSrcWordStep: m2d_src <= m2d_src + 32'd4;
            Move2dSourceSrcNextRow: m2d_src <= m2d_next_row_src;
            Move2dSourceSrcCreg: m2d_src <= creg;
            Move2dSourceSrcByteStep: m2d_src <= m2d_src + 32'd1;
            Move2dSourceSrcReadData: m2d_src <= body_rdata;
            default: begin
                // synthesis translate_off
`ifndef SYNTHESIS
                if (m2d_src_tmp_src !== Move2dSourceSrcHold) begin
                    $display("invalid core writeback source: m2d_src_tmp_src=%h", m2d_src_tmp_src);
                    $stop;
                end
`endif
                // synthesis translate_on
            end
        endcase
        case (m2d_dst_tmp_src)
            Move2dDestSrcZero: m2d_dst <= 32'h0;
            Move2dDestSrcWordStep: m2d_dst <= m2d_dst + 32'd4;
            Move2dDestSrcNextRow: m2d_dst <= m2d_next_row_dst;
            Move2dDestSrcBreg: m2d_dst <= breg;
            Move2dDestSrcByteStep: m2d_dst <= m2d_dst + 32'd1;
            Move2dDestSrcReadData: m2d_dst <= body_rdata;
            default: begin
                // synthesis translate_off
`ifndef SYNTHESIS
                if (m2d_dst_tmp_src !== Move2dDestSrcHold) begin
                    $display("invalid core writeback source: m2d_dst_tmp_src=%h", m2d_dst_tmp_src);
                    $stop;
                end
`endif
                // synthesis translate_on
            end
        endcase
        case (m2d_col_tmp_src)
            Move2dColumnSrcZero: m2d_col <= 32'h0;
            Move2dColumnSrcWordStep: m2d_col <= m2d_col + 32'd4;
            Move2dColumnSrcRowStart: m2d_col <= 32'd0;
            Move2dColumnSrcByteStep: m2d_col <= m2d_col + 32'd1;
            Move2dColumnSrcReadData: m2d_col <= body_rdata;
            default: begin
                // synthesis translate_off
`ifndef SYNTHESIS
                if (m2d_col_tmp_src !== Move2dColumnSrcHold) begin
                    $display("invalid core writeback source: m2d_col_tmp_src=%h", m2d_col_tmp_src);
                    $stop;
                end
`endif
                // synthesis translate_on
            end
        endcase
        case (m2d_rows_tmp_src)
            Move2dRowsSrcZero: m2d_rows <= 32'h0;
            Move2dRowsSrcRowStep: m2d_rows <= m2d_rows - 32'd1;
            Move2dRowsSrcReadData: m2d_rows <= body_rdata;
            default: begin
                // synthesis translate_off
`ifndef SYNTHESIS
                if (m2d_rows_tmp_src !== Move2dRowsSrcHold) begin
                    $display("invalid core writeback source: m2d_rows_tmp_src=%h", m2d_rows_tmp_src);
                    $stop;
                end
`endif
                // synthesis translate_on
            end
        endcase
    end

    // synthesis translate_off
`ifndef SYNTHESIS
    reg check_wait_r, check_ram_read_r, check_adopt_r;
    reg [31:0] check_addr_r, check_data_r, check_adopt_addr_r, check_adopt_word_r;
    reg [3:0] check_be_r;
    reg check_write_r, check_fetch_r, check_prefetch_r;
    always @(posedge clk_i) begin
        if (rst_i || start_rst_r) begin
            check_wait_r <= 1'b0;
            check_ram_read_r <= 1'b0;
            check_adopt_r <= 1'b0;
        end else begin
            case (state)
                StSnpRst, StSnpRstN: begin
                    if (is_core_adr(rd_addr) !== 1'b1) begin
                        $display("core contract: scheduler restore address outside core bank: %h", rd_addr);
                        $stop;
                    end
                    if (ram_wr_o === 1'b1) begin
                        $display("core contract: armed write during scheduler restore: state=%0d", state);
                        $stop;
                    end
                    if (ecmd_wait_r === 1'b1) begin
                        $display("core contract: outstanding link command during scheduler restore: state=%0d", state);
                        $stop;
                    end
                end
                StSaveW: begin
                    if (is_core_adr(sched_save_addr) !== 1'b1) begin
                        $display("core contract: scheduler save address outside core bank: %h", sched_save_addr);
                        $stop;
                    end
                end
                default: ;
            endcase
            if (check_wait_r &&
                (!mem_busy || mem_xaddr !== check_addr_r || mem_xwdata !== check_data_r ||
                 mem_xwbe !== check_be_r || mem_xwr !== check_write_r ||
                 mem_xpf !== check_fetch_r || mem_pf !== check_prefetch_r)) begin
                $display("core contract: owned memory payload changed while stalled");
                $stop;
            end
            check_wait_r <= mem_busy && !mem_gap && !ready_xfer;
            check_addr_r <= mem_xaddr; check_data_r <= mem_xwdata; check_be_r <= mem_xwbe;
            check_write_r <= mem_xwr; check_fetch_r <= mem_xpf; check_prefetch_r <= mem_pf;
            if (body_en && body_ram_bypass) begin
                if (!check_ram_read_r) begin
                    $display("core contract: RAM bypass consumed without an issued read");
                    $stop;
                end
                check_ram_read_r <= 1'b0;
            end
            // A next read may issue while the previous read is consumed.
            if (dec_fast_ld || act_fast_read || scheduler_fast_read)
                check_ram_read_r <= 1'b1;
            if (check_adopt_r && (state !== StDecode || ibyte !== 2'd0 ||
                ibase !== check_adopt_addr_r || ireg !== check_adopt_word_r)) begin
                $display("core contract: sequential fetch adoption priority was lost");
                $stop;
            end
            check_adopt_r <= body_en && sequential_fetch_adopt;
            check_adopt_addr_r <= pf_next_addr;
            check_adopt_word_r <= (pf_valid && (pf_addr == pf_next_addr)) ? pf_word : rdata_xfer;
        end
    end
`endif
    // synthesis translate_on

    /* verilator lint_on BLKSEQ */
endmodule

`default_nettype wire
