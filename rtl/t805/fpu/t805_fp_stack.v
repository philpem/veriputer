// Tagged raw-value stack for T805 FPU bring-up (ACWG appendix G, pp149-152).
// Binary32 uses bits[31:0] and a clear precision bit; binary64 uses all bits
// and a set bit. This is an implementation representation, not a claim about
// Inmos's internal register encoding. Numerical operations are added later.
// No reset port: ACWG 9.2 leaves the FPU uninitialised. The owner must suppress
// en_i during reset/START. Software establishes defined stack contents.
module t805_fp_stack (
    input wire clk_i,
    input wire en_i,
    input wire [2:0] op_i,
    input wire [63:0] data_i,
    input wire double_i,
    output reg [63:0] fa_o,
    output reg [63:0] fb_o,
    output reg [63:0] fc_o,
    output reg [2:0] double_o
);
    localparam [2:0] StackPush = 3'd1, StackPop = 3'd2,
                     StackDup = 3'd3, StackRev = 3'd4;
    always @(posedge clk_i) begin
        if (en_i) begin
            case (op_i)
                StackPush: begin
                    fa_o <= double_i ? data_i : {32'd0, data_i[31:0]};
                    fb_o <= fa_o;
                    fc_o <= fb_o;
                    double_o <= {double_o[1:0], double_i};
                end
                StackPop: begin
                    fa_o <= fb_o;
                    fb_o <= fc_o;
                    // FC becomes undefined. Retain it as a deterministic
                    // policy matching the model, including its precision tag.
                    double_o <= {double_o[2], double_o[2:1]};
                end
                StackDup: begin
                    fb_o <= fa_o;
                    fc_o <= fb_o;
                    double_o <= {double_o[1:0], double_o[0]};
                end
                StackRev: begin
                    fa_o <= fb_o;
                    fb_o <= fa_o;
                    double_o <= {double_o[2], double_o[0], double_o[1]};
                end
                default: begin end
            endcase
        end
    end
endmodule
