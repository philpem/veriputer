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

    // The arithmetic engine at 910725f used a procedural binary search.
    // An unknown-only upper half does not displace lower known bits.
    function [6:0] reference_leading128;
        input [127:0] value;
        reg [127:0] remaining;
        reg [6:0] position;
        begin
            remaining = value;
            position = 0;
            if (|remaining[127:64]) begin
                remaining = remaining >> 64;
                position = position + 7'd64;
            end
            if (|remaining[63:32]) begin
                remaining = remaining >> 32;
                position = position + 7'd32;
            end
            if (|remaining[31:16]) begin
                remaining = remaining >> 16;
                position = position + 7'd16;
            end
            if (|remaining[15:8]) begin
                remaining = remaining >> 8;
                position = position + 7'd8;
            end
            if (|remaining[7:4]) begin
                remaining = remaining >> 4;
                position = position + 7'd4;
            end
            if (|remaining[3:2]) begin
                remaining = remaining >> 2;
                position = position + 7'd2;
            end
            if (remaining[1])
                position = position + 1'b1;
            reference_leading128 = position;
        end
    endfunction

    // The converter at 910725f uses this ascending scan on X/Z inputs.
    // It also gives the numerical highest set bit for binary inputs.
    function [5:0] reference_leading64;
        input [63:0] value;
        integer bit_index;
        begin
            reference_leading64 = 0;
            for (bit_index = 0; bit_index < 64; bit_index = bit_index + 1)
                if (value[bit_index])
                    reference_leading64 = bit_index[5:0];
        end
    endfunction
