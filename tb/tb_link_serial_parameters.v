// Public-wire boundary check for the supported 16-bit timing domain.
module tb_link_serial_parameters #(
    parameter integer CLKS_PER_BIT = 5041,
    parameter integer OVERSAMPLE = 1
);
    reg clk = 0, rst = 1, serial_in = 0;
    wire valid;
    wire [7:0] data;
    integer bit_index;
    reg [7:0] payload = 8'ha5;
    link_serial #(.CLKS_PER_BIT(CLKS_PER_BIT), .OVERSAMPLE(OVERSAMPLE)) dut (
        .clk_i(clk), .rst_i(rst), .ser_in_i(serial_in), .ser_out_o(),
        .par_tx_valid_i(1'b0), .par_tx_d_i(8'd0), .par_tx_ack_o(),
        .par_rx_ack_i(1'b0), .par_rx_valid_o(valid), .par_rx_d_o(data));
    task tick;
        begin #1; clk = 1; #1; clk = 0; end
    endtask
    task send_bit;
        input value;
        integer clock_index;
        begin
            serial_in = value;
            for (clock_index = 0; clock_index < CLKS_PER_BIT; clock_index = clock_index + 1)
                tick();
        end
    endtask
    initial begin
        tick(); tick(); rst = 0;
        repeat (20) tick();
        send_bit(1'b1); send_bit(1'b1);
        for (bit_index = 0; bit_index < 8; bit_index = bit_index + 1)
            send_bit(payload[bit_index]);
        send_bit(1'b0);
        repeat (20) tick();
        if (!valid || data !== payload) begin
            $display("FAIL serial boundary CPB=%0d valid=%b data=%h", CLKS_PER_BIT, valid, data);
            $finish(1);
        end
        $display("serial parameter boundary PASS CPB=%0d", CLKS_PER_BIT);
        $finish;
    end
endmodule
