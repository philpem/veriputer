// Four-state reset visibility: uninitialised private partial state must never
// escape through the public result, including cancellation before completion.
`timescale 1ns/1ps
module tb_t425_mul_reset;
    reg clk = 0;
    reg rst = 1;
    reg start = 0;
    reg [31:0] a, b, addend;
    wire [63:0] product;
    wire done;
    t425_mul dut(.clk_i(clk), .rst_i(rst), .start_i(start),
        .a_i(a), .b_i(b), .add_i(addend), .short_i(1'b0),
        .product_o(product), .done_o(done));
    task clock_edge;
        begin #5; clk = 1; #1; clk = 0; #4; end
    endtask
    task check_zero;
        begin
            if (done !== 1'b0 || product !== 64'd0)
                $fatal(1, "private multiplier state escaped reset/idle");
        end
    endtask
    initial begin
        clock_edge; check_zero;
        rst = 0;
        repeat (3) begin clock_edge; check_zero; end
        // Unknown operands contaminate the partial state, then reset cancels
        // the operation before its result can become visible.
        start = 1; clock_edge; start = 0;
        repeat (7) clock_edge;
        rst = 1; clock_edge; check_zero;
        rst = 0;
        repeat (35) begin clock_edge; check_zero; end
        a = 32'hffffffff; b = 3; addend = 1; start = 1; clock_edge; start = 0;
        repeat (31) clock_edge;
        if (done !== 1'b1 || product !== 64'h00000002fffffffe)
            $fatal(1, "restart did not replace unknown partial state");
        clock_edge;
        if (done !== 1'b0 || product !== 64'h00000002fffffffe)
            $fatal(1, "completed result was not held");
        $display("PASS multiplier four-state reset and restart");
        $finish;
    end
endmodule
