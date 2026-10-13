// Attached T425 memory controller, configuration scan and startup owner.
// Native requests pass through the CPU/Tm bridge after memory initialization;
// configuration reads and the burst of eight initialization cycles own the same
// controller beforehand. External DMA receives ownership only afterwards.
//
// The board supplies related CPU and Tm clocks, with Tm at twice the CPU rate,
// synchronous resets, and one Tm domain clockin_ce_i pulse per ClockIn period.
// The optional delay after configuration is an explicit integration parameter,
// rather than an undocumented silicon delay. MemConfig is sampled by the controller
// at the actual end of T5 through its read data input, without a synchronizer.
`default_nettype none
module t425_memory #(
    parameter integer MEMORY_CONFIG_SOURCE = MEMORY_CONFIG_PINS,
    parameter integer MEMORY_PRESET = MEMORY_PRESET_MEMAD31,
    parameter integer POST_CONFIG_CLOCKIN_PERIODS = 0,
    parameter integer T1_TM = 4,
    parameter integer T2_TM = 4,
    parameter integer T3_TM = 4,
    parameter integer T4_TM = 4,
    parameter integer T5_TM = 4,
    parameter integer T6_TM = 4,
    parameter integer S1_TM = 31,
    parameter integer S2_DELAY_TM = 30,
    parameter integer S3_DELAY_TM = 30,
    parameter integer S4_DELAY_TM = 18,
    parameter integer EARLY_WRITE = 0,
    parameter integer REFRESH_ENABLED = 1,
    parameter integer REFRESH_CLOCKIN_PERIODS = 72
) (
    input wire cpu_clk_i,
    input wire tm_clk_i,
    input wire clockin_ce_i,
    input wire power_rst_i,
    input wire rst_i,
    input wire analyse_i,
    input wire mem_req_i,
    input wire [31:0] mem_addr_i,
    input wire mem_wr_i,
    input wire [3:0] mem_wbe_i,
    input wire [31:0] mem_wdata_i,
    output wire mem_ready_o,
    output wire [31:0] mem_rdata_o,
    output wire memory_ready_o,
    output reg retained_config_valid_o,
    output reg retained_config_invalid_o,
    output reg config_wait_limit_o,
    output wire config_active_o,
    input wire mem_config_i,
    input wire mem_wait_i,
    input wire dma_req_i,
    output wire dma_granted_o,
    output wire refresh_pending_o,
    input wire [31:0] pad_data_i,
    output wire [31:0] pad_data_o,
    output wire [3:0] pad_oe_o,
    output wire not_mem_rd_o,
    output wire [3:0] not_mem_wrb_o,
    output wire [4:0] not_mem_s_o,
    output wire not_mem_rf_o
);
    `include "t425_memory_presets.vh"
    localparam [46:0] DEFAULT_FIELDS = memory_preset_fields(MEMORY_PRESET_MEMAD31);
    localparam [46:0] CUSTOM_FIELDS = {T1_TM[2:0], T2_TM[2:0], T3_TM[2:0],
        T4_TM[2:0], T5_TM[2:0], T6_TM[2:0], S1_TM[4:0], S2_DELAY_TM[4:0],
        S3_DELAY_TM[4:0], S4_DELAY_TM[4:0], EARLY_WRITE[0], REFRESH_ENABLED[0],
        REFRESH_CLOCKIN_PERIODS[6:0]};

    localparam [3:0] Decision = 0;
    localparam [3:0] Delay144 = 1;
    localparam [3:0] Internal144 = 2;
    localparam [3:0] LoadDefault = 3;
    localparam [3:0] ConfigRead = 4;
    localparam [3:0] ConfigGap = 5;
    localparam [3:0] ApplyFields = 6;
    localparam [3:0] PostDelay = 7;
    localparam [3:0] InitCycle = 8;
    localparam [3:0] InitGap = 9;
    localparam [3:0] Run = 10;
    localparam [3:0] NativeOwner = 11;
    localparam [3:0] Fault = 12;
    localparam [3:0] BootDMA = 13;

    reg [3:0] state;
    reg [31:0] delay_count;
    reg [7:0] internal_count;
    reg [31:0] scan_pins;
    reg scan_sample_pending;
    reg scan_external;
    reg scan_selected;
    reg [4:0] scan_pin;
    reg [4:0] selected_pin;
    reg [5:0] config_index;
    reg [35:0] shadow_rom;
    reg [4:0] config_wait_count;
    reg [46:0] selected_fields;
    reg [46:0] retained_fields;
    reg analyse_reuse;
    reg memory_ready_tm;
    (* ASYNC_REG = "TRUE" *) reg memory_ready_meta;
    (* ASYNC_REG = "TRUE" *) reg memory_ready_sync;

    wire common_rst = rst_i | power_rst_i;
    wire bridge_req;
    wire bridge_wr;
    wire bridge_ready;
    wire [31:0] bridge_addr;
    wire [31:0] bridge_wdata;
    wire [3:0] bridge_wbe;
    wire bus_ready;
    wire bus_busy;
    wire config_ready;
    wire config_error;
    wire refresh_done;
    wire manual_error;
    /* verilator lint_off UNUSEDSIGNAL */
    wire config_loaded;
    wire dma_pending;
    /* verilator lint_on UNUSEDSIGNAL */
    wire [31:0] scan_bit_index = ({24'b0, internal_count} - 32'd63) >> 1;
    wire [31:0] bus_rdata;
    wire [31:0] bus_pad_data;
    wire [3:0] bus_pad_oe;
    wire [3:0] bus_wrb;
    wire [4:0] bus_s;
    wire bus_rd;
    wire bus_rf;
    wire config_read_owner = (state == ConfigRead);
    wire native_owner = (state == NativeOwner) || ((state == Run) && bridge_req);
    wire config_load = (state == LoadDefault) || (state == ApplyFields);
    wire [46:0] load_fields = (state == LoadDefault) ? DEFAULT_FIELDS : selected_fields;

    // Static fields are validated before narrowing into the packed interface.
    generate
        if (MEMORY_CONFIG_SOURCE < 0 || MEMORY_CONFIG_SOURCE > 2 ||
            POST_CONFIG_CLOCKIN_PERIODS < 0 ||
            (MEMORY_CONFIG_SOURCE == MEMORY_CONFIG_PRESET &&
             !((MEMORY_PRESET >= 0 && MEMORY_PRESET <= 15) || MEMORY_PRESET == 31)) ||
            (MEMORY_CONFIG_SOURCE == MEMORY_CONFIG_PARAMETERS &&
             (T1_TM < 1 || T1_TM > 4 || T2_TM < 1 || T2_TM > 4 || T3_TM < 1 || T3_TM > 4 ||
             T4_TM < 1 || T4_TM > 4 || T5_TM < 1 || T5_TM > 4 || T6_TM < 1 || T6_TM > 4 ||
             S1_TM < 0 || S1_TM > 31 || S2_DELAY_TM < 0 || S2_DELAY_TM > 31 ||
             S3_DELAY_TM < 0 || S3_DELAY_TM > 31 || S4_DELAY_TM < 0 || S4_DELAY_TM > 31 ||
             EARLY_WRITE < 0 || EARLY_WRITE > 1 || REFRESH_ENABLED < 0 || REFRESH_ENABLED > 1 ||
             (REFRESH_ENABLED != 0 && REFRESH_CLOCKIN_PERIODS != 18 &&
              REFRESH_CLOCKIN_PERIODS != 36 && REFRESH_CLOCKIN_PERIODS != 54 &&
              REFRESH_CLOCKIN_PERIODS != 72)))) begin : gen_invalid_static
            invalid_t425_memory_configuration invalid_configuration();
        end
    endgenerate

    function [46:0] decode_rom;
        input [35:0] bits;
        begin
            decode_rom = {({1'b0, bits[1:0]} + 3'd1), ({1'b0, bits[3:2]} + 3'd1),
                ({1'b0, bits[5:4]} + 3'd1), ({1'b0, bits[7:6]} + 3'd1),
                ({1'b0, bits[9:8]} + 3'd1), ({1'b0, bits[11:10]} + 3'd1),
                bits[16:12], bits[21:17], bits[26:22], bits[31:27],
                ~bits[35], bits[34], (7'd18 * ({5'b0, bits[33:32]} + 7'd1))};
        end
    endfunction

    // The bridge retains each CPU payload until its controller response and
    // supplies the low request interval required to rearm normal ownership.
    mem_t425_bridge bridge (
        .cpu_clk_i(cpu_clk_i),
        .ctrl_clk_i(tm_clk_i),
        .rst_i(common_rst),
        .mem_req_i(mem_req_i),
        .mem_addr_i(mem_addr_i),
        .mem_wr_i(mem_wr_i),
        .mem_wbe_i(mem_wbe_i),
        .mem_wdata_i(mem_wdata_i),
        .mem_ready_o(mem_ready_o),
        .mem_rdata_o(mem_rdata_o),
        .ctrl_req_o(bridge_req),
        .ctrl_addr_o(bridge_addr),
        .ctrl_wr_o(bridge_wr),
        .ctrl_wbe_o(bridge_wbe),
        .ctrl_wdata_o(bridge_wdata),
        .ctrl_ready_i(bridge_ready),
        .ctrl_rdata_i(bus_rdata)
    );
    assign bridge_ready = native_owner && bus_ready;
    // Configuration owns normal reads until Run. Initialization owns a single
    // held manual request for eight consecutive physical or quiet cycles.
    // Periodic refresh is enabled only after initialization or retained reuse.
    mem_t425bus controller (
        .clk_i(tm_clk_i),
        .rst_i(common_rst),
        .clockin_tick_i(clockin_ce_i),
        .mem_wait_i(mem_wait_i),
        .dma_req_i(dma_req_i),
        .dma_enable_i(state == BootDMA || state == Run || state == NativeOwner),
        .dma_granted_o(dma_granted_o),
        .dma_pending_o(dma_pending),
        .req_i(config_read_owner || (native_owner && bridge_req)),
        .wr_i(native_owner && bridge_wr),
        .addr_i(config_read_owner ? (32'h7fffff6c + {24'b0, config_index, 2'b0}) : bridge_addr),
        .wbe_i(config_read_owner ? 4'hf : bridge_wbe),
        .wdata_i(bridge_wdata),
        .ready_o(bus_ready),
        .rdata_o(bus_rdata),
        .pad_data_i(config_read_owner ? {31'b0, mem_config_i} : pad_data_i),
        .pad_data_o(bus_pad_data),
        .pad_oe_o(bus_pad_oe),
        .not_mem_rd_o(bus_rd),
        .not_mem_wrb_o(bus_wrb),
        .not_mem_s_o(bus_s),
        .not_mem_rf_o(bus_rf),
        .busy_o(bus_busy),
        .refresh_pending_o(refresh_pending_o),
        .config_load_i(config_load),
        .config_fields_i(load_fields),
        .config_ready_o(config_ready),
        .config_loaded_o(config_loaded),
        .config_error_o(config_error),
        // Configuration is complete before a held-reset DMA grant. Refresh
        // cadence must run even while that grant still holds CPU bootstrap.
        .periodic_enable_i(memory_ready_tm || state == BootDMA),
        .manual_refresh_req_i(state == InitCycle),
        .manual_refresh_dummy_i(!selected_fields[7]),
        .manual_refresh_count_i(4'd8),
        .manual_refresh_error_o(manual_error),
        .refresh_done_o(refresh_done)
    );

    // Readiness crosses as a stable level; startup never resets link receivers.
    always @(posedge cpu_clk_i) begin
        if (common_rst) begin
            memory_ready_meta <= 0;
            memory_ready_sync <= 0;
        end else begin
            memory_ready_meta <= memory_ready_tm;
            memory_ready_sync <= memory_ready_meta;
        end
    end
    assign memory_ready_o = memory_ready_sync & ~common_rst;
    assign config_active_o = !memory_ready_tm && (state != Fault);
    assign pad_data_o = (state == Internal144) ? scan_pins : bus_pad_data;
    assign pad_oe_o = (state == Internal144) ? 4'hf : bus_pad_oe;
    assign not_mem_rd_o = (state == Internal144) ? 1'b1 : bus_rd;
    assign not_mem_wrb_o = (state == Internal144) ? 4'hf : bus_wrb;
    assign not_mem_s_o = (state == Internal144) ? 5'h1f : bus_s;
    assign not_mem_rf_o = (state == Internal144) ? 1'b1 : bus_rf;

    // Only power reset invalidates retention. Ordinary reset restarts the
    // scheduler/controller, then Analyse reloads the last complete fields.
    // The valid flag is written on idle configuration acceptance; all fields
    // supplied by the static validation or ROM decoder meet bus bounds.
    always @(posedge tm_clk_i) begin
        if (power_rst_i) begin
            retained_fields <= DEFAULT_FIELDS;
            retained_config_valid_o <= 0;
        end else if (!rst_i && state == ApplyFields && config_ready && !analyse_reuse) begin
            retained_fields <= selected_fields;
            retained_config_valid_o <= 1;
        end
    end

    // Ordinary reset takes priority over scan, load and transaction progress.
    // Analyse is selected once in Decision after the reset is released.
    always @(posedge tm_clk_i) begin
        if (common_rst) begin
            state <= Decision;
            delay_count <= 0;
            internal_count <= 0;
            scan_pins <= 32'hffffffff;
            scan_sample_pending <= 0;
            scan_external <= 0;
            scan_selected <= 0;
            scan_pin <= 0;
            selected_pin <= 31;
            config_index <= 0;
            shadow_rom <= 0;
            config_wait_count <= 0;
            selected_fields <= DEFAULT_FIELDS;
            memory_ready_tm <= 0;
            analyse_reuse <= 0;
            retained_config_invalid_o <= 0;
            config_wait_limit_o <= 0;
        end else begin
            case (state)
                Decision: begin
                    if (analyse_i) begin
                        if (retained_config_valid_o) begin
                            selected_fields <= retained_fields;
                            analyse_reuse <= 1;
                            state <= ApplyFields;
                        end else begin
                            retained_config_invalid_o <= 1;
                            state <= Fault;
                        end
                    end else if (MEMORY_CONFIG_SOURCE == MEMORY_CONFIG_PINS) begin
                        delay_count <= 0;
                        state <= Delay144;
                    end else begin
                        selected_fields <= (MEMORY_CONFIG_SOURCE == MEMORY_CONFIG_PRESET) ?
                            memory_preset_fields(MEMORY_PRESET) : CUSTOM_FIELDS;
                        state <= ApplyFields;
                    end
                end
                Delay144: begin
                    if (clockin_ce_i) begin
                        if (delay_count == 143) begin
                            state <= Internal144;
                            internal_count <= 0;
                        end else begin
                            delay_count <= delay_count + 1;
                        end
                    end
                end

                Internal144: begin
                    // Model aperture: one Tm edge after each driven change.
                    if (scan_sample_pending) begin
                        scan_sample_pending <= 0;
                        if (!scan_external && !scan_selected && !mem_config_i) begin
                            scan_selected <= 1;
                            selected_pin <= (scan_pin <= 15 || scan_pin == 31) ? scan_pin : 5'd31;
                        end
                    end
                    if (clockin_ce_i) begin
                        if (internal_count >= 63 && internal_count <= 125 && internal_count[0]) begin
                            scan_pin <= scan_bit_index[4:0];
                            scan_pins <= scan_pins & ~(32'h1 << scan_bit_index);
                            scan_sample_pending <= 1;
                            if (internal_count == 63) begin
                                scan_external <= !mem_config_i;
                            end
                        end
                        if (internal_count == 143) begin
                            state <= LoadDefault;
                            config_index <= 0;
                        end else begin
                            internal_count <= internal_count + 1;
                        end
                    end
                end
                LoadDefault: begin
                    if (config_ready) begin
                        state <= ConfigRead;
                        config_wait_count <= 0;
                    end
                end

                // MemConfig travels through the bus end-T5 sample register;
                // completion consumes that saved bit, not the live input.
                // The ClockIn limit flag diagnoses prolonged reads; it does
                // not terminate or shorten the physical transaction.
                ConfigRead: begin
                    if (bus_busy && clockin_ce_i) begin
                        if (config_wait_count >= 14) begin
                            config_wait_limit_o <= 1;
                        end
                        if (config_wait_count != 31) begin
                            config_wait_count <= config_wait_count + 1;
                        end
                    end
                    if (bus_ready) begin
                        shadow_rom[config_index] <= ~bus_rdata[0];
                        state <= ConfigGap;
                    end
                end
                // The low request cycle rearms the bus and ensures the final
                // shadow-ROM bit is present before decoding all 36 bits.
                ConfigGap: begin
                    if (config_index == 35) begin
                        selected_fields <= scan_external ? decode_rom(shadow_rom) :
                            memory_preset_fields(scan_selected ? {27'b0, selected_pin} : 32'd31);
                        state <= ApplyFields;
                    end else begin
                        config_index <= config_index + 1;
                        config_wait_count <= 0;
                        state <= ConfigRead;
                    end
                end
                ApplyFields: begin
                    if (config_ready) begin
                        delay_count <= 0;
                        if (analyse_reuse) begin
                            state <= BootDMA;
                        end else if (POST_CONFIG_CLOCKIN_PERIODS == 0) begin
                            state <= InitCycle;
                        end else begin
                            state <= PostDelay;
                        end
                    end
                end

                PostDelay: begin
                    if (clockin_ce_i) begin
                        if (delay_count == POST_CONFIG_CLOCKIN_PERIODS - 1) begin
                            state <= InitCycle;
                        end else begin
                            delay_count <= delay_count + 1;
                        end
                    end
                end

                InitCycle: begin
                    if (refresh_done) begin
                        state <= InitGap;
                    end
                end
                // One held count8 request owns the entire zero-gap burst.
                // This final low cycle rearms manual ownership before Run.
                InitGap: begin
                    state <= BootDMA;
                end
                // Figure 5.14: configuration and initial refresh precede a
                // held-reset DMA grant, which precedes CPU bootstrap. Once
                // running, DMA must not lower readiness or stall internal RAM.
                BootDMA: begin
                    if (!dma_pending) begin
                        state <= Run;
                        memory_ready_tm <= 1;
                    end
                end
                Run: begin
                    if (bridge_req) begin
                        state <= NativeOwner;
                    end
                end
                NativeOwner: begin
                    if (bus_ready) begin
                        state <= Run;
                    end
                end
                Fault: begin
                    memory_ready_tm <= 0;
                end
                default: begin
                    state <= Fault;
                end
            endcase
            // Error handling overrides any ordinary state transition above.
            if (config_error || manual_error) begin
                state <= Fault;
                memory_ready_tm <= 0;
            end
        end
    end
endmodule
`default_nettype wire
