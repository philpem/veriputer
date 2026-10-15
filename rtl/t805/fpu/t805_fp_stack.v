// Tagged T805 FPU stack and auxiliary-context interface (ACWG appendix G).
// Binary32 uses bits[31:0] and a clear precision bit; binary64 uses all bits
// and a set bit. This is an implementation representation, not a claim about
// Inmos's internal register encoding. Separate numerical engines supply results.
// No reset port: ACWG 9.2 leaves the FPU uninitialised. The owner must suppress
// en_i during reset/START. Software establishes defined stack contents.
module t805_fp_stack (
    input wire clk_i,
    input wire en_i,
    input wire restore_i,
    input wire [389:0] context_i,
    output wire [389:0] context_o,
    input wire [3:0] op_i,
    input wire extended_i,
    input wire [63:0] extended_data_i,
    input wire [63:0] second_data_i,
    input wire [63:0] data_i,
    input wire double_i,
    output reg [63:0] fa_o,
    output reg [63:0] fb_o,
    output reg [63:0] fc_o,
    output reg [2:0] extended_o,
    output reg [63:0] fa_extended_o,
    output reg [63:0] fb_extended_o,
    output reg [63:0] fc_extended_o,
    output reg [2:0] double_o
);
    localparam [3:0] StackPush = 4'd1, StackPop = 4'd2,
                     StackDup = 4'd3, StackRev = 4'd4, StackDropTwo = 4'd5,
                     StackReplace = 4'd6, StackBinary = 4'd7, StackCombined = 4'd8, StackRemainder = 4'd9;
    assign context_o = {fa_o,fb_o,fc_o,double_o,extended_o,
                        fa_extended_o,fb_extended_o,fc_extended_o};
    always @(posedge clk_i) begin
        if (restore_i) begin
            {fa_o,fb_o,fc_o,double_o,extended_o,
             fa_extended_o,fb_extended_o,fc_extended_o} <= context_i;
        end else if (en_i) begin
            case (op_i)
                StackPush: begin
                    fa_extended_o <= extended_data_i;
                    fb_extended_o <= fa_extended_o;
                    fc_extended_o <= fb_extended_o;
                    extended_o <= {extended_o[1:0], extended_i};
                    fa_o <= double_i ? data_i : {32'd0, data_i[31:0]};
                    fb_o <= fa_o;
                    fc_o <= fb_o;
                    double_o <= {double_o[1:0], double_i};
                end
                StackPop: begin
                    fa_extended_o <= fb_extended_o;
                    fb_extended_o <= fc_extended_o;
                    extended_o <= {extended_o[2], extended_o[2:1]};
                    fa_o <= fb_o;
                    fb_o <= fc_o;
                    // FC becomes undefined. Retain it as a deterministic
                    // policy matching the model, including its precision tag.
                    double_o <= {double_o[2], double_o[2:1]};
                end
                StackDup: begin
                    fb_extended_o <= fa_extended_o;
                    fc_extended_o <= fb_extended_o;
                    extended_o <= {extended_o[1:0], extended_o[0]};
                    fb_o <= fa_o;
                    fc_o <= fb_o;
                    double_o <= {double_o[1:0], double_o[0]};
                end
                StackRev: begin
                    fa_extended_o <= fb_extended_o;
                    fb_extended_o <= fa_extended_o;
                    extended_o <= {extended_o[2], extended_o[0], extended_o[1]};
                    fa_o <= fb_o;
                    fb_o <= fa_o;
                    double_o <= {double_o[2], double_o[0], double_o[1]};
                end
                StackReplace: begin
                    fa_extended_o <= extended_data_i;
                    extended_o[0] <= extended_i;
                    fa_o <= double_i ? data_i : {32'd0, data_i[31:0]};
                    double_o[0] <= double_i;
                end
                StackBinary: begin
                    fa_extended_o <= extended_data_i;
                    fb_extended_o <= fc_extended_o;
                    extended_o <= {extended_o[2], extended_o[2], extended_i};
                    fa_o <= double_i ? data_i : {32'd0, data_i[31:0]};
                    fb_o <= fc_o;
                    double_o <= {double_o[2], double_o[2], double_i};
                end
                StackRemainder: begin
                    fa_o <= double_i ? data_i : {32'd0,data_i[31:0]};
                    fb_o <= double_i ? second_data_i : {32'd0,second_data_i[31:0]};
                    double_o[1:0] <= {2{double_i}};
                    extended_o[1:0] <= 2'd0;
                    fa_extended_o <= 64'd0; fb_extended_o <= 64'd0;
                end
                StackCombined: begin
                    fa_o <= double_i ? data_i : {32'd0,data_i[31:0]};
                    fc_o <= fb_o;
                    double_o <= {double_o[1],double_o[1],double_i};
                    fa_extended_o <= extended_data_i;
                    fc_extended_o <= fb_extended_o;
                    extended_o <= {extended_o[1],extended_o[1],extended_i};
                end
                StackDropTwo: begin
                    fa_extended_o <= fc_extended_o;
                    fb_extended_o <= fc_extended_o;
                    extended_o <= {3{extended_o[2]}};
                    fa_o <= fc_o;
                    fb_o <= fc_o;
                    // Both discarded slots are undefined. Hold the old FC.
                    double_o <= {3{double_o[2]}};
                end
                default: begin end
            endcase
        end
    end
endmodule
