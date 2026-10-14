// tb_stub - Phase 1 stub DUT.
//
// Exercises the harness plumbing (clocking, memory-backend handshake,
// instruction-commit trace) before the real core exists. Replaced by
// rtl/t425/wrappers/t425_top.v in Phase 2a; the trace interface ports are the
// contract the real core will keep:
//
//   trace_valid: pulse for one cycle per committed instruction/transaction
//   trace_pc/fn/op/a/b/c/wptr: commit-time architectural state
//
// Transaction sequence (one trace record each):
//   1: write 0x100 <= 0x11111111
//   2: write 0x104 <= 0x22222222
//   3: read  0x104       (expect 0x22222222)
//   4: write 0x108 <= 0x33333333
//   5: done

module tb_stub (
    input  wire        clk,
    input  wire        reset,

    // memory backend port (harness models the memory)
    output reg  [31:0] mem_addr,
    output reg  [31:0] mem_wdata,
    input  wire [31:0] mem_rdata,
    output reg         mem_wr,       // 1: write mem_wdata to mem_addr this cycle

    // instruction-commit trace interface
    output reg         trace_valid,
    output reg  [31:0] trace_pc,
    output reg  [3:0]  trace_fn,     // 1 = write, 2 = read, 0 = end marker
    output reg  [31:0] trace_op,
    output reg  [31:0] trace_a,
    output reg  [31:0] trace_b,
    output reg  [31:0] trace_c,
    output reg  [31:0] trace_wptr,

    output reg         done
);

    localparam [31:0] A0 = 32'h0000_0100, D0 = 32'h1111_1111;
    localparam [31:0] A1 = 32'h0000_0104, D1 = 32'h2222_2222;
    localparam [31:0] A2 = 32'h0000_0108, D2 = 32'h3333_3333;

    reg [2:0] state;

    always @(posedge clk) begin
        if (reset) begin
            state       <= 3'd0;
            mem_addr    <= 32'h0;
            mem_wdata   <= 32'h0;
            mem_wr      <= 1'b0;
            trace_valid <= 1'b0;
            trace_pc    <= 32'h0;
            trace_fn    <= 4'h0;
            trace_op    <= 32'h0;
            trace_a     <= 32'h0;
            trace_b     <= 32'h0;
            trace_c     <= 32'h0;
            trace_wptr  <= 32'h0;
            done        <= 1'b0;
        end else begin
            mem_wr      <= 1'b0;
            trace_valid <= 1'b0;
            case (state)
                3'd0: state <= 3'd1;
                3'd1: begin                      // write A0 <= D0
                    mem_addr <= A0; mem_wdata <= D0; mem_wr <= 1'b1;
                    trace_valid <= 1'b1; trace_pc <= 32'd1; trace_fn <= 4'd1;
                    trace_op <= A0; trace_a <= D0;
                    state <= 3'd2;
                end
                3'd2: begin                      // write A1 <= D1, prep read of A1
                    mem_addr <= A1; mem_wdata <= D1; mem_wr <= 1'b1;
                    trace_valid <= 1'b1; trace_pc <= 32'd2; trace_fn <= 4'd1;
                    trace_op <= A1; trace_a <= D1;
                    state <= 3'd3;
                end
                3'd3: begin                      // read A1
                    trace_valid <= 1'b1; trace_pc <= 32'd3; trace_fn <= 4'd2;
                    trace_op <= A1; trace_a <= mem_rdata;
                    state <= 3'd4;
                end
                3'd4: begin                      // write A2 <= D2
                    mem_addr <= A2; mem_wdata <= D2; mem_wr <= 1'b1;
                    trace_valid <= 1'b1; trace_pc <= 32'd4; trace_fn <= 4'd1;
                    trace_op <= A2; trace_a <= D2;
                    state <= 3'd5;
                end
                3'd5: begin
                    trace_valid <= 1'b1; trace_pc <= 32'd5; trace_fn <= 4'd0;
                    trace_op <= 32'h0; trace_a <= 32'h0;
                    done <= 1'b1;
                    state <= 3'd6;
                end
                default: state <= 3'd6;
            endcase
        end
    end

endmodule
