// Simulation-only ROM emitter for fixtures with sparse code/process images.
// put() emits ordinary stores into the ROM image. The CPU executes those
// stores after reset releases.
// Include inside a test module naming its ordinary top-level instance `dut`.
reg setup_load = 0;
reg [13:0] setup_index = 0;
reg [31:0] setup_data = 0;
wire setup_req, setup_wr, setup_ready;
wire [31:0] setup_addr, setup_wdata, setup_rdata;
wire [3:0] setup_be;
reg [7:0] setup_image [0:65535];
integer setup_offset;
integer setup_trace;
reg [31:0] setup_mirror [0:1023];
string setup_writes;
integer setup_write_count;
localparam [31:0] SetupBase = 32'h7fff0000;
localparam [31:0] SetupFlag = 32'h80000bfc;
localparam [31:0] SetupStub = 32'h7fffe000;
sim_rom setup_memory(.clk_i(clk),.rst_i(rst),
    .rom_load_en_i(setup_load),.rom_load_widx_i(setup_index),.rom_load_data_i(setup_data),
    .mem_req_i(setup_req),.mem_addr_i(setup_addr),.mem_wr_i(setup_wr),
    .mem_wbe_i(setup_be),.mem_wdata_i(setup_wdata),
    .mem_ready_o(setup_ready),.mem_rdata_o(setup_rdata));

