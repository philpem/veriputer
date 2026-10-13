// Standalone first T425 EMI timing milestone; not a complete memory controller.
// Reference: IMS T425 datasheet sections 5, 5.2 and 5.3, figures 5.4/5.8.
// clk_i is one Tm (twice the processor frequency). Reset establishes phase;
// T1 begins only at a local processor rising boundary. A board/bridge must
// align this phase with its processor clock. No clocks are generated here.
// Direct timing only: configuration scan, refresh and DMA are
// intentionally absent. Zero delayed strobes follow table5.3 note7 and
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
    // Metadata for future refresh integration; refresh is not performed yet.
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
)(
    input wire clk_i,
    input wire rst_i,
    input wire mem_wait_i,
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
    output wire busy_o
);
    `include "t425_memory_presets.vh"
    localparam [46:0] PRESET_FIELDS = memory_preset_fields(MEMORY_PRESET);
    localparam integer EFFECTIVE_T1_TM = (MEMORY_CONFIG_SOURCE == MEMORY_CONFIG_PRESET) ?
        {29'b0, PRESET_FIELDS[46:44]} : T1_TM;
    localparam integer EFFECTIVE_T2_TM = (MEMORY_CONFIG_SOURCE == MEMORY_CONFIG_PRESET) ?
        {29'b0, PRESET_FIELDS[43:41]} : T2_TM;
    localparam integer EFFECTIVE_T3_TM = (MEMORY_CONFIG_SOURCE == MEMORY_CONFIG_PRESET) ?
        {29'b0, PRESET_FIELDS[40:38]} : T3_TM;
    localparam integer EFFECTIVE_T4_TM = (MEMORY_CONFIG_SOURCE == MEMORY_CONFIG_PRESET) ?
        {29'b0, PRESET_FIELDS[37:35]} : T4_TM;
    localparam integer EFFECTIVE_T5_TM = (MEMORY_CONFIG_SOURCE == MEMORY_CONFIG_PRESET) ?
        {29'b0, PRESET_FIELDS[34:32]} : T5_TM;
    localparam integer EFFECTIVE_T6_TM = (MEMORY_CONFIG_SOURCE == MEMORY_CONFIG_PRESET) ?
        {29'b0, PRESET_FIELDS[31:29]} : T6_TM;
    localparam integer EFFECTIVE_S1_TM = (MEMORY_CONFIG_SOURCE == MEMORY_CONFIG_PRESET) ?
        {27'b0, PRESET_FIELDS[28:24]} : S1_TM;
    localparam integer EFFECTIVE_S2_DELAY_TM = (MEMORY_CONFIG_SOURCE == MEMORY_CONFIG_PRESET) ?
        {27'b0, PRESET_FIELDS[23:19]} : S2_DELAY_TM;
    localparam integer EFFECTIVE_S3_DELAY_TM = (MEMORY_CONFIG_SOURCE == MEMORY_CONFIG_PRESET) ?
        {27'b0, PRESET_FIELDS[18:14]} : S3_DELAY_TM;
    localparam integer EFFECTIVE_S4_DELAY_TM = (MEMORY_CONFIG_SOURCE == MEMORY_CONFIG_PRESET) ?
        {27'b0, PRESET_FIELDS[13:9]} : S4_DELAY_TM;
    localparam integer EFFECTIVE_EARLY_WRITE = (MEMORY_CONFIG_SOURCE == MEMORY_CONFIG_PRESET) ?
        {31'b0, PRESET_FIELDS[8]} : EARLY_WRITE;
    localparam integer EFFECTIVE_REFRESH_ENABLED = (MEMORY_CONFIG_SOURCE == MEMORY_CONFIG_PRESET) ?
        {31'b0, PRESET_FIELDS[7]} : REFRESH_ENABLED;
    localparam integer EFFECTIVE_REFRESH_CLOCKIN_PERIODS = (MEMORY_CONFIG_SOURCE == MEMORY_CONFIG_PRESET) ?
        {25'b0, PRESET_FIELDS[6:0]} : REFRESH_CLOCKIN_PERIODS;
    localparam integer B2 = EFFECTIVE_T1_TM;
    localparam integer B3 = B2 + EFFECTIVE_T2_TM;
    localparam integer B4 = B3 + EFFECTIVE_T3_TM;
    localparam integer B5 = B4 + EFFECTIVE_T4_TM;
    localparam integer B6 = B5 + EFFECTIVE_T5_TM;
    localparam integer TOTAL_TM = B6 + EFFECTIVE_T6_TM;
    reg first_t6_tm;
    reg phase;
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
            EFFECTIVE_REFRESH_ENABLED < 0 || EFFECTIVE_REFRESH_ENABLED > 1 ||
            ((EFFECTIVE_REFRESH_ENABLED != 0) && EFFECTIVE_REFRESH_CLOCKIN_PERIODS != 18 &&
             EFFECTIVE_REFRESH_CLOCKIN_PERIODS != 36 && EFFECTIVE_REFRESH_CLOCKIN_PERIODS != 54 &&
             EFFECTIVE_REFRESH_CLOCKIN_PERIODS != 72) ||
            EFFECTIVE_T1_TM < 1 || EFFECTIVE_T1_TM > 4 || EFFECTIVE_T2_TM < 1 || EFFECTIVE_T2_TM > 4 ||
            EFFECTIVE_T3_TM < 1 || EFFECTIVE_T3_TM > 4 || EFFECTIVE_T4_TM < 1 || EFFECTIVE_T4_TM > 4 ||
            EFFECTIVE_T5_TM < 1 || EFFECTIVE_T5_TM > 4 || EFFECTIVE_T6_TM < 1 || EFFECTIVE_T6_TM > 4 ||
            EFFECTIVE_EARLY_WRITE < 0 || EFFECTIVE_EARLY_WRITE > 1 || EFFECTIVE_S1_TM < 0 || EFFECTIVE_S1_TM > 31 ||
            EFFECTIVE_S2_DELAY_TM < 0 || EFFECTIVE_S2_DELAY_TM > 31 ||
            EFFECTIVE_S3_DELAY_TM < 0 || EFFECTIVE_S3_DELAY_TM > 31 ||
            EFFECTIVE_S4_DELAY_TM < 0 || EFFECTIVE_S4_DELAY_TM > 31) begin : g_invalid_timing
            invalid_t425_bus_timing_configuration invalid_configuration();
        end
    endgenerate

    always @(posedge clk_i) begin
        if (rst_i) begin
            first_t6_tm <= 1'b0;
            phase <= 1'b0;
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
            ready_o <= 1'b0;
            if (!active && !req_i) armed <= 1'b1;
            if (!active && armed && req_i && !phase) begin
                first_t6_tm <= 1'b0;
                active <= 1'b1;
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
                if (age != 6'd63) age <= age + 6'd1;
                // phase=1 identifies the processor falling boundary. At
                // nominal T4 exit the old sample determines insertion;
                // a new sample on that same edge cannot cancel the first W.
                // While waiting, each falling sample controls the next rise.
                if (phase && elapsed_count < B5) wait_sample <= mem_wait_i;
                // Capture only at the actual trailing edge of T5.
                if (!wr && elapsed_count == B6 - 1) rdata_o <= pad_data_i;
                if (elapsed_count == B5 - 1) begin
                    if (!waiting) begin
                        if (wait_sample) waiting <= 1'b1;
                        else elapsed <= elapsed + 6'd1;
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
                        ready_o <= 1'b1;
                    end
                end else elapsed <= elapsed + 6'd1;
            end
        end
    end

    always @* begin
        pad_data_o = 32'd0;
        pad_oe_o = 4'd0;
        if (active && elapsed_count < B3) begin
            // D0 conveys not-write, D1 conveys not-refresh in address phase.
            pad_data_o = {addr_word, 1'b1, ~wr};
            pad_oe_o = 4'hf;
        end else if (active && wr) begin
            pad_data_o = wdata;
            pad_oe_o = wbe;
        end
    end
    wire strobe_window = active && elapsed_count >= B2 && elapsed_count < B6;
    wire write_window = active && wr && elapsed_count >= (EFFECTIVE_EARLY_WRITE != 0 ? B3 : B4)
                                         && elapsed_count < B6;
    assign not_mem_rd_o = !(active && !wr && elapsed_count >= B4 && elapsed_count < B6);
    assign not_mem_wrb_o = write_window ? ~wbe : 4'hf;
    assign not_mem_s_o[0] = !strobe_window;
    // E extends the T6 hold (table5.5 allows T6 up to five Tm).
    // S1 expires by configured duration or end T6/E, whichever occurs first.
    assign not_mem_s_o[1] = !(active && elapsed_count >= B2 &&
                                            age_count < B2 + EFFECTIVE_S1_TM && EFFECTIVE_S1_TM != 0);
    assign not_mem_s_o[2] = (EFFECTIVE_S2_DELAY_TM == 0) ?
        !(active && !first_t6_tm) :
        !(strobe_window && age_count >= B2 + EFFECTIVE_S2_DELAY_TM);
    assign not_mem_s_o[3] = (EFFECTIVE_S3_DELAY_TM == 0) ?
        !(active && !first_t6_tm) :
        !(strobe_window && age_count >= B2 + EFFECTIVE_S3_DELAY_TM);
    assign not_mem_s_o[4] = (EFFECTIVE_S4_DELAY_TM == 0) ?
        !(active && !first_t6_tm) :
        !(strobe_window && age_count >= B2 + EFFECTIVE_S4_DELAY_TM);
    assign busy_o = active;
endmodule
`default_nettype wire
