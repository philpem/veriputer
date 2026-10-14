// One-outstanding bundled-data bridge. The intended clock topology is a
// synchronous 2x controller clock; synchronizer overhead is deliberate and
// does not claim processor-visible pin-exact access latency. Both clocks
// must run while common rst_i is asserted for at least two edges in each
// domain. Reset aborts a transaction; independent domain reset is unsupported.
//
// Toggle synchronizers also avoid phase-dependent pulse loss. Payloads are
// held until the round trip finishes, and sampled only after a synchronized
// token. Board timing constraints must bound bundled payload propagation
// before token recognition; this RTL alone is not a physical CDC sign-off.
`default_nettype none
module mem_t425_bridge (
    input wire cpu_clk_i,
    input wire ctrl_clk_i,
    input wire rst_i,
    input wire mem_req_i,
    input wire [31:0] mem_addr_i,
    input wire mem_wr_i,
    input wire [3:0] mem_wbe_i,
    input wire [31:0] mem_wdata_i,
    output wire mem_ready_o,
    output wire [31:0] mem_rdata_o,
    output wire ctrl_req_o,
    output wire [31:0] ctrl_addr_o,
    output wire ctrl_wr_o,
    output wire [3:0] ctrl_wbe_o,
    output wire [31:0] ctrl_wdata_o,
    input wire ctrl_ready_i,
    input wire [31:0] ctrl_rdata_i
);
    localparam [1:0] CpuIdle=0, CpuWait=1, CpuReady=2, CpuDrop=3;
    localparam [1:0] CtrlIdle=0, CtrlWait=1, CtrlRearm=2;
    reg [1:0] cpu_state, ctrl_state;
    reg req_token, resp_token;
    (* ASYNC_REG = "TRUE" *) reg req_meta, req_sync;
    (* ASYNC_REG = "TRUE" *) reg resp_meta, resp_sync;
    reg ctrl_token;
    reg [31:0] addr, wdata, response, cpu_response;
    reg wr;
    reg [3:0] wbe;

    always @(posedge cpu_clk_i) begin
        if (rst_i) begin
            resp_meta <= 0;
            resp_sync <= 0;
            cpu_state <= CpuIdle;
            req_token <= 0;
            addr <= 0;
            wdata <= 0;
            wr <= 0;
            wbe <= 0;
            cpu_response <= 0;
        end else begin
            resp_meta <= resp_token;
            resp_sync <= resp_meta;
            case (cpu_state)
                CpuIdle: if (mem_req_i) begin
                    addr <= mem_addr_i;
                    wdata <= mem_wdata_i;
                    wr <= mem_wr_i;
                    wbe <= mem_wbe_i;
                    req_token <= ~req_token;
                    cpu_state <= CpuWait;
                end
                CpuWait: if (resp_sync == req_token) begin
                    cpu_response <= response;
                    cpu_state <= CpuReady;
                end
                // Expose a full CPU cycle of ready, then consume on the edge.
                CpuReady: if (mem_req_i) cpu_state <= CpuDrop;
                // The request may still be high at its completing edge. A
                // distinct low sample is mandatory before another capture.
                CpuDrop: if (!mem_req_i) cpu_state <= CpuIdle;
                default: cpu_state <= CpuIdle;
            endcase
        end
    end

    always @(posedge ctrl_clk_i) begin
        if (rst_i) begin
            req_meta <= 0;
            req_sync <= 0;
            ctrl_state <= CtrlIdle;
            ctrl_token <= 0;
            resp_token <= 0;
            response <= 0;
        end else begin
            req_meta <= req_token;
            req_sync <= req_meta;
            case (ctrl_state)
                CtrlIdle: if (req_sync != resp_token) begin
                    ctrl_token <= req_sync;
                    ctrl_state <= CtrlWait;
                end
                CtrlWait: if (ctrl_ready_i) begin
                    response <= ctrl_rdata_i;
                    ctrl_state <= CtrlRearm;
                end
                // ctrl_req_o was low throughout this cycle. The controller
                // samples that low on this edge before response is released.
                // Thus a new CPU token cannot arrive before rearm completed.
                CtrlRearm: begin
                    resp_token <= ctrl_token;
                    ctrl_state <= CtrlIdle;
                end
                default: ctrl_state <= CtrlIdle;
            endcase
        end
    end
    assign mem_ready_o = (cpu_state == CpuReady) & ~rst_i;
    assign mem_rdata_o = cpu_response;
    assign ctrl_req_o = (ctrl_state == CtrlWait) & ~rst_i;
    assign ctrl_addr_o = addr;
    assign ctrl_wr_o = wr;
    assign ctrl_wbe_o = wbe;
    assign ctrl_wdata_o = wdata;
endmodule
`default_nettype wire
