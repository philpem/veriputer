// Exercise odd-depth RAM using genuine boot-link memory commands and code.
module tb_memory_geometry_top;
    localparam integer Words = 1537;
    localparam [31:0] End = 32'h80000000 + 4*Words;
    reg clk = 0, rst = 1;
    reg [7:0] rx_data = 0;
    reg rx_valid = 0, tx_ack = 0;
    wire rx_ack, tx_valid;
    wire [7:0] tx_data;
    reg check_engine = 0, expected_internal = 0, saw_engine_request = 0;
    reg [31:0] expected_engine_addr = 0;
    reg [31:0] peek_data;
    wire trace_valid;
    wire [31:0] trace_a, trace_pc, trace_op, trace_b, trace_c, trace_wptr;
    wire [3:0] trace_fn;
    integer cycles;
    reg saw_load = 0;
    reg saw_external_fetch = 0;

    t425_top #(.ENABLE_OBSERVATION(1), .INT_RAM_WORDS(Words), .SELF_TICK(0)) dut (
        .memory_init_hold_i(1'b0),
        .clk_i(clk), .rst_i(rst), .tick_i(1'b0),
        .analyse_i(1'b0), .errorin_i(1'b0), .eventreq_i(1'b0),
        .bootfromrom_i(1'b0),
        .trace_valid_o(trace_valid), .trace_a_o(trace_a),
        .trace_pc_o(trace_pc), .trace_fn_o(trace_fn), .trace_op_o(trace_op),
        .trace_b_o(trace_b), .trace_c_o(trace_c), .trace_wptr_o(trace_wptr),
        .link0_out_ack_i(tx_ack), .link0_out_valid_o(tx_valid), .link0_out_d_o(tx_data),
        .link0_in_d_i(rx_data), .link0_in_valid_i(rx_valid), .link0_in_ack_o(rx_ack),
        .link1_out_ack_i(1'b0), .link1_in_d_i(8'b0), .link1_in_valid_i(1'b0),
        .link2_out_ack_i(1'b0), .link2_in_d_i(8'b0), .link2_in_valid_i(1'b0),
        .link3_out_ack_i(1'b0), .link3_in_d_i(8'b0), .link3_in_valid_i(1'b0)
    );

    task tick;
        begin
            #1; clk = 1;
            #1; clk = 0;
            #1;
            if (trace_valid)
                $display("CPU {\"pc\":%0d,\"fn\":%0d,\"op\":%0d,\"A\":%0d,\"B\":%0d,\"C\":%0d,\"Wptr\":%0d,\"writes\":[]}",
                         trace_pc, trace_fn, trace_op, trace_a, trace_b, trace_c, trace_wptr);
            if (check_engine && dut.eng_mem_req) begin
                saw_engine_request = 1;
                if (dut.eng_mem_addr !== expected_engine_addr ||
                    dut.eng_int_sel !== expected_internal ||
                    dut.eng_int_req !== expected_internal ||
                    dut.eng_ext_req !== !expected_internal)
                    $fatal(1, "engine boundary request addr%h internal%0d expected addr%h internal%0d",
                           dut.eng_mem_addr, dut.eng_int_sel,
                           expected_engine_addr, expected_internal);
            end
        end
    endtask

    task send_byte;
        input [7:0] value;
        integer count;
        begin
            rx_data = value;
            rx_valid = 1;
            #1;
            count = 0;
            while (!rx_ack && count < 500) begin
                tick();
                count = count + 1;
            end
            if (!rx_ack) $fatal(1, "engine boundary command receive timeout");
            tick();
            rx_valid = 0;
            #1;
        end
    endtask

    task peek_word;
        input [31:0] address;
        input internal_address;
        output [31:0] value;
        integer byte_index, count;
        begin
            expected_engine_addr = address;
            expected_internal = internal_address;
            saw_engine_request = 0;
            check_engine = 1;
            send_byte(1);
            for (byte_index = 0; byte_index < 4; byte_index = byte_index + 1)
                send_byte(address[8*byte_index +: 8]);
            value = 0;
            for (byte_index = 0; byte_index < 4; byte_index = byte_index + 1) begin
                count = 0;
                while (!tx_valid && count < 500) begin
                    tick();
                    count = count + 1;
                end
                if (!tx_valid) $fatal(1, "engine boundary reply timeout");
                value[8*byte_index +: 8] = tx_data;
                tx_ack = 1;
                tick();
                tx_ack = 0;
                #1;
            end
            check_engine = 0;
            if (!saw_engine_request) $fatal(1, "engine boundary produced no memory request");
        end
    endtask

    task poke_word;
        input [31:0] address;
        input [31:0] value;
        input internal_address;
        integer byte_index, count;
        begin
            expected_engine_addr = address;
            expected_internal = internal_address;
            saw_engine_request = 0;
            check_engine = 1;
            send_byte(0);
            for (byte_index = 0; byte_index < 4; byte_index = byte_index + 1)
                send_byte(address[8*byte_index +: 8]);
            for (byte_index = 0; byte_index < 4; byte_index = byte_index + 1)
                send_byte(value[8*byte_index +: 8]);
            count = 0;
            while (!saw_engine_request && count < 500) begin
                tick(); count = count + 1;
            end
            if (!saw_engine_request) $fatal(1, "boot poke produced no request");
            repeat (8) tick();
            check_engine = 0;
        end
    endtask

    initial begin
        tick();
        // Pure decode probes while reset holds control state. They test range
        // selectors only; execution below uses real count-load and fetch paths.
        force dut.core.x_addr = End - 1;
        #1;
        if (!dut.core.x_int) $fatal(1, "last byte not internal");
        force dut.core.x_addr = End;
        #1;
        if (dut.core.x_int) $fatal(1, "first external byte decoded internal");
        force dut.core.x_addr = 32'h8000006f;
        #1;
        if (dut.core.x_int || !dut.core.x_low)
            $fatal(1, "reserved low page not separate");
        release dut.core.x_addr;

        rst = 0;
        poke_word(32'h80000070, 32'habcdef01, 1'b1);
        // pfix2; ldc10 yields42. J0 then fetches the exact external boundary.
        poke_word(End - 4, 32'h00004a22, 1'b1);
        poke_word(End, 32'hbadbad00, 1'b0);
        peek_word(32'h80000070, 1'b1, peek_data);
        if (peek_data !== 32'habcdef01)
            $fatal(1, "upper boot address aliased into first user word");
        peek_word(End - 4, 1'b1, peek_data);
        if (peek_data !== 32'h00004a22)
            $fatal(1, "boot poke cannot initialize last word");

        // A genuine four-byte count-load at MemStart: PFIX1; PFIX7; PFIX8;
        // J12 encodes displacement0x178c, reaching End-4 from 80000074.
        send_byte(4);
        send_byte(8'h21); send_byte(8'h27); send_byte(8'h28); send_byte(8'h0c);
        for (cycles = 0; cycles < 100; cycles = cycles + 1) begin
            tick();
            if (trace_valid && trace_a == 42) saw_load = 1;
            if (dut.cpu_mem_req && dut.cpu_mem_addr == End)
                saw_external_fetch = 1;
        end
        if (!saw_load) $fatal(1, "last-word instruction did not execute");
        if (!saw_external_fetch) $fatal(1, "fetch did not route past exact end");
        // Warm Reset retains the boot-written last word. Real engine peeks
        // check both routing and returned data after boot ownership returns.
        rst = 1;
        tick(); tick(); tick();
        rst = 0;
        peek_word(End - 1, 1'b1, peek_data);
        if (peek_data !== 32'h00004a22)
            $fatal(1, "last internal byte peek returned wrong containing word %h", peek_data);
        peek_word(End, 1'b0, peek_data);
        if (peek_data !== 0) $fatal(1, "first external byte peek not routed to stub");
        $display("top geometry1537 boot/decode/execute PASS");
        $finish;
    end
endmodule
