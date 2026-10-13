`timescale 1ns/1ps
// Actual attached wrapper: held-through-reset DMA precedes ROM bootstrap;
// DMA requested after internal bootstrap does not stop internal execution.
module dma_boot_case #(parameter integer MODE=0)(output reg done=0);
    reg cpu_clk=0,tm_clk=1,rst=0,power_rst=1;
    reg dma_req=(MODE==0);
    always #25 cpu_clk=~cpu_clk;
    always #12.5 tm_clk=~tm_clk;
    integer clock_phase=0;
    wire clockin_ce=!rst&&!power_rst&&clock_phase==7;
    always @(posedge tm_clk) begin
        if(rst||power_rst)clock_phase<=0;
        else clock_phase<=clock_phase==7?0:clock_phase+1;
    end
    reg [7:0] rx=0;
    reg valid=0;
    wire ack,memory_ready,boot_done,grant,refresh_pending;
    wire retained_valid,retained_invalid,wait_limit;
    wire [31:0] pad_out;
    reg [31:0] pad_in;
    wire [3:0] oe,not_wrb;
    wire [4:0] not_s;
    wire not_rd,not_rf;
    reg [31:0] word_addr=0;
    integer scan_reads=0,scan_addresses=0,refresh_finishes=0,commits=0;
    reg initial_dma=(MODE==0);
    t425_memory_top #(.MEMORY_CONFIG_SOURCE(MODE==0?0:1),.MEMORY_PRESET(8),
                      .INT_RAM_WORDS(1024)) dut (
        .clk_i(cpu_clk),.tm_clk_i(tm_clk),.clockin_ce_i(clockin_ce),
        .rst_i(rst),.power_rst_i(power_rst),.tick_i(1'b0),
        .analyse_i(1'b0),.errorin_i(1'b0),.eventreq_i(1'b0),
        .boot_iptr_i(32'h80000070),.boot_en_i(MODE!=0),.bootfromrom_i(MODE==0),
        .dma_req_i(dma_req),.dma_granted_o(grant),.refresh_pending_o(refresh_pending),
        .mem_config_i(1'b1),.mem_wait_i(1'b0),.pad_data_i(pad_in),
        .pad_data_o(pad_out),.pad_oe_o(oe),.not_mem_rd_o(not_rd),
        .not_mem_wrb_o(not_wrb),.not_mem_s_o(not_s),.not_mem_rf_o(not_rf),
        .memory_ready_o(memory_ready),.boot_done_o(boot_done),
        .retained_config_valid_o(retained_valid),.retained_config_invalid_o(retained_invalid),
        .config_wait_limit_o(wait_limit),
        .link0_in_d_i(rx),.link0_in_valid_i(valid),.link0_in_ack_o(ack),
        .link0_out_ack_i(1'b0),.link1_out_ack_i(1'b0),
        .link1_in_d_i(8'b0),.link1_in_valid_i(1'b0),
        .link2_out_ack_i(1'b0),.link2_in_d_i(8'b0),.link2_in_valid_i(1'b0),
        .link3_out_ack_i(1'b0),.link3_in_d_i(8'b0),.link3_in_valid_i(1'b0)
    );
    always @* begin
        case(word_addr)
            32'h7ffffffc:pad_in=32'h006f4e4d;
            32'h7fffff00:pad_in=32'h0e604a22;
            default:pad_in=0;
        endcase
    end
    always @(negedge not_s[0]) begin
        if(!rst&&!power_rst&&not_rf)begin
            if(oe!==4'hf||pad_out[1:0]!==2'b11)$fatal(1,"invalid normal address phase");
            word_addr=pad_out&32'hfffffffc;
            if(word_addr>=32'h7fffff6c&&word_addr<=32'h7ffffff8)begin
                if(word_addr!==32'h7fffff6c+4*scan_addresses)
                    $fatal(1,"DMA disturbed configuration address ordering");
                scan_addresses=scan_addresses+1;
            end else if(MODE==0 && (initial_dma||refresh_finishes<9))
                $fatal(1,"ROM access preceded DMA release or pending refresh service");
        end
    end
    always @(posedge not_rd) if(!rst&&!power_rst&&
        word_addr>=32'h7fffff6c&&word_addr<=32'h7ffffff8)scan_reads=scan_reads+1;
    always @(posedge not_rf) if(!rst&&!power_rst)refresh_finishes=refresh_finishes+1;
    always @(negedge tm_clk) if(!rst&&!power_rst&&grant)begin
        if(oe!==0||not_s!==5'h1f||not_wrb!==4'hf||!not_rd||!not_rf)
            $fatal(1,"attached DMA failed to release pins/strobes");
        if(MODE==0&&initial_dma&&(memory_ready||commits!=0))
            $fatal(1,"held-reset DMA failed to hold ROM startup");
    end
    always @(posedge grant or negedge grant) if(!rst&&!power_rst)begin
        #0.1;if(cpu_clk!==0)$fatal(1,"attached grant did not change on processor fall");
    end
    always @(negedge cpu_clk) if(!rst&&!power_rst&&dut.u_top.trace_valid_o)begin
        if(!memory_ready)$fatal(1,"CPU commit before startup readiness");
        if(MODE==0)begin
            if(initial_dma)$fatal(1,"ROM committed under initial DMA");
            if(commits==0&&(dut.u_top.trace_pc_o!==32'h7ffffffe||dut.u_top.trace_a_o!==0))
                $fatal(1,"ROM entry changed after DMA");
            if(commits==1&&(dut.u_top.trace_pc_o!==32'h7fffff00||dut.u_top.trace_a_o!==42))
                $fatal(1,"ROM LDC42 changed after DMA");
        end else begin
            if(!boot_done)$fatal(1,"internal boot committed before complete image");
            if(commits==0&&(dut.u_top.trace_pc_o!==32'h80000070||dut.u_top.trace_a_o!==0||
                           dut.u_top.trace_c_o!==32'h80000010||dut.u_top.trace_wptr_o!==32'h80000078||
                           dut.u_top.trace_fn_o!==4'hf||dut.u_top.trace_op_o!==0))
                $fatal(1,"internal REV boot registers changed");
            if(commits==1&&(dut.u_top.trace_pc_o!==32'h80000071||dut.u_top.trace_a_o!==42))
                $fatal(1,"internal LDC42 incorrect pc%h a%h image%h",dut.u_top.trace_pc_o,dut.u_top.trace_a_o,dut.u_top.bram.mem[28]);
            if(commits>=2&&(dut.u_top.trace_pc_o!==32'h80000073||dut.u_top.trace_a_o!==42))
                $fatal(1,"internal loop changed under DMA");
        end
        commits=commits+1;
    end
    task send_byte(input [7:0] value);
        integer n;
        begin
            @(negedge cpu_clk);#0.1;rx=value;valid=1;#0.1;n=0;
            while(!ack&&n<100)begin @(negedge cpu_clk);#0.1;n=n+1;end
            if(!ack)$fatal(1,"internal bootstrap acknowledgement timeout");
            @(negedge cpu_clk);#0.1;valid=0;
        end
    endtask
    task release_dma;
        begin
            @(posedge cpu_clk);#0.1;dma_req=0;
            @(negedge cpu_clk);#0.1;if(!grant)$fatal(1,"grant dropped on LOW aperture fall");
            @(posedge cpu_clk);#0.1;if(!grant)$fatal(1,"grant dropped before next fall");
            @(negedge cpu_clk);#0.1;if(grant)$fatal(1,"grant did not drop at second inclusive fall");
            initial_dma=0;
        end
    endtask
    integer before_commits;
    initial begin
        // MemReq is stable for more than one ClockIn period before raw Reset.
        // Power reset initializes model state while both related clocks run.
        repeat(8)@(negedge cpu_clk);#0.1;rst=1;
        repeat(6)@(negedge cpu_clk);#0.1;power_rst=0;
        repeat(4)@(negedge cpu_clk);#0.1;rst=0;
        if(MODE==0)begin
            wait(grant);#0.1;
            if(scan_reads!=36||scan_addresses!=36||refresh_finishes!=8||memory_ready||commits!=0)
                $fatal(1,"held-reset DMA granted before complete scan/initial8");
            repeat(320)@(negedge cpu_clk);
            #0.1;if(!grant||!refresh_pending||refresh_finishes!=8||memory_ready)
                $fatal(1,"refresh debt failed to accumulate under initial DMA");
            release_dma();
            wait(commits>=2);
            if(refresh_finishes<9||!retained_valid||retained_invalid||wait_limit)
                $fatal(1,"DMA/refresh/ROM ownership or retained configuration failed");
            $display("attached held-reset DMA/config/init8/refresh-before-ROM PASS");
        end else begin
            send_byte(5);send_byte(8'hf0);send_byte(8'h22);send_byte(8'h4a);
            send_byte(8'h60);send_byte(8'h0e);
            wait(commits>=20);
            @(posedge cpu_clk);#0.1;dma_req=1;
            wait(grant);#0.1;before_commits=commits;
            repeat(40)@(negedge cpu_clk);
            #0.1;
            if(!grant||!memory_ready||commits-before_commits<5||scan_reads!=0||refresh_pending)
                $fatal(1,"DMA stopped internal execution or changed direct SRAM startup");
            release_dma();
            $display("attached internal CPU commits continue during DMA PASS");
        end
        done=1;
    end
endmodule
module tb_memory_dma_boot;
    wire [1:0] done;
    dma_boot_case #(0)rom_dma(done[0]);dma_boot_case #(1)internal_dma(done[1]);
    initial begin wait(&done);$finish;end
    initial begin #200000;$fatal(1,"attached DMA fixture timeout");end
endmodule
