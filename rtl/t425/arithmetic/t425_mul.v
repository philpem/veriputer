// Selectable unsigned 32x32+32 multiplier, with optional signed short operand.
// start_i is sampled on the accepted decode edge. Full-width completion is
// visible before the final iteration edge, allowing a core commit on that edge.
// short_i scans abs(b_i); its signed product is used by PROD's low-word result.
// No instruction timing padding belongs here. Reset cancels an active request.
`default_nettype none
module t425_mul #(
    parameter integer MUL_ALGORITHM = MULTIPLIER_SHIFT_ADD
)(
    input wire clk_i,
    input wire rst_i,
    input wire start_i,
    input wire [31:0] a_i,
    input wire [31:0] b_i,
    input wire [31:0] add_i,
    input wire short_i,
    output wire [63:0] product_o,
    output wire done_o
);
    `include "t425_algorithms.vh"

    generate
        if (MUL_ALGORITHM == MULTIPLIER_SHIFT_ADD) begin : g_shift_add
            reg busy_q;
            reg short_q;
            reg negate_q;
            reg [5:0] remaining_q;
            reg [63:0] acc_q;
            reg [63:0] addend_q;
            reg [31:0] multiplier_q;
            reg [63:0] result_q;
            wire [63:0] final_sum = acc_q + (multiplier_q[0] ? addend_q : 64'd0);
            wire [63:0] signed_sum = negate_q ? (~final_sum + 64'd1) : final_sum;
            // Zero short operands still have a completion edge immediately after start.
            assign done_o = busy_q && (short_q ? (multiplier_q <= 32'd1)
                                                       : (remaining_q == 6'd1));
            assign product_o = done_o ? signed_sum : result_q;

            always @(posedge clk_i) begin
                if (rst_i) begin
                    busy_q <= 1'b0;
                    short_q <= 1'b0;
                    negate_q <= 1'b0;
                    remaining_q <= 6'd0;
                    // Private partial state is overwritten by every accepted
                    // start. busy_q masks it until then; result_q remains the
                    // defined reset/idle output.
                    result_q <= 64'd0;
                end else if (busy_q) begin
                    // Ignore new requests until this operation has completed.
                    if (done_o) begin
                        result_q <= signed_sum;
                        busy_q <= 1'b0;
                    end else begin
                        acc_q <= final_sum;
                        addend_q <= addend_q << 1;
                        multiplier_q <= multiplier_q >> 1;
                        remaining_q <= remaining_q - 6'd1;
                    end
                end else if (start_i) begin
                    busy_q <= 1'b1;
                    short_q <= short_i;
                    negate_q <= short_i && b_i[31];
                    remaining_q <= 6'd32;
                    acc_q <= {32'd0, add_i};
                    addend_q <= {32'd0, a_i};
                    multiplier_q <= (short_i && b_i[31]) ? (~b_i + 32'd1) : b_i;
                end
            end
        end else if (MUL_ALGORITHM == MULTIPLIER_BOOTH_RADIX4) begin : g_booth_radix4
            reg busy_q;
            reg negate_q;
            reg [5:0] remaining_q;
            reg [63:0] acc_q;
            reg [63:0] addend_q;
            // Unsigned B needs a leading zero as well as Booth's previous bit.
            // The seventeenth group corrects a negative top digit for bit31=1.
            reg [33:0] multiplier_q;
            reg [63:0] result_q;
            reg [63:0] final_sum;
            wire [31:0] magnitude = (short_i && b_i[31]) ? (~b_i + 32'd1) : b_i;
            wire [63:0] signed_sum = negate_q ? (~final_sum + 64'd1) : final_sum;

            function [5:0] short_steps;
                input [31:0] value;
                reg [5:0] length;
                integer i;
                begin
                    length = 6'd0;
                    for (i = 0; i < 32; i = i + 1) begin
                        if (value[i]) length = i[5:0] + 6'd1;
                    end
                    // ceil((bit_length(value)+1)/2), including the top carry.
                    // Zero still completes on the first edge following start.
                    short_steps = (length >> 1) + 6'd1;
                end
            endfunction

            // Accumulation is explicitly modulo 2^64. Truncating a shifted
            // digit multiple preserves every output bit, including the LMUL
            // addend's low-to-high carry; no signed expression sizing is used.
            always @* begin
                case (multiplier_q[2:0])
                    3'b001, 3'b010: final_sum = acc_q + addend_q;
                    3'b011: final_sum = acc_q + (addend_q << 1);
                    3'b100: final_sum = acc_q - (addend_q << 1);
                    3'b101, 3'b110: final_sum = acc_q - addend_q;
                    default: final_sum = acc_q;
                endcase
            end

            assign done_o = busy_q && (remaining_q == 6'd1);
            assign product_o = done_o ? signed_sum : result_q;

            always @(posedge clk_i) begin
                if (rst_i) begin
                    busy_q <= 1'b0;
                    negate_q <= 1'b0;
                    remaining_q <= 6'd0;
                    acc_q <= 64'd0;
                    addend_q <= 64'd0;
                    multiplier_q <= 34'd0;
                    result_q <= 64'd0;
                end else if (busy_q) begin
                    // Requests while busy, including the completion edge,
                    // are ignored, exactly as in the shift-and-add unit.
                    if (done_o) begin
                        result_q <= signed_sum;
                        busy_q <= 1'b0;
                    end else begin
                        acc_q <= final_sum;
                        addend_q <= addend_q << 2;
                        multiplier_q <= multiplier_q >> 2;
                        remaining_q <= remaining_q - 6'd1;
                    end
                end else if (start_i) begin
                    busy_q <= 1'b1;
                    negate_q <= short_i && b_i[31];
                    remaining_q <= short_i ? short_steps(magnitude) : 6'd17;
                    acc_q <= {32'd0, add_i};
                    addend_q <= {32'd0, a_i};
                    multiplier_q <= {1'b0, magnitude, 1'b0};
                end
            end
        end else if (MUL_ALGORITHM == MULTIPLIER_INFERRED_DSP) begin : g_inferred_dsp
            reg [1:0] phase_q;
            reg [31:0] a_q, b_q, add_q;
            reg negate_q;
            reg [31:0] low_low_q, low_high_q, high_low_q, high_high_q;
            reg [63:0] raw_q;
            reg [63:0] result_q;
            wire [31:0] magnitude = (short_i && b_i[31]) ? (~b_i + 32'd1) : b_i;
            // The two cross products need 33 bits before shifting by 16.
            wire [32:0] cross_sum = {1'b0, low_high_q} + {1'b0, high_low_q};
            wire [63:0] sum = raw_q + {32'd0, add_q};
            wire [63:0] signed_sum = negate_q ? (~sum + 64'd1) : sum;

            // Four portable 16x16 expressions fit common FPGA DSP multipliers.
            // Register each partial product before the wide reconstruction;
            // registering a single 32x32 expression can leave the DSP outputs
            // unregistered after synthesis splits it into smaller multipliers.
            // Datapath registers intentionally have no reset. The phase valid
            // state cancels requests, and result_q supplies the reset/idle value.
            // This lets synthesis absorb operand/product registers into DSPs.
            always @(posedge clk_i) begin
                low_low_q <= a_q[15:0] * b_q[15:0];
                low_high_q <= a_q[15:0] * b_q[31:16];
                high_low_q <= a_q[31:16] * b_q[15:0];
                high_high_q <= a_q[31:16] * b_q[31:16];
                raw_q <= {high_high_q, low_low_q} + {15'd0, cross_sum, 16'd0};
                if (!rst_i && (phase_q == 2'd0) && start_i) begin
                    a_q <= a_i;
                    b_q <= magnitude;
                    add_q <= add_i;
                    negate_q <= short_i && b_i[31];
                end
            end

            // Capture, partial products, reconstruction, then commit. New
            // requests during all three busy phases, including commit, are
            // ignored. PROD uses the same fixed pipeline as the full operations.
            assign done_o = (phase_q == 2'd3);
            assign product_o = done_o ? signed_sum : result_q;
            always @(posedge clk_i) begin
                if (rst_i) begin
                    phase_q <= 2'd0;
                    result_q <= 64'd0;
                end else if (phase_q != 2'd0) begin
                    if (done_o) begin
                        result_q <= signed_sum;
                        phase_q <= 2'd0;
                    end else begin
                        phase_q <= phase_q + 2'd1;
                    end
                end else if (start_i) begin
                    phase_q <= 2'd1;
                end
            end
        end else begin : g_invalid_algorithm
            invalid_mul_algorithm invalid_configuration();
        end
    endgenerate
endmodule
`default_nettype wire
