`timescale 1ns/1ps
// Public-link bootstrap crosses the exact internal user-RAM boundary into
// a functional SRAM driven by the attached controller's actual write strobes.
module tb_memory_boot_boundary;
    reg cpu_clk = 0, tm_clk = 1, rst = 1, power_rst = 1;
    always #2 cpu_clk = ~cpu_clk;
    always #1 tm_clk = ~tm_clk;
    integer clock_phase = 0;
    wire clockin_ce = !rst && !power_rst && clock_phase == 7;
    always @(posedge tm_clk) begin
        if (rst || power_rst) clock_phase <= 0;
        else clock_phase <= clock_phase == 7 ? 0 : clock_phase + 1;
    end
    reg [7:0] rx = 0;
    reg valid = 0;
    wire ack, memory_ready, boot_done, retained_valid, retained_invalid, wait_limit;
    wire [31:0] pad_out;
    reg [31:0] pad_in;
    wire [3:0] oe, not_wrb;
    wire [4:0] not_s;
    wire not_rd, not_rf;
    wire mem_config = ~(oe[0] ? pad_out[0] : !not_rd ? pad_in[0] : 1'b1);
    // Stored table5.10 fields: six1Tm states, S1=30/S2=1/S3=2/S4=3,
    // early writes, refresh disabled, interval72 (ignored while disabled).
    localparam [35:0] ROM_CONFIG = 36'h31883e000;
    reg [31:0] word_addr = 0;
    reg write_address = 0;
    reg [31:0] sram [0:33];
    integer byte_effects [0:3];
    wire [31:0] effects = byte_effects[0] + byte_effects[1] + byte_effects[2] + byte_effects[3];
    integer scan_reads = 0, next_scan_address = 0, bit_index, index;

    t425_memory_top #(.INT_RAM_WORDS(30), .MEMORY_CONFIG_SOURCE(0)) dut (
        .dma_req_i(1'b0), .dma_granted_o(), .refresh_pending_o(),
        .clk_i(cpu_clk), .tm_clk_i(tm_clk), .clockin_ce_i(clockin_ce),
        .rst_i(rst), .power_rst_i(power_rst), .tick_i(1'b0),
        .analyse_i(1'b0), .errorin_i(1'b0), .eventreq_i(1'b0),
        .boot_iptr_i(32'h80000070), .boot_en_i(1'b1), .bootfromrom_i(1'b0),
        .mem_config_i(mem_config), .mem_wait_i(1'b0),
        .pad_data_i(pad_in), .pad_data_o(pad_out), .pad_oe_o(oe),
        .not_mem_rd_o(not_rd), .not_mem_wrb_o(not_wrb), .not_mem_s_o(not_s),
        .not_mem_rf_o(not_rf), .memory_ready_o(memory_ready), .boot_done_o(boot_done),
        .retained_config_valid_o(retained_valid), .retained_config_invalid_o(retained_invalid),
        .config_wait_limit_o(wait_limit),
        .link0_in_d_i(rx), .link0_in_valid_i(valid), .link0_in_ack_o(ack),
        .link0_out_ack_i(1'b0), .link1_out_ack_i(1'b0),
        .link1_in_d_i(8'b0), .link1_in_valid_i(1'b0),
        .link2_out_ack_i(1'b0), .link2_in_d_i(8'b0), .link2_in_valid_i(1'b0),
        .link3_out_ack_i(1'b0), .link3_in_d_i(8'b0), .link3_in_valid_i(1'b0)
    );

    initial begin
        for (index = 0; index < 34; index = index + 1) sram[index] = 0;
        for (index = 0; index < 4; index = index + 1) byte_effects[index] = 0;
    end
    // An address-valid strobe latches the address before the multiplexed pins
    // become write data or the read bus is released. No DUT state is forced.
    always @(negedge not_s[0]) begin
        if (!rst && !power_rst && not_rf) begin
            if (oe !== 4'hf || pad_out[1] !== 1'b1)
                $fatal(1, "address strobe without driven normal address");
            word_addr = pad_out & 32'hfffffffc;
            write_address = !pad_out[0];
            if (word_addr >= 32'h7fffff6c && word_addr <= 32'h7ffffff8) begin
                if (write_address || word_addr !== 32'h7fffff6c + 4*next_scan_address)
                    $fatal(1, "configuration scan address/order corrupted");
                next_scan_address = next_scan_address + 1;
            end
        end
    end
    always @* begin
        bit_index = (word_addr - 32'h7fffff6c) >> 2;
        pad_in = 0;
        if (!not_rd) begin
            if (word_addr >= 32'h7fffff6c && word_addr <= 32'h7ffffff8)
                pad_in = {32{ROM_CONFIG[bit_index]}};
            else if (word_addr >= 32'h80000078 && word_addr < 32'h80000100)
                pad_in = sram[(word_addr-32'h80000078)>>2];
            else $fatal(1, "unexpected external read %h", word_addr);
        end
    end
    always @(posedge not_rd) begin
        if (!rst && !power_rst && word_addr >= 32'h7fffff6c && word_addr <= 32'h7ffffff8)
            scan_reads = scan_reads + 1;
    end
    genvar lane;
    generate for (lane = 0; lane < 4; lane = lane + 1) begin : g_sram_lane
        // SRAM changes only at the actual selected write-strobe trailing edge.
        always @(posedge not_wrb[lane]) begin
            if (!rst && !power_rst && write_address) begin
                if (!memory_ready || word_addr !== 32'h80000078 || !oe[lane])
                    $fatal(1, "bootstrap byte write escaped initialization/boundary");
                if (byte_effects[lane] != 0)
                    $fatal(1, "external bootstrap byte lane%0d replayed", lane);
                sram[0][8*lane +: 8] = pad_out[8*lane +: 8];
                byte_effects[lane] = byte_effects[lane] + 1;
            end
        end
    end endgenerate

    integer commits = 0;
    reg [31:0] held_iptr_before_reset, held_wdesc_before_reset;
    reg boundary_byte = 0, native_pending = 0;
    reg [68:0] native_payload;
    always @(negedge cpu_clk) begin
        if (!rst && !power_rst) begin
            if (dut.mem_ready && !memory_ready) $fatal(1, "native ready before initialization");
            if (dut.mem_req && !native_pending) begin
                native_pending = 1;
                native_payload = {dut.mem_addr, dut.mem_wr, dut.mem_wbe, dut.mem_wdata};
            end
            if (native_pending) begin
                if (!dut.mem_req || native_payload !==
                    {dut.mem_addr, dut.mem_wr, dut.mem_wbe, dut.mem_wdata})
                    $fatal(1, "native payload changed while waiting behind configuration");
                if (dut.mem_ready) native_pending = 0;
            end
            if (boundary_byte && ack && (!memory_ready || effects < 1 || scan_reads != 36))
                $fatal(1, "scan/initialization response stole bootstrap byte acknowledgement");
            if (dut.u_top.trace_valid_o) begin
                if (!memory_ready || !boot_done || effects != 4)
                    $fatal(1, "CPU commit before all twelve bootstrap bytes completed");
                if (dut.u_top.trace_wptr_o !== 32'h8000007c)
                    $fatal(1, "boundary bootstrap workspace incorrect");
                case (commits)
                    0: if (dut.u_top.trace_pc_o !== 32'h80000070 ||
                           dut.u_top.trace_a_o !== held_wdesc_before_reset ||
                           dut.u_top.trace_b_o !== held_iptr_before_reset ||
                           dut.u_top.trace_c_o !== 32'h80000010)
                           $fatal(1, "REV did not expose preserved boot C/W");
                    1: if (dut.u_top.trace_pc_o !== 32'h80000071 || dut.u_top.trace_a_o !== 42)
                           $fatal(1, "internal LDC42 trace incorrect");
                    2,3,4,5,6: if (dut.u_top.trace_pc_o !== 32'h80000071 + 32'(commits) ||
                                  dut.u_top.trace_a_o !== 0)
                                  $fatal(1, "internal padding trace incorrect");
                    7: if (dut.u_top.trace_pc_o !== 32'h80000078 || dut.u_top.trace_a_o !== 5)
                           $fatal(1, "external SRAM LDC5 trace incorrect");
                    8: if (dut.u_top.trace_pc_o !== 32'h80000079 || dut.u_top.trace_a_o !== 6)
                           $fatal(1, "external SRAM LDC6 trace incorrect");
                    default: if (dut.u_top.trace_pc_o !== 32'h8000007a || dut.u_top.trace_a_o !== 6)
                           $fatal(1, "external SRAM loop trace incorrect");
                endcase
                commits = commits + 1;
            end
        end
    end

    task send_byte(input [7:0] value);
        integer n;
        begin
            @(negedge cpu_clk); rx=value;valid=1;#0.1;n=0;
            while (!ack && n < 10000) begin @(negedge cpu_clk);#0.1;n=n+1;end
            if (!ack) $fatal(1, "bootstrap byte acknowledgement timeout");
            @(negedge cpu_clk);#0.1;valid=0;
        end
    endtask
    task load_internal_prefix;
        integer n;
        begin
            rx=12;valid=1;n=0;
            while (!ack && n<2) begin @(negedge cpu_clk);#0.1;n=n+1;end
            if (!ack) $fatal(1, "control byte not accepted within two CPU cycles");
            @(negedge cpu_clk);#0.1;valid=0;
            send_byte(8'hf0);send_byte(8'h22);send_byte(8'h4a);
            send_byte(8'h40);send_byte(8'h40);send_byte(8'h40);
            send_byte(8'h40);send_byte(8'h40);
            if (memory_ready || boot_done || commits != 0 || effects != 0 ||
                dut.u_top.bram.mem[28] !== 32'h404a22f0 ||
                dut.u_top.bram.mem[29] !== 32'h40404040)
                $fatal(1, "first eight internal bytes unavailable during configuration");
        end
    endtask
    integer n;
    initial begin
        repeat (6) @(negedge cpu_clk);
        #0.1;power_rst=0;rst=0;
        load_internal_prefix();
        // Cancel a queued external byte before the configuration delay ends.
        // Its distinct payload must never appear after a fresh raw reset/load.
        @(negedge cpu_clk);rx=8'h99;valid=1;#0.1;
        repeat(20)@(negedge cpu_clk);
        #0.1;
        if(ack || effects != 0 || scan_reads != 0 || !dut.mem_req ||
           dut.mem_addr !== 32'h80000078 || dut.mem_wdata !== 32'h99)
            $fatal(1,"old boundary byte was not pending for cancellation");
        // The CPU is still in bootstrap polling; cancelling the engine
        // request invokes START with that live I/W on Reset release. Capture
        // the actual held context, rather than prescribing a cold Iptr value.
        held_iptr_before_reset = dut.u_top.core.fetch_addr |
                                 {30'b0, dut.u_top.core.fetch_ibyte};
        held_wdesc_before_reset = dut.u_top.core.wdesc;
        if (held_wdesc_before_reset !== 32'h80000071)
            $fatal(1, "bootstrap polling workspace changed before cancellation");
        rst=1;valid=0;rx=0;
        repeat(6)@(negedge cpu_clk);
        native_pending=0;
        if(dut.mem_ready || memory_ready || boot_done || effects != 0)
            $fatal(1,"cancelled boundary request escaped raw reset");
        #0.1;rst=0;
        load_internal_prefix();
        @(negedge cpu_clk);rx=8'h45;valid=1;boundary_byte=1;#0.1;
        repeat (20) begin
            @(negedge cpu_clk);#0.1;
            if (ack || memory_ready || boot_done || commits != 0 || effects != 0)
                $fatal(1, "boundary byte was not held through early configuration");
        end
        if (!dut.mem_req || dut.mem_addr !== 32'h80000078 || !dut.mem_wr ||
            dut.mem_wbe !== 4'h1 || dut.mem_wdata !== 32'h45)
            $fatal(1, "boundary request not captured/stable while configuration owns pins");
        n=0;
        while (!ack && n<10000) begin @(negedge cpu_clk);#0.1;n=n+1;end
        if (!ack || effects != 1 || scan_reads != 36 || !memory_ready || boot_done)
            $fatal(1, "first external bootstrap byte completion incorrect");
        @(negedge cpu_clk);#0.1;valid=0;boundary_byte=0;
        send_byte(8'h46);send_byte(8'h60);send_byte(8'h0e);
        wait(commits >= 12);
        if (effects != 4 || sram[0] !== 32'h0e604645 || !retained_valid || retained_invalid || wait_limit)
            $fatal(1, "external byte effects or configuration status incorrect");
        $display("attached PINS bootstrap eight internal/four external byte writes PASS");
        $finish;
    end
    initial begin #100000;$fatal(1,"boundary bootstrap timeout");end
endmodule
