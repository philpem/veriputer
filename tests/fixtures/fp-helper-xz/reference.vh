// Independent legacy-operation references for four-state simulation.
// Keep the 128-bit scaled range comparison and direct shift/OR expression:
// their Verilog X/Z behaviour is the contract being checked. Do not replace
// these with the optimized bound or staged-jam implementations. Exact binary
// numerical expectations are checked separately by test_fp_convert/fp_arith.
    function reference_range;
        input [63:0] sig;
        input integer exp2;
        input negative;
        input integer sign_position;
        reg [127:0] limit_value, scaled;
        begin
            limit_value = 128'd1 << sign_position;
            if (sig == 0) begin
                reference_range = 1'b0;
            end else if (exp2 >= 0) begin
                if (exp2 > 63) reference_range = 1'b1;
                else begin
                    scaled = {64'd0, sig} << exp2;
                    reference_range = negative ? scaled > limit_value : scaled >= limit_value;
                end
            end else if (exp2 < -64) begin
                reference_range = 1'b0;
            end else begin
                scaled = limit_value << (-exp2);
                reference_range = negative ? {64'd0, sig} > scaled : {64'd0, sig} >= scaled;
            end
        end
    endfunction

    function [127:0] reference_jam;
        input [127:0] value;
        input signed [14:0] amount;
        begin
            if (amount <= 0) reference_jam = value;
            else if (amount >= 128) reference_jam = {127'd0, |value};
            else begin
                reference_jam = (value >> amount) | {127'd0, |(value << (128 - amount))};
            end
        end
    endfunction
