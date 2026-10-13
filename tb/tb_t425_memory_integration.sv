`timescale 1ns/1ps
// Integration fixture: native public top ports, bundled bridge, and pin bus.
// Functional ROM drives only the controller read-data phase.
module rom_bus_case #(parameter integer TM = 4, parameter integer WAIT_TM = 0)(output reg done = 0);
    reg cpu_clk = 0, ctrl_clk = 1, rst = 1;
    time last_cpu_rise = 0;
    time last_ctrl_rise = 0;
    always @(posedge cpu_clk) last_cpu_rise = $time;
    always @(posedge ctrl_clk) last_ctrl_rise = $time;
    always #2 cpu_clk = ~cpu_clk;
    always #1 ctrl_clk = ~ctrl_clk;
    wire rom = 1, boot = 0, valid = 0;
    wire [7:0] rx = 0;
    wire ack, req, wr, ready, trace;
    wire [31:0] addr, wdata, rdata, pc, a;
    wire [3:0] be, fn;
    wire [31:0] op;
    t425_top #(.MEMORY_BACKEND(1), .INT_RAM_WORDS(0), .SELF_TICK(0)) dut(
        .memory_init_hold_i(1'b0),
        .clk_i(cpu_clk), .rst_i(rst), .tick_i(1'b0), .analyse_i(1'b0),
        .errorin_i(1'b0), .eventreq_i(1'b0), .bootfromrom_i(rom),
        .boot_iptr_i(32'h80000070), .boot_en_i(boot), .load_en_i(1'b0),
        .load_widx_i(32'b0), .load_data_i(32'b0),
        .ext_mem_req_o(req), .ext_mem_addr_o(addr), .ext_mem_wr_o(wr),
        .ext_mem_wbe_o(be), .ext_mem_wdata_o(wdata),
        .ext_mem_ready_i(ready), .ext_mem_rdata_i(rdata),
        .trace_valid_o(trace), .trace_pc_o(pc), .trace_a_o(a),
        .trace_fn_o(fn), .trace_op_o(op),
        .link0_in_d_i(rx), .link0_in_valid_i(valid), .link0_in_ack_o(ack),
        .link0_out_ack_i(1'b0), .link1_out_ack_i(1'b0),
        .link1_in_d_i(8'b0), .link1_in_valid_i(1'b0),
        .link2_out_ack_i(1'b0), .link2_in_d_i(8'b0), .link2_in_valid_i(1'b0),
        .link3_out_ack_i(1'b0), .link3_in_d_i(8'b0), .link3_in_valid_i(1'b0));
    wire ctrl_req, ctrl_wr, ctrl_ready;
    wire [31:0] ctrl_addr, ctrl_wdata, ctrl_rdata;
    wire [3:0] ctrl_be;
    wire [31:0] pad_out;
    reg [31:0] pad_in;
    wire [3:0] pad_oe, not_wrb;
    wire not_rd, busy;
    wire [4:0] not_s;
    reg [31:0] rom_addr = 0;
    reg previous_s0 = 1, previous_busy = 0;
    integer pin_ticks = 0, pin_cycles = 0, traces = 0;

    mem_t425_bridge bridge (
        .cpu_clk_i(cpu_clk), .ctrl_clk_i(ctrl_clk), .rst_i(rst),
        .mem_req_i(req), .mem_addr_i(addr), .mem_wr_i(wr),
        .mem_wbe_i(be), .mem_wdata_i(wdata),
        .mem_ready_o(ready), .mem_rdata_o(rdata),
        .ctrl_req_o(ctrl_req), .ctrl_addr_o(ctrl_addr), .ctrl_wr_o(ctrl_wr),
        .ctrl_wbe_o(ctrl_be), .ctrl_wdata_o(ctrl_wdata),
        .ctrl_ready_i(ctrl_ready), .ctrl_rdata_i(ctrl_rdata)
    );
    mem_t425bus #(.T1_TM(TM), .T2_TM(TM), .T3_TM(TM),
                  .T4_TM(TM), .T5_TM(TM), .T6_TM(TM)) controller (
        .config_load_i(1'b0), .config_fields_i(47'b0),
        .manual_refresh_req_i(1'b0), .manual_refresh_dummy_i(1'b0),
        .manual_refresh_count_i(4'd1), .periodic_enable_i(1'b0),
        .config_ready_o(), .config_loaded_o(), .config_error_o(),
        .refresh_done_o(), .manual_refresh_error_o(),
        .dma_req_i(1'b0), .dma_enable_i(1'b0), .dma_granted_o(), .dma_pending_o(),
        .clk_i(ctrl_clk), .rst_i(rst), .clockin_tick_i(1'b0),.not_mem_rf_o(),.refresh_pending_o(),.mem_wait_i(busy && pin_ticks < WAIT_TM),.req_i(ctrl_req), .wr_i(ctrl_wr),
        .addr_i(ctrl_addr), .wbe_i(ctrl_be), .wdata_i(ctrl_wdata),
        .ready_o(ctrl_ready), .rdata_o(ctrl_rdata), .pad_data_i(pad_in),
        .pad_data_o(pad_out), .pad_oe_o(pad_oe), .not_mem_rd_o(not_rd),
        .not_mem_wrb_o(not_wrb), .not_mem_s_o(not_s), .busy_o(busy)
    );

    always @* begin
        pad_in = 0;
        if (!not_rd) begin
            case (rom_addr)
                32'h7ffffffc: pad_in = 32'h006f4e4d;
                32'h7fffff00: pad_in = 32'h0e604a22;
                default: pad_in = 0;
            endcase
        end
    end

    // Sample settled outputs halfway between controller rising edges.
    always @(negedge ctrl_clk) begin
        if (rst) begin
            previous_s0 = 1;
            previous_busy = 0;
            pin_ticks = 0;
            pin_cycles = 0;
        end else begin
            if (previous_s0 && !not_s[0]) begin
                if (pad_oe !== 4'hf || pad_out[1:0] !== 2'b11)
                    $fatal(1, "invalid ROM address phase");
                rom_addr = pad_out & 32'hfffffffc;
            end
            if (!not_rd && (pad_oe !== 0 || not_wrb !== 4'hf))
                $fatal(1, "ROM read contention or write strobes");
            if (!previous_busy && busy && last_ctrl_rise != last_cpu_rise)
                $fatal(1, "T1 start did not align with processor rising edge");
            if (busy) pin_ticks = pin_ticks + 1;
            if (previous_busy && !busy) begin
                if ((WAIT_TM == 0 && pin_ticks != 6 * TM) ||
                    (WAIT_TM != 0 && (pin_ticks <= WAIT_TM || pin_ticks % 2 != 0)))
                    $fatal(1, "pin cycle %0d Tm expected %0d", pin_ticks, 6 * TM);
                pin_cycles = pin_cycles + 1;
                pin_ticks = 0;
            end
            previous_s0 = not_s[0];
            previous_busy = busy;
        end
    end

    reg native_pending = 0;
    reg [68:0] native_payload;
    always @(negedge cpu_clk) begin
        if (rst || !req) native_pending = 0;
        else if (!native_pending) begin
            native_pending = 1;
            native_payload = {addr, wr, be, wdata};
        end else if ({addr, wr, be, wdata} !== native_payload)
            $fatal(1, "native payload changed while waiting");
        if (!rst && ready && busy)
            $fatal(1, "native response preceded pin-cycle completion");
        if (!rst && trace && !done) begin
            if (traces == 0 && (pc !== 32'h7ffffffe || a !== 0 || fn !== 0 || op !== 32'hffffff00))
                $fatal(1, "ROM entry trace %h A%h", pc, a);
            if (traces == 1) begin
                if (pc !== 32'h7fffff00 || a !== 42 || fn !== 4 || op !== 42 || pin_cycles < 2)
                    $fatal(1, "ROM jump/program trace %h A%h cycles%0d", pc, a, pin_cycles);
                $display("integrated ROM native/bridge/controller %0dTm wait%0d PASS", 6 * TM, WAIT_TM);
                done = 1;
            end
            traces = traces + 1;
        end
    end

    initial begin
        repeat (6) @(negedge cpu_clk);
        // Both domains sample their final reset edge at the CPU falling edge.
        // Release between controller edges, so phase zero starts on CPU rise.
        #0.1;
        rst = 0;
    end
endmodule

module tb_t425_memory_integration;
    wire done_default, done_fast, done_wait;
    rom_bus_case #(4) default_timing(done_default);
    rom_bus_case #(1) fast_timing(done_fast);
    rom_bus_case #(1, 40) waited_timing(done_wait);
    initial begin
        wait (done_default && done_fast && done_wait);
        $finish;
    end
    initial begin
        #10000;
        $fatal(1, "integrated ROM timeout");
    end
endmodule
