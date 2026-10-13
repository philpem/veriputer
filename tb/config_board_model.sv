// Functional board wiring, not an AD-resistor-vector configuration shortcut.
// Strap mode: 0 physical pin, 1 tied HIGH, 2 tied LOW, 3 inverted D0.
// ROM ownership exists only while notMemRd is LOW; all other undriven pins
// pull HIGH. External ROM stored bits are inverted by the selected wiring.
module config_board_model (
    input wire tm_clk_i, rst_i,
    input wire [1:0] strap_mode_i,
    input wire [4:0] strap_bit_i,
    input wire [35:0] config_rom_i,
    input wire [31:0] pad_data_i,
    input wire [3:0] pad_oe_i,
    input wire not_mem_s0_i, not_mem_rd_i, not_mem_rf_i,
    output reg [31:0] rom_data_o,
    output reg mem_config_o,
    output integer native_starts_o,
    output integer config_reads_o
);
    reg [31:0] word_addr = 0;
    reg [31:0] resolved_pad;
    reg [31:0] drive_mask;
    reg previous_s0 = 1, previous_rd = 1;
    reg configuration_read = 0;
    integer rom_index, lane, read_ticks = 0, s0_ticks = 0;

    initial begin config_reads_o = 0; native_starts_o = 0; end
    always @* begin
        rom_index = (word_addr - 32'h7fffff6c) >> 2;
        rom_data_o = 32'hdeadbeef;
        if (word_addr >= 32'h7fffff6c && word_addr <= 32'h7ffffff8)
            rom_data_o = {32{config_rom_i[rom_index]}};
        else if (word_addr == 32'h7ffffffc) rom_data_o = 32'h006f4e4d;
        else if (word_addr == 32'h7fffff00) rom_data_o = 32'h0e604a22;
        drive_mask = 0;
        for (lane = 0; lane < 4; lane = lane + 1)
            drive_mask[8*lane +: 8] = {8{pad_oe_i[lane]}};
        resolved_pad = (pad_data_i & drive_mask) |
                       ((not_mem_rd_i ? 32'hffffffff : rom_data_o) & ~drive_mask);
        case (strap_mode_i)
            0: mem_config_o = resolved_pad[strap_bit_i];
            1: mem_config_o = 1;
            2: mem_config_o = 0;
            default: mem_config_o = ~resolved_pad[0];
        endcase
    end

    // Observe settled outputs between controller edges. No FSM/state probes.
    always @(negedge tm_clk_i) begin
        if (rst_i) begin
            previous_s0 = 1;
            previous_rd = 1;
            configuration_read = 0;
            config_reads_o = 0;
            native_starts_o = 0;
            read_ticks = 0;
            s0_ticks = 0;
        end else begin
            if (previous_s0 && !not_mem_s0_i && not_mem_rf_i) begin
                if (pad_oe_i !== 4'hf || pad_data_i[1] !== 1'b1)
                    $fatal(1, "configuration/native read address was not driven");
                word_addr = pad_data_i & 32'hfffffffc;
                configuration_read = word_addr >= 32'h7fffff6c &&
                                     word_addr <= 32'h7ffffff8;
                if (!configuration_read) native_starts_o = native_starts_o + 1;
                if (configuration_read &&
                    word_addr !== 32'h7fffff6c + 4 * config_reads_o)
                    $fatal(1, "scan address %h expected index%0d", word_addr, config_reads_o);
            end
            if (configuration_read) begin
                if (!not_mem_s0_i) s0_ticks = s0_ticks + 1;
                if (!not_mem_rd_i) begin
                    read_ticks = read_ticks + 1;
                    if (pad_oe_i !== 0)
                        $fatal(1, "ROM/controller data contention");
                end
                if (!previous_rd && not_mem_rd_i) begin
                    // Default T4+T5=8Tm, T2..T5=16Tm for every scan read.
                    if (read_ticks != 8 || s0_ticks != 16)
                        $fatal(1, "configuration did not retain default timing %0d/%0d", read_ticks, s0_ticks);
                    config_reads_o = config_reads_o + 1;
                    if (config_reads_o > 36) $fatal(1, "extra configuration read");
                    read_ticks = 0;
                    s0_ticks = 0;
                    configuration_read = 0;
                end
            end
            previous_s0 = not_mem_s0_i;
            previous_rd = not_mem_rd_i;
        end
    end
endmodule
