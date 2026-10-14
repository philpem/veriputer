// Standalone T425 external-memory cycle sequencer.
// Reference: IMS T425 datasheet sections 5.2-5.6, figures 5.4/5.8-5.16.
// clk_i is one Tm (twice the processor frequency). Reset establishes phase;
// T1 begins only at a local processor rising boundary. A board/bridge must
// align this phase with its processor clock. No clocks are generated here.
// Runtime fields and periodic/manual refresh; configuration scan is owned
// by the attached t425_memory wrapper. External DMA uses MemReq/MemGranted.
// ClockIn tick is a synchronous controller-domain enable, not another clock.
// Counter seed/reload/rollover and pending coalescing are documented model
// conventions. Physical/dummy bursts support attached initialisation; board
// reset/clock timing qualification remains outside this portable module.
// Zero delayed strobes follow table5.3 note7 and
// figure5.19 (correcting contradictory section5.2 prose): LOW T1..T5,
// HIGH first actual T6 Tm, LOW remaining T6/E. Idle/reset HIGH is the
// documented portable ownership convention, not an idle-silicon claim.
// MemWait is sampled at processor falling boundaries before the T4 exit.
// W/EW retain the T4 strobes until a sampled low permits rising-edge T5.
// E rounds an odd actual T1..T6 sum to an even cycle (section5).
// Request payload is captured once. Hold req through ready, then deassert it
// before another request. This four-phase engine contract prevents replay of
// a completed high req; native arbiter integration requires a token bridge.
`default_nettype none
module mem_t425bus #(
    parameter integer MEMORY_CONFIG_SOURCE = MEMORY_CONFIG_PARAMETERS,
    parameter integer MEMORY_PRESET = MEMORY_PRESET_MEMAD31,
    // Static refresh fields; named presets override custom values.
    parameter integer REFRESH_ENABLED = 1,
    parameter integer REFRESH_CLOCKIN_PERIODS = 72,
    parameter integer T1_TM = 4,
    parameter integer T2_TM = 4,
    parameter integer T3_TM = 4,
    parameter integer T4_TM = 4,
    parameter integer T5_TM = 4,
    parameter integer T6_TM = 4,
    parameter integer EARLY_WRITE = 0,
    parameter integer S1_TM = 31,
    parameter integer S2_DELAY_TM = 30,
    parameter integer S3_DELAY_TM = 30,
    parameter integer S4_DELAY_TM = 18
) (
    input wire clk_i,
    input wire rst_i,
    input wire mem_wait_i,
    // Physical MemReq aperture: sample on local processor falling boundaries.
    // Board setup/hold must be met; an extra synchronizer moves this aperture.
    input wire dma_req_i,
    // Startup owner permits DMA only after configuration and initial refresh.
    input wire dma_enable_i,
    output reg dma_granted_o,
    // Latest sampled request or active grant; independent of startup permission.
    output wire dma_pending_o,
    // One sampled pulse per 5 MHz ClockIn period, supplied by board clock logic.
    // Deassert in reset. Related rational ratios require an exact tick schedule.
    input wire clockin_tick_i,
    // Owner controls and candidates are synchronous to clk_i, not CPU CDC
    // signals. Hold a complete candidate until load and ready are sampled high;
    // deassert load immediately after that edge. Ready is idle availability,
    // independent of candidate validity. Loaded/error pulse after acceptance;
    // busy loads produce neither event. A held load can restart cadence again.
    // Fields encode physical durations, not the ROM extra-period stream.
    input wire config_load_i,
    input wire [46:0] config_fields_i,
    output wire config_ready_o,
    output reg config_loaded_o,
    output reg config_error_o,
    // Hold manual request through final done. Count (1..8) and dummy are
    // captured at launch; subsequent changes cannot alter the owned burst.
    // One sampled low after done or invalid-count error rearms independently
    // of normal req_i. Invalid counts launch nothing and never fabricate done.
    // Physical cycles obey wait and advance the row; dummy cycles keep pins
    // quiet, ignore wait and preserve the row. Neither asserts normal ready.
    input wire manual_refresh_req_i,
    input wire manual_refresh_dummy_i,
    input wire [3:0] manual_refresh_count_i,
    output reg manual_refresh_error_o,
    output reg refresh_done_o,
    // Low clears/freezes periodic cadence and debt; re-enabling starts a full
    // reference interval. Accepted work still completes and manual service is
    // permitted. The initialization owner keeps periodic scheduling disabled.
    input wire periodic_enable_i,
    input wire req_i,
    input wire wr_i,
    input wire [31:0] addr_i,
    input wire [3:0] wbe_i,
    input wire [31:0] wdata_i,
    output reg ready_o,
    output reg [31:0] rdata_o,
    input wire [31:0] pad_data_i,
    output reg [31:0] pad_data_o,
    output reg [3:0] pad_oe_o,
    output wire not_mem_rd_o,
    output wire [3:0] not_mem_wrb_o,
    output wire [4:0] not_mem_s_o,
    output wire not_mem_rf_o,
    output wire refresh_pending_o,
    output wire busy_o
);
    `include "t425_memory_presets.vh"
    localparam [46:0] PRESET_FIELDS = memory_preset_fields(MEMORY_PRESET);
    localparam integer RESET_EFFECTIVE_T1_TM = (MEMORY_CONFIG_SOURCE == MEMORY_CONFIG_PRESET) ?
        {29'b0, PRESET_FIELDS[46:44]} : T1_TM;
    localparam integer RESET_EFFECTIVE_T2_TM = (MEMORY_CONFIG_SOURCE == MEMORY_CONFIG_PRESET) ?
        {29'b0, PRESET_FIELDS[43:41]} : T2_TM;
    localparam integer RESET_EFFECTIVE_T3_TM = (MEMORY_CONFIG_SOURCE == MEMORY_CONFIG_PRESET) ?
        {29'b0, PRESET_FIELDS[40:38]} : T3_TM;
    localparam integer RESET_EFFECTIVE_T4_TM = (MEMORY_CONFIG_SOURCE == MEMORY_CONFIG_PRESET) ?
        {29'b0, PRESET_FIELDS[37:35]} : T4_TM;
    localparam integer RESET_EFFECTIVE_T5_TM = (MEMORY_CONFIG_SOURCE == MEMORY_CONFIG_PRESET) ?
        {29'b0, PRESET_FIELDS[34:32]} : T5_TM;
    localparam integer RESET_EFFECTIVE_T6_TM = (MEMORY_CONFIG_SOURCE == MEMORY_CONFIG_PRESET) ?
        {29'b0, PRESET_FIELDS[31:29]} : T6_TM;
    localparam integer RESET_EFFECTIVE_S1_TM = (MEMORY_CONFIG_SOURCE == MEMORY_CONFIG_PRESET) ?
        {27'b0, PRESET_FIELDS[28:24]} : S1_TM;
    localparam integer RESET_EFFECTIVE_S2_DELAY_TM = (MEMORY_CONFIG_SOURCE == MEMORY_CONFIG_PRESET) ?
        {27'b0, PRESET_FIELDS[23:19]} : S2_DELAY_TM;
    localparam integer RESET_EFFECTIVE_S3_DELAY_TM = (MEMORY_CONFIG_SOURCE == MEMORY_CONFIG_PRESET) ?
        {27'b0, PRESET_FIELDS[18:14]} : S3_DELAY_TM;
    localparam integer RESET_EFFECTIVE_S4_DELAY_TM = (MEMORY_CONFIG_SOURCE == MEMORY_CONFIG_PRESET) ?
        {27'b0, PRESET_FIELDS[13:9]} : S4_DELAY_TM;
    localparam integer RESET_EFFECTIVE_EARLY_WRITE = (MEMORY_CONFIG_SOURCE == MEMORY_CONFIG_PRESET) ?
        {31'b0, PRESET_FIELDS[8]} : EARLY_WRITE;
    localparam integer RESET_EFFECTIVE_REFRESH_ENABLED = (MEMORY_CONFIG_SOURCE == MEMORY_CONFIG_PRESET) ?
        {31'b0, PRESET_FIELDS[7]} : REFRESH_ENABLED;
    localparam integer RESET_EFFECTIVE_REFRESH_CLOCKIN_PERIODS = (MEMORY_CONFIG_SOURCE == MEMORY_CONFIG_PRESET) ?
        {25'b0, PRESET_FIELDS[6:0]} : REFRESH_CLOCKIN_PERIODS;
    // Held atomic configuration; reset always restores validated static
    // defaults. Analyse retention belongs to the attached owner, which can
    // reload retained fields. No uninitialized retained registers live here.
    reg [46:0] config_fields;
    localparam [46:0] RESET_FIELDS = {
        RESET_EFFECTIVE_T1_TM[2:0],
        RESET_EFFECTIVE_T2_TM[2:0],
        RESET_EFFECTIVE_T3_TM[2:0],
        RESET_EFFECTIVE_T4_TM[2:0],
        RESET_EFFECTIVE_T5_TM[2:0],
        RESET_EFFECTIVE_T6_TM[2:0],
        RESET_EFFECTIVE_S1_TM[4:0],
        RESET_EFFECTIVE_S2_DELAY_TM[4:0],
        RESET_EFFECTIVE_S3_DELAY_TM[4:0],
        RESET_EFFECTIVE_S4_DELAY_TM[4:0],
        RESET_EFFECTIVE_EARLY_WRITE[0:0],
        RESET_EFFECTIVE_REFRESH_ENABLED[0:0],
        RESET_EFFECTIVE_REFRESH_CLOCKIN_PERIODS[6:0]
    };
    wire [31:0] EFFECTIVE_T1_TM = {29'd0, config_fields[46:44]};
    wire [31:0] EFFECTIVE_T2_TM = {29'd0, config_fields[43:41]};
    wire [31:0] EFFECTIVE_T3_TM = {29'd0, config_fields[40:38]};
    wire [31:0] EFFECTIVE_T4_TM = {29'd0, config_fields[37:35]};
    wire [31:0] EFFECTIVE_T5_TM = {29'd0, config_fields[34:32]};
    wire [31:0] EFFECTIVE_T6_TM = {29'd0, config_fields[31:29]};
    wire [31:0] EFFECTIVE_S1_TM = {27'd0, config_fields[28:24]};
    wire [31:0] EFFECTIVE_S2_DELAY_TM = {27'd0, config_fields[23:19]};
    wire [31:0] EFFECTIVE_S3_DELAY_TM = {27'd0, config_fields[18:14]};
    wire [31:0] EFFECTIVE_S4_DELAY_TM = {27'd0, config_fields[13:9]};
    wire [31:0] EFFECTIVE_EARLY_WRITE = {31'd0, config_fields[8]};
    wire [31:0] EFFECTIVE_REFRESH_ENABLED = {31'd0, config_fields[7]};
    wire [31:0] EFFECTIVE_REFRESH_CLOCKIN_PERIODS = {25'd0, config_fields[6:0]};
    wire candidate_valid =
        config_fields_i[46:44] >= 3'd1 && config_fields_i[46:44] <= 3'd4 &&
        config_fields_i[43:41] >= 3'd1 && config_fields_i[43:41] <= 3'd4 &&
        config_fields_i[40:38] >= 3'd1 && config_fields_i[40:38] <= 3'd4 &&
        config_fields_i[37:35] >= 3'd1 && config_fields_i[37:35] <= 3'd4 &&
        config_fields_i[34:32] >= 3'd1 && config_fields_i[34:32] <= 3'd4 &&
        config_fields_i[31:29] >= 3'd1 && config_fields_i[31:29] <= 3'd4 &&
        (!config_fields_i[7] || config_fields_i[6:0] == 7'd18 ||
         config_fields_i[6:0] == 7'd36 || config_fields_i[6:0] == 7'd54 ||
         config_fields_i[6:0] == 7'd72);
    wire [31:0] B2 = EFFECTIVE_T1_TM;
    wire [31:0] B3 = B2 + EFFECTIVE_T2_TM;
    wire [31:0] B4 = B3 + EFFECTIVE_T3_TM;
    wire [31:0] B5 = B4 + EFFECTIVE_T4_TM;
    wire [31:0] B6 = B5 + EFFECTIVE_T5_TM;
    wire [31:0] TOTAL_TM = B6 + EFFECTIVE_T6_TM;
    wire [31:0] REFRESH_LIMIT =
        (EFFECTIVE_REFRESH_ENABLED != 0) ? EFFECTIVE_REFRESH_CLOCKIN_PERIODS - 1 : 0;
    reg [6:0] refresh_ticks;
    // A deadline on a prospective grant edge is serviced before first grant,
    // just like an already-published pending refresh. It cannot revoke a grant.
    wire refresh_deadline = periodic_enable_i && EFFECTIVE_REFRESH_ENABLED != 0 &&
        clockin_tick_i && ({25'd0, refresh_ticks} == REFRESH_LIMIT);
    reg [9:0] refresh_address;
    reg refresh_pending;
    reg refresh_due;
    reg refresh_cycle;
    reg manual_cycle;
    reg refresh_dummy;
    reg manual_armed;
    reg [3:0] manual_remaining;
    // 2=first R, 1=second R, 0=no prefix. Pending clears at T1 per fig5.12.
    reg [1:0] refresh_prefix;
    reg first_t6_tm;
    reg phase;
    reg [1:0] dma_samples;
    wire dma_block = dma_granted_o || (dma_enable_i && dma_samples[0]);
    reg active;
    reg armed;
    // Nominal position pauses at the end of T4 during W/EW. Actual age
    // saturates after all programmable strobe thresholds, so an unbounded
    // wait cannot wrap around and reactivate S1 or delay S2/S3/S4 again.
    reg [5:0] elapsed;
    reg [5:0] age;
    wire [31:0] age_count = {26'd0, age};
    reg wait_sample;
    reg waiting;
    wire [31:0] elapsed_count = {26'd0, elapsed};
    reg wr;
    reg [29:0] addr_word;
    wire unused_addr_low = &addr_i[1:0];
    reg [3:0] wbe;
    reg [31:0] wdata;

    // Invalid constants fail elaboration in simulation and hierarchy-check
    // synthesis. Defaults match the MemAD31 row of datasheet table5.9.
    generate
        if ((MEMORY_CONFIG_SOURCE != MEMORY_CONFIG_PRESET &&
             MEMORY_CONFIG_SOURCE != MEMORY_CONFIG_PARAMETERS) ||
            (MEMORY_CONFIG_SOURCE == MEMORY_CONFIG_PRESET &&
             !((MEMORY_PRESET >= 0 && MEMORY_PRESET <= 15) || MEMORY_PRESET == 31)) ||
            RESET_EFFECTIVE_REFRESH_ENABLED < 0 || RESET_EFFECTIVE_REFRESH_ENABLED > 1 ||
            ((RESET_EFFECTIVE_REFRESH_ENABLED != 0) && RESET_EFFECTIVE_REFRESH_CLOCKIN_PERIODS != 18 &&
             RESET_EFFECTIVE_REFRESH_CLOCKIN_PERIODS != 36 && RESET_EFFECTIVE_REFRESH_CLOCKIN_PERIODS != 54 &&
             RESET_EFFECTIVE_REFRESH_CLOCKIN_PERIODS != 72) ||
            RESET_EFFECTIVE_T1_TM < 1 || RESET_EFFECTIVE_T1_TM > 4 || RESET_EFFECTIVE_T2_TM < 1 || RESET_EFFECTIVE_T2_TM > 4 ||
            RESET_EFFECTIVE_T3_TM < 1 || RESET_EFFECTIVE_T3_TM > 4 || RESET_EFFECTIVE_T4_TM < 1 || RESET_EFFECTIVE_T4_TM > 4 ||
            RESET_EFFECTIVE_T5_TM < 1 || RESET_EFFECTIVE_T5_TM > 4 || RESET_EFFECTIVE_T6_TM < 1 || RESET_EFFECTIVE_T6_TM > 4 ||
            RESET_EFFECTIVE_EARLY_WRITE < 0 || RESET_EFFECTIVE_EARLY_WRITE > 1 || RESET_EFFECTIVE_S1_TM < 0 || RESET_EFFECTIVE_S1_TM > 31 ||
            RESET_EFFECTIVE_S2_DELAY_TM < 0 || RESET_EFFECTIVE_S2_DELAY_TM > 31 ||
            RESET_EFFECTIVE_S3_DELAY_TM < 0 || RESET_EFFECTIVE_S3_DELAY_TM > 31 ||
            RESET_EFFECTIVE_S4_DELAY_TM < 0 || RESET_EFFECTIVE_S4_DELAY_TM > 31) begin : g_invalid_timing
            invalid_t425_bus_timing_configuration invalid_configuration();
        end
    endgenerate

    always @(posedge clk_i) begin
        if (rst_i) begin
            config_fields <= RESET_FIELDS;
            config_loaded_o <= 1'b0;
            config_error_o <= 1'b0;
            refresh_done_o <= 1'b0;
            manual_cycle <= 1'b0;
            refresh_dummy <= 1'b0;
            manual_armed <= 1'b1;
            manual_remaining <= 4'd0;
            manual_refresh_error_o <= 1'b0;
            refresh_ticks <= 7'd0;
            refresh_address <= 10'd0;
            refresh_pending <= 1'b0;
            refresh_due <= 1'b0;
            refresh_cycle <= 1'b0;
            refresh_prefix <= 2'd0;
            first_t6_tm <= 1'b0;
            phase <= 1'b0;
            dma_samples <= 2'b00;
            dma_granted_o <= 1'b0;
            active <= 1'b0;
            armed <= 1'b1;
            elapsed <= 6'd0;
            age <= 6'd0;
            wait_sample <= 1'b0;
            waiting <= 1'b0;
            wr <= 1'b0;
            addr_word <= 30'd0;
            wbe <= 4'd0;
            wdata <= 32'd0;
            ready_o <= 1'b0;
            rdata_o <= 32'd0;
        end else begin
            phase <= ~phase;
            // HIGH sampled before F0 grants at F2 (+4 Tm) when idle. LOW
            // sampled before F0 removes an existing grant at F1 (+2 Tm).
            // The next rising boundary (+3 Tm) can resume external activity.
            // Late requests use the same qualification pipeline; the source
            // specifies a four-Tm advance guarantee, not every late fallback.
            if (phase) begin
                dma_samples <= {dma_samples[0], dma_req_i};
                if (dma_granted_o) begin
                    if (!dma_samples[0]) begin
                        dma_granted_o <= 1'b0;
                    end
                end else if (dma_enable_i && dma_req_i && (&dma_samples) &&
                             !active && refresh_prefix == 2'd0 &&
                             !refresh_pending && !refresh_due && !refresh_deadline &&
                             !(manual_armed && manual_refresh_req_i)) begin
                    dma_granted_o <= 1'b1;
                end
            end
            ready_o <= 1'b0;
            config_loaded_o <= 1'b0;
            config_error_o <= 1'b0;
            refresh_done_o <= 1'b0;
            manual_refresh_error_o <= 1'b0;
            if (!manual_refresh_req_i && !manual_cycle) begin
                manual_armed <= 1'b1;
            end
            // Free-running periodic deadline: reset seed zero, reload zero
            // at every deadline, one pending bit coalesces missed intervals.
            // A same-edge T1 start consumes that deadline into its refresh.
            if (periodic_enable_i && EFFECTIVE_REFRESH_ENABLED != 0 && clockin_tick_i) begin
                if ({25'd0, refresh_ticks} == REFRESH_LIMIT) begin
                    refresh_ticks <= 7'd0;
                    refresh_due <= 1'b1;
                end else begin
                    refresh_ticks <= refresh_ticks + 7'd1;
                end
            end
            // Publish pending only at processor rising boundaries (section
            // 5.5). A tick on a fall is held until the next rise; the periodic
            // reference counter itself never shifts or reloads on service.
            if (!periodic_enable_i || EFFECTIVE_REFRESH_ENABLED == 0) begin
                refresh_ticks <= 7'd0;
                refresh_pending <= 1'b0;
                refresh_due <= 1'b0;
            end
            if (periodic_enable_i && !phase && refresh_due) begin
                refresh_pending <= 1'b1;
                refresh_due <= 1'b0;
            end
            if (!active && !req_i) begin
                armed <= 1'b1;
            end
            // Launch priority after configuration: manual, periodic, normal.
            // Each accepted burst retains exclusive ownership until final done.
            // An idle accepted load outranks all launches. Normal/manual work
            // already captured is never split by a configuration update.
            if (config_load_i && config_ready_o) begin
                if (candidate_valid) begin
                    config_fields <= config_fields_i;
                    config_loaded_o <= 1'b1;
                    refresh_ticks <= 7'd0;
                    refresh_pending <= 1'b0;
                    refresh_due <= 1'b0;
                end else begin
                    config_error_o <= 1'b1;
                end
            end else if (refresh_prefix != 2'd0) begin
                if (refresh_prefix == 2'd2) begin
                    refresh_prefix <= 2'd1;
                end else begin
                    refresh_prefix <= 2'd0;
                    // A physical manual cycle can satisfy pending refresh;
                    // a quiet dummy must not silently erase periodic debt.
                    if (!refresh_dummy) begin
                        refresh_pending <= 1'b0;
                        refresh_due <= 1'b0;
                    end
                    refresh_cycle <= 1'b1;
                    active <= 1'b1;
                    first_t6_tm <= 1'b0;
                    elapsed <= 6'd0;
                    age <= 6'd0;
                    wait_sample <= 1'b0;
                    waiting <= 1'b0;
                    wr <= 1'b0;
                    wbe <= 4'd0;
                end
            end else if (!active && !dma_granted_o && manual_armed && manual_refresh_req_i && !phase) begin
                manual_armed <= 1'b0;
                if (manual_refresh_count_i >= 4'd1 && manual_refresh_count_i <= 4'd8) begin
                    refresh_prefix <= 2'd2;
                    manual_cycle <= 1'b1;
                    manual_remaining <= manual_refresh_count_i;
                    refresh_dummy <= manual_refresh_dummy_i;
                end else begin
                    manual_refresh_error_o <= 1'b1;
                end
            end else if (!active && !dma_granted_o && periodic_enable_i && (refresh_pending || refresh_due) && !phase) begin
                refresh_prefix <= 2'd2;
                manual_cycle <= 1'b0;
                refresh_dummy <= 1'b0;
            end else if (!active && !dma_block && armed && req_i && !phase) begin
                first_t6_tm <= 1'b0;
                active <= 1'b1;
                refresh_cycle <= 1'b0;
                refresh_dummy <= 1'b0;
                manual_cycle <= 1'b0;
                armed <= 1'b0;
                elapsed <= 6'd0;
                age <= 6'd0;
                wait_sample <= 1'b0;
                waiting <= 1'b0;
                wr <= wr_i;
                addr_word <= addr_i[31:2];
                wbe <= wbe_i;
                wdata <= wdata_i;
            end else if (active) begin
                // Explicit marker distinguishes one-Tm T6 from held E.
                first_t6_tm <= (elapsed_count == B6 - 1);
                if (age != 6'd63) begin
                    age <= age + 6'd1;
                end
                // phase=1 identifies the processor falling boundary. At
                // nominal T4 exit the old sample determines insertion;
                // a new sample on that same edge cannot cancel the first W.
                // While waiting, each falling sample controls the next rise.
                if (phase && elapsed_count < B5) begin
                    wait_sample <= refresh_dummy ? 1'b0 : mem_wait_i;
                end
                // Capture only at the actual trailing edge of T5.
                if (!refresh_cycle && !wr && elapsed_count == B6 - 1) begin
                    rdata_o <= pad_data_i;
                end
                if (elapsed_count == B5 - 1) begin
                    if (!waiting) begin
                        if (wait_sample) begin
                            waiting <= 1'b1;
                        end
                        else begin
                            elapsed <= elapsed + 6'd1;
                        end
                    end else if (!phase && !wait_sample) begin
                        waiting <= 1'b0;
                        elapsed <= elapsed + 6'd1;
                    end
                end else if (elapsed_count == TOTAL_TM - 1) begin
                    // Finish on a processor rise. A falling terminal edge
                    // inserts E, accounting for actual W/EW length as well
                    // as odd configured totals; the T6 outputs remain held.
                    if (!phase) begin
                        active <= 1'b0;
                        if (refresh_cycle) begin
                            // Ten driven row bits, modulo 1024, incremented
                            // once on completion. This seed/update policy is
                            // a portable convention, not a silicon claim.
                            if (!refresh_dummy) begin
                                refresh_address <= refresh_address + 10'd1;
                            end
                            refresh_cycle <= 1'b0;
                            if (manual_cycle && manual_remaining > 4'd1) begin
                                // Consecutive initialization: this same
                                // terminal rising edge begins the next R1.
                                // No idle or native/periodic owner can enter.
                                manual_remaining <= manual_remaining - 4'd1;
                                refresh_prefix <= 2'd2;
                            end else begin
                                if (manual_cycle) begin
                                    refresh_done_o <= 1'b1;
                                end
                                manual_remaining <= 4'd0;
                                manual_cycle <= 1'b0;
                                refresh_dummy <= 1'b0;
                            end
                        end else begin
                            ready_o <= 1'b1;
                        end
                    end
                end else begin
                    elapsed <= elapsed + 6'd1;
                end
            end
        end
    end

    always @* begin
        pad_data_o = 32'd0;
        pad_oe_o = 4'd0;
        if (!refresh_dummy && (refresh_prefix == 2'd1 ||
            (active && refresh_cycle && elapsed_count < B3))) begin
            pad_data_o = {1'b0, 19'h7ffff, refresh_address, 1'b0, 1'b1};
            pad_oe_o = 4'hf;
        end else if (active && !refresh_cycle && elapsed_count < B3) begin
            // D0 conveys not-write, D1 conveys not-refresh in address phase.
            pad_data_o = {addr_word, 1'b1, ~wr};
            pad_oe_o = 4'hf;
        end else if (active && !refresh_cycle && wr) begin
            pad_data_o = wdata;
            pad_oe_o = wbe;
        end
    end
    wire strobe_window = active && !refresh_dummy && elapsed_count >= B2 && elapsed_count < B6;
    wire write_window = active && !refresh_cycle && wr && elapsed_count >= (EFFECTIVE_EARLY_WRITE != 0 ? B3 : B4)
                                         && elapsed_count < B6;
    assign not_mem_rd_o = !(active && !refresh_cycle && !wr && elapsed_count >= B4 && elapsed_count < B6);
    assign not_mem_wrb_o = write_window ? ~wbe : 4'hf;
    assign not_mem_s_o[0] = !strobe_window;
    // E extends the T6 hold (table5.5 allows T6 up to five Tm).
    // S1 expires by configured duration or end T6/E, whichever occurs first.
    assign not_mem_s_o[1] = !(active && !refresh_dummy && elapsed_count >= B2 &&
                                            age_count < B2 + EFFECTIVE_S1_TM && EFFECTIVE_S1_TM != 0);
    assign not_mem_s_o[2] = (EFFECTIVE_S2_DELAY_TM == 0) ?
        !(active && !refresh_dummy && !first_t6_tm) :
        !(strobe_window && age_count >= B2 + EFFECTIVE_S2_DELAY_TM);
    assign not_mem_s_o[3] = (EFFECTIVE_S3_DELAY_TM == 0) ?
        !(active && !refresh_dummy && !first_t6_tm) :
        !(strobe_window && age_count >= B2 + EFFECTIVE_S3_DELAY_TM);
    assign not_mem_s_o[4] = (EFFECTIVE_S4_DELAY_TM == 0) ?
        !(active && !refresh_dummy && !first_t6_tm) :
        !(strobe_window && age_count >= B2 + EFFECTIVE_S4_DELAY_TM);
    // R prefix strobes remain inactive, including zero delayed coefficients:
    // documented idle/ownership convention; zero active waveform starts T1.
    assign not_mem_rf_o = !(!refresh_dummy && (refresh_prefix == 2'd1 || (active && refresh_cycle)));
    assign config_ready_o = !rst_i && !active && refresh_prefix == 2'd0 && !dma_block;
    assign refresh_pending_o = refresh_pending;
    assign dma_pending_o = dma_samples[0] || dma_granted_o;
    assign busy_o = active || (refresh_prefix != 2'd0) || dma_granted_o;
endmodule
`default_nettype wire
