`timescale 1ns/1ps
// Hardware-boundary Event handshake, using ordinary public link bootstrap.
module tb_event_hw_sync #(
    parameter integer ATTACHED = 0,
    parameter integer HELD_RESET_REQUEST = 1
);
    reg clk = 0, tm_clk = 0, rst = 1;
    reg request = (HELD_RESET_REQUEST != 0);
    always #5 clk = ~clk;
    always #2.5 tm_clk = ~tm_clk;
    reg [7:0] rx = 0;
    reg valid = 0;
    wire rx_ack, ack, waiting, error;
    reg [7:0] image [0:255];
    integer count, n;
    string path;
    generate
        if (ATTACHED != 0) begin : g_attached
            t425_memory_top #(.MEMORY_CONFIG_SOURCE(1)) dut (
                .clk_i(clk), .tm_clk_i(tm_clk), .rst_i(rst), .power_rst_i(rst),
                .clockin_ce_i(1'b0), .mem_config_i(1'b0), .mem_wait_i(1'b0),
                .dma_req_i(1'b0), .pad_data_i(32'd0),
                .tick_i(1'b0), .analyse_i(1'b0), .errorin_i(1'b0),
                .eventreq_i(request), .eventack_o(ack), .eventwaiting_o(waiting),
                .bootfromrom_i(1'b0), .error_o(error),
                .link0_in_d_i(rx), .link0_in_valid_i(valid), .link0_in_ack_o(rx_ack),
                .link0_out_ack_i(1'b0), .link1_out_ack_i(1'b0),
                .link1_in_d_i(8'd0), .link1_in_valid_i(1'b0),
                .link2_out_ack_i(1'b0), .link2_in_d_i(8'd0), .link2_in_valid_i(1'b0),
                .link3_out_ack_i(1'b0), .link3_in_d_i(8'd0), .link3_in_valid_i(1'b0));
        end else begin : g_native
            t425_hw dut (
                .clk_i(clk), .rst_i(rst), .tick_i(1'b0),
                .ext_mem_ready_i(1'b0), .ext_mem_rdata_i(32'd0),
                .analyse_i(1'b0), .errorin_i(1'b0), .memory_init_hold_i(1'b0),
                .eventreq_i(request), .eventack_o(ack), .eventwaiting_o(waiting),
                .bootfromrom_i(1'b0), .error_o(error),
                .link0_in_d_i(rx), .link0_in_valid_i(valid), .link0_in_ack_o(rx_ack),
                .link0_out_ack_i(1'b0), .link1_out_ack_i(1'b0),
                .link1_in_d_i(8'd0), .link1_in_valid_i(1'b0),
                .link2_out_ack_i(1'b0), .link2_in_d_i(8'd0), .link2_in_valid_i(1'b0),
                .link3_out_ack_i(1'b0), .link3_in_d_i(8'd0), .link3_in_valid_i(1'b0));
        end
    endgenerate
    task send_byte(input [7:0] value);
        begin
            @(negedge clk); rx = value; valid = 1;
            #0.1;
            while (!rx_ack) begin @(negedge clk); #0.1; end
            @(posedge clk); #0.1; valid = 0;
        end
    endtask
    task event_cycle(input integer phase_offset);
        begin
            wait(waiting);
            @(negedge clk); #(phase_offset); request = 1;
            wait(ack);
            repeat (20) begin
                @(negedge clk);
                if (!ack) $fatal(1, "ACK dropped while request remained high");
            end
            // The raw falling edge cannot directly rearm the core/clear ACK.
            @(negedge clk); #1; request = 0;
            repeat (2) begin
                @(posedge clk); #0.1;
                if (!ack) $fatal(1, "raw EventReq bypassed synchronisation");
            end
            @(posedge clk); #0.1;
            if (ack) $fatal(1, "synchronised request low did not clear ACK");
        end
    endtask
    initial begin
        if (!$value$plusargs("IMAGE=%s", path)) $fatal(1, "IMAGE required");
        $readmemh(path, image);
        count = {24'd0, image[0]};
        // The native wrapper permits a one-edge synchronous reset. Attached
        // memory needs its documented reset interval in both clock domains.
        repeat (ATTACHED != 0 ? 6 : 1) @(negedge clk);
        #0.1; rst = 0;
        if (HELD_RESET_REQUEST == 0) request = 1;
        for (n = 0; n <= count; n = n + 1) send_byte(image[n]);
        if (HELD_RESET_REQUEST != 0) begin
            // A request present throughout reset is ignored until low/high.
            wait(waiting);
            repeat (20) begin
                @(negedge clk);
                if (ack) $fatal(1, "request held high across reset was consumed");
            end
        end else begin
            // A fresh high immediately after release must survive bootstrap.
            wait(ack);
            @(negedge clk);
        end
        request = 0;
        repeat (4) @(negedge clk);
        event_cycle(1);
        event_cycle(4);
        @(negedge clk); rst = 1;
        @(posedge clk); #0.1;
        if (ack || waiting) $fatal(1, "reset did not cancel Event handshake");
        $display("hardware Event synchronisation PASS attached=%0d", ATTACHED);
        $finish;
    end
    always @(negedge clk) if (!rst && error) $fatal(1, "CPU fatal error");
    initial begin #100000; $fatal(1, "hardware Event test timeout"); end
endmodule