task setup_imm(input [3:0] fn, input [31:0] operand);
    integer shift;
    begin
        if(!rst)$fatal(1,"setup ROM emission requires reset");
        if(setup_offset+8>=65534)$fatal(1,"setup ROM overflow");
        setup_image[setup_offset] = operand[31] ? {4'h6,~operand[31:28]} : {4'h2,operand[31:28]};
        setup_offset=setup_offset+1;
        for(shift=24;shift>=4;shift=shift-4) begin
            setup_image[setup_offset]={4'h2,operand[shift +: 4]};
            setup_offset=setup_offset+1;
        end
        setup_image[setup_offset]={fn,operand[3:0]};setup_offset=setup_offset+1;
    end
endtask

task setup_op(input [31:0] op);
    begin setup_imm(4'hf,op);end
endtask

task put(input [31:0] address,input [31:0] value);
    begin setup_imm(4'h4,value);setup_imm(4'h4,address);setup_imm(4'he,0);end
endtask

task setup_begin;
    integer i, saved;
    begin
        for(i=0;i<65536;i=i+1)setup_image[i]=0;
        for(i=0;i<1024;i=i+1)setup_mirror[i]=0;
        setup_writes="";setup_write_count=0;
        setup_trace=$fopen("cpu_trace.jsonl","w");
        if(setup_trace==0)$fatal(1,"cannot open CPU trace");
        // A software-owned RAM flag selects a minimal warm-reset program.
        // The flag is set by executed stores and naturally survives reset.
        setup_offset=0;
        setup_imm(4'h4,SetupFlag);setup_imm(4'h3,0);
        setup_imm(4'ha,16); // skip LDC74/STOPP when flag is initially zero
        setup_imm(4'h4,74);setup_op(32'h15);
        setup_imm(4'h4,32'h80000f00);setup_op(32'h3c); // GAJW
        setup_image[65534]=8'h6f;setup_image[65535]=0;
        saved=setup_offset;setup_offset=65280;
        setup_imm(4'h0,SetupBase-(32'h7fffff00+8));
        setup_offset=saved;
    end
endtask

task setup_finish(input bit event_path,input bit high_successor);
    integer saved, i, image_file;
    begin
        // Arm a genuine low queue by deleting a temporary head at W=#500.
        // DIST reads the remaining #700 head's Time.s into hardware TNext.
        put(32'h800004f0,32'h80000700);
        put(32'h80000028,32'h80000500);
        setup_imm(4'h4,32'h80000500);setup_op(32'h3c);
        setup_imm(4'h4,0);setup_imm(4'h4,1);setup_imm(4'h4,1);setup_op(32'h2e);
        setup_imm(4'h4,32'h80000f00);setup_op(32'h3c);
        // RUNP a high-priority process which really parks on Event IN or
        // TIN(0). The latter arms deadline1 while the external tick is low.
        // Restore its public Iptr slot after returning to low bootstrap.
        if(!event_path)put(32'h80000024,32'h80000000);
        put(32'h80000dfc,SetupStub);
        setup_imm(4'h4,32'h80000e00);setup_op(32'h39);
        put(32'h80000dfc,32'h80000200);
        if(!event_path && high_successor)put(32'h80000df0,32'h80000d00);
        put(SetupFlag,1);
        setup_imm(4'h4,32'h80000f00);setup_op(32'h3c);
        setup_imm(4'h4,0);setup_imm(4'h4,0);setup_imm(4'h4,0);
        setup_imm(4'h0,32'h80000070-(SetupBase+setup_offset+8));
        saved=setup_offset;
        if(saved>=57344)$fatal(1,"setup collides with high bootstrap stub");
        setup_offset=57344;
        if(event_path)begin
            setup_imm(4'h4,32'h80000b80);setup_imm(4'h4,32'h80000020);
            setup_imm(4'h4,1);setup_op(7);
        end else begin setup_imm(4'h4,0);setup_op(32'h2b);end
        setup_op(32'h15);
        setup_offset=saved;
        image_file=$fopen("rom.bin","wb");
        if(image_file==0)$fatal(1,"cannot preserve ROM image");
        for(i=0;i<65536;i=i+1)$fwrite(image_file,"%c",setup_image[i]);
        $fclose(image_file);
        // This is image installation into a simulation ROM under raw reset,
        // not a CPU/internal RAM load path. No contents change after release.
        for(i=0;i<16384;i=i+1)begin
            @(negedge clk);
            setup_load=1;setup_index=i[13:0];
            setup_data={setup_image[4*i+3],setup_image[4*i+2],setup_image[4*i+1],setup_image[4*i]};
            step;
        end
        @(negedge clk);setup_load=0;rst=0;
        begin : await_entry
            integer guard;
            for(guard=0;guard<50000;guard=guard+1)begin
                step;
                if(dut.trace_valid_o && dut.trace_fn_o==0 &&
                   dut.trace_pc_o>=SetupBase && dut.trace_pc_o<SetupBase+saved &&
                   SetupBase+saved+dut.trace_op_o==32'h80000070)begin
                    if(dut.trace_wptr_o!=32'h80000f00 || dut.trace_a_o!=0 || dut.trace_b_o!=0 || dut.trace_c_o!=0)
                        $fatal(1,"setup did not establish low payload context");
                    if(!dut.core.ten1_r || dut.core.tnext1_r!=1000 ||
                       dut.core.core_bank.r[2]!=32'h80000700 ||
                       dut.timer_hi_o!=0 || dut.timer_lo_o!=0)
                        $fatal(1,"software setup did not arm the low queue with idle external tick");
                    if(event_path)begin
                        if(!dut.core.event_waiting_r || dut.core.event_pri_r ||
                           !dut.core.event_arm_r || dut.core.core_bank.r[0]!=32'h80000e00)
                            $fatal(1,"high Event IN did not establish a real waiter");
                    end else if(!dut.core.ten0_r || dut.core.tnext0_r!=1 ||
                                dut.core.core_bank.r[1]!=32'h80000e00)
                        $fatal(1,"high TIN did not establish deadline1");
                    @(negedge clk);
                    disable await_entry;
                end
                @(negedge clk);
            end
            $fatal(1,"ROM setup did not reach RAM payload");
        end
    end
endtask

task setup_warm_check;
    integer guard;
    reg marker;
    begin : warm_check
        marker=0;
        for(guard=0;guard<2000;guard=guard+1)begin
            step;
            if(dut.core.state==123 || dut.core.state==124 ||
               dut.core.timer_live_r || dut.core.timer_saved_r)
                $fatal(1,"stale timer continuation after real ROM reboot");
            if(dut.trace_valid_o && dut.trace_fn_o==4 && dut.trace_a_o==74)marker=1;
            if(marker && dut.halted_o)disable warm_check;
            @(negedge clk);
        end
        $fatal(1,"warm ROM marker did not execute");
    end
endtask

task setup_observe_write(input [31:0] address,input [31:0] data,input [3:0] lanes,input bit logical_write,input bit copy_word);
    reg [31:0] old, base;
    integer lane, index;
    reg [7:0] oldbyte,newbyte;
    begin
        if(address[31:12]!=20'h80000)$fatal(1,"fixture write outside RAM/register window");
        index={22'b0,address[11:2]};base=address&32'hfffffffc;
        old=setup_mirror[index];
        if(lanes==15 && !copy_word)begin
            setup_mirror[index]=data;
            if(logical_write)begin
                setup_writes={setup_writes,$sformatf("%s[%0d,%0d,%0d]",setup_write_count!=0?",":"",address,old,data)};
                setup_write_count=setup_write_count+1;
            end
        end else for(lane=0;lane<4;lane=lane+1)if(lanes[lane])begin
            oldbyte=setup_mirror[index][8*lane +: 8];newbyte=data[8*lane +: 8];
            setup_mirror[index]=(setup_mirror[index]&~(32'hff<<(8*lane)))|({24'b0,newbyte}<<(8*lane));
            if(logical_write)begin
                setup_writes={setup_writes,$sformatf("%s[%0d,%0d,%0d]",setup_write_count!=0?",":"",base+lane,oldbyte,newbyte)};
                setup_write_count=setup_write_count+1;
            end
        end
    end
endtask

task setup_observe;
    begin
    if(!rst)begin
        if(dut.e_we_o)setup_observe_write(dut.e_waddr_o,dut.e_wdata_o,dut.e_wbe_o,0,0);
        if(dut.wr_valid_o)setup_observe_write(dut.wr_addr_o,dut.wr_data_o,dut.wr_be_o,1,dut.wr_copy_word_o);
        if(dut.trace_valid_o)begin
            $fdisplay(setup_trace,"{\"pc\":%0d,\"fn\":%0d,\"op\":%0d,\"A\":%0d,\"B\":%0d,\"C\":%0d,\"Wptr\":%0d,\"writes\":[%s]}",dut.trace_pc_o,dut.trace_fn_o,dut.trace_op_o,dut.trace_a_o,dut.trace_b_o,dut.trace_c_o,dut.trace_wptr_o,setup_writes);
            $fflush(setup_trace);setup_writes="";setup_write_count=0;
        end
    end else begin setup_writes="";setup_write_count=0;end
    end
endtask
